#!/usr/bin/env bash
# Native Linux OpenSeeFace for VTube Studio running under Proton.
# VTS's bundled Windows tracker opens the webcam but gets no frames in Wine,
# so VTS runs in network-tracker mode (StreamingAssets/ip.txt: ip=127.0.0.1,
# port=11573) and this tracker feeds it instead. --max-threads 2 halves the
# per-frame time (24 -> 12 ms); a later "$@" flag overrides it (argparse keeps the last).
set -euo pipefail
OSF="${OSF:-$HOME/.local/share/OpenSeeFace}"
CAM="${CAM:-0}"   # webcam index: /dev/video$CAM

# Keep 30 fps in dim light (otherwise the camera stretches exposure to ~12 fps).
v4l2-ctl -d "/dev/video$CAM" -c exposure_dynamic_framerate=0 2>/dev/null || true

cd "$OSF"
exec .venv/bin/python facetracker.py -c "$CAM" -W 640 -H 480 -F 30 --model 4 \
  --discard-after 0 --scan-every 0 --no-3d-adapt 1 --max-feature-updates 900 \
  --ip 127.0.0.1 --port 11573 --max-threads 2 "$@"
