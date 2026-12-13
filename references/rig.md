# The web rig (source of truth)

`web/` is a no-build WebGL2 renderer, about 550 lines plus the rig.
`web/rig.js` turns a parameter set into per-part vertex positions (canvas units) and alpha.
Everything downstream (Cubism keyforms, verification, the showreel) samples this one function, so **tune here, then re-export**.
Never hand-edit exported keyforms.

One rig serves both kinds of model (`art.md`). A part's rigging exists only when the part does (glasses, monocle, ahoge, hairpin, arms, skirt, legs). A model with an `arm_r/l`, `skirt` or `legs` part is **full body** (`FULL_BODY` in `rig.js`): it gets the body terms, springs and the bust below, and the bust-up values stay what they were.

## Contents
- Files
- Scale: S
- Parameters and sign conventions
- Meshes
- Head turn (the part that is easy to get wrong)
- Head tilt, body, neck, breath
- Full body: body, arms, skirt, legs
- Eyes: blink, gaze, eye smile
- Brows, mouth, cheek
- Physics (`physics.js`)
- Viewer motion and flags
- Gates: pose sheets, physics clip, check_cuts

## Files
- `rig.js`: PARAMS, mesh grids, `Rig.update(P, dt, snap)` → `part.verts`, `part.alpha`. `setLocal` holds per-part local deformation; `update` composes turn, head and body transforms.
- `physics.js`: one damped spring per physics part (`SPRINGS`, `springsFor`). `snap(P)` jumps to rest, for deterministic stills.
- `motion.js`: pointer following, idle sway, auto-blink and breathing for the demo. It also moves the body like VTS does (see "Viewer motion").
- `lipsync.js`: mic volume drives ParamMouthOpenY. Needs HTTPS or localhost for getUserMedia.
- `renderer.js`: textured meshes. A `clip` part is drawn only inside its clip parent's alpha (stencil), mirroring the Cubism mask.
- `ui.js`: sliders are generated from PARAMS. `H` hides the panel (handled in `main.js`).
- `cubism.html` / `cubism.js`: the same page driven by the **exported .moc3 through the official Core**, for side-by-side checks. Same query flags, plus `model=`.
- Tools that drive the page headlessly: `tools/pose_sheet.py`, `tools/physics_clip.py`, `tools/check_cuts.py` (below).

## Scale: S
The rig's absolute-pixel constants (cell sizes, 2 px lid tuck, the 30 px closed-eye arch, ...) were tuned where the eye-white pair was 467 px wide. The `Rig` constructor computes **S = this model's eye-white pair width / 467** and multiplies them (1.25 on the first full-body run, ≈ 0.5 on 864x1152 bust-up art). The exporter's and verifier's tolerances scale with S too (`cubism-export.md`).
Rule: **a pixel constant that doesn't scale with S works on one art size and breaks on another.** Mark every new one `px` and scale it.

## Parameters and sign conventions
Use the standard Cubism ids so VTube Studio and other tools map them without renaming.

| id | range | + means |
|---|---|---|
| ParamAngleX / Y / Z | ±30 | look to viewer's right / up / tilt to viewer's left (counter-clockwise; **Cubism's +Z is clockwise, so negate on export**) |
| ParamEyeLOpen / ROpen | 0..1 (def 1) | open |
| ParamEyeLSmile / RSmile | 0..1 | happy eyes |
| ParamEyeBallX / Y | ±1 | look right / up |
| ParamBrowLY / RY | ±1 | brow up |
| ParamBrowLForm / RForm | ±1 | +1 happy/gentle, −1 angry |
| ParamMouthOpenY | 0..1 | open |
| ParamMouthForm | ±1 | +1 smile, −1 frown |
| ParamMouthX | ±1 | mouth to viewer's right |
| ParamCheek | 0..1 | blush opacity |
| ParamBodyAngleX / Y / Z | ±10 | yaw to viewer's right / chest up / lean clockwise |
| ParamBreath | 0..1 | inhale |
| ParamMonocle | 0..1 (def 1) | monocle shown: opacity of `monocle` + `monocle_chain` (only with a monocle) |

Physics outputs (export only; the rig keeps them as spring scalars). Each exists when its part does:

| id | spring | +1 means |
|---|---|---|
| ParamHairFront / SideL / SideR / Back | hair_front, hair_side_l/r, hair_back | tip swings to the viewer's right (hiyori's convention) |
| ParamHairAhoge | ahoge | tip swings right |
| ParamMonocleChain | monocle_chain | chain tip swings right |
| ParamSkirt | skirt | hem swings right |
| ParamArmRSway / ArmLSway | arm_r, arm_l | hand swings right |
| ParamBustY | bust (full body only) | chest up |

`_L` is the character's left (image right). BodyAngleX is a **yaw**, not a roll; the roll is BodyAngleZ.
Getting this wrong makes VTube Studio's head turn lean the body sideways.

## Meshes
Each part is a regular grid over its rect. The base cell is 40 px × S, capped at 24 cells per side. Finer where deformation needs it:
- eye whites: 8 px × S, so the lid clip edge stays crisp;
- neck: 10 px × S;
- mouths: 10 px × S columns, for smooth corner bends;
- brows and closed eyes: 12 px × S columns;
- big full-body parts (arms, skirt, legs): one coarse cell of 120 canvas units;
- the full-body body: 60 canvas units (cap 36), so the bust ellipses deform smoothly.

The exported art mesh is exactly this grid (vertex i = rig vertex i), which makes verification a direct vertex comparison. Meshes use normalised UVs and canvas-unit rects, so a part with a different texel density needs no renderer change.

## Head turn (the part that is easy to get wrong)
The first attempt warped the whole head like a cylinder. It deformed the outline and tore the head off the neck.
What works is the Live2D way: **the head outline stays put and the layers slide across it** (parallax).

- **Shift per layer.** A layer moves `k · S`, where `S` is a soft-limited turn: `S(a) = S_MAX·tanh(1.2·a/30)/tanh(1.2)`. (Not the scale S above: this is the turn.)
  - S_MAX = 7.5% of the face width horizontally and 5% of the face height vertically (the nose's shift at ±30).
  - The tanh soft limit keeps ±30 from collapsing the far side into a sliver.
- **k per layer.**

  | Layer | k |
  |---|---|
  | nose | 1 |
  | glasses | 0.95 |
  | monocle (rim and chain) | 0.9 |
  | eyes, lids, brows | 0.8 |
  | mouth | 0.7 |
  | cheek blush | 0.6 |
  | bangs | 0.55 in the middle, 0.15 at the edges and top |
  | hairpin | 0.5 |
  | side hair | 0.3 |
  | ahoge | 0.2 |
  | face outline | 0.1 (more inside the face oval, up to 0.45, and near the chin tip, 0.25) |
  | back hair | −0.3 (moves opposite) |

- **Perspective on features.** The far eye narrows to 0.85 and the near eye widens to 1.05, as a quadratic in x around the face centre. AngleY squashes features vertically to 0.94 toward the nose line.
- **Keep it subtle.** A larger S_MAX looks like the face sliding across the head.

## Head tilt, body, neck, breath
- **AngleZ** rotates the head group about the **chin point** (`anchors.neck`).
- **Side-hair tuck.** On the lowered side of a tilt, the side hair shortens toward its root (up to 35% at |Z| = 30), so it doesn't lie on the shoulders.
- **Body.** All terms are sums, so they compose exactly and export with few keys.

  | Term | Bust-up | Full body |
  |---|---|---|
  | BodyAngleZ roll, about the waist (body bottom centre) | 0.3°/unit | 0.5°/unit |
  | BodyAngleX yaw: the upper torso slides by this share of the body width at ±10 | 2% | 3% |

  - **Yaw weight** is 0 at the bottom edge and 1 near the shoulders. The far shoulder narrows by up to 1.5%. The top 20% of the body height (shoulders and neck) moves rigidly, so the neck shifts rigidly.
  - **BodyAngleY (pitch):** the torso rises by 1.25% of the body height at +10.
  - **Breath:** vertical scale of 1% from the bottom edge, **applied only to points above the waist** (otherwise the skirt stretches). About 12 px at full inhale on a 2304 px canvas: subtle, like the stock models.
- **The head group follows the body's neck point.**
- **The neck is its own part.** Its top follows the head transform and its bottom follows the body. It is blended with `smoothstep(top, bottom, y)` per column using `neck_profile`. That keeps the jaw on the neck at full tilt.

## Full body: body, arms, skirt, legs
- **Body** pivots at the waist (the body part's bottom).
- **Legs** are static.
- **Skirt** follows the body with a weight of 1 at the hip and 0.35 at the hem (smoothstep in y), then sways about the followed hip (the `skirt` spring).
- **Arms** are the hard part: a rigid arm slides against the bust, and the body art has **no flank painted under the upper arm** (its edge is the bust outline), so any motion of the upper arm against the torso opens a background strip. What works:
  - each arm vertex = `lerp(bodyT(v), rigid shoulder follow, smoothstep(t0, 1, t))`, t = its rest projection on the shoulder → hand axis;
  - `t0` = the arm's lowest contact with the body art (anchor `arm_contact_r/l`, `slicing.md`) + one mesh cell, so no triangle holding art that touches the torso leaves it (t0 ≈ 0.39, at the elbow);
  - so the contact zone is exactly where the torso puts it (0 px in every pose) and the forearm hangs;
  - the arm sway then **bends** the arm: a turn about the followed shoulder by `sway · smoothstep(t0, 1, t)`. Upper arm body-locked, forearm swings.
- **Bust** (spring `bust`, scalar s in −1..1): a dy warp of the body mesh inside two soft chest ellipses, from the body rect's fractions: centres ±0.24 of the width, 0.53 of the height down; radii 0.22 w × 0.125 h; amplitude 1.5% of the body height. Full body only: the ellipses were fitted to a torso drawn without its arms.
- **The seam metric** (arm-vs-torso displacement in the contact zone): a rigid arm sway added 95–139 px; the bend gives 0.00 px across BodyX/Y/Z ±10, breath and sway.

How the arm seam was found (so the next person looks in the right place): a viewer that only moved BodyAngleX ±4 hid it. "Arms sway a lot but the body sways a bit, making the arm cut visible" showed it once the body moved like VTS; a rigid shoulder follow still slid up to 36 px at BodyX ±10, because the body's yaw/pitch weight falls toward the waist. Fix order: bend instead of turn, then follow the torso transform in the contact zone, then stronger body motion (roll 0.3 → 0.5, yaw slide 0.02 → 0.03) with a smaller arm spring (max 6 → 3°).

## Eyes: blink, gaze, eye smile
(Pixel values here are at template scale; the rig multiplies them by S.)
A cross-fade between open and closed art ghosts. What works is a Live2D-style lid:
- **Closing:** the upper lash slides down and flattens toward 0.5 of its height. The lower lash rises 10% of the eye height.
- **Lid clip:** the eye white is clipped to the lid line (the `lid_profile` of the lash's lower edge, moved like the lash) and to the raised bottom. Irises are masked by the eye white, so they follow.
- **Art swap:** only at the very end (EyeOpen 0.045 → 0.05) does the open-eye art hand over to `eye_closed_*`. That art must be a **neutral ‿ line placed where the lids meet**; otherwise the line jumps at the swap.
- **Crease:** fades with `smoothstep(0.4, 0.9, open)`.
- **Gaze:** iris travel is 15% of the eye width and 12% of its height. More hits a hard edge at the inner corner.
- **Eye smile:** the lower lash rises a further 12% of the eye height, and the eye white is clipped there. The closing lid meets the raised lid. The closed art bends into an arch: its centre rises 30 px, falling off as 1 − t². The result is ^ ^.

## Brows, mouth, cheek
- **Brows.**
  - BrowY moves ±10 px, and the brow drops 4 px as the eye closes.
  - BrowForm is a quadratic bend along the brow (t = −1 at the outer end to +1 at the inner end).
  - Angry: inner end down about 13 px, outer end up about 8. Happy: inner end up about 5, middle up 6.
  - Brows hidden under bangs barely show; decide the draw order or art early.
- **Mouth.**
  - The closed and open mouths cross-fade with `smoothstep(0, 0.2, open)`. The open mouth scales vertically 0.35 → 1 from about 30% down its height.
  - **MouthForm:** a quadratic corner lift, ±0.42 × half-width at the mesh edges, plus ±5% width.
  - **MouthX:** a shift of 12% of the mouth width plus a 3 px tilt.
- **Cheek:** opacity = ParamCheek, k = 0.6, with the same perspective as the features.
- **Monocle toggle:** ParamMonocle multiplies the opacity of `monocle` and `monocle_chain`.

## Physics (`physics.js`)
- **Model:** each spring is damped, driven by head and body angles and their velocities, and outputs one scalar: degrees of sway about the part's **root**, or s in −1..1 for the bust. A scalar per id is all the exporter has to bake. A model runs the springs of the parts it has (`springsFor`).
- **Inputs:** `hx hy hz` = AngleX/Y/Z, `bx by` = BodyAngleX/Y, `bz` = −BodyAngleZ × the body roll (deg). Per spring:
  - `rest`: the equilibrium = Σ coef × input (gravity: it hangs);
  - `vel`: + coef × the low-passed input velocity (the tip lags the motion).
- **Root:** `top` / `bottom` = centre of the part's top / bottom edge, or a model anchor (`chain_root`, `hip`, `shoulder_r/l`). Sway turns a vertex by `sway · weight^1.5`, weight 0 at the root to 1 at the far end. The chain is the exception: weight 1, rigid, because its counter-rotation (0.9 × head Z) would bend it otherwise.
- **Clamp:** hair sway is clamped to ±1.3 × max. The export maps the param ±1 to that range.

Springs of a **full-body** model (tuned on long hair):

| Part | root | freq Hz | damping | max |
|---|---|---|---|---|
| hair_front | top | 2.4 | 0.25 | 2.5° |
| hair_side_l / r | top | 1.7 / 1.85 | 0.15 | 16° |
| hair_back | top | 3.4 | 0.50 | 13° |
| ahoge | bottom | 3.0 | 0.12 | 10° |
| monocle_chain | chain_root | 1.2 | 0.08 | 35° |
| skirt | hip | 2.0 | 0.30 | 4° |
| arm_r / l | shoulder | 1.8 | 0.25 | 3° |
| bust | (warp) | 3.2 | 0.18 | 1 (s) |

A **bust-up** model keeps the template's hair, tuned on a chin-length bob: side locks 1.7–1.85 Hz, damping 0.15, max 4.5°; bangs 2.4 Hz, 0.25, 2.5°; back hair 3.4 Hz, 0.5, 1.5°; no bust spring.
- **Gravity matters at large tilts.** With long hair, the raised side must hang at AngleZ ±30 (side gz 0.5, back 0.4), else it splays out.
- **Springy vs heavy.** Ahoge and chain are light; hair gets stiffer toward hair_back; arms and skirt are heavy.
- **Stills:** `snap(P)` gives deterministic stills for screenshots and verification; `sway=id:value` in the viewer pins an output.

## Viewer motion and flags
**A full-body viewer that doesn't move the body hides full-body bugs.** The first viewer moved only BodyAngleX ±4 while VTS drives the whole body from the face, and the arm seam only showed once the body moved. `motion.js` now mirrors the exported vtube.json mapping:
- BodyAngleX = AngleX / 3 (+ 1.5 sin idle);
- BodyAngleY = AngleY / 4.5 (FaceAngleY drives AngleY × 1.5 and BodyAngleY at 1/3);
- BodyAngleZ = −AngleZ / 3 (+ 2 sin idle): rig AngleZ is counter-clockwise, Cubism BodyAngleZ clockwise;
- smoothing 0.6 s for the body, 0.3 s for the head. Check: pointer (0.8, −0.5) gives BodyX 7.92, BodyY −2.20, BodyZ −1.32.

Viewer query flags (`web/index.html`; `cubism.html` takes the same):

| Flag | Does |
|---|---|
| `still=1` | deterministic still (no animation loop, springs at rest) |
| `panel=0` | hide the slider panel |
| `bg=0` / `bg=<gray 1-255>` / `bg=<css colour>` | transparent (OBS) / that gray / that colour |
| `mesh=1` | draw the mesh wireframe |
| `ParamX=value` | set a parameter, e.g. `ParamAngleX=30` |
| `view=head` / `view=x,y,w,h` | frame a region (canvas units), so the head renders at real texture detail |
| `tex=<dir>` | load textures from `<dir>/parts/` (project-relative); `check_cuts` uses it |
| `sway=id:deg,...` | pin physics outputs (still mode only; bust −1..1) |
| `manual=1` | no animation loop; stepped from outside at a fixed dt (`physics_clip.py`) |

## Gates: pose sheets, physics clip, check_cuts
After every rig change, render and **look at** the results.

**1. Pose sheets: `uv run tools/pose_sheet.py [--only head|body|torso|shoulders]`.** Headless, via Playwright (`uv run --with playwright playwright install chromium` once). Log `renders/pose_sheet.log`.
- `assets/pose_sheet_head.png`: `view=head`, 720x855 cells.
- Full body only: `pose_sheet_body.png` (576x1024 cells), `pose_sheet_torso.png` (chest close-up for the bust bounce) and `pose_sheet_shoulders.png` (both shoulders at 3× zoom; then the arms' inner edges along the bust, and the whole arms for the bend; 36 cells in all, including the bust-edge X/Y/Z combos).
- Poses of an absent optional part are left out. The close-up boxes (`BUST_EDGE`, `WHOLE_ARMS`) are canvas boxes of the full-body example: adapt them for another character.
- Cover: rest; AngleX ±30, AngleY ±30, AngleZ ±30 and combos; blink at 1 / 0.6 / 0.3 / 0.1 / 0; mouth open; gaze extremes; each new parameter at its ends; full body: body ±10 and the spring extremes.
- Check: the outline keeps its shape; the jaw stays on the neck; no ghosting at the blink swap; no mesh folding; the iris stays inside the eye; no arm/torso gap.

**2. Physics clip: `uv run tools/physics_clip.py`.** A scripted 4 s motion (30 fps, 120 frames): head shake X ±25, head tilt Z ±20, body sway Z ±8. Full body next to the head close-up, fixed dt, so two runs give the same frames. Writes `renders/physics_clip.mp4` and `assets/physics_clip_sheet.png` (12 frames). Needs Playwright's Chromium and ffmpeg. Look for flapping, chains that bend, a skirt that stretches.

**3. Hidden cut edges: `uv run tools/check_cuts.py`.** A part's alpha boundary that the parts above cover at rest can be slid into view by motion (`art.md`, "Hidden edges"). The checker finds those bands, renders marker textures through the real viewer (`tex=`), sweeps poses and ranks the exposed length by part.
- **Full run:** ~50 poses (52 on the first full-body run; the count follows the model's springs): head ±30 X/Y/Z, body ±10, every spring at ±max × over, breath, combos, the VTS repro. **~6.5–7.5 min** on the full-body example. Writes `renders/check_cuts.log`, `renders/check_cuts.json`, `assets/cuts_check.png` (the top open offenders, real art | marker).
- **Quick mode, the inner loop:** `uv run tools/check_cuts.py --only hair_back --quick` (parts comma-separated: `--only hair_back,body`). It sweeps rest, AngleX/Y/Z ±30, the VTS repro poses and the selected parts' own spring extremes, in **4–30 s**, and writes `renders/check_cuts_quick.{log,json}` + `assets/cuts_check_quick.png`, so the full run's outputs stay. `--out NAME` picks another suffix.
  - Per-part numbers equal the full run's. **Background holes are counted inside a crop: compare them only with the quick run's own rest pose.**
- **Lock:** a run takes an exclusive flock on `<log>.lock`. A second run on the same output name exits with code 2 and prints the holder's pid, start time and arguments. Runs with different `--out` names can run at once.
- **`--parts DIR`** checks another copy of the parts (a folder named `parts` inside the project), e.g. the parts from before a fix.
- **Reading it:** *exposed* = the edge shows; *open* = background lies next to it (a real hole), as opposed to *closed* (another part's matching art continues there). *cut* = a hard edge, the bug class; *outline* = a drawn outline, meant to be seen. A component counts if it is ≥ 3 render px thick. Only **open cut** exposure matters; at the end of the first full-body run none was left on hair_back.
- **Known false positives:** the body/arm "cut, open" hits at the shoulder tops under the side hair (outlined silhouette and strap seams, art-continuous when exposed), and a small one (69 u²) on the bust-up body at the drawn closing edge.
- **Scale:** its canvas-unit constants scale with the model's eye-pair span. Before that it was blind on small bust-up art: the slivers fell under its noise floor.
- **The fix is in slicing** (`underpaint_cuts`, `slicing.md`): re-run `process_assets.py`, then quick-check, and only at the end run the full check.

Numbers can't see most of these. Your eyes can.
