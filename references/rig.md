# The web rig (source of truth)

`web/` is a no-build WebGL2 renderer, about 550 lines plus the rig.
`web/rig.js` turns a parameter set into per-part vertex positions (canvas px) and alpha.
Everything downstream (Cubism keyforms, verification, the showreel) samples this one function, so **tune here, then re-export**.
Never hand-edit exported keyforms.

## Contents
- Files
- Parameters and sign conventions
- Meshes
- Head turn (the part that is easy to get wrong)
- Head tilt, body, neck, breath
- Eyes: blink, gaze, eye smile
- Brows, mouth, cheek
- Hair physics
- Gate: look at pose sheets

## Files
- `rig.js`: PARAMS, mesh grids, `Rig.update(P, dt, snap)` → `part.verts`, `part.alpha`. `setLocal` holds per-part local deformation; `update` composes turn, head and body transforms.
- `physics.js`: one damped spring per hair part. `snap(P)` jumps to rest, for deterministic stills.
- `motion.js`: pointer following, idle sway, auto-blink and breathing for the demo.
- `lipsync.js`: mic volume drives ParamMouthOpenY. Needs HTTPS or localhost for getUserMedia.
- `renderer.js`: textured meshes. A `clip` part is drawn only inside its clip parent's alpha (stencil), mirroring the Cubism mask.
- `ui.js`: sliders are generated from PARAMS. `H` hides the panel.
- Query flags: `?still=1&panel=0&bg=0&mesh=1&ParamAngleX=30`. `bg=0` and `panel=0` give an OBS browser source.
- `cubism.html` / `cubism.js`: the same page driven by the **exported .moc3 through the official Core**, for side-by-side checks. Same query flags, plus `model=`.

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
| ParamHairFront / SideL / SideR / Back | ±1 | physics outputs (export only) |

`_L` is the character's left (image right). BodyAngleX is a **yaw**, not a roll; the roll is BodyAngleZ.
Getting this wrong makes VTube Studio's head turn lean the body sideways.

## Meshes
Each part is a regular grid over its rect. The base cell is 40 px, capped at 24 cells per side. Finer where deformation needs it:
- eye whites: 8 px, so the lid clip edge stays crisp;
- neck: 10 px;
- mouths: 10 px columns, for smooth corner bends;
- brows: 16 columns;
- closed eyes: 14 columns.

The exported art mesh is exactly this grid (vertex i = rig vertex i), which makes verification a direct vertex comparison.

## Head turn (the part that is easy to get wrong)
The first attempt warped the whole head like a cylinder. It deformed the outline and tore the head off the neck.
What works is the Live2D way: **the head outline stays put and the layers slide across it** (parallax).

- **Shift per layer.** A layer moves `k · S`, where `S` is a soft-limited turn: `S(a) = S_MAX·tanh(1.2·a/30)/tanh(1.2)`.
  - S_MAX = 7.5% of the face width horizontally and 5% of the face height vertically (the nose's shift at ±30).
  - The tanh soft limit keeps ±30 from collapsing the far side into a sliver.
- **k per layer.**

  | Layer | k |
  |---|---|
  | nose | 1 |
  | glasses | 0.95 |
  | eyes, lids, brows | 0.8 |
  | mouth | 0.7 |
  | cheek blush | 0.6 |
  | bangs | 0.55 in the middle, 0.15 at the edges and top |
  | side hair | 0.3 |
  | face outline | 0.1 (more inside the face oval, up to 0.45, and near the chin tip, 0.25) |
  | back hair | −0.3 (moves opposite) |

- **Perspective on features.** The far eye narrows to 0.85 and the near eye widens to 1.05, as a quadratic in x around the face centre. AngleY squashes features vertically to 0.94 toward the nose line.
- **Keep it subtle.** A larger S_MAX looks like the face sliding across the head.

## Head tilt, body, neck, breath
- **AngleZ** rotates the head group about the **chin point** (`anchors.neck`).
- **Side-hair tuck.** On the lowered side of a tilt, the side hair shortens toward its root (up to 35% at |Z| = 30), so it doesn't lie on the shoulders.
- **Body.** All terms are sums, so they compose exactly and export with few keys.
  - **BodyAngleZ:** rotation about the body's bottom centre, 0.3°/unit.
  - **BodyAngleX (yaw):** the upper torso slides by 2% of the body width at ±10. The weight is 0 at the bottom edge and 1 near the shoulders. The far shoulder narrows by up to 1.5%. The central 20% stays rigid, so the neck shifts rigidly.
  - **BodyAngleY (pitch):** the torso rises by 1.25% of the body height at +10.
  - **Breath:** vertical scale of 1% from the bottom edge. About 12 px at full inhale on a 2304 px canvas: subtle, like the stock models.
- **The head group follows the body's neck point.**
- **The neck is its own part.** Its top follows the head transform and its bottom follows the body. It is blended with `smoothstep(top, bottom, y)` per column using `neck_profile`. That keeps the jaw on the neck at full tilt.

## Eyes: blink, gaze, eye smile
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

## Hair physics (`physics.js`)
- **Model:** each hair part is a damped spring driven by head angle and head velocity. Sway is in degrees around the part's root (top edge), weighted by (distance from root)^1.5.

  | Part | freq | damping | max |
  |---|---|---|---|
  | side locks | 1.7–1.85 Hz | 0.15 | 4.5° |
  | bangs | 2.4 Hz | 0.25 | 2.5° |
  | back hair | 3.4 Hz | 0.5 | 1.5° |

- **Clamp:** sway is clamped to ±1.3 × max. The export maps hair param ±1 to that range.
- **Stills:** `snap(P)` gives deterministic stills for screenshots and verification.

## Gate: look at pose sheets
After every rig change, render headless Chrome screenshots (`?still=1&panel=0`) and look at them, zoomed into a contact sheet:
- rest;
- AngleX ±30, AngleY ±30, AngleZ ±30, and the combinations;
- blink at 1 / 0.6 / 0.3 / 0.1 / 0;
- mouth open;
- gaze extremes;
- each new parameter at its ends.

Check:
- the outline keeps its shape;
- the jaw stays on the neck;
- no ghosting at the blink swap;
- no mesh folding;
- the iris stays inside the eye.

Numbers can't see these. Your eyes can.
