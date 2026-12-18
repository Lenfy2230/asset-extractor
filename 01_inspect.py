"""Step 1 — check what Content/, Modding/ and StreamingAssets already expose (loose .fbx/.obj, textures, bundles,
JSON/XML definitions with size/position keys) before ripping compiled data.

    python 01_inspect.py "C:\\...\\Citystate Metropolis" [--out report_folder]

Writes inspect_report.json (summary + definition-file key analysis) and inventory.csv (every file + kind)."""
import argparse
import sys
from pathlib import Path
for _s in (sys.stdout, sys.stderr):          # Windows consoles/pipes default to cp1252; never crash on a name
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cityx.inspect import inspect_game  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("game_dir")
ap.add_argument("--out", default="inspect_output")
a = ap.parse_args()
inspect_game(a.game_dir, a.out)
print(f"\nReport: {Path(a.out).resolve() / 'inspect_report.json'}")
