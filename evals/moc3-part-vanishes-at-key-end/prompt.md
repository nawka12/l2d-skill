---
tags: [l2d-skill]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

I'm writing my own .moc3 exporter (python, no Cubism Editor). The model passes the Cubism Core consistency check and looks right at rest, but both eyebrow art meshes completely disappear as soon as ParamBrowLY goes above ~0.5 (the parameter range is -1..1). Their keyforms are bound to ParamBrowLY with keys [-1, 0, 0.5] because the brow doesn't move further than that. Also, a child warp deformer under the brows' parent vanishes with them. What's going on and how do I fix it? Put the explanation and the fix in answer.md.
