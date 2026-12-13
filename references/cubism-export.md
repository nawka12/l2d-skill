# Exporting to a real Cubism model (.moc3) without Cubism Editor

`uv run tools/export_vts.py [--name N] [--install]` (about 3 s, deterministic) writes `export/vts/<name>/`:
- `<name>.moc3`
- `<name>.model3.json`
- `<name>.physics3.json`
- `<name>.cdi3.json`
- `<name>.4096/texture_NN.png`
- `<name>.vtube.json`
- `HideMonocle.exp3.json` (only with a monocle)
- `icon.png`

`uv run tools/verify_vts.py [--name N] [--visual]` proves the result against the official Cubism Core.
`--fit-spec` prints the physics fit spec and exits (see "physics3"). Progress goes to `export/vts/export.log`.
Byte-level format notes are in `template/tools/moc3/NOTES.md`. Read it before changing the writer or the builder.

## Contents
- Why this works
- The moc3 library
- Cubism semantics that bite
- Baking the rig: hierarchy and key grids
- Textures, UVs, masks
- model3 / cdi3
- physics3: the fit flow and its traps
- Sizes and results
- Adding a parameter (recipe)
- Failure modes

## Why this works
`.moc3` is a column-oriented binary with no checksums. Its sections are listed in `schema.py`, and the reader and writer round-trip all 37 official sample models (v1/v2/v3/v5) byte-exact.
The `Builder` assembles a brand-new model from semantic objects (parameters, parts, rotation/warp deformers, art meshes, keyform grids), and the writer derives every index table.

Output is **moc3 v1 (SDK 3.0)**: the oldest version, read by every runtime, and VTube Studio ships v1 models. Use v2+ only if you need bilinear warps.

Keyforms are not hand-authored. The exporter **evaluates `web/rig.js` in Node** (`tools/vts/rig_eval.mjs`, overriding physics sway) at every point of each object's key grid, and stores the rig's own vertex positions.
- Rigid motion (body and head angles, pivots, neck shifts) is **fitted from rig output** into rotation deformers, not copied from constants.
- So the export can't drift from the rig: change the rig, re-export, re-verify.

## The moc3 library (`tools/moc3/`)
- `read(bytes)` / `write(model) -> bytes` work on column tables.
- `Builder(width, height, pixels_per_unit, origin)` with:
  - `add_parameter(id, min, max, default)`, `add_part(id, parent)`;
  - `add_rotation_deformer(id, forms=[RotationForm...], keys=[(param, [k...]), ...], parent=...)`;
  - `add_warp_deformer(id, rows, columns, forms=[WarpForm...], keys, parent)`;
  - `add_art_mesh(id, uvs, indices, forms=[MeshForm...], keys, parent, texture, masks=...)`;
  - `.build(version=1)`.
- Form order: **the first key parameter varies fastest** (`form = i0 + n0·(i1 + n1·i2…)`).
- `evaluate.py`: our deformer math, matching the Core to about 5e-8.
- `core.py` → `core_eval(moc3, [param dicts])`: runs the **official** `live2dcubismcore.min.js` in Node and returns consistency, vertex positions, opacities, render orders and masks.
  - Fetch the Core with `tools/fetch_cubism_core.sh`.
  - It is Live2D-proprietary: never commit or bundle it.
- `test_moc3.py`: round-trip of the VTS samples (found automatically) plus from-scratch models checked in the Core.

## Cubism semantics that bite (all verified against the Core)
- **Canvas.** `pixel = unit·PPU + origin`, +y down in the file. The Core reports **+y up**.
  - The export uses PPU = canvas width, origin at the canvas centre.
  - A root rotation deformer gets `scale = 1/PPU`, so its children are in pixels around its origin. That's what Cubism Editor exports do.
- **Rotation deformers.** A positive angle turns **clockwise on screen**. Children are `origin + R(angle)·(scale·p)`.
- **Warp deformers.** Children use **0..1 coordinates within the grid**. The grid points are stored in the parent's space.
- **Interpolation.** Keyforms are multilinear in the cell around the parameter values. Values are clamped to [min, max].
- **Keys at both ends, or the object hides.**
  - More than about 1e-3 past an object's first or last key, the object is **hidden**: Core dynamicFlags bit0 = 0, outputs left stale. The hiding spreads to all descendants.
  - So **every binding needs keys at the parameter's min and max**, even when the value doesn't change there.
- **Key snapping.** The Core **snaps a parameter within 0.001 of a key onto that key**.
  - Keys must be ≥ 0.002 apart.
  - A narrow transition, like the blink art swap over EyeOpen 0.045–0.05, can only be a straight ramp between its end keys. Expect an opacity error of about 0.1 inside it; extra keys there make it worse.
- **Opacity.** Mesh opacity = form opacity × ancestor deformer opacities.
- **Draw order.** Interpolated, then `int(v + 0.001)`, then sorted within draw-order groups. The exporter keeps the model.json order as the render order at rest.
- **Masks.** A masked mesh is clipped to the union of its masks' alpha. Irises are masked by their eye white.

## Baking the rig: hierarchy and key grids

The optional parts (legs, skirt, arms, glasses, monocle, hairpin, ahoge) and their deformers, params and physics exist only when the model has them; the bust only for a full-body model.

```
(root)             legs (static, no keys); skirt (BodyX x BodyY x Breath x BodyZ x Skirt)
Rotation_Body      root, angle on BodyAngleZ (pivot = the waist)   -> body (BodyX x BodyY x Breath x BustY)
                                                                      arm_r / arm_l (BodyX x BodyY x Breath x ArmSway)
  Rotation_Head    Z x BodyZ x BodyX x BodyY x Breath, pivot = the body's neck point
                                                                    -> face, nose, glasses, hairpin, cheek, mouths (X x Y + their own keys)
    Warp_Eyes      X x Y: the feature turn (parallax + perspective) -> eyes, irises, lids, brows (local keys only)
    Rotation_HairSide / Rotation_HairBack   X x Y: constant turn shift -> side / back hair (sway params)
                   hair_front, ahoge: X x Y x sway directly under Rotation_Head
    Rotation_Monocle   identity, opacity = ParamMonocle (0, 1)      -> monocle (X x Y)
      Rotation_Chain   X x Y x MonocleChain: origin = the turned chain root, angle = sway -> monocle_chain
  Rotation_Neck    half the head angle, same keys and pivot         -> neck (X x Y x Z x BodyZ x Breath)
```

Rules that kept the file small and the fidelity sub-pixel:

- **Place keys where the rig curves.** AngleX/Y use 7 keys at [−30, −20.5, −11.5, 0, 11.5, 20.5, 30], placed for the tanh soft limit (max interpolation error 1.5% of the turn). The neck needs only 5.
- **Linear in a parameter → keys at its ends only.** Write expression terms as sums of per-parameter terms, linear in each. MouthForm, MouthX, Cheek, BodyY and BustY then need just [min, max]. Piecewise linear with a kink at 0 needs [min, 0, max] (BodyX, BrowForm).
- **Don't multiply grids.** Push transforms up into deformers (the head and neck follow the body through rotation origins), and assert in the exporter that what you moved up really is rigid. The neck mesh already has 5 bindings (X×Y×Z×BodyZ×Breath = 500 forms); folding BodyX/BodyY into its origin avoided 4500.
- **Rotating sway gets chord-spaced keys.** Linear interpolation between keys D degrees apart cuts an arc of radius r by `r·(1 − cos(D/2))`. `sway_keys(range, radius, tol)` spaces the keys so that stays under `0.4·S` px, with an even interval count so 0 is a key. A long swing gets as many keys as its arc needs, and a short one only a few. (The skirt's BodyZ keys went [−10, 0, 10] → [−10, −5, 0, 5, 10] for the 5° roll arc: max error 1.07 → 0.48 px.)
- **Arms are keyed directly under Rotation_Body** (BodyX3 × BodyY2 × Breath2 × ArmSway, chord-spaced), not through their own rotation deformer: the arm's contact zone follows the torso's transform and the forearm bends, which no rigid deformer does. The roll is Rotation_Body's (asserted).
- **Warp_Eyes** is a probe grid computed from the eye and brow rects (+ a margin × S), not a hard-coded size. A hard-coded one only fits the art it was drawn for.
- **Clipping makes things piecewise.** The eye white's lid clip needed EyeOpen keys every 0.025, plus 0.998 and 1, and EyeSmile keys at [0, 0.002, 0.25, 0.5, 0.75, 1]. The 0.002 key is there because the clip switches on just above 0. Measure the error with more random samples before and after adding keys.
- **Hair and other physics.**
  - Output params ±1 map to the rig's sway range (±max, hair ±1.3 × max). +1 = tip swings to the viewer's right, hiyori's convention. `SWAY_PARAMS` is the one table of id → param and sign.
  - Hair meshes are keyed on X × Y × sway (side hair also on AngleZ for the tuck: keys every 3.75° from 0 to 30 toward the lowered side).
- **Monocle toggle.** `Rotation_Monocle` is an identity deformer above both monocle meshes; the export bakes ParamMonocle as opacity 0 / 1 on it, so the meshes get no new keyforms. cdi3 shows it as "Monocle" under Accessories.
- **Sign conventions.** Cubism's +AngleZ is clockwise on screen, the opposite of the rig, so the exporter negates AngleZ. Our BodyAngleZ is already clockwise, so it isn't negated. That way VTS's FaceAngleZ leans the body the same way it tilts the head. Check signs against a stock model (hiyori) rather than assuming.

## Textures, UVs, masks
- **Atlas.** Shelf-pack the part PNGs into 4096² pages with an **8 px margin**. A part is packed at its **texture size** `tw × th`, not its canvas rect, and its UVs are `(ax + u·tw) / PAGE`, so tiles of different density live on one atlas. 33 parts fit one 4096 page; forcing 2048 pages (6 pages) also verifies.
- **Edge bleed.** Copy the nearest visible colour into transparent pixels (alpha kept). Otherwise mipmapping and bilinear filtering show dark fringes.
- **Straight alpha.**
- **UVs.** The moc3 stores v top-down, and the Core reports `1 − v`. The first export rendered **blank** until this flip was right. Verify UVs by sampling the atlas at Core UVs against the part PNG at rig UVs.

## model3 / cdi3
- **model3.json:** Moc, Textures, Physics, DisplayInfo. Groups: `EyeBlink` = [ParamEyeLOpen, ParamEyeROpen], `LipSync` = [ParamMouthOpenY]. **No `Expressions` list:** VTS-made models (akari, hiyori) don't have one, and VTS finds `HideMonocle.exp3.json` through the hotkey's `File` (it sits at the model root).
- **cdi3.json:** parameter display names and groups (Face, Eyes, Eyeballs, Brows, Mouth, Body, Hair, Accessories, Body Sway), part names, combined parameters (AngleX+Y, EyeBallX+Y). VTS shows these names.

## physics3: the fit flow and its traps
One 2-vertex pendulum per physics output (`SWAY_PARAMS`), modelled on hiyori's hair.
- **Inputs** are `(param, type, weight)`: hair takes AngleX (X, 20), AngleZ (Angle, 60), BodyAngleX (X, 20). Skirt and arms take BodyAngleX (X), BodyAngleZ (X, negative = **Reflect**) and BodyAngleZ (Angle). The bust takes AngleY and BodyAngleY (X).
- **Output** is **Angle**, with a Scale solved so the static gain matches the rig (param = Scale · rad(input angle)).
- **Reflect.** An X input weight may be negative; it is written as `Reflect`. Skirt and arms need BodyAngleZ as an X input too: with a larger body roll the spring's roll-velocity term dominates, and a pendulum with BodyZ only as its Angle input (gain fixed by the rest term) cannot lag that much (fit RMS 0.42 → 0.08 / 0.09 with the Reflect input).
- **Trap: a Y-type output.** In the Cubism Framework a "Y" output rests at the pendulum radius, not 0, and the Web Framework never even parses its Scale. So `ParamBustY` uses an **Angle** output (as hiyori's does), with its Scale fitted since its spring has no rest term.
- **The fit flow** (the dynamics were fitted with a port of the Cubism Framework pendulum driven by the same scripted motion as `physics.js`):
  1. `uv run tools/export_vts.py --fit-spec > spec.json`: this model's springs, body roll, sway ranges and Cubism parameter ranges;
  2. `node tools/vts/tune_physics.mjs --spec spec.json [--only id,id] [--eval] [--fps 30|60|144] [--curves FILE]`: searches radius, mobility, delay, acceleration and the X weights per output. `--eval` only scores the dynamics currently in the exporter. `--fps 30` / `144` with `--eval` checks that the fit holds at another VTS frame rate. Prints JSON (RMS and max error in param units) on stdout;
  3. paste the fitted dynamics into the `PHYSICS` table in `export_vts.py`;
  4. `uv run tools/vts/plot_physics_fit.py` plots rig vs pendulum per output → `export/vts/physics_fit.png`.
- **First full-body fit** (RMS still → fitted / max): hair_front 0.475 → 0.199 / 0.708, hair_side_l 0.301 → 0.125 / 0.383, hair_side_r 0.292 → 0.150 / 0.472, hair_back 0.231 → 0.167 / 0.431, ahoge 0.495 → 0.198 / 0.708, monocle_chain 0.524 → 0.208 / 0.589, skirt 0.599 → 0.077 / 0.325, arm_r/l 0.607 → 0.089 / 0.283, bust 0.575 → 0.104 / 0.411.

## Sizes and results
| Model | Params | Meshes | moc3 | Verify |
|---|---|---|---|---|
| Bust-up, first model (2304 px canvas) | 25 | | ~5 MB, 3941 mesh keyforms | max ≤ 1.5 px, p99 ≤ 1 px |
| Bust-up, 864x1152 art | 25 | 26 | deterministic | all PASS: max 0.724 ≤ 0.752, p99 0.415 ≤ 0.501 |
| Full body (first run) | 32 (10 physics) | 33 | 6.96 MB (6,960,896 bytes), 5009 mesh keyforms, one 4096 page, v1 | 17 PASS: max 1.244 ≤ 1.877, p99 0.776 ≤ 1.251 (S = 1.2513) |

- **Tolerances scale with S** (`rig.md`): max ≤ 1.5·S px, p99 ≤ 1·S px. A fixed pixel limit is too loose on small art and too tight on big art.
- **Determinism:** two exports give the same hashes. Gate on the sha256 of the moc3 and the texture.
- **The size gate is moc3 < ~8 MB.** Past it, multiplied key grids are the usual cause.

## Adding a parameter (recipe)
1. **Rig.** Add it to `PARAMS` in `rig.js` and implement it as a local deformation in `setLocal` or as a body/head term. Make it linear, or piecewise linear, in the parameter.
2. **New art?** Add the part to slicing and to the model.json order.
3. **Export.** Add `PARAM_META` (display name, group) and keys in the exporter, ends only if linear. Add the VTS mapping (see `vtube-studio.md`).
4. **Verify.** Add the parameter's extremes to `verify_vts.py` edge cases, and visual poses that combine it with head angles.
5. **Gate.** Export twice: same sha256 both times, moc3 < ~8 MB. `verify_vts.py` passes. Look at the rig-vs-Core contact sheet.

## Failure modes

| Symptom | Cause | Fix |
|---|---|---|
| A part vanishes at some parameter values (often at the max) | Its binding lacks a key at that end | Keys at min and max on every binding |
| Blank render, everything loads | UV v not flipped | moc3 v is top-down; the Core reports 1−v |
| Head tilts the wrong way in VTS | Cubism +Z = clockwise | Negate on export; compare with hiyori |
| Small jump or flicker at the blink end | Core 0.001 key snapping | Keys ≥ 0.002 apart; straight ramp across the swap |
| File balloons | Multiplied key grids | Use linearity; move rigid parts into deformer origins |
| VTS "moc3 consistency check failed" | Malformed tables | Run `core_eval`'s `hasMocConsistency` and `test_moc3.py` before installing |
| `neck: body yaw/pitch is not a shift` assertion on a smaller art set | A pixel constant in slicing didn't scale (the neck was cut too wide into the yaw-narrowing zone) | Scale every px constant by S / HEAD_S (`slicing.md`) |
| A physics output rests off 0 in VTS, or its amplitude is wrong | A "Y" output in physics3 (rest at the pendulum radius, Scale unparsed) | Use an Angle output |
| Skirt or arms swing too little or not at all behind the body roll | BodyAngleZ only as an Angle input | Add it as an X input too (Reflect), refit |
