---
name: l2d-skill
description: >-
  Build a Live2D-style VTuber avatar end to end and get it running in VTube Studio, without Cubism Editor:
  1. generate layered character art with an image-editing model (Gemini / Nano Banana prompts);
  2. slice it into parts;
  3. rig it in a WebGL mesh renderer (head-turn parallax, blink, physics, expressions);
  4. export a real Cubism .moc3 + model3/physics3/cdi3/vtube.json with a bundled moc3 writer;
  5. verify it against the official Cubism Core;
  6. install it into VTube Studio and fix VTS on Linux/Proton (webcam 0 FPS → native OpenSeeFace).
  Use this skill whenever the user mentions Live2D, Cubism, .moc3, model3.json, physics3.json, vtube.json,
  VTube Studio / VTS, OpenSeeFace, VTuber model rigging or parameters (ParamAngleX, ParamBreath, MouthForm, EyeSmile...),
  avatar art slicing for rigging, or wants a 2D avatar for streaming/OBS. Use it also for debugging an existing Live2D
  model or a VTS setup (breathing not moving, parts vanishing, tracking not working), even if they never say "Live2D".
---

# Live2D VTuber avatar: art → rig → Cubism .moc3 → VTube Studio

This skill packages a pipeline that was built and proven end to end. The result was a 25-parameter model that VTube Studio loads natively, with face tracking, physics, auto-breath and expressions.

**One idea holds it together: the web rig is the single source of truth.**
- `web/rig.js` maps parameters to mesh vertices.
- The exporter samples that function into Cubism keyforms.
- The official Cubism Core checks the export against the rig, vertex by vertex.
- So you tune motion once, in the rig, and re-export. You never hand-edit keyforms.

## What's here
- `template/`: the working project. Copy it to start: `cp -r <skill>/template <project>`. Its README has the commands.
  - `tools/check_layers.py`: raw layers vs master → OK/REDO per layer, a fix-up prompt, `assets/layer_check.png`.
  - `tools/process_assets.py`: raw layers → parts + `model.json`.
  - `web/`: renderer, rig, physics, lip sync, and a Core-based viewer (`cubism.html`).
  - `tools/export_vts.py`: bakes the rig into a VTS model folder; `--install` copies it into VTS.
  - `tools/verify_vts.py`: export vs rig in the official Core; `--visual` adds screenshot contact sheets.
  - `tools/moc3/`: moc3 reader, writer and builder, our evaluator, a Core runner, and tests. `NOTES.md` has the byte-level format.
  - `tools/vts/`: VTS locator, vtube.json template, OpenSeeFace install and launcher, load test, physics tuner.
  - `tools/render_showreel.py`, `prompts/avatar.md`: a complete prompt set for one example character.
- `references/`: read the one for the stage you're in.
  - `art.md`: master prompt, the one-shot (all layers) prompt, per-part prompts, layer checking, plus known image-model failures and fixes.
  - `slicing.md`: how raw layers become parts and anchors.
  - `rig.md`: parameters, sign conventions, head turn, blink, body, neck, expressions, physics, pose-sheet gate.
  - `cubism-export.md`: moc3 library, Cubism semantics that bite, keyform baking, atlas/UV, json files, add-a-parameter recipe.
  - `vtube-studio.md`: vtube.json mappings, auto-breath, safe install, load test, logs.
  - `linux-vts.md`: Proton, webcam 0 FPS fix (native OpenSeeFace + ip.txt), camera fps, launching VTS without Steam.
  - `extras.md`: deterministic showreel video, Tailscale HTTPS access, OBS.

## Requirements
- `uv` for the Python scripts (PEP 723 inline deps).
- `node` for running rig.js and the Core.
- Chrome or Chromium + Playwright, for `--visual`, screenshots and the showreel.
- `ffmpeg`, for the showreel.
- The official Cubism Core for Web: `tools/fetch_cubism_core.sh` downloads it into `tools/vendor/` (gitignored).
  It is under the Live2D Proprietary Software License, so never commit, bundle or redistribute it.

## Workflow

Work in milestones and **finish and verify each one before starting the next**. A verified half pipeline is worth more than a broken whole one.
Every gate has two parts:
- **a number** (a script's PASS lines, hashes, error stats);
- **a picture you actually look at** (contact sheets, zoomed on eyes, neck and mouth). Most rig bugs (torn neck, ghosting, folding) pass every numeric check.

Commands that take longer than about a minute (showreel renders, big verify runs) should log to a file; give the user a `tail -f`.

1. **Art** (`references/art.md`)
   - **Fast path:** one prompt in a new Gemini chat returns the master plus all 13 layers. Run `uv run tools/check_layers.py`, then paste the fix-up message it prints into the same chat. Repeat until every layer is OK. Tested: 2 messages in total.
   - **Fallback, per part:** in the same chat as the master, one edit per part, each prompt starting "Edit the master image". Don't re-upload the master per part (re-uploaded SynthID-marked outputs break).
   - If your image tools fail, write the prompts and let the user generate them in the web UI. Downloads go in at full size from the chat; a share link serves half size.
   - Gate: `check_layers.py` reports every layer OK, and you've looked at `assets/layer_check.png`.
   - Expect to fix irises, lens haze and the closed-eye shape in code or with one extra generation.
2. **Slice** (`references/slicing.md`): `uv run tools/process_assets.py`.
   - Gate: look at `assets/preview.png` zoomed in, and check the alignment metric.
3. **Rig** (`references/rig.md`): serve the project (`python3 -m http.server`) and open `/web/`.
   - Gate: a headless pose sheet covering angles ±30 and combos, the blink sequence, mouth, gaze, and each parameter's ends.
   - Check: the outline keeps its shape, the jaw stays on the neck, no ghosting or folding.
4. **Export + verify** (`references/cubism-export.md`): `uv run tools/export_vts.py`, then `uv run tools/verify_vts.py --visual`.
   - Gate: the same sha256 on two runs, consistency PASS, fidelity max ≤ ~1.5 px and p99 ≤ 1 px, opacity checks pass.
   - Look at the rig-vs-Core sheet.
5. **VTube Studio** (`references/vtube-studio.md`): make sure VTS is **closed**, then run `--install`.
   - Gate: the VTS log shows `.moc3 consistency check passed` and `Finished loading model`, via the user reloading or `tools/vts/vts_load_test.py`.
6. **Linux** (`references/linux-vts.md`): if tracking shows 0 FPS under Proton, set up native OpenSeeFace + `ip.txt`.
7. **Extras** (`references/extras.md`): showreel video, remote access, OBS.

If the user's character has different parts (no glasses, ponytail, hat, twin tails), adapt slicing (`ORDER`, `SPLIT`, `WHOLE`), the per-layer parallax `K` table and physics in `rig.js`, and the exporter's hierarchy. Each of these is a small table near the top of its file.

## Adding or changing a parameter (the recurring job)
1. **Rig.** Implement it in `rig.js` (`PARAMS` plus `setLocal`, or a body/head term), **linear or piecewise linear in the parameter**, so the export needs keys only at its ends (and 0).
2. **Export.** Add a `PARAM_META` display name and group, keys on the affected meshes in `export_vts.py`, and a VTS mapping copied from a stock model's convention.
3. **Verify.** Add the parameter's extremes to the `verify_vts.py` edge cases and visual poses, combined with head angles.
4. **Gate.** Export twice (same hash), run verify (PASS), and look at the rig-vs-Core sheet. Then install with VTS closed.

## Hard-won rules (each cost a debugging round)
- **Keys at both ends of every binding.** More than about 0.001 past an object's last key, the Core *hides* the object and all its children. Keys closer than 0.002 snap together.
- **Head turn = parallax.** Layers slide by per-layer factors over a fixed outline, soft-limited with tanh. Warping the whole head deforms it and detaches it from the neck.
- **The neck is its own part**, blended from head motion at the top to body motion at the bottom.
- **Blink = lid slide + eye-white clip**, then a late swap (EyeOpen 0.045→0.05) to a **neutral ‿ closed-eye line where the lids meet**. A cross-fade ghosts; a ∩ "happy" closed eye jumps.
- **Cubism +AngleZ is clockwise on screen.** Check every sign against a stock model (hiyori) instead of assuming.
- **BodyAngleX is yaw, BodyAngleZ is roll.** Mixing them up makes head turns lean the body.
- **UVs.** moc3 stores v top-down and the Core reports 1−v. A wrong flip loads fine but renders blank.
- **Atlas.** Use an edge-bleed margin (8 px) around every part, or edges get dark fringes.
- **ParamBreath needs VTS's auto-breath entry:** empty Input plus `UseBreathing: true`. Stock hiyori and akari don't have one.
- **VTS overwrites the loaded model's vtube.json when it quits.** Install only while it's closed, and preserve `SavedModelPosition` and other VTS-saved state.
- **A relaxed face reads MouthSmile ≈ 0.5.** Map eye smile and blush from 0.5 and 0.6 upward so they're off at rest.
- **Unique ModelID per model**, or VTS mixes up saved state.
- **Linux/Proton: the Windows tracker gets no frames.** Use native OpenSeeFace + `ip.txt` (`ip=127.0.0.1`, `port=11573`), restart VTS, and disable the webcam's `exposure_dynamic_framerate` for 30 fps in dim light.

## Diagnosing a user report
| Report | Likely cause | Where |
|---|---|---|
| "VTS sees my webcam but 0 FPS" (Linux) | Wine DirectShow gets no frames | `linux-vts.md` |
| "Breathing doesn't work in VTS" | No auto-breath mapping for ParamBreath | `vtube-studio.md` |
| A part disappears at some slider value | Binding missing a key at min/max | `cubism-export.md` |
| Head deforms or detaches when turning | Whole-head warp; no separate neck | `rig.md` |
| Blink ghosts or the eye line jumps at the end | Cross-fade, or wrong closed-eye art | `rig.md`, `art.md` |
| Model loads but renders blank or garbled | UV v flip, or atlas placement | `cubism-export.md` |
| Expression always half-on (blush, eye smile) | MouthSmile rest ≈ 0.5 mapped from 0 | `vtube-studio.md` |
| New mappings gone after VTS restart | Installed while VTS was running | `vtube-studio.md` |
| Model position reset after reinstall | Install replaced vtube.json wholesale | `vtube-studio.md` |
| Tracking choppy (~12 fps) in a dim room | Webcam dynamic framerate | `linux-vts.md` |
| Brow expressions invisible | Brows under the bangs (art/draw order) | `art.md`, `slicing.md` |

## Etiquette with the user's stuff
- **Raw art is read-only.** Treat `assets/raw/` as the user's originals: regenerate `assets/parts/` instead. Give each new character its own project folder, so new downloads never land on another model's art.
- **The VTS install is theirs.** Write only the model folder (and `ip.txt` for Linux tracking). Back up any config before touching it and restore it after a test.
- **Warn before opening windows.** Say so before launching VTS or anything that opens a window or turns on the webcam.
- **Camera privacy.** Never save or view camera frames while debugging; frame rates and mean brightness are enough.
