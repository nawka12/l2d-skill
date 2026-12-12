# Exporting to a real Cubism model (.moc3) without Cubism Editor

`uv run tools/export_vts.py [--name N] [--install]` (about 3 s, deterministic) writes `export/vts/<name>/`:
- `<name>.moc3`
- `<name>.model3.json`
- `<name>.physics3.json`
- `<name>.cdi3.json`
- `<name>.4096/texture_00.png`
- `<name>.vtube.json`
- `icon.png`

`uv run tools/verify_vts.py [--visual]` proves the result against the official Cubism Core.
Byte-level format notes are in `template/tools/moc3/NOTES.md`. Read it before changing the writer or the builder.

## Contents
- Why this works
- The moc3 library
- Cubism semantics that bite
- Baking the rig: hierarchy and key grids
- Textures, UVs, masks
- model3 / cdi3 / physics3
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
- `read(path)` / `write(model, path)` work on column tables.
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

```
Rotation_Body      root, angle on BodyAngleZ (pivot = body bottom-centre)    -> body mesh (BodyX x BodyY x Breath)
  Rotation_Head    Z x BodyZ x BodyX x BodyY x Breath, pivot = body's neck point
                                                                            -> face, nose, glasses, cheek, mouths (X x Y + their own keys)
    Warp_Eyes      14x7 grid over X x Y: the feature turn (parallax + perspective)  -> eyes, irises, lids, brows (local keys only)
    Rotation_HairSide / Rotation_HairBack   X x Y: constant turn shift       -> side / back hair (sway params)
                   hair_front: X x Y x sway directly under Rotation_Head
  Rotation_Neck    half the head angle, same pivot                           -> neck (X5 x Y5 x Z5 x BodyZ x Breath)
```

Rules that kept the file small (5 MB with 25 params, 3941 mesh keyforms) and the fidelity sub-pixel:

- **Place keys where the rig curves.** AngleX/Y use 7 keys at [−30, −20.5, −11.5, 0, 11.5, 20.5, 30], placed for the tanh soft limit (max interpolation error 1.5% of the turn). The neck needs only 5.
- **Linear in a parameter → keys at its ends only.** Write expression terms as sums of per-parameter terms, linear in each. MouthForm, MouthX, Cheek and BodyY then need just [min, max]. Piecewise linear with a kink at 0 needs [min, 0, max] (BodyX, BrowForm).
- **Don't multiply grids.** Push transforms up into deformers (the head and neck follow the body through rotation origins), and assert in the exporter that what you moved up really is rigid. The neck mesh already has 5 bindings (X×Y×Z×BodyZ×Breath = 500 forms); folding BodyX/BodyY into its origin avoided 4500.
- **Clipping makes things piecewise.** The eye white's lid clip needed EyeOpen keys every 0.025, plus 0.998 and 1, and EyeSmile keys at [0, 0.002, 0.25, 0.5, 0.75, 1]. The 0.002 key is there because the clip switches on just above 0. Measure the error with more random samples before and after adding keys.
- **Hair physics.**
  - Output params ±1 map to the rig's sway range (±1.3 × max). +1 = tip swings to the viewer's right, hiyori's convention.
  - Hair meshes are keyed on X × Y × sway (side hair also on AngleZ for the tuck: 6 keys toward the lowered side).
- **Sign conventions.** Cubism's +AngleZ is clockwise on screen, the opposite of the rig, so the exporter negates AngleZ. Our BodyAngleZ is already clockwise, so it isn't negated. That way VTS's FaceAngleZ leans the body the same way it tilts the head. Check signs against a stock model (hiyori) rather than assuming.

## Textures, UVs, masks
- **Atlas.** Shelf-pack the part PNGs into 4096² pages with an **8 px margin**.
- **Edge bleed.** Copy the nearest visible colour into transparent pixels (alpha kept). Otherwise mipmapping and bilinear filtering show dark fringes.
- **Straight alpha.**
- **UVs.** The moc3 stores v top-down, and the Core reports `1 − v`. The first export rendered **blank** until this flip was right. Verify UVs by sampling the atlas at Core UVs against the part PNG at rig UVs.

## model3 / cdi3 / physics3
- **model3.json:** Moc, Textures, Physics, DisplayInfo. Groups: `EyeBlink` = [ParamEyeLOpen, ParamEyeROpen], `LipSync` = [ParamMouthOpenY].
- **cdi3.json:** parameter display names and groups (Face, Eyes, Eyeballs, Brows, Mouth, Body, Hair), part names, combined parameters (AngleX+Y, EyeBallX+Y). VTS shows these names.
- **physics3.json:** one 2-vertex pendulum per hair param, modelled on hiyori's hair.
  - Inputs: AngleX (X, weight 20), AngleZ (Angle, weight 60), BodyAngleX (X, weight 20).
  - Output: Angle, with a Scale solved so the static gain matches the rig (param = Scale·rad(input angle)).
  - Dynamics (radius, mobility, delay, acceleration) were fitted with `tools/vts/tune_physics.mjs`, a port of the Cubism Framework pendulum driven by the same head motion as `physics.js`.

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
