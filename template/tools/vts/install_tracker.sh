#!/usr/bin/env bash
# Install the OpenSeeFace tracker as a systemd user unit plus the Steam launch wrapper.
# Idempotent. Needs install_openseeface.sh to have run first.
# The unit is NOT enabled: vts-with-tracker starts it when a game launches.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OSF="${OSF:-$HOME/.local/share/OpenSeeFace}"
BIN="$HOME/.local/bin"
UNITDIR="$HOME/.config/systemd/user"

if [ ! -x "$OSF/.venv/bin/python" ]; then
  echo "OpenSeeFace not found at $OSF; run install_openseeface.sh first" >&2
  exit 1
fi

mkdir -p "$OSF" "$BIN" "$UNITDIR"
install -m 755 "$HERE/face_tracker.sh" "$OSF/face_tracker.sh"
install -m 755 "$HERE/vts-with-tracker" "$BIN/vts-with-tracker"
sed "s|@FACE_TRACKER@|$OSF/face_tracker.sh|g" \
  "$HERE/vts-facetracker.service" > "$UNITDIR/vts-facetracker.service"
systemctl --user daemon-reload

echo "Installed: $OSF/face_tracker.sh"
echo "Installed: $BIN/vts-with-tracker"
echo "Installed: $UNITDIR/vts-facetracker.service (not enabled)"
echo
echo "Steam launch options (Properties > Launch Options):"
echo "  $BIN/vts-with-tracker %command%"
echo
echo "Manual stop if needed:  systemctl --user stop vts-facetracker"
