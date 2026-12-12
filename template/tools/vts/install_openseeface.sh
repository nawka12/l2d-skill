#!/usr/bin/env bash
# Install native-Linux OpenSeeFace (used by face_tracker.sh to feed VTube Studio under Proton).
# Idempotent. Target folder: $OSF (default ~/.local/share/OpenSeeFace). Needs git and uv.
set -euo pipefail
OSF="${OSF:-$HOME/.local/share/OpenSeeFace}"

if [ -d "$OSF/.git" ]; then
  echo "OpenSeeFace already cloned at $OSF"
else
  git clone --depth 1 https://github.com/emilianavt/OpenSeeFace "$OSF"
fi

cd "$OSF"
[ -x .venv/bin/python ] || uv venv --python 3.11 .venv
# numpy 1.26.x is required by OpenSeeFace (it breaks on numpy 2).
uv pip install --python .venv/bin/python onnxruntime opencv-python pillow numpy==1.26.1
echo "OpenSeeFace ready: $OSF  (run tools/vts/face_tracker.sh)"
