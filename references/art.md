# Art: a layered character from an image-editing model

The rig needs separate, pixel-aligned layers on one canvas, with hidden areas painted in.
An image model that can **edit an image** (Gemini / Nano Banana, or similar) can produce them,
as long as every part is made by editing the *same* master image.

If your own image tools fail (account errors, no edit support), don't fight it: write the prompts
and let the user run them in the model's web UI. That worked well. A full example set for one character
is in `template/prompts/avatar.md`.

There are two kinds of art. The tools tell them apart by what is in `assets/raw/`:
- **Bust-up** (no `*_tile.*` file): one master image, and every layer is the master's size. Two ways to get the layers:
  - **Fast path:** one prompt makes the master and all 13 layers, then `check_layers.py` finds the bad ones and prints a fix-up message. Tested: 2 messages in total.
  - **Per-part path:** one prompt per part, the fallback for layers the fast path keeps getting wrong.
- **Full body, tiled:** a full-body master that only places things, plus head / torso / legs close-ups (tiles) redrawn at full resolution, each with the layers inside it. Prompts: `template/prompts/fullbody.md`. See "Full body: a master and three tiles".

## Contents
- Master image
- Fast path: master and all layers in one prompt
- Per-part path (shared prefix and part table)
- Full body: a master and three tiles
- Saving
- Checking the layers
- Known model failure modes and fixes
- Hidden edges: the model paints only what shows at rest
- Optional expression art

## Master image (`assets/raw/master.png`)

Bust-up art. (For a full-body master see "Full body" below.)

Portrait 3:4, at the highest resolution available. Regenerate until the user likes it, because every part is cut from it.
These requirements make rigging possible; keep them whatever the character looks like:

- Front view, bust-up (head to waist), centred, symmetrical pose, facing the viewer.
- Arms down, cropped at the waist, no hands.
- Bangs end **above the eyebrows**, so both eyes (and ideally brows) are fully visible.
  Brows hidden under bangs make brow parameters nearly invisible later.
- Eyes fully open, looking straight ahead.
- Calm closed-mouth expression (a slight smile is fine).
- Clean lineart and flat cel shading. Soft, even front lighting with no cast shadows across the face.
- Plain flat light-gray background, no text or watermark.

Template (fill in the character):

```
Anime-style VTuber character for Live2D rigging. Front view, bust-up (top of head to waist), centered, facing the viewer directly with a symmetrical pose, shoulders relaxed, arms down at her sides and cropped at the waist, no hands visible.

Character: <who>.
- Hair: <style, length, colour>, bangs that end just above the eyebrows so both eyes and eyebrows are fully visible, <side locks if any>.
- Eyes: large anime eyes, fully open, looking straight ahead. <iris colours>, dark pupil, one bright catchlight.
- <Accessories, e.g. glasses: thin round frames with clear lenses that sit around the eyes without covering the irises.>
- Expression: calm, gentle closed-mouth smile.
- Outfit: <simple outfit, few folds>.

Style: clean crisp lineart, flat cel shading with 1–2 shadow tones, soft even front lighting, no cast shadows across the face, high detail on the face.
Background: plain flat light gray, nothing else.
No text, no watermark, no other accessories.
```

## Fast path: master and all layers in one prompt

Gemini Web can return the master and every layer as separate images in a single reply.
Tested once, on a new character (wavy blonde bob, glasses, hoodie):
- The first reply gave 14 separate images: master + 13 layers, each with real alpha at the master's canvas size.
- 11 of the 13 layers were usable as-is. The eye whites and open eyelids were drawn about 2.6× too big and about 200 px too low.
- One fix-up message in the same chat redrew both in place. Every layer was then usable.

Paste this into a **new** chat. Fill in the character the same way as the master template above.
Keep the numbering: `check_layers.py` names the images by these numbers in its fix-up message.
For a character without glasses, drop image 14 and the glasses line. Extra parts (a ponytail, a hat) go after it as 15, 16, … The optional parts the template already knows (ahoge, hairpin, monocle) are checked when present and rigged when they exist; see `slicing.md`.

```
Create an anime-style VTuber character for Live2D rigging, then cut her into rigging layers. Reply with 14 separate images, in this order, and write the filename in your text above each image (never inside the image).

IMAGE 1 — master.png. Portrait 3:4, highest resolution. Front view, bust-up (top of head to waist), centered, facing the viewer directly with a symmetrical pose, shoulders relaxed, arms down and cropped at the waist, no hands visible.
Character: <who>.
- Hair: <style, length, colour>, bangs that end just above the eyebrows so both eyes and eyebrows are fully visible, <side locks if any>.
- Eyes: large anime eyes, fully open, looking straight ahead. <iris colours>, dark pupil, one bright catchlight.
- <Accessories, e.g. glasses: thin frames with clear lenses that sit around the eyes without covering the irises.>
- Expression: calm, gentle closed-mouth smile.
- Outfit: <simple outfit, few folds>.
Style: clean crisp lineart, flat cel shading with 1–2 shadow tones, soft even front lighting, no cast shadows across the face. Background: plain flat light gray. No text, no watermark, no other accessories.

IMAGES 2–14 — the layers. Each one is an edit of IMAGE 1: same canvas size, framing and scale, with every element at exactly the same pixel position as in IMAGE 1 (do not move, resize, redraw or restyle anything). Keep only the listed part and make everything else a fully transparent background (PNG with alpha). Where the kept part was hidden behind something else, paint in the hidden area so it looks complete on its own. One part per image: no grids, collages, sprite sheets or side-by-side layouts.

2. hair_back.png — only the back hair behind the head and neck, filled in where the head covered it.
3. hair_side.png — only the two side locks in front of the ears.
4. hair_front.png — only the bangs, down to just above the eyebrows.
5. face.png — only the bare head base: face skin, ears and nose. No hair, eyes, eyebrows, mouth or glasses (smooth skin where they were); forehead filled in under the bangs; no neck.
6. body.png — only the neck, shoulders, torso and clothes; neck and collar filled in behind the chin and hair.
7. eye_whites.png — only the whites of both eyes, each one solid shape (filled in where the iris was).
8. irises.png — only both irises with pupils and catchlights, each a complete oval including the parts hidden by the eyelids.
9. eyelids_open.png — only the lash and eyelid lines of both open eyes: upper lash line, crease line, lower lash line.
10. eyes_closed_neutral.png — both eyes closed in a relaxed, neutral blink: one downward-curving (‿) lash line per eye, placed low where the upper and lower lashes meet, as wide as the eye.
11. eyebrows.png — only both eyebrows, filled in where the bangs or glasses covered them.
12. mouth_closed.png — only the closed, smiling mouth.
13. mouth_open.png — only the mouth, drawn open as when saying "ah" (upper teeth, dark interior, tongue), centered on the original mouth.
14. glasses.png — only the glasses frames and bridge, with a subtle reflection on otherwise clear lenses.

If you can't fit all 14 images in one reply, stop after the last complete image and tell me which number to continue from.
```

- **If it stops partway:** reply `Continue from image N, same rules.`
- **If the user doesn't like the master:** regenerate the whole reply. The layers are only worth checking once the master is final.
- **Then save and check** (below). `check_layers.py` prints the fix-up message to paste into the **same** chat; it has this shape:
  ```
  Images 7 (eye_whites.png) and 9 (eyelids_open.png) don't line up with IMAGE 1 (7: drawn 3.1× the width of the irises (image 8) and 204 px below them; 9: only 13% of its pixels match IMAGE 1 (misplaced, resized or redrawn)). Redo only those as edits of IMAGE 1: each part must have exactly the size and pixel position it has in IMAGE 1. Same rules as before: transparent background, one part per image, filename in the text above each image.
  ```
- **If a layer is still wrong after two fix-ups,** make just that layer with the per-part prompt below, in the same chat.

## Per-part path

Make one part per prompt, all **in the same chat as the master**: paste the shared prefix followed by that part's line.
- **Say "the master image".** The prefix names it, so every edit starts from the master rather than from the previous part. Editing the previous output instead makes the parts drift out of alignment.
- **Don't re-upload the master for each part.** It's a Gemini output carrying a SynthID watermark, and re-uploading it again and again tends to come back as a broken image.
- **If a part drifts or Gemini starts building on the last output,** regenerate that part and name the master image explicitly. If that doesn't help, open a new chat with the master uploaded once and continue there.

Shared prefix:

```
Edit the master image. Keep the exact same canvas size, framing and scale, and leave every element in the same pixel position: do not move, resize, redraw or restyle anything. Remove everything except the part described below, and make the removed area a fully transparent background (PNG with alpha). Where the kept part was hidden behind something else, paint in the hidden area so the part looks complete on its own, in the same art style.
```

| File | Part line (adapt) |
|---|---|
| `hair_back.png` | Keep only the BACK HAIR: the hair mass behind the head and neck, behind face, ears and body. Remove the face, bangs, side locks, glasses, body and clothes. Fill in the back hair hidden behind the head so it is one complete shape. |
| `hair_side.png` | Keep only the two SIDE LOCKS hanging in front of the ears. Remove bangs, back hair, face, glasses and body. |
| `hair_front.png` | Keep only the BANGS: the fringe on the forehead, down to just above the eyebrows. Remove side locks, back hair, face, glasses and body. |
| `face.png` | Keep only the bare HEAD BASE: face skin, ears, nose and blush. Remove all hair, both eyes (whites, irises, lashes, eyelids), eyebrows, mouth and glasses, and paint smooth skin where they were. Fill in the forehead and temples hidden under the hair. Remove the neck and body. |
| `body.png` | Keep only the BODY: neck, shoulders, torso and clothes. Remove the head, face, all hair and glasses. Fill in the neck and collar area hidden behind the chin and hair. |
| `eye_whites.png` | Keep only the WHITES OF BOTH EYES. Remove irises, pupils, lashes, eyelids, glasses and everything else. Fill in the white where the iris was, so each eye white is one solid shape. |
| `irises.png` | Keep only the IRISES of both eyes, with pupils and catchlights. Draw each iris as a complete oval, including the parts hidden by the eyelids. Remove everything else. |
| `eyelids_open.png` | Keep only the EYELASHES AND EYELID LINES of both open eyes: the upper lash line with lashes, the crease line above it, and the lower lash line. Remove eye whites, irises, eyebrows, glasses and everything else. |
| `eyes_closed_neutral.png` | Draw both eyes CLOSED in a relaxed, neutral blink, not a smile: replace each open eye with a single closed-eyelid line with lashes that curves gently DOWNWARD (‿ shape, like a sleeping face). Place each line low, where the upper and lower eyelashes meet, along the bottom third of the original eye opening, as wide as the original eye, with the same line thickness and color as the original upper lash line. Keep only those two lines; remove everything else. |
| `eyebrows.png` | Keep only both EYEBROWS. Remove everything else, including bangs and glasses. Fill in any part of the eyebrows hidden by the bangs or glasses. |
| `mouth_closed.png` | Keep only the MOUTH, closed. Remove everything else. |
| `mouth_open.png` | Keep only the MOUTH, but draw it OPEN as when saying "ah": medium-open, upper teeth visible, dark interior and tongue, centred on the original mouth position, same line style and scale. Remove everything else. |
| `glasses.png` (if any) | Keep only the GLASSES: both frames, the bridge, a subtle reflection on the lenses (otherwise clear). Remove everything else, including the eyes behind the lenses. Fill in frame parts hidden by hair. |

The eyes come in pairs in one image; slicing splits them into left and right.

## Full body: a master and three tiles

**Why tiles.** The image model draws natively at 1K/2K only; 4K and 8K are upscales. A full-body 9:16 master at 1512x2688 gives a ~450 px head and ~80 px eyes: too low to rig. So:
1. `master.png`: full body, used only to **place** the tiles. No layer is cut from it.
2. Three **tiles**: close-ups of the master, redrawn at 2K. Each comes with the layers that live inside it, so no layer crosses a tile edge and nothing is blended.

| Message | Tile | Ratio | Detail vs master (prompted) | Layers |
|---|---|---|---|---|
| 2 | `head_tile.png` | 1:1 | ~3.4× | hair_back, hair_side, hair_front, ahoge, face, eye_whites, irises, eyelids_open, eyes_closed_neutral, eyebrows, mouth_closed, mouth_open, hairpin, monocle (H2–H15) |
| 3 | `torso_tile.png` | 1:1 | ~1.7× | body, arms, skirt (T2–T4) |
| 4 | `legs_tile.png` | 9:16 | ~1.7× | legs (L2) |

What came out on the first full-body run: head ≈ 2.87× the master's density (not 3.4×), torso ≈ 1.70×, legs ≈ 1.93 / 1.79 (x / y).

How to run it:
- **One chat, four messages, in order.** Reroll message 1 until the user likes the master, before sending message 2.
- **Prompts:** `template/prompts/fullbody.md` (an example character: change the character lines and the part lists). The layer numbers (H2…, T2…, L2) match `TILES` in `tools/check_layers.py`. Leave out a part the character doesn't have, but **keep the numbers of the others**: `check_layers.py` counts every layer of a tile, present or not.
- **A-pose with a gap.** The master has the arms slightly away from the body, with a clear gap of background between each arm and the torso and skirt all the way down, hands open. The arms are their own layer; a gap is what makes them separable. Also: leave a margin above the head (ahoge) and below the shoes; about 6.5 heads tall.
- **Bangs above the eyebrows** held in the tiles. A single full-body master ignored the same line.
- **Draw order for a monocle:** rim, knob and chain sit **above** `hair_front` and `hair_side`, not between the eyes and the hair.
- **A tile that cuts off a part** (ahoge tip, fingertips, shoes): regenerate that whole message.
- **Stops partway:** `Continue from <H/T/L number>, same rules.`
- **Then** `check_layers.py` (per tile), `assemble_tiles.py` and `process_assets.py` (`slicing.md`).

## Saving

Save each download at full size into `assets/raw/` with the exact filename. Downloads are often JPEG for the master; slicing accepts `master.jpg` or `master.png`.
- **Download from the chat, not from a share link.** A share page serves the images at half size (864×1152 instead of 1728×2304), and every layer must match the master's size exactly.
- **Rename the downloads.** Gemini names them `Gemini_Generated_Image_<id>.png`. Use the filename it wrote above each image.
- **Full body:** one flat folder: `master`, `head_tile`, `torso_tile`, `legs_tile` (.png, .jpg or .jpeg) and the layer PNGs (18 on the example; 19 with glasses).
- **Never save a download over an existing file in another project's `assets/raw/`.** The originals there can't be recovered: the folder is the user's art, and it is usually not in git.

If a download has a white background or a fake checkerboard *drawn into the pixels* instead of real alpha, regenerate it with this line appended:
`Use a solid flat pure green (#00FF00) background instead of transparency.`
Then key out the green in slicing (the character must have no pure green in it).

## Checking the layers

Run `uv run tools/check_layers.py` (or pass a folder: `uv run tools/check_layers.py path/to/raw`). It never writes into the raw folder.
- **Per layer it prints `OK`, `REDO`, `MISSING` or `CHECK`, with the reason.** It checks the size against the master, real transparency, and position.
- **Layers cut from the master** (hair, body, face, irises, lids, brows, closed mouth, glasses) are colour-matched against the master at the same pixels, with ~2 px tolerance.
- **Layers that are hidden in the master or newly drawn** (eye whites, closed eyes, open mouth) can't be colour-matched. White eye whites misplaced onto a white shirt still "match". So they are checked by position and size against an anchor layer that passed: irises, else open lids, else glasses for the eyes; the closed mouth for the open mouth.
- **When anything needs redoing, it prints the fix-up message for the fast-path chat** (or, for tiles, for the same tile chat).
- **Full body: it checks each layer against its own tile** (header per tile, labels H1 / T1 / L1) and writes `assets/layer_check_<tile>.png` per tile. A tile with no reference image counts as failing, unless all its layers are optional and absent.
- **It writes `assets/layer_check.png`** (bust-up): master | all layers stacked | difference, plus every layer on its own. Look at it, zoomed in on the eyes and mouth. A layer can pass the numbers and still be drawn wrong (a ∩ "happy" closed eye, a squashed mouth).

Gate: every layer `OK` and the sheet looks right. Then slice.

Misdrawn irises are the one `REDO` you may keep: slicing fits each iris back into its eye (`fit_iris`). Redo them only if the shape itself is wrong.

## Known model failure modes (and the fix that worked)

These came up in practice:

| Symptom | Fix |
|---|---|
| Fast path: eye whites and open eyelids drawn ~2.6× too big and ~200 px too low (over the shoulders), while the irises are correct. | The fix-up message from `check_layers.py`, in the same chat. One message fixed both. |
| Irises drawn ~2.5× too big and in the wrong place (even at shoulder level). | Don't regenerate. Fit each iris crop back into its eye-white mask against the master (scale and position search); `fit_iris` in `process_assets.py`. |
| The "closed eyes" are a ∩ arc high on the eye: a happy ^ ^ expression, not a blink. The lid comes down low, so swapping to that art jumps ~100 px. | Generate `eyes_closed_neutral.png` (prompt above) for the blink. Keep the ∩ art for an optional happy-eyes expression, or bend the neutral one into ∩ with the EyeSmile parameter. |
| The lens area has a flat white fill, so the eyes look hazy behind the glasses (or a monocle). | Subtract the measured flat lens alpha and keep a softened glare (`unhaze_lens`). A monocle's flat alpha is 43, the glasses' 36; the monocle's unhaze stays inside its rim so the chain keeps its alpha. |
| A copy of the eyebrows appears inside the eyelid image, so it stays still while the brows move. | Assign eyelid pieces by position relative to the eye rect, and drop components above the crease band (`split_lid`). |
| Bare scalp skin shows at the hair parting once the bangs are layered. | Clear that skin from the face layer so the back hair shows through. |
| The face art has no separate nose or neck. | Split them in code: nose as the pixels in a centre-line window that differ from a median skin estimate (with skin filled behind); neck from the top of the body layer per column. |
| Full body, first pass: 6 of 14 head layers redrawn out of place (bangs lengthened over the eyes, ahoge, irises, lids, closed mouth, hairpin). Torso (3 layers) and legs (1) were all OK. | One fix-up message in the same chat redid all 9 bad layers correctly (see the next row for the size problem). |
| Full body: 5 layers came back at 1024 px instead of 2048 (eyebrows, both mouths, hairpin, monocle). | Likely the model's 1K continuation output, not a bad download. `check_layers.py` flags the size; the fix-up covers it. |
| After that fix-up, eye whites ~2× too wide and closed eyes too wide. | A second fix-up message fixed them. |
| Slight misalignment of 1–3 px. | Usually fine. Larger drift means Gemini edited the previous output instead of the master; regenerate that part, naming the master image explicitly. |

## Hidden edges: the model paints only what shows at rest

Where a layer is covered by another (hair_back behind the face and neck, the body where the neck was cut out, a part under the arms), the image model leaves the area unpainted or cuts it with a hard edge without an outline. At rest nobody sees it, and a bust-up rig rarely moves those areas into view. Full-body motion does: head Z turns hair_back with the head, the neck turns half as much, the body rolls the other way, and the hair spring swings the lower hair up to ±16.9°.
- **Seen in VTS:** hair_back had a rectangular slot behind the neck (flat top, straight sides). At AngleZ ±30 its edge slid out beside the neck with background behind it. At rest it already showed as 1–2 px background specks at the neck/jaw corners.
- **Don't fix it with prompts alone.** The prompts already ask for "filled in where covered". Slicing under-paints these edges (`underpaint_cuts`, `slicing.md`) and `tools/check_cuts.py` finds what is left (`rig.md`).
- **Not every gap is a gap.** A user's "shoulder gap" screenshot turned out to be a band of opaque lavender shading painted on the arm layer (sampled rgb 207, 200, 210), already there at rest. Sample the pixel before touching the rig.
- **Baked shading.** The head tile had hair shadow and blush painted on the forehead and cheeks that the face layer lacks (re-compositing the tile gives an alignment diff of 6.9). That is the art, not a bug.

## Optional expression art

Mesh deformation covers smile and frown, mouth shift, brow shape, eye smile (^ ^ from the neutral closed eye), and blush (generated in code).
New art helps mostly for:

- **Extra mouth shapes** for lip sync: half-open, "o", "i/e". Lip sync otherwise just stretches one open mouth.
- **A wide-open "D" smile mouth**, if the bent open mouth isn't cheerful enough.
- **Tears, sweat drops, shock eyes**: these toggle on hotkeys in VTube Studio.

Use the same shared prefix and naming. Add each new part to the slicing ORDER and to the rig.
