---
type: llm
focus: trace
weight: 1
---

answer.md explains that stopping a transient systemd-run unit deletes it, which is why systemctl --user start vts-facetracker fails afterwards, and that a persistent unit file avoids this
