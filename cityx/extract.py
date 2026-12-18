"""Read a Unity game's compiled data with UnityPy (MIT, open source) and export, per source file ("unit"):

  meshes/<name>__<uid>.obj        every Mesh, as OBJ
  textures/<name>__<uid>.png      the textures those meshes' materials use (copied into each batch that needs them)
  pairing.json                    mesh uid -> {diffuse, normal, material} for the Blender step
  prefabs/<name>__<uid>.json      every root GameObject in prefab/resource files: full hierarchy with local
                                  transforms, mesh refs, colliders, script names, world bounds and footprint
  scenes/<file>.jsonl             one line per root object placed in a scene (layout data: where things stand)

Every batch is self-contained, so it can be converted, uploaded and deleted before the next one starts.
Nothing here modifies the game files: they are only read."""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

DIFFUSE_SLOTS = ("_MainTex", "_BaseMap", "_BaseColorMap", "_Albedo", "_AlbedoMap", "_DiffuseMap", "_Diffuse",
                 "_MainTexture", "_BaseTex", "_ColorMap")
NORMAL_SLOTS = ("_BumpMap", "_NormalMap", "_Normal", "_NormalTex", "_DetailNormalMap")
SCENE_FILE = re.compile(r"(^|_)level\d+$|\.unity$|buildplayer-", re.I)


# ------------------------------------------------------------------ helpers
def safe(name: str, n=60) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name or "").strip(" ._")
    s = re.sub(r"\s+", "_", s)
    return (s[:n] or "unnamed").rstrip("._")


def file_code(assets_file) -> str:
    """Short, unique name for the file an object lives in. Files inside a bundle get the bundle's name in front,
    because different bundles often contain files with the same names (level0, sharedassets0, CAB-…)."""
    stem = safe(Path(getattr(assets_file, "name", "") or "file").stem, 40) or "file"
    parent = getattr(assets_file, "parent", None)
    if parent is not None and type(parent).__name__ in ("BundleFile", "WebFile"):
        b = safe(Path(getattr(parent, "name", "") or "").stem, 30)
        if b and b.lower() != stem.lower():
            return f"{b}_{stem}"
    return stem


def uid_of(reader) -> str:
    return f"{file_code(reader.assets_file)}-{reader.path_id}"


def _deref(pptr):
    """PPtr -> ObjectReader, or None (null pointer / missing file)."""
    try:
        if pptr is None or not getattr(pptr, "m_PathID", 0):
            return None
        return pptr.deref()
    except Exception:
        return None


def _parse(reader):
    try:
        return reader.parse_as_object()
    except Exception:
        return None


def _vec(v):
    return [float(v.x), float(v.y), float(v.z)] if v is not None else [0.0, 0.0, 0.0]


def _quat(q):
    return [float(q.x), float(q.y), float(q.z), float(q.w)]


def _quat_to_euler_deg(q):
    """Unity order (Z, X, Y) is close enough for metadata; returns [x, y, z] degrees."""
    x, y, z, w = q
    sinr = 2 * (w * x + y * z)
    cosr = 1 - 2 * (x * x + y * y)
    ex = math.degrees(math.atan2(sinr, cosr))
    sinp = max(-1.0, min(1.0, 2 * (w * y - z * x)))
    ey = math.degrees(math.asin(sinp))
    siny = 2 * (w * z + x * y)
    cosy = 1 - 2 * (y * y + z * z)
    ez = math.degrees(math.atan2(siny, cosy))
    return [round(ex, 4), round(ey, 4), round(ez, 4)]


def _trs(pos, rot, scl):
    x, y, z, w = rot
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * np.array(scl)
    m[:3, 3] = pos
    return m


def _aabb_corners(center, extent):
    c, e = np.array(center), np.array(extent)
    return np.array([c + e * np.array([sx, sy, sz]) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])


def _texenvs(mat):
    try:
        envs = mat.m_SavedProperties.m_TexEnvs
    except Exception:
        return []
    out = []
    for item in envs or []:
        if isinstance(item, tuple):
            name, env = item
        else:
            name, env = getattr(item, "first", None), getattr(item, "second", None)
        name = getattr(name, "name", name)
        if env is not None and name:
            out.append((str(name), env.m_Texture))
    return out


def _components(go):
    """[(type_name, reader)] for a GameObject, old (tuple) and new (ComponentPair) layouts."""
    out = []
    for c in getattr(go, "m_Component", None) or getattr(go, "m_Components", None) or []:
        pptr = c[1] if isinstance(c, tuple) else getattr(c, "component", c)
        r = _deref(pptr)
        if r is not None:
            out.append((r.type.name, r))
    return out


# ------------------------------------------------------------------ the extractor
class Extractor:
    def __init__(self, data_dir, log=print, stop=None, separate_static=True, skip_combined=True):
        import UnityPy
        self.separate_static = separate_static
        self.skip_combined = skip_combined
        self.log = log
        self.stop = stop
        self.data_dir = Path(data_dir)
        log(f"Reading Unity data in {self.data_dir} … (this can take a while for big games)")
        self.env = UnityPy.load(str(self.data_dir))
        self.by_unit = defaultdict(list)
        for o in self.env.objects:
            self.by_unit[file_code(o.assets_file)].append(o)
        self.units = sorted(self.by_unit, key=lambda u: (not SCENE_FILE.search(u), u))
        self.container = {}
        try:
            for path, ptr in self.env.container.items():
                r = ptr.deref() if hasattr(ptr, "deref") else ptr
                self.container[uid_of(r)] = path
        except Exception:
            pass
        log(f"Found {len(self.env.objects)} objects in {len(self.units)} file(s).")
        self._world_cache = {}
        self._handler_cache = {}
        self.separated = {}           # renderer uid -> info about its own slice of a static-batched mesh
        self.sep_by_unit = defaultdict(list)
        self._build_mesh_material_index()

    # -------- global index: which materials (and so textures) each mesh is drawn with
    def _build_mesh_material_index(self):
        self.mesh_materials = defaultdict(list)          # mesh uid -> [material reader]
        n = 0
        for o in self.env.objects:
            if o.type.name not in ("MeshFilter",):
                continue
            mf = _parse(o)
            if mf is None:
                continue
            mesh_r = _deref(getattr(mf, "m_Mesh", None))
            go_r = _deref(getattr(mf, "m_GameObject", None))
            go = _parse(go_r) if go_r else None
            if mesh_r is None or go is None:
                continue
            for t, comp_r in _components(go):
                if t == "MeshRenderer":
                    rend = _parse(comp_r)
                    sbi = getattr(rend, "m_StaticBatchInfo", None)
                    if self.separate_static and sbi is not None and getattr(sbi, "subMeshCount", 0):
                        self._register_static_piece(comp_r, rend, go_r, go, mesh_r, sbi)
                        continue
                    for mp in getattr(rend, "m_Materials", []) or []:
                        mr = _deref(mp)
                        if mr is not None and all(uid_of(mr) != uid_of(x) for x in self.mesh_materials[uid_of(mesh_r)]):
                            self.mesh_materials[uid_of(mesh_r)].append(mr)
                            n += 1
        for o in self.env.objects:
            if o.type.name != "SkinnedMeshRenderer":
                continue
            smr = _parse(o)
            mesh_r = _deref(getattr(smr, "m_Mesh", None)) if smr else None
            if mesh_r is None:
                continue
            for mp in getattr(smr, "m_Materials", []) or []:
                mr = _deref(mp)
                if mr is not None:
                    self.mesh_materials[uid_of(mesh_r)].append(mr)
                    n += 1
        self.log(f"Linked {len(self.mesh_materials)} meshes to their materials.")
        if self.separated:
            self.log(f"Separated {len(self.separated)} objects out of Unity's combined (static-batched) meshes.")

    # -------- static batching: cut each object's own piece back out of the combined mesh (free)
    def world_matrix(self, t_reader):
        uid = uid_of(t_reader)
        if uid in self._world_cache:
            return self._world_cache[uid]
        t = _parse(t_reader)
        if t is None:
            return np.eye(4)
        m = _trs(_vec(t.m_LocalPosition), _quat(t.m_LocalRotation), _vec(t.m_LocalScale))
        fr = _deref(getattr(t, "m_Father", None))
        if fr is not None:
            m = self.world_matrix(fr) @ m
        self._world_cache[uid] = m
        return m

    def _handler(self, mesh_r):
        uid = uid_of(mesh_r)
        if uid not in self._handler_cache:
            from UnityPy.helpers.MeshHelper import MeshHandler
            h = MeshHandler(_parse(mesh_r))
            h.process()
            self._handler_cache[uid] = (h, h.get_triangles())
        return self._handler_cache[uid]

    def _register_static_piece(self, rend_r, rend, go_r, go, combined_r, sbi):
        try:
            t_r = _deref(getattr(go, "m_Transform", None))
            if t_r is None:
                t_r = next((r for t, r in _components(go) if t in ("Transform", "RectTransform")), None)
            if t_r is None:
                return
            world = self.world_matrix(t_r)
            root_r = _deref(getattr(rend, "m_StaticBatchRoot", None))
            to_local = np.linalg.inv(world)
            if root_r is not None:                                   # combined mesh lives in the batch root's space
                to_local = to_local @ self.world_matrix(root_r)
            h, tris_by_sub = self._handler(combined_r)
            first, count = int(sbi.firstSubMesh), int(sbi.subMeshCount)
            tris = [tri for sub in tris_by_sub[first:first + count] for tri in sub]
            if not tris:
                return
            used = sorted({i for tri in tris for i in tri})
            pts = np.array([h.m_Vertices[i] for i in used], dtype=float)
            local = (np.c_[pts, np.ones(len(pts))] @ to_local.T)[:, :3]
            mn, mx = local.min(0), local.max(0)
            ruid = uid_of(rend_r)
            name = getattr(go, "m_Name", "") or "piece"
            mats = [r for r in (_deref(p) for p in getattr(rend, "m_Materials", []) or []) if r is not None]
            info = {"uid": f"{ruid}-sep", "name": name, "combined": combined_r, "tris": tris, "used": used,
                    "to_local": to_local, "materials": mats,
                    "local_aabb": {"center": ((mn + mx) / 2).tolist(), "extent": ((mx - mn) / 2).tolist()}}
            self.separated[ruid] = info
            self.sep_by_unit[file_code(rend_r.assets_file)].append(info)
            self.mesh_materials[info["uid"]] = mats
        except Exception as e:
            self.log(f"  (couldn't separate {getattr(go, 'm_Name', '')}: {str(e)[:80]})")

    def _separated_obj(self, info) -> str:
        h, _ = self._handler(info["combined"])
        used = info["used"]
        remap = {old: new for new, old in enumerate(used)}
        L = info["to_local"]
        lin = L[:3, :3]
        pts = np.array([h.m_Vertices[i] for i in used], dtype=float)
        loc = (np.c_[pts, np.ones(len(pts))] @ L.T)[:, :3]
        sb = [f"g {info['name']}\n"]
        sb.extend("v {0:.9G} {1:.9G} {2:.9G}\n".format(-p[0], p[1], p[2]) for p in loc)
        if h.m_UV0:
            sb.extend("vt {0:.9G} {1:.9G}\n".format(h.m_UV0[i][0], h.m_UV0[i][1]) for i in used)
        if h.m_Normals:
            nrm = np.array([h.m_Normals[i] for i in used], dtype=float) @ np.linalg.inv(lin)
            nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
            sb.extend("vn {0:.9G} {1:.9G} {2:.9G}\n".format(-n[0], n[1], n[2]) for n in nrm)
        sb.append(f"g {info['name']}_0\n")
        sb.extend("f {0}/{0}/{0} {1}/{1}/{1} {2}/{2}/{2}\n".format(remap[c] + 1, remap[b] + 1, remap[a] + 1)
                  for a, b, c in info["tris"])
        return "".join(sb).replace("nan", "0")

    def unit_summary(self):
        out = []
        for u in self.units:
            c = defaultdict(int)
            for o in self.by_unit[u]:
                c[o.type.name] += 1
            out.append({"unit": u, "meshes": c["Mesh"], "textures": c["Texture2D"], "gameobjects": c["GameObject"],
                        "kind": "scene" if SCENE_FILE.search(u) else "assets"})
        return out

    # -------- exports
    def _export_texture(self, tex_r, out_dir: Path, cache: dict):
        uid = uid_of(tex_r)
        if uid in cache:
            return cache[uid]
        tex = _parse(tex_r)
        if tex is None:
            cache[uid] = None
            return None
        p = out_dir / f"{safe(getattr(tex, 'm_Name', ''))}__{uid}.png"
        try:
            if not p.exists():
                p.parent.mkdir(parents=True, exist_ok=True)
                tex.image.save(p)
            cache[uid] = p
        except Exception as e:
            self.log(f"  (texture {getattr(tex, 'm_Name', uid)} skipped: {str(e)[:80]})")
            cache[uid] = None
        return cache[uid]

    def _material_textures(self, mat_r, tex_dir, cache):
        mat = _parse(mat_r)
        if mat is None:
            return {}
        found = {"material": getattr(mat, "m_Name", ""), "material_uid": uid_of(mat_r)}
        for slot, pptr in _texenvs(mat):
            tr = _deref(pptr)
            if tr is None or tr.type.name != "Texture2D":
                continue
            kind = "diffuse" if slot in DIFFUSE_SLOTS else "normal" if slot in NORMAL_SLOTS else None
            if kind and kind not in found:
                p = self._export_texture(tr, tex_dir, cache)
                if p:
                    found[kind] = p.name
        return found

    def export_unit(self, unit: str, out: Path, meshes=True, layout=True, all_textures=False):
        """Export one source file into `out`. Returns counts."""
        out = Path(out)
        objs = self.by_unit[unit]
        counts = defaultdict(int)
        tex_cache = {}
        pairing = {}
        has_mesh_work = any(o.type.name == "Mesh" for o in objs) or bool(self.sep_by_unit.get(unit))
        if meshes and has_mesh_work:
            mdir, tdir = out / "meshes", out / "textures"
            mdir.mkdir(parents=True, exist_ok=True)
            for o in objs:
                if self.stop is not None and self.stop.is_set():
                    break
                if o.type.name != "Mesh":
                    continue
                m = _parse(o)
                if m is None:
                    continue
                uid = uid_of(o)
                try:
                    text = m.export()
                except Exception as e:
                    self.log(f"  (mesh {getattr(m, 'm_Name', uid)} skipped: {str(e)[:80]})")
                    counts["mesh_errors"] += 1
                    continue
                if not text or "\nf " not in text:
                    continue                                   # empty / point-only mesh
                if self.skip_combined and str(m.m_Name).startswith("Combined Mesh") and self.separated:
                    continue                                   # its pieces are exported separately below
                p = mdir / f"{safe(m.m_Name)}__{uid}.obj"
                p.write_text(text, encoding="utf-8")
                counts["meshes"] += 1
                entry = {"mesh": m.m_Name, "uid": uid, "obj": p.name}
                aabb = getattr(m, "m_LocalAABB", None)
                if aabb is not None:
                    entry["local_aabb"] = {"center": _vec(aabb.m_Center), "extent": _vec(aabb.m_Extent)}
                mats = self.mesh_materials.get(uid, [])
                if mats:
                    entry.update(self._material_textures(mats[0], tdir, tex_cache))
                    entry["all_materials"] = [uid_of(r) for r in mats]
                pairing[uid] = entry
            for info in self.sep_by_unit.get(unit, []):
                if self.stop is not None and self.stop.is_set():
                    break
                try:
                    text = self._separated_obj(info)
                except Exception as e:
                    self.log(f"  (piece {info['name']} skipped: {str(e)[:80]})")
                    continue
                p = mdir / f"{safe(info['name'])}__{info['uid']}.obj"
                p.write_text(text, encoding="utf-8")
                counts["separated_meshes"] += 1
                entry = {"mesh": info["name"], "uid": info["uid"], "obj": p.name, "local_aabb": info["local_aabb"],
                         "separated_from_static_batch": True}
                if info["materials"]:
                    entry.update(self._material_textures(info["materials"][0], tdir, tex_cache))
                pairing[info["uid"]] = entry
            (out / "pairing.json").write_text(json.dumps(pairing, indent=1, ensure_ascii=False), encoding="utf-8")
            counts["textures"] = sum(1 for v in tex_cache.values() if v)
        if all_textures:
            for o in objs:
                if o.type.name == "Texture2D":
                    if self._export_texture(o, out / "textures_all", tex_cache):
                        counts["raw_textures"] += 1
        if layout:
            n_roots = self._export_hierarchies(unit, objs, out, counts)
            counts["roots"] = n_roots
        return dict(counts)

    # -------- hierarchy / layout metadata
    def _export_hierarchies(self, unit, objs, out: Path, counts):
        is_scene = bool(SCENE_FILE.search(unit))
        roots = []
        for o in objs:
            if o.type.name != "Transform":
                continue
            t = _parse(o)
            if t is not None and not getattr(t.m_Father, "m_PathID", 0):
                roots.append((o, t))
        if not roots:
            return 0
        if is_scene:
            sdir = out / "scenes"
            sdir.mkdir(parents=True, exist_ok=True)
            fh = open(sdir / f"{safe(unit)}.jsonl", "w", encoding="utf-8")
        else:
            pdir = out / "prefabs"
            pdir.mkdir(parents=True, exist_ok=True)
        n = 0
        try:
            for o, t in roots:
                if self.stop is not None and self.stop.is_set():
                    break
                node = self._node(o, t, np.eye(4), depth=0)
                if node is None:
                    continue
                rec = self._summarise(node, unit, "scene" if is_scene else "prefab")
                if is_scene:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                else:
                    name = rec["name"]
                    (pdir / f"{safe(name)}__{rec['id']}.json").write_text(
                        json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
                n += 1
        finally:
            if is_scene:
                fh.close()
        counts["scene_objects" if is_scene else "prefabs"] += n
        return n

    def _node(self, t_reader, t, parent_m, depth):
        if depth > 64:
            return None
        go_r = _deref(getattr(t, "m_GameObject", None))
        go = _parse(go_r) if go_r else None
        pos, rot, scl = _vec(t.m_LocalPosition), _quat(t.m_LocalRotation), _vec(t.m_LocalScale)
        world = parent_m @ _trs(pos, rot, scl)
        node = {"name": getattr(go, "m_Name", "") if go else "", "id": uid_of(t_reader),
                "active": bool(getattr(go, "m_IsActive", True)) if go else True,
                "local": {"position": pos, "rotation": rot, "euler_deg": _quat_to_euler_deg(rot), "scale": scl},
                "_world": world, "components": [], "children": []}
        if go is not None:
            for ctype, cr in _components(go):
                if ctype in ("Transform", "RectTransform"):
                    continue
                node["components"].append(ctype)
                c = _parse(cr)
                if c is None:
                    continue
                if ctype == "MeshFilter":
                    mr = _deref(getattr(c, "m_Mesh", None))
                    if mr is not None:
                        mesh = _parse(mr)
                        info = {"uid": uid_of(mr), "name": getattr(mesh, "m_Name", "")}
                        aabb = getattr(mesh, "m_LocalAABB", None)
                        if aabb is not None:
                            info["local_aabb"] = {"center": _vec(aabb.m_Center), "extent": _vec(aabb.m_Extent)}
                        info["glb"] = f"{safe(info['name'])}__{info['uid']}.glb"
                        node["mesh"] = info
                elif ctype in ("MeshRenderer", "SkinnedMeshRenderer"):
                    node["materials"] = [uid_of(r) for r in (_deref(p) for p in getattr(c, "m_Materials", []) or []) if r]
                    sep = self.separated.get(uid_of(cr))
                    if sep is not None:
                        node["mesh"] = {"uid": sep["uid"], "name": sep["name"], "local_aabb": sep["local_aabb"],
                                        "glb": f"{safe(sep['name'])}__{sep['uid']}.glb", "separated_from_static_batch": True}
                    if ctype == "SkinnedMeshRenderer":
                        mr = _deref(getattr(c, "m_Mesh", None))
                        if mr is not None:
                            mesh = _parse(mr)
                            node["mesh"] = {"uid": uid_of(mr), "name": getattr(mesh, "m_Name", ""),
                                            "glb": f"{safe(getattr(mesh, 'm_Name', ''))}__{uid_of(mr)}.glb"}
                            aabb = getattr(mesh, "m_LocalAABB", None) or getattr(c, "m_AABB", None)
                            if aabb is not None:
                                node["mesh"]["local_aabb"] = {"center": _vec(aabb.m_Center), "extent": _vec(aabb.m_Extent)}
                elif ctype == "BoxCollider":
                    node.setdefault("colliders", []).append(
                        {"type": "box", "center": _vec(getattr(c, "m_Center", None)), "size": _vec(getattr(c, "m_Size", None)),
                         "trigger": bool(getattr(c, "m_IsTrigger", False))})
                elif ctype == "SphereCollider":
                    node.setdefault("colliders", []).append(
                        {"type": "sphere", "center": _vec(getattr(c, "m_Center", None)), "radius": float(getattr(c, "m_Radius", 0))})
                elif ctype == "CapsuleCollider":
                    node.setdefault("colliders", []).append(
                        {"type": "capsule", "center": _vec(getattr(c, "m_Center", None)), "radius": float(getattr(c, "m_Radius", 0)),
                         "height": float(getattr(c, "m_Height", 0)), "direction": int(getattr(c, "m_Direction", 1))})
                elif ctype == "MeshCollider":
                    mr = _deref(getattr(c, "m_Mesh", None))
                    node.setdefault("colliders", []).append({"type": "mesh", "mesh_uid": uid_of(mr) if mr else None})
                elif ctype == "MonoBehaviour":
                    script = self._script_info(cr, c)
                    if script:
                        node.setdefault("scripts", []).append(script)
                elif ctype == "Light":
                    node.setdefault("lights", []).append({"type": int(getattr(c, "m_Type", 0)),
                                                          "range": float(getattr(c, "m_Range", 0))})
        for child_ptr in getattr(t, "m_Children", []) or []:
            cr = _deref(child_ptr)
            ct = _parse(cr) if cr else None
            if ct is not None:
                ch = self._node(cr, ct, world, depth + 1)
                if ch is not None:
                    node["children"].append(ch)
        return node

    def _script_info(self, reader, mb):
        info = {}
        try:
            sr = _deref(getattr(mb, "m_Script", None))
            script = _parse(sr) if sr else None
            if script is not None:
                info["class"] = getattr(script, "m_ClassName", "")
                ns = getattr(script, "m_Namespace", "")
                if ns:
                    info["namespace"] = ns
        except Exception:
            pass
        try:                                   # field values, only when the game ships type information
            d = reader.parse_as_dict()
            fields = {k: v for k, v in d.items() if not k.startswith("m_") and _small(v)}
            if fields:
                info["fields"] = fields
        except Exception:
            pass
        return info

    def _summarise(self, node, unit, kind):
        """Root record: hierarchy + world bounds, footprint and the props placed inside it."""
        root_inv = np.linalg.inv(node["_world"])
        pts, props, n_nodes = [], [], 0

        def walk(n):
            nonlocal n_nodes
            n_nodes += 1
            w = n.pop("_world")
            if "mesh" in n and "local_aabb" in n["mesh"]:
                corners = _aabb_corners(n["mesh"]["local_aabb"]["center"], n["mesh"]["local_aabb"]["extent"])
                hom = np.c_[corners, np.ones(8)] @ w.T
                rel = hom @ root_inv.T                    # in the root's own space
                pts.append(rel[:, :3])
                if n is not node:
                    lp = (root_inv @ w)[:3, 3]
                    props.append({"name": n["name"], "mesh": n["mesh"]["name"], "glb": n["mesh"].get("glb"),
                                  "position_in_root": [round(float(v), 5) for v in lp]})
            for c in n["children"]:
                walk(c)
        world = node["_world"]
        walk(node)
        rec = {"id": node["id"], "name": node["name"], "source_file": unit, "kind": kind,
               "asset_path": self.container.get(node["id"]), "nodes": n_nodes,
               "world_position": [round(float(v), 5) for v in world[:3, 3]],
               "world_rotation": node["local"]["rotation"], "props": props}
        if pts:
            allp = np.vstack(pts)
            mn, mx = allp.min(0), allp.max(0)
            size = mx - mn
            rec["bounds_local"] = {"min": [round(float(v), 5) for v in mn], "max": [round(float(v), 5) for v in mx],
                                   "size": [round(float(v), 5) for v in size]}
            rec["footprint"] = {"x": round(float(size[0]), 5), "z": round(float(size[2]), 5),
                                "height": round(float(size[1]), 5), "area": round(float(size[0] * size[2]), 5)}
        rec["hierarchy"] = node
        return rec


def _small(v, depth=0):
    if isinstance(v, (int, float, bool, str)) or v is None:
        return not isinstance(v, str) or len(v) < 200
    if depth > 2:
        return False
    if isinstance(v, dict):
        return len(v) <= 16 and all(_small(x, depth + 1) for x in v.values())
    if isinstance(v, (list, tuple)):
        return len(v) <= 16 and all(_small(x, depth + 1) for x in v)
    return False
