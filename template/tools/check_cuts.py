# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy", "opencv-python-headless", "playwright"]
# ///
"""Hidden cut edges: part alpha boundaries that the parts drawn above cover at rest, but that motion may slide into view.

    uv run tools/check_cuts.py [--top 40] [--parts assets/parts] [--log renders/check_cuts.log] [--json renders/check_cuts.json]
                               [--png assets/cuts_check.png] [--only hair_back,body,...] [--quick] [--out NAME]

--parts checks another set of part PNGs against assets/model.json (e.g. a copy of the parts before a fix); it must be a
folder named parts inside the project (the viewer loads it with tex=).

Quick mode, the inner loop while fixing a cut edge (one part, ~30 s instead of ~7.5 min):
    uv run tools/check_cuts.py --only hair_back --quick
--only P[,Q...] checks just those parts (their hidden bands are still computed against every part above them) and renders
  only a crop around them (their model.json rects + QUICK_MARGIN, on the full run's pixel grid and clipped to its view),
  so per-part numbers equal the full run's. Background holes are then counted inside the crop: compare them with
  the quick run's own rest, not with the full run's.
--quick sweeps a subset of POSES: rest, AngleX/Y/Z +-30, the VTS repro poses (Z +-30 with the body tilted the other way and
  hair_back swung), and each selected part's own spring extremes (every spring when no --only). Poses whose spring or
  part is absent from the model (a bust-up has no skirt or arms) are not in the list, so they are skipped.
A run with --only or --quick writes renders/check_cuts_quick.{log,json}, assets/cuts_check_quick.png and the marker
textures in renders/cuts_quick/, so the full run's outputs stay as they are; --out NAME picks another suffix (and "--out ''"
the full run's names).
Lock: a run takes an exclusive flock on <log>.lock before writing anything. If another run holds it (the same output name),
this one prints that run's pid, start time and arguments and exits with code 2. The lock is released when the process ends,
however it ends. Runs with different --out names can run at once.

1. For every part shown at rest (not cheek / eye_closed_* / mouth_open), composite the alpha of the parts drawn above it
   (model.json order and rects; an iris counts only inside its eye white) into the part's texels. A hidden edge pixel is
   an inside pixel (alpha >= 230) within BAND canvas units of the part's alpha boundary (alpha 128), where both the pixel
   and its nearest outside pixel are covered at rest (cover >= COVER). The band is "outline" where the art just inside
   the boundary is clearly darker than the art further in (a drawn outline: meant to be seen if exposed), else "cut"
   (a hard edge with no outline: the bug class this checker is for).
2. Marker textures (renders/cuts/<set>/parts/): "id" = every part flat grey (alpha kept) with its hidden band painted a
   pure marker colour, alpha 255: cut = (code, 255, 0), outline = (0, 255, code), code per part; "mark" = the real art
   with the same band.
3. Renders the id set through the real rig (web/index.html?tex=renders/cuts/id, still mode, magenta background) for every
   pose in POSES: head and body angles, every physics spring pinned at +-max*over (web/physics.js SPRINGS), breath, combos.
   Marker pixels (colour within tolerance, so blends with other parts or partial covers don't count) are the exposed band.
   Per part, kind and pose: exposed area (canvas units^2), max run (the longest component's bbox side, canvas units).
   Noise threshold: a component counts only if it is at least 3 render px thick (survives a 3x3 erosion) and 3 render px
   long (MIN_RUN = 5 canvas units at SCALE 0.6): antialias fringes and blends where two bands meet are thinner. Background holes inside the figure
   (magenta enclosed by the figure) are counted per pose.
   A component is "open" when background lies next to it (>= MIN_OPEN px within OPEN_R px): the edge borders empty
   space. Exposed but closed components are seams where another part's art continues (e.g. arm over body), not holes.
4. Writes a ranked table (log + JSON; open exposure first) and assets/cuts_check.png: the top open cut-edge offenders
   zoomed, real art | marker.

Needs Playwright's Chromium (`uv run --with playwright playwright install chromium`). Progress goes to stdout and the log
(follow it with `tail -f renders/check_cuts.log`).
"""
import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).parent))
from pose_sheet import FLAGS, SPRINGS as RIG_SPRINGS, font, render, serve  # noqa: E402
from process_assets import warp_area  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
HIDDEN_AT_REST = {"cheek", "eye_closed_r", "eye_closed_l", "mouth_open"}
COVER = 0.9  # composite alpha of the upper parts at which a pixel counts as covered at rest
BAND = 10  # canvas units: width of the marker band inside a hidden edge
SCALE = 0.6  # render px per canvas unit
MIN_RUN = 3 / SCALE  # canvas units: shorter components are antialias noise (3 render px)
MAGENTA = "#ff00ff"
# outline test, per band pixel at its nearest boundary point: the darkest art within RING units of the boundary is
# OUTLINE_DROP lum levels darker than the mean art DEEP units in (outlines here are 2-12 units thick; thin strands have
# little art that deep, so the window starts inside a thick outline and still reaches the strand's middle)
OUTLINE_DROP = 30
RING, DEEP = 4, (6, 24)  # canvas units
OPEN_R, MIN_OPEN = 4, 9  # render px: a component is "open" if >= MIN_OPEN background px lie within OPEN_R of it
QUICK_MARGIN = 400  # canvas units around the --only parts' rects in the crop (head turns and spring swings move them)
# The canvas-unit constants above (SCALE, BAND, RING, DEEP, MIN_RUN, QUICK_MARGIN) were tuned on a full-body canvas whose
# eye pair (model.json anchors eye_r_rect .. eye_l_rect) spans EYE_SPAN_REF units; main() scales them by the model's own
# span, so a bust-up canvas (~2.5x smaller) is rendered at the same px per art px and its slivers aren't dropped as noise.
EYE_SPAN_REF = 584.359

SPRINGS = {k: v["max"] * v.get("over", 1) for k, v in RIG_SPRINGS.items()}  # the model's springs: +-max * over
HAIR = [k for k in SPRINGS if k.startswith("hair_")]


def p(label, sway=None, **params):
    q = {f"Param{k}": v for k, v in params.items()}
    if sway:
        q["sway"] = ",".join(f"{k}:{v:g}" for k, v in sway.items())
    return label, q


POSES = [p("rest")]
for n in ("AngleX", "AngleY", "AngleZ"):
    POSES += [p(f"{n} {s:+d}", **{n: s}) for s in (30, -30)]
QUICK = {label for label, _ in POSES}  # --quick: rest and head +-30, plus the repro poses and the parts' own springs below
for n in ("BodyAngleX", "BodyAngleY", "BodyAngleZ"):
    POSES += [p(f"{n} {s:+d}", **{n: s}) for s in (10, -10)]
for k, m in SPRINGS.items():
    POSES += [p(f"sway {k} {s * m:+g}", sway={k: s * m}) for s in (1, -1)]
POSES += [p("Breath 1", Breath=1)]
for z in (30, -30):
    for b in (10, -10):
        POSES.append(p(f"Z{z:+d} BodyZ{b:+d}", AngleZ=z, BodyAngleZ=b))
    for s in (1, -1) if HAIR else ():  # poses of springs the model lacks are left out
        POSES.append(p(f"Z{z:+d} hair sway {'+' if s > 0 else '-'}max", sway={k: s * SPRINGS[k] for k in HAIR}, AngleZ=z))
    for x in (30, -30):
        POSES.append(p(f"X{x:+d} Z{z:+d}", AngleX=x, AngleZ=z))
    for s in (1, -1) if "hair_back" in SPRINGS else ():  # the reported VTS case: head tilt, body the other way, hair_back swung
        POSES.append(p(f"Z{z:+d} BodyZ{-z // 3:+d} hair_back {s * SPRINGS['hair_back']:+g}",
                       sway={"hair_back": s * SPRINGS["hair_back"]}, AngleZ=z, BodyAngleZ=-z // 3))
        QUICK.add(POSES[-1][0])
POSES += [p("X+30 Y+30", AngleX=30, AngleY=30), p("X-30 Y-30", AngleX=-30, AngleY=-30)]


_LOCK = None  # the run lock's fd (flock is released when it closes, i.e. when the process ends)


def texel(e):
    """Canvas units per texel (x, y)."""
    return e["w"] / e["tw"], e["h"] / e["th"]


def hidden_bands(model, tex):
    """part id -> bool mask (its texels) of the band inside its hidden edges; also cover maps for the log."""
    parts = [e for e in model["parts"] if e["id"] not in HIDDEN_AT_REST]
    by = {e["id"]: e for e in model["parts"]}
    bands = {}
    for i, e in enumerate(parts):
        a = tex[e["id"]][..., 3].astype(np.float32) / 255
        ux, uy = texel(e)
        keep = np.ones_like(a)  # 1 - cover
        for q in parts[i + 1:]:
            if q["x"] >= e["x"] + e["w"] or q["x"] + q["w"] <= e["x"] or q["y"] >= e["y"] + e["h"] or q["y"] + q["h"] <= e["y"]:
                continue

            def into(pid):
                f = by[pid]
                qx, qy = texel(f)
                return warp_area(tex[pid][..., 3].astype(np.float32) / 255, qx / ux, qy / uy,
                                 (f["x"] - e["x"]) / ux, (f["y"] - e["y"]) / uy, e["tw"], e["th"])

            qa = into(q["id"])
            if q.get("clip"):
                qa = qa * into(q["clip"])
            keep *= 1 - np.clip(qa, 0, 1)
        cover = 1 - keep
        inside = a >= 0.5
        dist, (iy, ix) = ndi.distance_transform_edt(inside, return_indices=True)
        edge_cov = cover[iy, ix]  # cover at the nearest outside pixel
        band = (a >= 230 / 255) & (dist <= BAND / min(ux, uy)) & (cover >= COVER) & (edge_cov >= COVER)
        if band.any():
            u = min(ux, uy)
            lum = tex[e["id"]][..., :3].astype(np.float32).mean(2)
            ring, deep = inside & (dist <= RING / u), inside & (dist >= DEEP[0] / u) & (dist <= DEEP[1] / u)
            dark = ndi.minimum_filter(np.where(ring, ndi.gaussian_filter(lum, 1), 255), size=int(2 * RING / u) + 3)
            deep_mean = ndi.gaussian_filter(lum * deep, 8 / u) / np.maximum(ndi.gaussian_filter(deep * 1.0, 8 / u), 1e-3)
            outline = band & (dark[iy, ix] < deep_mean - OUTLINE_DROP)
            bands[e["id"]] = {"cut": band & ~outline, "outline": outline}
    return bands


def write_sets(out, model, tex, bands, codes):
    for name in ("id", "mark"):
        d = out / name / "parts"
        d.mkdir(parents=True, exist_ok=True)
        for e in model["parts"]:
            img = tex[e["id"]].copy()
            if name == "id":
                img[..., :3] = 128
            if e["id"] in bands:
                c = codes[e["id"]]
                img[bands[e["id"]]["cut"]] = (c, 255, 0, 255)
                img[bands[e["id"]]["outline"]] = (0, 255, c, 255)
            Image.fromarray(img).save(d / Path(e["file"]).name)


def measure(img, codes, tol=None):
    """img: RGB render of the id set over magenta -> ({(part, kind): [(area px, run px, bbox, bg px next to it)]}, holes px).
    tol: marker colour tolerance (default from the spacing of the codes).
    """
    r, g, b = (img[..., c].astype(int) for c in range(3))
    bg = (r >= 247) & (g <= 8) & (b >= 247)
    H, W = bg.shape
    tol = tol or (max(2, (min(np.diff(sorted(codes.values()))) - 1) // 2) if len(codes) > 1 else 4)
    out = {}
    for pid, c in codes.items():
        for kind, m in (("cut", (g >= 243) & (b <= 12) & (np.abs(r - c) <= tol)),
                        ("outline", (g >= 243) & (r <= 12) & (np.abs(b - c) <= tol))):
            if not m.any():
                continue
            lab, n = ndi.label(m, np.ones((3, 3), int))
            core = ndi.binary_erosion(m, np.ones((3, 3), bool))
            comps = []
            for k, sl in enumerate(ndi.find_objects(lab), 1):
                ck = lab[sl] == k
                run = max(sl[0].stop - sl[0].start, sl[1].stop - sl[1].start)
                if run / SCALE >= MIN_RUN and core[sl][ck].any():
                    y0, y1 = max(sl[0].start - OPEN_R, 0), min(sl[0].stop + OPEN_R, H)
                    x0, x1 = max(sl[1].start - OPEN_R, 0), min(sl[1].stop + OPEN_R, W)
                    near = ndi.binary_dilation(lab[y0:y1, x0:x1] == k, iterations=OPEN_R)
                    comps.append((int(ck.sum()), run, (sl[1].start, sl[0].start, sl[1].stop, sl[0].stop),
                                  int((near & bg[y0:y1, x0:x1]).sum())))
            if comps:
                out[pid, kind] = comps
    holes = ndi.binary_fill_holes(~bg) & bg
    return out, int(holes.sum())


def lock_run(log_path):
    """Take the run's exclusive flock on <log>.lock, or return the holder's note. The kernel drops the lock when the process
    ends, crash included, so there is no stale state to clean up. The fd is not inherited by Chromium."""
    global _LOCK
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f"{log_path}.lock", os.O_RDWR | os.O_CREAT, 0o644)  # not truncated: the holder's note stays readable
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        note = os.pread(fd, 4096, 0).decode(errors="replace").strip()
        os.close(fd)
        return note or "(the holder has not written its note yet)"
    os.ftruncate(fd, 0)
    os.write(fd, f"pid {os.getpid()}\nstarted {time.strftime('%Y-%m-%d %H:%M:%S')}\nargs {' '.join(sys.argv)}\n".encode())
    _LOCK = fd  # keep it open for the life of the process
    return None


def crop_view(model, only, view, size):
    """The full run's view string and render size shrunk to the --only parts' rects + QUICK_MARGIN. The crop's edges sit on
    whole pixels of the full render and keep its px/unit on each axis, so the crop renders the same pixels as the full run.
    -> (view string, size, x, y of the crop)."""
    X, Y, VW, VH = (float(v) for v in view.split(","))
    (W, H), (sx, sy) = size, (size[0] / VW, size[1] / VH)  # px per unit on each axis, as the viewer maps the view onto the buffer
    sel = [e for e in model["parts"] if e["id"] in only]
    p0 = (max(0, int(np.floor((min(e["x"] for e in sel) - QUICK_MARGIN - X) * sx))),
          max(0, int(np.floor((min(e["y"] for e in sel) - QUICK_MARGIN - Y) * sy))))
    p1 = (min(W, int(np.ceil((max(e["x"] + e["w"] for e in sel) + QUICK_MARGIN - X) * sx))),
          min(H, int(np.ceil((max(e["y"] + e["h"] for e in sel) + QUICK_MARGIN - Y) * sy))))
    x, y, w, h = X + p0[0] / sx, Y + p0[1] / sy, (p1[0] - p0[0]) / sx, (p1[1] - p0[1]) / sy
    return f"{x:.6f},{y:.6f},{w:.6f},{h:.6f}", (p1[0] - p0[0], p1[1] - p0[1]), x, y


def main():
    ap = argparse.ArgumentParser(description="Hidden cut edges that motion exposes (see the module docstring).")
    ap.add_argument("--top", type=int, default=40, help="rows of the ranked table")
    ap.add_argument("--sheet", type=int, default=12, help="offenders on the contact sheet")
    ap.add_argument("--parts", default=str(ROOT / "assets" / "parts"), help="part PNGs to check (model.json rects)")
    ap.add_argument("--only", help="comma-separated part ids to check (renders a crop around them)")
    ap.add_argument("--quick", action="store_true", help="a small pose subset: rest, head +-30, VTS repro, the parts' springs")
    ap.add_argument("--out", help="output name: renders/check_cuts_NAME.*, assets/cuts_check_NAME.png, renders/cuts_NAME/ "
                    "(default: quick with --only or --quick, else none; '' = the full run's names)")
    ap.add_argument("--log", help="default renders/check_cuts[_NAME].log")
    ap.add_argument("--png", help="contact sheet path, default assets/cuts_check[_NAME].png")
    ap.add_argument("--json", help="default renders/check_cuts[_NAME].json")
    args = ap.parse_args()
    out = "quick" if args.out is None and (args.only or args.quick) else args.out
    sfx = f"_{out}" if out else ""
    args.log = args.log or str(ROOT / "renders" / f"check_cuts{sfx}.log")
    args.png = args.png or str(ROOT / "assets" / f"cuts_check{sfx}.png")
    args.json = args.json or str(ROOT / "renders" / f"check_cuts{sfx}.json")
    OUT = ROOT / "renders" / f"cuts{sfx}"  # marker textures: per output name, so a quick run can't touch the full run's
    holder = lock_run(args.log)  # before anything is written
    if holder:
        print(f"check_cuts: another run holds {args.log}.lock:\n{holder}\nWait for it, or use another --out name.", file=sys.stderr)
        return 2
    log = open(args.log, "w", buffering=1)

    def say(msg):
        log.write(msg + "\n")
        print(msg, flush=True)

    t0 = time.time()
    model = json.loads((ROOT / "assets" / "model.json").read_text())
    global SCALE, BAND, RING, DEEP, MIN_RUN, QUICK_MARGIN
    l, r = model["anchors"]["eye_l_rect"], model["anchors"]["eye_r_rect"]
    k = round((max(l["x"] + l["w"], r["x"] + r["w"]) - min(l["x"], r["x"])) / EYE_SPAN_REF, 4)  # vs the tuning canvas
    SCALE, BAND, RING, DEEP, QUICK_MARGIN = SCALE / k, BAND * k, RING * k, (DEEP[0] * k, DEEP[1] * k), QUICK_MARGIN * k
    MIN_RUN = 3 / SCALE
    say(f"Model scale {k:.4f} (eye pair span vs {EYE_SPAN_REF}): {SCALE:.4g} px/unit, band {BAND:.3g} units")
    only = set(args.only.split(",")) if args.only else None
    if only and only - {e["id"] for e in model["parts"]}:
        sys.exit(f"--only: no part {sorted(only - {e['id'] for e in model['parts']})} (parts: "
                 f"{', '.join(e['id'] for e in model['parts'])})")
    pdir = Path(args.parts).resolve()  # the sheet's art panels load it through the viewer: a <dir>/parts under the root
    tex = {e["id"]: np.array(Image.open(Path(args.parts) / Path(e["file"]).name).convert("RGBA")) for e in model["parts"]}
    bands = hidden_bands(model, tex)
    ids = [e["id"] for e in model["parts"] if e["id"] in bands]  # codes spread over 20..250, only for parts with a band
    codes = {pid: int(round(20 + 230 * i / max(len(ids) - 1, 1))) for i, pid in enumerate(ids)}
    say(f"Hidden bands (inside alpha >= 230, <= {BAND:.3g} canvas units from the alpha-128 boundary, pixel and nearest "
        f"outside pixel covered >= {COVER} by the parts above at rest):")
    for pid, b in bands.items():
        ux, uy = texel(next(e for e in model["parts"] if e["id"] == pid))
        say(f"  {pid:14s} code {codes[pid]:3d} | cut {int(b['cut'].sum()):6d} texels ({b['cut'].sum() * ux * uy:7.0f} u^2)"
            f" | outline {int(b['outline'].sum()):6d} texels ({b['outline'].sum() * ux * uy:7.0f} u^2)")
    tol = max(2, (min(np.diff(sorted(codes.values()))) - 1) // 2) if len(codes) > 1 else 4  # from all codes, as in a full run
    if only:  # mark only those parts; the others stay flat grey, the codes and tolerance stay those of a full run
        for pid in only - bands.keys():
            say(f"--only {pid}: no hidden band, nothing to check")
        bands = {pid: b for pid, b in bands.items() if pid in only}
        codes = {pid: c for pid, c in codes.items() if pid in bands}
        if not bands:
            return 1
    write_sets(OUT, model, tex, bands, codes)
    say(f"Marker textures -> {OUT.relative_to(ROOT)}/{{id,mark}}/parts")
    poses = POSES
    if args.quick:  # the parts' own spring extremes; springs of parts the model lacks are not in POSES
        own = tuple(f"sway {k} " for k in SPRINGS if only is None or k in only)
        poses = [(label, q) for label, q in POSES if label in QUICK or label.startswith(own)]

    xs = [(e["x"], e["x"] + e["w"]) for e in model["parts"]]
    ys = [(e["y"], e["y"] + e["h"]) for e in model["parts"]]
    m = 200
    vx, vy = min(a for a, _ in xs) - m, min(a for a, _ in ys) - m
    vw, vh = max(b for _, b in xs) + m - vx, max(b for _, b in ys) + m - vy
    view = f"{vx:.0f},{vy:.0f},{vw:.0f},{vh:.0f}"
    size = (round(vw * SCALE), round(vh * SCALE))
    if only:
        view, size, vx, vy = crop_view(model, only, view, size)
    say(f"{'Crop around ' + ','.join(sorted(only)) if only else 'View'} {view} at {SCALE:.4g} px/unit -> {size[0]}x{size[1]}; "
        f"{len(poses)} poses{' (quick)' if args.quick else ''}; runs < {MIN_RUN:.1f} canvas units "
        f"({MIN_RUN * SCALE:.0f} render px) ignored")

    rows, holes = [], {}
    srv = serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=FLAGS)
            for i, (label, params) in enumerate(poses, 1):
                t = time.time()
                img = np.array(render(browser, base, {**params, "tex": f"{OUT.relative_to(ROOT)}/id", "bg": MAGENTA}, view, size))
                found, holes[label] = measure(img, codes, tol)
                for (pid, kind), comps in found.items():
                    opn = [c for c in comps if c[3] >= MIN_OPEN]
                    big = max(opn or comps, key=lambda c: c[0])
                    x0, y0, x1, y1 = big[2]
                    rows.append({"part": pid, "kind": kind, "pose": label, "params": params,
                                 "area": sum(c[0] for c in comps) / SCALE ** 2, "run": max(c[1] for c in comps) / SCALE,
                                 "open": sum(c[0] for c in opn) / SCALE ** 2, "open_run": max([c[1] for c in opn], default=0) / SCALE,
                                 "bbox": [vx + x0 / SCALE, vy + y0 / SCALE, vx + x1 / SCALE, vy + y1 / SCALE]})
                say(f"[{i}/{len(poses)}] {label:40s} holes {holes[label]:6d} px | "
                    + (", ".join(f"{pid}/{kd} {sum(c[0] for c in cs) / SCALE ** 2:.0f}" for (pid, kd), cs in found.items()) or "-")
                    + f"  ({time.time() - t:.1f}s)")
            rows.sort(key=lambda r: (-r["open"], -r["area"]))
            rest_holes = holes["rest"]
            say(f"\nRanked by open exposure, then exposure (exposed = marker px in canvas units^2; run = longest exposed "
                f"component, canvas units; open / open run = the same for components with background next to them, "
                f"i.e. the edge borders empty space, not another part's art; holes = magenta px enclosed by the figure "
                f"in that pose, render px, rest has {rest_holes}{'; counted inside the crop' if only else ''}):")
            say(f"{'#':>3s} {'part':14s} {'kind':7s} {'pose':40s} {'exposed':>8s} {'run':>5s} {'open':>7s} {'o.run':>5s} "
                f"{'holes':>6s}")
            for k, r in enumerate(rows[:args.top], 1):
                say(f"{k:3d} {r['part']:14s} {r['kind']:7s} {r['pose']:40s} {r['area']:8.0f} {r['run']:5.0f} "
                    f"{r['open']:7.0f} {r['open_run']:5.0f} {holes[r['pose']]:6d}")
            say("\nPer part and kind, worst pose:")
            worst = {}
            for r in rows:
                worst.setdefault((r["part"], r["kind"]), r)
            for (pid, kind), r in worst.items():
                n = sum(1 for x in rows if (x["part"], x["kind"]) == (pid, kind))
                say(f"  {pid:14s} {kind:7s} open {r['open']:7.0f} u^2 (run {r['open_run']:4.0f}) exposed {r['area']:7.0f} u^2 "
                    f"(run {r['run']:4.0f}) in {r['pose']} ({n} poses show it)")
            Path(args.json).write_text(json.dumps({"band": BAND, "cover": COVER, "scale": SCALE, "min_run": MIN_RUN,
                                                   "holes": holes, "rows": rows,
                                                   **({"only": sorted(only), "view": view} if only else {}), **({"quick": True} if args.quick else {})}, indent=1) + "\n")
            say(f"wrote {args.json}")

            # contact sheet: the top offenders (at most 3 per part), zoomed on the largest exposed component
            pick, per = [], {}
            for r in rows:
                if r["kind"] == "cut" and r["open"] > 0 and per.get(r["part"], 0) < 3 and len(pick) < args.sheet:
                    pick.append(r)
                    per[r["part"]] = per.get(r["part"], 0) + 1
            cell, shots = 420, []
            for r in pick:
                x0, y0, x1, y1 = r["bbox"]
                s = max(x1 - x0, y1 - y0) * 1.6 + 160
                v = f"{(x0 + x1 - s) / 2:.0f},{(y0 + y1 - s) / 2:.0f},{s:.0f},{s:.0f}"
                q = {**r["params"], "view": v, "bg": MAGENTA}
                art = q if pdir == ROOT / "assets" / "parts" else {**q, "tex": str(pdir.parent.relative_to(ROOT))}
                shots.append((r, render(browser, base, art, None, (cell, cell)),
                              render(browser, base, {**q, "tex": f"{OUT.relative_to(ROOT)}/mark"}, None, (cell, cell))))
            browser.close()
    finally:
        srv.shutdown()
    if shots:
        cols, strip, gap = 2, 40, 8
        rws = -(-len(shots) // cols)
        sheet = Image.new("RGB", (cols * (2 * cell + 3 * gap), rws * (cell + strip + gap) + gap), "white")
        d, f = ImageDraw.Draw(sheet), font(20)
        for i, (r, real, mark) in enumerate(shots):
            x, y = (i % cols) * (2 * cell + 3 * gap) + gap, (i // cols) * (cell + strip + gap) + gap
            d.text((x + 4, y + 2), f"{r['part']} ({r['kind']}) | {r['pose']}", fill=(20, 20, 20), font=f)
            d.text((x + 4, y + 20), f"open {r['open']:.0f} u^2 (run {r['open_run']:.0f} u), exposed {r['area']:.0f} u^2 (left: art, right: marker)",
                   fill=(90, 90, 90), font=font(16))
            sheet.paste(real, (x, y + strip))
            sheet.paste(mark, (x + cell + gap, y + strip))
        sheet.save(args.png)
        say(f"wrote {args.png} ({len(shots)} offenders)")
    say(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    sys.exit(main())
