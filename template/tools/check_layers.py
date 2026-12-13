# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""QA for AI-generated art layers against their reference image, before slicing.

Run from anywhere:  uv run tools/check_layers.py [RAW_DIR]     (default: assets/raw)
RAW_DIR is one flat folder with the layer PNGs, each an edit of its reference image. Two layouts:
- bust-up (no *_tile.* file): one reference, master.png/.jpg/.jpeg (IMAGE 1), and LAYERS numbered as images 2-14 of
  prompts/avatar.md's fast path (full-body-only parts present in RAW_DIR follow from 15);
- full-body tiles (prompts/fullbody.md): a reference per tile (head_tile, torso_tile, legs_tile as .png/.jpg/.jpeg;
  labelled H1, T1, L1) and the TILES layers of each, checked tile by tile.
Checks size, real transparency and position: cut layers must match their reference, drawn layers must sit on an anchor.
Prints one line per layer (per tile, under a header), a Gemini fix-up message for REDO layers, and writes
RAW_DIR.parent / "layer_check.png" (bust-up) or "layer_check_<tile>.png" per tile. Exit 0 if no REDO or MISSING
(CHECK does not fail it), 1 otherwise (a tile with no reference counts as failing, unless all its layers are optional
and absent). Never writes inside RAW_DIR.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parents[1]
LAYERS = ("hair_back hair_side hair_front face body eye_whites irises eyelids_open eyes_closed_neutral "
          "eyebrows mouth_closed mouth_open glasses").split()  # bust-up one-shot image order: image number = index + 2
TILES = {"head": ("hair_back hair_side hair_front ahoge face eye_whites irises eyelids_open eyes_closed_neutral eyebrows "
                  "mouth_closed mouth_open hairpin monocle glasses").split(),
         "torso": "body arms skirt".split(), "legs": ["legs"]}
PREFIX = {"head": "H", "torso": "T", "legs": "L"}  # layer i of a tile is f"{prefix}{i + 2}"; its reference is f"{prefix}1"
EXT = ("png", "jpg", "jpeg")
ALL = [n for names in TILES.values() for n in names]
EXTRA = [n for n in ALL if n not in LAYERS]  # parts the bust-up prompt doesn't make; checked there only when present
OPTIONAL = {"glasses", "ahoge", "hairpin", "monocle", "arms", "skirt", "legs"}
ALIAS = {"eyes_closed_neutral": "eyes_closed"}
CUT = set("hair_back hair_side hair_front ahoge face body arms skirt legs irises eyelids_open eyebrows mouth_closed "
          "hairpin monocle glasses".split())
MOSTLY_HIDDEN = {"face", "legs"}  # mostly painted in under hair / skirt, so fewer pixels can match the reference
ANCHORS = {"eye_whites": ("irises", "eyelids_open", "glasses"), "eyes_closed_neutral": ("irises", "eyelids_open", "glasses"),
           "mouth_open": ("mouth_closed",)}
COMPOSITE = ("hair_back legs skirt body arms face eye_whites irises eyelids_open eyebrows mouth_closed glasses "
             "hair_side hair_front monocle hairpin ahoge").split()
KNOWN = ({f"{n}.png" for n in ALL} | {"eyes_closed.png", ".gitkeep"} | {f"master.{e}" for e in EXT}
         | {f"{t}_tile.{e}" for t in TILES for e in EXT})


def tile_ref(raw, tile):
    """The tile's reference image: <tile>_tile.png, .jpg or .jpeg (master.* for the bust-up tile "master"), or None."""
    stem = "master" if tile == "master" else f"{tile}_tile"
    return next((p for p in (raw / f"{stem}.{e}" for e in EXT) if p.exists()), None)


def layout(raw):
    """({tile: layer names}, {tile: label prefix}): TILES when RAW_DIR holds any <tile>_tile.*, else one tile "master"
    with LAYERS + the EXTRA parts present, numbered like prompts/avatar.md (no prefix)."""
    if any(tile_ref(raw, t) for t in TILES):
        return TILES, PREFIX
    return {"master": LAYERS + [n for n in EXTRA if find(raw, n)]}, {"master": ""}


def find(raw, name):
    """The layer's file or None. eyes_closed.png is accepted in place of eyes_closed_neutral.png."""
    return next((raw / f"{c}.png" for c in (name, ALIAS.get(name)) if c and (raw / f"{c}.png").exists()), None)


def load(path, ref):
    """Layer as a reference-size RGBA array. A size mismatch is returned as a reason and the copy is resized (LANCZOS)."""
    img, reasons = Image.open(path).convert("RGBA"), []
    if img.size != ref.size:
        reasons.append(f"size {img.size[0]}x{img.size[1]} ≠ reference {ref.size[0]}x{ref.size[1]} "
                       "(download full size; every file must match its tile's reference)")
        img = img.resize(ref.size, Image.LANCZOS)
    return np.array(img), reasons


def bbox(op):
    ys, xs = np.nonzero(op)
    return xs.min(), xs.max(), ys.min(), ys.max()


def join_and(items):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def sheet(info, ref, raw, tile, layers, ref_label):
    """Top row: reference | composite | |composite - reference| x3. Below: every layer on gray. Returns the path."""
    W, H = ref.size
    comp = Image.new("RGBA", ref.size, (255, 255, 255, 255))
    for n in (c for c in COMPOSITE if c in layers):
        if "rgba" in info[n]:
            comp.alpha_composite(Image.fromarray(info[n]["rgba"]))
    diff = np.clip(np.abs(np.asarray(comp.convert("RGB"), np.float32) - np.asarray(ref, np.float32)) * 3, 0, 255)
    top = [ref, comp.convert("RGB"), Image.fromarray(diff.astype(np.uint8))]
    TW, GW, COLS = 780, 200, 8
    th, gh = round(TW * H / W), round(GW * H / W)
    gy = 18 + th + 14  # grid top
    rows = -(-len(layers) // COLS)
    sh = Image.new("RGB", (3 * TW + 20, gy + rows * (gh + 24)), (255, 255, 255))
    d = ImageDraw.Draw(sh)
    for i, (im, lab) in enumerate(zip(top, (ref_label, "composite", "|composite - reference| x3"))):
        d.text((i * (TW + 10) + 4, 4), lab, fill=(0, 0, 0))
        sh.paste(im.resize((TW, th), Image.LANCZOS), (i * (TW + 10), 18))
    for i, n in enumerate(layers):
        e = info[n]
        x, y = (i % COLS) * (GW + 10), gy + (i // COLS) * (gh + 24)
        tile_img = Image.new("RGBA", (GW, gh), (200, 200, 200, 255))
        if "rgba" in e:
            tile_img.alpha_composite(Image.fromarray(e["rgba"]).resize((GW, gh), Image.LANCZOS))
        sh.paste(tile_img.convert("RGB"), (x, y + 16))
        d.text((x + 2, y + 2), f"{n} {e['status']}", fill=(0, 0, 0))
    out = raw.parent / ("layer_check.png" if tile == "master" else f"layer_check_{tile}.png")
    sh.save(out)
    return out


def main():
    raw = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "assets/raw"
    ignored = sorted(p.name for p in raw.iterdir() if p.is_file() and p.name not in KNOWN)
    bad, small, msgs = False, [], []
    tiles, prefix = layout(raw)
    for tile, layers in tiles.items():
        pre = prefix[tile]
        rp = tile_ref(raw, tile)
        if rp is None and tile == "master":
            sys.exit(f"no master.png/.jpg/.jpeg in {raw}")
        if rp is None:
            if all(n in OPTIONAL and not find(raw, n) for n in layers):
                continue
            print(f"{tile}: no {tile}_tile.png/.jpg/.jpeg")
            bad = True
            continue
        ref = Image.open(rp).convert("RGB")
        ref_label = f"{pre}1" if pre else "IMAGE 1"  # bust-up: the fast-path prompt's names
        ref_name = f"{pre}1 ({rp.name})" if pre else ref_label
        if pre:
            print(f"\n== {tile}: {rp.name} {ref.size[0]}x{ref.size[1]} ==")
        rgb = np.asarray(ref, dtype=np.float32)
        info = {}
        for i, name in enumerate(layers):  # pass 1: alpha, and position against the reference for cut layers
            p = find(raw, name)
            e = info[name] = {"label": f"{pre}{i + 2}", "file": p.name if p else f"{name}.png", "reasons": []}
            if p is None:
                e["status"] = "-" if name in OPTIONAL else "MISSING"
                continue
            e["rgba"], e["reasons"] = load(p, ref)
            alpha = e["rgba"][..., 3]
            if alpha.min() > 0 or (alpha < 10).mean() < 0.05:
                e["reasons"].append("no real transparency (white or drawn checkerboard background)")
            op = alpha > 200
            if not op.any():
                e["reasons"].append("empty")
                continue
            e["box"] = bbox(op)
            if name in CUT:
                d = np.abs(e["rgba"][..., :3].astype(np.float32) - rgb).mean(axis=2)
                e["match"] = (ndi.minimum_filter(d, size=5)[op] < 30).mean()
                e["cut_ok"] = e["match"] >= (0.35 if name in MOSTLY_HIDDEN else 0.6)
                if not e["cut_ok"]:
                    e["reasons"].append(f"only {e['match'] * 100:.0f}% of its pixels match {ref_label} (misplaced, resized or redrawn)")
        for name in ANCHORS:  # pass 2: drawn layers against the first anchor that passed its own check
            e = info.get(name)
            if e is None or "box" not in e:
                continue
            anchor = next((a for a in ANCHORS[name] if info.get(a, {}).get("cut_ok")), None)
            if anchor is None:
                e["check"] = True
                continue
            ax0, ax1, ay0, ay1 = info[anchor]["box"]
            x0, x1, y0, y1 = e["box"]
            aw, ah = ax1 - ax0 + 1, ay1 - ay0 + 1
            cx, cy, acx, acy = (x0 + x1) / 2, (y0 + y1) / 2, (ax0 + ax1) / 2, (ay0 + ay1) / 2
            e["anchor"], e["ratio"] = anchor, (x1 - x0 + 1) / aw
            dx, dy = round(cx - acx), round(cy - acy)
            s = max(aw, ah) / 2  # slack from the larger side: a closed mouth is a thin line, the open one drops below it
            inside = ax0 - s <= cx <= ax1 + s and ay0 - s <= cy <= ay1 + s
            if not inside or not 0.5 <= e["ratio"] <= 2.0:
                alab = info[anchor]["label"] if pre else f"image {info[anchor]['label']}"
                msg = (f"drawn {e['ratio']:.1f}× the width of the {anchor.replace('_', ' ')} ({alab})"
                       f" and {abs(dy)} px {'below' if dy > 0 else 'above'} them")
                if abs(dx) > s:
                    msg += f", {abs(dx)} px to the {'right' if dx > 0 else 'left'}"
                e["reasons"].append(msg)
        for e in info.values():
            if "status" not in e:
                e["status"] = "REDO" if e["reasons"] else "CHECK" if e.get("check") else "OK"
        for name, e in info.items():
            if e["status"] == "-":
                print(f"  -       {name:<20}not present (optional)")
                continue
            parts = [f"match {e['match']:.2f}"] if "match" in e else []
            if "anchor" in e:
                parts.append(f"ratio {e['ratio']:.1f}  anchor {e['anchor']}")
            if e.get("check"):
                parts.append("no passing anchor; inspect the sheet")
            if "box" in e:
                x0, x1, y0, y1 = e["box"]
                parts.append(f"bbox x{x0}-{x1} y{y0}-{y1}")
            parts = ["not found"] if e["status"] == "MISSING" else parts + e["reasons"]
            print(f"  {e['status']:<8}{name:<20}{'  '.join(parts)}")
        print(f"sheet: {sheet(info, ref, raw, tile, layers, f'{ref_label} {rp.stem}')}")
        bad = bad or any(e["status"] in ("REDO", "MISSING") for e in info.values())
        small += [e["file"] for e in info.values() if e["reasons"] and e["reasons"][0].startswith("size ")]
        msgs += [f"Image {e['label']} ({e['file']}) is missing; generate it." for e in info.values() if e["status"] == "MISSING"]
        redo = [e for e in info.values() if e["status"] == "REDO" and any(not r.startswith("size ") for r in e["reasons"])]
        if redo:
            refs = [f"{e['label']} ({e['file']})" for e in redo]
            why = "; ".join(f"{e['label']}: {r}" for e in redo for r in e["reasons"] if not r.startswith("size "))
            many = len(refs) > 1
            subj, verb, pick = ("Images", "don't", "those as edits") if many else ("Image", "doesn't", "that one as an edit")
            msgs.append(f"{subj} {join_and(refs)} {verb} line up with {ref_name} ({why}). Redo only {pick} of {ref_name}: "
                        f"each part must have exactly the size and pixel position it has in {ref_label}. "
                        "Same rules as before: transparent background, one part per image, filename in the text above each image.")
    if ignored:
        print(f"\nignored: {', '.join(ignored)}")
    if small:  # not Gemini's fault: a share page or preview serves a smaller copy
        print(f"\nRe-download {join_and(small)} at full size from the chat (not a share link).")
    if msgs:
        print("\nPaste into the same Gemini chat:\n" + "\n".join(msgs))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
