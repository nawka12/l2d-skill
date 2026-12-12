# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""Turn assets/raw/*.png (+ master.png / .jpg) into cropped parts, model.json and preview.png.

Run from anywhere:  uv run tools/process_assets.py
Never writes to assets/raw/. Everything in assets/parts, model.json, preview.png is regenerated.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parent.parent
RAW, PARTS = ROOT / "assets/raw", ROOT / "assets/parts"
PAD, MIN_SPECK, ALPHA_FLOOR, STROKE_ALPHA = 8, 30, 10, 128
BASE_ALPHA, GLARE_KEEP = 36, 0.6  # glasses lens fill (measured mode) and glare strength
EIGHT = np.ones((3, 3), int)
ORDER = ("hair_back body neck face cheek nose eye_white_r eye_white_l iris_r iris_l lash_lower_r lash_lower_l crease_r crease_l "
         "lash_upper_r lash_upper_l eye_closed_r eye_closed_l "
         "mouth_closed mouth_open eyebrow_r eyebrow_l glasses hair_front hair_side_r hair_side_l").split()
LID_PARTS = ("lash_lower", "crease", "lash_upper")
# neck: px of alpha fade at its bottom (overlapping the body), profile sample step, extra columns on each side
NECK_FEATHER, NECK_DX, NECK_MARGIN = 20, 4, 8
NOSE_MED, NOSE_DIFF, NOSE_FULL = 61, 12, 40  # median window for the skin estimate; diff threshold; diff at alpha 1
LID_ALPHA = 40  # components of eyelids_open are found at alpha > this; fringe pixels follow their nearest component
# Cheek blush (generated, no art): two soft ellipses centred at face centre +- BLUSH_DX x half the eye distance,
# BLUSH_DY px below the eye whites, radii BLUSH_RX x half the eye distance / BLUSH_RY px; solid out to BLUSH_CORE of the
# radius, peak alpha BLUSH_ALPHA; colour = the cheek skin's median colour x BLUSH_TINT (warm pink).
BLUSH_DX, BLUSH_DY, BLUSH_RX, BLUSH_RY, BLUSH_CORE = 1.11, 50, 0.52, 30, 0.2
BLUSH_ALPHA, BLUSH_TINT = 0.45, (0.95, 0.53, 0.66)
SPLIT = {"eye_whites": "eye_white", "irises": "iris", "eyelids_open": "lid", "eyes_closed": "eye_closed",
         "eyebrows": "eyebrow", "hair_side": "hair_side"}
WHOLE = "hair_back body face mouth_closed mouth_open hair_front glasses".split()


def master_path():
    """The master image as downloaded: master.png, .jpg or .jpeg."""
    return next(p for p in (RAW / f"master.{e}" for e in ("png", "jpg", "jpeg")) if p.exists())


def load(name):
    return np.array(Image.open(RAW / f"{name}.png").convert("RGBA"))


def clean(name, img):
    """alpha < 10 -> 0, then drop tiny faint specks (small but opaque strokes such as lashes are kept)."""
    a = img[..., 3]
    low = (a > 0) & (a < ALPHA_FLOOR)
    a[low] = 0
    lab, n = ndi.label(a > 0, EIGHT)
    idx = np.arange(1, n + 1)
    size = np.bincount(lab.ravel(), minlength=n + 1)[1:]
    peak = np.asarray(ndi.maximum(a, lab, idx)) if n else np.zeros(0)
    small = size < MIN_SPECK
    drop = small & (peak < STROKE_ALPHA)
    a[np.isin(lab, idx[drop])] = 0
    print(f"  {name:13s} low-alpha px zeroed {low.sum():5d} | specks removed {drop.sum():3d} "
          f"({size[drop].sum()} px) | small strokes kept {(small & ~drop).sum()}")
    return img


def unhaze_glasses(img):
    """Lens fill is a flat alpha ~BASE_ALPHA over light pixels: subtract it, soften what is left (glare).
    Dark frames and the opaque nose bridge (alpha 255) are not touched."""
    a = img[..., 3]
    light = (img[..., :3].mean(2) >= 170) & (a > 0) & (a < 200)
    rest = np.maximum(a.astype(np.float32) - BASE_ALPHA, 0) * GLARE_KEEP
    rest[rest < ALPHA_FLOOR] = 0
    a[light] = rest[light].astype(np.uint8)
    print(f"  glasses lens haze: {light.sum()} light px, base {BASE_ALPHA} removed, glare kept x{GLARE_KEEP}")
    return img


def split_neck(body):
    """Cut the neck (skin, side outlines, shadow) out of the body art: per column, from the top of the body layer
    down to the first shirt pixel (bright, neutral: R-B < 20), capped at the line where the collar meets the neck
    sides. The neck keeps a NECK_FEATHER px alpha fade above the cut; the body loses the neck above that fade.
    Returns (neck, body, profile) where profile holds per-column top and fade-start y for the rig."""
    a = body[..., 3]
    top = bbox(a > 0)[2]
    cols = np.where(a[top + 40] > 0)[0]  # just below the neck's top edge only the neck is drawn
    x0, x1 = int(cols.min()), int(cols.max())
    rgb = body[..., :3].astype(int)
    shirt = (a > 200) & (rgb[..., 0] - rgb[..., 2] < 20)
    xs = np.arange(x0, x1 + 1)
    tops = np.array([np.where(a[:, x] > 0)[0][0] for x in xs])
    cut = np.array([t + 15 + np.argmax(shirt[t + 15:, x]) for t, x in zip(tops, xs)])
    cap = int(round((cut[8] + cut[-9]) / 2))  # where the collar meets the neck's side outlines
    cut = np.minimum(cut, cap)
    cut = np.maximum(cut, cap - 2 * NECK_FEATHER)  # outline columns that touch the collar early: keep the fade
    # the side outlines lean out a few px below that row: widen, reusing the edge columns' profile
    m = NECK_MARGIN
    x0, x1, xs = x0 - m, x1 + m, np.arange(x0 - m, x1 + m + 1)
    tops, cut = np.pad(tops, m, mode="edge"), np.pad(cut, m, mode="edge")
    yy = np.arange(a.shape[0])[:, None]
    fade = np.clip((cut[None] - yy) / NECK_FEATHER, 0, 1)  # 1 above the fade zone, 0 at the cut
    neck, body = body.copy(), body.copy()
    neck[..., 3] = 0
    fade[shirt[:, x0:x1 + 1] & (yy > top + 15)] = 0  # collar pixels in the margins stay on the body only
    neck[:, x0:x1 + 1, 3] = (a[:, x0:x1 + 1] * fade).astype(np.uint8)
    body[:, x0:x1 + 1, 3] = np.where(fade < 1, a[:, x0:x1 + 1], 0)
    print(f"Neck: x {x0}-{x1}, top {top}, collar cap y {cap}, cut y {cut.min()}-{cut.max()}, feather {NECK_FEATHER}px")
    sx = np.arange(0, len(xs), NECK_DX)
    profile = {"x0": x0, "dx": NECK_DX, "top": [int(tops[i]) for i in sx],
               "bottom": [int(cut[i] - NECK_FEATHER) for i in sx], "collar_y": cap}
    return neck, body, profile


def split_nose(face, cx, y0, y1, half=80):
    """The nose is painted into the face: find it as the pixels in a window around the center line (between the
    eyes and the mouth) that differ clearly from a median-filtered (skin) version of the face. The nose part gets
    alpha from that difference, with its color unmixed from the skin so it composites back to the original; the
    face gets the skin estimate painted over the mark."""
    xa, xb = int(cx - half), int(cx + half)
    win = face[y0:y1, xa:xb, :3].astype(np.float32)
    skin = ndi.median_filter(win, size=(NOSE_MED, NOSE_MED, 1))
    diff = np.abs(win - skin).max(2)
    lab, n = ndi.label(diff > NOSE_DIFF, EIGHT)
    size = np.bincount(lab.ravel(), minlength=n + 1)
    size[0] = 0
    mark = ndi.binary_dilation(lab == size.argmax(), iterations=3)
    alpha = np.clip(diff / NOSE_FULL, 0, 1) * mark
    col = skin + (win - skin) / np.maximum(alpha, 1e-3)[..., None]
    nose = np.zeros_like(face)
    nose[y0:y1, xa:xb, :3] = np.clip(np.where(alpha[..., None] > 0, col, 0) + 0.5, 0, 255).astype(np.uint8)
    nose[y0:y1, xa:xb, 3] = (alpha * face[y0:y1, xa:xb, 3] + 0.5).astype(np.uint8)
    face = face.copy()
    fill = ndi.binary_dilation(mark, iterations=2)
    face[y0:y1, xa:xb, :3][fill] = (skin[fill] + 0.5).astype(np.uint8)
    nx0, nx1, ny0, ny1 = bbox(mark)
    print(f"Nose: x {nx0 + xa}-{nx1 + xa}, y {ny0 + y0}-{ny1 + y0}, {int((alpha > 0).sum())} px; face inpainted "
          f"({int(fill.sum())} px)")
    return nose, face


def make_blush(face, masks, cx, y_eye):
    """Full-canvas RGBA blush layer: see BLUSH_*. masks: eye-white masks (image-left first)."""
    half = (np.where(masks[1])[1].mean() - np.where(masks[0])[1].mean()) / 2
    rx, ry, y0 = BLUSH_RX * half, BLUSH_RY, y_eye + BLUSH_DY
    yy, xx = np.mgrid[:H, :W]
    alpha = np.zeros((H, W))
    for c in (cx - BLUSH_DX * half, cx + BLUSH_DX * half):
        t = np.clip((np.hypot((xx - c) / rx, (yy - y0) / ry) - BLUSH_CORE) / (1 - BLUSH_CORE), 0, 1)
        alpha = np.maximum(alpha, 1 - t * t * (3 - 2 * t))  # 1 - smoothstep
    skin = np.median(face[..., :3][(alpha > 0) & (face[..., 3] == 255)], 0)
    out = np.zeros((H, W, 4), np.uint8)
    out[..., :3] = np.clip(np.round(skin * BLUSH_TINT), 0, 255)
    a = np.round(alpha * BLUSH_ALPHA * 255)
    a[a < ALPHA_FLOOR] = 0
    out[..., 3] = a
    print(f"Blush: centres x {cx - BLUSH_DX * half:.1f} / {cx + BLUSH_DX * half:.1f}, y {y0}, radii {rx:.1f} x {ry}, "
          f"skin {skin.round(1)} -> rgb {out[0, 0, :3]}, peak alpha {a.max():.0f}")
    return out


def bbox(mask):
    ys, xs = np.where(mask)
    return int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())


def components(mask, keep=None):
    """Connected components as boolean masks, sorted left to right by centroid x."""
    lab, n = ndi.label(mask, EIGHT)
    size = np.bincount(lab.ravel(), minlength=n + 1)
    ids = [i for i in np.argsort(-size[1:])[:keep] + 1] if keep else range(1, n + 1)
    comps = [lab == i for i in ids]
    return sorted(comps, key=lambda m: np.where(m)[1].mean())


# ---------- iris fit ----------
def premult(rgba):
    p = rgba.astype(np.float32)
    p[..., :3] *= p[..., 3:] / 255
    return p


def warp(src, s, cx, cy):
    """Scale premultiplied RGBA crop `src` by s about its center, centered at canvas point (cx, cy).
    Returns (window float32 HxWx4 premultiplied, x0, y0)."""
    h, w = src.shape[:2]
    ow, oh = int(np.ceil(w * s)) + 4, int(np.ceil(h * s)) + 4
    x0, y0 = int(round(cx - ow / 2)), int(round(cy - oh / 2))
    ox, oy = cx - x0, cy - y0  # iris center inside the window, in pixel-edge coordinates
    off = (h / 2 - 0.5 + (0.5 - oy) / s, w / 2 - 0.5 + (0.5 - ox) / s)
    out = np.stack([ndi.affine_transform(src[..., c], [1 / s, 1 / s], off, output_shape=(oh, ow), order=1)
                    for c in range(4)], -1)
    return out, x0, y0


def unpremult(p):
    a = p[..., 3:]
    rgb = np.where(a > 0, p[..., :3] / np.maximum(a, 1e-6) * 255, 0)
    return np.clip(np.concatenate([rgb, a], -1) + 0.5, 0, 255).astype(np.uint8)


def fit_iris(master, mask, iris_crop, tag):
    """Fit one iris crop (RGBA uint8, cropped to its bbox) to the eye `mask` (full-canvas bool)."""
    mx0, mx1, my0, my1 = bbox(mask)
    # visible iris in master: clearly darker or more saturated than the pale sclera
    sat, lum = master.max(2) - master.min(2), master.mean(2)
    cand = mask & ((lum < 170) | (sat > 80))
    cand = ndi.binary_closing(cand, iterations=2) & mask
    # bbox of the iris blob, ignoring thin lash tails: only columns/rows holding >= 20% of the peak count
    cols, rows = cand.sum(0), cand.sum(1)
    vx0, vx1 = np.where(cols >= 0.2 * cols.max())[0][[0, -1]]
    vy0, vy1 = np.where(rows >= 0.2 * rows.max())[0][[0, -1]]
    tw, tcx, tcy = vx1 - vx0 + 1, (vx0 + vx1 + 1) / 2, (vy0 + vy1 + 1) / 2
    src = premult(iris_crop)
    s0 = tw / iris_crop.shape[1]

    def err(s, dx, dy):
        win, x0, y0 = warp(src, s, tcx + dx, tcy + dy)
        h, w = win.shape[:2]
        sel = (win[..., 3] > 128) & mask[y0:y0 + h, x0:x0 + w]
        n = int(sel.sum())
        if n < 200:  # don't let the fit win by sliding the iris out of the eye
            return np.inf, n
        rgb = unpremult(win)[..., :3][sel].astype(np.float32)
        return float(((rgb - master[y0:y0 + h, x0:x0 + w][sel]) ** 2).mean()), n

    best = (np.inf, s0, 0.0, 0.0)
    for k in (0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15):  # coarse grid
        for dy in range(-24, 25, 3):
            for dx in range(-15, 16, 3):
                e = err(s0 * k, dx, dy)[0]
                if e < best[0]:
                    best = (e, s0 * k, dx, dy)
    e, s, dx, dy = best
    ds, dp = 0.0125 * s0 * 2, 2.0  # pattern search, halving steps when stuck
    while dp > 0.1:
        improved = False
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for c in (-1, 0, 1):
                    s2 = s + a * ds
                    if (a or b or c) and 0.85 * s0 <= s2 <= 1.15 * s0:
                        e2 = err(s2, dx + b * dp, dy + c * dp)[0]
                        if e2 < e - 1e-6:
                            e, best, improved = e2, (e2, s2, dx + b * dp, dy + c * dp), True
        if improved:
            _, s, dx, dy = best
        else:
            ds, dp = ds / 2, dp / 2
    e, n = err(s, dx, dy)
    print(f"  {tag}: target w {tw}px center ({tcx:.1f},{tcy:.1f}) | scale {s:.4f} (x{s / s0:.3f} of width fit) "
          f"| offset dx {dx:+.2f} dy {dy:+.2f} | MSE {e:.1f} (RMSE {e ** .5:.1f}, {n} px)")
    win, x0, y0 = warp(src, s, tcx + dx, tcy + dy)
    full = np.zeros(master.shape[:2] + (4,), np.uint8)
    h, w = win.shape[:2]
    full[y0:y0 + h, x0:x0 + w] = unpremult(win)
    full[..., 3][full[..., 3] < ALPHA_FLOOR] = 0
    return full


# ---------- main ----------
def split_pair(name, img, cx):
    """Cubism convention: _l is the character's left = image right (x > cx); _r = image left."""
    parts = {}
    for side, keep in (("l", np.arange(img.shape[1]) > cx), ("r", np.arange(img.shape[1]) <= cx)):
        p = img.copy()
        p[..., 3][:, ~keep] = 0
        parts[side] = p
    lab, n = ndi.label(img[..., 3] > 0, EIGHT)
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl[1].start <= cx < sl[1].stop - 1:
            print(f"  WARNING {name}: component crosses center line x={cx} "
                  f"(x {sl[1].start}-{sl[1].stop - 1}, y {sl[0].start}-{sl[0].stop - 1}, "
                  f"{(lab[sl] == i).sum()} px); split by x anyway")
    return parts


def split_lid(tag, img, eye_rect, brow_box):
    """Split one eye's open eyelid art into crease / lash_upper / lash_lower (by position relative to the eye
    white rect), dropping components that overlap the eyebrow bbox (the art contains a duplicate eyebrow)."""
    a = img[..., 3]
    lab, n = ndi.label(a > LID_ALPHA, EIGHT)
    bx0, bx1, by0, by1 = brow_box
    ex, ey, ew, eh = eye_rect["x"], eye_rect["y"], eye_rect["w"], eye_rect["h"]
    kind = {}
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        x0, x1, y0, y1 = sl[1].start, sl[1].stop - 1, sl[0].start, sl[0].stop - 1
        cy = np.where(lab[sl] == i)[0].mean() + y0
        if x0 <= bx1 and x1 >= bx0 and y0 <= by1 and y1 >= by0:
            kind[i] = None
            print(f"  lid_{tag}: dropped duplicate-eyebrow component (x {x0}-{x1}, y {y0}-{y1})")
        else:
            kind[i] = "crease" if cy < ey else "lash_lower" if cy > ey + 0.8 * eh else "lash_upper"
            print(f"  lid_{tag}: {kind[i]:10s} x {x0}-{x1} y {y0}-{y1} {(lab[sl] == i).sum()} px")
    # low-alpha fringe joins the nearest component
    near = ndi.distance_transform_edt(lab == 0, return_distances=False, return_indices=True)
    full_lab = lab[near[0], near[1]]
    out = {}
    for name in LID_PARTS:
        part = img.copy()
        keep = np.isin(full_lab, [i for i, k in kind.items() if k == name]) & (a > 0)
        part[..., 3][~keep] = 0
        out[f"{name}_{tag}"] = part
    return out


LID_DX = 4  # px between lid-profile samples


def lid_profile(lash, eye_rect, pad=8):
    """Lower edge of the upper-lash band per column across the eye (canvas px), so the renderer can clip the eye
    white along the lid. First opaque run from the top of each column (ignores flicks that hang below the band),
    median-smoothed. Returns {x0, dx, y: [...], top} where top is the highest opaque lash pixel over the eye."""
    a = lash[..., 3] >= 128
    xs = np.arange(eye_rect["x"] - pad, eye_rect["x"] + eye_rect["w"] + pad + 1, LID_DX)
    ys = []
    for x in xs:
        rows = np.where(a[:, x])[0]
        if len(rows) == 0:
            ys.append(np.nan)
            continue
        run_end = rows[0]
        while run_end + 1 in set(rows[rows >= run_end][:80]):  # follow the first contiguous run
            run_end += 1
        ys.append(run_end)
    ys = np.array(ys, float)
    good = ~np.isnan(ys)
    ys = np.interp(xs, xs[good], ys[good])
    sm = np.array([np.median(ys[max(i - 2, 0):i + 3]) for i in range(len(ys))])
    top = int(np.where(a[:, xs[0]:xs[-1] + 1].any(1))[0][0])
    return {"x0": int(xs[0]), "dx": LID_DX, "y": [round(float(v), 1) for v in sm], "top": top}


def flatten(layers, hidden, gray=None):
    """Composite crops in draw order. Irises are clipped to their eye opening (as the renderer should)."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for pid in ORDER:
        if pid in hidden:
            continue
        crop, x, y = layers[pid]
        if pid.startswith("iris_"):
            ew, ex, ey = layers["eye_white_" + pid[-1]]
            clip = np.zeros(crop.shape[:2], np.float32)
            oy0, ox0 = max(y, ey), max(x, ex)
            oy1, ox1 = min(y + crop.shape[0], ey + ew.shape[0]), min(x + crop.shape[1], ex + ew.shape[1])
            if oy1 > oy0 and ox1 > ox0:
                clip[oy0 - y:oy1 - y, ox0 - x:ox1 - x] = ew[oy0 - ey:oy1 - ey, ox0 - ex:ox1 - ex, 3] / 255
            crop = crop.copy()
            crop[..., 3] = (crop[..., 3] * clip).astype(np.uint8)
        canvas.alpha_composite(Image.fromarray(crop), (x, y))
    if gray is None:
        return canvas
    bg = Image.new("RGBA", (W, H), gray + (255,))
    bg.alpha_composite(canvas)
    return bg.convert("RGB")


W = H = 0


def main():
    global W, H
    master = np.array(Image.open(master_path()).convert("RGB")).astype(np.float32)
    H, W = master.shape[:2]

    print("Alpha cleanup")
    closed_src = "eyes_closed_neutral" if (RAW / "eyes_closed_neutral.png").exists() else "eyes_closed"
    raw = {n: clean(n, load(closed_src if n == "eyes_closed" else n)) for n in WHOLE + list(SPLIT)}
    raw["glasses"] = unhaze_glasses(raw["glasses"])

    # face: clear the bald skull where the master shows hair (above the eyebrows)
    face = raw["face"]
    fx0, fx1, fy0, fy1 = bbox(face[..., 3] > 0)  # face geometry as drawn, before the crown fix
    cx = (fx0 + fx1) / 2
    brow_top = bbox(raw["eyebrows"][..., 3] > 0)[2]
    reg = (face[..., 3] > 0) & (np.arange(H)[:, None] < brow_top)
    crown = reg & ((master[..., 0] - master[..., 2]) < 20)  # skin is warm (R >> B); the purple hair is not
    face[..., 3][crown] = 0
    print(f"Crown fix: cleared {crown.sum()} face px above y={brow_top} (eyebrow top) where the master is not skin")
    print(f"Face alpha bbox x {fx0}-{fx1} y {fy0}-{fy1}; center line x = {cx}")

    # eye masks (image-left first) and iris fit
    masks = components(raw["eye_whites"][..., 3] >= STROKE_ALPHA, keep=2)
    iris_comps = components(raw["irises"][..., 3] > 0, keep=2)
    print("Iris fit (scale + move each iris from irises.png into its eye)")
    irises = {}
    for tag, mask, comp in zip(("r", "l"), masks, iris_comps):
        x0, x1, y0, y1 = bbox(comp)
        crop = raw["irises"][y0:y1 + 1, x0:x1 + 1].copy()
        crop[..., 3] *= comp[y0:y1 + 1, x0:x1 + 1]
        irises[tag] = fit_iris(master, mask, crop, "iris_" + tag)

    # collect final full-canvas layers
    full = {n: raw[n] for n in WHOLE}
    print("Split paired parts at the face center line")
    for name, base in SPLIT.items():
        if name == "irises":
            full.update({"iris_r": irises["r"], "iris_l": irises["l"]})
            continue
        for side, img in split_pair(name, raw[name], cx).items():
            full[f"{base}_{side}"] = img
    for tag, mask in zip(("r", "l"), masks):  # the center-line split must agree with the eye components
        assert (full[f"eye_white_{tag}"][..., 3][mask] >= STROKE_ALPHA).all(), f"eye_white_{tag} split mismatch"
    for tag, mask in zip(("r", "l"), masks):  # eyelid art -> crease / lash_upper / lash_lower
        ex0, ex1, ey0, ey1 = bbox(mask)
        eb = bbox(full[f"eyebrow_{tag}"][..., 3] > 0)
        rc = {"x": ex0, "y": ey0, "w": ex1 - ex0 + 1, "h": ey1 - ey0 + 1}
        full.update(split_lid(tag, full.pop(f"lid_{tag}"), rc, eb))
    full["neck"], full["body"], neck_profile = split_neck(full["body"])
    eye_bottom = max(bbox(m)[3] for m in masks)
    mouth_top = bbox(full["mouth_closed"][..., 3] > 0)[2]
    full["nose"], full["face"] = split_nose(full["face"], cx, eye_bottom + 1, mouth_top)
    full["cheek"] = make_blush(full["face"], masks, cx, eye_bottom)
    assert set(full) == set(ORDER)

    # anchors (canvas pixels)
    def rect(m):
        x0, x1, y0, y1 = bbox(m)
        return {"x": int(x0), "y": int(y0), "w": int(x1 - x0 + 1), "h": int(y1 - y0 + 1)}

    def centroid(m):
        ys, xs = np.where(m)
        return {"x": round(float(xs.mean() + 0.5), 1), "y": round(float(ys.mean() + 0.5), 1)}

    bb = lambda n: bbox(full[n][..., 3] > 0)
    bx0, bx1, by0, by1 = bb("body")
    hx0, hx1, hy0, hy1 = bb("hair_back")
    anchors = {
        "eye_l": centroid(masks[1]), "eye_r": centroid(masks[0]),
        "eye_l_rect": rect(masks[1]), "eye_r_rect": rect(masks[0]),
        "lid_l": lid_profile(full["lash_upper_l"], rect(masks[1])),
        "lid_r": lid_profile(full["lash_upper_r"], rect(masks[0])),
        "mouth": centroid(full["mouth_closed"][..., 3] > 0),
        "face_center": {"x": (fx0 + fx1 + 1) / 2, "y": (fy0 + fy1 + 1) / 2},
        "neck": {"x": (fx0 + fx1 + 1) / 2, "y": fy1 + 1},
        "head_top": {"x": (hx0 + hx1 + 1) / 2, "y": int(hy0)},
        "body_center": {"x": (bx0 + bx1 + 1) / 2, "y": (by0 + by1 + 1) / 2},
        "neck_profile": neck_profile,  # per column: neck top y, y where the bottom fade starts
        "nose": centroid(full["nose"][..., 3] > 64),
    }

    # crop to alpha bbox + padding, write parts, build manifest
    PARTS.mkdir(parents=True, exist_ok=True)
    for old in PARTS.glob("*.png"):
        old.unlink()
    layers, manifest = {}, []
    for pid in ORDER:
        x0, x1, y0, y1 = bb(pid)
        x0, y0, x1, y1 = max(x0 - PAD, 0), max(y0 - PAD, 0), min(x1 + PAD, W - 1), min(y1 + PAD, H - 1)
        crop = np.ascontiguousarray(full[pid][y0:y1 + 1, x0:x1 + 1])
        Image.fromarray(crop).save(PARTS / f"{pid}.png", optimize=True)
        layers[pid] = (crop, int(x0), int(y0))
        entry = {"id": pid, "file": f"parts/{pid}.png", "x": int(x0), "y": int(y0),
                 "w": int(x1 - x0 + 1), "h": int(y1 - y0 + 1)}
        if pid.startswith("iris_"):
            entry["clip"] = "eye_white_" + pid[-1]  # draw only inside this part's alpha
        manifest.append(entry)
    (ROOT / "assets/model.json").write_text(
        json.dumps({"canvas": {"w": W, "h": H}, "parts": manifest, "anchors": anchors}, indent=2) + "\n")
    print(f"Wrote {len(manifest)} parts + model.json")

    # preview: master | all parts (eyes open, mouth closed) | eyes closed, mouth open
    gray = (224, 224, 224)
    b = flatten(layers, {"eye_closed_l", "eye_closed_r", "mouth_open", "cheek"})  # cheek: ParamCheek = 0
    open_eye = {f"{n}_{t}" for n in ("eye_white", "iris") + LID_PARTS for t in "lr"}
    c = flatten(layers, open_eye | {"mouth_closed", "cheek"}, gray)
    bg = Image.new("RGBA", (W, H), gray + (255,))
    bg.alpha_composite(b)
    b_rgb = bg.convert("RGB")
    size = (round(W * 0.4), round(H * 0.4))
    sheet = Image.new("RGB", (size[0] * 3 + 20, size[1]), (255, 255, 255))
    for i, im in enumerate((Image.fromarray(master.astype(np.uint8)), b_rgb, c)):
        sheet.paste(im.resize(size, Image.LANCZOS), (i * (size[0] + 10), 0))
    sheet.save(ROOT / "assets/preview.png")

    # alignment metric over the head region (hair_back bbox), restricted to pixels the parts cover
    diff = np.abs(np.asarray(b_rgb, np.float32) - master).mean(2)
    cover = np.asarray(b)[..., 3] > 0
    head = np.zeros((H, W), bool)
    head[hy0:hy1 + 1, hx0:hx1 + 1] = True
    print(f"Head region (x {hx0}-{hx1}, y {hy0}-{hy1}) mean abs RGB diff, master vs (b): "
          f"{diff[head].mean():.2f} over the whole box, {diff[head & cover].mean():.2f} over covered pixels")


if __name__ == "__main__":
    main()
