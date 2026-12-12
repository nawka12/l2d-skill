# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""QA for AI-generated art layers against the master image (IMAGE 1), before slicing.

Run from anywhere:  uv run tools/check_layers.py [RAW_DIR]     (default: assets/raw)
Checks size, real transparency and position: cut layers must match IMAGE 1, drawn layers must sit on an anchor.
Prints one line per layer plus a Gemini fix-up message for REDO layers, and writes RAW_DIR.parent / "layer_check.png".
Exit 0 if every layer is OK (CHECK does not fail it), 1 otherwise. Never writes inside RAW_DIR.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parents[1]
LAYERS = ("hair_back hair_side hair_front face body eye_whites irises eyelids_open eyes_closed_neutral "
          "eyebrows mouth_closed mouth_open glasses").split()  # one-shot image order: image number = index + 2
OPTIONAL = {"glasses"}
ALIAS = {"eyes_closed_neutral": "eyes_closed"}
CUT = set("hair_back hair_side hair_front face body irises eyelids_open eyebrows mouth_closed glasses".split())
ANCHORS = {"eye_whites": ("irises", "eyelids_open", "glasses"), "eyes_closed_neutral": ("irises", "eyelids_open", "glasses"),
           "mouth_open": ("mouth_closed",)}
COMPOSITE = "hair_back body face eye_whites irises eyelids_open eyebrows mouth_closed hair_side hair_front glasses".split()
KNOWN = {f"{n}.png" for n in LAYERS} | {"eyes_closed.png", "master.png"}


def master_path(raw):
    """The master image as downloaded: master.png, .jpg or .jpeg."""
    return next((p for p in (raw / f"master.{e}" for e in ("png", "jpg", "jpeg")) if p.exists()), None)


def find(raw, name):
    """The layer's file or None. eyes_closed.png is accepted in place of eyes_closed_neutral.png."""
    return next((raw / f"{c}.png" for c in (name, ALIAS.get(name)) if c and (raw / f"{c}.png").exists()), None)


def load(path, master):
    """Layer as a master-size RGBA array. A size mismatch is returned as a reason and the copy is resized (LANCZOS)."""
    img, reasons = Image.open(path).convert("RGBA"), []
    if img.size != master.size:
        reasons.append(f"size {img.size[0]}x{img.size[1]} ≠ master {master.size[0]}x{master.size[1]} "
                       "(download full size; every file must match the master)")
        img = img.resize(master.size, Image.LANCZOS)
    return np.array(img), reasons


def bbox(op):
    ys, xs = np.nonzero(op)
    return xs.min(), xs.max(), ys.min(), ys.max()


def join_and(items):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def sheet(info, master, raw):
    """Top row: master | composite | |composite - master| x3. Below: every layer on gray. Returns the path."""
    W, H = master.size
    comp = Image.new("RGBA", master.size, (255, 255, 255, 255))
    for n in COMPOSITE:
        if "rgba" in info[n]:
            comp.alpha_composite(Image.fromarray(info[n]["rgba"]))
    diff = np.clip(np.abs(np.asarray(comp.convert("RGB"), np.float32) - np.asarray(master, np.float32)) * 3, 0, 255)
    top = [master, comp.convert("RGB"), Image.fromarray(diff.astype(np.uint8))]
    TW, GW, COLS = 780, 200, 8
    th, gh = round(TW * H / W), round(GW * H / W)
    gy = 18 + th + 14  # grid top
    rows = -(-len(LAYERS) // COLS)
    sh = Image.new("RGB", (3 * TW + 20, gy + rows * (gh + 24)), (255, 255, 255))
    d = ImageDraw.Draw(sh)
    for i, (im, lab) in enumerate(zip(top, ("IMAGE 1 master", "composite", "|composite - master| x3"))):
        d.text((i * (TW + 10) + 4, 4), lab, fill=(0, 0, 0))
        sh.paste(im.resize((TW, th), Image.LANCZOS), (i * (TW + 10), 18))
    for i, n in enumerate(LAYERS):
        e = info[n]
        x, y = (i % COLS) * (GW + 10), gy + (i // COLS) * (gh + 24)
        tile = Image.new("RGBA", (GW, gh), (200, 200, 200, 255))
        if "rgba" in e:
            tile.alpha_composite(Image.fromarray(e["rgba"]).resize((GW, gh), Image.LANCZOS))
        sh.paste(tile.convert("RGB"), (x, y + 16))
        d.text((x + 2, y + 2), f"{n} {e['status']}", fill=(0, 0, 0))
    out = raw.parent / "layer_check.png"
    sh.save(out)
    return out


def main():
    raw = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "assets/raw"
    mp = master_path(raw)
    if mp is None:
        sys.exit(f"no master.png/.jpg/.jpeg in {raw}")
    master = Image.open(mp).convert("RGB")
    mrgb = np.asarray(master, dtype=np.float32)
    ignored = sorted(p.name for p in raw.glob("*.png") if p.name not in KNOWN)
    info = {}
    for name in LAYERS:  # pass 1: alpha, and position against IMAGE 1 for cut layers
        p = find(raw, name)
        e = info[name] = {"num": LAYERS.index(name) + 2, "file": p.name if p else f"{name}.png", "reasons": []}
        if p is None:
            e["status"] = "-" if name in OPTIONAL else "MISSING"
            continue
        e["rgba"], e["reasons"] = load(p, master)
        alpha = e["rgba"][..., 3]
        if alpha.min() > 0 or (alpha < 10).mean() < 0.05:
            e["reasons"].append("no real transparency (white or drawn checkerboard background)")
        op = alpha > 200
        if not op.any():
            e["reasons"].append("empty")
            continue
        e["box"] = bbox(op)
        if name in CUT:
            d = np.abs(e["rgba"][..., :3].astype(np.float32) - mrgb).mean(axis=2)
            e["match"] = (ndi.minimum_filter(d, size=5)[op] < 30).mean()
            e["cut_ok"] = e["match"] >= (0.35 if name == "face" else 0.6)
            if not e["cut_ok"]:
                e["reasons"].append(f"only {e['match'] * 100:.0f}% of its pixels match IMAGE 1 (misplaced, resized or redrawn)")
    for name in ANCHORS:  # pass 2: drawn layers against the first anchor that passed its own check
        e = info[name]
        if "box" not in e:
            continue
        anchor = next((a for a in ANCHORS[name] if info[a].get("cut_ok")), None)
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
            msg = (f"drawn {e['ratio']:.1f}× the width of the {anchor.replace('_', ' ')} (image {info[anchor]['num']})"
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
    if ignored:
        print(f"ignored: {', '.join(ignored)}")
    small = [e["file"] for e in info.values() if e["reasons"] and e["reasons"][0].startswith("size ")]
    if small:  # not Gemini's fault: a share page or preview serves a smaller copy
        print(f"\nRe-download {join_and(small)} at full size from the chat (not a share link).")
    msgs = [f"Image {e['num']} ({e['file']}) is missing; generate it." for e in info.values() if e["status"] == "MISSING"]
    redo = [e for e in info.values() if e["status"] == "REDO" and any(not r.startswith("size ") for r in e["reasons"])]
    if redo:
        refs = [f"{e['num']} ({e['file']})" for e in redo]
        why = "; ".join(f"{e['num']}: {r}" for e in redo for r in e["reasons"] if not r.startswith("size "))
        many = len(refs) > 1
        subj, verb, pick = ("Images", "don't", "those as edits") if many else ("Image", "doesn't", "that one as an edit")
        msgs.append(f"{subj} {join_and(refs)} {verb} line up with IMAGE 1 ({why}). Redo only {pick} of IMAGE 1: "
                    "each part must have exactly the size and pixel position it has in IMAGE 1. "
                    "Same rules as before: transparent background, one part per image, filename in the text above each image.")
    if msgs:
        print("\nPaste into the same Gemini chat:\n" + "\n".join(msgs))
    print(f"sheet: {sheet(info, master, raw)}")
    bad = any(e["status"] in ("REDO", "MISSING") for e in info.values())
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
