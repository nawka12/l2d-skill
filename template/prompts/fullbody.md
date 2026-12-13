# Full-body art prompts (tiled): an example character

A full-body model, as an example: a tall, mature onee-san with a wolf cut, an ahoge, a hairpin and a monocle (the design
this pipeline was tested on). Change the character lines of message 1 and the part lists for your own; for a bust-up
model use `avatar.md` instead.

Nano Banana 3 draws natively at 2K at most (4K/8K are upscales), so one full-body image gives the face
only ~450 px. Instead, one chat makes:

1. `master.png`: full body, used only to place the tiles. No layers come from it.
2. Three **tiles**: close-ups of the master redrawn at full resolution. Each one comes with the layers
   that live inside it, so no layer ever crosses a tile edge and nothing is blended.

| Message | Tile | Ratio | Detail vs master | Layers |
|---|---|---|---|---|
| 2 | `head_tile.png` | 1:1 | ~3.4× | hair_back, hair_side, hair_front, ahoge, face, eye_whites, irises, eyelids_open, eyes_closed_neutral, eyebrows, mouth_closed, mouth_open, hairpin, monocle |
| 3 | `torso_tile.png` | 1:1 | ~1.7× | body, arms, skirt |
| 4 | `legs_tile.png` | 9:16 | ~1.7× | legs |

Send all four messages in **one** chat, in order. Reroll message 1 until you like the master, before sending message 2.
Save at full size from the chat (not a share link) into `assets/raw/` (one flat folder), under the filename
Gemini wrote above each image: `master`, `head_tile`, `torso_tile`, `legs_tile` (.png or .jpg/.jpeg) and the 18 layer PNGs.

Then `uv run tools/check_layers.py` checks each tile's layers against that tile and prints the fix-up message for the same chat.
Layer numbers (H2…, T2…, L2) match `TILES` in `tools/check_layers.py`; keep them in step. Leave out a part the
character doesn't have (ahoge, hairpin, monocle, arms, skirt, legs are optional), but keep the numbers of the others:
check_layers.py counts every layer of a tile, present or not.

## Message 1: master (new chat)

```
Create an anime-style VTuber character design for Live2D rigging. Reply with ONE image, and write "master.png" in your text above it (never inside the image).

master.png — Portrait 9:16, highest resolution. FULL BODY, from the tip of the ahoge to the soles of the shoes, front view, centered, standing straight and facing the viewer directly with a symmetrical pose. Arms held slightly away from the body in a relaxed A-pose, with a clear gap of background between each arm and the torso and skirt all the way down; hands open and relaxed, fingers together, palms toward the thighs. Legs straight, feet slightly apart. Leave a clear margin of background above the ahoge and below the shoes. About 6.5 heads tall.
Character: a tall, mature, curvy onee-san with a large bust and a chuunibyo streak (theatrical, confident, a little smug).
- Hair: wolf cut: shaggy and layered, voluminous on top, with wispy layers flicking out at the nape and above the shoulders. Gradient from deep violet at the roots to golden yellow at the tips. Short choppy bangs that end clearly ABOVE the eyebrows: both eyebrows and both eyes are completely visible, with no strands hanging between or over the eyes. Two wispy side locks in front of the ears, reaching the collarbones. One single ahoge: a curved strand sticking up from the crown.
- Eyes: large anime eyes, fully open, looking straight ahead. Heterochromia: her right eye (viewer's left) amethyst violet, her left eye (viewer's right) golden amber. Dark pupils, one bright catchlight each.
- Accessories: a gold X-shaped hairpin (two crossed pins) in the hair on her right side (viewer's left), above the temple and clear of the eyebrow. A classic round monocle with a thin gold rim over her left eye (viewer's right), held in place by itself with no arm or bridge touching the nose, clear glass that does not hide the iris, and a thin gold chain hanging from its outer edge down to her collar.
- Expression: calm, confident closed-mouth smile.
- Outfit: elegant white dress with black accents: fitted white bodice with black trim and a small black ribbon at the neckline, black corset belt at the waist, long white sleeves ending in black cuffs at the wrists, knee-length flared white skirt with a black lace hem. Black thigh-high stockings and black heeled shoes. Simple shapes, few folds.
Style: clean crisp lineart, flat cel shading with 1–2 shadow tones, soft even front lighting, no cast shadows across the face or body, no ground shadow. Background: plain flat light gray. No text, no watermark, no other accessories or props.
```

## Message 2: head tile and head layers

```
Now make the HEAD set from master.png. Reply with 15 separate images in this order, and write the filename in your text above each image (never inside the image).

H1 — head_tile.png. Square 1:1, highest resolution. A close-up of master.png showing exactly the region from just above the tip of the ahoge down to just below the collar, with the head centered: all the hair, both side locks, the hairpin, the monocle and the whole chain must be inside the frame. It must look like that region cut out of master.png and redrawn with finer detail: same pose, angle, proportions, colors, lighting and line style. Do not change, add, move or restyle anything. Plain flat light-gray background.

H2–H15 — the head layers. Each one is an edit of H1 (head_tile.png): same canvas size, framing and scale, with every element at exactly the same pixel position as in H1 (do not move, resize, redraw or restyle anything). Keep only the listed part and make everything else a fully transparent background (PNG with alpha). Where the kept part was hidden behind something else, paint in the hidden area so it looks complete on its own. One part per image: no grids, collages, sprite sheets or side-by-side layouts.

H2. hair_back.png — only the back hair behind the head, neck and shoulders, filled in where the head and body covered it. No ahoge, no hairpin.
H3. hair_side.png — only the two side locks in front of the ears, filled in where the hairpin or monocle chain covered them.
H4. hair_front.png — only the bangs and the top of the hair, down to above the eyebrows. No ahoge, no side locks; hair filled in where the hairpin was.
H5. ahoge.png — only the single ahoge strand, complete down to where it grows from the crown.
H6. face.png — only the bare head base: face skin, ears and nose. No hair, eyes, eyebrows, mouth, monocle or chain (smooth skin where they were); forehead filled in under the bangs; no neck.
H7. eye_whites.png — only the whites of both eyes, each one solid shape (filled in where the iris was).
H8. irises.png — only both irises with pupils and catchlights, each a complete oval including the parts hidden by the eyelids. No monocle.
H9. eyelids_open.png — only the lash and eyelid lines of both open eyes: upper lash line, crease line, lower lash line. No monocle.
H10. eyes_closed_neutral.png — both eyes closed in a relaxed, neutral blink: one downward-curving (‿) lash line per eye, placed low where the upper and lower lashes meet, as wide as the eye.
H11. eyebrows.png — only both eyebrows, filled in where the bangs covered them.
H12. mouth_closed.png — only the closed, smiling mouth.
H13. mouth_open.png — only the mouth, drawn open as when saying "ah" (upper teeth, dark interior, tongue), centered on the original mouth.
H14. hairpin.png — only the X-shaped hairpin.
H15. monocle.png — only the monocle rim, its clear lens with a subtle reflection, and the chain. Remove the eye behind the lens. Fill in chain parts hidden by hair.

If you can't fit all 15 images in one reply, stop after the last complete image and tell me which one to continue from.
```

## Message 3: torso tile and torso layers

```
Now make the TORSO set from master.png. Reply with 4 separate images in this order, and write the filename in your text above each image (never inside the image).

T1 — torso_tile.png. Square 1:1, highest resolution. A close-up of master.png showing exactly the region from the mouth down to just below the skirt's lace hem, wide enough that both hands and all fingertips are inside the frame with a small margin. It must look like that region cut out of master.png and redrawn with finer detail: same pose, angle, proportions, colors, lighting and line style. Do not change, add, move or restyle anything. Plain flat light-gray background.

T2–T4 — the torso layers. Each one is an edit of T1 (torso_tile.png): same canvas size, framing and scale, with every element at exactly the same pixel position as in T1 (do not move, resize, redraw or restyle anything). Keep only the listed part and make everything else a fully transparent background (PNG with alpha). Where the kept part was hidden behind something else, paint in the hidden area so it looks complete on its own. One part per image: no grids, collages, sprite sheets or side-by-side layouts.

T2. body.png — only the neck, shoulders and torso of the dress down to and including the black belt. No head, hair, arms, skirt or chain. Fill in the dress where the arms, hair and chain covered it, and the neck and collar up behind the chin and hair.
T3. arms.png — only both arms, from the shoulders to the fingertips, sleeves, cuffs and hands included. Filled in where hair covered the shoulders.
T4. skirt.png — only the skirt, from the belt down to the lace hem. Fill in where the hands covered it, and the top edge hidden under the belt.
```

## Message 4: legs tile and legs layer

```
Now make the LEGS set from master.png. Reply with 2 separate images in this order, and write the filename in your text above each image (never inside the image).

L1 — legs_tile.png. Portrait 9:16, highest resolution. A close-up of master.png showing exactly the region from the black belt down to just below the shoes, with the legs centered. It must look like that region cut out of master.png and redrawn with finer detail: same pose, angle, proportions, colors, lighting and line style. Do not change, add, move or restyle anything. Plain flat light-gray background.

L2. legs.png — an edit of L1 (legs_tile.png): same canvas size, framing and scale, every element at exactly the same pixel position as in L1. Keep only both legs with stockings and shoes; make everything else a fully transparent background (PNG with alpha). Fill in the legs hidden under the skirt and hands, all the way up to the hips. No grids or side-by-side layouts.
```

## Fixes

- Stops partway: `Continue from <H/T/L number>, same rules.`
- A tile that cuts off a part (ahoge tip, fingertips, shoes): regenerate that whole message.
- Then `uv run tools/assemble_tiles.py` aligns each tile onto the master (scale + offset) and builds one canvas
  (`assets/tiles.json`; check `assets/assembled_check.png`), before `uv run tools/process_assets.py`.
