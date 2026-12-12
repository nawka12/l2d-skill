# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy", "playwright"]
# ///
"""Check export/vts/<name> against our rig:  uv run tools/verify_vts.py [--name N] [--visual] [--sheet PATH]

1. Core load: consistency, parameters, drawables, masks, render order, binding counts.
2. Numeric fidelity: 300 random + edge parameter vectors; Core vertices (canvas px) vs rig.js verts, opacities.
3. --visual: headless Chrome screenshots of web/index.html (rig) and web/cubism.html (export) per pose,
   mean abs pixel diff, and a side-by-side contact sheet.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import export_vts                                                     # noqa: E402
from export_vts import DEFAULT_NAME, HAIR_PARAMS, SWAY_RANGE, RigEval  # noqa: E402
from moc3 import read                                                # noqa: E402
from moc3.core import core_eval                                      # noqa: E402

NAME, OUT = export_vts.NAME, export_vts.OUT
MOC = OUT / f"{NAME}.moc3"
VISIBLE = 0.002          # the rig renderer skips parts below this alpha


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


def snapped_hair(rig, cp):
    """Hair params matching the rig's snapped physics (sway = clamp(gz * rig AngleZ, +-max))."""
    out = {}
    for part, pid in HAIR_PARAMS.items():
        c = rig.hair[part]
        s = float(np.clip(c["gz"] * -cp.get("ParamAngleZ", 0), -c["max"], c["max"]))
        out[pid] = -s / (SWAY_RANGE * c["max"])
    return out


def edge_cases(rig):
    E = []
    for x in (-30, 30):
        for y in (-30, 30):
            for z in (-30, 30):
                E.append({"ParamAngleX": x, "ParamAngleY": y, "ParamAngleZ": z})
    for z in (-30, 30):
        for bx in (-10, 0, 10):
            for by in (-10, 10):
                for bz in (-10, 10):
                    E.append({"ParamAngleZ": z, "ParamAngleX": -z, "ParamBodyAngleX": bx, "ParamBodyAngleY": by,
                              "ParamBodyAngleZ": bz, "ParamBreath": 1})
    for e in (0, 0.045, 0.0475, 0.05, 0.5, 1):
        E.append({"ParamEyeLOpen": e, "ParamEyeROpen": e, "ParamAngleX": 30, "ParamAngleY": -30})
    for m in (0, 0.1, 0.2, 1):
        E.append({"ParamMouthOpenY": m, "ParamAngleX": -30, "ParamAngleY": 30})
    for f in (-1, 1):
        for m in (0, 1):
            for x in (-30, 30):
                E.append({"ParamMouthForm": f, "ParamMouthOpenY": m, "ParamAngleX": x, "ParamAngleY": -x})
                E.append({"ParamMouthX": f, "ParamMouthForm": -f, "ParamMouthOpenY": m, "ParamAngleX": x,
                          "ParamAngleZ": x})
    for c in (0, 1):
        for x in (-30, 30):
            for y in (-30, 30):
                E.append({"ParamCheek": c, "ParamAngleX": x, "ParamAngleY": y, "ParamAngleZ": x})
    for bx in (-1, 1):
        for by in (-1, 1):
            E.append({"ParamEyeBallX": bx, "ParamEyeBallY": by, "ParamBrowLY": bx, "ParamBrowRY": by})
    for f in (-1, 1):
        for by in (-1, 1):
            for e in (0, 1):
                E.append({"ParamBrowLForm": f, "ParamBrowRForm": -f, "ParamBrowLY": by, "ParamBrowRY": -by,
                          "ParamEyeLOpen": e, "ParamEyeROpen": 1 - e, "ParamAngleX": 30 * by, "ParamAngleY": -30})
    smile = lambda v: {"ParamEyeLSmile": v, "ParamEyeRSmile": v}            # noqa: E731
    for e in (0, 0.045, 0.0475, 0.05, 0.5, 1):
        E.append({**smile(1), "ParamEyeLOpen": e, "ParamEyeROpen": e, "ParamAngleX": 30, "ParamAngleY": -30})
        for bx in (-1, 1):
            for by in (-1, 1):
                E.append({**smile(1), "ParamEyeLOpen": e, "ParamEyeROpen": 1 - e, "ParamEyeBallX": bx,
                          "ParamEyeBallY": by})
    for sm in (0.25, 0.5, 0.75):
        for e in (0.3, 0.7, 1):
            E.append({**smile(sm), "ParamEyeLOpen": e, "ParamEyeROpen": e, "ParamEyeBallY": -1})
    E.append({**smile(1), "ParamEyeLOpen": 0, "ParamEyeROpen": 0, "ParamAngleX": 25, "ParamAngleZ": -20})
    for h in (-1, 1):
        E.append({**{p: h for p in HAIR_PARAMS.values()}, "ParamAngleZ": 30 * h, "ParamAngleX": 30})
    return [{**snapped_hair(rig, c), **c} for c in E]


def numeric(rig, n_random=300, seed=1):
    out = core_eval(MOC, [])
    ok = check("hasMocConsistency == 1", out["consistent"] == 1)
    ok &= check("model loads", out["loaded"])
    model = json.loads((ROOT / "assets" / "model.json").read_text())
    ids = [p["id"] for p in model["parts"]]
    P, D = out["parameters"], out["drawables"]
    want = [(p["id"], p["min"], p["max"], p["default"]) for p in rig.cub]
    got = list(zip(P["ids"], P["min"], P["max"], P["default"]))
    ok &= check("parameter ids/ranges/defaults", want == got, f"{len(got)} params")
    ok &= check("drawable count == part count", D["ids"] == ids, f"{len(D['ids'])}")
    masks = {ids[i]: [ids[m] for m in ms] for i, ms in enumerate(D["masks"]) if ms}
    ok &= check("iris masks == eye whites", masks == {p["id"]: [p["clip"]] for p in model["parts"] if "clip" in p},
                str(masks))
    # UVs: the atlas sampled at the Core's (v-up) UVs must equal each part PNG sampled at the rig's UVs.
    from PIL import Image
    pages = [np.asarray(Image.open(OUT / t).convert("RGBA")).astype(int)
             for t in json.loads((OUT / f"{NAME}.model3.json").read_text())["FileReferences"]["Textures"]]
    uv_err = 0
    for d, part in enumerate(model["parts"]):
        png = np.asarray(Image.open(ROOT / "assets" / part["file"]).convert("RGBA")).astype(int)
        ruv = np.array(rig.meshes[part["id"]]["uv"]).reshape(-1, 2)
        cuv = np.array(D["uvs"][d]).reshape(-1, 2)
        pg = pages[D["textureIndices"][d]]
        a = pg[np.clip(((1 - cuv[:, 1]) * pg.shape[0]).astype(int), 0, pg.shape[0] - 1),
               np.clip((cuv[:, 0] * pg.shape[1]).astype(int), 0, pg.shape[1] - 1), 3]
        b = png[np.clip((ruv[:, 1] * png.shape[0]).astype(int), 0, png.shape[0] - 1),
                np.clip((ruv[:, 0] * png.shape[1]).astype(int), 0, png.shape[1] - 1), 3]
        inner = ((ruv > 0) & (ruv < 1)).all(1)          # edge vertices sit on the part border / margin
        uv_err = max(uv_err, np.abs(a - b)[inner].mean())
    ok &= check("UVs: atlas at Core UVs == part PNG at rig UVs (alpha, inner vertices)", uv_err < 1,
                f"worst mean |da| {uv_err:.3f}")
    m = read(MOC.read_bytes())
    nb = int(np.max(m.keyform_bindings.binding_index_count))
    print(f"INFO  moc3 v{m.version}, {MOC.stat().st_size / 1e6:.2f} MB, max parameter bindings per object: {nb}")

    rng = np.random.default_rng(seed)
    rand = [{p["id"]: float(rng.uniform(p["min"], p["max"])) for p in rig.cub} for _ in range(n_random)]
    sets = [{}] + edge_cases(rig) + rand
    core = core_eval(MOC, sets)
    ok &= check("render order at rest == model.json order", core["frames"][0]["renderOrders"] == list(range(len(ids))))
    ref = rig.eval(sets, ids)
    eye_param = {i: f"ParamEye{i[-1].upper()}Open" for i in ids if i[:-2] in
                 ("eye_white", "iris", "lash_lower", "crease", "lash_upper", "eye_closed")}
    # The Core flags zero-opacity drawables as not visible; anything else hidden would be a key-range bug.
    hidden = [(ids[d], round(rr[ids[d]][1], 3), round(sets[k].get(eye_param.get(ids[d], ""), 1), 4))
              for k, (f, rr) in enumerate(zip(core["frames"], ref)) for d, fl in enumerate(f["dynamicFlags"])
              if not fl & 1 and (f["opacities"][d] > 0 or rr[ids[d]][1] > VISIBLE)]
    swap = [h for h in hidden if 0.044 < h[2] < 0.051]   # rig fading in, Core still snapped to the closed key
    ok &= check("no visible drawable hidden by key ranges", len(hidden) == len(swap),
                f"{len(hidden) - len(swap)} hidden; {len(swap)} more at 0 opacity inside the EyeOpen hand-over")
    ci = core["canvas"]
    ppu, ox, oy = ci["pixelsPerUnit"], ci["originX"], ci["originY"]
    err = {i: [] for i in ids}
    op = {i: 0.0 for i in ids}
    op_ns = {i: 0.0 for i in ids}            # excluding the eye open->closed hand-over window (see export_vts)
    worst = (0, None, None)
    for k, (fr, rr) in enumerate(zip(core["frames"], ref)):
        for d, pid in enumerate(ids):
            v, a = rr[pid]
            c = fr["vertexPositions"][d]
            px = np.c_[c[:, 0] * ppu + ox, oy - c[:, 1] * ppu]
            op[pid] = max(op[pid], abs(fr["opacities"][d] - a))
            if not 0.044 < sets[k].get(eye_param.get(pid, ""), 1) < 0.051:
                op_ns[pid] = max(op_ns[pid], abs(fr["opacities"][d] - a))
            if a > VISIBLE:
                e = np.hypot(*(px - v).T)
                err[pid].append(e)
                if e.max() > worst[0]:
                    worst = (float(e.max()), pid, sets[k])
    print(f"\n{'drawable':14s} {'max':>7s} {'p99':>7s} {'mean':>7s} {'opacity':>8s} {'op.noswap':>9s}   (px; {len(sets)} vectors)")
    allv = []
    for pid in ids:
        e = np.concatenate(err[pid]) if err[pid] else np.zeros(1)
        allv.append(e)
        print(f"{pid:14s} {e.max():7.3f} {np.percentile(e, 99):7.3f} {e.mean():7.3f} {op[pid]:8.4f} {op_ns[pid]:9.4f}")
    a = np.concatenate(allv)
    mx, p99, mean, omax, ons = a.max(), np.percentile(a, 99), a.mean(), max(op.values()), max(op_ns.values())
    print(f"{'ALL':14s} {mx:7.3f} {p99:7.3f} {mean:7.3f} {omax:8.4f} {ons:9.4f}")
    print(f"worst vertex: {worst[0]:.3f} px on {worst[1]} at {json.dumps(worst[2])}")
    ok &= check("p99 <= 1 px", p99 <= 1, f"{p99:.3f}")
    ok &= check("max <= 3 px", mx <= 3, f"{mx:.3f}")
    ok &= check("opacity max abs diff <= 0.05 outside EyeOpen 0.044..0.051", ons <= 0.05, f"{ons:.4f}")
    ok &= check("opacity max abs diff <= 0.11 inside it (Core key snapping, see export_vts)", omax <= 0.11,
                f"{omax:.4f}")
    return ok


# ---------------------------------------------------------------- visual
POSES = [("rest", {}), ("X+30", {"ParamAngleX": 30}), ("X-30", {"ParamAngleX": -30}),
         ("Y+30", {"ParamAngleY": 30}), ("Y-30", {"ParamAngleY": -30}),
         ("Z+30", {"ParamAngleZ": 30}), ("Z-30", {"ParamAngleZ": -30}),
         ("X30+Y30", {"ParamAngleX": 30, "ParamAngleY": 30}),
         ("eyes 0", {"ParamEyeLOpen": 0, "ParamEyeROpen": 0}),
         ("eyes 0.5", {"ParamEyeLOpen": 0.5, "ParamEyeROpen": 0.5}),
         ("mouth 1", {"ParamMouthOpenY": 1}),
         ("form +1", {"ParamMouthForm": 1}), ("form -1", {"ParamMouthForm": -1}),
         ("form +1 open", {"ParamMouthForm": 1, "ParamMouthOpenY": 1}),
         ("form -1 open", {"ParamMouthForm": -1, "ParamMouthOpenY": 1}),
         ("mouth X+1", {"ParamMouthX": 1}), ("mouth X-1 open", {"ParamMouthX": -1, "ParamMouthOpenY": 1}),
         ("cheek 1", {"ParamCheek": 1}), ("cheek 1 X+30", {"ParamCheek": 1, "ParamAngleX": 30}),
         ("cheek 1 Y-30", {"ParamCheek": 1, "ParamAngleY": -30}), ("cheek 1 Z+30", {"ParamCheek": 1, "ParamAngleZ": 30}),
         ("brow form +1", {"ParamBrowLForm": 1, "ParamBrowRForm": 1}),
         ("brow form -1", {"ParamBrowLForm": -1, "ParamBrowRForm": -1}),
         ("brow form +1 Y+1", {"ParamBrowLForm": 1, "ParamBrowRForm": 1, "ParamBrowLY": 1, "ParamBrowRY": 1}),
         ("brow form -1 Y-1 X+30", {"ParamBrowLForm": -1, "ParamBrowRForm": -1, "ParamBrowLY": -1, "ParamBrowRY": -1,
                                    "ParamAngleX": 30}),
         ("eye smile open 0", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0, "ParamEyeROpen": 0}),
         ("eye smile open 0.5", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0.5,
                                 "ParamEyeROpen": 0.5}),
         ("eye smile open 1", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1}),
         ("eye smile 0 X25 Z-20", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0, "ParamEyeROpen": 0,
                                   "ParamAngleX": 25, "ParamAngleZ": -20}),
         ("happy", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0, "ParamEyeROpen": 0,
                    "ParamMouthForm": 1, "ParamMouthOpenY": 0.5, "ParamCheek": 1, "ParamBrowLForm": 1,
                    "ParamBrowRForm": 1}),
         ("angry", {"ParamBrowLForm": -1, "ParamBrowRForm": -1, "ParamBrowLY": -1, "ParamBrowRY": -1,
                    "ParamMouthForm": -1}),
         ("ball -1,+1", {"ParamEyeBallX": -1, "ParamEyeBallY": 1}), ("ball +1,+1", {"ParamEyeBallX": 1, "ParamEyeBallY": 1}),
         ("ball -1,-1", {"ParamEyeBallX": -1, "ParamEyeBallY": -1}), ("ball +1,-1", {"ParamEyeBallX": 1, "ParamEyeBallY": -1}),
         ("body X+10", {"ParamBodyAngleX": 10}), ("body X-10", {"ParamBodyAngleX": -10}),
         ("body Y+10", {"ParamBodyAngleY": 10}), ("body Y-10", {"ParamBodyAngleY": -10}),
         ("body Z+10", {"ParamBodyAngleZ": 10}), ("body Z-10", {"ParamBodyAngleZ": -10}),
         ("body combo", {"ParamBodyAngleX": 10, "ParamBodyAngleY": -10, "ParamBodyAngleZ": 10, "ParamAngleX": 20,
                         "ParamBreath": 1})]


def visual(rig, sheet_path, vw=750, vh=1000):
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlencode

    from PIL import Image, ImageDraw
    from playwright.sync_api import sync_playwright

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/web/"
    shots, rows = [], []
    model_q = {} if NAME == DEFAULT_NAME else {"model": f"../export/vts/{NAME}/{NAME}.model3.json"}
    flags = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, args=flags)
        page = browser.new_page(viewport={"width": vw, "height": vh})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def shot(url):
            page.goto(url)
            page.wait_for_function("document.documentElement.dataset.ready === '1'", timeout=60000)
            page.wait_for_timeout(300)
            if page.locator("#errors").is_visible():
                raise RuntimeError(page.locator("#errors").inner_text())
            return np.asarray(Image.open(__import__("io").BytesIO(page.screenshot())).convert("RGB")).astype(np.int16)

        for name, cp in POSES:
            rig_q = {k: (-v if k == "ParamAngleZ" else v) for k, v in cp.items()}
            cub_q = {**snapped_hair(rig, cp), **cp}
            a = shot(base + "index.html?" + urlencode({"still": 1, "panel": 0, **rig_q}))
            b = shot(base + "cubism.html?" + urlencode({"panel": 0, **cub_q, **model_q}))
            d = np.abs(a - b)
            fg = (np.abs(a - [220, 220, 220]).sum(-1) > 0) | (np.abs(b - [220, 220, 220]).sum(-1) > 0)
            rows.append((name, d.mean(), d[fg].mean(), (d.max(-1) > 32).mean() * 100))
            shots.append((name, a, b, d))
            print(f"{name:12s} mean abs diff {d.mean():6.3f} (whole frame)  {d[fg].mean():6.3f} (model pixels)  "
                  f"{rows[-1][3]:5.2f}% pixels > 32")
        browser.close()
    srv.shutdown()
    if errors:
        print("page errors:", errors)

    # contact sheet: rig | export | diff x4, full body and head close-up
    s = 0.36
    fw, fh = int(vw * s), int(vh * s)
    crop = (int(vw * 0.25), int(vh * 0.06), int(vw * 0.75), int(vh * 0.48))
    cw = fw
    ch = int(cw * (crop[3] - crop[1]) / (crop[2] - crop[0]))
    rh = max(fh, ch) + 18
    sheet = Image.new("RGB", (3 * fw + 3 * cw + 10, rh * len(shots)), (255, 255, 255))
    dr = ImageDraw.Draw(sheet)
    for r, (name, a, b, d) in enumerate(shots):
        y = r * rh
        imgs = [Image.fromarray(x.astype(np.uint8)) for x in (a, b, np.clip(255 - d * 4, 0, 255))]
        for c, im in enumerate(imgs):
            sheet.paste(im.resize((fw, fh), Image.LANCZOS), (c * fw, y + 18))
            sheet.paste(im.crop(crop).resize((cw, ch), Image.LANCZOS), (3 * fw + 10 + c * cw, y + 18))
        dr.text((4, y + 3), f"{name}: rig | export | diff x4  (mean abs diff {rows[r][1]:.2f}, model px "
                f"{rows[r][2]:.2f})", fill=(0, 0, 0))
    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_path)
    print(f"contact sheet: {sheet_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=DEFAULT_NAME, help="model name to check (default: %(default)s)")
    ap.add_argument("--visual", action="store_true")
    ap.add_argument("--sheet", type=Path, default=ROOT / "export" / "vts" / "compare_sheet.png")
    ap.add_argument("--random", type=int, default=300)
    a = ap.parse_args()
    global NAME, OUT, MOC
    export_vts.set_name(a.name)
    NAME, OUT = export_vts.NAME, export_vts.OUT
    MOC = OUT / f"{NAME}.moc3"
    rig = RigEval()
    ok = numeric(rig, a.random)
    if a.visual:
        visual(rig, a.sheet)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
