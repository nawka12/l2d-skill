#!/usr/bin/env bash
# Download the official Live2D Cubism Core (web build) into tools/vendor/.
# Needed by tools/moc3 (core_eval.mjs), tools/verify_vts.py and web/cubism.html.
set -euo pipefail
cd "$(dirname "$0")"
URL="https://cubism.live2d.com/sdk-web/cubismcore/live2dcubismcore.min.js"
mkdir -p vendor
curl -fsSL --retry 3 -o vendor/live2dcubismcore.min.js.part "$URL"
mv vendor/live2dcubismcore.min.js.part vendor/live2dcubismcore.min.js
echo "saved $(pwd)/vendor/live2dcubismcore.min.js ($(wc -c < vendor/live2dcubismcore.min.js) bytes)"
cat <<'NOTE'

LICENSE: live2dcubismcore.min.js is Live2D proprietary software, covered by the
Live2D Proprietary Software License (https://www.live2d.com/eula/live2d-proprietary-software-license-agreement_en.html).
Do not commit or redistribute it. tools/vendor/ is gitignored; keep it that way.
NOTE
