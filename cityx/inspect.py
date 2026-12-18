"""Step 1 — find anything a game already exposes in plain form before ripping compiled data:
loose models (.fbx/.obj/...), textures, Unity bundles and JSON/XML definitions (prefab-like data: sizes, footprints,
offsets, prop placements). Only reads files; never changes them."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

MODEL_EXTS = {".fbx", ".obj", ".dae", ".gltf", ".glb", ".blend", ".3ds", ".ply", ".stl", ".max", ".ma", ".mb"}
TEXTURE_EXTS = {".png", ".jpg", ".jpeg", ".tga", ".dds", ".psd", ".exr", ".bmp", ".tif", ".tiff", ".webp", ".ktx", ".hdr"}
DATA_EXTS = {".json", ".xml", ".yaml", ".yml", ".txt", ".csv", ".ini", ".cfg", ".toml", ".lua", ".prefab", ".asset",
             ".mat", ".meta", ".cs"}
ARCHIVE_EXTS = {".zip", ".7z", ".rar", ".pak", ".tar", ".gz"}
UNITY_EXTS = {".bundle", ".unity3d", ".assets", ".ab", ".resource", ".ress", ".resS"}
MAGIC = [(b"UnityFS", "unity-bundle"), (b"UnityWeb", "unity-bundle"), (b"UnityRaw", "unity-bundle"),
         (b"UnityArchive", "unity-bundle"), (b"glTF", "model"), (b"Kaydara FBX Binary", "model"),
         (b"\x89PNG", "texture"), (b"DDS ", "texture"), (b"PK\x03\x04", "archive"), (b"7z\xbc\xaf", "archive")]
SPATIAL_KEYS = re.compile(r"(size|width|depth|height|length|footprint|lot|plot|tile|grid|bounds|extent|offset|position|"
                          r"pos|rotation|rot|scale|anchor|pivot|origin|entrance|road|prop|mesh|model|prefab|lod)", re.I)


def classify(p: Path):
    ext = p.suffix.lower()
    try:
        with open(p, "rb") as fh:
            head = fh.read(20)
    except OSError:
        head = b""
    for magic, kind in MAGIC:
        if head.startswith(magic):
            return kind
    if ext in MODEL_EXTS:
        return "model"
    if ext in TEXTURE_EXTS:
        return "texture"
    if ext in UNITY_EXTS or p.suffix in UNITY_EXTS:
        return "unity-bundle"
    if ext in ARCHIVE_EXTS:
        return "archive"
    if ext in DATA_EXTS:
        return "data"
    if re.fullmatch(r"(level\d+|sharedassets\d+\.assets|resources\.assets|globalgamemanagers.*|data\.unity3d)", p.name, re.I):
        return "unity-serialized"
    return "other"


def _key_paths(obj, prefix="", out=None, depth=0):
    out = out if out is not None else Counter()
    if depth > 6:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            out[path] += 1
            _key_paths(v, path, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:50]:
            _key_paths(v, prefix + "[]", out, depth + 1)
    return out


def inspect_json(p: Path):
    try:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        data = json.loads(text)
    except Exception as e:
        return {"file": str(p), "parse_error": str(e)[:120]}
    paths = _key_paths(data)
    spatial = sorted({k for k in paths if SPATIAL_KEYS.search(k.split(".")[-1].replace("[]", ""))})
    return {"file": str(p), "top_level": (list(data)[:25] if isinstance(data, dict) else f"list[{len(data)}]"),
            "keys": len(paths), "spatial_keys": spatial[:60], "looks_like_definitions": bool(spatial)}


def inspect_xml(p: Path):
    try:
        import xml.etree.ElementTree as ET
        root = ET.parse(p).getroot()
    except Exception as e:
        return {"file": str(p), "parse_error": str(e)[:120]}
    tags = Counter(el.tag for el in root.iter())
    attrs = Counter(a for el in root.iter() for a in el.attrib)
    names = set(tags) | set(attrs)
    spatial = sorted(n for n in names if SPATIAL_KEYS.search(str(n)))
    return {"file": str(p), "root": root.tag, "tags": dict(tags.most_common(15)), "spatial_keys": spatial[:60],
            "looks_like_definitions": bool(spatial)}


def find_data_dir(game_dir: Path):
    hits = sorted(game_dir.glob("*_Data"))
    return hits[0] if hits else None


def inspect_game(game_dir, out_dir=None, log=print, folders=("Content", "Modding")):
    game_dir = Path(game_dir)
    report = {"game_dir": str(game_dir), "folders": {}, "definitions": [], "summary": {}}
    rows = []
    data_dir = find_data_dir(game_dir)
    targets = [game_dir / f for f in folders if (game_dir / f).is_dir()]
    if data_dir and (data_dir / "StreamingAssets").is_dir():
        targets.append(data_dir / "StreamingAssets")
    if not targets:
        log(f"No Content/, Modding/ or StreamingAssets folders found in {game_dir}.")
    totals = Counter()
    for t in targets:
        kinds, sizes, exts = Counter(), Counter(), Counter()
        for p in t.rglob("*"):
            if not p.is_file():
                continue
            k = classify(p)
            size = p.stat().st_size
            kinds[k] += 1
            sizes[k] += size
            exts[p.suffix.lower() or "(none)"] += 1
            rows.append({"folder": t.name, "path": str(p.relative_to(game_dir)), "kind": k, "bytes": size})
            if k == "data" and p.suffix.lower() == ".json" and size < 50_000_000:
                report["definitions"].append(inspect_json(p))
            elif k == "data" and p.suffix.lower() == ".xml" and size < 50_000_000:
                report["definitions"].append(inspect_xml(p))
        totals.update(kinds)
        report["folders"][str(t.relative_to(game_dir))] = {
            "files": dict(kinds), "megabytes": {k: round(v / 1e6, 2) for k, v in sizes.items()},
            "extensions": dict(exts.most_common(20))}
    if data_dir:
        files = [p for p in data_dir.iterdir() if p.is_file()]
        report["unity_data"] = {"folder": data_dir.name, "files": len(files),
                                "megabytes": round(sum(p.stat().st_size for p in files) / 1e6, 1),
                                "serialized": sorted(p.name for p in files if classify(p) in ("unity-serialized", "unity-bundle"))[:200]}
    defs = [d for d in report["definitions"] if d.get("looks_like_definitions")]
    report["summary"] = {
        "loose_models": totals["model"], "loose_textures": totals["texture"], "unity_bundles": totals["unity-bundle"],
        "data_files": totals["data"], "definition_files_with_spatial_keys": len(defs),
        "advice": _advice(totals, defs, data_dir)}
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "inspect_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        with open(out / "inventory.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["folder", "path", "kind", "bytes"])
            w.writeheader()
            w.writerows(rows)
    for line in _pretty(report):
        log(line)
    return report


def _advice(totals, defs, data_dir):
    tips = []
    if totals["model"]:
        tips.append(f"{totals['model']} loose model files are already exposed — convert them directly with convert_to_glb.py.")
    if defs:
        tips.append(f"{len(defs)} definition files contain size/position-type keys — likely building/lot/prop definitions; "
                    "copy them into the dataset as-is.")
    if totals["unity-bundle"]:
        tips.append(f"{totals['unity-bundle']} Unity bundles found outside the main data — the extractor reads them too.")
    if data_dir:
        tips.append(f"Compiled assets live in {data_dir.name} — run the extract step on it.")
    return tips


def _pretty(r):
    yield f"Inspected {r['game_dir']}"
    for name, f in r["folders"].items():
        parts = ", ".join(f"{v} {k}" for k, v in sorted(f["files"].items(), key=lambda x: -x[1]))
        yield f"  {name}: {parts or 'empty'}"
    if r.get("unity_data"):
        u = r["unity_data"]
        yield f"  {u['folder']}: {u['files']} files, {u['megabytes']} MB"
    for d in [d for d in r["definitions"] if d.get("looks_like_definitions")][:10]:
        yield f"  definitions: {Path(d['file']).name} → {', '.join(d['spatial_keys'][:8])}"
    for tip in r["summary"]["advice"]:
        yield f"  → {tip}"
