# VTube Studio on Linux (Proton)

VTube Studio (Steam app 1325860) is a Windows Unity app. Rendering, models, physics and the API work fine under Proton.
**Webcam tracking doesn't**: the bundled Windows OpenSeeFace tracker opens the camera through Wine's DirectShow but receives no frames.
The fix is to run OpenSeeFace natively and let VTS listen for it.

## Contents
- Symptom → diagnosis
- Fix: native OpenSeeFace + ip.txt
- Start the tracker with VTS (unit + Steam wrapper)
- Camera frame rate in dim light
- Tracking rate
- Launching / killing VTS without Steam
- Limits

## Symptom → diagnosis
The user says: "VTS sees my webcam but shows 0 FPS."

The newest `StreamingAssets/Logs/application_log_*.txt` shows the tracker starting, with:
- `Tracker path: ...OpenSeeFaceTracker_v_1_20_2\binary\facetracker.exe`;
- the camera line `Camera: "<name>" ... Resolution: 1280x720 Frame rate: 30`;
- then `[OSF] Tracker: No frame` every second, sometimes `DShowCapture exception ... Failed to start capture` → `Escapi failed` → `There was no valid input`.

This is Wine bug 53750 (Windows OpenSeeFace gets no webcam frames). Check that the camera works on Linux with `v4l2-ctl -d /dev/video0 --list-formats-ext` and a short `--stream-mmap` test.

At startup the log also says `[OSF] No network tracker IP file found. Starting in local tracker mode.` and `[OSF] Listening: True`.
"Local tracker mode" means VTS launches its own (broken) tracker.

## Fix: native OpenSeeFace + ip.txt
1. **Install OpenSeeFace natively:** `tools/vts/install_openseeface.sh`. It clones emilianavt/OpenSeeFace to `~/.local/share/OpenSeeFace`, makes a uv venv with Python 3.11, and installs `onnxruntime opencv-python pillow numpy==1.26.1` (the old numpy is required).
2. **Switch VTS to network-tracker mode** by creating `<VTS>/VTube Studio_Data/StreamingAssets/ip.txt`:
   ```
   ip=127.0.0.1
   port=11573
   ```
   - `127.0.0.1` listens on this machine only; use `0.0.0.0` only if the tracker runs on another machine.
   - With this file VTS no longer starts its own tracker and just listens. Deleting the file reverts that.
   - VTS reads it **at startup**, so restart VTS.
3. **Run the tracker:** `tools/vts/face_tracker.sh`. It runs
   `facetracker.py -c 0 -W 640 -H 480 -F 30 --model 4 --discard-after 0 --scan-every 0 --no-3d-adapt 1 --max-feature-updates 900 --ip 127.0.0.1 --port 11573 --max-threads 2`.
   - `--model 4` is the wink-optimised model, the same one VTS's own tracker uses.
   - The other flags mirror the arguments VTS passes to its tracker (visible in the log).
   - `--max-threads 2` halves the per-frame time (24 → 12 ms). Extra arguments after the script name (`"$@"`) override it.
   - Running it by hand works for a test. For every day, see the next section.
4. **Start VTS.** If it asks for a camera, any choice works; the data comes from the native tracker.

**Verifying without seeing the screen:**
- the tracker opens the camera and prints per-frame `Took N ms` lines. Python buffers when piped, so use `PYTHONUNBUFFERED=1`. Tracking lines only appear with a face in view.
- VTS logs no longer show `local tracker mode`.

Never save or view camera frames to debug: measuring frame rate or mean brightness is enough and respects privacy.

## Start the tracker with VTS (unit + Steam wrapper)
**Nothing starts the native tracker.** After a reboot VTS shows 0 FPS until `face_tracker.sh` runs again, even though `ip.txt` is still there. The fix is to make VTS's launch start it.

`tools/vts/install_tracker.sh` (idempotent; run `install_openseeface.sh` first):
- copies `face_tracker.sh` to `$OSF/face_tracker.sh` and `vts-with-tracker` to `~/.local/bin/`;
- writes the **persistent** user unit `~/.config/systemd/user/vts-facetracker.service` from `tools/vts/vts-facetracker.service` and runs `systemctl --user daemon-reload`. The unit has **no `[Install]` section**: it never starts at login.

Then the user sets the Steam launch option (VTube Studio → Properties → Launch Options):

```
<HOME>/.local/bin/vts-with-tracker %command%
```

- **What the wrapper does:** starts the unit, runs the game, and stops the unit when the game exits (traps EXIT / INT / TERM / HUP). If the unit fails to start, it launches the game anyway, with a warning.
- **The webcam is on only while VTS runs.** Say so to the user before installing: the camera light comes on with VTS.
- **Manual stop:** `systemctl --user stop vts-facetracker`.
- **Why a persistent unit and not `systemd-run --user --unit=vts-facetracker ...`:** stopping a transient unit **deletes** it, so `systemctl --user start vts-facetracker` fails afterwards and you must re-run `systemd-run` every time.

## Camera frame rate in dim light
Many UVC webcams (e.g. Logitech C270) have `exposure_dynamic_framerate=1`: in low light they lengthen exposure and drop to about 12 fps.
- **Check:** `v4l2-ctl -d /dev/video0 -l | grep -i exposure`.
- **Fix:** `v4l2-ctl -d /dev/video0 -c exposure_dynamic_framerate=0`, which gives about 27–30 fps at 640x480 (the image gets darker; more light helps tracking).
- **Persistence:** the setting resets on replug or reboot, so `face_tracker.sh` re-applies it on every start.
- **Resolution:** at 1280x720, YUYV is slow (~5–10 fps). 640x480 is plenty for face tracking.

## Tracking rate
Expect **~15–17 fps** of tracking (VTS showed 17 FPS at 90% confidence), although the camera delivers ~26 fps raw (`v4l2-ctl --stream-mmap`, frames discarded, never saved). The cap is OpenSeeFace's capture reader: manual exposure and `-F 60` didn't raise it. Don't chase more. A *choppy ~12 fps in a dim room* is the camera's dynamic framerate instead (above). The camera stays at `auto_exposure=3`; `face_tracker.sh` keeps only `exposure_dynamic_framerate=0`.

## Launching / killing VTS without Steam
Useful for automated load tests; it also keeps the user from showing as "online". Run it from the VTS directory:

```
STEAM_COMPAT_DATA_PATH=<library>/steamapps/compatdata/1325860 \
STEAM_COMPAT_CLIENT_INSTALL_PATH=<steam root> \
STEAM_COMPAT_INSTALL_PATH="$PWD" SteamAppId=1325860 SteamGameId=1325860 \
<proton dir>/proton waitforexitandrun "Z:$PWD/VTube Studio.exe" -nosteam
```

- `proton run` exits before Unity starts; `waitforexitandrun` works.
- A "Failed to connect to Steam" warning is harmless.
- **Proton build:** a GE-Proton in `~/.local/share/Steam/compatibilitytools.d/` or Steam's own `steamapps/common/Proton*`.
- **Kill:** `WINEPREFIX=<compatdata>/pfx <proton dir>/files/bin/wineserver -k`.
- **Screenshots:** they can't confirm anything while the user's session is locked (you get the lock screen). Use the logs.

## Limits
- **Face only.** Native OpenSeeFace tracks the face. VTS's own tracker build adds MediaPipe hand tracking, which doesn't work this way.
- **Phone tracking.** The VTS iPhone/Android app over Wi-Fi works and is the high-quality alternative.
