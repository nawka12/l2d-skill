# l2d-skill

An agent skill that builds a Live2D VTuber avatar, bust-up or full body, and gets it running in VTube Studio without Cubism Editor.
It produces a real Cubism `.moc3` model with a bundled moc3 writer and checks it against the official Cubism Core.

![Full-body model: whole body on the left, head close-up on the right, with head turns, head tilt and body sway; hair, skirt, arms, bust and chain move by physics](docs/showcase/hero.gif)

> **Disclaimer.** This project is an experiment: it tests how far an AI agent can take a VTuber avatar on its own, from art to a working VTube Studio model.
> It is not meant to replace Live2D artists or illustrators, and it doesn't match their work. Character design, layered illustration and hand-tuned rigging are crafts, and much of what this skill does was learned from models made by Live2D artists, such as the VTube Studio and Cubism sample models.
> If you want an avatar to stream with, consider commissioning an illustrator and a rigger.

## What it does

The agent walks you through these stages, with a check at the end of each one:

1. Generate layered character art with an image-editing model (Gemini / Nano Banana prompts are included).
2. Slice the art into parts and build the mesh model.
3. Rig it in a WebGL mesh renderer: head-turn parallax, blink, expressions, and physics for hair, ahoge, skirt, arms and bust.
4. Export a Cubism `.moc3` plus `model3.json`, `physics3.json`, `cdi3.json` and `vtube.json`.
5. Verify the export against the official Cubism Core, vertex by vertex.
6. Install it into VTube Studio and load-test it.
7. On Linux/Proton, fix VTube Studio (webcam at 0 FPS) with native OpenSeeFace tracking that starts with VTS.

The web rig is the single source of truth: you tune motion once in the rig and re-export. Keyforms are never edited by hand.

## Modes

One template serves both. The mode follows from what is in `assets/raw/`.

- **Bust-up**: one master image and its layers.
- **Full body**: a full-body master plus head, torso and legs tiles, each redrawn at full resolution and placed on one canvas.
  This adds arms, skirt, legs, a bust spring and more physics.

## Showcase

Everything below comes from one full-body run of the skill.

| | |
|---|---|
| ![Top row: full-body art, the rebuilt model, the model blinking with an open mouth. Bottom row: the same three at head close-up](docs/showcase/01-art-to-model.jpg) | ![Eight head poses: rest, head turns and tilt, one eye closed, smiling eyes, open mouth, blush](docs/showcase/02-head-poses.jpg) |
| Generated art, the rebuilt model and a blink with an open mouth. | Head pose sheet: angles, one-eye blink, smile, mouth, cheek. |
| ![Five full-body poses: rest, body lean, body tilt with head tilt, arm sway, skirt sway](docs/showcase/03-body-poses.jpg) | ![Rig render, exported model rendered in the Cubism Core, and a 4x amplified difference, at rest and with the arms swung and the body turned and tilted](docs/showcase/04-rig-vs-core.jpg) |
| Body pose sheet: lean, tilt, arm and skirt sway. | The rig and the exported model rendered in the official Core, side by side, with a 4x difference image. |
| ![An accessory layer on and off through a custom parameter, full head and eye zoom](docs/showcase/05-accessory-toggle.jpg) | ![Ten plots of the rig's spring physics against the exported physics3 pendulum over 12 seconds](docs/showcase/06-physics-fit.jpg) |
| A custom parameter fades an accessory in and out, for a VTS hotkey. | Physics fit: the rig's springs against the exported `physics3.json`, per group. |

## Verified

Numbers from the full-body run above:

- The exported model loads in VTube Studio: 33 ArtMeshes, 32 parameters (10 of them physics), `.moc3` consistency check passed.
- Against the official Cubism Core, over 465 parameter vectors: max error 1.24 px, p99 0.78 px (canvas pixels; the gates are 1.88 px and 1.25 px).
- 17 checks pass, 0 fail, including opacity, expression and hotkey checks.

## Install

Claude Code (personal skill), from inside this folder:

```
mkdir -p ~/.claude/skills
ln -s "$PWD" ~/.claude/skills/l2d-skill
```

Skills are found when a session starts, so start a new one. Check: `/l2d-skill` is offered as a command.
The agent usually loads it by itself when you mention Live2D, VTube Studio, a VTuber model and so on.
Edits to this folder take effect in the next session; there is no need to re-link.

Other agents that read Agent Skills: point them at this folder. The entry point is `SKILL.md`.

## Layout

- `SKILL.md`: workflow (both modes), gates, hard-won rules, diagnosis table.
- `references/`: art, slicing, rig, Cubism export, VTube Studio, Linux VTS, extras.
- `template/`: the working project to copy: tools, web renderer and rig, exporter, verifier, moc3 library, VTS helpers, example prompts (bust-up and full body).
- `evals/`: test cases for the skill.

## Requirements

`uv`, `node`, `ffmpeg`, Chrome or Chromium with Playwright, and an image-editing model for the art.
On Linux, tracking also needs `systemd --user` and `v4l2-ctl`. The full list is in `SKILL.md`.

## Cubism Core

The official `live2dcubismcore.min.js` is needed for verification and the Core-based viewer.
It is **not** included, because it is licensed under the Live2D Proprietary Software License.
`template/tools/fetch_cubism_core.sh` downloads it into the project's gitignored `tools/vendor/`.

## License

MIT, see [LICENSE](LICENSE). It covers this repository only.
The Live2D Cubism Core is proprietary, is not included here and is not covered by this license.
