# Slicing: raw layers → parts + model.json

`uv run tools/process_assets.py` turns `assets/raw/*` into:
- `assets/parts/<id>.png`: cropped to the alpha bounding box plus padding;
- `assets/model.json`: canvas size, parts in draw order with canvas rects and optional `clip`, and anchors;
- `assets/preview.png`: master | rebuilt model | blink + open mouth, plus an alignment metric.

It is deterministic, and it never writes to `assets/raw/`. Re-run it whenever a raw image changes.
The bundled version is tuned to the part set in `template/prompts/avatar.md`: glasses, side locks, one open and one closed mouth.
For another character, adapt `ORDER`, `SPLIT`, `WHOLE` and any steps for parts it doesn't have.

## Contents
- Pipeline steps
- Conventions
- model.json anchors
- Gate (what to check)

## Pipeline steps (in order)

1. **Alpha cleanup.** Set alpha < 10 to 0. Drop small faint specks, but keep small *opaque* components: lashes are small strokes.
2. **Crown fix.** Where the master shows hair above the brows but the face layer drew bald skin, clear that skin. Skin is warm (R ≫ B); hair usually isn't.
3. **Eye masks and iris fit.** Eye-white components are sorted left to right. Each iris crop is scaled and moved into its eye mask by searching against the master. Gemini drew irises about 2.5× too big; the fitted scale was about 0.39.
4. **Pair split at the face centre line.** Eyes, irises, lids, closed eyes, brows and side hair are split into two parts.
   - Cubism convention: **`_l` is the character's left = the image right** (x > cx), and `_r` is the image left.
   - The centre-line split must agree with the eye components.
5. **Eyelid split.** Each eye's lid art becomes `crease`, `lash_upper` and `lash_lower`, assigned by position relative to the eye rect.
   - Strays above the crease band (a duplicated eyebrow) are dropped.
   - `lid_profile` records the lower edge of the upper-lash band per column. The rig clips the eye white to it while blinking.
6. **Neck split from the body.** Per column, cut the neck (skin, outlines, shadow) from the top of the body layer down to the collar.
   - Feather its bottom alpha by about 20 px so it overlaps the body.
   - `neck_profile` stores the per-column top and fade start; the rig blends head and body motion across it.
7. **Nose split from the face.** The nose is painted into the face art.
   - Take the pixels in a window around the centre line that differ from a median-filtered skin estimate.
   - Fill skin behind them so the nose can move on its own.
8. **Glasses unhaze.** Subtract the flat lens alpha (the measured mode), keep a softened glare, and keep the frames.
9. **Blush (generated, no art).** Two soft ellipses on the cheeks, below the eye whites and outside the nose.
   - Colour = median cheek skin × (0.95, 0.53, 0.66). Peak alpha is 0.45.
   - It sits above the face and below the nose and eyes. Hidden in the preview (ParamCheek = 0).
10. **Crop and write the manifest** in draw order, back to front:
    `hair_back body neck face cheek nose eye_white_r eye_white_l iris_r iris_l lash_lower_r lash_lower_l crease_r crease_l lash_upper_r lash_upper_l eye_closed_r eye_closed_l mouth_closed mouth_open eyebrow_r eyebrow_l glasses hair_front hair_side_r hair_side_l`.
    - Irises get `"clip": "eye_white_<side>"`; they are drawn only inside the eye white. This becomes a Cubism mask later.
    - Eyebrows draw above the eyes but under the glasses and bangs. If the bangs cover the brows, brow parameters barely show; that's an art or draw-order decision.
11. **Preview and alignment metric.** The mean absolute RGB difference between the master and the rebuilt model over the head region should be small. If it isn't, a part is misaligned or a step mis-assigned pixels.

## model.json anchors (canvas px, +y down)

`eye_l/eye_r` (centres), `eye_*_rect`, `lid_*` (`x0, dx, y[], top`: the lash profile), `mouth`, `face_center`,
`neck` (the chin point: the head pivot), `head_top`, `body_center`,
`neck_profile` (`x0, dx, top[], bottom[], collar_y`) and `nose`.
The rig and the exporter read only these, so a new character works as long as slicing produces them.

## Gate

Look at `assets/preview.png` yourself, zoomed on the eyes, nose, neck and glasses:
- the open eyes match the master;
- the blink frame is clean (no ghost lashes or eyebrow copies);
- no halos or specks;
- the neck joins the collar.

Then check the alignment metric. Only then start rigging.
