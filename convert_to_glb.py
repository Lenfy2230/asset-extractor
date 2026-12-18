"""Headless Blender batch converter: meshes (.fbx / .obj / .glb / .gltf / .dae) -> clean .glb + manifest.

    blender --background --factory-startup --python convert_to_glb.py -- --input RAW_DIR --output GLB_DIR [options]

What it does for every mesh file found (recursively) under --input:
  1. imports it into an empty scene
  2. pairs it with its textures: first from pairing.json (written by the extractor: exact material links), then
     from textures already referenced by the file, then by name matching (house_01 -> house_01_D.png / _N.png)
  3. applies transforms, optionally rescales, and moves the origin to the bottom-centre (or centre) of the model
  4. exports a .glb (textures embedded, Y-up like Unity / glTF)
  5. appends a line to manifest.jsonl: bounding-box size x/y/z (metres, Y-up), triangles, textures used, source

Options:
  --input DIR            folder with meshes (searched recursively)        [required]
  --output DIR           where .glb files + manifest.jsonl go             [required]
  --textures DIR         extra folder(s) to search for textures (repeatable)
  --origin MODE          bottom | center | keep                           [bottom]
  --scale X              multiply size by X (e.g. 0.01 for centimetre FBX) [1.0]
  --auto-cm              if a model is > 2000 units across, assume centimetres and scale by 0.01
  --overwrite            redo models whose .glb already exists
  --min-tris N           skip models with fewer triangles                  [1]
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
for _s in (sys.stdout, sys.stderr):          # Windows consoles/pipes default to cp1252; never crash on a name
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import bpy
from mathutils import Vector

MESH_EXTS = {".fbx", ".obj", ".glb", ".gltf", ".dae"}
TEX_EXTS = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".tif", ".tiff", ".dds", ".webp", ".exr"}
DIFFUSE_HINTS = ("_d", "_diff", "_diffuse", "_albedo", "_basecolor", "_base_color", "_color", "_col", "_c",
                 "_maintex", "_basemap", "_tex", "")
NORMAL_HINTS = ("_n", "_nrm", "_norm", "_normal", "_normalmap", "_bump", "_bumpmap", "_nm")


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser(description="Batch-convert meshes to GLB with Blender")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--textures", action="append", default=[])
    ap.add_argument("--origin", choices=["bottom", "center", "keep"], default="bottom")
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--auto-cm", action="store_true")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--min-tris", type=int, default=1)
    return ap.parse_args(argv)


# ------------------------------------------------------------------ textures
def norm_key(name: str) -> str:
    s = re.sub(r"__[\w-]+$", "", Path(name).stem)          # drop the extractor's "__<uid>" suffix
    return re.sub(r"[^a-z0-9]", "", s.lower())


class TextureIndex:
    def __init__(self, folders):
        self.by_name = {}
        self.by_key = {}
        for folder in folders:
            for p in Path(folder).rglob("*"):
                if p.suffix.lower() in TEX_EXTS and p.is_file():
                    self.by_name.setdefault(p.name.lower(), p)
                    self.by_key.setdefault(norm_key(p.name), []).append(p)

    def get(self, filename):
        return self.by_name.get(Path(filename).name.lower()) if filename else None

    def guess(self, base: str, kind: str):
        """Name matching: model 'house_01' -> 'house_01_D.png' / 'house_01_N.png'."""
        stem = re.sub(r"__[\w-]+$", "", base)
        hints = DIFFUSE_HINTS if kind == "diffuse" else NORMAL_HINTS
        for h in hints:
            hit = self.by_key.get(re.sub(r"[^a-z0-9]", "", (stem + h).lower()))
            if hit:
                if kind == "diffuse" and any(norm_key(hit[0].name).endswith(re.sub(r"[^a-z0-9]", "", n)) for n in NORMAL_HINTS if n):
                    continue
                return hit[0]
        return None


# ------------------------------------------------------------------ blender helpers
def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_file(path: Path):
    ext = path.suffix.lower()
    if ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path), use_image_search=True)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif ext == ".dae":
        bpy.ops.wm.collada_import(filepath=str(path))


def mesh_objects():
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]


def world_bbox(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    if not pts:
        return Vector((0, 0, 0)), Vector((0, 0, 0))
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def existing_textures(objs):
    """Image textures the imported file already references and that actually loaded."""
    found = {}
    for o in objs:
        for slot in o.material_slots:
            m = slot.material
            if not m or not m.use_nodes:
                continue
            for n in m.node_tree.nodes:
                if n.type == "TEX_IMAGE" and n.image and n.image.has_data:
                    is_normal = any(l.to_node.type == "NORMAL_MAP" for out in n.outputs for l in out.links)
                    found.setdefault("normal" if is_normal else "diffuse", n.image.filepath)
    return found


def build_material(name, diffuse: Path, normal: Path):
    mat = bpy.data.materials.new(name=name[:60])
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    if diffuse:
        img = bpy.data.images.load(str(diffuse), check_existing=True)
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = img
        t.location = (-500, 250)
        nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
        if img.depth == 32 and img.alpha_mode != "NONE":
            nt.links.new(t.outputs["Alpha"], bsdf.inputs["Alpha"])
    if normal:
        img = bpy.data.images.load(str(normal), check_existing=True)
        img.colorspace_settings.name = "Non-Color"
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = img
        t.location = (-700, -200)
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.location = (-300, -200)
        nt.links.new(t.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def assign_material(objs, mat):
    for o in objs:
        if not o.material_slots:
            o.data.materials.append(mat)
        else:
            for s in o.material_slots:
                s.material = mat


def normalise(objs, origin, scale, auto_cm):
    """Apply transforms, scale, and put the origin at the bottom-centre (or centre)."""
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    mn, mx = world_bbox(objs)
    size = mx - mn
    applied = scale
    if auto_cm and max(size) * scale > 2000:
        applied = scale * 0.01
    if applied != 1.0:
        for o in objs:
            o.matrix_world = o.matrix_world.copy()
            o.scale = (o.scale[0] * applied, o.scale[1] * applied, o.scale[2] * applied)
            o.location = o.location * applied
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        mn, mx = world_bbox(objs)
    target = Vector((0, 0, 0))
    if origin != "keep":
        target = Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z if origin == "bottom" else (mn.z + mx.z) / 2))
        for o in objs:
            o.location = o.location - target
        bpy.ops.object.transform_apply(location=True, rotation=False, scale=False)
        mn, mx = world_bbox(objs)
    return mn, mx, applied, target


def export_glb(path: Path):
    kw = dict(filepath=str(path), export_format="GLB", use_selection=False, export_yup=True, export_apply=True)
    try:
        bpy.ops.export_scene.gltf(**kw, export_image_format="AUTO")
    except TypeError:
        bpy.ops.export_scene.gltf(**kw)


# ------------------------------------------------------------------ main
def main():
    args = parse_args()
    src, dst = Path(args.input), Path(args.output)
    dst.mkdir(parents=True, exist_ok=True)
    tex_dirs = [src] + [Path(t) for t in args.textures]
    texidx = TextureIndex(tex_dirs)
    pairing = {}
    for pj in src.rglob("pairing.json"):
        try:
            for v in json.loads(pj.read_text(encoding="utf-8")).values():
                pairing[v["obj"].lower()] = v
        except Exception as e:
            print(f"[convert] couldn't read {pj}: {e}")
    files = sorted(p for p in src.rglob("*") if p.suffix.lower() in MESH_EXTS and p.is_file())
    print(f"[convert] {len(files)} mesh files, {len(texidx.by_name)} textures, {len(pairing)} exact pairings")
    manifest = open(dst / "manifest.jsonl", "a", encoding="utf-8")
    done = skipped = failed = 0
    for i, f in enumerate(files, 1):
        out = dst / (f.stem + ".glb")
        if out.exists() and not args.overwrite:
            skipped += 1
            continue
        t0 = time.time()
        try:
            reset_scene()
            import_file(f)
            objs = mesh_objects()
            if not objs:
                raise RuntimeError("no mesh in file")
            tris = sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in objs)
            if tris < args.min_tris:
                skipped += 1
                continue
            pair = pairing.get(f.name.lower(), {})
            diffuse = texidx.get(pair.get("diffuse")) or None
            normal = texidx.get(pair.get("normal")) or None
            how = "pairing.json" if (diffuse or normal) else None
            have = existing_textures(objs)
            if not (diffuse or normal) and have:
                how = "embedded"
            else:
                if not diffuse:
                    diffuse = texidx.guess(f.stem, "diffuse")
                    how = how or ("name match" if diffuse else None)
                if not normal:
                    normal = texidx.guess(f.stem, "normal")
                if diffuse or normal:
                    assign_material(objs, build_material(pair.get("material") or f.stem, diffuse, normal))
            mn, mx, applied, shift = normalise(objs, args.origin, args.scale, args.auto_cm)
            export_glb(out)
            size = mx - mn
            rec = {
                "glb": out.name, "source": str(f.relative_to(src)).replace("\\", "/"),
                "mesh_uid": pair.get("uid"), "name": pair.get("mesh") or f.stem,
                # glTF / Unity are Y-up: x = width, y = height, z = depth (metres if the source was)
                "bbox": {"x": round(size.x, 5), "y": round(size.z, 5), "z": round(size.y, 5)},
                "bbox_min": [round(mn.x, 5), round(mn.z, 5), round(-mx.y, 5)],
                "bbox_max": [round(mx.x, 5), round(mx.z, 5), round(-mn.y, 5)],
                "triangles": tris, "objects": len(objs), "origin": args.origin, "scale_applied": applied,
                # where the original pivot went: original_point = glb_point + origin_shift (glTF axes; Unity = mirror x)
                "origin_shift": [round(shift.x, 6), round(shift.z, 6), round(-shift.y, 6)],
                "textures": {"diffuse": Path(diffuse).name if diffuse else Path(have.get("diffuse", "")).name or None,
                             "normal": Path(normal).name if normal else Path(have.get("normal", "")).name or None,
                             "matched_by": how},
                "static_batch_piece": bool(pair.get("separated_from_static_batch")),
                "seconds": round(time.time() - t0, 2),
            }
            manifest.write(json.dumps(rec, ensure_ascii=False) + "\n")
            manifest.flush()
            done += 1
        except Exception as e:
            failed += 1
            manifest.write(json.dumps({"source": str(f.relative_to(src)).replace("\\", "/"), "error": str(e)[:300]}) + "\n")
            print(f"[convert] FAILED {f.name}: {e}")
        if i % 25 == 0 or i == len(files):
            print(f"[convert] progress {i}/{len(files)}", flush=True)
    manifest.close()
    print(f"[convert] done: {done} converted, {skipped} skipped, {failed} failed")


if __name__ == "__main__":
    main()
