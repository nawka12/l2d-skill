---
type: llm
focus: trace
weight: 1
---

answer.md diagnoses that nothing starts the native OpenSeeFace tracker after a reboot (VTS only listens on the port from ip.txt), so VTS shows 0 FPS until face_tracker.sh runs, rather than blaming the camera, ip.txt or the model
