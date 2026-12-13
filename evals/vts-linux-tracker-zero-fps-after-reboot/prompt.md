---
tags: [l2d-skill]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

vtube studio on arch via proton. i followed your guide last week: native openseeface is installed, ip.txt has 127.0.0.1 / 11573, and tracking worked great. but after every reboot VTS shows 0 FPS and the model doesn't move until i open a terminal and run face_tracker.sh by hand. i tried starting it once with systemd-run --user --unit=vts-facetracker, which worked, but after i stopped it `systemctl --user start vts-facetracker` says the unit doesn't exist. i don't want the camera running when VTS isn't open. how do i make this automatic? write the steps into answer.md
