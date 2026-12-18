"""The whole job, batch by batch, so your laptop only ever holds one batch:

    inspect → for each Unity file: extract (UnityPy) → convert (Blender) → upload → delete local copy → next

Progress is remembered: if you stop or the PC restarts, running again continues with the next unfinished file."""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .drive import NO_WINDOW
from .extract import Extractor, safe
from .inspect import find_data_dir, inspect_game

ROOT = Path(__file__).resolve().parent.parent
CONVERT_SCRIPT = ROOT / "convert_to_glb.py"


def find_blender():
    """Newest Blender on this PC (Program Files, Steam, or PATH)."""
    cands = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            if base:
                cands += glob.glob(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe"))
        cands += glob.glob(os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                                        "Steam", "steamapps", "common", "Blender", "blender.exe"))
        cands += glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Blender*", "*", "blender.exe"))
    w = shutil.which("blender")
    if w:
        cands.append(w)

    def ver(p):
        m = re.search(r"Blender\s*(\d+)\.(\d+)", p)
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    cands = [c for c in cands if Path(c).exists()]
    return max(cands, key=ver) if cands else None


def blender_command(blender: str):
    """How to run the converter. A Python with the 'bpy' module also works (used for testing)."""
    if blender.lower().endswith(("python", "python.exe", "python3")):
        return [blender, str(CONVERT_SCRIPT)]
    return [blender, "--background", "--factory-startup", "--python", str(CONVERT_SCRIPT)]


class Job:
    def __init__(self, cfg, log, progress, stop: threading.Event, state_dir: Path):
        self.cfg, self.log, self.progress, self.stop = cfg, log, progress, stop
        self.state_dir = Path(state_dir)
        self.proc = None

    # -------- state (resume)
    def _state_path(self, dest_desc):
        key = safe(f"{Path(self.cfg.game_dir).name}_{dest_desc}", 120)
        return self.state_dir / f"progress_{key}.json"

    def run(self):
        cfg = self.cfg
        game = Path(cfg.game_dir)
        data_dir = Path(cfg.data_dir) if getattr(cfg, "data_dir", "") else find_data_dir(game)
        if data_dir is None or not data_dir.is_dir():
            self.log(f"Couldn't find a *_Data folder in {game}. Pick the game's main folder.")
            return None
        dest = cfg.destination
        game_name = safe(game.name, 80)
        staging = Path(cfg.staging_dir) / game_name
        staging.mkdir(parents=True, exist_ok=True)
        state_path = self._state_path(dest.describe())
        state = json.loads(state_path.read_text()) if state_path.exists() and not cfg.restart else {}
        done_units = set(state.get("done", []))
        totals = state.get("totals", {})

        # 1) inspect
        self.progress("Inspecting the game folder…", 0, 1)
        rep_dir = staging / "_report"
        inspect_game(game, rep_dir, log=self.log)
        for name in ("inspect_report.json", "inventory.csv"):
            dest.put_file(rep_dir / name, f"{game_name}/report/{name}")
        if cfg.copy_definitions:
            self._copy_exposed(game, staging, dest, game_name)

        # 2) open the Unity data once
        if self.stop.is_set():
            return None
        self.progress("Reading the game's Unity files…", 0, 1)
        ex = Extractor(data_dir, log=self.log, stop=self.stop, separate_static=cfg.separate_static)
        units = [u["unit"] for u in ex.unit_summary()
                 if (u["meshes"] or u["gameobjects"] or (cfg.raw_textures and u["textures"]))]
        todo = [u for u in units if u not in done_units]
        self.log(f"{len(units)} files with content · {len(units) - len(todo)} already done · {len(todo)} to go.")
        manifest_all = staging / "manifest.jsonl"
        blender = cfg.blender_path if cfg.meshes else None

        for i, unit in enumerate(todo):
            if self.stop.is_set():
                self.log("Stopped — run again to continue from here.")
                break
            label = f"[{i + 1}/{len(todo)}] {unit}"
            self.progress(f"{label}: extracting…", i, len(todo))
            batch = staging / unit
            shutil.rmtree(batch, ignore_errors=True)
            raw, out = batch / "raw", batch / "out"
            try:
                counts = ex.export_unit(unit, raw, meshes=cfg.meshes, layout=cfg.layout, all_textures=cfg.raw_textures)
                self.log(f"{label}: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items() if v) or "nothing")
                if self.stop.is_set():
                    break
                # convert
                if cfg.meshes and (raw / "meshes").is_dir() and any((raw / "meshes").iterdir()):
                    self.progress(f"{label}: converting to GLB…", i, len(todo))
                    self._blender(blender, raw, out / "glb", label, i, len(todo))
                    mf = out / "glb" / "manifest.jsonl"
                    if mf.exists():
                        lines = mf.read_text(encoding="utf-8")
                        with open(manifest_all, "a", encoding="utf-8") as f:
                            f.write(lines)
                        (out / "manifests").mkdir(parents=True, exist_ok=True)
                        shutil.move(str(mf), out / "manifests" / f"{unit}.jsonl")
                        ok = sum(1 for ln in lines.splitlines() if '"glb"' in ln)
                        totals["glb"] = totals.get("glb", 0) + ok
                for sub, target in (("prefabs", "prefabs"), ("scenes", "scenes"), ("textures_all", "textures")):
                    if (raw / sub).is_dir():
                        shutil.move(str(raw / sub), out / target)
                if cfg.keep_raw and (raw / "meshes").is_dir():
                    shutil.move(str(raw / "meshes"), out / "raw_obj" / unit)
                    if (raw / "pairing.json").exists():
                        shutil.move(str(raw / "pairing.json"), out / "raw_obj" / unit / "pairing.json")
                for k, v in counts.items():
                    totals[k] = totals.get(k, 0) + v
                # upload / move
                if out.is_dir():
                    self.progress(f"{label}: saving to {dest.describe()}…", i, len(todo))
                    n = dest.put_dir(out, game_name, progress=lambda f, i=i: self.progress(
                        f"{label}: saving to {dest.describe()}… {int(f * 100)}%", i + f * 0.99, len(todo)), log=self.log)
                    totals["files_saved"] = totals.get("files_saved", 0) + n
                shutil.rmtree(batch, ignore_errors=True)
                done_units.add(unit)
                state = {"done": sorted(done_units), "totals": totals, "updated": time.strftime("%Y-%m-%d %H:%M")}
                state_path.parent.mkdir(parents=True, exist_ok=True)
                state_path.write_text(json.dumps(state, indent=1))
                if manifest_all.exists():
                    dest.put_file(manifest_all, f"{game_name}/manifest.jsonl")
            except Exception as e:
                if self.stop.is_set():
                    self.log("Stopped — run again to continue from here.")
                    break
                self.log(f"{label}: ✗ {str(e)[:300]} (skipped; it'll be retried next run)")
                totals["failed_files"] = totals.get("failed_files", 0) + 1
                shutil.rmtree(batch, ignore_errors=True)

        index = {"game": game.name, "data_folder": data_dir.name, "destination": dest.describe(),
                 "done_files": sorted(done_units), "remaining": [u for u in units if u not in done_units],
                 "totals": totals, "settings": {k: v for k, v in vars(cfg).items() if isinstance(v, (str, int, float, bool))},
                 "coordinates": "GLB/glTF: right-handed, Y-up, metres. Unity = glTF with x mirrored. "
                                "Layout JSON (prefabs/, scenes/) is in Unity's own axes. "
                                "original_point = glb_point + manifest.origin_shift.",
                 "updated": time.strftime("%Y-%m-%d %H:%M")}
        ip = staging / "dataset_index.json"
        ip.write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
        dest.put_file(ip, f"{game_name}/dataset_index.json")
        self.progress("Done", 1, 1)
        left = len(index["remaining"])
        self.log(f"Finished: {totals.get('glb', 0)} GLB models, {totals.get('prefabs', 0)} prefabs, "
                 f"{totals.get('scene_objects', 0)} placed scene objects saved to {dest.describe()}."
                 + (f" {left} file(s) still to do — click Start again." if left else ""))
        return index

    def _copy_exposed(self, game, staging, dest, game_name):
        """Loose models / definitions in Content/ and Modding/ go into the dataset untouched (copied, not moved)."""
        tmp = staging / "_exposed"
        shutil.rmtree(tmp, ignore_errors=True)
        n = 0
        for folder in ("Content", "Modding"):
            src = game / folder
            if not src.is_dir():
                continue
            for p in src.rglob("*"):
                if p.is_file() and p.suffix.lower() in {".json", ".xml", ".yaml", ".yml", ".csv", ".txt", ".fbx", ".obj",
                                                        ".mtl", ".gltf", ".glb", ".png", ".jpg", ".jpeg", ".tga", ".dds"}:
                    t = tmp / folder / p.relative_to(src)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, t)
                    n += 1
        if n:
            self.log(f"Copying {n} exposed files from Content/Modding into the dataset…")
            dest.put_dir(tmp, f"{game_name}/exposed", log=self.log)
        shutil.rmtree(tmp, ignore_errors=True)

    def _blender(self, blender, raw, out, label, i, n):
        if not blender:
            raise RuntimeError("Blender wasn't found — install it (free, blender.org) or pick blender.exe in the app.")
        cmd = blender_command(blender) + ["--", "--input", str(raw), "--output", str(out),
                                          "--origin", self.cfg.origin]
        if self.cfg.auto_cm:
            cmd.append("--auto-cm")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     creationflags=NO_WINDOW, encoding="utf-8", errors="replace")
        last = ""
        for line in self.proc.stdout:
            if self.stop.is_set():
                self.proc.terminate()
                break
            if line.startswith("[convert]"):
                last = line.strip()
                m = re.search(r"progress (\d+)/(\d+)", line)
                if m:
                    a, b = int(m.group(1)), int(m.group(2))
                    self.progress(f"{label}: converting to GLB… {a}/{b}", i + 0.6 * a / max(b, 1), n)
                elif "FAILED" in line or "done:" in line:
                    self.log("  " + line.strip()[10:])
        self.proc.wait()
        if self.proc.returncode not in (0, None) and not self.stop.is_set():
            raise RuntimeError(f"Blender stopped with an error ({last[:200]})")
