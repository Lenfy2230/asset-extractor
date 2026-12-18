"""Step 2 (fully free, scriptable) — dump meshes (.obj), their textures (.png), material pairing and prefab / scene
layout metadata (.json/.jsonl) from a Unity game's compiled data with UnityPy.

    python 02_extract.py "C:\\...\\Citystate Metropolis_Data" --out raw_dump [--all-textures] [--no-separate]

Output, one folder per Unity file:
    <file>/meshes/*.obj        <file>/textures/*.png      <file>/pairing.json
    <file>/prefabs/*.json      <file>/scenes/<file>.jsonl
Then run step 3:  blender --background --python convert_to_glb.py -- --input raw_dump --output glb_out"""
import argparse
import sys
import time
from pathlib import Path
for _s in (sys.stdout, sys.stderr):          # Windows consoles/pipes default to cp1252; never crash on a name
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cityx.extract import Extractor  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("data_dir", help="the game's …_Data folder (or any folder / bundle file)")
ap.add_argument("--out", default="raw_dump")
ap.add_argument("--all-textures", action="store_true", help="also export every texture, not just ones meshes use")
ap.add_argument("--no-separate", action="store_true", help="don't cut static-batched objects out of combined meshes")
ap.add_argument("--no-layout", action="store_true", help="skip prefab/scene metadata")
a = ap.parse_args()
t = time.time()
ex = Extractor(a.data_dir, separate_static=not a.no_separate)
for i, unit in enumerate(ex.units, 1):
    counts = ex.export_unit(unit, Path(a.out) / unit, layout=not a.no_layout, all_textures=a.all_textures)
    print(f"[{i}/{len(ex.units)}] {unit}: " + (", ".join(f"{v} {k}" for k, v in counts.items() if v) or "nothing"))
print(f"Done in {time.time() - t:.0f}s → {Path(a.out).resolve()}")
