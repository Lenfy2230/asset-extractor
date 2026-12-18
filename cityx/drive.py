"""Where finished files go: Google Drive (via rclone, free & open source) or any folder on this PC.

Google Drive uses rclone with the 'drive.file' permission: the app can only see and change files it created itself —
never the rest of your Drive. Your sign-in token is stored in this app's own settings folder."""
from __future__ import annotations

import io
import base64
import json

import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
RCLONE_ZIP = "https://downloads.rclone.org/rclone-current-windows-amd64.zip"
REMOTE = "gdrive"


def authorize_blob(options: dict) -> str:
    """rclone authorize wants its options as unpadded base64 JSON (e.g. eyJzY29wZSI6ImRyaXZlIn0 = {"scope":"drive"})."""
    raw = json.dumps(options, separators=(",", ":")).encode()
    return base64.b64encode(raw).decode().rstrip("=")


def parse_authorize_output(out: str):
    """The token JSON from `rclone authorize` output. Old rclone prints the token JSON between ---> and <---;
    rclone 1.59+ prints an unpadded base64 blob of {"token": "<token JSON>", ...} there instead."""
    m = re.search(r"--->\s*(.*?)\s*<---", out, re.S)
    if not m:
        return None
    blob = m.group(1).strip()
    if blob.startswith("{") and "access_token" in blob:
        return blob
    try:
        data = json.loads(base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4)))
    except Exception:
        try:
            data = json.loads(base64.b64decode(blob + "=" * (-len(blob) % 4)))
        except Exception:
            return None
    tok = data.get("token") if isinstance(data, dict) else None
    if isinstance(tok, dict):
        tok = json.dumps(tok, separators=(",", ":"))
    return tok if tok and "access_token" in tok else None
_PCT = re.compile(r"Transferred:\s+[\d.]+\s*\w*\s*/\s*[\d.]+\s*\w*,\s*(\d+)%")


class FolderDestination:
    """Any folder on this PC — including G:\\My Drive if you use Google Drive for Desktop."""
    kind = "folder"

    def __init__(self, root):
        self.root = Path(root)

    def describe(self):
        return str(self.root)

    def put_dir(self, local: Path, rel: str, progress=None, log=print):
        dest = self.root / rel
        files = [p for p in Path(local).rglob("*") if p.is_file()]
        for i, p in enumerate(files, 1):
            target = dest / p.relative_to(local)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(target))
            if progress and (i % 20 == 0 or i == len(files)):
                progress(i / len(files))
        shutil.rmtree(local, ignore_errors=True)
        return len(files)

    def put_file(self, local: Path, rel_path: str, log=print):
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local, target)


class Rclone:
    def __init__(self, app_dir: Path, exe: str | None = None):
        self.app_dir = Path(app_dir)
        self.conf = self.app_dir / "rclone.conf"
        self.exe = exe or self._find()

    def _find(self):
        local = self.app_dir / "bin" / ("rclone.exe" if sys.platform == "win32" else "rclone")
        if local.exists():
            return str(local)
        return shutil.which("rclone")

    def ensure(self, log=print) -> bool:
        """Make sure rclone is available (downloads the official Windows build once, ~20 MB)."""
        if self.exe and Path(self.exe).exists() or (self.exe and shutil.which(self.exe)):
            return True
        if sys.platform != "win32":
            log("rclone isn't installed (on Windows the app downloads it automatically).")
            return False
        log("Downloading rclone (free Google Drive connector, ~20 MB, one time)…")
        data = urllib.request.urlopen(urllib.request.Request(RCLONE_ZIP, headers={"User-Agent": "CityAssetExtractor"}),
                                      timeout=120).read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            member = next(n for n in z.namelist() if n.lower().endswith("/rclone.exe"))
            target = self.app_dir / "bin" / "rclone.exe"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(member))
        self.exe = str(target)
        return True

    def run(self, *args, timeout=None, capture=True):
        cmd = [self.exe, *args, "--config", str(self.conf)]
        return subprocess.run(cmd, capture_output=capture, text=True, timeout=timeout, creationflags=NO_WINDOW,
                              encoding="utf-8", errors="replace")

    def connected(self) -> bool:
        if not self.exe or not self.conf.exists():
            return False
        r = self.run("listremotes", timeout=30)
        return r.returncode == 0 and f"{REMOTE}:" in r.stdout

    def _authorize(self, blob, stop=None, timeout=600):
        """Runs `rclone authorize`, which opens the browser and waits for Google. Stoppable."""
        self.kill_stale_authorize()
        cmd = [self.exe, "authorize", "drive", blob, "--config", str(self.conf)]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
        t0 = time.time()
        while proc.poll() is None:
            if (stop is not None and stop.is_set()) or time.time() - t0 > timeout:
                proc.kill()
                proc.wait()
                return None, "cancelled" if stop is not None and stop.is_set() else "timed out"
            time.sleep(0.3)
        return proc.returncode, proc.stdout.read() if proc.stdout else ""

    def kill_stale_authorize(self):
        """A sign-in left waiting (e.g. from before an update or a crash) keeps port 53682 busy and makes every
        new sign-in fail. Ends only *this app's* rclone authorize processes."""
        if sys.platform != "win32" or not self.exe:
            return
        exe = str(Path(self.exe).resolve()).replace("'", "''")
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='rclone.exe'\" | "
              f"Where-Object {{ $_.ExecutablePath -eq '{exe}' -and $_.CommandLine -like '*authorize*' }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                           timeout=30, creationflags=NO_WINDOW)
        except Exception:
            pass
        time.sleep(0.5)

    def connect(self, log=print, client_id="", client_secret="", stop=None) -> bool:
        """Opens your browser to sign in to Google, then saves the connection.
        client_id/secret: your own Google OAuth client (avoids rclone's shared sign-in quota)."""
        if not self.ensure(log):
            return False
        opts = {"scope": "drive.file"}
        if client_id and client_secret:
            opts.update(client_id=client_id.strip(), client_secret=client_secret.strip())
            log("Using your own Google client ID.")
        log("Opening your browser — sign in to Google and click Allow… (Stop cancels)")
        code, out = self._authorize(authorize_blob(opts), stop)
        token = parse_authorize_output(out) if code == 0 else None
        if not token:
            if code is None:
                log(f"Google sign-in {out}.")
            else:
                errs = [ln.split("NOTICE:", 1)[-1].strip() for ln in out.splitlines()
                        if "Fatal error" in ln or "ERROR" in ln or "Failed" in ln]
                log("Google sign-in didn't finish: " + (errs[-1] if errs else out.strip()[-300:]))
                if "53682" in out:
                    log("Another sign-in is still waiting in the background. Close it (Task Manager → rclone.exe → "
                        "End task) and click Connect again.")
            log("If Google said \"rate limit\" (Error 403: rate_limit_exceeded), rclone's shared sign-in is busy: "
                "wait a few hours, or use your own Google client ID (button next to Connect, steps in the Guide), "
                "or save to a Google Drive for Desktop folder instead.")
            return False
        self.app_dir.mkdir(parents=True, exist_ok=True)
        extra = ([f"client_id={opts['client_id']}", f"client_secret={opts['client_secret']}"]
                 if "client_id" in opts else [])
        self.run("config", "delete", REMOTE, timeout=30)
        r = self.run("config", "create", REMOTE, "drive", "scope=drive.file", *extra, f"token={token}",
                     "--non-interactive", timeout=60)
        if r.returncode != 0:
            log("Couldn't save the Drive connection: " + (r.stderr or r.stdout).strip()[-300:])
            return False
        ok = self.run("lsd", f"{REMOTE}:", timeout=60).returncode == 0
        log("Google Drive connected ✓" if ok else "Connected, but Drive didn't answer yet — try again in a minute.")
        return ok

    def disconnect(self):
        if self.exe and self.conf.exists():
            self.run("config", "delete", REMOTE, timeout=30)


class DriveDestination:
    kind = "drive"

    def __init__(self, rclone: Rclone, folder: str):
        self.rc = rclone
        self.folder = folder.strip("/\\") or "CityAssetDataset"

    def describe(self):
        return f"Google Drive › {self.folder}"

    def _remote(self, rel):
        rel = str(rel).replace("\\", "/").strip("/")
        return f"{REMOTE}:{self.folder}/{rel}" if rel else f"{REMOTE}:{self.folder}"

    def put_dir(self, local: Path, rel: str, progress=None, log=print):
        """Uploads a folder and deletes the local copy as each file lands (rclone move)."""
        n = sum(1 for p in Path(local).rglob("*") if p.is_file())
        if not n:
            shutil.rmtree(local, ignore_errors=True)
            return 0
        cmd = [self.rc.exe, "move", str(local), self._remote(rel), "--config", str(self.rc.conf),
               "--transfers", "4", "--checkers", "8", "--stats", "2s", "--stats-one-line", "-v",
               "--delete-empty-src-dirs", "--retries", "5", "--low-level-retries", "20"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
        tail = []
        for line in proc.stdout:
            m = _PCT.search(line)
            if m and progress:
                progress(int(m.group(1)) / 100)
            if "ERROR" in line:
                tail.append(line.strip())
        proc.wait()
        if proc.returncode != 0:
            raise RuntimeError("Upload to Google Drive failed: " + " | ".join(tail[-3:])[:400])
        shutil.rmtree(local, ignore_errors=True)
        return n

    def put_file(self, local: Path, rel_path: str, log=print):
        r = self.rc.run("copyto", str(local), self._remote(rel_path), "--retries", "5", timeout=600)
        if r.returncode != 0:
            raise RuntimeError("Upload failed: " + (r.stderr or "").strip()[-300:])
