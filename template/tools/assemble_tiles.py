# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy", "opencv-python-headless"]
# ///
"""Measure where each art tile sits in one shared model canvas. Stores transforms only; no layer is ever resampled to disk.

Run from anywhere:  uv run tools/assemble_tiles.py              (real run)
                    uv run tools/assemble_tiles.py --selftest   (fake tiles cut from the master, known truth)
Reads assets/raw (never writes there): master + head_tile, torso_tile (+ legs_tile), any of .png/.jpg/.jpeg.
Writes assets/tiles.json and assets/assembled_check.png. Full-body art only (bust-up art has no tiles: skip this step).

Canvas units = head-tile pixels: after registration, canvas_scale (canvas px per master px) is set so the head's
mean scale is 1 (canvas_scale = 2 / sqrt(kx_head * ky_head), measured at a provisional scale of 2). Each tile maps to
the canvas by a per-axis scale plus translation, without rotation:
    canvas_x = kx * tile_x + x,   canvas_y = ky * tile_y + y
in PIXEL-EDGE coordinates: pixel (i, j) covers [i, i+1) x [j, j+1), so (x, y) is where the tile's top-left corner
lands. (cv2 matrices use pixel-centre indices; helpers here convert.) The rotation is estimated and reported
(WARNING above 0.3 deg) but never applied. The x/y aspect of each registration is reported too (the legs tile is
drawn wider than the master, which kx != ky models).

Registration: OpenCV SIFT on the non-background pixels (those farther than 12 levels from the tile's border median
colour), Lowe ratio 0.75, cv2.estimateAffinePartial2D (RANSAC; cv2.estimateAffine2D RANSAC when no similarity
gathers 50 inliers, i.e. an anisotropic tile), then a per-axis scale + translation least-squares refit on the
inliers (this is the transform that is stored). Both images are shrunk to the density of the coarser one
before matching (no upsampling); the transform is expressed back in full-resolution pixels.
    torso -> master (direct);  head -> torso, legs -> torso (chained through torso);
    head -> master, legs -> master (direct, only as a sanity check against the chain).
Colour: other tile warped into torso space, per-channel gain+offset least squares with the worst 10% dropped and refit:
    torso_value ~= g * tile_value + o   (0..255 levels, RGB). Stored only, applied nowhere.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).parent))
from check_layers import COMPOSITE, TILES, tile_ref  # noqa: E402  (runs main only under __main__)

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "assets" / "raw"
OUT_JSON = ROOT / "assets" / "tiles.json"
OUT_SHEET = ROOT / "assets" / "assembled_check.png"

PROV_SCALE = 2.0  # provisional canvas px per master px while registering; the final canvas_scale is set from the head
MASTER_SIZE = None  # (w, h) of the master image, set when it is loaded
DENSITY = {"master": 1.0, "head": 3.4, "torso": 1.7, "legs": 1.7}  # nominal pixels per master pixel (sanity + working scale)
BG_TOL = 12  # levels from the border median colour that still count as background
RATIO = 0.75
RANSAC_THR = 3.0  # px, at the working density, for RANSAC and the inlier set
MIN_INLIERS = 50
ROT_WARN_DEG = 0.3
GRAY = (224, 224, 224)
CROP_MASTER = 300  # zoom crop side in master px (x canvas_scale = canvas units)
DISPLAY = 600  # zoom crops are shown at this fixed size on the sheet


# ---------------------------------------------------------------- geometry
class Tf:
    """dst = (kx * src_x + x, ky * src_y + y), pixel-edge coordinates, no rotation."""

    def __init__(self, kx, ky, x, y):
        self.kx, self.ky, self.x, self.y = float(kx), float(ky), float(x), float(y)

    @property
    def k(self):
        return np.array([self.kx, self.ky])

    def apply(self, pts):
        return np.asarray(pts, float) * self.k + (self.x, self.y)

    def then(self, other):  # self first, then other
        return Tf(other.kx * self.kx, other.ky * self.ky, other.kx * self.x + other.x, other.ky * self.y + other.y)

    def scaled(self, s):
        return Tf(self.kx * s, self.ky * s, self.x * s, self.y * s)


def warp_area(arr, tf, out_w, out_h):
    """Warp float32 HxWxC (<=4 channels) by tf (edge coords) into an out_w x out_h image.
    Resize first (INTER_AREA when shrinking), then the sub-pixel translate, so the shrink is alias-free."""
    h, w = arr.shape[:2]
    rw, rh = max(1, round(w * tf.kx)), max(1, round(h * tf.ky))
    r = cv2.resize(arr, (rw, rh), interpolation=cv2.INTER_AREA if max(tf.kx, tf.ky) < 1 else cv2.INTER_LINEAR)
    sx, sy = tf.kx / (rw / w), tf.ky / (rh / h)  # residual scale from rounding rw, rh (~1)
    m = np.array([[sx, 0, tf.x + 0.5 * sx - 0.5], [0, sy, tf.y + 0.5 * sy - 0.5]])  # edge -> pixel-index matrix
    return cv2.warpAffine(r, m, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


# ---------------------------------------------------------------- registration
def foreground_mask(img):
    """True where a pixel is farther than BG_TOL from the border median colour; specks under 100 px are dropped
    and enclosed holes (pale shadows inside the figure) are filled."""
    b = 8
    ring = np.concatenate([img[:b].reshape(-1, 3), img[-b:].reshape(-1, 3), img[:, :b].reshape(-1, 3), img[:, -b:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    fg = (np.abs(img.astype(np.int16) - bg).max(axis=2) > BG_TOL).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    lab, n = ndi.label(fg)
    if n == 0:
        return fg.astype(bool)
    sizes = ndi.sum(fg, lab, np.arange(1, n + 1))
    keep = np.isin(lab, 1 + np.nonzero(sizes >= 100)[0])
    return ndi.binary_fill_holes(keep)  # pale shadows inside the figure (white skirt) are near the background colour


_sift = cv2.SIFT_create(contrastThreshold=0.01, edgeThreshold=20)  # flat anime art: few, edge-like features
_feat_cache = {}


def features(name, img, scale):
    """SIFT on the foreground of img shrunk by `scale`. Returns keypoints in full-resolution pixel-edge coordinates."""
    key = (name, round(scale, 4), img.shape, id(img))
    if key in _feat_cache:
        return _feat_cache[key]
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    mask = foreground_mask(img).astype(np.uint8) * 255
    if scale != 1.0:
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST)
    sx, sy = gray.shape[1] / w, gray.shape[0] / h  # exact per-axis scale after rounding the size
    kps, desc = _sift.detectAndCompute(gray, mask)
    pts = np.array([(k.pt[0] + 0.5) / sx for k in kps]), np.array([(k.pt[1] + 0.5) / sy for k in kps])
    out = (np.stack(pts, 1) if len(kps) else np.zeros((0, 2)), desc)
    _feat_cache[key] = out
    return out


class Reg:
    """Result of one registration src -> dst (pixel-edge coords of the originals). res_dst: inlier residual vectors, dst px."""

    def __init__(self, tf, rot_deg, aspect, inliers, n_matches, res_dst):
        self.tf, self.rot_deg, self.aspect = tf, rot_deg, aspect
        self.inliers, self.n_matches, self.res_dst = inliers, n_matches, res_dst


def fit_axis_scale_translation(src, dst):
    """Least squares dst = k * src + t with a separate scale per axis."""
    sm, dm = src.mean(0), dst.mean(0)
    sc, dc = src - sm, dst - dm
    k = (sc * dc).sum(0) / (sc * sc).sum(0)
    return Tf(k[0], k[1], *(dm - k * sm))


def fit_rot_aspect(src, dst):
    """Diagnostics from the least-squares full affine src -> dst: rotation (deg) and x-scale / y-scale.
    For A = R(theta) diag(kx, ky): atan2(A10 - A01, A00 + A11) = theta; column norms are kx and ky."""
    b = np.linalg.lstsq(np.c_[src, np.ones(len(src))], dst, rcond=None)[0]
    a = b[:2].T
    rot = np.degrees(np.arctan2(a[1, 0] - a[0, 1], a[0, 0] + a[1, 1]))
    return float(rot), float(np.hypot(a[0, 0], a[1, 0]) / np.hypot(a[0, 1], a[1, 1]))


def register(src_name, src_img, dst_name, dst_img):
    """Register src onto dst. Both are shrunk to the density of the coarser one before SIFT."""
    d = min(DENSITY[src_name], DENSITY[dst_name])
    ss, sd = d / DENSITY[src_name], d / DENSITY[dst_name]
    pa, da = features(src_name, src_img, ss)
    pb, db = features(dst_name, dst_img, sd)
    knn = cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db, k=2)
    good = [m for m, n in (p for p in knn if len(p) == 2) if m.distance < RATIO * n.distance]
    if len(good) < 3:
        raise RuntimeError(f"{src_name}->{dst_name}: only {len(good)} matches")
    src = pa[[m.queryIdx for m in good]]
    dst = pb[[m.trainIdx for m in good]]
    thr = RANSAC_THR / sd  # in dst full-res px
    ransac = dict(method=cv2.RANSAC, ransacReprojThreshold=thr, maxIters=20000, confidence=0.9999, refineIters=20)
    _, inl = cv2.estimateAffinePartial2D(src, dst, **ransac)
    inl = inl.ravel().astype(bool) if inl is not None else np.zeros(len(src), bool)
    if inl.sum() < MIN_INLIERS:  # no similarity gathers a consensus (anisotropic tile): select inliers with a full affine
        _, inl = cv2.estimateAffine2D(src, dst, **ransac)
        inl = inl.ravel().astype(bool) if inl is not None else np.zeros(len(src), bool)
    if inl.sum() < MIN_INLIERS:
        raise RuntimeError(f"{src_name}->{dst_name}: only {inl.sum()} inliers (< {MIN_INLIERS}) from {len(good)} matches")
    for _ in range(3):  # per-axis refit on the inliers, then re-select against it
        tf = fit_axis_scale_translation(src[inl], dst[inl])
        inl = np.linalg.norm(tf.apply(src) - dst, axis=1) < thr
        if inl.sum() < MIN_INLIERS:
            raise RuntimeError(f"{src_name}->{dst_name}: only {inl.sum()} inliers (< {MIN_INLIERS}) after the refit")
    tf = fit_axis_scale_translation(src[inl], dst[inl])
    expect = DENSITY[dst_name] / DENSITY[src_name]
    for axis, k in (("x", tf.kx), ("y", tf.ky)):
        if not 0.8 * expect < k < 1.25 * expect:
            raise RuntimeError(f"{src_name}->{dst_name}: {axis}-scale {k:.4f} is far from the nominal {expect:.4f}")
    rot, aspect = fit_rot_aspect(src[inl], dst[inl])
    return Reg(tf, rot, aspect, int(inl.sum()), len(good), tf.apply(src[inl]) - dst[inl])


def residual_stats(res_dst, dst_to_canvas):
    """Median and p95 of the inlier residual length in canvas units (dst px -> canvas by the dst's own transform)."""
    r = np.linalg.norm(res_dst * dst_to_canvas.k, axis=1)
    return float(np.median(r)), float(np.percentile(r, 95))


def print_reg(label, reg, dst_to_canvas):
    med, p95 = residual_stats(reg.res_dst, dst_to_canvas)
    print(f"  {label:<22} matches {reg.n_matches:5d}  inliers {reg.inliers:5d}  kx {reg.tf.kx:.5f}  ky {reg.tf.ky:.5f}  "
          f"rot {reg.rot_deg:+.3f} deg  aspect x/y {reg.aspect:.4f}  residual median {med:.3f}  p95 {p95:.3f}")
    if abs(reg.aspect - 1) > 0.01:
        print(f"    info: {label}: the tile is {abs(reg.aspect - 1) * 100:.1f}% {'narrower' if reg.aspect > 1 else 'wider'} "
              "than its target's proportions (modelled by the per-axis scale)")


# ---------------------------------------------------------------- colour
def fit_color(tile_img, torso_img, tf_to_torso):
    """Per-channel (gain, offset) so that gain * tile + offset ~= torso over the overlap; worst 10% dropped, refit."""
    th, tw = torso_img.shape[:2]
    h, w = tile_img.shape[:2]
    fg = foreground_mask(tile_img).astype(np.float32)
    stack = np.dstack([tile_img.astype(np.float32), fg])
    warped = warp_area(stack, tf_to_torso, tw, th)
    valid = (warped[..., 3] > 0.99) & foreground_mask(torso_img)
    valid = cv2.erode(valid.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    n = int(valid.sum())
    if n < 1000:
        raise RuntimeError(f"colour fit: only {n} overlapping foreground pixels")
    idx = np.random.default_rng(0).choice(n, min(n, 400_000), replace=False)
    x = warped[..., :3][valid][idx].astype(np.float64)
    y = torso_img[valid][idx].astype(np.float64)
    out = []
    for c in range(3):
        a = np.stack([x[:, c], np.ones(len(idx))], 1)
        sol = np.linalg.lstsq(a, y[:, c], rcond=None)[0]
        r = np.abs(a @ sol - y[:, c])
        keep = r <= np.quantile(r, 0.9)
        sol = np.linalg.lstsq(a[keep], y[keep, c], rcond=None)[0]
        out.append([float(sol[0]), float(sol[1])])
    return out


# ---------------------------------------------------------------- solve
def solve(imgs, verbose=True):
    """imgs: master/head/torso/legs RGB uint8. Registers at a provisional canvas scale, then rescales so the head's mean
    scale is 1. Returns ({tile: dict(tf=tile -> canvas, rot_deg, via, reg, res_tf, dis, color)}, canvas_scale)."""
    say = print if verbose else (lambda *a: None)
    out = {}
    say(f"registrations (residuals in canvas units at the provisional scale {PROV_SCALE:g}):")
    master_tf = Tf(PROV_SCALE, PROV_SCALE, 0, 0)  # master px -> provisional canvas
    r_tm = register("torso", imgs["torso"], "master", imgs["master"])
    if verbose:
        print_reg("torso -> master", r_tm, master_tf)
    torso_tf = r_tm.tf.then(master_tf)  # torso px -> provisional canvas
    out["torso"] = dict(tf=torso_tf, rot_deg=r_tm.rot_deg, via="master", reg=r_tm, res_tf=master_tf,
                        color=[[1.0, 0.0]] * 3, dis=None)
    for name in [n for n in ("head", "legs") if n in imgs]:
        r_t = register(name, imgs[name], "torso", imgs["torso"])
        r_m = register(name, imgs[name], "master", imgs["master"])
        if verbose:
            print_reg(f"{name} -> torso", r_t, torso_tf)
            print_reg(f"{name} -> master (direct)", r_m, master_tf)
        chained = r_t.tf.then(torso_tf)
        direct = r_m.tf.then(master_tf)
        h, w = imgs[name].shape[:2]
        pts = np.array([(0, 0), (w, 0), (0, h), (w, h), (w / 2, h / 2)], float)
        dis = np.linalg.norm(chained.apply(pts) - direct.apply(pts), axis=1)
        say("    chained vs direct disagreement at TL/TR/BL/BR/centre: "
            + " / ".join(f"{v:.3f}" for v in dis) + f" canvas units (max {dis.max():.3f})")
        out[name] = dict(tf=chained, rot_deg=r_t.rot_deg + r_tm.rot_deg, via="torso", reg=r_t, res_tf=torso_tf, dis=dis,
                         color=fit_color(imgs[name], imgs["torso"], r_t.tf))
    prov = {n: residual_stats(t["reg"].res_dst, t["res_tf"]) for n, t in out.items()}
    head = out["head"]["tf"]
    canvas_scale = PROV_SCALE / float(np.sqrt(head.kx * head.ky))  # canvas px per master px; head scale becomes 1
    s = canvas_scale / PROV_SCALE
    for t in out.values():
        t["tf"], t["res_tf"] = t["tf"].scaled(s), t["res_tf"].scaled(s)
        if t["dis"] is not None:
            t["dis"] = t["dis"] * s
    say(f"\ncanvas_scale {canvas_scale:.4f} (canvas px per master px) = canvas {canvas_size(canvas_scale)[0]}x"
        f"{canvas_size(canvas_scale)[1]}, head tile px = canvas units; all following numbers are in those units")
    for name in [n for n in ("head", "legs") if n in out]:
        t = out[name]
        med, p95 = residual_stats(t["reg"].res_dst, t["res_tf"])
        say(f"  {name} -> torso residual median/p95: {prov[name][0]:.3f}/{prov[name][1]:.3f} (scale {PROV_SCALE:g}) = "
            f"{med:.3f}/{p95:.3f} (head-px canvas); chained vs direct max {t['dis'].max():.3f} (head-px canvas)")
    for name, t in out.items():
        if abs(t["rot_deg"]) > ROT_WARN_DEG:
            print(f"WARNING: {name} rotation {t['rot_deg']:+.3f} deg exceeds {ROT_WARN_DEG} deg (reported, not applied)")
    return out, canvas_scale


def canvas_size(canvas_scale):
    return round(MASTER_SIZE[0] * canvas_scale), round(MASTER_SIZE[1] * canvas_scale)


def rnd(o):
    if isinstance(o, float):
        return round(o, 4)
    if isinstance(o, dict):
        return {k: rnd(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [rnd(v) for v in o]
    return o


def tiles_json(solved, canvas_scale, imgs):
    tiles = {}
    for name in [n for n in ("head", "torso", "legs") if n in solved]:
        t = solved[name]
        med, p95 = residual_stats(t["reg"].res_dst, t["res_tf"])
        tiles[name] = {"file": tile_ref(RAW, name).name, "size": [imgs[name].shape[1], imgs[name].shape[0]],
                       "kx": t["tf"].kx, "ky": t["tf"].ky, "x": t["tf"].x, "y": t["tf"].y, "rot_deg": t["rot_deg"],
                       "via": t["via"], "inliers": t["reg"].inliers, "res_med": med, "res_p95": p95,
                       "direct_disagreement_max": None if t["dis"] is None else float(t["dis"].max()), "color": t["color"]}
    w, h = canvas_size(canvas_scale)
    return rnd({"canvas_scale": canvas_scale, "canvas": {"w": w, "h": h}, "tiles": tiles})


# ---------------------------------------------------------------- check sheet
TILE_OF = {n: t for t, names in TILES.items() for n in names}


def load_rgb(tile):
    """A tile's image (or the master's, tile "master") as RGB uint8; sets MASTER_SIZE from the master."""
    global MASTER_SIZE
    img = np.array(Image.open(tile_ref(RAW, tile)).convert("RGB"))
    if tile == "master":
        MASTER_SIZE = img.shape[1::-1]
    return img


def load_layers():
    return {name: np.array(Image.open(RAW / f"{name}.png").convert("RGBA")) for name in COMPOSITE
            if (RAW / f"{name}.png").exists()}


def premultiplied(rgba):
    a = rgba[..., 3:4].astype(np.float32) / 255
    return np.concatenate([rgba[..., :3].astype(np.float32) * a, rgba[..., 3:4].astype(np.float32)], axis=2)


def render(layers, tfs, box, scale):
    """Composite all layers over GRAY for canvas box (x0, y0, x1, y1), at `scale` output px per canvas unit."""
    x0, y0, x1, y1 = box
    ow, oh = round((x1 - x0) * scale), round((y1 - y0) * scale)
    out = np.empty((oh, ow, 3), np.float32)
    out[:] = GRAY
    for name in (n for n in COMPOSITE if n in layers):
        tf = tfs[TILE_OF[name]].then(Tf(1, 1, -x0, -y0)).scaled(scale)
        w = warp_area(premultiplied(layers[name]), tf, ow, oh)
        out = w[..., :3] + (1 - w[..., 3:4] / 255) * out
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def render_master(master, canvas_scale, box, scale):
    """The master over the same canvas box and scale."""
    x0, y0, x1, y1 = box
    ow, oh = round((x1 - x0) * scale), round((y1 - y0) * scale)
    tf = Tf(canvas_scale, canvas_scale, 0, 0).then(Tf(1, 1, -x0, -y0)).scaled(scale)
    return np.clip(warp_area(master.astype(np.float32), tf, ow, oh) + 0.5, 0, 255).astype(np.uint8)


def layer_boxes(layers, tfs):
    """Alpha bbox (alpha > 16) of every layer in canvas units: name -> (x0, y0, x1, y1)."""
    boxes = {}
    for name, arr in layers.items():
        ys, xs = np.nonzero(arr[..., 3] > 16)
        tf = tfs[TILE_OF[name]]
        (x0, y0), (x1, y1) = tf.apply([(xs.min(), ys.min())]).ravel(), tf.apply([(xs.max() + 1, ys.max() + 1)]).ravel()
        boxes[name] = (x0, y0, x1, y1)
    return boxes


def bottom_x(layers, tfs, name, rows=12):
    """Canvas x of the lowest opaque pixels of a layer (mean over its last `rows` rows)."""
    a = layers[name][..., 3] > 16
    ys = np.nonzero(a.any(1))[0]
    xs = np.nonzero(a[ys.max() - rows + 1: ys.max() + 1].any(0))[0]
    return float(tfs[TILE_OF[name]].apply([(xs.mean(), 0)])[0, 0])


def leg_landmarks(layers, tfs, boxes):
    """Stocking top and a knee on the legs layer, in canvas units: (stocking_top_y, knee_y, left_knee_cx).
    Stocking top = first row at or below the skirt hem where most opaque legs pixels are dark; knee = 45% of the way from
    there to the bottom of the legs layer (shoes); knee x = centre of the leftmost leg at that row."""
    tf, a = tfs["legs"], layers["legs"]
    opaque = a[..., 3] > 16
    dark = opaque & (a[..., :3] @ np.array([0.299, 0.587, 0.114]) < 100)
    r0 = max(0, int((boxes["skirt"][3] - tf.y) / tf.ky))
    frac = dark.sum(1) / np.maximum(opaque.sum(1), 1)
    rows = np.nonzero((frac > 0.5) & (np.arange(len(frac)) >= r0))[0]
    top = int(rows[0]) if len(rows) else r0
    bottom = int(np.nonzero(opaque.any(1))[0].max())
    knee = int(top + 0.45 * (bottom - top))
    lab, n = ndi.label(opaque[knee - 3: knee + 4].any(0))
    xs = np.nonzero(lab == 1)[0]  # leftmost run
    return float(tf.y + tf.ky * top), float(tf.y + tf.ky * knee), float(tf.x + tf.kx * xs.mean())


def crop_boxes(layers, tfs, canvas_scale):
    """Canvas boxes (x0, y0, x1, y1) of the zoom crops, derived from the transformed alpha bboxes.
    a-c are CROP_MASTER master px square; d is as large as needed to hold the stocking top and the knee."""
    b = layer_boxes(layers, tfs)
    csz = CROP_MASTER * canvas_scale
    face_cx = (b["face"][0] + b["face"][2]) / 2
    hair_bot = max(b["hair_side"][3], b["hair_front"][3])
    cen = {  # label: (centre x, centre y, side); b-d only with their (optional) layers
        "a: chin / neck / collar / hair tips": (face_cx, (b["face"][3] + min(hair_bot, b["face"][3] + csz / 2)) / 2, csz)}
    if "monocle" in b:
        cen["b: monocle chain end near collar"] = (bottom_x(layers, tfs, "monocle"), b["monocle"][3] - csz / 4, csz)
    if "arms" in b and "skirt" in b:
        cen["c: skirt hem and a hand"] = (bottom_x(layers, tfs, "arms"), (b["skirt"][3] + b["arms"][3]) / 2, csz)
    if "legs" in b and "skirt" in b:
        stock_y, knee_y, knee_x = leg_landmarks(layers, tfs, b)
        side_d = max(csz, (knee_y - stock_y) / 0.77)
        cen["d: stocking top and knee"] = (knee_x, stock_y - 0.08 * side_d + side_d / 2, side_d)
    w, h = canvas_size(canvas_scale)
    out = {}
    for label, (cx, cy, side) in cen.items():
        x0, y0 = min(max(cx - side / 2, 0), w - side), min(max(cy - side / 2, 0), h - side)
        out[label] = (x0, y0, x0 + side, y0 + side)
    return out


def make_sheet(imgs, solved, canvas_scale, path):
    tfs = {n: solved[n]["tf"] for n in solved}
    layers = load_layers()
    for name, arr in layers.items():
        want = imgs[TILE_OF[name]].shape[:2]
        if arr.shape[:2] != want:
            raise RuntimeError(f"layer {name}.png is {arr.shape[1]}x{arr.shape[0]}, its tile is {want[1]}x{want[0]}")
    master = imgs["master"]
    full = (0, 0, MASTER_SIZE[0] * canvas_scale, MASTER_SIZE[1] * canvas_scale)
    asm = render(layers, tfs, full, 1 / canvas_scale)  # master scale
    diff = np.clip(np.abs(asm.astype(np.float32) - master.astype(np.float32)) * 3, 0, 255).astype(np.uint8)
    boxes = crop_boxes(layers, tfs, canvas_scale)
    for label, bx in boxes.items():
        side = bx[2] - bx[0]
        print(f"  crop {label}: canvas box ({bx[0]:.0f}, {bx[1]:.0f}, {bx[2]:.0f}, {bx[3]:.0f}), "
              f"{side / canvas_scale:.0f} master px square")

    try:
        font = ImageFont.load_default(size=16)
    except TypeError:
        font = ImageFont.load_default()
    PW = 700
    PH = round(PW * MASTER_SIZE[1] / MASTER_SIZE[0])
    gap, margin, lab_h = 16, 16, 24
    top_w = 3 * PW + 2 * gap
    bot_w = 2 * len(boxes) * DISPLAY + (2 * len(boxes) - 1) * gap
    W = 2 * margin + max(top_w, bot_w)
    H = margin + lab_h + PH + gap + lab_h + DISPLAY + margin
    sheet = Image.new("RGB", (W, H), (40, 40, 40))
    d = ImageDraw.Draw(sheet)
    x = (W - top_w) // 2
    for im, lab in ((master, "master"), (asm, f"assembled layers (canvas / {canvas_scale:.3f})"),
                    (diff, "|assembled - master| x3")):
        d.text((x, margin), lab, fill=(255, 255, 255), font=font)
        sheet.paste(Image.fromarray(im).resize((PW, PH), Image.LANCZOS), (x, margin + lab_h))
        x += PW + gap
    x = (W - bot_w) // 2
    y = margin + lab_h + PH + gap
    for label, bx in boxes.items():
        scale = DISPLAY / (bx[2] - bx[0])
        a = render(layers, tfs, bx, scale)
        m = render_master(master, canvas_scale, bx, scale)
        for im, lab in ((a, f"{label} - assembled"), (m, "master")):
            d.text((x, y), lab, fill=(255, 255, 255), font=font)
            sheet.paste(Image.fromarray(im), (x, y + lab_h))
            x += DISPLAY + gap
    sheet.save(path)


# ---------------------------------------------------------------- self-test
# master-px top-left corners (sub-pixel) of the fake tiles
SELFTEST_ORIGINS = {"head": (420.3, 150.6), "torso": (150.7, 513.2), "legs": (300.4, 1050.8)}
SELFTEST_HEAD_SCALE = 3.37  # fake head px per master px: the true canvas_scale (head px = canvas units)


def fake_tile(master, sx, sy, origin, size):
    """Crop master from `origin` (master px, sub-pixel, edge coords), resize by (sx, sy) through one cubic warpAffine.
    Returns the tile and its true tile -> canvas transform (canvas = head px, i.e. SELFTEST_HEAD_SCALE per master px)."""
    m = np.array([[sx, 0, -sx * origin[0] + 0.5 * sx - 0.5], [0, sy, -sy * origin[1] + 0.5 * sy - 0.5]])
    img = cv2.warpAffine(master, m, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return img, Tf(1 / sx, 1 / sy, *origin).scaled(SELFTEST_HEAD_SCALE)


def selftest():
    master = load_rgb("master")
    head, t_head = fake_tile(master, 3.37, 3.37, SELFTEST_ORIGINS["head"], (2048, 2048))
    torso, t_torso = fake_tile(master, 1.71, 1.71, SELFTEST_ORIGINS["torso"], (2048, 2048))
    legs, t_legs = fake_tile(master, 1.69 * 1.08, 1.69, SELFTEST_ORIGINS["legs"], (1512, 2688))  # x-scale = 1.08 * y-scale
    imgs = {"master": master, "head": head, "torso": torso, "legs": legs}
    print("self-test: fake tiles cut from master.jpeg (scales 3.37 / 1.71 / 1.69 with legs x = 1.08 * y, sub-pixel offsets)")
    solved, canvas_scale = solve(imgs)
    print(f"recovered canvas_scale {canvas_scale:.4f} (truth {SELFTEST_HEAD_SCALE})")
    ok = True
    for name, truth in (("head", t_head), ("torso", t_torso), ("legs", t_legs)):
        w, h = imgs[name].shape[1], imgs[name].shape[0]
        pts = np.array([(0, 0), (w, 0), (0, h), (w, h)], float)
        tf = solved[name]["tf"]
        err = np.linalg.norm(tf.apply(pts) - truth.apply(pts), axis=1).max()
        rot = solved[name]["rot_deg"]
        good = err < 0.5 and abs(rot) < 0.1
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: max corner error {err:.4f} canvas units (< 0.5), rot {rot:+.4f} deg (< 0.1), "
              f"kx {tf.kx:.5f} vs {truth.kx:.5f}, ky {tf.ky:.5f} vs {truth.ky:.5f}")
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


# ---------------------------------------------------------------- real run
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--selftest", action="store_true", help="register fake tiles cut from master.jpeg and check against truth")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(selftest())
    missing = [n for n in ("master", "head", "torso") if tile_ref(RAW, n) is None]
    if missing:
        sys.exit(f"assets/raw has no {', '.join(missing)} image (.png/.jpg/.jpeg; tiles are <tile>_tile.*)")
    imgs = {t: load_rgb(t) for t in ("master", *TILES) if tile_ref(RAW, t)}
    solved, canvas_scale = solve(imgs)
    data = tiles_json(solved, canvas_scale, imgs)
    OUT_JSON.write_text(json.dumps(data, indent=1) + "\n")
    print("\ntiles (canvas = head-tile px):")
    for name in data["tiles"]:
        t = data["tiles"][name]
        print(f"  {name:<6} via {t['via']:<6} kx {t['kx']:.4f}  ky {t['ky']:.4f}  x {t['x']:.2f}  y {t['y']:.2f}  "
              f"rot {t['rot_deg']:+.3f} deg  inliers {t['inliers']}  res med/p95 {t['res_med']:.3f}/{t['res_p95']:.3f}  "
              f"direct disagreement max {t['direct_disagreement_max']}  color {t['color']}")
    print(f"\nwrote {OUT_JSON}\nrendering check sheet ...")
    make_sheet(imgs, solved, canvas_scale, OUT_SHEET)
    print(f"wrote {OUT_SHEET}")


if __name__ == "__main__":
    main()
