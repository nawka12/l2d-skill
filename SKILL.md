---
name: l2d-skill
description: >-
  Build a Live2D-style VTuber avatar (bust-up or full body) end to end and get it running in VTube Studio, without Cubism Editor:
  1. generate layered character art with an image-editing model (Gemini / Nano Banana prompts; full body as a master plus head/torso/legs tiles);
  2. slice it into parts;
  3. rig it in a WebGL mesh renderer (head-turn parallax, blink, physics for hair, ahoge, skirt, arms and bust, expressions);
  4. export a real Cubism .moc3 + model3/physics3/cdi3/vtube.json with a bundled moc3 writer;
  5. verify it against the official Cubism Core;
  6. install it into VTube Studio and fix VTS on Linux/Proton (webcam 0 FPS → native OpenSeeFace, started with VTS).
  Use this skill whenever the user mentions Live2D, Cubism, .moc3, model3.json, physics3.json, vtube.json,
  VTube Studio / VTS, OpenSeeFace, VTuber model rigging or parameters (ParamAngleX, ParamBreath, MouthForm, EyeSmile...),
  avatar art slicing for rigging, or wants a 2D avatar for streaming/OBS. Use it also for debugging an existing Live2D
  model or a VTS setup (breathing not moving, parts vanishing, tracking not working), even if they never say "Live2D".
---

# Live2D VTuber avatar: art → rig → Cubism .moc3 → VTube Studio

This skill packages a pipeline that was built and proven end to end, twice. A bust-up model (25 parameters) and a full-body model (32 parameters, 33 meshes: hair, ahoge, monocle chain, skirt, arm and bust physics) both load natively in VTube Studio, with face tracking, physics, auto-breath and expressions. One template serves both: `assets/raw/` decides the mode (no `*_tile.*` = bust-up, the master is the single tile; with tiles = full body).

**One idea holds it together: the web rig is the single source of truth.**
- `web/rig.js` maps parameters to mesh vertices.
- The exporter samples that function into Cubism keyforms.
- The official Cubism Core checks the export against the rig, vertex by vertex.
- So you tune motion once, in the rig, and re-export. You never hand-edit keyforms.

## What's here
- `template/`: the working project. Copy it to start: `cp -r <skill>/template <project>`. Its README has the commands.
  - `tools/check_layers.py`: raw layers vs master (or each tile) → OK/REDO per layer, a fix-up prompt, `assets/layer_check*.png`.
  - `tools/assemble_tiles.py`: full body only: places the tiles on one canvas (SIFT + RANSAC) → `assets/tiles.json`.
  - `tools/process_assets.py`: raw layers → parts + `model.json`; under-paints hidden cut edges.
  - `web/`: renderer, rig, physics (springs), motion, lip sync, and a Core-based viewer (`cubism.html`).
  - `tools/pose_sheet.py`, `tools/physics_clip.py`, `tools/check_cuts.py`: the rig gates (pose sheets, motion clip, hidden cut edges).
  - `tools/export_vts.py`: bakes the rig into a VTS model folder; `--install` copies it into VTS; `--fit-spec` feeds the physics fit.
  - `tools/verify_vts.py`: export vs rig in the official Core; `--visual` adds screenshot contact sheets.
  - `tools/moc3/`: moc3 reader, writer and builder, our evaluator, a Core runner, and tests. `NOTES.md` has the byte-level format.
  - `tools/vts/`: VTS locator, vtube.json and hotkey templates, OpenSeeFace install, tracker launcher and unit installer, load test, physics tuner and plot.
  - `tools/render_showreel.py`, `prompts/avatar.md` (bust-up), `prompts/fullbody.md` (full body): complete prompt sets for example characters.
- `references/`: read the one for the stage you're in.
  - `art.md`: master prompt, one-shot and per-part prompts, full-body tiles, layer checking, known image-model failures and fixes, hidden edges.
  - `slicing.md`: tiles.json, tile-space processing, HEAD_S, pipeline, underpaint_cuts, model.json, anchors.
  - `rig.md`: S, parameters, sign conventions, head turn, blink, body/arms/skirt/bust, the springs table, viewer flags, the three gates.
  - `cubism-export.md`: moc3 library, Cubism semantics that bite, hierarchy, keyform baking, atlas/UV, physics3 fit, sizes, add-a-parameter recipe.
  - `vtube-studio.md`: vtube.json mappings, auto-breath, exp3 + hotkey toggle, initial position, safe install, load test, logs.
  - `linux-vts.md`: Proton, webcam 0 FPS fix (native OpenSeeFace + ip.txt), tracker unit + Steam wrapper, camera and tracking fps, launching VTS without Steam.
  - `extras.md`: deterministic showreel video, physics clip, Tailscale HTTPS access, OBS.

## Requirements
- `uv` for the Python scripts (PEP 723 inline deps).
- `node` for running rig.js and the Core.
- Chrome or Chromium + Playwright (`uv run --with playwright playwright install chromium`), for `--visual`, pose sheets, `check_cuts`, the physics clip and the showreel.
- `ffmpeg`, for the showreel and the physics clip.
- Linux tracking: `systemd --user`, and `v4l2-ctl` for the camera.
- The official Cubism Core for Web: `tools/fetch_cubism_core.sh` downloads it into `tools/vendor/` (gitignored).
  It is under the Live2D Proprietary Software License, so never commit, bundle or redistribute it.

## Workflow

Work in milestones and **finish and verify each one before starting the next**. A verified half pipeline is worth more than a broken whole one.
Every gate has two parts:
- **a number** (a script's PASS lines, hashes, error stats);
- **a picture you actually look at** (contact sheets, zoomed on eyes, neck and mouth). Most rig bugs (torn neck, ghosting, folding) pass every numeric check.

Commands that take longer than about a minute (showreel renders, big verify runs, full `check_cuts`) should log to a file; give the user a `tail -f`.

1. **Art** (`references/art.md`). Pick the mode by the character: bust-up (head to waist) or full body.
   - **Bust-up fast path:** one prompt in a new Gemini chat returns the master plus all 13 layers. Run `uv run tools/check_layers.py`, then paste the fix-up message it prints into the same chat. Repeat until every layer is OK. Tested: 2 messages in total.
   - **Bust-up fallback, per part:** in the same chat as the master, one edit per part, each prompt starting "Edit the master image". Don't re-upload the master per part (re-uploaded SynthID-marked outputs break).
   - **Full body, tiles** (`template/prompts/fullbody.md`): the image model draws natively at 1K/2K, so a full-body master gives a ~80 px eye. One chat, four messages: a master (A-pose, a gap between arms and body) that only places things, then head / torso / legs close-ups redrawn at 2K, each with the layers inside it. `check_layers.py` checks each layer against its own tile and prints the fix-up. First pass: 6 of 14 head layers out of place, 5 back at 1K; one fix-up fixed 9, a second the eye whites.
   - If your image tools fail, write the prompts and let the user generate them in the web UI. Downloads go in at full size from the chat; a share link serves half size.
   - Gate: `check_layers.py` reports every layer OK, and you've looked at `assets/layer_check*.png`.
   - Expect to fix irises, lens haze and the closed-eye shape in code or with one extra generation.
2. **Slice** (`references/slicing.md`). Full body first: `uv run tools/assemble_tiles.py` (look at `assets/assembled_check.png`). Then `uv run tools/process_assets.py`.
   - Gate: look at `assets/preview.png` zoomed in, and check the alignment metrics.
3. **Rig** (`references/rig.md`): serve the project (`python3 -m http.server`) and open `/web/`. Three gates:
   - **Pose sheets** `uv run tools/pose_sheet.py`: angles ±30 and combos, blink, mouth, gaze, each parameter's ends; full body also body, torso and shoulders. Check: the outline keeps its shape, the jaw stays on the neck, no ghosting or folding, no arm/torso gap.
   - **Physics clip** `uv run tools/physics_clip.py` (full body, secondary motion).
   - **Hidden cut edges** `uv run tools/check_cuts.py`: iterate with `--only PART --quick` (4–30 s); one full run (~6.5 min, ~50 poses) to sign off. No open "cut" exposure may be left. Fix in slicing (`underpaint_cuts`), not in the rig.
4. **Export + verify** (`references/cubism-export.md`): `uv run tools/export_vts.py`, then `uv run tools/verify_vts.py --visual`.
   - Gate: the same sha256 on two runs, consistency PASS, fidelity max ≤ 1.5·S px and p99 ≤ 1·S px, opacity checks pass.
   - Look at the rig-vs-Core sheet. If you changed a spring, refit physics3 (`--fit-spec` + `tools/vts/tune_physics.mjs --eval`).
5. **VTube Studio** (`references/vtube-studio.md`): make sure VTS is **closed**, then run `--install`.
   - Gate: the VTS log shows `.moc3 consistency check passed` and `Finished loading model`, via the user reloading or `tools/vts/vts_load_test.py`.
   - A full-body export carries an initial `SavedModelPosition` (the body fills 90% of the window; confirmed in VTS 1.35.10). It only reaches a first install: `--install` keeps a user-saved position.
6. **Linux** (`references/linux-vts.md`): if tracking shows 0 FPS under Proton, set up native OpenSeeFace + `ip.txt`. Then `tools/vts/install_tracker.sh` and the Steam launch option `<HOME>/.local/bin/vts-with-tracker %command%`, so the tracker starts and stops with VTS. Nothing else starts it after a reboot.
7. **Extras** (`references/extras.md`): showreel video, physics clip, remote access, OBS.

Optional parts (glasses, monocle, ahoge, hairpin, arms, skirt, legs) are handled when their layer exists. If the character has other parts (ponytail, hat, twin tails), adapt slicing (`ORDER`, `SPLIT`, `WHOLE`), the per-layer parallax `K` table and `SPRINGS` in the rig, and the exporter's hierarchy. Each of these is a small table near the top of its file.

## Long checks and subagents
- **Iterate with `--quick`.** One unbriefed agent ran ~6 full `check_cuts` runs in 63 min (about $14 at API prices). A quick run on one part takes seconds.
- **Cap full runs in the brief** (e.g. "at most 2 full runs, the last one as the sign-off").
- **Backups go to a new directory each time.** Never copy over an older scratch backup.
- **Never two runs on one log.** `check_cuts` takes a lock on `<log>.lock`; a second run exits 2 and prints the holder. Wait for it, or use `--out NAME`.
- **Check numbers on the right baseline.** Quick-mode background holes compare only with the quick run's own rest pose.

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
- **Nothing starts the native tracker.** Install the persistent user unit + the `vts-with-tracker` Steam launch option. A transient `systemd-run` unit is deleted when stopped, so `systemctl --user start` fails afterwards. Tracking tops out at ~15-17 fps (OpenSeeFace's capture reader), even with a 26 fps camera.
- **Every px constant must scale with the art** (`S` in the rig, `HEAD_S` in slicing = eye-white pair width / 467). Unscaled, a small (864x1152) bust-up set could not be exported (`neck: body yaw/pitch is not a shift`). Verify tolerances scale with S too.
- **The image model paints only what shows at rest.** Covered edges (hair_back behind the neck, the body under the cut-out neck) are left unpainted or hard-cut, and motion slides the cover away. Slicing under-paints them (`underpaint_cuts`; the new free edge is *drawn* in the outline colour); `check_cuts.py` proves it. Never fix it in the rig.
- **A full-body viewer must move the body like VTS does** (`motion.js` mirrors the vtube.json body mapping). A viewer that moves only BodyAngleX hid the arm seam until the user saw it in VTS.
- **Arms bend below their contact with the bust, they don't turn rigidly.** The body art has no flank under the upper arm, so any upper-arm motion against the torso opens a background strip.
- **physics3: a "Y" output rests at the pendulum radius** and its Scale is never parsed: use an Angle output. A negative X input weight is `Reflect`. Fit with `--fit-spec` + `tune_physics.mjs`.
- **An exp3 toggle needs a hotkey.** Param (0..1) + `HideMonocle.exp3.json` at the model root + a hotkey with a deterministic `HotkeyID`. `--install` merges `Hotkeys` by `HotkeyID` and keeps `SavedModelPosition`.
- **VTS applies `SavedModelPosition` only at auto-load or by hotkey/API.** A model picked from the UI mid-session loads at the centre, scale 1.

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
| Background or a straight hair edge shows behind the neck when tilting the head (full body: Z ±30) | Hidden cut edge: the art was never painted there | `rig.md` (check_cuts), `slicing.md` (underpaint_cuts) |
| A strip opens between arm and torso when the body moves | Rigid arm sway; viewer didn't move the body | `rig.md` |
| "Gap" at the shoulder in a screenshot | May be opaque shading painted on the art, already there at rest: sample the pixel | `art.md` |
| Export asserts `neck: body yaw/pitch is not a shift` on small art | A px constant in slicing didn't scale | `slicing.md` |
| Full-body layer misplaced, or 1024 px instead of 2048 | Tile redrawn out of place or at 1K | `art.md` |
| Full-body model appears hugely zoomed in VTS | Bust-up `SavedModelPosition`, or the user's own saved framing | `vtube-studio.md` |
| Physics output rests off 0 or has the wrong amplitude in VTS | physics3 "Y" output, or a missing Reflect input | `cubism-export.md` |
| VTS shows 0 FPS after every reboot | Nothing starts the native tracker | `linux-vts.md` |
| Tracking steady at ~15 fps with a 26 fps camera | OpenSeeFace's capture reader caps it | `linux-vts.md` |

## Etiquette with the user's stuff
- **Raw art is read-only.** Treat `assets/raw/` as the user's originals: regenerate `assets/parts/` instead. Give each new character its own project folder, so new downloads never land on another model's art.
- **The VTS install is theirs.** Write only the model folder (and `ip.txt` for Linux tracking). Back up any config before touching it and restore it after a test.
- **Warn before opening windows.** Say so before launching VTS or anything that opens a window or turns on the webcam.
- **Camera privacy.** Never save or view camera frames while debugging; frame rates and mean brightness are enough. The tracker unit turns the webcam on whenever VTS runs: tell the user before installing it.
- **Screenshots.** Ask users to save them to `~/Pictures/Screenshots`. Spectacle's `/tmp` files expire before you can read them.
- **Finding VTS.** Use `tools/vts/locate.py` (`VTS_DIR`, else Steam's libraries). Never `find /`: it timed out.
