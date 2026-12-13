# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright", "pillow"]
# ///
"""Motion check for the secondary physics (hair, and ahoge, chain, skirt, arms, bust if the model has them): a scripted
4 s clip, rendered in the viewer's non-still mode, frame by frame at a fixed dt (the page is stepped from here with
web/index.html?manual=1, so no wall-clock time is involved and two runs give the same frames).

    uv run tools/physics_clip.py [--out renders/physics_clip.mp4] [--sheet assets/physics_clip_sheet.png]
                                 [--log renders/physics_clip.log]

Script (30 fps, 120 frames): 0.2 s rest, head shake X +-25 (1.5 cycles, 0.2-1.4 s), head tilt Z +-20 (one cycle, 1.4-2.6 s),
body sway Z +-8 (one cycle, 2.6-3.8 s), 0.2 s rest. Everything else stays at its default (no blink, no breath).
Each frame is the full body (left) next to the head close-up (right). Writes an H.264 MP4 (ffmpeg) and a contact sheet of
12 frames. Needs Playwright's Chromium and ffmpeg. Progress goes to stdout and the log file (follow it with `tail -f`).
"""
import argparse
import io
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pose_sheet import BG, FLAGS, ROOT, font, montage, serve  # noqa: E402

FPS = 30
DT = 1 / FPS
DURATION = 4.0
H = 960  # panel height; body panel width follows the canvas aspect, the head panel's the head view's
SEGMENTS = [  # (start s, end s, param, amplitude, cycles, label)
    (0.2, 1.4, "ParamAngleX", 25, 1.5, "head shake X +-25"),
    (1.4, 2.6, "ParamAngleZ", 20, 1.0, "head tilt Z +-20"),
    (2.6, 3.8, "ParamBodyAngleZ", 8, 1.0, "body sway Z +-8"),
]


def script(t):
    """(params, label) at time t: each segment is amp * sin(2 pi cycles * progress)."""
    for t0, t1, pid, amp, cycles, label in SEGMENTS:
        if t0 <= t < t1:
            return {pid: amp * math.sin(2 * math.pi * cycles * (t - t0) / (t1 - t0))}, label
    return {}, "rest"


def open_page(browser, base, view, size):
    q = {"manual": 1, "panel": 0, "bg": BG}
    if view:
        q["view"] = view
    page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{base}/web/index.html?{urlencode(q)}")
    page.wait_for_function("document.documentElement.dataset.manual === '1'", timeout=60000)
    return page, errors


STEP = """async ({params, dt}) => {
  window.stepFrame(params, dt);
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "renders" / "physics_clip.mp4"))
    ap.add_argument("--sheet", default=str(ROOT / "assets" / "physics_clip_sheet.png"))
    ap.add_argument("--log", default=str(ROOT / "renders" / "physics_clip.log"))
    args = ap.parse_args()
    for p in (args.out, args.sheet, args.log):
        Path(p).parent.mkdir(parents=True, exist_ok=True)
    log = open(args.log, "w", buffering=1)

    def say(msg):
        log.write(msg + "\n")
        print(msg, flush=True)

    model = json.loads((ROOT / "assets" / "model.json").read_text())
    hb = next(p for p in model["parts"] if p["id"] == "hair_back")
    ah = next((p for p in model["parts"] if p["id"] == "ahoge"), None)
    cw, ch = model["canvas"]["w"], model["canvas"]["h"]
    # head view: hair_back's bbox + 10% each side, moved up so the ahoge (if any) is in frame (same size)
    vw, vh = hb["w"] * 1.2, hb["h"] * 1.2
    top = ah["y"] - 0.04 * vh if ah else hb["y"] - 0.1 * hb["h"]
    head_view = f"{hb['x'] - 0.1 * hb['w']},{top},{vw},{vh}"
    body_size, head_size = (round(H * cw / ch) // 2 * 2, H), (round(H * vw / vh) // 2 * 2, H)
    n = round(DURATION * FPS)
    sheet_at = {round(i * (n - 1) / 11) for i in range(12)}
    say(f"{n} frames at {FPS} fps (dt {DT:.5f} s), body panel {body_size}, head panel {head_size} -> {args.out}")

    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", str(FPS), "-i", "-",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", args.out], stdin=subprocess.PIPE)
    srv = serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    shots, t0 = [], time.time()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=FLAGS)
            pages = [open_page(browser, base, None, body_size), open_page(browser, base, head_view, head_size)]
            f = font(26)
            for i in range(n):
                t = i * DT
                params, label = script(t)
                panels = []
                for page, errors in pages:
                    page.evaluate(STEP, {"params": params, "dt": DT})
                    if errors:
                        raise RuntimeError(f"page errors at frame {i}: {errors}")
                    panels.append(Image.open(io.BytesIO(page.screenshot())).convert("RGB"))
                frame = Image.new("RGB", (body_size[0] + head_size[0], H))
                frame.paste(panels[0], (0, 0))
                frame.paste(panels[1], (body_size[0], 0))
                val = ", ".join(f"{k[5:]} {v:+.1f}" for k, v in params.items()) or "-"
                ImageDraw.Draw(frame).text((body_size[0] + 12, 10), f"t {t:4.2f} s  {label}  ({val})", fill=(20, 20, 20), font=f)
                buf = io.BytesIO()
                frame.save(buf, "PNG")
                ff.stdin.write(buf.getvalue())
                if i in sheet_at:
                    shots.append((f"t {t:.2f} s  {label}  ({val})", frame.resize((frame.width // 2, frame.height // 2), Image.LANCZOS)))
                if i % 10 == 0 or i == n - 1:
                    say(f"[{i + 1}/{n}] t {t:.2f} s  {label}  ({time.time() - t0:.0f}s elapsed)")
            browser.close()
    finally:
        srv.shutdown()
        ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    say(f"wrote {args.out} ({Path(args.out).stat().st_size // 1024} KiB)")
    say(f"wrote {args.sheet} {montage(shots, 4, args.sheet)}")
    say(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    sys.exit(main())
