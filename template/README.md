# Live2D / VTube Studio avatar pipeline (template)

One character illustration, split into parts, rigged in the browser, baked into a real Cubism model
(`.moc3` + `model3` / `physics3` / `cdi3` / `vtube.json` + atlas) that VTube Studio loads.

Two kinds of art, one codebase; the tools tell them apart by what is in `assets/raw/`:
- **bust-up**: one master image and its layers, all the master's size (`prompts/avatar.md`);
- **full body, tiled**: a full-body master plus head / torso / legs close-ups (`*_tile.*`) redrawn at full resolution,
  each with the layers inside it (`prompts/fullbody.md`), placed on one canvas by `tools/assemble_tiles.py`.

Optional parts (glasses, monocle, hairpin, ahoge, arms, skirt, legs) are rigged, exported and verified when their layer
is in `assets/raw/` and skipped when it isn't. A model with arm, skirt or legs parts is rigged as full body (stronger
body roll, long-hair gravity, bust bounce; `web/physics.js`, `web/rig.js`).

## What's in it

| Path | What |
| --- | --- |
| `prompts/avatar.md` | bust-up image-generation prompts: master + all layers in one prompt, or master and one prompt per part |
| `prompts/fullbody.md` | full-body prompts (an example character): master + head / torso / legs tiles with their layers |
| `assets/raw/` | **your art goes here** (`master.png` or `.jpg` + one PNG per part, + the `*_tile` images for full body); empty in the template |
| `tools/check_layers.py` | checks `assets/raw` against the master or each tile (size, alpha, position), prints a Gemini fix-up message, writes `assets/layer_check.png` (`layer_check_<tile>.png` per tile) |
| `tools/assemble_tiles.py` | full body: places the head / torso / legs tiles on the master (SIFT + RANSAC) -> `assets/tiles.json`, `assets/assembled_check.png` |
| `tools/process_assets.py` | `assets/raw` -> `assets/parts/*.png`, `assets/model.json`, `assets/preview.png` |
| `tools/pose_sheet.py` | headless pose sheets of the web rig (`--only head / body / torso / shoulders`; body sheets for full body only) -> `assets/pose_sheet_*.png` |
| `tools/physics_clip.py` | fixed-step physics motion clip -> `renders/physics_clip.mp4`, `assets/physics_clip_sheet.png` |
| `tools/check_cuts.py` | finds hidden layer edges that motion exposes (~50 poses, set by the model's springs; ~6.5 min on the full-body example) -> `renders/check_cuts.log`, `assets/cuts_check.png`; `--only PART --quick` is the ~30 s inner loop (-> `*_quick.*`); one run per output name at a time (lock) |
| `web/` | WebGL renderer; `rig.js` is the rig (meshes, deformers, parameters), `physics.js` its springs; `cubism.html` shows the exported model through Cubism Core; `showreel.*` is a scripted demo. Viewer flags: `view=x,y,w,h` or `view=head` (frame a region), `bg=<gray or color>`, `still=1`, `sway=id:deg,...`, `tex=<dir>` |
| `tools/export_vts.py` | bakes `rig.js` into `export/vts/<name>/`; `--install` copies it into VTube Studio |
| `tools/verify_vts.py` | compares the export against the rig with the official Cubism Core |
| `tools/moc3/` | our `.moc3` reader / writer / builder / evaluator (`test_moc3.py` is its test) |
| `tools/vts/` | `locate.py` (finds VTube Studio), `vts_load_test.py` (Linux/Proton: does VTS really load it), `face_tracker.sh` + `install_openseeface.sh` (webcam tracking on Linux), `install_tracker.sh` (systemd user unit `vts-facetracker` + `vts-with-tracker` Steam wrapper: tracker runs only while the game does; Steam launch option `~/.local/bin/vts-with-tracker %command%`), `rig_eval.mjs`, `tune_physics.mjs` + `plot_physics_fit.py` (fits the physics3 pendulums to the web rig's springs: `node tools/vts/tune_physics.mjs [--eval]`, then plot the fit), `vtube_template.json`, `hotkey_template.json` |
| `tools/render_showreel.py` | renders `web/showreel.html` to a video in `renders/` |
| `tools/fetch_cubism_core.sh` | downloads `live2dcubismcore.min.js` into `tools/vendor/` |

## Quickstart

```bash
tools/fetch_cubism_core.sh                    # Live2D Cubism Core (proprietary, gitignored: never commit it)
cp my_art/* assets/raw/                       # master.png/.jpg + part PNGs (+ head/torso/legs_tile for full body)
uv run tools/check_layers.py                  # every layer must be OK; look at assets/layer_check*.png
uv run tools/assemble_tiles.py                # full body only: -> assets/tiles.json; look at assets/assembled_check.png
uv run tools/process_assets.py                # -> assets/parts, assets/model.json, assets/preview.png
uv run tools/pose_sheet.py                    # optional: pose sheets of the rig -> assets/pose_sheet_*.png
python3 -m http.server 8000                   # then open http://localhost:8000/web/ and check the rig
uv run tools/export_vts.py                    # -> export/vts/avatar/   (--name N for another model, --install for VTS)
uv run tools/verify_vts.py                    # export vs rig, all lines must PASS  (--visual adds screenshots)
uv run tools/moc3/test_moc3.py                # moc3 library self-test (VTS sample round-trip is skipped without VTS)
python3 tools/vts/vts_load_test.py --dry-run  # Linux/Proton: --dry-run shows what a real load test would do
```

`--install` finds VTube Studio through `$VTS_DIR`, else Steam's `libraryfolders.vdf`. `--name` sets the folder and
file prefix; the VTS `ModelID` is derived from it, so two models never collide.

## Requirements

- [uv](https://docs.astral.sh/uv/) (every Python script declares its own dependencies) and Python 3.10+
- Node.js (Cubism Core and the rig run in `node`)
- Chrome / Chromium for `verify_vts.py --visual` and `render_showreel.py`
- ffmpeg for `render_showreel.py`
- VTube Studio (Steam) for `--install` and `vts_load_test.py`

## Adapting to another character

The part lists in `tools/check_layers.py` (`LAYERS`, `TILES`), `tools/process_assets.py` and `web/rig.js` match the art
prompts in `prompts/avatar.md` and `prompts/fullbody.md`; the optional parts above can simply be left out. A character
with other parts needs those files (and the mesh/part names in `tools/export_vts.py`) adapted. Character-specific
numbers (spring tuning, turn weights, the bust ellipses, the full-body pose-sheet views) sit in small tables near the
top of each file.
