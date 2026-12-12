# Live2D / VTube Studio avatar pipeline (template)

One character illustration, split into parts, rigged in the browser, baked into a real Cubism model
(`.moc3` + `model3` / `physics3` / `cdi3` / `vtube.json` + atlas) that VTube Studio loads.

## What's in it

| Path | What |
| --- | --- |
| `prompts/avatar.md` | image-generation prompts: master + all layers in one prompt, or master and one prompt per part |
| `assets/raw/` | **your art goes here** (`master.png` or `.jpg` + one PNG per part); empty in the template |
| `tools/check_layers.py` | checks `assets/raw` against the master (size, alpha, position), prints a Gemini fix-up message, writes `assets/layer_check.png` |
| `tools/process_assets.py` | `assets/raw` -> `assets/parts/*.png`, `assets/model.json`, `assets/preview.png` |
| `web/` | WebGL renderer; `rig.js` is the rig (meshes, deformers, parameters); `cubism.html` shows the exported model through Cubism Core; `showreel.*` is a scripted demo |
| `tools/export_vts.py` | bakes `rig.js` into `export/vts/<name>/`; `--install` copies it into VTube Studio |
| `tools/verify_vts.py` | compares the export against the rig with the official Cubism Core |
| `tools/moc3/` | our `.moc3` reader / writer / builder / evaluator (`test_moc3.py` is its test) |
| `tools/vts/` | `locate.py` (finds VTube Studio), `vts_load_test.py` (Linux/Proton: does VTS really load it), `face_tracker.sh` + `install_openseeface.sh` (webcam tracking on Linux), `rig_eval.mjs`, `tune_physics.mjs`, `vtube_template.json` |
| `tools/render_showreel.py` | renders `web/showreel.html` to a video in `renders/` |
| `tools/fetch_cubism_core.sh` | downloads `live2dcubismcore.min.js` into `tools/vendor/` |

## Quickstart

```bash
tools/fetch_cubism_core.sh                    # Live2D Cubism Core (proprietary, gitignored: never commit it)
cp my_art/* assets/raw/                       # master.png/.jpg + part PNGs
uv run tools/check_layers.py                  # every layer must be OK; look at assets/layer_check.png
uv run tools/process_assets.py                # -> assets/parts, assets/model.json, assets/preview.png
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

The part list in `tools/process_assets.py` and `web/rig.js` matches the art prompts in `prompts/avatar.md`
(glasses, side locks, ...); a character with different parts needs those two files (and the mesh/part names in
`tools/export_vts.py`) adapted.
