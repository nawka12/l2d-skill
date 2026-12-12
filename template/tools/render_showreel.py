# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright"]
# ///
"""Render web/showreel.html to renders/showreel.mp4 (1920x1080, 60 fps, H.264) by stepping it frame by frame.

    uv run tools/render_showreel.py [--out renders/showreel.mp4] [--frames N] [--software]

Uses the installed Google Chrome (no Playwright browser download). Tries a GPU-backed flag set first and falls
back to SwiftShader. Progress goes to renders/render.log.
"""
import argparse
import base64
import socket
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1920, 1080, 60

# GPU-backed attempts first, then the software fallback known to work here.
FLAG_SETS = [
    ("gpu-gl", ["--use-gl=angle", "--use-angle=gl", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]),
    ("gpu-vulkan", ["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]),
    ("swiftshader", ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]),
]
PROBE = """() => {
  const gl = document.createElement('canvas').getContext('webgl2');
  if (!gl) return null;
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
}"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def launch(p, name, flags):
    """Launch Chrome with a flag set; return (browser, renderer string) or None if WebGL2 is unavailable."""
    browser = p.chromium.launch(channel="chrome", headless=True, args=flags)
    page = browser.new_page(viewport={"width": 64, "height": 64})
    renderer = page.evaluate(PROBE)
    page.close()
    if not renderer:
        browser.close()
        return None
    return browser, renderer


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "renders" / "showreel.mp4"))
    ap.add_argument("--log", default=str(ROOT / "renders" / "render.log"))
    ap.add_argument("--frames", type=int, default=0, help="render only the first N frames (testing)")
    ap.add_argument("--software", action="store_true", help="skip the GPU attempts")
    args = ap.parse_args()

    out, logp = Path(args.out), Path(args.log)
    out.parent.mkdir(parents=True, exist_ok=True)
    log = open(logp, "w", buffering=1)

    def say(msg):
        log.write(msg + "\n")
        log.flush()
        print(msg, flush=True)

    port = free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(ROOT)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    time.sleep(0.5)
    ff = None
    try:
        with sync_playwright() as p:
            browser = None
            for name, flags in FLAG_SETS:
                if args.software and name != "swiftshader":
                    continue
                try:
                    res = launch(p, name, flags)
                except Exception as e:  # noqa: BLE001
                    say(f"flags {name}: launch failed ({str(e).splitlines()[0]})")
                    continue
                if not res:
                    say(f"flags {name}: no WebGL2")
                    continue
                browser, renderer = res
                software = any(k in renderer.lower() for k in ("swiftshader", "llvmpipe", "software"))
                if software and name != "swiftshader":
                    say(f"flags {name}: software renderer ({renderer}), skipping")
                    browser.close()
                    browser = None
                    continue
                say(f"flags {name}: {renderer}  [{' '.join(flags)}]")
                break
            if browser is None:
                say("no usable Chrome flag set")
                sys.exit(1)

            page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            page.on("pageerror", lambda e: say(f"page error: {e}"))
            page.goto(f"http://127.0.0.1:{port}/web/showreel.html?capture=1")
            page.evaluate("window.showreel.ready")
            duration, fps = page.evaluate("[window.showreel.duration, window.showreel.fps]")
            total = round(duration * fps)
            if args.frames:
                total = min(total, args.frames)
            say(f"{total} frames, {duration:.2f}s @ {fps} fps -> {out}")

            cdp = page.context.new_cdp_session(page)  # much faster PNG encoding than page.screenshot()
            shot = lambda: base64.b64decode(  # noqa: E731
                cdp.send("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})["data"])

            ff = subprocess.Popen(
                ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", str(FPS), "-i", "-",
                 "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", "-r", str(FPS), str(out)],
                stdin=subprocess.PIPE,
            )
            t0 = time.time()
            for i in range(total):
                page.evaluate("i => window.showreel.renderFrame(i)", i)
                ff.stdin.write(shot())
                if i % 30 == 29 or i == total - 1:
                    el = time.time() - t0
                    rate = (i + 1) / el
                    say(f"frame {i + 1}/{total}  {rate:.1f} fps  elapsed {el:.0f}s  ETA {(total - i - 1) / rate:.0f}s")
            ff.stdin.close()
            ff.wait()
            say(f"done: {out}" if ff.returncode == 0 else f"ffmpeg exited with {ff.returncode}")
            browser.close()
            sys.exit(ff.returncode)
    finally:
        if ff and ff.poll() is None:
            ff.kill()
        server.terminate()


if __name__ == "__main__":
    main()
