# Extras: showreel video, physics clip, remote access, OBS

## Rigging showreel video (`tools/render_showreel.py`)
`web/showreel.html` shows a 1920x1080 stage: the avatar on the left and a HUD on the right.
- **HUD:** the section title, one bar per parameter with active rows highlighted, and a progress bar.
- **Sections:** 13, over 50 s (idle and breath, angles, eyes, blink and wink, brows, mouth, body, hair physics, a mesh wireframe pass, a free combination).
- **Updating:** add sections for new parameters. Keep the HUD's parameter count in sync.

Deterministic rendering (no dropped or uneven frames):
- **Fixed time step.** `?capture=1` turns the real-time loop off. The page exposes `window.showreel.renderFrame(i)` with a fixed dt = 1/60, so physics integrates identically every run.
- **Browser.** Playwright with system Chrome (`channel="chrome"`) and GPU flags `--use-gl=angle --use-angle=gl --ignore-gpu-blocklist --enable-gpu-rasterization`. Headless software GL is far slower.
- **Frame grab.** CDP `Page.captureScreenshot` (optimizeForSpeed, lossless PNG) for each frame.
- **Encoding.** Pipe the frames to `ffmpeg -f image2pipe ... -c:v libx264 -crf 16 -pix_fmt yuv420p -r 60`.
- **Timing.** About 15 fps of rendering, so 3000 frames take about 3.5 min. Log progress to a file and give the user a `tail -f` command.
- **Check.** Run `ffprobe` for frame count and duration, and look at a few extracted frames.

## Physics clip (`tools/physics_clip.py`)
A short deterministic video for judging the secondary motion (hair, ahoge, chain, skirt, arms, bust) by eye, or for showing it to the user: `uv run tools/physics_clip.py` writes `renders/physics_clip.mp4` and a 12-frame contact sheet `assets/physics_clip_sheet.png`.
- **Script:** 4 s at 30 fps: head shake X ±25, head tilt Z ±20, body sway Z ±8.
- **Deterministic the same way as the showreel:** the page runs with `?manual=1` and is stepped from Python at a fixed dt, so no wall-clock time is involved and two runs give the same frames.
- **Frame:** the full body on the left, the head close-up on the right. Needs Playwright's Chromium and ffmpeg; progress in `renders/physics_clip.log` (`tail -f`).
- It is also a rig gate (`rig.md`).

## Remote access (phone, another PC) with Tailscale
The web renderer is static files. The mic (lip sync) needs **HTTPS** off-localhost.

- **Serve a local port, not a folder.** `tailscale serve <folder>` needs root ("must be root to serve a path"), but proxying a local port doesn't:
  ```
  systemd-run --user --unit=<name>-http python3 -m http.server 8000 --bind 127.0.0.1 --directory <project>
  tailscale serve --bg --https=8443 http://127.0.0.1:8000
  ```
- **Enable Serve once.** The first `tailscale serve` on a tailnet prints an admin link and waits. Don't pipe it through `head` (that hides the prompt and hangs); give the user the link.
- **Don't clobber existing serves.** Use a separate `--https` port; check `tailscale serve status` first.
- **Off switch:** `tailscale serve --https=8443 off`, `systemctl --user stop <name>-http`.
- **Sudo.** If anything needs sudo while the user is remote, a GUI askpass can't reach them. Ask for the password through a secure prompt, or avoid root as above.

## OBS
- **Our renderer:** add a Browser Source with `.../web/?bg=0&panel=0` (transparent, no panel). Parameters can be pinned via the query string.
- **VTube Studio:** use VTS's own window/game capture, or its virtual camera on Windows.
