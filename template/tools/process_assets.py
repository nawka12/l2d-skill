# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy", "opencv-python-headless"]
# ///
"""Turn assets/raw (master or tiles + layer PNGs) into cropped parts, model.json and preview.png.

Run from anywhere:  uv run tools/process_assets.py
Never writes to assets/raw/. Everything in assets/parts, model.json, preview.png is regenerated.

Bust-up (no *_tile.* in assets/raw): the master is the only tile ("master": canvas = master px, k = 1, offset 0) and every
layer is master-size. Full-body tiles: every layer is the size of its tile (head / torso / legs, see tools/check_layers.py
TILES) and is processed in its own tile's pixel space; a part's texture is never resampled. assets/tiles.json
(tools/assemble_tiles.py) places each tile on the shared canvas (canvas = k * tile + offset), so a part's model.json rect
(x, y, w, h in canvas units) differs from its texture size (tw, th) by the tile's scale, i.e. every tile keeps its own
texel density. The layers in tools/check_layers.py OPTIONAL (glasses, ahoge, hairpin, monocle, arms, skirt, legs) are
used when present and skipped when absent.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).parent))
from check_layers import OPTIONAL, find, layout  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW, PARTS = ROOT / "assets/raw", ROOT / "assets/parts"
# Pixel constants below were tuned where the eye-white pair spans EYE_PAIR_REF px; main() derives HEAD_S from the art and
# passes a per-tile factor to every function that holds a px constant (see px() / odd()).
EYE_PAIR_REF = 467
PAD, MIN_SPECK, ALPHA_FLOOR, STROKE_ALPHA = 8, 30, 10, 128  # MIN_SPECK is an area (px), so it scales with factor^2
GLARE_KEEP = 0.6  # lens: glare strength kept after the flat fill is removed
GLASSES_ALPHA = 36  # glasses lens fill (the measured mode on the template art); a monocle's fill is measured (lens_alpha)
EIGHT = np.ones((3, 3), int)
ORDER = ("hair_back legs skirt body neck arm_r arm_l face cheek nose eye_white_r eye_white_l iris_r iris_l "
         "lash_lower_r lash_lower_l crease_r crease_l lash_upper_r lash_upper_l eye_closed_r eye_closed_l "
         "mouth_closed mouth_open eyebrow_r eyebrow_l glasses hair_side_r hair_side_l hair_front monocle_chain monocle hairpin "
         "ahoge").split()  # draw order; parts whose layer is absent are skipped
LID_PARTS = ("lash_lower", "crease", "lash_upper")
# neck (torso space): px of alpha fade at its bottom (overlapping the body), profile sample step, extra columns on each side
NECK_FEATHER, NECK_DX, NECK_MARGIN = 20, 4, 8
NECK_SKIP, NECK_PROBE, NECK_EDGE = 15, 40, 8  # rows under the top edge before the shirt search / where only neck exists; edge columns
NOSE_MED, NOSE_DIFF, NOSE_FULL = 61, 12, 40  # median window for the skin estimate; diff threshold; diff at alpha 1
NOSE_HALF, NOSE_DIL_MARK, NOSE_DIL_FILL = 80, 3, 2  # half width of the nose window; dilation of the mark / of the skin fill
# hidden cut edges (underpaint_cuts, px x the tile factor): an opaque edge px is outlined when its darkest art within
# CUT_RING px is CUT_OUTLINE lum levels darker than the art CUT_SAMPLE px in, else cut (an edge with less than CUT_THIN
# smoothed share of art that deep is a thin tip: never cut). Filled: non-opaque px covered at rest (>= CUT_COVER) on a row or
# column span with cut edges at both ends; where that stops at a gap that stays open (outlined sides), an arch closes it,
# its sides CUT_ARCH x its half width past the mouth. Pieces whose CUT_BACKED share is backed by the parts below are
# dropped. Fill colour: the brighter half of the art CUT_SAMPLE px in, smoothed (sigma CUT_SMOOTH) and spread (push-pull);
# the free edge carries the nearest outline's colour, its measured thickness (at most CUT_LINE px), antialiased (CUT_AA)
CUT_COVER, CUT_RING, CUT_SAMPLE, CUT_OUTLINE, CUT_SMOOTH, CUT_LINE, CUT_AA = 0.9, 4, (6, 24), 30, 8, 12, 1.5
CUT_THIN, CUT_ARCH, CUT_BACKED = 0.05, 0.2, 0.5
# Parts never under-painted: their cover hides the cut in every pose (check_cuts), and a fill would invent art (the gap
# between the thighs under the skirt would become bare skin).
NO_UNDERPAINT = {"legs"}
LID_ALPHA = 40  # components of eyelids_open are found at alpha > this; fringe pixels follow their nearest component
# Cheek blush (generated, no art): two soft ellipses centred at face centre +- BLUSH_DX x half the eye distance,
# BLUSH_DY px below the eye whites, radii BLUSH_RX x half the eye distance / BLUSH_RY px; solid out to BLUSH_CORE of the
# radius, peak alpha BLUSH_ALPHA; colour = the cheek skin's median colour x BLUSH_TINT (warm pink).
BLUSH_DX, BLUSH_DY, BLUSH_RX, BLUSH_RY, BLUSH_CORE = 1.11, 50, 0.52, 30, 0.2
BLUSH_ALPHA, BLUSH_TINT = 0.45, (0.95, 0.53, 0.66)
# iris fit search (head px): closing iterations, coarse-grid half range and step in y / x, pattern-search start / stop step,
# min px count inside the eye (area)
FIT_CLOSE, FIT_DY, FIT_DX, FIT_STEP, FIT_DP, FIT_DP_END, FIT_MIN_PX = 2, 24, 15, 3, 2.0, 0.1, 200
LID_DX, LID_PAD, LID_RUN = 4, 8, 80  # lid profile: px between samples, columns beyond the eye rect, max run length followed
SPLIT = {"eye_whites": "eye_white", "irises": "iris", "eyelids_open": "lid", "eyes_closed_neutral": "eye_closed",
         "eyebrows": "eyebrow", "hair_side": "hair_side", "arms": "arm"}
WHOLE = "hair_back face mouth_closed mouth_open hair_front ahoge hairpin monocle glasses body skirt legs".split()
STATE_PARTS = {"cheek", "eye_closed_r", "eye_closed_l", "mouth_open"}  # generated / state-only: left out of metric (a)
GRAY = (224, 224, 224)


def px(v, s):
    """A px constant scaled by factor s (at least 1)."""
    return max(1, int(round(v * s)))


def odd(v, s):
    """A window size scaled by s, kept odd."""
    return int(round((v * s - 1) / 2)) * 2 + 1


def master_path():
    """The master image as downloaded: master.png, .jpg or .jpeg."""
    return next(p for p in (RAW / f"master.{e}" for e in ("png", "jpg", "jpeg")) if p.exists())


def load(name):
    return np.array(Image.open(find(RAW, name)).convert("RGBA"))


def clean(name, img, s, quiet=False):
    """alpha < 10 -> 0, then drop tiny faint specks (small but opaque strokes such as lashes are kept).
    s: the tile's px factor (the speck size is an area)."""
    a = img[..., 3]
    low = (a > 0) & (a < ALPHA_FLOOR)
    a[low] = 0
    lab, n = ndi.label(a > 0, EIGHT)
    idx = np.arange(1, n + 1)
    size = np.bincount(lab.ravel(), minlength=n + 1)[1:]
    peak = np.asarray(ndi.maximum(a, lab, idx)) if n else np.zeros(0)
    small = size < MIN_SPECK * s * s
    drop = small & (peak < STROKE_ALPHA)
    a[np.isin(lab, idx[drop])] = 0
    if not quiet:
        print(f"  {name:19s} low-alpha px zeroed {low.sum():5d} | specks removed {drop.sum():3d} "
              f"({size[drop].sum()} px) | small strokes kept {(small & ~drop).sum()}")
    return img


def lens_region(a):
    """The rim's enclosed region (the largest hole of the opaque pixels, alpha >= 200) as a mask, or None."""
    rim = a >= 200
    holes = ndi.binary_fill_holes(rim) & ~rim
    lab, n = ndi.label(holes)
    if n == 0:
        return None
    return lab == (np.bincount(lab.ravel())[1:].argmax() + 1)


def lens_alpha(img):
    """Flat lens fill of a monocle / glasses layer: the mode of alpha inside the rim's enclosed region (the largest hole
    of the opaque pixels). Returns (mode, share of the region within +-3 of it, region mask) or None when there is no
    flat fill."""
    a = img[..., 3]
    inside = lens_region(a)
    if inside is None:
        print("  monocle: no closed rim, no lens region")
        return None
    hist = np.bincount(a[inside], minlength=256)
    mode = int(hist.argmax())
    share = float(hist[max(mode - 3, 0):mode + 4].sum() / inside.sum())
    print(f"  monocle lens region: {int(inside.sum())} px inside the rim, alpha mode {mode} "
          f"({hist[mode] / inside.sum():.1%} exactly, {share:.1%} within +-3)")
    return (mode, share, inside) if mode >= ALPHA_FLOOR and share >= 0.3 else None


def unhaze_lens(img, base, inside, tag):
    """Lens fill is a flat alpha ~base over light pixels inside the rim: subtract it, soften what is left (glare).
    inside: the enclosed lens region (a monocle also has a thin semi-transparent chain, which must keep its alpha), or
    None for the whole layer (glasses). Dark frames and opaque parts (alpha >= 200) stay."""
    a = img[..., 3]
    light = (img[..., :3].mean(2) >= 170) & (a > 0) & (a < 200)
    if inside is not None:
        light &= inside
    rest = np.maximum(a.astype(np.float32) - base, 0) * GLARE_KEEP
    rest[rest < ALPHA_FLOOR] = 0
    a[light] = rest[light].astype(np.uint8)
    print(f"  {tag} lens haze: {light.sum()} light px{'' if inside is None else ' inside the rim'}, base {base} removed, "
          f"glare kept x{GLARE_KEEP}")
    return img


# monocle split: the rim's outer edge is where the alpha first drops to 0 along rays from the lens centre (median over
# RIM_RAYS angles, so the knob and chain do not count); the ring is the connected part of what lies inside it (+ RIM_MARGIN px); everything else is knob or chain. The knob is
# the wide top rows of that outside blob (rows wider than KNOB_NARROW x the widest of its first KNOB_ROWS rows end it);
# the chain is the rest, and chain_root is where its first rows meet the knob.
RIM_RAYS, RIM_MARGIN, KNOB_ROWS, KNOB_NARROW, ROOT_ROWS = 72, 2, 10, 0.5, 6


def split_monocle(img, s):
    """monocle layer -> (rim + knob + lens, chain, chain_root in tile px {x, y}). Alpha is split, not RGB: each output is
    the layer with the other part's pixels cleared."""
    a = img[..., 3]
    inside = lens_region(a)
    assert inside is not None, "monocle: no closed rim, cannot split off the chain"
    ys, xs = np.where(inside)
    cy, cx, r_in = ys.mean(), xs.mean(), np.sqrt(len(ys) / np.pi)
    H, W = a.shape
    edges = []
    for t in np.linspace(0, 2 * np.pi, RIM_RAYS, endpoint=False):
        r = np.arange(r_in, 1.4 * r_in, 0.5)
        gone = np.where(a[np.clip((cy + r * np.sin(t)).astype(int), 0, H - 1),
                          np.clip((cx + r * np.cos(t)).astype(int), 0, W - 1)] == 0)[0]
        if len(gone):
            edges.append(r[gone[0]])
    r_out = float(np.median(edges))
    d = np.hypot(np.arange(W)[None, :] - cx, np.arange(H)[:, None] - cy)
    near = (a > 0) & (d <= r_out + px(RIM_MARGIN, s))
    lab, n = ndi.label(near, EIGHT)
    core = lab == (np.bincount(lab.ravel())[1:].argmax() + 1)  # the ring (specks of the chain near it are not attached)
    outside = (a > 0) & ~core  # knob + chain
    lab, n = ndi.label(outside, EIGHT)
    blob = lab == (np.bincount(lab.ravel())[1:].argmax() + 1)
    rows = np.where(blob.any(1))[0]
    width = blob.sum(1)[rows[0]:rows[-1] + 1]
    narrow = np.where(width < KNOB_NARROW * width[:KNOB_ROWS].max())[0]
    y_chain = int(rows[0] + narrow[0])  # first chain row
    chain = outside.copy()
    chain[:y_chain] = False
    first = np.where(chain[y_chain:y_chain + ROOT_ROWS])
    root = {"x": float(first[1].mean() + 0.5), "y": float(y_chain)}
    rim_img, chain_img = img.copy(), img.copy()
    rim_img[..., 3][chain] = 0
    chain_img[..., 3][~chain] = 0
    print(f"  monocle split: lens centre ({cx:.0f}, {cy:.0f}) r_in {r_in:.1f}, rim outer r {r_out:.1f}; knob rows "
          f"{rows[0]}-{y_chain - 1}, chain {int(chain.sum())} px from row {y_chain}, chain_root ({root['x']:.1f}, {root['y']:.1f})")
    return rim_img, chain_img, root


def split_neck(body, s):
    """Cut the neck (skin, side outlines, shadow) out of the body art: per column, from the top of the body layer
    down to the first shirt pixel (bright, neutral: R-B < 20), capped at the line where the collar meets the neck
    sides. The neck keeps a NECK_FEATHER px alpha fade above the cut; the body loses the neck above that fade.
    Returns (neck, body, profile) where profile holds per-column top and fade-start y for the rig. s: torso px factor."""
    feather, ndx, margin = px(NECK_FEATHER, s), px(NECK_DX, s), px(NECK_MARGIN, s)
    skip, probe, edge = px(NECK_SKIP, s), px(NECK_PROBE, s), px(NECK_EDGE, s)
    a = body[..., 3]
    top = bbox(a > 0)[2]
    cols = np.where(a[top + probe] > 0)[0]  # just below the neck's top edge only the neck is drawn
    x0, x1 = int(cols.min()), int(cols.max())
    rgb = body[..., :3].astype(int)
    shirt = (a > 200) & (rgb[..., 0] - rgb[..., 2] < 20)
    xs = np.arange(x0, x1 + 1)
    tops = np.array([np.where(a[:, x] > 0)[0][0] for x in xs])
    cut = np.array([t + skip + np.argmax(shirt[t + skip:, x]) for t, x in zip(tops, xs)])
    cap = int(round((cut[edge] + cut[-edge - 1]) / 2))  # where the collar meets the neck's side outlines
    cut = np.minimum(cut, cap)
    cut = np.maximum(cut, cap - 2 * feather)  # outline columns that touch the collar early: keep the fade
    # the side outlines lean out a few px below that row: widen, reusing the edge columns' profile
    m = margin
    x0, x1, xs = x0 - m, x1 + m, np.arange(x0 - m, x1 + m + 1)
    tops, cut = np.pad(tops, m, mode="edge"), np.pad(cut, m, mode="edge")
    yy = np.arange(a.shape[0])[:, None]
    fade = np.clip((cut[None] - yy) / feather, 0, 1)  # 1 above the fade zone, 0 at the cut
    neck, body = body.copy(), body.copy()
    neck[..., 3] = 0
    fade[shirt[:, x0:x1 + 1] & (yy > top + skip)] = 0  # collar pixels in the margins stay on the body only
    neck[:, x0:x1 + 1, 3] = (a[:, x0:x1 + 1] * fade).astype(np.uint8)
    body[:, x0:x1 + 1, 3] = np.where(fade < 1, a[:, x0:x1 + 1], 0)
    print(f"Neck: x {x0}-{x1}, top {top}, collar cap y {cap}, cut y {cut.min()}-{cut.max()}, feather {feather}px")
    sx = np.arange(0, len(xs), ndx)
    profile = {"x0": x0, "dx": ndx, "top": [int(tops[i]) for i in sx],
               "bottom": [int(cut[i] - feather) for i in sx], "collar_y": cap}
    return neck, body, profile


def push_pull(num, w):
    """Colours everywhere from weighted colours num (HxWxC, colour x weight) and weights w (HxW): num / w where w > 0,
    elsewhere the weighted mean one pyramid level down (recursively), upsampled."""
    h, wd = w.shape
    known = w > 1e-6
    out = num / np.maximum(w, 1e-6)[..., None]
    if known.all():
        return out
    if min(h, wd) < 2:  # top of the pyramid: the overall weighted mean
        return np.where(known[..., None], out, num.reshape(-1, num.shape[-1]).sum(0) / max(w.sum(), 1e-6))
    size = ((wd + 1) // 2, (h + 1) // 2)
    small = push_pull(cv2.resize(num, size, interpolation=cv2.INTER_AREA), cv2.resize(w, size, interpolation=cv2.INTER_AREA))
    return np.where(known[..., None], out, cv2.resize(small, (wd, h), interpolation=cv2.INTER_LINEAR))


def underpaint_cuts(img, cover, under, s, tag):
    """Under-paint the hidden cut edges of one part. An image model paints only what shows at rest: where a layer is covered
    by another it leaves the area unpainted (a slot behind the neck, the hole the split-off neck leaves in the body) or cuts
    it with a hard, unoutlined edge, and motion slides the cover away (tools/check_cuts.py). Filled, all non-opaque px
    (alpha < 250: cut fringes and translucent smudges too) that the parts above cover at rest and that lie on a row or
    column span between two cut edges of the part itself: a notch or hole, never outward past a silhouette, and never the
    gap between two outlined locks. Then, connected to that: a strip up to CUT_LINE px (the outline test reads a cut edge
    near an outlined corner as outlined), pockets it closes in (outlined sides; background specks at rest at a cover's
    corner, which turn into fill), and an arch cap on each mouth onto a covered gap that stays open. A piece mostly backed
    by the parts drawn below (no background behind it, e.g. the face's cleared crown over hair_back) is dropped. Colour:
    the brighter half of the art CUT_SAMPLE px in (strand lines don't streak it), smoothed and spread (push_pull). No
    closing edge stays hidden in every pose, so it is drawn: the fill's free edge carries the outline of the nearest
    outlined edge (its colour; thickness = the part's dark band area / outline length), antialiased. Opaque px never
    change. img: tile-space RGBA; cover / under: alpha (0..1 / uint8) of the parts drawn above / below it at rest, same
    space; s: the tile's px factor. Returns (img, px filled)."""
    a = img[..., 3]
    solid = a >= 250
    if not solid.any():
        return img, 0
    s0, s1, ring, lmax = px(CUT_SAMPLE[0], s), px(CUT_SAMPLE[1], s), px(CUT_RING, s), px(CUT_LINE, s)
    x0, x1, y0, y1 = bbox(solid)  # every enclosed px lies in the opaque bbox; the pad leaves room for the outline test
    sl = np.s_[max(y0 - lmax - 2, 0):y1 + lmax + 3, max(x0 - lmax - 2, 0):x1 + lmax + 3]
    A, C, S, B = a[sl], cover[sl], solid[sl], under[sl] >= 128
    rgb = img[sl][..., :3].astype(np.float32)
    lum = rgb.mean(2)
    edge = S & ~ndi.binary_erosion(S, EIGHT)
    depth = ndi.distance_transform_edt(S)
    deep = S & (depth >= s0) & (depth <= s1)
    sig = CUT_SMOOTH * s
    wd = ndi.gaussian_filter(deep.astype(np.float32), sig)
    ref = np.where(wd > 1e-3, ndi.gaussian_filter(lum * deep, sig) / np.maximum(wd, 1e-3), 0)  # the art CUT_SAMPLE px in
    dark = ndi.minimum_filter(np.where(S & (depth <= ring), lum, 255), size=2 * ring + 1)
    outline = edge & (dark < ref - CUT_OUTLINE)
    cut = edge & ~outline & (wd > CUT_THIN)  # a thin tip has no art CUT_SAMPLE px in to compare: not a cut
    if not cut.any():
        return img, 0

    def last(ax, flip):
        """Per px: (an opaque px lies before it along axis ax, that px is a cut edge); after it when flip."""
        f = (lambda m: np.flip(m, ax)) if flip else (lambda m: m)
        i = np.where(f(S), np.arange(S.shape[ax]).reshape((-1, 1) if ax == 0 else (1, -1)), -1)
        i = np.maximum.accumulate(i, ax)
        return f(i >= 0), f(np.take_along_axis(f(cut), np.maximum(i, 0), ax) & (i >= 0))

    span = []
    for ax in (0, 1):  # a span between opaque px along a column / row, cut edges at both ends
        (b0, c0), (b1, c1) = last(ax, False), last(ax, True)
        span.append((b0 & b1, c0 & c1))
    cand = (A < 250) & (C >= CUT_COVER) & (span[0][0] | span[1][0])
    lab, _ = ndi.label(cand & ((span[0][0] & span[0][1]) | (span[1][0] & span[1][1])), EIGHT)
    hit = np.unique(lab[ndi.binary_dilation(cut, EIGHT)])
    fill = ndi.binary_dilation(np.isin(lab, hit[hit > 0]), EIGHT, lmax, cand)  # + the strip an outline test sees at a corner
    lab, _ = ndi.label(ndi.binary_fill_holes(S | fill) & ~(S | fill), EIGHT)  # pockets the fill closed in (outlined
    hit = np.unique(lab[ndi.binary_dilation(fill, EIGHT)])  # sides, background specks at a cover's corner)
    fill |= np.isin(lab, hit[hit > 0])
    if not fill.any():
        return img, 0
    unf = cand & ~fill  # covered, enclosed, left open: the fill's mouths onto it get an arch cap
    mouths, n = ndi.label(ndi.binary_dilation(fill & ndi.binary_dilation(unf, EIGHT), EIGHT, 2) & fill, EIGHT)
    yy, xx = np.mgrid[:A.shape[0], :A.shape[1]].astype(np.float32)
    for k in range(1, n + 1):
        pts = np.stack(np.where(mouths == k)[::-1], 1).astype(np.float32)  # x, y
        c = pts.mean(0)
        v = np.linalg.svd(pts - c, full_matrices=False)[2][0]  # along the mouth
        nrm = np.array([-v[1], v[0]])
        t, h = (pts - c) @ v, (pts - c) @ nrm
        hw = (t.max() - t.min()) / 2
        beyond = np.stack(np.where(unf & ndi.binary_dilation(mouths == k, EIGHT, 3))[::-1], 1)
        if len(pts) < lmax or not len(beyond):
            continue
        if ((beyond - c) @ nrm).mean() < 0:
            nrm, h = -nrm, -h
        u = np.clip(((xx - c[0]) * v[0] + (yy - c[1]) * v[1] - (t.max() + t.min()) / 2) / hw, -1, 1)
        d = (xx - c[0]) * nrm[0] + (yy - c[1]) * nrm[1] - np.median(h)  # depth past the mouth
        cap = unf & (d > -lmax) & (d <= CUT_ARCH * hw * u * u)
        lab, _ = ndi.label(cap, EIGHT)
        hit = np.unique(lab[ndi.binary_dilation(mouths == k, EIGHT)])
        fill |= np.isin(lab, hit[hit > 0])
    lab, n = ndi.label(fill, EIGHT)
    fill &= np.isin(lab, np.where(ndi.mean(B, lab, np.arange(1, n + 1)) < CUT_BACKED)[0] + 1)
    if not fill.any():
        return img, 0
    samp = (deep & (lum >= ref)).astype(np.float32)  # the brighter half
    w = ndi.gaussian_filter(samp, sig)
    num = np.stack([ndi.gaussian_filter(rgb[..., c] * samp, sig) for c in range(3)], -1)
    col = push_pull(np.where((w > 1e-3)[..., None], num, 0), np.where(w > 1e-3, w, 0))
    band = S & (depth <= lmax) & (ndi.distance_transform_edt(~outline) <= lmax if outline.any() else False)
    T = min((band & (lum < ref - CUT_OUTLINE / 2)).sum() / max(outline.sum(), 1), lmax)  # its thickness, half-dark px too
    band &= lum < ref - CUT_OUTLINE  # the dark band inside the outlined edges: its colour
    line = push_pull(rgb * band[..., None], band.astype(np.float32)) if band.any() else np.zeros(3, np.float32)
    shape = ndi.gaussian_filter(((A >= 128) | fill).astype(np.float32), CUT_AA * s)  # smoothed new silhouette
    cov = np.clip((shape - 0.5) * 2.5 * CUT_AA * s + 0.5, 0, 1)  # ~1 px antialias ramp across its 0.5 level
    wl = np.clip(T - ndi.distance_transform_edt(shape >= 0.5) + 0.5, 0, 1)[..., None]  # 1 within T px of the new edge
    col = col * (1 - wl) + line * wl
    out = img.copy()
    o = out[sl]
    o[..., :3][fill] = np.clip(col[fill] + 0.5, 0, 255).astype(np.uint8)
    o[..., 3][fill] = np.maximum(A[fill], np.round(cov[fill] * 255)).astype(np.uint8)
    print(f"  {tag:14s} cut edge {int(cut.sum()):6d} px (outlined {int(outline.sum()):6d}) | filled {int(fill.sum()):7d} px | "
          f"closing outline {T:.1f} px, the colour of the nearest outlined edge")
    return out, int(fill.sum())


def split_nose(face, cx, y0, y1, s):
    """The nose is painted into the face: find it as the pixels in a window around the center line (between the
    eyes and the mouth) that differ clearly from a median-filtered (skin) version of the face. The nose part gets
    alpha from that difference, with its color unmixed from the skin so it composites back to the original; the
    face gets the skin estimate painted over the mark. s: head px factor."""
    half, med = px(NOSE_HALF, s), odd(NOSE_MED, s)
    xa, xb = int(cx - half), int(cx + half)
    win = face[y0:y1, xa:xb, :3].astype(np.float32)
    skin = ndi.median_filter(win, size=(med, med, 1))
    diff = np.abs(win - skin).max(2)
    lab, n = ndi.label(diff > NOSE_DIFF, EIGHT)
    size = np.bincount(lab.ravel(), minlength=n + 1)
    size[0] = 0
    mark = ndi.binary_dilation(lab == size.argmax(), iterations=px(NOSE_DIL_MARK, s))
    alpha = np.clip(diff / NOSE_FULL, 0, 1) * mark
    col = skin + (win - skin) / np.maximum(alpha, 1e-3)[..., None]
    nose = np.zeros_like(face)
    nose[y0:y1, xa:xb, :3] = np.clip(np.where(alpha[..., None] > 0, col, 0) + 0.5, 0, 255).astype(np.uint8)
    nose[y0:y1, xa:xb, 3] = (alpha * face[y0:y1, xa:xb, 3] + 0.5).astype(np.uint8)
    face = face.copy()
    fill = ndi.binary_dilation(mark, iterations=px(NOSE_DIL_FILL, s))
    face[y0:y1, xa:xb, :3][fill] = (skin[fill] + 0.5).astype(np.uint8)
    nx0, nx1, ny0, ny1 = bbox(mark)
    print(f"Nose: window half {half} median {med}, x {nx0 + xa}-{nx1 + xa}, y {ny0 + y0}-{ny1 + y0}, "
          f"{int((alpha > 0).sum())} px; face inpainted ({int(fill.sum())} px)")
    return nose, face


def make_blush(face, masks, cx, y_eye, s):
    """Tile-size RGBA blush layer: see BLUSH_*. masks: eye-white masks (image-left first). s: head px factor."""
    H, W = face.shape[:2]
    half = (np.where(masks[1])[1].mean() - np.where(masks[0])[1].mean()) / 2
    rx, ry, y0 = BLUSH_RX * half, BLUSH_RY * s, y_eye + BLUSH_DY * s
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
    print(f"Blush: centres x {cx - BLUSH_DX * half:.1f} / {cx + BLUSH_DX * half:.1f}, y {y0:.1f}, radii {rx:.1f} x {ry:.1f}, "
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


def fit_iris(master, mask, iris_crop, tag, hs):
    """Fit one iris crop (RGBA uint8, cropped to its bbox) to the eye `mask` (tile-size bool). hs: head px factor."""
    mx0, mx1, my0, my1 = bbox(mask)
    # visible iris in master: clearly darker or more saturated than the pale sclera
    sat, lum = master.max(2) - master.min(2), master.mean(2)
    cand = mask & ((lum < 170) | (sat > 80))
    cand = ndi.binary_closing(cand, iterations=px(FIT_CLOSE, hs)) & mask
    # bbox of the iris blob, ignoring thin lash tails: only columns/rows holding >= 20% of the peak count
    cols, rows = cand.sum(0), cand.sum(1)
    vx0, vx1 = np.where(cols >= 0.2 * cols.max())[0][[0, -1]]
    vy0, vy1 = np.where(rows >= 0.2 * rows.max())[0][[0, -1]]
    tw, tcx, tcy = vx1 - vx0 + 1, (vx0 + vx1 + 1) / 2, (vy0 + vy1 + 1) / 2
    src = premult(iris_crop)
    s0 = tw / iris_crop.shape[1]
    min_px = FIT_MIN_PX * hs * hs

    def err(s, dx, dy):
        win, x0, y0 = warp(src, s, tcx + dx, tcy + dy)
        h, w = win.shape[:2]
        sel = (win[..., 3] > 128) & mask[y0:y0 + h, x0:x0 + w]
        n = int(sel.sum())
        if n < min_px:  # don't let the fit win by sliding the iris out of the eye
            return np.inf, n
        rgb = unpremult(win)[..., :3][sel].astype(np.float32)
        return float(((rgb - master[y0:y0 + h, x0:x0 + w][sel]) ** 2).mean()), n

    best = (np.inf, s0, 0.0, 0.0)
    gy, gx, gs = px(FIT_DY, hs), px(FIT_DX, hs), px(FIT_STEP, hs)
    for k in (0.85, 0.9, 0.95, 1.0, 1.05, 1.1, 1.15):  # coarse grid
        for dy in range(-gy, gy + 1, gs):
            for dx in range(-gx, gx + 1, gs):
                e = err(s0 * k, dx, dy)[0]
                if e < best[0]:
                    best = (e, s0 * k, dx, dy)
    e, s, dx, dy = best
    ds, dp = 0.0125 * s0 * 2, FIT_DP * hs  # pattern search, halving steps when stuck
    while dp > FIT_DP_END * hs:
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


def lid_profile(lash, eye_rect, s):
    """Lower edge of the upper-lash band per column across the eye (head px), so the renderer can clip the eye
    white along the lid. First opaque run from the top of each column (ignores flicks that hang below the band),
    median-smoothed. Returns {x0, dx, y: [...], top} where top is the highest opaque lash pixel over the eye.
    s: head px factor."""
    dx, pad, run = px(LID_DX, s), px(LID_PAD, s), px(LID_RUN, s)
    a = lash[..., 3] >= 128
    xs = np.arange(eye_rect["x"] - pad, eye_rect["x"] + eye_rect["w"] + pad + 1, dx)
    ys = []
    for x in xs:
        rows = np.where(a[:, x])[0]
        if len(rows) == 0:
            ys.append(np.nan)
            continue
        run_end = rows[0]
        while run_end + 1 in set(rows[rows >= run_end][:run]):  # follow the first contiguous run
            run_end += 1
        ys.append(run_end)
    ys = np.array(ys, float)
    good = ~np.isnan(ys)
    ys = np.interp(xs, xs[good], ys[good])
    sm = np.array([np.median(ys[max(i - 2, 0):i + 3]) for i in range(len(ys))])
    top = int(np.where(a[:, xs[0]:xs[-1] + 1].any(1))[0][0])
    return {"x0": int(xs[0]), "dx": dx, "y": [round(float(v), 1) for v in sm], "top": top}


CONTACT_DILATE = 3  # px (x the tile factor): the arm "touches" the body within this distance


def arm_contact(arm, body, sh, hd, k, f):
    """The arm's lowest contact with the body: of the arm's opaque px within CONTACT_DILATE px of the body's alpha, the
    one farthest along the shoulder -> hand axis (tile px; k = (kx, ky), so the projection is the canvas one). The rig keeps
    the arm body-locked down to there and bends it below (web/rig.js ARM_BEND), so no gap opens along the bust."""
    touch = (arm[..., 3] > 0) & ndi.binary_dilation(body[..., 3] > 0, iterations=px(CONTACT_DILATE, f))
    ys, xs = np.where(touch)
    ax, ay = (hd["x"] - sh["x"]) * k[0], (hd["y"] - sh["y"]) * k[1]
    i = np.argmax((xs + 0.5 - sh["x"]) * k[0] * ax + (ys + 0.5 - sh["y"]) * k[1] * ay)
    return {"x": float(xs[i] + 0.5), "y": float(ys[i] + 0.5)}


# ---------- canvas placement, colour, rendering ----------
def to_canvas_pt(t, p):
    return {"x": round(t.kx * p["x"] + t.x, 3), "y": round(t.ky * p["y"] + t.y, 3)}


def to_canvas_rect(t, r):
    return {"x": round(t.kx * r["x"] + t.x, 3), "y": round(t.ky * r["y"] + t.y, 3),
            "w": round(t.kx * r["w"], 3), "h": round(t.ky * r["h"], 3)}


def to_canvas_profile(t, p):
    """Every x (x0, dx) and y (top, bottom, y, collar_y) of a lid / neck profile to canvas units."""
    out = {"x0": round(t.kx * p["x0"] + t.x, 3), "dx": round(t.kx * p["dx"], 3)}
    for k, v in p.items():
        if k in ("top", "bottom", "y", "collar_y"):
            f = lambda y: round(t.ky * y + t.y, 3)
            out[k] = [f(y) for y in v] if isinstance(v, list) else f(v)
    return out


def apply_color(rgba, fit):
    """RGB -> g * RGB + o per channel (levels 0..255), clipped; alpha unchanged."""
    out = rgba.copy()
    for c, (g, o) in enumerate(fit):
        out[..., c] = np.clip(np.round(g * rgba[..., c].astype(np.float32) + o), 0, 255)
    return out


def warp_area(arr, kx, ky, x, y, out_w, out_h):
    """Warp float32 HxWxC (<=4 channels) to an out_w x out_h image: out = k * src + (x, y), pixel-edge coordinates.
    Resize first (INTER_AREA when shrinking), then the sub-pixel translate, so the shrink is alias-free."""
    h, w = arr.shape[:2]
    rw, rh = max(1, round(w * kx)), max(1, round(h * ky))
    r = cv2.resize(arr, (rw, rh), interpolation=cv2.INTER_AREA if max(kx, ky) < 1 else cv2.INTER_LINEAR)
    sx, sy = kx / (rw / w), ky / (rh / h)  # residual scale from rounding rw, rh (~1)
    m = np.array([[sx, 0, x + 0.5 * sx - 0.5], [0, sy, y + 0.5 * sy - 0.5]])  # edge -> pixel-index matrix
    return cv2.warpAffine(r, m, (out_w, out_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def render(parts, hidden, box, scale, bg=GRAY):
    """Composite parts in ORDER over `bg` for canvas box (x0, y0, x1, y1) at `scale` output px per canvas unit, as the
    renderer will: each texture resized to its (w, h) canvas rect at its sub-pixel offset, premultiplied alpha, area
    downscale; irises clipped to their eye white. Returns (uint8 RGB over bg, float alpha 0..1 of the parts)."""
    x0, y0, x1, y1 = box
    ow, oh = round((x1 - x0) * scale), round((y1 - y0) * scale)
    out = np.empty((oh, ow, 3), np.float32)
    out[:] = bg
    alpha = np.zeros((oh, ow), np.float32)
    white_a = {}
    for pid in (p for p in ORDER if p in parts):
        e = parts[pid]
        if pid in hidden or e["x"] + e["w"] <= x0 or e["x"] >= x1 or e["y"] + e["h"] <= y0 or e["y"] >= y1:
            continue
        w = warp_area(e["premult"], e["w"] * scale / e["tw"], e["h"] * scale / e["th"],
                      (e["x"] - x0) * scale, (e["y"] - y0) * scale, ow, oh)
        if pid.startswith("eye_white_"):
            white_a[pid[-1]] = w[..., 3] / 255
        if pid.startswith("iris_"):
            w = w * white_a[pid[-1]][..., None]
        a = w[..., 3:4] / 255
        out = w[..., :3] + (1 - a) * out
        alpha = a[..., 0] + (1 - a[..., 0]) * alpha
    return np.clip(out + 0.5, 0, 255).astype(np.uint8), alpha


def foreground(img):
    """True where a pixel is farther than 12 levels from the border median colour (specks < 100 px dropped, holes filled)."""
    b = 8
    ring = np.concatenate([img[:b].reshape(-1, 3), img[-b:].reshape(-1, 3), img[:, :b].reshape(-1, 3),
                           img[:, -b:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    fg = np.abs(img.astype(np.int16) - bg).max(axis=2) > 12
    lab, n = ndi.label(fg)
    sizes = ndi.sum(fg, lab, np.arange(1, n + 1))
    return ndi.binary_fill_holes(np.isin(lab, 1 + np.nonzero(sizes >= 100)[0]))


def tile_composite(manifest, parts, tile, T, size, occlude=False):
    """Re-composite one tile's parts in tile space: the manifest rect through the inverse tile transform (state-only
    and generated parts left out). With occlude, parts of the other tiles drawn later in ORDER are warped into this tile's
    space and cut the composite away where they cover it, so what is left is what stays visible on the canvas.
    Returns (float RGB over black, premultiplied; alpha 0..1)."""
    t = T[tile]
    h, w = size
    out = np.zeros((h, w, 3), np.float32)
    alpha = np.zeros((h, w), np.float32)
    white_a = {}
    for pid in (p for p in ORDER if p in parts):
        e = parts[pid]
        if pid in STATE_PARTS or (e["tile"] != tile and not occlude):
            continue
        if e["tile"] != tile:  # another tile's part in front of (or behind) this tile: its alpha, in this tile's texels
            f = warp_area(e["premult"][..., 3] / 255, e["w"] / e["tw"] / t.kx, e["h"] / e["th"] / t.ky,
                          (e["x"] - t.x) / t.kx, (e["y"] - t.y) / t.ky, w, h)
            out, alpha = out * (1 - f[..., None]), alpha * (1 - f)
            continue
        tx, ty = (e["x"] - t.x) / t.kx, (e["y"] - t.y) / t.ky
        x0, y0 = int(round(tx)), int(round(ty))
        assert abs(tx - x0) < 0.01 and abs(ty - y0) < 0.01, f"{pid}: manifest offset is not a whole texel ({tx}, {ty})"
        p = e["premult"]
        full = np.zeros((h, w, 4), np.float32)
        full[y0:y0 + p.shape[0], x0:x0 + p.shape[1]] = p
        if pid.startswith("eye_white_"):
            white_a[pid[-1]] = full[..., 3] / 255
        if pid.startswith("iris_"):
            full = full * white_a[pid[-1]][..., None]
        a = full[..., 3:4] / 255
        out = full[..., :3] + (1 - a) * out
        alpha = a[..., 0] + (1 - a[..., 0]) * alpha
    return out, alpha


def main():
    tiles, _ = layout(RAW)
    tiled = "master" not in tiles
    master = np.array(Image.open(master_path()).convert("RGB"))
    if tiled:
        tp = ROOT / "assets/tiles.json"
        if not tp.exists():
            sys.exit("assets/raw holds tiles but there is no assets/tiles.json: run uv run tools/assemble_tiles.py first")
        tj = json.loads(tp.read_text())
        cs, CW, CH = tj["canvas_scale"], tj["canvas"]["w"], tj["canvas"]["h"]
        T = {k: SimpleNamespace(**v) for k, v in tj["tiles"].items()}
        TH, TT, TL = "head", "torso", "legs"  # the tiles holding the head / torso / legs layers
    else:  # bust-up: the master is the one tile, identity transform
        cs, CW, CH = 1, master.shape[1], master.shape[0]
        T = {"master": SimpleNamespace(file=master_path().name, size=[CW, CH], kx=1.0, ky=1.0, x=0.0, y=0.0,
                                       color=[[1.0, 0.0]] * 3)}
        TH = TT = TL = "master"
    tile_of = {n: t for t, names in tiles.items() for n in names}
    present = [n for names in tiles.values() for n in names if find(RAW, n)]
    missing = [n for n in tile_of if n not in present and n not in OPTIONAL]
    if missing:
        sys.exit(f"missing layers in assets/raw: {', '.join(missing)} (uv run tools/check_layers.py)")
    tile_rgb = {k: np.array(Image.open(RAW / t.file).convert("RGB")) for k, t in T.items()}
    for k, t in T.items():
        assert tile_rgb[k].shape[1::-1] == tuple(t.size), f"{k}: tile image size {tile_rgb[k].shape[1::-1]} != {t.size}"
    head = tile_rgb[TH].astype(np.float32)  # the head tile plays the role of the template's "master"
    print(f"{'Full-body tiles' if tiled else 'Bust-up (master only)'}: layers {', '.join(present)}")

    # pixel-constant factors: HEAD_S from the eye-white pair width (preliminary clean, quiet), torso / legs from the scales
    pair = bbox(clean("eye_whites", load("eye_whites"), 1.0, quiet=True)[..., 3] > 0)
    pair_w = pair[1] - pair[0] + 1
    HEAD_S = pair_w / EYE_PAIR_REF
    F = {k: HEAD_S if k == TH else HEAD_S * T[TH].kx / t.kx for k, t in T.items()}
    print(f"Eye-white pair spans {pair_w} px (reference {EYE_PAIR_REF}) -> HEAD_S = {HEAD_S:.4f}")
    print("Pixel-constant factors: " + ", ".join(f"{k} x{v:.4f}" for k, v in F.items())
          + (f"  (torso/legs = HEAD_S * head_kx {T[TH].kx} / tile_kx)" if tiled else ""))
    hs, ts = F[TH], F[TT]

    print("Alpha cleanup")
    raw = {n: clean(n, load(n), F[tile_of[n]]) for n in present}
    if "monocle" in raw:
        print("Monocle lens")
        lens = lens_alpha(raw["monocle"])
        if lens:
            print(f"  measured flat lens alpha {lens[0]} (template glasses value was {GLASSES_ALPHA})")
            raw["monocle"] = unhaze_lens(raw["monocle"], lens[0], lens[2], "monocle")
        else:
            print("  no flat lens fill found in the monocle: lens unhaze skipped")
    if "glasses" in raw:
        raw["glasses"] = unhaze_lens(raw["glasses"], GLASSES_ALPHA, None, "glasses")

    # face: clear the bald skull where the head tile shows hair (above the eyebrows)
    H, W = head.shape[:2]
    face = raw["face"]
    fx0, fx1, fy0, fy1 = bbox(face[..., 3] > 0)  # face geometry as drawn, before the crown fix
    cx = (fx0 + fx1) / 2
    brow_top = bbox(raw["eyebrows"][..., 3] > 0)[2]
    reg = (face[..., 3] > 0) & (np.arange(H)[:, None] < brow_top)
    crown = reg & ((head[..., 0] - head[..., 2]) < 20)  # skin is warm (R >> B); the purple hair is not
    face[..., 3][crown] = 0
    print(f"Crown fix: cleared {crown.sum()} face px above y={brow_top} (eyebrow top) where the head tile is not skin")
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
        irises[tag] = fit_iris(head, mask, crop, "iris_" + tag, hs)

    # collect final tile-space layers
    full = {n: raw[n] for n in WHOLE if n in raw}
    bx0, bx1, by0, by1 = bbox(raw["body"][..., 3] > 0)
    bcx = (bx0 + bx1) / 2  # arms split at the body's center line (torso space)
    print(f"Split paired parts at the center line (head x = {cx}" + (f", arms x = {bcx})" if "arms" in raw else ")"))
    for name, base in SPLIT.items():
        if name not in raw:
            continue
        if name == "irises":
            full.update({"iris_r": irises["r"], "iris_l": irises["l"]})
            continue
        for side, img in split_pair(name, raw[name], bcx if name == "arms" else cx).items():
            full[f"{base}_{side}"] = img
    for tag, mask in zip(("r", "l"), masks):  # the center-line split must agree with the eye components
        assert (full[f"eye_white_{tag}"][..., 3][mask] >= STROKE_ALPHA).all(), f"eye_white_{tag} split mismatch"
    for tag, mask in zip(("r", "l"), masks):  # eyelid art -> crease / lash_upper / lash_lower
        ex0, ex1, ey0, ey1 = bbox(mask)
        eb = bbox(full[f"eyebrow_{tag}"][..., 3] > 0)
        rc = {"x": ex0, "y": ey0, "w": ex1 - ex0 + 1, "h": ey1 - ey0 + 1}
        full.update(split_lid(tag, full.pop(f"lid_{tag}"), rc, eb))
    full["neck"], full["body"], neck_profile = split_neck(full["body"], ts)
    eye_bottom = max(bbox(m)[3] for m in masks)
    mouth_top = bbox(full["mouth_closed"][..., 3] > 0)[2]
    full["nose"], full["face"] = split_nose(full["face"], cx, eye_bottom + 1, mouth_top, hs)
    full["cheek"] = make_blush(full["face"], masks, cx, eye_bottom, hs)
    if "monocle" in full:
        full["monocle"], full["monocle_chain"], chain_root = split_monocle(full["monocle"], hs)
    assert set(full) <= set(ORDER), set(full) - set(ORDER)
    order = [pid for pid in ORDER if pid in full]
    part_tile = {pid: tile_of.get(pid, TT if pid.startswith(("neck", "arm_")) else TH) for pid in order}

    def stacked(seq):
        """For each part of seq: (id, alpha of the parts before it in seq at rest, in its tile's px). A generator: each part
        is added after the caller has seen it, so a part the caller changes counts as changed."""
        keep = {k: np.ones(tile_rgb[k].shape[:2], np.float32) for k in T}  # per tile: 1 - alpha of the parts so far
        for pid in seq:
            yield pid, 1 - keep[part_tile[pid]]
            t, a = T[part_tile[pid]], full[pid][..., 3].astype(np.float32) / 255
            for k, u in T.items():  # this part's alpha in every tile's px (canvas = k * tile + offset)
                keep[k] *= 1 - (a if k == part_tile[pid] else np.clip(warp_area(
                    a, t.kx / u.kx, t.ky / u.ky, (t.x - u.x) / u.kx, (t.y - u.y) / u.ky, *keep[k].shape[::-1]), 0, 1))

    print("Hidden cut edges (tools/check_cuts.py): under-paint what the parts above cover at rest")
    shown = [pid for pid in order if pid not in STATE_PARTS]
    under = {pid: np.round(u * 255).astype(np.uint8) for pid, u in stacked(shown)}  # the parts drawn below, as drawn
    for pid, cover in stacked(shown[::-1]):  # top-down: cover = the parts drawn above
        if pid not in NO_UNDERPAINT:
            full[pid], _ = underpaint_cuts(full[pid], cover, under.pop(pid), F[part_tile[pid]], pid)

    # anchors: computed in each part's tile space (px), then converted to canvas units
    def rect(m):
        x0, x1, y0, y1 = bbox(m)
        return {"x": int(x0), "y": int(y0), "w": int(x1 - x0 + 1), "h": int(y1 - y0 + 1)}

    def centroid(m):
        ys, xs = np.where(m)
        return {"x": float(xs.mean() + 0.5), "y": float(ys.mean() + 0.5)}

    def band(name, top):
        """Centroid of the first 5% (top) or last 10% (bottom) of rows of a part's alpha bbox."""
        m = full[name][..., 3] > 0
        y0, y1 = bbox(m)[2:]
        h = y1 - y0 + 1
        rows = np.arange(m.shape[0])[:, None]
        return centroid(m & ((rows < y0 + 0.05 * h) if top else (rows >= y1 + 1 - 0.10 * h)))

    bb = lambda n: bbox(full[n][..., 3] > 0)
    bx0, bx1, by0, by1 = bb("body")
    hx0, hx1, hy0, hy1 = bb("hair_back")
    th, tt = T[TH], T[TT]
    has = lambda *ns: all(n in full for n in ns)  # noqa: E731
    sk = has("skirt") and bb("skirt")
    lg = has("legs") and bb("legs")
    arm_rl = has("arm_r", "arm_l")
    anchors = {
        "eye_l": to_canvas_pt(th, centroid(masks[1])), "eye_r": to_canvas_pt(th, centroid(masks[0])),
        "eye_l_rect": to_canvas_rect(th, rect(masks[1])), "eye_r_rect": to_canvas_rect(th, rect(masks[0])),
        "lid_l": to_canvas_profile(th, lid_profile(full["lash_upper_l"], rect(masks[1]), hs)),
        "lid_r": to_canvas_profile(th, lid_profile(full["lash_upper_r"], rect(masks[0]), hs)),
        "mouth": to_canvas_pt(th, centroid(full["mouth_closed"][..., 3] > 0)),
        "face_center": to_canvas_pt(th, {"x": (fx0 + fx1 + 1) / 2, "y": (fy0 + fy1 + 1) / 2}),
        "neck": to_canvas_pt(th, {"x": (fx0 + fx1 + 1) / 2, "y": fy1 + 1}),
        "head_top": to_canvas_pt(th, {"x": (hx0 + hx1 + 1) / 2, "y": hy0}),
        "body_center": to_canvas_pt(tt, {"x": (bx0 + bx1 + 1) / 2, "y": (by0 + by1 + 1) / 2}),
        "neck_profile": to_canvas_profile(tt, neck_profile),  # per column: neck top y, y where the bottom fade starts
        "nose": to_canvas_pt(th, centroid(full["nose"][..., 3] > 64)),
        # body rig (the optional parts' anchors only when the part exists)
        "waist": to_canvas_pt(tt, {"x": (bx0 + bx1 + 1) / 2, "y": by1 + 1}),
        **({"chain_root": to_canvas_pt(th, chain_root)} if has("monocle") else {}),
        **({"hip": to_canvas_pt(tt, {"x": (sk[0] + sk[1] + 1) / 2, "y": sk[2]})} if sk else {}),
        **({"shoulder_r": to_canvas_pt(tt, band("arm_r", True)), "shoulder_l": to_canvas_pt(tt, band("arm_l", True)),
            "hand_r": to_canvas_pt(tt, band("arm_r", False)), "hand_l": to_canvas_pt(tt, band("arm_l", False)),
            **{f"arm_contact_{s}": to_canvas_pt(tt, arm_contact(full[f"arm_{s}"], full["body"], band(f"arm_{s}", True),
                                                                band(f"arm_{s}", False), (tt.kx, tt.ky), ts))
               for s in "rl"}} if arm_rl else {}),
        **({"feet": to_canvas_pt(T[TL], {"x": (lg[0] + lg[1] + 1) / 2, "y": lg[3] + 1})} if lg else {}),
        **({"arm_r_rect": to_canvas_rect(tt, rect(full["arm_r"][..., 3] > 0)),
            "arm_l_rect": to_canvas_rect(tt, rect(full["arm_l"][..., 3] > 0))} if arm_rl else {}),
        **({"skirt_rect": to_canvas_rect(tt, rect(full["skirt"][..., 3] > 0))} if sk else {}),
        **({"legs_rect": to_canvas_rect(T[TL], rect(full["legs"][..., 3] > 0))} if lg else {}),
        "body_rect": to_canvas_rect(tt, rect(full["body"][..., 3] > 0)),
    }

    # crop to alpha bbox + padding, apply the tile's colour fit, write parts, build manifest
    PARTS.mkdir(parents=True, exist_ok=True)
    for old in PARTS.glob("*.png"):
        old.unlink()
    parts, manifest = {}, []
    for pid in order:
        tile = part_tile[pid]
        t = T[tile]
        h_t, w_t = full[pid].shape[:2]
        pad = px(PAD, F[tile])
        x0, x1, y0, y1 = bb(pid)
        x0, y0, x1, y1 = max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, w_t - 1), min(y1 + pad, h_t - 1)
        crop = apply_color(np.ascontiguousarray(full[pid][y0:y1 + 1, x0:x1 + 1]), t.color)
        Image.fromarray(crop).save(PARTS / f"{pid}.png", optimize=True)
        tw, thh = int(x1 - x0 + 1), int(y1 - y0 + 1)
        entry = {"id": pid, "file": f"parts/{pid}.png", "tile": tile,
                 "x": round(t.kx * x0 + t.x, 3), "y": round(t.ky * y0 + t.y, 3),
                 "w": round(t.kx * tw, 3), "h": round(t.ky * thh, 3), "tw": tw, "th": thh}
        if pid.startswith("iris_"):
            entry["clip"] = "eye_white_" + pid[-1]  # draw only inside this part's alpha
        manifest.append(entry)
        parts[pid] = {**entry, "premult": premult(crop)}
    (ROOT / "assets/model.json").write_text(
        json.dumps({"canvas": {"w": CW, "h": CH}, "parts": manifest, "anchors": anchors}, indent=2) + "\n")
    print(f"Wrote {len(manifest)} parts + model.json")
    for e in manifest:  # every texture keeps its tile's native density
        t = T[e["tile"]]
        assert Image.open(ROOT / "assets" / e["file"]).size == (e["tw"], e["th"]), f"{e['id']}: PNG size != (tw, th)"
        assert abs(e["w"] / e["tw"] - t.kx) < 1e-3 and abs(e["h"] / e["th"] - t.ky) < 1e-3, f"{e['id']}: w/tw, h/th != tile k"
    print(f"Checked {len(manifest)} parts: PNG size == (tw, th), w/tw == kx, h/th == ky (tolerance 1e-3)")

    # preview. Row 1 (master scale): master | open state | eyes closed + mouth open. Row 2 (canvas res, tiled art only):
    # head tile | the same two on the head.
    open_eye = {f"{n}_{t}" for n in ("eye_white", "iris") + LID_PARTS for t in "lr"}
    hide_open = {"eye_closed_l", "eye_closed_r", "mouth_open", "cheek"}  # cheek: ParamCheek = 0
    hide_closed = open_eye | {"mouth_closed", "cheek"}
    s1 = 1 / cs
    full_box = (0, 0, CW, CH)
    r1_open, r1_cover = render(parts, hide_open, full_box, s1)
    r1_closed, _ = render(parts, hide_closed, full_box, s1)
    W1, H1, gap = master.shape[1], master.shape[0], 10
    if tiled:
        m = 60  # canvas units of margin around hair_back
        hb = parts["hair_back"]
        box = (int(hb["x"] - m), int(hb["y"] - m), int(np.ceil(hb["x"] + hb["w"] + m)),
               int(np.ceil(hb["y"] + hb["h"] + m)))
        bw, bh = box[2] - box[0], box[3] - box[1]
        r2_open, _ = render(parts, hide_open, box, 1.0)
        r2_closed, _ = render(parts, hide_closed, box, 1.0)
        tile_alpha = np.ones(head.shape[:2] + (1,), np.float32)
        tile_w = warp_area(np.concatenate([head, tile_alpha], 2), th.kx, th.ky, th.x - box[0], th.y - box[1], bw, bh)
        r2_tile = np.clip(tile_w[..., :3] + (1 - tile_w[..., 3:4]) * np.array(GRAY, np.float32) + 0.5, 0,
                          255).astype(np.uint8)
        sc2 = min(1.0, (3 * W1 + 2 * gap) / (3 * bw + 2 * gap))
        pw, ph = round(bw * sc2), round(bh * sc2)
        assert ph >= 1000, f"row 2 would be only {ph}px tall"
    sheet = Image.new("RGB", (3 * W1 + 2 * gap, H1 + (gap + ph if tiled else 0)), (255, 255, 255))
    for i, im in enumerate((master, r1_open, r1_closed)):
        assert im.shape == master.shape, f"row 1 panel {im.shape} != master {master.shape}"
        sheet.paste(Image.fromarray(im), (i * (W1 + gap), 0))
    if tiled:
        for i, im in enumerate((r2_tile, r2_open, r2_closed)):
            im = cv2.resize(im, (pw, ph), interpolation=cv2.INTER_AREA) if sc2 < 1 else im
            sheet.paste(Image.fromarray(im), (i * (pw + gap), H1 + gap))
    sheet.save(ROOT / "assets/preview.png")
    print(f"Preview: row 1 at master scale ({W1}x{H1} panels, canvas / {cs})"
          + (f", row 2 canvas box x {box[0]}-{box[2]} y {box[1]}-{box[3]} ({bw}x{bh}) at x{sc2:.3f} -> panels {pw}x{ph}"
             if tiled else "") + f"; sheet {sheet.size[0]}x{sheet.size[1]}")

    # (a) per tile: re-composite the tile's parts in tile space (inverse transform) vs the tile image
    print("Metric (a): tile-space re-composite of the saved parts (manifest rect through the inverse tile transform) vs the "
          "tile image, mean abs RGB diff over covered px (alpha >= 0.99); cheek / eye_closed / mouth_open excluded")
    for k, t in T.items():
        ref = tile_rgb[k].astype(np.float32)
        fitted = np.stack([np.clip(g * ref[..., c] + o, 0, 255) for c, (g, o) in enumerate(t.color)], -1)
        for label, occlude in (("own parts only", False), ("minus px hidden behind other tiles' parts", True))[:1 + tiled]:
            comp, alpha = tile_composite(manifest, parts, k, T, ref.shape[:2], occlude)
            cov = alpha >= 0.99
            rgb = comp / np.maximum(alpha, 1e-6)[..., None]
            d_raw, d_fit = np.abs(rgb - ref).mean(2)[cov].mean(), np.abs(rgb - fitted).mean(2)[cov].mean()
            print(f"  {k:5s} {label:42s}: {d_raw:.2f} vs tile as is | {d_fit:.2f} vs tile with its colour fit applied "
                  f"(shift alone {np.abs(fitted - ref).mean(2)[cov].mean():.2f}) | {int(cov.sum())} px")
    # (b) assembled canvas at master size vs master.jpeg over the figure
    fg = foreground(master)
    diff = np.abs(r1_open.astype(np.float32) - master.astype(np.float32)).mean(2)
    cov = r1_cover >= 0.99
    print(f"Metric (b): canvas at master size ({W1}x{H1}) vs the master, mean abs RGB diff: "
          f"{diff[fg].mean():.2f} over the figure foreground ({int(fg.sum())} px, uncovered ones count as {GRAY} grey), "
          f"{diff[fg & cov].mean():.2f} over foreground covered by parts ({int((fg & cov).sum())} px)")
    # (c) the alignment metric of the bust-up template: head region (hair_back's alpha bbox, master px) at master size
    r = to_canvas_rect(th, {"x": hx0, "y": hy0, "w": hx1 - hx0 + 1, "h": hy1 - hy0 + 1})
    x0, y0 = int(round(r["x"] / cs)), int(round(r["y"] / cs))
    x1, y1 = int(round((r["x"] + r["w"]) / cs)) - 1, int(round((r["y"] + r["h"]) / cs)) - 1
    box = diff[y0:y1 + 1, x0:x1 + 1]
    print(f"Head region (x {x0}-{x1}, y {y0}-{y1}) mean abs RGB diff, master vs canvas at master size: "
          f"{box.mean():.2f} over the whole box, {box[r1_cover[y0:y1 + 1, x0:x1 + 1] > 0].mean():.2f} over covered pixels")


if __name__ == "__main__":
    main()
