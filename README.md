# l2d-skill

An agent skill (Claude Code / Agent Skills format) for building a Live2D-style VTuber avatar end to end:
1. AI-generated layered art;
2. slicing;
3. a WebGL mesh rig;
4. a real Cubism `.moc3` model written by a bundled moc3 writer (no Cubism Editor);
5. verification in the official Cubism Core;
6. VTube Studio packaging and install;
7. VTube Studio on Linux/Proton (native OpenSeeFace tracking, started with VTS).

Two modes, one template: **bust-up** (one master image and its layers) and **full body** (a full-body master plus head / torso / legs tiles redrawn at full resolution, placed on one canvas; adds arms, skirt, legs, a bust spring and more physics). The mode follows from what is in `assets/raw/`.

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

## Cubism Core

The official `live2dcubismcore.min.js` is needed for verification and the Core-based viewer.
It is **not** included, because it is licensed under the Live2D Proprietary Software License.
`template/tools/fetch_cubism_core.sh` downloads it into the project's gitignored `tools/vendor/`.
