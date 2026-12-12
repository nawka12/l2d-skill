# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Acceptance test for tools/moc3:  uv run tools/moc3/test_moc3.py

1. Round-trip every VTS sample .moc3 byte-exact (fallback: Core output equality).
2. Build a model from scratch, validate it in the official Cubism Core and compare
   every drawable against our own Python evaluator.
Sample root: $VTS_ASSETS, else StreamingAssets of the VTube Studio found by tools/vts/locate.py.
Without VTube Studio the round-trip part is skipped (the scratch-model part still runs).
"""
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from moc3 import read, write                                     # noqa: E402
from moc3.builder import Builder, MeshForm, RotationForm, WarpForm  # noqa: E402
from moc3.core import core_eval                                  # noqa: E402
from moc3.evaluate import evaluate                               # noqa: E402
from vts.locate import find_vts                                  # noqa: E402


def _vts_assets():
    if os.environ.get("VTS_ASSETS"):
        return Path(os.environ["VTS_ASSETS"])
    vts = find_vts()
    return vts / "VTube Studio_Data" / "StreamingAssets" if vts else None


VTS = _vts_assets()
SCRATCH_VERSION = 1   # SDK 3.0: lowest version; has every feature the scratch model uses
TOL = 1e-4
rows = []             # (check, result, detail)


def report(name, ok, detail=""):
    rows.append((name, "PASS" if ok else "FAIL", detail))


# ---------------------------------------------------------------- 1. round-trip
def random_params(info, n, rng):
    lo, hi = np.array(info["min"]), np.array(info["max"])
    return [dict(zip(info["ids"], map(float, rng.uniform(lo, hi)))) for _ in range(n)]


def same_core_output(a, b, params):
    ca, cb = core_eval(a, params), core_eval(b, params)
    if not (ca["consistent"] == cb["consistent"] == 1):
        return False, "hasMocConsistency != 1"
    for fa, fb in zip(ca["frames"], cb["frames"]):
        for k in ("opacities", "renderOrders", "drawOrders"):
            if fa[k] != fb[k]:
                return False, f"{k} differ"
        if any(not np.array_equal(x, y) for x, y in zip(fa["vertexPositions"], fb["vertexPositions"])):
            return False, "vertexPositions differ"
    return True, "fallback: Core outputs identical"


def test_round_trip():
    if VTS is None or not VTS.is_dir():
        print("NOTE  VTube Studio not found (set VTS_DIR or VTS_ASSETS): skipping the sample-model round-trip tests")
        return
    files = sorted(VTS.glob("Live2DModels/*/*.moc3")) + sorted(VTS.glob("Items/*/*.moc3"))
    report("samples found", len(files) > 0, f"{len(files)} under {VTS}")
    rng = np.random.default_rng(0)
    for f in files:
        b = f.read_bytes()
        try:
            m = read(b)
            out = write(m)
        except Exception as e:  # noqa: BLE001
            report(f"round-trip {f.name}", False, f"{type(e).__name__}: {e}")
            continue
        if out == b:
            report(f"round-trip {f.name}", True, f"v{m.version} {len(b)} B byte-exact")
        else:   # fallback criterion
            info = core_eval(b)["parameters"]
            ok, why = same_core_output(b, out, [{}] + random_params(info, 5, rng))
            report(f"round-trip {f.name}", ok, f"v{m.version} not byte-exact; {why}")


# ---------------------------------------------------------------- 2. from scratch
def quad_grid(x0, y0, x1, y1, nx=2, ny=2):
    """(nx+1)*(ny+1) vertices, UVs 0..1, two triangles per cell."""
    u, v = np.meshgrid(np.linspace(0, 1, nx + 1), np.linspace(0, 1, ny + 1))
    uv = np.stack([u.ravel(), v.ravel()], 1)
    pos = np.stack([x0 + (x1 - x0) * uv[:, 0], y0 + (y1 - y0) * uv[:, 1]], 1)
    idx = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            idx += [a, a + 1, a + nx + 1, a + 1, a + nx + 2, a + nx + 1]
    return pos, uv, idx


def build_scratch():
    W = H = 1000
    b = Builder(W, H)                                    # PPU 1000, origin at centre
    ppu = b.canvas.pixels_per_unit
    b.add_parameter("ParamAngleZ", -30, 30, 0)
    b.add_parameter("ParamWarp", 0, 1, 0)
    body = b.add_part("PartBody")
    head = b.add_part("PartHead", parent=body)

    # Rotation deformer at root: origin in canvas units, children in pixels (scale 1/PPU).
    rot = b.add_rotation_deformer(
        "RotHead", part=head, keys=[("ParamAngleZ", [-30, 0, 30])],
        forms=[RotationForm(angle=-30, x=-0.02, y=0.10, scale=0.9 / ppu, opacity=0.8),
               RotationForm(angle=0, x=0.00, y=0.10, scale=1.0 / ppu),
               RotationForm(angle=30, x=0.03, y=0.12, scale=1.1 / ppu, opacity=0.9)])

    # 2x2-cell warp under the rotation deformer (grid in its pixel frame), sheared by ParamWarp.
    grid, _, _ = quad_grid(-150, -300, 150, 0)
    shear = grid.copy()
    shear[0:3, 0] += [80, 80, 40]                        # top row: tapered shear
    shear[3:6, 0] += 40                                  # middle row: half shear
    warp = b.add_warp_deformer("WarpFace", 2, 2, part=head, parent=rot,
                               keys=[("ParamWarp", [0, 1])],
                               forms=[WarpForm(grid), WarpForm(shear, opacity=0.5)])

    p_head, uv_head, i_head = quad_grid(-200, -350, 200, 50, 3, 3)
    m_head = b.add_art_mesh("MeshHead", uv_head, i_head, part=head, parent=rot, texture=0,
                            forms=[MeshForm(p_head, draw_order=400)])
    p_face, uv_face, i_face = quad_grid(0.1, 0.15, 0.85, 0.9, 3, 3)   # warp 0..1 space
    b.add_art_mesh("MeshFace", uv_face, i_face, part=head, parent=warp, texture=0,
                   masks=[m_head], forms=[MeshForm(p_face, draw_order=600)])

    # Root mesh in canvas units, 2x2 keyform grid over (ParamAngleZ, ParamWarp).
    p_body, uv_body, i_body = quad_grid(-0.3, 0.05, 0.3, 0.45, 2, 2)
    forms = []
    for warp_v in (0, 1):                               # second param varies slowest
        for ang in (-30, 30):
            p = p_body.copy()
            p[:, 0] += ang / 30 * 0.05 * (1 + p[:, 1])
            p[:, 1] -= warp_v * 0.08 * (p[:, 0] + 0.3)
            forms.append(MeshForm(p, opacity=1.0 if ang < 0 else 0.6,
                                  draw_order=300 if warp_v == 0 else 700))
    b.add_art_mesh("MeshBody", uv_body, i_body, part=body, texture=1, double_sided=False,
                   keys=[("ParamAngleZ", [-30, 30]), ("ParamWarp", [0, 1])], forms=forms)
    return b.build(version=SCRATCH_VERSION)


def test_scratch():
    model = build_scratch()
    data = write(model)
    back = read(data)
    report("scratch: write/read/write stable", write(back) == data, f"v{model.version}, {len(data)} B")
    rng = np.random.default_rng(1)
    params = [{}, {"ParamAngleZ": -30}, {"ParamAngleZ": 30}, {"ParamWarp": 1},
              {"ParamWarp": 0.5}, {"ParamAngleZ": 12.5, "ParamWarp": 0.3},
              *({"ParamAngleZ": round(rng.uniform(-30, 30), 3), "ParamWarp": round(rng.uniform(0, 1), 3)}
                for _ in range(4))]
    core = core_eval(data, params)
    report("scratch: hasMocConsistency == 1", core["consistent"] == 1,
           f"Core {core['coreVersion']}, latest moc {core['latestMocVersion']}")
    report("scratch: Core loads model", core["loaded"],
           f"mocVersion {core.get('mocVersion')}, {len(core.get('drawables', {}).get('ids', []))} drawables")
    if not core["loaded"]:
        return
    d = core["drawables"]
    report("scratch: drawable ids/masks", d["ids"] == back.art_meshes.ids
           and d["masks"] == [[], [0], []], f"masks {d['masks']}")
    report("scratch: texture/flags", d["textureIndices"] == [0, 0, 1]
           and d["constantFlags"] == [4, 4, 0], f"tex {d['textureIndices']} flags {d['constantFlags']}")
    for ps, fr in zip(params, core["frames"]):
        ref = evaluate(back, ps)
        err = max(np.abs(a - b).max() for a, b in zip(ref["positions"], fr["vertexPositions"]))
        op_err = np.abs(ref["opacities"] - fr["opacities"]).max()
        orders_ok = (list(ref["draw_orders"]) == fr["drawOrders"]
                     and list(ref["render_orders"]) == fr["renderOrders"]
                     and [bool(f & 1) for f in fr["dynamicFlags"]] == list(ref["visible"]))
        report(f"scratch: Core == Python {ps or 'defaults'}",
               err < TOL and op_err < TOL and orders_ok,
               f"max|dpos| {err:.1e} max|dop| {op_err:.1e} render {fr['renderOrders']}")


def main():
    test_round_trip()
    test_scratch()
    w = max(len(r[0]) for r in rows)
    print(f"{'check':<{w}}  result  detail")
    print("-" * (w + 60))
    for name, res, detail in rows:
        print(f"{name:<{w}}  {res:<6}  {detail}")
    fails = sum(r[1] == "FAIL" for r in rows)
    fallback = [r[0] for r in rows if "fallback" in r[2]]
    print(f"\n{len(rows) - fails}/{len(rows)} passed; round-trip fallback used for "
          f"{len(fallback)} file(s){': ' + ', '.join(fallback) if fallback else ''}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
