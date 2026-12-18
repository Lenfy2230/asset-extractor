"""Creates 'City Asset Extractor' shortcuts in the Start menu and on the desktop (current user, no admin)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def q(s):
    return "'" + str(s).replace("'", "''") + "'"


def main():
    target = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    script = ROOT / "City Asset Extractor.pyw"
    icon = ROOT / "assets" / "icon.ico"
    ps = (
        "$ws=New-Object -ComObject WScript.Shell;"
        "$made=@();"
        "foreach($dir in @([Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('Desktop'))){"
        " $p=Join-Path $dir 'City Asset Extractor.lnk'; $s=$ws.CreateShortcut($p);"
        f" $s.TargetPath={q(target)}; $s.Arguments={q(chr(34) + str(script) + chr(34))};"
        f" $s.WorkingDirectory={q(ROOT)}; $s.IconLocation={q(icon)}; $s.Description='City Asset Extractor';"
        " $s.Save(); $made+=$p };"
        "$made -join [Environment]::NewLine"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("Couldn't create shortcuts:", (r.stderr or r.stdout).strip()[:400])
        return 1
    for line in r.stdout.splitlines():
        if line.strip():
            print("  shortcut:", line.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
