# City Asset Extractor

Free and open source (MIT). The tool contains no game assets; you point it at a game you own.


Turns a Unity game's 3D content into a training dataset. Each mesh becomes a textured **.glb**, and JSON files record how the pieces fit together: prefab hierarchies, sub-prop local positions, lot footprints and scene layouts. The work runs in batches of one Unity file at a time. Each batch is uploaded to **Google Drive**, or saved to a folder, and then deleted from the laptop, so only one batch is ever stored locally.

Everything here is free and open source: UnityPy (MIT), Blender (GPL), rclone (MIT) and PySide6 (LGPL). No AssetRipper Premium is needed. Static-mesh separation, which AssetRipper only offers in Premium, is re-implemented here.

---

## Install (Windows)

1. Download **`CityAssetExtractorSetup.exe`** from the [latest release](https://github.com/Lenfy2230/asset-extractor/releases/latest) and double-click it. No Python and no admin rights are needed.
2. Install **Blender 3.6 or newer** (free, [blender.org](https://www.blender.org/download/)) for the GLB step. The app finds it automatically.

The app checks GitHub once a day and shows **⟳ Update to vX** when there's a new version. Updates keep your settings, your Drive connection and your dataset.

*From source instead:* install Python 3.10+, then double-click `Install City Asset Extractor.bat`. It makes a private `.venv` and adds shortcuts.

## Using the app

1. **Game folder.** Pick the folder that contains `Citystate Metropolis_Data`, `Content` and `Modding`. The **Inspect only** button runs step 1 on its own (see below).
2. **Save to.** Choose one:
   - **Google Drive.** Click **Connect Google Drive** and sign in through your browser. The first time, the app downloads rclone (about 20 MB) into its settings folder. The permission it requests is `drive.file`, which means it can only see files it creates and none of your other Drive files. The sign-in token is kept in `%APPDATA%\CityAssetExtractor\rclone.conf`. **Disconnect** and **Reconnect** are available at any time.
     - If Google shows **Error 403: rate_limit_exceeded**, rclone's shared sign-in has hit Google's cap for new users. Wait a few hours, or click **Own client ID…** and create your own free client: at console.cloud.google.com, create a project, enable the *Google Drive API*, set the OAuth consent screen to External and add yourself as a test user, then create a *Desktop app* client and paste in its ID and secret.
   - **Folder on this PC.** Any folder works, for example `G:\My Drive\...` if you use Google Drive for Desktop.
3. **What to extract.** The defaults suit a layout-generator dataset. Click **? Guide** in the app for what each option does.
4. **▶ Start.** **■ Stop** is safe to use at any point. Pressing **Start** again picks up at the next unfinished file, and **Start over** redoes everything.

The game folder is only ever read, never changed.

## Output

```
CityAssetDataset/<game>/
  glb/<unit>/*.glb        one model per mesh, textures embedded, origin bottom-centre, Y-up, metres
  manifest.jsonl          one line per model (see below)
  manifests/<unit>.jsonl  same, split per source file
  prefabs/<unit>/*.json   prefab: hierarchy, local TRS per node, props[] with position_in_root, footprint
  scenes/<unit>.jsonl     one line per placed root object in a scene/level, world transform + bounds
  exposed/                files copied as-is from Content/ and Modding/ (JSON/XML defs, loose models)
  report/                 inspect_report.json + inventory.csv
  dataset_index.json      counts, settings, coordinate conventions
```

A `manifest.jsonl` record:

```json
{"glb": "glb/data_level1/Building_A__data_level1-1234.glb", "mesh_uid": "data_level1-1234",
 "bbox": {"x": 12.0, "y": 18.5, "z": 9.0},          // width, height, depth (metres, Y-up)
 "bbox_min": [...], "bbox_max": [...], "triangles": 2310,
 "origin": "bottom", "origin_shift": [0.1, 0.0, -4.5],
 "textures": {"diffuse": "Building_A_D.png", "normal": "Building_A_N.png", "matched_by": "material"},
 "static_batch_piece": false, "source": "..."}
```

A prefab `footprint` is `{x, z, height, area}`. It is measured from the combined local bounds of every renderer in the prefab, so it serves as the lot size.

### Coordinates

- GLB uses glTF conventions: right-handed and Y-up. Unity is left-handed and Y-up, so **Unity (x, y, z) = glTF (−x, y, z)**. The transforms in `prefabs/` and `scenes/` are written in Unity's own frame, exactly as the game stores them.
- Each model was moved so its origin sits at the bottom-centre. To get back the original pivot: `original_point = glb_point + origin_shift`. To place a model using layout data, apply `translate(origin_shift)` first, then the node's world transform, with x mirrored when you convert between the two frames.
- Combined (static-batched) scene meshes are cut back into separate objects, each moved into its own local space. That way, scene objects point to real, reusable meshes and not one large merged blob.

---

## Running the steps by hand (no GUI)

### Step 1: inspect `Content\` and `Modding\`

```bat
.venv\Scripts\python 01_inspect.py "C:\...\Citystate Metropolis" --out inspect_output
```

This checks file types by their magic bytes, not just the extension: UnityFS bundles, FBX, glTF, OBJ, PNG/DDS and archives. It also scans every JSON and XML file for spatial keys such as `size`, `width`, `footprint`, `lot`, `offset`, `position`, `prop` and `prefab`. The results go to `inspect_report.json` and `inventory.csv`. If the modding folder already exposes building definitions with lot sizes, those are the most reliable layout data, because they're exactly what the game uses.

### Step 2: dump meshes, textures and metadata

**Option A: this repo (free, scriptable, recommended)**

```bat
.venv\Scripts\python 02_extract.py "C:\...\Citystate Metropolis_Data" --out raw_dump
```

This gives OBJ meshes, PNG textures, a `pairing.json` that links each mesh to its diffuse and normal map through its material, prefab and scene JSON, and static-batch separation.

**Option B: AssetRipper Free (GUI)**

1. Run `AssetRipper.GUI.Free.exe`. It opens a page in your browser.
2. Go to **Settings** and set:
   - *Image Export Format* → **Png**
   - *Mesh Export Format* → **Glb** (or Native)
   - *Script Content Level* → Level 0–1, since scripts aren't needed
3. **File → Open Folder** → pick `Citystate Metropolis_Data`.
4. **Export → Export Primary Content** gives models (GLB) and textures (PNG) without a Unity project. For prefab hierarchies, also run **Export → Export Unity Project**. The `.prefab` files it writes are YAML that contains every Transform's `m_LocalPosition/Rotation/Scale` and `m_Father`.
5. Free limitation: static-batched scenery comes out as one large "Combined Mesh". Option A separates it.

**Option C: AssetStudio CLI (Razviar fork, or the aelurum AssetStudioModCLI)**

```bat
:: list what's inside first
AssetStudioModCLI "C:\...\Citystate Metropolis_Data" -m info
:: export meshes + textures
AssetStudioModCLI "C:\...\Citystate Metropolis_Data" -m export -t mesh,tex2d -o C:\dump
```

Razviar's build ships the same idea as `AssetStudio.CLI.exe`. Run it with `--help` to see that version's exact flags. AssetStudio exports meshes as OBJ (or FBX for Animator objects in the GUI) and has no prefab layout export, so pair it with Option A or B for the metadata.

### Step 3: headless Blender to GLB plus manifest

```bat
"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe" --background --factory-startup ^
  --python convert_to_glb.py -- --input raw_dump --output glb_out --origin bottom --auto-cm
```

| Flag | Meaning |
|---|---|
| `--input` | folder searched recursively for `.obj` / `.fbx` / `.glb` / `.gltf` |
| `--output` | where the `.glb` files and `manifest.jsonl` go (the folder structure is mirrored) |
| `--textures DIR` | extra texture folders (repeatable), for AssetRipper or AssetStudio dumps |
| `--origin bottom\|center\|keep` | where to put the origin (the original pivot is kept as `origin_shift`) |
| `--scale F` | uniform scale |
| `--auto-cm` | models bigger than 2,000 units are treated as centimetres and scaled ×0.01 |
| `--min-tris N` | skip tiny meshes |
| `--overwrite` | redo models that already exist |

Textures are matched in this order: `pairing.json` (exact, from the material), then textures embedded in the source file, then a name match (`Foo.obj` ↔ `Foo_D.png` / `Foo_Albedo.png` and `Foo_N.png` / `Foo_Normal.png`). Normal maps are loaded as Non-Color and connected through a Normal Map node, so glTF exports them correctly.

---

## Limits and notes

- **Memory.** UnityPy reads each `.assets` file into RAM. Very large `sharedassets` files (several GB) need a matching amount of free memory.
- **Drive space.** The free Google plan has 15 GB. Check the total size in `report/` first.
- **Not tested on the real game.** Testing covered other Unity builds (static batching, prefabs, multi-bundle `StreamingAssets`) plus a simulated Citystate folder. If something in the real game's files trips it up, the log names the file.
- **Licensing.** The extracted meshes and textures are the game developer's copyrighted work. Check Citystate Metropolis's EULA and modding policy before training a model on them, and especially before sharing the dataset or a model trained on it.
