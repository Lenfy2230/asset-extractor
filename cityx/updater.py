"""In-app updates: checks github.com/Lenfy2230/asset-extractor for a newer version and installs it.
Only the app's own files are replaced (cityx/, assets/, the scripts, README...). Your settings and Drive
connection (%APPDATA%\\CityAssetExtractor), the bundled Python and your dataset are never touched."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

from .version import VERSION

REPO = "Lenfy2230/asset-extractor"
BRANCH = "main"
ROOT = Path(__file__).resolve().parent.parent
APP_FILES = {"City Asset Extractor.pyw", "convert_to_glb.py", "01_inspect.py", "02_extract.py", "requirements.txt",
             "README.md", "CHANGELOG.md", "LICENSE", "Install City Asset Extractor.bat"}
APP_DIRS = {"cityx", "assets"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _urls():
    base = os.environ.get("CAX_UPDATE_BASE")          # for testing
    if base:
        return f"{base}/cityx/version.py", f"{base}/main.zip", f"{base}/CHANGELOG.md"
    raw = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
    return f"{raw}/cityx/version.py", f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}", f"{raw}/CHANGELOG.md"


def _get(url, timeout=20) -> bytes:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}t={int(time.time())}", headers={"User-Agent": "CityAssetExtractor-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_version(text: str) -> str:
    m = re.search(r'VERSION\s*=\s*["\']([0-9][0-9.]*)["\']', text)
    if not m:
        raise ValueError("couldn't read the version number")
    return m.group(1)


def vtuple(v: str):
    return tuple(int(x) for x in v.split(".") if x.isdigit())


def is_newer(remote: str, local: str = VERSION) -> bool:
    return vtuple(remote) > vtuple(local)


def changelog_for(text: str, since: str = VERSION, limit=12) -> str:
    """The changelog lines for versions newer than `since` ('## 2.2.0' headings)."""
    out, keep = [], False
    for line in text.splitlines():
        m = re.match(r"#+\s*v?([0-9][0-9.]*)", line)
        if m:
            keep = is_newer(m.group(1), since)
            if keep:
                out.append(f"v{m.group(1)}")
            continue
        if keep and line.strip():
            out.append(line.rstrip())
    return "\n".join(out[:limit])


def check():
    """Returns (latest_version, whats_new) — raises OSError if GitHub can't be reached."""
    v_url, _, c_url = _urls()
    latest = parse_version(_get(v_url).decode("utf-8", "replace"))
    notes = ""
    if is_newer(latest):
        try:
            notes = changelog_for(_get(c_url).decode("utf-8", "replace"))
        except Exception:
            notes = ""
    return latest, notes


def apply_update(log=print) -> str:
    """Downloads the latest version and replaces the app files. Returns the new version."""
    _, z_url, _ = _urls()
    log("Downloading update…")
    data = _get(z_url, timeout=90)
    stage = ROOT / ".update_staging"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            top = names[0].split("/")[0] + "/" if names and "/" in names[0] else ""
            for n in names:
                rel = n[len(top):] if n.startswith(top) else n
                if not rel or rel.endswith("/"):
                    continue
                parts = Path(rel).parts
                if ".." in parts or Path(rel).is_absolute():
                    continue
                if parts[0] in APP_DIRS or (len(parts) == 1 and parts[0] in APP_FILES):
                    if "__pycache__" in parts:
                        continue
                    dest = stage / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(n))
        new_version = parse_version((stage / "cityx" / "version.py").read_text(encoding="utf-8"))
        old_reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""

        # swap folders (old copy kept until the new one is in place)
        for d in APP_DIRS:
            if (stage / d).is_dir():
                old = ROOT / f".{d}_old"
                shutil.rmtree(old, ignore_errors=True)
                if (ROOT / d).exists():
                    os.replace(ROOT / d, old)
                try:
                    shutil.move(str(stage / d), str(ROOT / d))
                except Exception:
                    if old.exists():
                        os.replace(old, ROOT / d)
                    raise
                shutil.rmtree(old, ignore_errors=True)
        for f in APP_FILES:
            if (stage / f).is_file():
                shutil.copyfile(stage / f, ROOT / f)
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    new_reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8") if (ROOT / "requirements.txt").exists() else ""
    if new_reqs != old_reqs and not getattr(sys, "frozen", False):
        log("Installing new add-ons for this version…")
        exe = Path(sys.executable)
        py = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
        r = subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r",
                            str(ROOT / "requirements.txt")], capture_output=True, text=True, timeout=1800,
                           creationflags=NO_WINDOW)
        if r.returncode != 0:
            log("Some add-ons didn't install: " + (r.stderr or r.stdout).strip()[:300])
    log(f"Updated to v{new_version}.")
    return new_version


def restart():
    """Start the (new) app again, then the caller quits."""
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    subprocess.Popen([str(pyw), str(ROOT / "City Asset Extractor.pyw"), "--restarted"], cwd=str(ROOT),
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | NO_WINDOW)
