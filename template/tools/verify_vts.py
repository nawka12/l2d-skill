# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy", "playwright"]
# ///
"""Check export/vts/<name> against our rig:  uv run tools/verify_vts.py [--name N] [--visual] [--sheet PATH]

1. Core load: consistency, parameters, drawables, masks, render order, binding counts.
2. Numeric fidelity: 300 random + edge parameter vectors; Core vertices (canvas px) vs rig.js verts, opacities.
   Pixel limits were set at the template's scale and scale with the model: S = eye-white pair width / 467.
3. --visual: headless Chrome screenshots of web/index.html (rig) and web/cubism.html (export) per pose, in a
   head-framed view and/or the full body, mean abs pixel diff, and one contact sheet per frame
   (<sheet stem>_head.png, <sheet stem>_body.png).
Vectors and poses that set a parameter this model doesn't have (an optional part's) are left out.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import export_vts                                                     # noqa: E402
from export_vts import DEFAULT_NAME, RigEval, model_scale, sway_range  # noqa: E402
from moc3 import read                                                # noqa: E402
from moc3.core import core_eval                                      # noqa: E402

NAME, OUT = export_vts.NAME, export_vts.OUT
MOC = OUT / f"{NAME}.moc3"
VISIBLE = 0.002          # the rig renderer skips parts below this alpha
MODEL = json.loads((ROOT / "assets" / "model.json").read_text())
S = model_scale(MODEL)   # pixel limits are px at template scale x S


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


def snapped_sway(rig, cp):
    """Physics output params matching the rig's snapped physics (physics.js snap: sway = clamp(sum rest[u] * u, +-max),
    u from the params as physics.js inputs() defines them), for the Cubism params cp."""
    g = lambda k: cp.get(k, rig.defaults[k])                                 # noqa: E731
    u = {"hx": g("ParamAngleX"), "hy": g("ParamAngleY"), "hz": -g("ParamAngleZ"), "bx": g("ParamBodyAngleX"),
         "by": g("ParamBodyAngleY"), "bz": -g("ParamBodyAngleZ") * rig.body_rot}
    out = {}
    for sid, (pid, sign) in rig.sway.items():
        c = rig.springs[sid]
        s = float(np.clip(sum(k * u[i] for i, k in c["rest"].items()), -c["max"], c["max"]))
        out[pid] = sign * s / sway_range(rig.springs, sid)
    return out


def rig_query(rig, cp):
    """index.html query for Cubism params cp: rig params (AngleZ negated) + every physics output pinned (sway=)."""
    full = {**snapped_sway(rig, cp), **cp}
    q = {k: (-v if k == "ParamAngleZ" else v) for k, v in cp.items() if k in {p["id"] for p in rig.params}}
    q["sway"] = ",".join(f"{sid}:{sign * full[pid] * sway_range(rig.springs, sid):.6g}"
                         for sid, (pid, sign) in rig.sway.items())
    return q, full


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
    hair = [p for sid, (p, _) in rig.sway.items() if sid.startswith("hair_")]
    for h in (-1, 1):
        E.append({**{p: h for p in hair}, "ParamAngleZ": 30 * h, "ParamAngleX": 30})
    # monocle toggle at both ends x head angles (and the chain's sway)
    for m in (0, 1):
        for x in (-30, 30):
            E.append({"ParamMonocle": m, "ParamAngleX": x, "ParamAngleY": -x, "ParamAngleZ": x,
                      "ParamMonocleChain": -m})
        E.append({"ParamMonocle": m})
    # head physics outputs (ahoge, chain) at their ends x head angles
    for h in (-1, 1):
        for x in (-30, 30):
            for y in (-30, 30):
                E.append({"ParamHairAhoge": h, "ParamMonocleChain": -h, "ParamAngleX": x, "ParamAngleY": y,
                          "ParamAngleZ": x * h})
        E.append({"ParamHairAhoge": h, "ParamMonocleChain": h, "ParamHairFront": h})
    # body physics outputs (skirt, arms, bust) at their ends x body angles (+ breath), and with the head turned
    for h in (-1, 1):
        for bx in (-10, 0, 10):
            for by in (-10, 10):
                for bz in (-10, 10):
                    E.append({"ParamSkirt": h, "ParamArmRSway": h, "ParamArmLSway": -h, "ParamBustY": h,
                              "ParamBodyAngleX": bx, "ParamBodyAngleY": by, "ParamBodyAngleZ": bz, "ParamBreath": 1})
        E.append({"ParamSkirt": h, "ParamArmRSway": -h, "ParamArmLSway": h, "ParamBustY": -h, "ParamAngleX": 30 * h,
                  "ParamAngleZ": -30 * h, "ParamBodyAngleZ": 10 * h})
        E.append({"ParamSkirt": h, "ParamArmRSway": h, "ParamArmLSway": h, "ParamBustY": h})
    known = {p["id"] for p in rig.cub}
    E = [{k: v for k, v in c.items() if k in known} for c in E]     # without the optional parts' params
    return [{**snapped_sway(rig, c), **c} for c in E if c]


def numeric(rig, n_random=300, seed=1):
    out = core_eval(MOC, [])
    ok = check("hasMocConsistency == 1", out["consistent"] == 1)
    ok &= check("model loads", out["loaded"])
    model = MODEL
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
        if inner.any():                                 # (a one-cell-high mesh has none)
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
    print(f"\n{'drawable':14s} {'max':>7s} {'p99':>7s} {'mean':>7s} {'opacity':>8s} {'op.noswap':>9s}   "
          f"(canvas px; {len(sets)} vectors; S = {S:.4f})")
    allv = []
    for pid in ids:
        e = np.concatenate(err[pid]) if err[pid] else np.zeros(1)
        allv.append(e)
        print(f"{pid:14s} {e.max():7.3f} {np.percentile(e, 99):7.3f} {e.mean():7.3f} {op[pid]:8.4f} {op_ns[pid]:9.4f}")
    a = np.concatenate(allv)
    mx, p99, mean, omax, ons = a.max(), np.percentile(a, 99), a.mean(), max(op.values()), max(op_ns.values())
    print(f"{'ALL':14s} {mx:7.3f} {p99:7.3f} {mean:7.3f} {omax:8.4f} {ons:9.4f}")
    print(f"worst vertex: {worst[0]:.3f} px on {worst[1]} at {json.dumps(worst[2])}")
    ok &= check(f"p99 <= 1 S = {S:.3f} px", p99 <= S, f"{p99:.3f}")
    ok &= check(f"max <= 1.5 S = {1.5 * S:.3f} px", mx <= 1.5 * S, f"{mx:.3f}")
    ok &= check("opacity max abs diff <= 0.05 outside EyeOpen 0.044..0.051", ons <= 0.05, f"{ons:.4f}")
    ok &= check("opacity max abs diff <= 0.11 inside it (Core key snapping, see export_vts)", omax <= 0.11,
                f"{omax:.4f}")
    return ok


def monocle_toggle():
    """ParamMonocle 0 hides monocle + monocle_chain (opacity 0), 1 leaves them as at rest; the HideMonocle expression and
    its vtube.json hotkey exist and agree."""
    ids = [p["id"] for p in MODEL["parts"]]
    mono = [ids.index(i) for i in ("monocle", "monocle_chain")]
    poses = [{"ParamAngleX": x, "ParamAngleY": -x} for x in (0, 30, -30)]
    off = core_eval(MOC, [{**c, "ParamMonocle": 0} for c in poses])["frames"]
    on = core_eval(MOC, [{**c, "ParamMonocle": 1} for c in poses] + [{}])["frames"]
    ok = check("ParamMonocle 0: monocle + chain opacity 0", all(f["opacities"][d] == 0 for f in off for d in mono),
               str([f["opacities"][d] for f in off for d in mono]))
    rest = on[-1]["opacities"]
    ok &= check("ParamMonocle 1: opacities unchanged (all drawables == rest)",
                all(f["opacities"] == rest for f in on), f"monocle {rest[mono[0]]:g}, chain {rest[mono[1]]:g}")
    exp, hk = OUT / export_vts.HIDE_MONOCLE_FILE, json.loads((OUT / f"{NAME}.vtube.json").read_text())["Hotkeys"]
    try:
        e = json.loads(exp.read_text())
    except (OSError, ValueError) as err:
        return check(f"{exp.name} is valid JSON", False, str(err))
    ok &= check(f"{exp.name} is valid JSON", e == export_vts.HIDE_MONOCLE, json.dumps(e))
    ok &= check("hotkey Files exist in the export folder", all((OUT / h["File"]).is_file() for h in hk if h["File"]),
                ", ".join(h["File"] for h in hk))
    ok &= check("hotkey Hide Monocle: ToggleExpression on N1", any(
        h["Name"] == "Hide Monocle" and h["Action"] == "ToggleExpression" and h["File"] == exp.name
        and h["Triggers"]["Trigger1"] == "N1" for h in hk))
    return ok


# ---------------------------------------------------------------- visual
# (name, Cubism params, frames): h = head-framed view, b = full body.
POSES = [("rest", {}, "hb"), ("monocle hidden", {"ParamMonocle": 0}, "h"), ("X+30", {"ParamAngleX": 30}, "hb"), ("X-30", {"ParamAngleX": -30}, "h"),
         ("Y+30", {"ParamAngleY": 30}, "h"), ("Y-30", {"ParamAngleY": -30}, "h"),
         ("Z+30", {"ParamAngleZ": 30}, "hb"), ("Z-30", {"ParamAngleZ": -30}, "hb"),
         ("X30+Y30", {"ParamAngleX": 30, "ParamAngleY": 30}, "h"),
         ("eyes 0", {"ParamEyeLOpen": 0, "ParamEyeROpen": 0}, "h"),
         ("eyes 0.5", {"ParamEyeLOpen": 0.5, "ParamEyeROpen": 0.5}, "h"),
         ("mouth 1", {"ParamMouthOpenY": 1}, "h"),
         ("form +1", {"ParamMouthForm": 1}, "h"), ("form -1", {"ParamMouthForm": -1}, "h"),
         ("form +1 open", {"ParamMouthForm": 1, "ParamMouthOpenY": 1}, "h"),
         ("form -1 open", {"ParamMouthForm": -1, "ParamMouthOpenY": 1}, "h"),
         ("mouth X+1", {"ParamMouthX": 1}, "h"), ("mouth X-1 open", {"ParamMouthX": -1, "ParamMouthOpenY": 1}, "h"),
         ("cheek 1", {"ParamCheek": 1}, "h"), ("cheek 1 X+30", {"ParamCheek": 1, "ParamAngleX": 30}, "h"),
         ("cheek 1 Y-30", {"ParamCheek": 1, "ParamAngleY": -30}, "h"),
         ("cheek 1 Z+30", {"ParamCheek": 1, "ParamAngleZ": 30}, "h"),
         ("brow form +1", {"ParamBrowLForm": 1, "ParamBrowRForm": 1}, "h"),
         ("brow form -1", {"ParamBrowLForm": -1, "ParamBrowRForm": -1}, "h"),
         ("brow form +1 Y+1", {"ParamBrowLForm": 1, "ParamBrowRForm": 1, "ParamBrowLY": 1, "ParamBrowRY": 1}, "h"),
         ("brow form -1 Y-1 X+30", {"ParamBrowLForm": -1, "ParamBrowRForm": -1, "ParamBrowLY": -1, "ParamBrowRY": -1,
                                    "ParamAngleX": 30}, "h"),
         ("eye smile open 0", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0, "ParamEyeROpen": 0}, "h"),
         ("eye smile open 0.5", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0.5,
                                 "ParamEyeROpen": 0.5}, "h"),
         ("eye smile open 1", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1}, "h"),
         ("eye smile 0 X25 Z-20", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0, "ParamEyeROpen": 0,
                                   "ParamAngleX": 25, "ParamAngleZ": -20}, "h"),
         ("happy", {"ParamEyeLSmile": 1, "ParamEyeRSmile": 1, "ParamEyeLOpen": 0, "ParamEyeROpen": 0,
                    "ParamMouthForm": 1, "ParamMouthOpenY": 0.5, "ParamCheek": 1, "ParamBrowLForm": 1,
                    "ParamBrowRForm": 1}, "h"),
         ("angry", {"ParamBrowLForm": -1, "ParamBrowRForm": -1, "ParamBrowLY": -1, "ParamBrowRY": -1,
                    "ParamMouthForm": -1}, "h"),
         ("ball -1,+1", {"ParamEyeBallX": -1, "ParamEyeBallY": 1}, "h"),
         ("ball +1,+1", {"ParamEyeBallX": 1, "ParamEyeBallY": 1}, "h"),
         ("ball -1,-1", {"ParamEyeBallX": -1, "ParamEyeBallY": -1}, "h"),
         ("ball +1,-1", {"ParamEyeBallX": 1, "ParamEyeBallY": -1}, "h"),
         ("body X+10", {"ParamBodyAngleX": 10}, "hb"), ("body X-10", {"ParamBodyAngleX": -10}, "hb"),
         ("body Y+10", {"ParamBodyAngleY": 10}, "hb"), ("body Y-10", {"ParamBodyAngleY": -10}, "hb"),
         ("body Z+10", {"ParamBodyAngleZ": 10}, "hb"), ("body Z-10", {"ParamBodyAngleZ": -10}, "hb"),
         ("body combo", {"ParamBodyAngleX": 10, "ParamBodyAngleY": -10, "ParamBodyAngleZ": 10, "ParamAngleX": 20,
                         "ParamBreath": 1}, "hb"),
         # physics outputs at their ends, alone and with head / body angles
         ("ahoge +1", {"ParamHairAhoge": 1}, "h"),
         ("ahoge -1 X+30 Z+30", {"ParamHairAhoge": -1, "ParamAngleX": 30, "ParamAngleZ": 30}, "h"),
         ("chain +1", {"ParamMonocleChain": 1}, "h"), ("chain -1", {"ParamMonocleChain": -1}, "h"),
         ("chain +1 X-30 Y+30 Z-30", {"ParamMonocleChain": 1, "ParamAngleX": -30, "ParamAngleY": 30,
                                      "ParamAngleZ": -30}, "h"),
         ("chain -1 X+30 Y-30 Z+30", {"ParamMonocleChain": -1, "ParamAngleX": 30, "ParamAngleY": -30,
                                      "ParamAngleZ": 30}, "h"),
         ("hair all +1 Z+30", {"ParamHairFront": 1, "ParamHairSideL": 1, "ParamHairSideR": 1, "ParamHairBack": 1,
                               "ParamHairAhoge": 1, "ParamAngleZ": 30}, "h"),
         ("skirt +1", {"ParamSkirt": 1}, "b"), ("skirt -1", {"ParamSkirt": -1}, "b"),
         ("skirt +1 body Z+10 X-10", {"ParamSkirt": 1, "ParamBodyAngleZ": 10, "ParamBodyAngleX": -10}, "b"),
         ("arms +1", {"ParamArmRSway": 1, "ParamArmLSway": 1}, "hb"),
         ("arms -1", {"ParamArmRSway": -1, "ParamArmLSway": -1}, "b"),
         ("arms +1/-1 body X+10 Z-10", {"ParamArmRSway": 1, "ParamArmLSway": -1, "ParamBodyAngleX": 10,
                                        "ParamBodyAngleZ": -10, "ParamBreath": 1}, "hb"),
         ("arms -1/+1 body Z+10", {"ParamArmRSway": -1, "ParamArmLSway": 1, "ParamBodyAngleZ": 10}, "b"),
         ("bust +1", {"ParamBustY": 1}, "b"), ("bust -1", {"ParamBustY": -1}, "b"),
         ("bust -1 body Y+10 X-10", {"ParamBustY": -1, "ParamBodyAngleY": 10, "ParamBodyAngleX": -10}, "b"),
         ("all sway body combo", {"ParamSkirt": -1, "ParamArmRSway": -1, "ParamArmLSway": 1, "ParamBustY": 1,
                                  "ParamMonocleChain": 1, "ParamHairAhoge": 1, "ParamBodyAngleX": -10,
                                  "ParamBodyAngleY": 10, "ParamBodyAngleZ": -10, "ParamAngleX": -20,
                                  "ParamAngleZ": 20, "ParamBreath": 1}, "hb")]


def frames():
    """{frame: (view x,y,w,h in canvas px, viewport w,h)}: head = hair_back's bbox + 10% each side (index.html's
    view=head), body = the whole canvas."""
    hb = next(p for p in MODEL["parts"] if p["id"] == "hair_back")
    mx, my = 0.1 * hb["w"], 0.1 * hb["h"]
    head = (hb["x"] - mx, hb["y"] - my, hb["w"] + 2 * mx, hb["h"] + 2 * my)
    body = (0, 0, MODEL["canvas"]["w"], MODEL["canvas"]["h"])
    vp = lambda v, h: (round(h * v[2] / v[3]), h)                    # noqa: E731
    return {"head": (head, vp(head, 1000)), "body": (body, vp(body, 1280))}


def visual(rig, sheet_path):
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
    shots = {"head": [], "body": []}
    model_q = {} if NAME == DEFAULT_NAME else {"model": f"../export/vts/{NAME}/{NAME}.model3.json"}
    flags = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
    fr = frames()
    known = {p["id"] for p in rig.cub}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True, args=flags)
        errors = []
        for frame, (view, (vw, vh)) in fr.items():
            page = browser.new_page(viewport={"width": vw, "height": vh})
            page.on("pageerror", lambda e: errors.append(str(e)))
            vq = {"view": ",".join(f"{v:.3f}" for v in view)}

            def shot(url, page=page):
                page.goto(url)
                page.wait_for_function("document.documentElement.dataset.ready === '1'", timeout=60000)
                page.wait_for_timeout(300)
                if page.locator("#errors").is_visible():
                    raise RuntimeError(page.locator("#errors").inner_text())
                return np.asarray(Image.open(__import__("io").BytesIO(page.screenshot())).convert("RGB")).astype(
                    np.int16)

            for name, cp, where in POSES:
                if frame[0] not in where or not set(cp) <= known:   # a frame it isn't for / an absent part's param
                    continue
                rig_q, cub_q = rig_query(rig, cp)
                a = shot(base + "index.html?" + urlencode({"still": 1, "panel": 0, **rig_q, **vq}))
                b = shot(base + "cubism.html?" + urlencode({"panel": 0, **cub_q, **model_q, **vq}))
                d = np.abs(a - b)
                fg = (np.abs(a - [220, 220, 220]).sum(-1) > 0) | (np.abs(b - [220, 220, 220]).sum(-1) > 0)
                row = (name, d.mean(), d[fg].mean(), (d.max(-1) > 32).mean() * 100)
                shots[frame].append((row, a, b, d))
                print(f"{frame} {name:26s} mean abs diff {row[1]:6.3f} (whole frame)  {row[2]:6.3f} (model pixels)  "
                      f"{row[3]:5.2f}% pixels > 32", flush=True)
            page.close()
        browser.close()
    srv.shutdown()
    if errors:
        print("page errors:", errors)

    # contact sheets, one per frame: poses in 2 columns of rig | export | diff x4
    for frame, items in shots.items():
        (vw, vh), s = fr[frame][1], 0.5 if frame == "head" else 0.4
        fw, fh = int(vw * s), int(vh * s)
        cw, rh, ncol = 3 * fw + 16, fh + 18, 2
        nrow = -(-len(items) // ncol)
        sheet = Image.new("RGB", (ncol * cw, rh * nrow), (255, 255, 255))
        dr = ImageDraw.Draw(sheet)
        for i, ((name, mean, fgm, _), a, b, d) in enumerate(items):
            x, y = (i % ncol) * cw, (i // ncol) * rh
            for c, im in enumerate((a, b, np.clip(255 - d * 4, 0, 255))):
                sheet.paste(Image.fromarray(im.astype(np.uint8)).resize((fw, fh), Image.LANCZOS), (x + c * fw, y + 18))
            dr.text((x + 4, y + 3), f"{name}: rig | export | diff x4  (mean abs diff {mean:.2f}, model px {fgm:.2f})",
                    fill=(0, 0, 0))
        path = sheet_path.with_name(f"{sheet_path.stem}_{frame}{sheet_path.suffix}")
        path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(path)
        print(f"contact sheet ({frame}): {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=DEFAULT_NAME, help="model name to check (default: %(default)s)")
    ap.add_argument("--visual", action="store_true")
    ap.add_argument("--sheet", type=Path, default=None,
                    help="contact sheet path stem (default: export/vts/<name>_compare.png -> _head.png / _body.png)")
    ap.add_argument("--random", type=int, default=300)
    a = ap.parse_args()
    global NAME, OUT, MOC
    export_vts.set_name(a.name)
    NAME, OUT = export_vts.NAME, export_vts.OUT
    MOC = OUT / f"{NAME}.moc3"
    rig = RigEval()
    ok = numeric(rig, a.random)
    if any(p["id"] == "monocle" for p in MODEL["parts"]):
        ok &= monocle_toggle()
    if a.visual:
        visual(rig, a.sheet or ROOT / "export" / "vts" / f"{NAME}_compare.png")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
