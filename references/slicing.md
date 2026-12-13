# Slicing: raw layers → parts + model.json

Full body only, first: `uv run tools/assemble_tiles.py` places the tiles (below). Then `uv run tools/process_assets.py` turns `assets/raw/*` into:
- `assets/parts/<id>.png`: cropped to the alpha bounding box plus padding;
- `assets/model.json`: canvas size, parts in draw order with canvas rects, texture sizes, tiles and optional `clip`, and anchors;
- `assets/preview.png`: master | rebuilt model | blink + open mouth, plus alignment metrics.

It is deterministic, and it never writes to `assets/raw/`. Re-run it whenever a raw image changes.
One code path serves both kinds of art:
- **Bust-up** (no `*_tile.*` in `assets/raw`): the master is the single tile (`"master"`, canvas = master px, k = 1, offset 0).
- **Full body:** every layer is the size of its tile and is processed in its own tile's pixel space. `assets/tiles.json` places each tile on the shared canvas.

Optional parts (glasses, monocle, ahoge, hairpin, arms, skirt, legs) are processed when their layer exists and skipped when it doesn't. For a character with other parts, adapt `ORDER`, `SPLIT`, `WHOLE` and any step for a part it doesn't have.

## Contents
- Assembling tiles (full body)
- Scale: HEAD_S
- Pipeline steps
- Hidden cut edges: underpaint_cuts
- model.json
- Anchors
- Gate (what to check)

## Assembling tiles (full body)

`uv run tools/assemble_tiles.py` measures where each tile sits. It stores transforms only: no layer is resampled to disk. `--selftest` runs it on fake tiles cut from the master (known truth).
- **Method.** SIFT + RANSAC on the non-background pixels, then a per-axis scale + offset least-squares refit, **no rotation** (all |rot| < 0.05° on the first run; it warns above 0.3°).
- **Chain.** torso → master directly; head → torso and legs → torso on their shared content, so neighbours agree at the joins. Head → master and legs → master are computed only as a sanity check.
- **Canvas units = head-tile px.** `canvas_scale` is set so the head's mean scale is 1; `canvas = k * tile + offset`. First run: canvas 4339x7714 (2.87× the master); head kx/ky ≈ 1.00, torso ≈ 1.70, legs 1.93 / 1.79.
- **A squeezed tile is fine.** The legs tile came back ~8% horizontally squeezed vs the master and torso. A per-axis scale absorbs it at no cost, because a part keeps its own texture size (`tw`, `th`) apart from its canvas size (`w`, `h`); UVs are normalised.
- **Residuals** (head px): head → torso median 1.7 / p95 4.3, legs → torso 2.3 / 4.5: under one master pixel.
- **Colour.** Drift between tiles is small (gain ~0.99, offset ~3 levels). The fit is stored and applied to the part textures at crop time.
- **Output.** `assets/tiles.json` and `assets/assembled_check.png`. Look at the picture: the tiles must agree at the joins (neck, waist).

## Scale: HEAD_S

Every pixel constant in `process_assets.py` was tuned where the eye-white pair spanned 467 px. `HEAD_S` = this art's eye-white pair width / 467 (1.26 on the first full-body run). Head-tile logic uses it; torso and legs use `HEAD_S * head_kx / tile_kx`, so the same constant covers the same real size. The rig does the same with `S` (`rig.md`).

**Every px constant must scale with the art.** The old template could not export a small (864x1152) bust-up set: `split_neck` used unscaled constants, so the neck was cut 2× too wide into the body's yaw-narrowing zone, and the exporter asserted `neck: body yaw/pitch is not a shift`. If a new constant doesn't scale (`px(v, s)` in the script), it works on the art it was tuned on and breaks on any other size.

## Pipeline steps (in order)

Head steps run in head-tile space with that tile as "master"; `split_neck` runs in torso-tile space.

1. **Alpha cleanup.** Set alpha < 10 to 0. Drop small faint specks, but keep small *opaque* components: lashes are small strokes.
2. **Monocle lens** (if present). Measure the flat lens alpha inside the rim (the template glasses use 36; the full-body monocle measured 43), subtract it, keep a softened glare. The unhaze stays **inside the rim**, so the thin chain keeps its alpha. The monocle then splits into `monocle` (rim + knob + lens) and `monocle_chain`; anchor `chain_root` is where the chain hangs from.
3. **Crown fix.** Where the master shows hair above the brows but the face layer drew bald skin, clear that skin. Skin is warm (R ≫ B); hair usually isn't.
4. **Eye masks and iris fit.** Eye-white components are sorted left to right. Each iris crop is scaled and moved into its eye mask by searching against the master. The image model drew irises about 2.5× too big; the fitted scale was about 0.39.
5. **Pair split at the face centre line.** Eyes, irises, lids, closed eyes, brows and side hair are split into two parts. Arms split at the **body** centre into `arm_r` / `arm_l`.
   - Cubism convention: **`_l` is the character's left = the image right** (x > cx), and `_r` is the image left.
   - The centre-line split must agree with the eye components.
6. **Eyelid split.** Each eye's lid art becomes `crease`, `lash_upper` and `lash_lower`, assigned by position relative to the eye rect.
   - Strays above the crease band (a duplicated eyebrow) are dropped.
   - `lid_profile` records the lower edge of the upper-lash band per column. The rig clips the eye white to it while blinking.
7. **Neck split from the body** (torso space). Per column, cut the neck (skin, outlines, shadow) from the top of the body layer down to the collar.
   - Feather its bottom alpha by about 20 px (× scale) so it overlaps the body.
   - `neck_profile` stores the per-column top and fade start; the rig blends head and body motion across it.
8. **Nose split from the face.** The nose is painted into the face art.
   - Take the pixels in a window around the centre line that differ from a median-filtered skin estimate.
   - Fill skin behind them so the nose can move on its own.
9. **Glasses unhaze.** Subtract the flat lens alpha, keep a softened glare, and keep the frames.
10. **Blush (generated, no art).** Two soft ellipses on the cheeks, below the eye whites and outside the nose.
    - Colour = median cheek skin × (0.95, 0.53, 0.66). Peak alpha is 0.45.
    - It sits above the face and below the nose and eyes. Hidden in the preview (ParamCheek = 0).
11. **Under-paint hidden cut edges** (`underpaint_cuts`, next section).
12. **Anchors, crop and manifest** in draw order, back to front:
    `hair_back legs skirt body neck arm_r arm_l face cheek nose eye_white_r eye_white_l iris_r iris_l lash_lower_r lash_lower_l crease_r crease_l lash_upper_r lash_upper_l eye_closed_r eye_closed_l mouth_closed mouth_open eyebrow_r eyebrow_l glasses hair_side_r hair_side_l hair_front monocle_chain monocle hairpin ahoge`.
    - Parts whose layer is absent are skipped.
    - Irises get `"clip": "eye_white_<side>"`; they are drawn only inside the eye white. This becomes a Cubism mask later.
    - Eyebrows draw above the eyes but under the glasses and bangs. If the bangs cover the brows, brow parameters barely show; that's an art or draw-order decision.
    - The monocle (rim, knob, chain) draws **above** `hair_front` and `hair_side`.
13. **Preview and alignment metrics.** (a) tile-space re-composite of the saved parts vs the tile; (b) the canvas at master size vs the master, over the head region. Both should be small. If one isn't, a part is misaligned or a step mis-assigned pixels. (The full-body head tile has hair shadow and blush baked on the forehead and cheeks that the face layer lacks, so its (a) is not zero: 6.9 on the first run.)

## Hidden cut edges: underpaint_cuts

The image model paints only what shows at rest (`art.md`). Where a layer is covered by another, it leaves a notch or hole, or a hard edge without an outline, and motion slides the cover away. `underpaint_cuts` fills those before cropping. It replaced the hair_back-only `underpaint_notch`: it is detection-driven, names no parts, and runs top-down over every part shown at rest.

- **Outlined or cut.** An opaque edge pixel is *outlined* if the art within 4 px is ≥ 30 levels darker than the art 6–24 px in (a drawn outline, meant to be seen). Otherwise it is a *cut*.
- **What gets filled.** Non-opaque pixels that the parts above cover ≥ 0.9 at rest, on a row or column span with **cut edges at both ends**. So it fills notches and holes, never outward past a silhouette, and never the gap between two outlined locks. Plus a strip up to 12 px, pockets the fill closes in, and an **arch cap** where the fill meets a covered gap that stays open.
- **Pieces mostly backed by the parts below are skipped.** Without that, the face's cleared crown got refilled with skin.
- **Colour.** The brighter half of the art 6–24 px in (so strand lines don't streak it), smoothed and push-pull spread. The new free edge is **drawn**: the nearest outline's colour and measured thickness, antialiased. No closing edge stays hidden in every pose (a fill down to the widest row showed a straight gold hem when the hair swung), so it has to look drawn, not just be pushed lower.
- **Opaque pixels never change; `model.json` is unchanged.**
- **`NO_UNDERPAINT = {"legs"}`.** The thigh gap is covered by the skirt in every pose, and a fill would invent bare skin.
- **Results.** Bust-up: hair_back (behind face and neck), body (the hole the split-off neck leaves) and neck. The straight hair edge, grey patch and neck/collar slivers at AngleX/Y ±30 and Z −30 are gone; background holes at Y+30 went 6492 → 3619. Full-body hair_back: none open any more (holes at Z ±30: 678 / 681, equal to rest).
- **Check it with `tools/check_cuts.py`** (`rig.md`, "Gate: check_cuts"). It flags a small "cut, open" (69 u²) on the bust-up body at the drawn closing edge: a classifier misread, like the known body/arm shoulder hits.

## model.json

```
{"canvas": {"w", "h"},
 "parts":  [{"id", "file", "tile", "x", "y", "w", "h", "tw", "th", "clip"?}, ...],   draw order, back to front
 "anchors": {...}}
```
- `x, y, w, h`: the part's canvas rect (floats, canvas units). `tw, th`: its texture size in px. `tile`: `master` (bust-up) or `head` / `torso` / `legs`.
- `w / tw` and `h / th` equal the tile's `kx` and `ky`: every texture keeps its tile's native density. The script asserts it, and that each PNG is exactly `tw x th`.
- Meshes use normalised UVs over the canvas-unit rect, so per-part density needs no renderer change; the exporter's atlas uses `tw / th` (`cubism-export.md`).

## Anchors

Canvas units, +y down. `eye_l/eye_r` (centres), `eye_*_rect`, `lid_*` (`x0, dx, y[], top`: the lash profile), `mouth`, `face_center`, `neck` (the chin point: the head pivot), `head_top`, `body_center`, `neck_profile` (`x0, dx, top[], bottom[], collar_y`), `nose`, `waist`, `body_rect`.
Only when the part exists:
- monocle: `chain_root`;
- skirt: `hip`, `skirt_rect`;
- arms: `shoulder_r/l`, `hand_r/l`, `arm_contact_r/l`, `arm_r_rect`, `arm_l_rect`;
- legs: `feet`, `legs_rect`.

`arm_contact_r/l` is the arm's lowest contact with the body art: of the arm's opaque pixels within 3 px of the body's alpha, the one farthest along the shoulder → hand axis (t ≈ 0.33 on the example). The rig keeps the arm body-locked down to there and bends it below, so no gap opens along the bust (`rig.md`).
The rig and the exporter read only these, so a new character works as long as slicing produces them.

## Gate

Look at `assets/preview.png` yourself, zoomed on the eyes, nose, neck and glasses or monocle:
- the open eyes match the master;
- the blink frame is clean (no ghost lashes or eyebrow copies);
- no halos or specks;
- the neck joins the collar;
- full body: the arm seam, the waist and the skirt top look continuous; `assets/assembled_check.png` agrees at the tile joins.

Then check the alignment metrics. Only then start rigging.
