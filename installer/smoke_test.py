"""Run inside the bundled Python on the build machine: the app must open and every part must load."""
import os
import sys
import tempfile
from pathlib import Path
for _s in (sys.stdout, sys.stderr):          # Windows consoles/pipes default to cp1252; never crash on a name
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

app_dir = sys.argv[1]
sys.path.insert(0, app_dir)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["CAX_HOME"] = tempfile.mkdtemp()

from PySide6.QtWidgets import QApplication  # noqa: E402

from cityx import app as A, drive, extract, inspect, pipeline, shortcuts, updater  # noqa: E402,F401
from cityx.version import VERSION  # noqa: E402

qapp = QApplication([])
A.apply_theme(qapp)
s = A.load_settings()
s["last_update_check"] = 9e12          # no network check during the build
w = A.MainWindow(s)
w.show()
qapp.processEvents()
assert w.windowTitle().endswith(VERSION)
w.close()

# a fake game folder: the inspector must classify it, and UnityPy must load (and its native parts import)
game = Path(tempfile.mkdtemp()) / "Demo"
(game / "Demo_Data").mkdir(parents=True)
(game / "Content").mkdir()
(game / "Content" / "lot.json").write_text('{"lotSize": [2, 3], "props": [{"offset": [1, 0, 2]}]}')
import UnityPy  # noqa: E402
from UnityPy.export import Texture2DConverter  # noqa: E402,F401
import texture2ddecoder  # noqa: E402,F401
ex = extract.Extractor(str(game / "Demo_Data"), log=print)
print("units:", ex.units)
rep = Path(tempfile.mkdtemp())
inspect.inspect_game(str(game), rep, log=print)
assert (rep / "inspect_report.json").exists()
print("SMOKE TEST OK")
