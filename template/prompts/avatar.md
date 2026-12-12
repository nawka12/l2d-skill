# Avatar prompts (Gemini web, Nano Banana 3)

Two ways to get the art; both save each download, full size from the chat, to `assets/raw/` using the filename shown.
- **Fast:** section 1 makes the master and every layer in one reply. Then run `uv run tools/check_layers.py` and paste the fix-up message it prints into the same chat.
- **Per part:** section 2 makes the master, then section 3 makes each part by editing it. Also use this for any layer the fast way keeps getting wrong.

## 1. Fast: master and all layers in one prompt (new chat)

```
Create an anime-style VTuber character for Live2D rigging, then cut her into rigging layers. Reply with 14 separate images, in this order, and write the filename in your text above each image (never inside the image).

IMAGE 1 — master.png. Portrait 3:4, highest resolution. Front view, bust-up (top of head to waist), centered, facing the viewer directly with a symmetrical pose, shoulders relaxed, arms down and cropped at the waist, no hands visible.
Character: an anime girl.
- Hair: short purple bob, chin length, soft straight bangs that end just above the eyebrows so both eyes and eyebrows are fully visible, one lock of hair framing each side of the face in front of the ears, slightly darker purple underside, soft highlights.
- Eyes: large anime eyes, fully open, looking straight ahead. Irises with a vertical gradient: violet purple at the top fading to warm golden yellow at the bottom, dark pupil, one bright catchlight.
- Glasses: thin round dark-purple metal frames with clear lenses; the frames sit around the eyes without covering the irises.
- Expression: calm, gentle closed-mouth smile.
- Outfit: cream oversized knit cardigan over a white collared blouse with a small yellow ribbon at the collar. Simple, few folds.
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

If it stops partway, reply `Continue from image N, same rules.`

## 2. Per part: master image → `assets/raw/master.png`

Settings: portrait 3:4, highest resolution (2K). Regenerate until you're happy with it,
because every part below is cut from this image.

```
Anime-style VTuber character for Live2D rigging. Front view, bust-up (top of head to waist), centered, facing the viewer directly with a symmetrical pose, shoulders relaxed, arms down at her sides and cropped at the waist, no hands visible.

Character: an anime girl.
- Hair: short purple bob, chin length, soft straight bangs that end just above the eyebrows so both eyes and eyebrows are fully visible, one lock of hair framing each side of the face in front of the ears, slightly darker purple underside, soft highlights.
- Eyes: large anime eyes, fully open, looking straight ahead. Irises with a vertical gradient: violet purple at the top fading to warm golden yellow at the bottom, dark pupil, one bright catchlight.
- Glasses: thin round dark-purple metal frames with clear lenses; the frames sit around the eyes without covering the irises.
- Expression: calm, gentle closed-mouth smile.
- Outfit: cream oversized knit cardigan over a white collared blouse with a small yellow ribbon at the collar. Simple, few folds.

Style: clean crisp lineart, flat cel shading with 1–2 shadow tones, soft even front lighting, no cast shadows across the face, high detail on the face.
Background: plain flat light gray, nothing else.
No text, no watermark, no other accessories.
```

## 3. Per part: the parts

Make every part **in the same chat as the master**: paste the **shared prefix** followed by that part's line.
The prefix says "the master image", so each edit starts from the master, not the previous part, which keeps the parts aligned.
Don't re-upload the master for each part: re-uploading Gemini's own (SynthID-watermarked) output tends to come back broken.

Shared prefix:

```
Edit the master image. Keep the exact same canvas size, framing and scale, and leave every element in the same pixel position: do not move, resize, redraw or restyle anything. Remove everything except the part described below, and make the removed area a fully transparent background (PNG with alpha). Where the kept part was hidden behind something else, paint in the hidden area so the part looks complete on its own, in the same art style.
```

| File | Part line |
|---|---|
| `hair_back.png` | Keep only the BACK HAIR: the hair mass behind the head and neck, sitting behind the face, ears and body. Remove the face, bangs, side locks, glasses, body and clothes. Fill in the back hair hidden behind the head so it is one complete shape. |
| `hair_side.png` | Keep only the two SIDE LOCKS: the locks of hair hanging in front of the ears on the left and right of the face. Remove the bangs, back hair, face, glasses and body. |
| `hair_front.png` | Keep only the BANGS: the fringe on the forehead, in front of the face, down to just above the eyebrows. Remove the side locks, back hair, face, glasses and body. |
| `face.png` | Keep only the bare HEAD BASE: face skin, ears, nose and blush. Remove all hair, both eyes (whites, irises, lashes, eyelids), eyebrows, mouth and glasses, and paint smooth skin where they were. Fill in the forehead and temples that were hidden under the hair. Remove the neck and body. |
| `body.png` | Keep only the BODY: neck, shoulders, torso and clothes. Remove the head, face, all hair and glasses. Fill in the neck and collar area that was hidden behind the chin and hair. |
| `eye_whites.png` | Keep only the WHITES OF BOTH EYES: the white almond-shaped area inside each eye opening. Remove irises, pupils, lashes, eyelids, glasses and everything else. Fill in the white where the iris was, so each eye white is one solid shape. |
| `irises.png` | Keep only the IRISES of both eyes, with pupils, catchlights and the purple-to-yellow gradient. Draw each iris as a complete oval, including the parts that were hidden by the eyelids. Remove eye whites, lashes, eyelids, glasses and everything else. |
| `eyelids_open.png` | Keep only the EYELASHES AND EYELID LINES of both open eyes: the thick upper lash line with its lashes, the crease line above it, and the lower lash line. Remove the eye whites, irises, eyebrows, glasses and everything else. |
| `eyes_closed.png` | Draw both eyes CLOSED: replace each open eye with a closed-eye lash curve (a gently curved line with lashes, as in a blink) at the same position, width and line style as the original upper lash line. Keep only those two closed-eye lines; remove everything else, including eye whites, irises, eyebrows and glasses. |
| `eyes_closed_neutral.png` | Draw both eyes CLOSED in a relaxed, neutral blink, not a smile: replace each open eye with a single closed-eyelid line with lashes that curves gently DOWNWARD (‿ shape, like a sleeping face). Place each line low, where the upper and lower eyelashes meet, along the bottom third of the original eye opening, as wide as the original eye, with the same line thickness and color as the original upper lash line. Keep only those two closed-eye lines; remove everything else, including eye whites, irises, eyebrows and glasses. |
| `eyebrows.png` | Keep only both EYEBROWS. Remove everything else, including the bangs and glasses. Fill in any part of the eyebrows hidden by the bangs or the glasses frames. |
| `mouth_closed.png` | Keep only the MOUTH, closed in the gentle smile. Remove everything else. |
| `mouth_open.png` | Keep only the MOUTH, but draw it OPEN as when saying "ah": medium-open, upper teeth visible, dark mouth interior and tongue, centered on the original mouth position, same line style and scale. Remove everything else. |
| `glasses.png` | Keep only the GLASSES: both frames, the nose bridge, and a subtle light reflection on the lenses (lenses otherwise clear). Remove everything else, including the eyes behind the lenses. Fill in any frame parts hidden by hair. |

## If a download isn't transparent

If the file has a white background or a fake checkerboard drawn into the pixels, regenerate it with this line added to the end:

```
Use a solid flat pure green (#00FF00) background instead of transparency.
```

That green gets keyed out during processing; the character has no green in it.
