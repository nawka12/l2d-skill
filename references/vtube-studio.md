# VTube Studio: package, map, install, test

## Contents
- The model folder
- vtube.json and parameter mappings
- Auto breath
- Expression + hotkey toggle (monocle)
- Initial model position (full body)
- Installing without clobbering the user's state
- Proving VTS loads it (logs, load test)
- VTS conventions and gotchas

## The model folder
VTS lists every folder in `<VTS>/VTube Studio_Data/StreamingAssets/Live2DModels/`. A folder holds:

```
<name>.model3.json   <name>.moc3   <name>.physics3.json   <name>.cdi3.json
<name>.4096/texture_00.png   <name>.vtube.json   icon.png (256x256, face crop)
HideMonocle.exp3.json (only with a monocle, at the model root)
```

Find `<VTS>` with `tools/vts/locate.py`: the `VTS_DIR` env var, or Steam's `libraryfolders.vdf` → `steamapps/common/VTube Studio`.
The stock models in the same folder (hiyori_vts, akari_vts, ...) are the best reference for every convention. Read them; don't guess.

## vtube.json and parameter mappings
Build it from `tools/vts/vtube_template.json`: a stock hiyori.vtube.json with the model-specific content emptied.
- **Name.** Set `Name` and `FileReferences` (`Icon`, `Model`, empty `IdleAnimation`).
- **ModelID.** Set a **ModelID that is unique per model**. Two models sharing an ID share VTS's saved state. The exporter derives it from the name (uuid5).
- **Mapping entries.** Each `ParameterSettings` entry maps a tracking input to a Live2D parameter, linearly from the input range to the output range:

```json
{"Folder": "", "Name": "Mouth Smile", "Input": "MouthSmile", "InputRangeLower": 0, "InputRangeUpper": 1,
 "OutputRangeLower": -1, "OutputRangeUpper": 1, "ClampInput": false, "ClampOutput": false,
 "UseBlinking": false, "UseBreathing": false, "OutputLive2D": "ParamMouthForm", "Smoothing": 0, "Minimized": false}
```

Mappings that work (mirroring the stock models):

| Input | Output | In → Out | Smoothing |
|---|---|---|---|
| (none, `UseBreathing: true`) | ParamBreath | 0..1 → 0..1 | 0 |
| FaceAngleX | ParamAngleX | ±30 → ±30 | 15 |
| FaceAngleY | ParamAngleY | ±20 → ±30 | 15 |
| FaceAngleZ | ParamAngleZ | ±30 → ±30 | 30 |
| FaceAngleX / Y / Z | ParamBodyAngleX / Y / Z | ±30 → ±10 | 20 |
| EyeOpenLeft | ParamEyeLOpen | 0..1 → 0..1 | 10 |
| EyeOpenRight | ParamEyeROpen | 0..1 → 0..1 | 10 |
| EyeRightX | ParamEyeBallX | ±1 → **1..−1** (inverted) | 15 |
| EyeRightY | ParamEyeBallY | ±1 → ±1 | 15 |
| BrowLeftY / BrowRightY | ParamBrowLY / RY **and** ParamBrowLForm / RForm | 0..1 → ±1 | 10 / 15 |
| MouthOpen | ParamMouthOpenY | 0..1 → 0..1 | 0 |
| MouthSmile | ParamMouthForm | 0..1 → ±1 | 0 |
| MouthX | ParamMouthX | ±1 → ±1 | 20 |
| MouthSmile | ParamCheek | **0.6..1** → 0..1 | 45 |
| MouthSmile | ParamEyeLSmile / RSmile | **0.5..1** → 0..1 | 10 |

Why the odd ranges:
- **Relaxed face reads as half a smile.** A neutral face reads MouthSmile ≈ 0.5. Mapping 0.5..1 or 0.6..1 means no eye smile or blush at rest. Live2D clamps the negative part to the parameter minimum.
- **Our params stop at 1.** Stock models output EyeOpen up to 1.9 and MouthOpen up to 2.3, because their parameters go that high. Ours end at 1, so map to 0..1 or the value clamps early.
- **Mirrored labels.** VTS pairs EyeOpenLeft → ParamEyeLOpen but labels it "Eye Open Right" (mirror view). Keep the stock pairing.

Every `OutputLive2D` must exist in the model; the exporter asserts this against the cdi3 ids.

## Auto breath
ParamBreath does nothing in VTS unless a mapping drives it. Neither hiyori nor akari has one, so copying them leaves breathing dead.
The working entry has an **empty Input** and `"UseBreathing": true`, as in moona_starry and the 03005 sample:

```json
{"Folder": "", "Name": "Auto Breath", "Input": "", "InputRangeLower": 0, "InputRangeUpper": 1,
 "OutputRangeLower": 0, "OutputRangeUpper": 1, "ClampInput": false, "ClampOutput": false,
 "UseBlinking": false, "UseBreathing": true, "OutputLive2D": "ParamBreath", "Smoothing": 0, "Minimized": false}
```

## Expression + hotkey toggle (monocle)
A toggle for an optional part (the example is a monocle) is three linked pieces:
1. **A rig parameter.** `ParamMonocle` (0..1, default 1 = shown) multiplies the opacity of `monocle` and `monocle_chain`. The export bakes it as opacity 0 / 1 on an identity deformer above both meshes (`cubism-export.md`).
2. **An expression file at the model root.** `HideMonocle.exp3.json`: `{"Type": "Live2D Expression", "Parameters": [{"Id": "ParamMonocle", "Value": -1, "Blend": "Add"}]}`. The Add of −1 takes the default 1 to 0.
3. **A hotkey in `vtube.json`.** Name "Hide Monocle", `Action: ToggleExpression`, `File` = the exp3 file, key `N1` (the "1" key), fade 0.3 s. Build it from `tools/vts/hotkey_template.json` (an akari entry); the exporter gives it a **deterministic `HotkeyID`**, so re-exports and installs recognise it.

- `model3.json` lists **no** `Expressions`: VTS-made models (akari, hiyori) don't, and VTS finds the file by the hotkey's `File`. No `expressions/` subfolder is needed. This worked on the first full-body run.
- `verify_vts.py` checks the parameter's both ends, the exp3 and the hotkey's `File`.
- The key (1) is a default the user can rebind in VTS.

## Initial model position (full body)
VTS 1.35.10 sizes a freshly loaded model from `SavedModelPosition` in `vtube.json`. The template's is hiyori's, a **bust-up framing (scale 4.73)**, so a full-body model first appears hugely zoomed in.
- **Rule the exporter uses:** for a full-body model (it has an arm, skirt or legs part), the union of the part rects fills **90% of the window height**, centred. The first full-body example gets scale 0.7459, position (−0.0193, 0.8233). A bust-up model keeps the template's position, byte-identical.
- **Geometry** (from VTS 1.35.10): the Live2D camera is orthographic, size 60, so **120 world units** are visible top to bottom whatever the window; the model is scaled **87 world units per Cubism unit** (canvas px / PPU, PPU = canvas width); a point (x, y) Cubism units from the canvas centre lands at `Position + 87 · Scale · (x, y)` from the window centre.
- **When VTS applies it:** only when it auto-loads the last model at startup, or loads the model by hotkey or API. A model picked from the UI mid-session loads at the centre with scale 1.
- **Installs keep a user-saved position** (below), so the default only reaches a first install, or one after deleting the installed `vtube.json`.
- **A saved scale is not "full body".** The user's own saved framing of the full-body model was a face-and-shoulders close-up (scale 2.9).
- **Confirmed in VTS 1.35.10.** The log printed `Setting old model position/scale/rotation: pos=(-0.02, 0.82, 0.00) scale=0.7459`, and the whole body, from the ahoge to the shoes, sat centred with ~5% margins.
- **To test it without touching the user's saved framing:** export and `--install` under a throwaway `--name` (a fresh folder gets the default), run `vts_load_test.py --model <that name>`, then delete the folder and its entry in `Config/model_history.json`. The load test kills VTS as soon as the model loads, so a screenshot needs a short hold added after "Finished loading model".

## Installing without clobbering the user's state
`--install` copies the export into `Live2DModels/<name>/`. Two rules:

1. **VTS must not be running.** VTS writes the loaded model's `vtube.json` and pinned items on quit ("App quitting while model is loaded. Saving model state"). That overwrites a fresh install with its in-memory copy, losing new mappings.
   - Check first: `ps -eo args | grep -F "VTube Studio.exe"`. With `pgrep -f`, the grep pattern in your own shell command line can match itself.
   - If it's running, ask the user to close it.
2. **Keep what VTS saved:**
   - `SavedModelPosition` (the user dragged and scaled the model) and `ModelSaveMetadata`;
   - hotkeys the user added: `Hotkeys` are **merged by `HotkeyID`** (ours replace the same id, the user's others stay);
   - extra files such as `items_pinned_to_model.json`.

   Merge rather than `rmtree`: `copytree(..., dirs_exist_ok=True)`, then re-insert those keys. Back up the installed folder before overwriting.

After installing, the user reloads the model in VTS (or restarts it).

## Proving VTS loads it
The Core consistency check in `verify_vts.py` is necessary but not sufficient. Loading in VTS itself is the real test.

**Logs:**
- `<VTS>/VTube Studio_Data/StreamingAssets/Logs/application_log_<date>.txt` (newest by mtime);
- on Proton also `<compatdata>/pfx/drive_c/users/steamuser/AppData/LocalLow/Denchi/VTube Studio/Player.log`.

Good lines:
- `.moc3 consistency check passed`
- `N Live2D parameters, M of them are physics parameters`
- `K ArtMeshes`
- the texture found at 4096x4096
- `Finished loading model. Took X seconds`
- physics FPS measurements

**Load test without clicking (Linux/Proton):** `tools/vts/vts_load_test.py <model folder>`. It:
1. backs up `Config/vts_config.json` and sets `Config_LastModelPath` plus `Config_RememberLastBackgroundAndModel=True`, so VTS auto-loads the model;
2. launches VTS **without Steam** (so the user doesn't appear online);
3. tails the log, then kills it with `wineserver -k`;
4. restores the config byte-for-byte.

First full-body run: PASS, `.moc3 consistency check passed`, 32 parameters (10 of them physics) in 9 folders, 33 ArtMeshes, loaded in 3.36 s, 0 error lines, `vts_config.json` restored byte-identical.
Usage: `python3 tools/vts/vts_load_test.py --model <name> --timeout 120`.

Run `--dry-run` first. It opens a VTS window on the user's desktop, so tell them before running it for real. Launch details are in `linux-vts.md`.

## VTS conventions and gotchas
- **Tracking runs separately.** Webcam tracking is a separate OpenSeeFace process sending UDP to 127.0.0.1:11573. The log says `[OSF] ...`. On Linux see `linux-vts.md`.
- **Read-only install.** Treat the VTS install as the user's: write only your model folder (plus `ip.txt` when setting up Linux tracking). Back up configs before touching them, and restore them afterwards.
- **Cosmetic saved diffs.** VTS rewrites `vtube.json` on load and on quit, with floats (30 → 30.0) and save metadata. It kept our hotkey. Compare semantically, not as text.
- **Custom params.** Parameters VTS can't map from tracking (hair physics outputs) are driven by physics3. Custom parameters still show up for hotkeys, expressions and the API.
