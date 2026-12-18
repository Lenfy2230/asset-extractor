# Changelog

## 1.0.3
- Connect now clears a Google sign-in left waiting in the background ("Only one usage of each socket address" / port 53682 error).
- Clearer sign-in error messages.

## 1.0.2
- "Own client ID…" option: sign in to Google Drive with your own free Google client, avoiding rclone's shared sign-in rate limit (Error 403: rate_limit_exceeded).
- Stop now cancels a Google sign-in that's waiting.

## 1.0.1
- Fixed Google Drive sign-in with current rclone versions ("illegal base64 data" error before the browser opened).

## 1.0.0
- First release: Unity game → textured GLB models + manifest (bbox x/y/z, textures, origin shift).
- Prefab and scene layout data: hierarchy, sub-prop local positions, footprints, colliders.
- Free static-mesh separation (cuts Unity's "Combined Mesh" back into separate objects).
- Saves straight to Google Drive (drive.file permission only) or a folder, one batch at a time; stop and resume.
- Step-by-step command-line scripts (01_inspect, 02_extract, convert_to_glb for headless Blender).
- One-click Windows installer and in-app updates.
