# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright", "pillow"]
# ///
"""Headless pose sheets for the rig gate: renders web/index.html per pose and montages the shots.

    uv run tools/pose_sheet.py [--only head|body|torso|shoulders] [--log renders/pose_sheet.log]

Writes assets/pose_sheet_head.png (view=head, cells 720x855) and, for a full-body model (web/rig.js FULL_BODY parts),
assets/pose_sheet_body.png (full body, cells 576x1024), assets/pose_sheet_torso.png (chest close-up for the bust bounce)
and assets/pose_sheet_shoulders.png (both shoulders at 3x the body sheet's zoom, for the arm/torso seam; then the arms'
inner edges along the bust, and the whole arms for the bend), each cell labelled with its pose. Poses of an absent
optional part are left out. The close-up views (torso, shoulders: BUST_EDGE, WHOLE_ARMS) are canvas boxes of the
full-body example. Poses can pin physics outputs (sway ahoge 10): the viewer's sway= parameter, still mode only; the
limits come from the springs the rig runs for this model (web/physics.js).
Needs Playwright's Chromium: `uv run --with playwright playwright install chromium`.
Progress goes to stdout and the log file (follow it with `tail -f`).
"""
import argparse
import functools
import http.server
import io
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BG = 224  # page background gray, as in assets/preview.png
FLAGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]

# Short names -> rig param ids; Param<name> otherwise. Paired names set both sides.
PAIRS = {
    "EyeOpen": ["ParamEyeLOpen", "ParamEyeROpen"],
    "EyeSmile": ["ParamEyeLSmile", "ParamEyeRSmile"],
    "BrowY": ["ParamBrowLY", "ParamBrowRY"],
    "BrowForm": ["ParamBrowLForm", "ParamBrowRForm"],
}


# The springs the rig runs for this model (web/physics.js SPRINGS of the parts it has) and whether it is full body.
_RIG = json.loads(subprocess.run(
    ["node", "--input-type=module", "-e",
     "import { readFileSync } from 'node:fs'; import { Rig } from './web/rig.js'; "
     "const r = new Rig(JSON.parse(readFileSync('assets/model.json', 'utf8'))); "
     "console.log(JSON.stringify({ full: r.full, springs: r.springs }))"],
    cwd=ROOT, capture_output=True, text=True, check=True).stdout)
FULL, SPRINGS = _RIG["full"], _RIG["springs"]
MAX = {k: v["max"] for k, v in SPRINGS.items()}  # physics limits (degrees; the bust's is 1)


def pose(*items, sway=None):
    """pose('AngleX', 30, 'AngleY', 30, sway={'ahoge': 10}) -> (label, {rig id: value, 'sway': 'ahoge:10'})."""
    params, parts = {}, []
    for name, v in zip(items[::2], items[1::2]):
        for pid in PAIRS.get(name, [f"Param{name}"]):
            params[pid] = v
        parts.append(f"{name} {v:g}")
    for pid, v in (sway or {}).items():
        parts.append(f"{pid} sway {v:g}")
    if sway:
        params["sway"] = ",".join(f"{k}:{v}" for k, v in sway.items())
    return " + ".join(parts), params


HEAD = [("rest", {})]
for name in ("AngleX", "AngleY", "AngleZ"):
    HEAD += [pose(name, 30), pose(name, -30)]
HEAD += [pose("AngleX", 30, "AngleY", 30), pose("AngleX", -30, "AngleY", -30, "AngleZ", 15)]
for v in (0, 0.5, 0.05):  # 0.05 is just above the open/closed art swap
    HEAD += [pose("EyeLOpen", v), pose("EyeROpen", v)]
HEAD += [pose("EyeSmile", 1, "EyeOpen", 0)]
for name in ("EyeBallX", "EyeBallY"):
    HEAD += [pose(name, 1), pose(name, -1)]
HEAD += [pose("MouthOpenY", 1), pose("MouthForm", 1), pose("MouthForm", -1)]
for name in ("BrowY", "BrowForm"):
    HEAD += [pose(name, 1), pose(name, -1)]
HEAD += [pose("Cheek", 1)]
# secondary motion: the chain and hair hang at large tilt (AngleZ +-30 above), the springs at their limits
def ahoge_view():
    """view=head moved up so the ahoge (which pokes above hair_back) is in frame; same size, so the same cell aspect."""
    m = {p["id"]: p for p in json.loads((ROOT / "assets" / "model.json").read_text())["parts"]}
    hb, ah = m["hair_back"], m["ahoge"]
    w, h = hb["w"] * 1.2, hb["h"] * 1.2
    return f"{hb['x'] - 0.1 * hb['w']},{ah['y'] - 0.04 * h},{w},{h}"


for sign in (1, -1):
    if "ahoge" in MAX:
        label, params = pose(sway={"ahoge": sign * MAX["ahoge"]})
        HEAD += [(label, {**params, "view": ahoge_view()})]
    if "monocle_chain" in MAX:
        HEAD += [pose(sway={"monocle_chain": sign * MAX["monocle_chain"]})]

BODY = [("rest", {})]
for name in ("BodyAngleX", "BodyAngleY", "BodyAngleZ"):
    BODY += [pose(name, 10), pose(name, -10)]
BODY += [pose("Breath", 1), pose("BodyAngleZ", 10, "AngleZ", -30), pose("BodyAngleX", 10, "AngleX", 30)]
for sign in (1, -1):
    BODY += [pose(sway={k: sign * MAX[k] for k in ks}) for ks in (("arm_r", "arm_l"), ("skirt",), ("bust",)) if ks[0] in MAX]
TORSO = [("rest", {}), pose(sway={"bust": 1}), pose(sway={"bust": -1})]
# Shoulder close-up (both shoulders down to the elbows, 3x the body sheet's zoom): the arm/torso seam under body lean and
# arm sway (the sway bends the arm below the shoulder cap; the cap stays on the torso).
ARMS = lambda v: {"arm_r": v, "arm_l": v}  # noqa: E731


def body_pose(x=0, y=0, z=0, breath=0, arms=None):
    """A body pose with a short label (BodyX/Y/Z, Breath, both arms' sway pinned in degrees)."""
    items = [i for n, v in (("BodyAngleX", x), ("BodyAngleY", y), ("BodyAngleZ", z), ("Breath", breath)) if v for i in (n, v)]
    _, params = pose(*items, sway=None if arms is None else ARMS(arms))
    label = " ".join(f"{n}{v:+g}" for n, v in (("X", x), ("Y", y), ("Z", z)) if v) + (" breath 1" if breath else "")
    return (label + (f" arms {arms:+g}" if arms is not None else "")).strip() or "rest", params


M = MAX.get("arm_r", 0)
SHOULDERS = [body_pose()]
for k in "xyz":
    SHOULDERS += [body_pose(**{k: 10}), body_pose(**{k: -10})]
SHOULDERS += [body_pose(arms=M), body_pose(arms=-M), body_pose(z=10, arms=-M), body_pose(z=-10, arms=M)]
for sg in (1, -1):
    SHOULDERS += [body_pose(10 * sg, 10 * sg, 10 * sg, 1, -sg * M), body_pose(-10 * sg, 10 * sg, 10 * sg, 1, sg * M)]
# ... then the arms' inner edges along the bust (armpit to under the bust, both arms in one view, ~4.3x): the body has no
# paint behind the arm there, so any motion of the upper arm against the torso (sway, roll, yaw, pitch, breath) would open
# a background strip.
BUST_EDGE = "1455,1990,1429,910"
_edge = [body_pose(), body_pose(arms=M), body_pose(arms=-M)]
for sg in (1, -1):
    _edge += [body_pose(z=10 * sg), body_pose(z=10 * sg, arms=-sg * M), body_pose(x=10 * sg), body_pose(y=10 * sg),
              body_pose(10 * sg, 10 * sg, 10 * sg, 1, -sg * M), body_pose(-10 * sg, 10 * sg, 10 * sg, 1, sg * M)]
SHOULDERS += [(f"bust edge: {label}", {**params, "view": BUST_EDGE}) for label, params in _edge]
# ... and both whole arms (~1.5x), for the bend over the forearm.
WHOLE_ARMS = "90,1830,4160,2650"
_arms = [body_pose(), body_pose(arms=M), body_pose(arms=-M), body_pose(z=10, arms=-M), body_pose(z=-10, arms=M),
         body_pose(10, -10, -10, 1, M)]
SHOULDERS += [(f"arms: {label}", {**params, "view": WHOLE_ARMS}) for label, params in _arms]


def font(size):
    for f in ("DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def montage(shots, cols, path):
    """shots: [(label, PIL image)] -> grid with a label strip above every cell."""
    cw, ch = shots[0][1].size
    strip, gap = 40, 8
    rows = -(-len(shots) // cols)
    sheet = Image.new("RGB", (cols * cw + (cols + 1) * gap, rows * (ch + strip) + (rows + 1) * gap), (255, 255, 255))
    d, f = ImageDraw.Draw(sheet), font(24)
    for i, (label, im) in enumerate(shots):
        x, y = gap + (i % cols) * (cw + gap), gap + (i // cols) * (ch + strip + gap)
        d.text((x + 8, y + 6), label, fill=(20, 20, 20), font=f)
        sheet.paste(im, (x, y + strip))
    sheet.save(path)
    return sheet.size


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    handler = functools.partial(Quiet, directory=str(ROOT))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def render(browser, base, params, view, size):
    """Screenshot web/index.html (still, no panel, gray bg) with the given params; raises on page errors."""
    q = {"still": 1, "panel": 0, "bg": BG, **params}
    if view and "view" not in q:  # a pose may bring its own view (same aspect as the sheet's cells)
        q["view"] = view
    page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
    try:
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/web/index.html?{urlencode(q)}")
        page.wait_for_function("document.documentElement.dataset.ready === '1'", timeout=60000)
        page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")
        err = page.evaluate("document.getElementById('errors').textContent")
        if err or errors:
            raise RuntimeError(f"page errors for {q}: {err or errors}")
        return Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    finally:
        page.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=("head", "body", "torso", "shoulders"), help="render just one sheet")
    ap.add_argument("--log", default=str(ROOT / "renders" / "pose_sheet.log"))
    args = ap.parse_args()
    logp = Path(args.log)
    logp.parent.mkdir(parents=True, exist_ok=True)
    log = open(logp, "w", buffering=1)

    def say(msg):
        log.write(msg + "\n")
        print(msg, flush=True)

    model = json.loads((ROOT / "assets" / "model.json").read_text())
    hb = next(p for p in model["parts"] if p["id"] == "hair_back")
    head_aspect = (hb["w"] * 1.2) / (hb["h"] * 1.2)  # view=head: bbox + 10% margin each side
    cw, ch = model["canvas"]["w"], model["canvas"]["h"]
    sheets = [  # (name, poses, view, cell size, columns, output, rendered for this model)
        ("head", HEAD, "head", (round(855 * head_aspect), 855), 7, ROOT / "assets" / "pose_sheet_head.png", True),
        ("body", BODY, None, (round(1024 * cw / ch), 1024), 5, ROOT / "assets" / "pose_sheet_body.png", FULL),
        ("torso", TORSO, "1450,1600,1450,1500", (725, 750), 3, ROOT / "assets" / "pose_sheet_torso.png",
         "bust" in MAX),
        ("shoulders", SHOULDERS, "1150,1700,2040,1300", (812, 517), 3, ROOT / "assets" / "pose_sheet_shoulders.png",
         "arm_r" in MAX),
    ]
    srv = serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    t0 = time.time()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=FLAGS)
            for name, poses, view, size, cols, out, wanted in sheets:
                if args.only and args.only != name:
                    continue
                if not wanted:
                    say(f"== {name}: skipped (the model has no {'body parts' if name == 'body' else name})")
                    continue
                say(f"== {name}: {len(poses)} poses, cells {size[0]}x{size[1]} -> {out}")
                shots = []
                for i, (label, params) in enumerate(poses, 1):
                    t = time.time()
                    shots.append((label, render(browser, base, params, view, size)))
                    say(f"[{name} {i}/{len(poses)}] {label}  ({time.time() - t:.1f}s)")
                say(f"wrote {out} {montage(shots, cols, out)}")
            browser.close()
    finally:
        srv.shutdown()
    say(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    sys.exit(main())
