# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""Bake our rig (web/rig.js) into a Cubism model for VTube Studio:  uv run tools/export_vts.py [--name N] [--install]

Writes export/vts/<name>/ (default name "avatar"): <name>.moc3, <name>.model3.json, <name>.physics3.json,
<name>.cdi3.json, <name>.vtube.json, <name>.4096/texture_NN.png (and HideMonocle.exp3.json with a monocle). Deterministic.
Progress goes to export/vts/export.log. --install copies the folder into VTube Studio (located by tools/vts/locate.py, or
$VTS_DIR).

The rig is evaluated in Node (tools/vts/rig_eval.mjs) at every keyform grid point, so the keyforms are the rig's
own vertex positions; each art mesh is our exact rig grid (vertex i = rig vertex i). Hierarchy (the optional parts --
legs, skirt, arms, glasses, monocle, hairpin, ahoge -- and their deformers, params and physics only when the model has
them; the bust only for a full-body model, see web/physics.js):

  (root)             legs (static, no keys); skirt (BodyX x BodyY x Breath x BodyZ x Skirt, canvas units)
  Rotation_Body      root, angle on BodyAngleZ (pivot = the waist)               -> body (BodyX x BodyY x Breath x BustY)
                                                                                    arm_r / arm_l (BodyX x BodyY x Breath
                                                                                    x ArmSway)
    Rotation_Head    Z x BodyZ x BodyX x BodyY x Breath, pivot = the body's neck point
                                                                                 -> face, nose, glasses, hairpin, cheek, mouths
                                                                                    (X x Y, + the keys below)
      Warp_Eyes      X x Y: the feature turn (parallax + perspective)           -> eyes, irises, lids, brows (local only)
      Rotation_HairSide / Rotation_HairBack   X x Y: their constant turn shift   -> side / back hair (sway)
                     hair_front, ahoge: X x Y x sway directly under Rotation_Head
      Rotation_Monocle   identity, opacity = Monocle (0, 1): the toggle, no extra mesh keyforms     -> monocle (X x Y)
        Rotation_Chain   X x Y x MonocleChain: origin = the turned chain root, angle = sway           -> monocle_chain (X x Y)
    Rotation_Neck    half the head angle, same keys and pivot                   -> neck (X x Y x Z x BodyZ x Breath)

Body yaw (BodyX) / pitch (BodyY) are non-rigid on the body mesh (keyed directly; the rig's body transform is a sum of
per-parameter terms, piecewise linear in BodyX with the kink at 0, so 3 x 2 x 2 keys are exact) but a pure shift of
the neck point and the whole neck (to ~0.1 px: the far-shoulder narrowing reaches the neck's base corners): they only
move the Rotation_Head / Rotation_Neck origins (asserted below).
The bust (BustY) is a dy warp of the body mesh, linear in the param: keyed at its ends.
The skirt follows the body with a weight falling from 1 at the hip to 0.35 at the hem, then sways about the followed
hip: it is keyed directly on everything it depends on (rotations: keys spaced for the arc, see sway_keys).
The arms are body-locked (the torso's own transform) down to past their contact with the bust art, blending into a rigid
follow of the shoulder toward the hand, and bend with their sway (a turn about the followed shoulder ramping from 0 there
to the full sway at the hand): keyed directly like the body mesh (BodyX piecewise linear, BodyY and Breath linear: exact
at 3 x 2 x 2 keys; ArmSway keys spaced for the arc as for the hair); the roll is Rotation_Body's (asserted).
Face expression params (sums of per-parameter terms, linear in each, so keyed at their ends only): both mouth meshes
are X x Y x MouthOpenY x MouthForm(-1, 1) x MouthX(-1, 1) (form = quadratic corner lift + widening, X = shift + tilt);
the generated blush mesh (cheek) is X x Y x Cheek(0, 1), its opacity = Cheek. The monocle toggle (Monocle 0..1, 1 = shown)
multiplies the opacity of monocle + monocle_chain: both hang under Rotation_Monocle, an identity deformer whose two forms
carry opacity 0 / 1, so the meshes get no new keyforms. The expression HideMonocle.exp3.json (Add -1) is bound to the
vtube.json hotkey "Hide Monocle" (key 1). Each brow is BrowY(-1, 1) x
EyeOpen(0, 1) x BrowForm(-1, 0, 1) (form = quadratic bend along the brow, piecewise linear with the kink at 0).
Eye smile (raised lower lid, arched closed eye): lashes and eye_closed are EyeOpen(EYE_SWAP) x EyeSmile(0, 1); the
eye white is EyeOpen(EYE_WHITE) x EyeSmile(SMILE_WHITE) (its lid clip is piecewise); irises follow through the mask.
VTS maps MouthSmile to MouthForm and, from 0.6 up, to Cheek (blush only for a real smile; Live2D clamps the negative
part to 0); MouthX to MouthX; BrowLeftY / BrowRightY to both BrowY and BrowForm (as hiyori does); MouthSmile from
0.5 up to both EyeSmile params (a neutral face gives no eye smile). Physics outputs get no VTS mapping: VTS runs
physics3.json itself.
Rigid transforms (body/head/arm angles, pivots, neck and shoulder shifts, the chain root) are fitted from rig output,
not copied from rig.js.
Parameter conventions: Cubism's +AngleZ tilts clockwise on screen (checked on hiyori and 4 other official models);
our rig's is counter-clockwise, so AngleZ is negated. Our rig's +BodyAngleZ is already clockwise: not negated (so
VTS's FaceAngleZ leans the body the same way it tilts the head). Physics output params: see SWAY_PARAMS.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from itertools import product
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from moc3 import write                                              # noqa: E402
from moc3.builder import Builder, MeshForm, RotationForm, WarpForm  # noqa: E402
from vts.locate import find_vts                                     # noqa: E402

DEFAULT_NAME = "avatar"
OUT = ROOT / "export" / "vts" / DEFAULT_NAME
LOG = ROOT / "export" / "vts" / "export.log"
NAME, PAGE, MARGIN = DEFAULT_NAME, 4096, 8  # atlas page size; bleed margin around each part (px)
REF_EYES = 467                              # template eye-white pair width (px): S = this model's / REF_EYES

# Physics outputs: web/physics.js SPRINGS id -> (Cubism parameter, sign). The one mapping table between rig sway and
# params. Param +-1 = sign * +-(max * over), the range physics.js clamps the spring to (over: 1.3 for hair, else 1).
# Sign: +1 = the far end swings to the viewer's right (hiyori's ParamHairFront convention), so -sway (deg, + =
# clockwise) for parts hanging below their root and +sway for the ahoge, which stands up from it. ParamBustY: +1 = up
# (Cubism's Y convention); the rig's bust s is + = down.
SWAY_PARAMS = {"hair_front": ("ParamHairFront", -1), "hair_side_l": ("ParamHairSideL", -1),
               "hair_side_r": ("ParamHairSideR", -1), "hair_back": ("ParamHairBack", -1),
               "ahoge": ("ParamHairAhoge", 1), "monocle_chain": ("ParamMonocleChain", -1),
               "skirt": ("ParamSkirt", -1), "arm_r": ("ParamArmRSway", -1), "arm_l": ("ParamArmLSway", -1),
               "bust": ("ParamBustY", -1)}


def sway_range(springs, sid):
    return springs[sid]["max"] * springs[sid].get("over", 1)


# Display names and groups (cdi3), in parameter order.
PARAM_META = {
    "ParamAngleX": ("Angle X", "ParamGroupFace"), "ParamAngleY": ("Angle Y", "ParamGroupFace"),
    "ParamAngleZ": ("Angle Z", "ParamGroupFace"), "ParamCheek": ("Cheek", "ParamGroupFace"),
    "ParamEyeLOpen": ("Eye L Open", "ParamGroupEyes"), "ParamEyeROpen": ("Eye R Open", "ParamGroupEyes"),
    "ParamEyeLSmile": ("Eye L Smile", "ParamGroupEyes"), "ParamEyeRSmile": ("Eye R Smile", "ParamGroupEyes"),
    "ParamEyeBallX": ("Eyeball X", "ParamGroupEyeballs"), "ParamEyeBallY": ("Eyeball Y", "ParamGroupEyeballs"),
    "ParamBrowLY": ("Brow L Y", "ParamGroupBrows"), "ParamBrowRY": ("Brow R Y", "ParamGroupBrows"),
    "ParamBrowLForm": ("Brow L Form", "ParamGroupBrows"), "ParamBrowRForm": ("Brow R Form", "ParamGroupBrows"),
    "ParamMouthOpenY": ("Mouth Open", "ParamGroupMouth"), "ParamMouthForm": ("Mouth Form", "ParamGroupMouth"),
    "ParamMouthX": ("Mouth X", "ParamGroupMouth"),
    "ParamBodyAngleX": ("Body X", "ParamGroupBody"), "ParamBodyAngleY": ("Body Y", "ParamGroupBody"),
    "ParamBodyAngleZ": ("Body Z", "ParamGroupBody"), "ParamBreath": ("Breath", "ParamGroupBody"),
    "ParamHairFront": ("Hair Front", "ParamGroupHair"), "ParamHairSideL": ("Hair Side L", "ParamGroupHair"),
    "ParamHairSideR": ("Hair Side R", "ParamGroupHair"), "ParamHairBack": ("Hair Back", "ParamGroupHair"),
    "ParamHairAhoge": ("Ahoge", "ParamGroupHair"), "ParamMonocleChain": ("Monocle Chain", "ParamGroupAccessories"),
    "ParamMonocle": ("Monocle", "ParamGroupAccessories"),
    "ParamSkirt": ("Skirt Sway", "ParamGroupBodySway"), "ParamArmRSway": ("Arm R Sway", "ParamGroupBodySway"),
    "ParamArmLSway": ("Arm L Sway", "ParamGroupBodySway"), "ParamBustY": ("Bust Y", "ParamGroupBodySway"),
}
GROUP_NAMES = {"ParamGroupFace": "Face", "ParamGroupEyes": "Eyes", "ParamGroupEyeballs": "Eyeballs",
               "ParamGroupBrows": "Brows", "ParamGroupMouth": "Mouth", "ParamGroupBody": "Body",
               "ParamGroupBodySway": "Body Sway", "ParamGroupHair": "Hair", "ParamGroupAccessories": "Accessories"}
# Cubism part objects (organisation only; draw order is the mesh order = model.json order).
PARTS = {"PartCore": "Core", "PartHairBack": "Hair Back", "PartLegs": "Legs", "PartSkirt": "Skirt",
         "PartBody": "Body", "PartArmR": "Arm R", "PartArmL": "Arm L", "PartFace": "Face",
         "PartEyeR": "Eye R", "PartEyeL": "Eye L", "PartBrow": "Brows", "PartMouth": "Mouth", "PartGlasses": "Glasses",
         "PartMonocle": "Monocle", "PartHairpin": "Hairpin", "PartHairFront": "Hair Front",
         "PartHairSide": "Hair Side"}
PART_NEEDS = {"PartLegs": "legs", "PartSkirt": "skirt", "PartArmR": "arm_r", "PartArmL": "arm_l", "PartGlasses": "glasses",
              "PartMonocle": "monocle", "PartHairpin": "hairpin"}   # optional Cubism parts: only with this mesh

# Keys. AngleX/Y: 7 keys placed for the tanh soft limit (max interpolation error 1.5% of the turn).
XY = [-30, -20.5, -11.5, 0, 11.5, 20.5, 30]
XY_NECK = [-30, -16, 0, 16, 30]             # the neck only moves ~1/4 of the nose
Z5, B2, BR2, PM1 = [-30, -15, 0, 15, 30], [-10, 10], [0, 1], [-1, 1]
PM3 = [-1, 0, 1]                            # brow form: piecewise linear, kink at 0
B3 = [-10, 0, 10]                           # body yaw: piecewise linear, kink at 0
# Side hair shortens (tucks) on the lowered side only; its sway x tuck shape goes like (1 - tuck)^2.5 there, so the
# Z keys there scale with the sway range: 3.75 deg apart (7.5 gave 1.8 px at the full +-20.8 deg side-hair sway).
_TUCK = [round(3.75 * i, 2) for i in range(9)]
Z_TUCK = {"r": [-z for z in reversed(_TUCK)] + [30], "l": [-30] + _TUCK}
# The Core snaps a parameter within 0.001 of a key onto that key, so keys must be >= 0.002 apart and the 0.005-wide
# open->closed hand-over (smoothstep 0.045..0.05) can only be a straight ramp between its ends (opacity error <= 0.1
# for EyeOpen in 0.044..0.051; any extra key there adds a 0.002-wide flat step and is worse).
SWAP = [0, 0.045, 0.05]
EYE_SWAP = SWAP + [1]
# Eye white: the lid clamp makes a kink per vertex (dense keys), and the rig drops the clamp at open >= 0.999.
EYE_WHITE = SWAP + [round(0.05 + 0.025 * i, 4) for i in range(1, 38)] + [0.998, 1]
# Eye smile: lashes and closed art are linear in it (bilinear with EyeOpen). The eye white's lid clamps switch on above
# 0.001 (as for EyeOpen <= 0.999), hence the 0.002 key, and both lid lines move with it (a kink per vertex): quarter
# keys keep the error ~1.2 px (thirds: ~1.45).
SMILE, SMILE_WHITE = [0, 1], [0, 0.002, 0.25, 0.5, 0.75, 1]
CREASE = [0, 0.4, 0.525, 0.65, 0.775, 0.9, 1]   # crease fade smoothstep(0.4, 0.9)
MOUTH = [0, 0.05, 0.1, 0.15, 0.2, 1]           # open-mouth fade smoothstep(0, 0.2); shape is linear
B5 = [-10, -5, 0, 5, 10]                    # skirt: the +-5 deg body roll arc
# Sway rotations (hair, ahoge, skirt, arm bend) are keyed on evenly spaced keys, close enough that interpolating between two
# keys cuts the arc by at most SWAY_TOL * S px at the part's far end (see sway_keys).
SWAY_TOL = 0.4

# Warp_Eyes covers the eyes and brows (the meshes under it) plus this margin (px x S) for their local motion.
WARP_EYES_PARTS = re.compile(r"(eye_white|iris|lash_lower|lash_upper|crease|eye_closed|eyebrow)_[lr]")
WARP_MARGIN = 40
WARP_ID = "eyebrow__warp_probe"     # a fake rig part: a K_EYE feature with no local deformation


def model_scale(model):
    """S: this model's eye-white pair width / the template's (the rig's own scale for its px constants)."""
    er, el = model["anchors"]["eye_r_rect"], model["anchors"]["eye_l_rect"]
    return (el["x"] + el["w"] - er["x"]) / REF_EYES


def sway_keys(range_deg, radius, tol):
    """Keys over -1..1 for a rotation of up to +-range_deg at up to radius px. Linear interpolation between keys D deg
    apart cuts the arc by radius * (1 - cos(D / 2)); that stays <= tol. An even interval count keeps 0 a key."""
    n = int(np.ceil(2 * range_deg / (2 * np.degrees(np.arccos(1 - tol / radius)))))
    n = max(2, n + n % 2)
    return [round(float(k), 4) for k in np.linspace(-1, 1, n + 1)]


def log(msg, t0=[time.time()]):
    line = f"[{time.time() - t0[0]:6.1f}s] {msg}"
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def grid(keys):
    """Every grid point of a keyform binding, first parameter varying fastest (moc3 form order)."""
    names = [p for p, _ in keys]
    return [dict(zip(names, reversed(c))) for c in product(*[k for _, k in reversed(keys)])]


class RigEval:
    """Batch evaluation of web/rig.js at Cubism parameter values (convention mapping applied here)."""

    def __init__(self):
        info = self.run([], [])
        self.params, self.springs, self.meshes = info["params"], info["springs"], info["meshes"]
        self.body_rot, self.arm_bend = info["bodyRot"], info["armBend"]
        assert set(self.springs) <= set(SWAY_PARAMS), "physics.js SPRINGS and SWAY_PARAMS disagree"
        self.sway = {sid: v for sid, v in SWAY_PARAMS.items() if sid in self.springs}   # this model's physics outputs
        self.cub = [dict(id=p["id"], min=p["min"], max=p["max"], default=p["def"]) for p in self.params]
        self.cub += [dict(id=pid, min=-1, max=1, default=0) for pid, _ in self.sway.values()]
        self.defaults = {p["id"]: p["default"] for p in self.cub}

    @staticmethod
    def run(jobs, extra):
        r = subprocess.run(["node", str(ROOT / "tools" / "vts" / "rig_eval.mjs")], capture_output=True, text=True,
                           input=json.dumps({"extraParts": extra, "jobs": jobs}))
        if r.returncode:
            raise RuntimeError(r.stderr[-3000:])
        return json.loads(r.stdout)

    def to_rig(self, cp):
        cp = {**self.defaults, **cp}
        params = {p["id"]: cp[p["id"]] for p in self.params}
        params["ParamAngleZ"] = -cp["ParamAngleZ"]
        sway = {sid: sg * cp[pid] * sway_range(self.springs, sid) for sid, (pid, sg) in self.sway.items()}
        return {"params": params, "sway": sway}

    def eval(self, cubism_param_sets, parts, extra=()):
        jobs = [{**self.to_rig(cp), "parts": parts} for cp in cubism_param_sets]
        res = self.run(jobs, list(extra))["results"]
        return [{k: (np.array(v["verts"]).reshape(-1, 2), v["alpha"]) for k, v in r.items()} for r in res]


def fit_affine(src, dst):
    X = np.c_[src, np.ones(len(src))]
    M, *_ = np.linalg.lstsq(X, dst, rcond=None)
    A, t = M[:2].T, M[2]
    assert np.abs(X @ M - dst).max() < 1e-2, "transform is not affine"
    return A, t


def rot(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])   # y-down: + = clockwise on screen


def angle_of(A):
    return float(np.degrees(np.arctan2(A[1, 0], A[0, 0])))


def lerp_keys(v, keys, vals):
    return float(np.interp(v, keys, vals))


# ---------------------------------------------------------------- atlas
def pack(parts):
    """Shelf-pack the part PNGs (+ MARGIN each side) into PAGE-sized pages. Returns {id: (page, x, y)}."""
    order = sorted(parts, key=lambda p: (-p["th"], -p["tw"], p["id"]))    # texture size (tw, th), not canvas size
    place, page, x, y, shelf = {}, 0, 0, 0, 0
    for p in order:
        w, h = p["tw"] + 2 * MARGIN, p["th"] + 2 * MARGIN
        if x + w > PAGE:
            x, y, shelf = 0, y + shelf, 0
        if y + h > PAGE:
            page, x, y, shelf = page + 1, 0, 0, 0
        place[p["id"]] = (page, x + MARGIN, y + MARGIN)
        x, shelf = x + w, max(shelf, h)
    return place


def bleed(img):
    """Pad by MARGIN and copy the nearest visible pixel's colour into fully transparent pixels (alpha kept)."""
    a = np.zeros((img.shape[0] + 2 * MARGIN, img.shape[1] + 2 * MARGIN, 4), np.uint8)
    a[MARGIN:-MARGIN, MARGIN:-MARGIN] = img
    empty = a[..., 3] == 0
    if empty.all():
        return a
    iy, ix = ndimage.distance_transform_edt(empty, return_distances=False, return_indices=True)
    a[..., :3] = np.where(empty[..., None], a[iy, ix, :3], a[..., :3])
    return a


def build_atlas(model):
    place = pack(model["parts"])
    pages = [np.zeros((PAGE, PAGE, 4), np.uint8) for _ in range(1 + max(p[0] for p in place.values()))]
    for p in model["parts"]:
        img = np.asarray(Image.open(ROOT / "assets" / p["file"]).convert("RGBA"))
        assert img.shape[:2] == (p["th"], p["tw"]), p["id"]
        pg, x, y = place[p["id"]]
        pages[pg][y - MARGIN:y + p["th"] + MARGIN, x - MARGIN:x + p["tw"] + MARGIN] = bleed(img)
    return place, pages


# ---------------------------------------------------------------- physics / cdi / model3
# One 2-vertex pendulum per physics output (SWAY_PARAMS): (name, inputs [(param, type, weight)], vertex 1 dynamics). The
# dynamics and the X-input weights were fitted by tools/vts/tune_physics.mjs (a port of the Cubism Framework pendulum,
# driven by the same scripted motion as the physics.js springs at 60 fps; the hair rows come from an earlier pass with
# an older motion script). Run it for the fit error per output, tools/vts/plot_physics_fit.py for the curves. The Angle
# input's weight is fixed here and its Scale solved below so the static gain matches the rig; the X inputs are the
# dynamic part (a translation of the pendulum's root: the tip lags it); a negative X weight is written as Reflect. The
# hair's inputs also include BodyAngleX, which physics.js ignores (VTS links it to head turns). Skirt and arms also take
# BodyAngleZ as an X input: their springs' body-roll velocity term (vel bz) outweighs the static one, and the Angle input
# alone (its gain fixed by the rest term) cannot lag that much.
# The bust output is an Angle, as hiyori's ParamBustY: a "Y" output reads the particle's raw y offset, which rests at
# the pendulum radius (and the Web Framework never even parses its Scale), so it cannot rest at 0 as the rig does. Its
# springs have no rest term (velocity-driven only), so there is no static gain to solve: its Scale is fitted
# (dynamics["scale"]).
_HAIR_IN = [("ParamAngleX", "X", 20), ("ParamAngleZ", "Angle", 60), ("ParamBodyAngleX", "X", 20)]
PHYSICS = {
    "hair_front": ("Hair Front", _HAIR_IN, dict(radius=15, mobility=0.9, delay=0.9, accel=1)),
    "hair_side_l": ("Hair Side L", _HAIR_IN, dict(radius=20, mobility=0.9, delay=0.7, accel=2)),
    "hair_side_r": ("Hair Side R", _HAIR_IN, dict(radius=15, mobility=0.9, delay=1, accel=0.8)),
    "hair_back": ("Hair Back", _HAIR_IN, dict(radius=15, mobility=0.85, delay=0.9, accel=1.2)),
    "ahoge": ("Ahoge", [("ParamAngleX", "X", 100), ("ParamAngleZ", "Angle", 60)],
              dict(radius=4, mobility=0.81, delay=1.05, accel=0.75)),
    "monocle_chain": ("Monocle Chain", [("ParamAngleX", "X", 25), ("ParamAngleZ", "Angle", 60)],
                      dict(radius=20.5, mobility=0.95, delay=0.45, accel=3.65)),
    "skirt": ("Skirt", [("ParamBodyAngleX", "X", 100), ("ParamBodyAngleZ", "X", -94), ("ParamBodyAngleZ", "Angle", 100)],
              dict(radius=10, mobility=0.86, delay=0.4, accel=4)),
    "arm_r": ("Arm R", [("ParamBodyAngleX", "X", 100), ("ParamBodyAngleZ", "X", -96), ("ParamBodyAngleZ", "Angle", 100)],
              dict(radius=12, mobility=0.87, delay=1.05, accel=0.65)),
    "arm_l": ("Arm L", [("ParamBodyAngleX", "X", 100), ("ParamBodyAngleZ", "X", -96), ("ParamBodyAngleZ", "Angle", 100)],
              dict(radius=12, mobility=0.87, delay=1.05, accel=0.65)),
    "bust": ("Bust", [("ParamAngleY", "X", 83), ("ParamBodyAngleY", "X", 43)],
             dict(radius=18, mobility=0.79, delay=1.5, accel=1.2, scale=16.443)),
}
NORM = 10.0         # Angle normalisation: an input's range maps to +-NORM deg


def physics_json(springs, cub, body_deg):
    """physics3.json. Static gain: a spring's equilibrium in physics.js is sum(rest[u] * u) (deg), u from the params
    (hz = -Cubism AngleZ, bz = -body roll deg = -body_deg * BodyAngleZ). The Cubism pendulum settles at its Angle input
    (range +-half -> +-NORM deg, times weight / 100), output radians x Scale; Scale and Reflect (the sign) solve
    param == rig at rest. Outputs with no rest term (the bust) take their fitted Scale from PHYSICS."""
    du = {"ParamAngleZ": ("hz", -1.0), "ParamBodyAngleZ": ("bz", -body_deg)}   # d u / d Cubism param
    half = {p["id"]: (p["max"] - p["min"]) / 2 for p in cub}
    settings, dictionary = [], []
    for i, (sid, (pid, sign)) in enumerate(((k, v) for k, v in SWAY_PARAMS.items() if k in springs), 1):
        name, inputs, d = PHYSICS[sid]
        rest = springs[sid]["rest"]
        angle_in = [(src, w) for src, t, w in inputs if t == "Angle"]
        scale, reflect = d.get("scale", 1.0), False
        if rest:
            assert "scale" not in d, f"{sid}: Scale is solved from its rest terms"
            (src, w), = angle_in
            u, k = du[src]
            assert set(rest) == {u}, f"{sid}: rest terms {rest} are not driven by its Angle input {src}"
            g = sign * rest[u] * k / sway_range(springs, sid)          # d param / d Cubism input param, at rest
            scale, reflect = abs(g) * half[src] / np.radians(NORM * w / 100), g < 0
        settings.append({
            "Id": f"PhysicsSetting{i}",
            "Input": [{"Source": {"Target": "Parameter", "Id": src}, "Weight": abs(w), "Type": t, "Reflect": w < 0}
                      for src, t, w in inputs],
            "Output": [{"Destination": {"Target": "Parameter", "Id": pid}, "VertexIndex": 1,
                        "Scale": round(float(scale), 3), "Weight": 100, "Type": "Angle", "Reflect": bool(reflect)}],
            "Vertices": [
                {"Position": {"X": 0, "Y": 0}, "Mobility": 1, "Delay": 1, "Acceleration": 1, "Radius": 0},
                {"Position": {"X": 0, "Y": d["radius"]}, "Mobility": d["mobility"], "Delay": d["delay"],
                 "Acceleration": d["accel"], "Radius": d["radius"]}],
            "Normalization": {"Position": {"Minimum": -10, "Default": 0, "Maximum": 10},
                              "Angle": {"Minimum": -NORM, "Default": 0, "Maximum": NORM}}})
        dictionary.append({"Id": f"PhysicsSetting{i}", "Name": name})
    return {"Version": 3, "Meta": {
        "PhysicsSettingCount": len(settings),
        "TotalInputCount": sum(len(s["Input"]) for s in settings),
        "TotalOutputCount": sum(len(s["Output"]) for s in settings),
        "VertexCount": sum(len(s["Vertices"]) for s in settings),
        "EffectiveForces": {"Gravity": {"X": 0, "Y": -1}, "Wind": {"X": 0, "Y": 0}},
        "PhysicsDictionary": dictionary}, "PhysicsSettings": settings}


def fit_spec():
    """Everything tools/vts/tune_physics.mjs needs from here: the physics3 settings as written (static gains solved) with
    the rig-side mapping of each output (SWAY_PARAMS sign, sway range) and the Cubism parameter ranges."""
    rig = RigEval()
    doc = physics_json(rig.springs, rig.cub, rig.body_rot)
    return {"bodyRot": rig.body_rot, "springs": rig.springs, "paramRange": {c["id"]: [c["min"], c["max"]] for c in rig.cub},
            "outputs": [{"id": sid, "param": pid, "sign": sign, "range": sway_range(rig.springs, sid),
                         "name": PHYSICS[sid][0], "setting": st}
                        for (sid, (pid, sign)), st in zip(rig.sway.items(), doc["PhysicsSettings"])]}


def cdi_json(param_ids, part_ids):
    groups = {PARAM_META[i][1] for i in param_ids}
    return {"Version": 3,
            "Parameters": [{"Id": i, "GroupId": PARAM_META[i][1], "Name": PARAM_META[i][0]} for i in param_ids],
            "ParameterGroups": [{"Id": g, "GroupId": "", "Name": n} for g, n in GROUP_NAMES.items() if g in groups],
            "Parts": [{"Id": i, "Name": PARTS[i]} for i in part_ids],
            "CombinedParameters": [["ParamAngleX", "ParamAngleY"], ["ParamEyeBallX", "ParamEyeBallY"]]}


def model3_json(n_pages):
    return {"Version": 3,
            "FileReferences": {"Moc": f"{NAME}.moc3",
                               "Textures": [f"{NAME}.{PAGE}/texture_{i:02d}.png" for i in range(n_pages)],
                               "Physics": f"{NAME}.physics3.json", "DisplayInfo": f"{NAME}.cdi3.json"},
            "Groups": [{"Target": "Parameter", "Name": "EyeBlink", "Ids": ["ParamEyeLOpen", "ParamEyeROpen"]},
                       {"Target": "Parameter", "Name": "LipSync", "Ids": ["ParamMouthOpenY"]}]}


def dump_json(path, obj):
    path.write_text(json.dumps(obj, indent="\t", ensure_ascii=False) + "\n")


# ---------------------------------------------------------- VTube Studio
VTS_MODELS_SUBDIR = Path("VTube Studio_Data") / "StreamingAssets" / "Live2DModels"
TEMPLATE = ROOT / "tools" / "vts" / "vtube_template.json"  # hiyori.vtube.json with hiyori content emptied
HOTKEY_TEMPLATE = ROOT / "tools" / "vts" / "hotkey_template.json"   # akari's "Heart Eyes" hotkey (key 1, ScreenButton 1)
# Monocle toggle: the expression adds -1 to ParamMonocle (default 1 -> 0), bound to key "1" (VTS "N1").
HIDE_MONOCLE_FILE = "HideMonocle.exp3.json"
HIDE_MONOCLE = {"Type": "Live2D Expression", "Parameters": [{"Id": "ParamMonocle", "Value": -1, "Blend": "Add"}]}

# Full body (web/rig.js FULL_BODY): the template's SavedModelPosition frames a bust-up (scale 4.7), so a full-body model gets one
# that shows the whole body. VTS 1.35.10 (decompiled): the Live2D camera is orthographic, size 60 = 120 world units visible
# top to bottom whatever the window; the Cubism model is scaled 87 world units per Cubism unit (canvas px / PPU, PPU = canvas
# width); SavedModelPosition is its parent's transform, so a point (x, y Cubism units from the canvas centre, y up) lands at
# Position + 87 * Scale * (x, y) from the window centre, and Scale 1 shows 120 / 87 = 1.38 Cubism units of height.
FULL_BODY = re.compile(r"arm_[lr]|skirt|legs")
VTS_VISIBLE_HEIGHT, VTS_UNITS_PER_CUBISM_UNIT = 120, 87
FULL_BODY_FILL = 0.9                                        # the parts' height as a share of the window height

ICON_FACE_SCALE = 1.6                                       # icon side = 1.6 x the face part's width
# (Name, Input, input range, OutputLive2D, output range, smoothing): copied from hiyori.vtube.json, same Input->Output.
# Eye-open and mouth-open outputs use the 0..1 range of our parameters (hiyori's 1.9 / 2.3 would overshoot).
# ParamBreath: VTS's auto-breath entry (no Input, UseBreathing), as in moona_starry / 03005_004.vtube.json.
VTS_PARAMS = [
    ("Auto Breath", "", (0, 1), "ParamBreath", (0, 1), 0),
    ("Face Left/Right Rotation", "FaceAngleX", (-30, 30), "ParamAngleX", (-30, 30), 15),
    ("Face Up/Down Rotation", "FaceAngleY", (-20, 20), "ParamAngleY", (-30, 30), 15),
    ("Face Lean Rotation", "FaceAngleZ", (-30, 30), "ParamAngleZ", (-30, 30), 30),
    ("Body Rotation X", "FaceAngleX", (-30, 30), "ParamBodyAngleX", (-10, 10), 20),
    ("Body Rotation Y", "FaceAngleY", (-30, 30), "ParamBodyAngleY", (-10, 10), 20),
    ("Body Rotation Z", "FaceAngleZ", (-30, 30), "ParamBodyAngleZ", (-10, 10), 20),
    ("Eye Open Right", "EyeOpenLeft", (0, 1), "ParamEyeLOpen", (0, 1), 10),
    ("Eye Open Left", "EyeOpenRight", (0, 1), "ParamEyeROpen", (0, 1), 10),
    ("Eye X", "EyeRightX", (-1, 1), "ParamEyeBallX", (1, -1), 15),
    ("Eye Y", "EyeRightY", (-1, 1), "ParamEyeBallY", (-1, 1), 15),
    ("Brow Height Left", "BrowLeftY", (0, 1), "ParamBrowLY", (-1, 1), 10),
    ("Brow Height Right", "BrowRightY", (0, 1), "ParamBrowRY", (-1, 1), 10),
    ("Brow Form Left", "BrowLeftY", (0, 1), "ParamBrowLForm", (-1, 1), 15),
    ("Brow Form Right", "BrowRightY", (0, 1), "ParamBrowRForm", (-1, 1), 15),
    ("Mouth Open", "MouthOpen", (0, 1), "ParamMouthOpenY", (0, 1), 0),
    ("Mouth Smile", "MouthSmile", (0, 1), "ParamMouthForm", (-1, 1), 0),
    ("Mouth Position X", "MouthX", (-1, 1), "ParamMouthX", (-1, 1), 20),
    ("Blush when smiling", "MouthSmile", (0.6, 1), "ParamCheek", (0, 1), 45),
    ("Eye Smile Right", "MouthSmile", (0.5, 1), "ParamEyeLSmile", (0, 1), 10),
    ("Eye Smile Left", "MouthSmile", (0.5, 1), "ParamEyeRSmile", (0, 1), 10),
]


def model_id(name):
    """VTS ModelID: a uuid derived from the name, so re-exports keep VTS's saved state and two models never share one."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"l2d-vtuber-template:{name}").hex


def set_name(name):
    """Switch the module to another model name (NAME, OUT); verify_vts.py uses this too."""
    global NAME, OUT
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"--name must be letters, digits, '_' or '-': {name!r}")
    NAME, OUT = name, ROOT / "export" / "vts" / name


def vts_models_dir():
    vts = find_vts()
    return vts / VTS_MODELS_SUBDIR if vts else None


def hide_monocle_hotkey():
    h = json.loads(HOTKEY_TEMPLATE.read_text())
    h.update({"HotkeyID": uuid.uuid5(uuid.NAMESPACE_URL, f"l2d-vtuber-template:{NAME}:HideMonocle").hex,
              "Name": "Hide Monocle", "Action": "ToggleExpression", "File": HIDE_MONOCLE_FILE, "FadeSecondsAmount": 0.3})
    h["Triggers"]["Trigger1"] = "N1"
    return h


def full_body_position(model):
    """SavedModelPosition showing every part (the union of their canvas rects) centred, FULL_BODY_FILL of the window high."""
    W, H = model["canvas"]["w"], model["canvas"]["h"]
    x0, x1 = min(p["x"] for p in model["parts"]), max(p["x"] + p["w"] for p in model["parts"])
    y0, y1 = min(p["y"] for p in model["parts"]), max(p["y"] + p["h"] for p in model["parts"])
    s = FULL_BODY_FILL * VTS_VISIBLE_HEIGHT / VTS_UNITS_PER_CUBISM_UNIT / ((y1 - y0) / W)
    k = VTS_UNITS_PER_CUBISM_UNIT * s / W                     # canvas px -> world units
    return {"Position": {"x": round((W / 2 - (x0 + x1) / 2) * k, 4), "y": round(((y0 + y1) / 2 - H / 2) * k, 4), "z": 0.0},
            "Rotation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
            "Scale": {"x": round(s, 4), "y": round(s, 4), "z": 1.0}}


def vtube_json(cdi_ids, model):
    d = json.loads(TEMPLATE.read_text())
    if any(FULL_BODY.fullmatch(p["id"]) for p in model["parts"]):
        d["SavedModelPosition"] = full_body_position(model)
    d["Hotkeys"] = [hide_monocle_hotkey()] if "ParamMonocle" in cdi_ids else []
    d["Name"], d["ModelID"] = NAME, model_id(NAME)
    d["FileReferences"] = {"Icon": "icon.png", "Model": f"{NAME}.model3.json", "IdleAnimation": "",
                           "IdleAnimationWhenTrackingLost": ""}
    d["ParameterSettings"] = [
        {"Folder": "", "Name": name, "Input": inp, "InputRangeLower": il, "InputRangeUpper": ih,
         "OutputRangeLower": ol, "OutputRangeUpper": oh, "ClampInput": False, "ClampOutput": False,
         "UseBlinking": False, "UseBreathing": out == "ParamBreath", "OutputLive2D": out, "Smoothing": sm, "Minimized": False}
        for name, inp, (il, ih), out, (ol, oh), sm in VTS_PARAMS]
    for s in d["ParameterSettings"]:
        assert s["OutputLive2D"] in cdi_ids, s["OutputLive2D"]
    return d


def write_icon(model):
    face = next(p for p in model["parts"] if p["id"] == "face")
    c = model["anchors"]["face_center"]
    with Image.open(next(p for p in (ROOT / "assets" / "raw" / f"master.{x}" for x in ("png", "jpg", "jpeg"))
                         if p.exists())) as src:     # read-only
        k = src.width / model["canvas"]["w"]         # canvas units -> master px (the canvas may be a tile scale)
        side = round(ICON_FACE_SCALE * face["w"] * k)
        x, y = round(c["x"] * k - side / 2), round(c["y"] * k - side / 2)
        icon = src.convert("RGB").crop((x, y, x + side, y + side)).resize((256, 256), Image.LANCZOS)
    icon.save(OUT / "icon.png", optimize=False)


def install():
    dest = vts_models_dir() / NAME
    vt = dest / f"{NAME}.vtube.json"
    keep, extra = {}, []           # state VTS saved (model position, save counter); everything else is ours
    if vt.exists():
        prev = json.loads(vt.read_text())
        keep = {k: prev[k] for k in ("SavedModelPosition", "ModelSaveMetadata") if k in prev}
        ours = {h["HotkeyID"] for h in json.loads((OUT / vt.name).read_text())["Hotkeys"]}
        extra = [h for h in prev.get("Hotkeys", []) if h.get("HotkeyID") not in ours]   # hotkeys the user added in VTS
    shutil.copytree(OUT, dest, dirs_exist_ok=True)   # also keeps files VTS added (items_pinned_to_model.json)
    if keep or extra:
        new = json.loads(vt.read_text())
        dump_json(vt, {**new, **keep, "Hotkeys": new["Hotkeys"] + extra})
    log(f"installed {OUT.relative_to(ROOT)} -> {dest} (kept VTS-saved {', '.join(keep) or 'nothing'}; "
        f"{len(extra)} user hotkey(s) kept)")


# ---------------------------------------------------------------- bake
def fit_rotation(src, dst):
    """dst = R(angle) (src - p) + p: returns (angle deg, fixed point p); asserts the map is that rotation."""
    A, t = fit_affine(src, dst)
    ang = angle_of(A)
    assert np.abs(A - rot(ang)).max() < 1e-5, "not a rotation"
    return ang, np.linalg.solve(np.eye(2) - A, t)


def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("")
    model = json.loads((ROOT / "assets" / "model.json").read_text())
    A = model["anchors"]
    S = model_scale(model)
    n = np.array([A["neck"]["x"], A["neck"]["y"]])
    W, H = model["canvas"]["w"], model["canvas"]["h"]
    ppu, origin = float(W), np.array([W / 2, H / 2])        # Cubism export convention (PPU = width, centred)
    rig = RigEval()
    ids = {p["id"] for p in model["parts"]}
    log(f"rig: {len(rig.meshes)} meshes, {sum(len(m['rest']) // 2 for m in rig.meshes.values())} vertices, S = {S:.4f}")

    # --- rigid transforms, fitted from rig output
    rest = {k: np.array(m["rest"]).reshape(-1, 2) for k, m in rig.meshes.items()}
    arms = {a: pa for a, pa in (("arm_r", "ParamArmRSway"), ("arm_l", "ParamArmLSway")) if a in ids}
    body3 = ("ParamBodyAngleX", "ParamBodyAngleY", "ParamBreath")       # body params besides the roll (BodyZ)
    shifts = [dict(zip(body3, c)) for c in product(B3, B3, BR2)]
    probe = [{"ParamBodyAngleZ": bz} for bz in (-10, 10)] + [{"ParamAngleZ": z} for z in (-30, 30)] + shifts
    probe += [{**c, "ParamBodyAngleZ": bz, **{p: bz / 10 for p in arms.values()}} for c in shifts[::5] for bz in (-10, 10)]
    probe += [{pa: s} for pa in arms.values() for s in (-1, 1)]
    nc = 4 + len(shifts)                                                # first combo probe
    nr = nc + 2 * len(shifts[::5])                                      # first arm sway probe
    r = rig.eval(probe, ["body", "face", "neck", *({"legs"} & ids), *arms])
    assert "legs" not in ids or all(np.abs(o["legs"][0] - rest["legs"]).max() == 0 for o in r), "legs are not static"
    body_fit = {bz: fit_affine(rest["body"], o["body"][0]) for bz, o in zip((-10, 10), r)}
    A10, t10 = body_fit[10]
    pivot = np.linalg.solve(np.eye(2) - A10, t10)            # body roll pivot (fixed point)
    body_angle = {bz: angle_of(body_fit[bz][0]) for bz in (-10, 10)}
    for bz, (Ab, tb) in body_fit.items():                     # the roll is a pure rotation about the pivot
        assert np.abs(Ab - rot(body_angle[bz])).max() < 1e-6 and np.abs(Ab @ pivot + tb - pivot).max() < 1e-2
    head_angle = {z: angle_of(fit_affine(rest["face"], o["face"][0])[0]) for z, o in zip((-30, 30), r[2:4])}
    for z, o in zip((-30, 30), r[2:4]):                      # head pivot must be anchors.neck
        assert np.abs(rot(head_angle[z]) @ (rest["face"] - n).T + n[:, None] - o["face"][0].T).max() < 1e-2
    # Arms (rig.js "Full body, arms"). At rest body params the sway is a bend: every vertex turns about the shoulder anchor
    # by an angle ramping from 0 at the bend start t0 (rig.js: the upper arm stays body-locked) to the full sway at the hand
    # anchor; mirror-symmetric in sway.
    arm_p, arm_sway, arm_t = {}, {}, {}
    for i, (aid, pa) in enumerate(arms.items()):
        s = aid[-1]
        p, hd = np.array([A[f"shoulder_{s}"]["x"], A[f"shoulder_{s}"]["y"]]), np.array([A[f"hand_{s}"]["x"], A[f"hand_{s}"]["y"]])
        t = arm_t[aid] = (rest[aid] - p) @ (hd - p) / ((hd - p) @ (hd - p))
        d0, ang = rest[aid] - p, []
        for k in (0, 1):
            d1 = r[nr + 2 * i + k][aid][0] - p
            assert np.abs(np.hypot(*d1.T) - np.hypot(*d0.T)).max() < 1e-3, f"{aid}: sway is not a turn about the shoulder"
            ang.append(np.degrees(np.arctan2(d0[:, 0] * d1[:, 1] - d0[:, 1] * d1[:, 0], (d0 * d1).sum(1))))
        assert np.abs(ang[0] + ang[1]).max() < 1e-4, f"{aid}: sway bend is not mirror-symmetric"
        assert np.abs(ang[1][t <= rig.arm_bend[aid]]).max() < 1e-6, f"{aid}: the body-locked upper arm moves with sway"
        full = ang[1][t >= 1]
        assert len(full) and np.abs(full - full[0]).max() < 1e-4, f"{aid}: not rigid at the full angle past the hand anchor"
        arm_p[aid], arm_sway[aid] = p, float(full[0])
    # ... and with the body: at every yaw / pitch / breath shift, unrolled and rolled, with sway at both ends, the arms' t <= t0
    # vertices sit exactly where the torso puts their rest points (bodyT, read through rig_eval's bodyAt), and the roll is a
    # rotation of the unrolled arm about the body pivot (what Rotation_Body does to the keyed mesh).
    flat = lambda c: {pa: c for pa in arms.values()}                                       # noqa: E731
    unrolled = [{**c, **flat(sw)} for c in shifts for sw in (-1, 1)] if arms else []
    rolled = [{**c, "ParamBodyAngleZ": bz} for c in unrolled for bz in (-10, 10)]
    pts = np.concatenate([rest[aid] for aid in arms] or [np.zeros((0, 2))])
    res = rig.run([{**rig.to_rig(cp), "parts": list(arms), "bodyAt": pts.ravel().tolist()} for cp in unrolled + rolled],
                  [])["results"] if arms else []
    lock_err = 0.0
    for k, (cp, o) in enumerate(zip(unrolled + rolled, res)):
        bt = np.split(np.array(o["bodyAt"]["verts"]).reshape(-1, 2), [len(rest["arm_r"])])
        for (aid, pa), want in zip(arms.items(), bt):
            v, lock = np.array(o[aid]["verts"]).reshape(-1, 2), arm_t[aid] <= rig.arm_bend[aid]
            lock_err = max(lock_err, np.abs(v[lock] - want[lock]).max())
            if k >= len(unrolled):
                u = np.array(res[(k - len(unrolled)) // 2][aid]["verts"]).reshape(-1, 2)
                ba = body_angle[cp["ParamBodyAngleZ"]]
                assert np.abs(v - ((rot(ba) @ (u - pivot).T).T + pivot)).max() < 1e-2, f"{aid}: roll is not the body's at {cp}"
    assert lock_err < 1e-3, f"arms: the body-locked part leaves the torso ({lock_err:.4f} px)"
    # Neck point shifts (canvas px, unrolled body) per (BodyX, BodyY, Breath): the head group and the whole neck follow
    # them rigidly -- then both roll with the body.
    neck_d, neck_v, neck_err = {}, {}, 0.0
    for c, o in zip(shifts, r[4:nc]):
        k = tuple(c[p] for p in body3)
        neck_d[k], neck_v[k] = (o["face"][0] - rest["face"]).mean(0), o["neck"][0]
        assert np.abs(o["face"][0] - rest["face"] - neck_d[k]).max() < 1e-3, f"head does not follow rigidly at {c}"
    for (bx, by, br), v in neck_v.items():    # the neck mesh is keyed on Breath only: yaw/pitch must shift it rigidly
        sh = neck_d[(bx, by, br)] - neck_d[(0, 0, br)]
        neck_err = max(neck_err, np.abs(v - neck_v[(0, 0, br)] - sh).max())
    assert neck_err < 0.1 * S, f"neck: body yaw/pitch is not a shift ({neck_err:.3f} px)"
    for c, o in zip(probe[nc:nr], r[nc:nr]):   # ... and roll with the body about the pivot
        ba, k = body_angle[c["ParamBodyAngleZ"]], tuple(c[p] for p in body3)
        sh = rot(ba) @ (n + neck_d[k] - pivot) + pivot - n     # head: translated, not rotated
        assert np.abs(o["face"][0] - rest["face"] - sh).max() < 1e-2, f"head does not follow the rolled body at {c}"
    log(f"body pivot {pivot.round(2)}, angle(BZ=10) {body_angle[10]:.4f} deg, head angle(Z=30) "
        f"{head_angle[30]:.4f} deg, neck shift BX=10 {neck_d[(10, 0, 0)].round(3)}, BY=10 "
        f"{neck_d[(0, 10, 0)].round(3)}, breath=1 {neck_d[(0, 0, 1)].round(3)}; neck yaw/pitch non-rigid part "
        f"{neck_err:.3f} px (not baked)")
    if arms:
        log("arms: " + ", ".join(f"{aid} shoulder {arm_p[aid].round(2)}, bend from t {rig.arm_bend[aid]:.4f} to 1, "
                                 f"sway(+1) {arm_sway[aid]:.3f} deg at the hand" for aid in arms)
            + f"; body-locked part vs bodyT {lock_err:.2e} px")

    def body_roll(cp):    # Rotation_Body angle
        return lerp_keys(cp.get("ParamBodyAngleZ", 0), B2, [body_angle[-10], body_angle[10]])

    def head_rel(cp):     # Rotation_Head angle relative to Rotation_Body
        return lerp_keys(cp.get("ParamAngleZ", 0), [-30, 30], [head_angle[-30], head_angle[30]]) - body_roll(cp)

    def frame_origin(cp):  # Rotation_Head / Rotation_Neck origin in the body frame (px); keys only
        return n + neck_d[tuple(cp.get(p, 0) for p in body3)] - pivot

    b = Builder(W, H, pixels_per_unit=ppu, origin=tuple(origin))
    for p in rig.cub:
        b.add_parameter(p["id"], p["min"], p["max"], p["default"])
    part_ids = [pid for pid in PARTS if PART_NEEDS.get(pid, "body") in ids]
    part = {pid: b.add_part(pid) for pid in part_ids}

    # --- deformers
    d_body = b.add_rotation_deformer(
        "Rotation_Body", part=part["PartCore"], keys=[("ParamBodyAngleZ", B2)],
        forms=[RotationForm(angle=body_angle[bz], x=(pivot[0] - origin[0]) / ppu, y=(pivot[1] - origin[1]) / ppu,
                            scale=1 / ppu) for bz in B2])
    body3_keys = [("ParamBodyAngleX", B3), ("ParamBodyAngleY", B2), ("ParamBreath", BR2)]
    head_keys = [("ParamAngleZ", [-30, 30]), ("ParamBodyAngleZ", B2), ("ParamBodyAngleX", B3),
                 ("ParamBodyAngleY", B2), ("ParamBreath", BR2)]
    d_head = b.add_rotation_deformer(
        "Rotation_Head", part=part["PartCore"], parent=d_body, keys=head_keys,
        forms=[RotationForm(angle=head_rel(c), x=frame_origin(c)[0], y=frame_origin(c)[1]) for c in grid(head_keys)])
    d_neck = b.add_rotation_deformer(
        "Rotation_Neck", part=part["PartBody"], parent=d_body, keys=head_keys,
        forms=[RotationForm(angle=head_rel(c) / 2, x=frame_origin(c)[0], y=frame_origin(c)[1])
               for c in grid(head_keys)])

    # Warp_Eyes: a rig probe grid over the eyes and brows (+ margin), turned like them.
    eb = np.array([[p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"]] for p in model["parts"]
                   if WARP_EYES_PARTS.fullmatch(p["id"])])
    m = WARP_MARGIN * S
    wx, wy = eb[:, 0].min() - m, eb[:, 1].min() - m
    ww, wh = eb[:, 2].max() + m - wx, eb[:, 3].max() + m - wy
    warp_probe = {"id": WARP_ID, "file": "", "x": wx, "y": wy, "w": ww, "h": wh}
    xy_keys = [("ParamAngleX", XY), ("ParamAngleY", XY)]
    xy = grid(xy_keys)
    chain, mono = "ParamMonocleChain", "monocle" in ids
    r = rig.eval(xy + [{**c, chain: 1} for c in xy if mono], ["hair_side_l", "hair_back", WARP_ID] + ["monocle_chain"] * mono,
                 extra=[warp_probe])
    r, r_chain = r[:len(xy)], r[len(xy):]
    probe_mesh = rig.run([], [warp_probe])["meshes"][WARP_ID]
    cols = int(round(1 / probe_mesh["uv"][2])) if len(probe_mesh["uv"]) > 2 else 1
    rows = len(probe_mesh["uv"]) // 2 // (cols + 1) - 1
    d_eyes = b.add_warp_deformer("Warp_Eyes", rows, cols, part=part["PartFace"], parent=d_head, keys=xy_keys,
                                 forms=[WarpForm(o[WARP_ID][0] - n) for o in r])
    shift = {}
    for pid in ("hair_side_l", "hair_back"):
        d = [o[pid][0] - rest[pid] for o in r]
        assert max(np.abs(x - x[0]).max() for x in d) < 1e-3, f"{pid}: turn is not a pure shift"
        shift[pid] = [x[0] for x in d]
    d_side = b.add_rotation_deformer("Rotation_HairSide", part=part["PartHairSide"], parent=d_head, keys=xy_keys,
                                     forms=[RotationForm(x=s[0], y=s[1]) for s in shift["hair_side_l"]])
    d_back = b.add_rotation_deformer("Rotation_HairBack", part=part["PartHairBack"], parent=d_head, keys=xy_keys,
                                     forms=[RotationForm(x=s[0], y=s[1]) for s in shift["hair_back"]])
    log(f"deformers: Warp_Eyes {cols}x{rows} cells over ({wx:.0f}, {wy:.0f}, {ww:.0f}, {wh:.0f})")
    if mono:   # Rotation_Chain: the chain's sway is a rigid rotation about its turned root (fitted per X x Y grid point).
        chain_fit = [fit_rotation(o0["monocle_chain"][0], o1["monocle_chain"][0]) for o0, o1 in zip(r, r_chain)]
        chain_angle = chain_fit[0][0]
        assert all(abs(a - chain_angle) < 1e-4 for a, _ in chain_fit), "chain sway angle depends on the turn"
        chain_root = {(c["ParamAngleX"], c["ParamAngleY"]): p for c, (_, p) in zip(xy, chain_fit)}
        chain_keys = xy_keys + [(chain, PM1)]
        d_mono = b.add_rotation_deformer(      # identity; the toggle's opacity multiplies into both meshes below it
            "Rotation_Monocle", part=part["PartMonocle"], parent=d_head, keys=[("ParamMonocle", BR2)],
            forms=[RotationForm(opacity=o) for o in BR2])
        d_chain = b.add_rotation_deformer(
            "Rotation_Chain", part=part["PartMonocle"], parent=d_mono, keys=chain_keys,
            forms=[RotationForm(angle=c[chain] * chain_angle, x=chain_root[(c["ParamAngleX"], c["ParamAngleY"])][0] - n[0],
                                y=chain_root[(c["ParamAngleX"], c["ParamAngleY"])][1] - n[1]) for c in grid(chain_keys)])
        log(f"Rotation_Chain: sway(+1) {chain_angle:.3f} deg about the turned root (rest {chain_root[(0, 0)].round(2)})")

    # Sway keys per rotating part: the arc's radius = the farthest vertex from the spring's root.
    def root_of(sid):
        d, rt = next(p for p in model["parts"] if p["id"] == sid), rig.springs[sid]["root"]
        if rt in ("top", "bottom"):
            return np.array([d["x"] + d["w"] / 2, d["y"] + (d["h"] if rt == "bottom" else 0)])
        return np.array([A[rt]["x"], A[rt]["y"]])
    sk = {sid: sway_keys(sway_range(rig.springs, sid), np.hypot(*(rest[sid] - root_of(sid)).T).max(), SWAY_TOL * S)
          for sid in ("hair_front", "hair_side_l", "hair_side_r", "hair_back", "ahoge", "skirt", "arm_r", "arm_l")
          if sid in rig.springs}
    log("sway keys: " + ", ".join(f"{sid} {len(k)}" for sid, k in sk.items()))

    # --- art meshes: (keys, parent, local-space transform, part, masks)
    def to_head(v, cp):    # canvas px at BX = Breath = 0 -> Rotation_Head frame
        return (rot(-head_rel(cp)) @ (v - n).T).T

    def to_neck(v, cp):    # canvas px -> Rotation_Neck frame (through the body rotation)
        ba = body_roll(cp)
        o = pivot + rot(ba) @ frame_origin(cp)
        return (rot(-(ba + head_rel(cp) / 2)) @ (v - o).T).T

    to_warp = lambda v, cp: (v - [wx, wy]) / [ww, wh]                             # noqa: E731
    to_body = lambda v, cp: v - pivot                                              # noqa: E731
    to_root = lambda v, cp: (v - origin) / ppu                                     # noqa: E731
    to_chain = lambda v, cp: v - chain_root[(cp["ParamAngleX"], cp["ParamAngleY"])]  # noqa: E731
    bust = [("ParamBustY", PM1)] if "bust" in rig.springs else []
    side = {"l": "L", "r": "R"}
    mouth_keys = [("ParamMouthOpenY", MOUTH), ("ParamMouthForm", PM1), ("ParamMouthX", PM1)]   # linear: ends only
    spec = {"hair_back": ([("ParamHairBack", sk["hair_back"])], d_back, to_head, "PartHairBack"),
            "body": (body3_keys + bust, d_body, to_body, "PartBody"),
            "neck": ([("ParamAngleX", XY_NECK), ("ParamAngleY", XY_NECK), ("ParamAngleZ", Z5),
                      ("ParamBodyAngleZ", B2), ("ParamBreath", BR2)], d_neck, to_neck, "PartBody"),
            "face": (xy_keys, d_head, to_head, "PartFace"),
            "nose": (xy_keys, d_head, to_head, "PartFace"),
            "cheek": (xy_keys + [("ParamCheek", BR2)], d_head, to_head, "PartFace"),     # opacity = Cheek
            "mouth_closed": (xy_keys + mouth_keys, d_head, to_head, "PartMouth"),
            "mouth_open": (xy_keys + mouth_keys, d_head, to_head, "PartMouth"),
            "hair_front": (xy_keys + [("ParamHairFront", sk["hair_front"])], d_head, to_head, "PartHairFront")}
    optional = {   # id: () -> spec entry, used only when the model has the part
        "legs": lambda: ([], -1, to_root, "PartLegs"),
        "skirt": lambda: (body3_keys + [("ParamBodyAngleZ", B5), ("ParamSkirt", sk["skirt"])], -1, to_root, "PartSkirt"),
        "arm_r": lambda: (body3_keys + [("ParamArmRSway", sk["arm_r"])], d_body, to_body, "PartArmR"),
        "arm_l": lambda: (body3_keys + [("ParamArmLSway", sk["arm_l"])], d_body, to_body, "PartArmL"),
        "glasses": lambda: (xy_keys, d_head, to_head, "PartGlasses"),
        "monocle_chain": lambda: (xy_keys, d_chain, to_chain, "PartMonocle"),
        "monocle": lambda: (xy_keys, d_mono, to_head, "PartMonocle"),                    # opacity via Rotation_Monocle
        "hairpin": lambda: (xy_keys, d_head, to_head, "PartHairpin"),
        "ahoge": lambda: (xy_keys + [("ParamHairAhoge", sk["ahoge"])], d_head, to_head, "PartHairFront")}
    spec |= {pid: f() for pid, f in optional.items() if pid in ids}
    for s, U in side.items():
        eye = f"ParamEye{U}Open"
        smile = f"ParamEye{U}Smile"
        spec |= {f"eye_white_{s}": ([(eye, EYE_WHITE), (smile, SMILE_WHITE)], d_eyes, to_warp, f"PartEye{U}"),
                 f"iris_{s}": ([(eye, EYE_SWAP), ("ParamEyeBallX", PM1), ("ParamEyeBallY", PM1)], d_eyes, to_warp,
                               f"PartEye{U}"),
                 f"lash_lower_{s}": ([(eye, EYE_SWAP), (smile, SMILE)], d_eyes, to_warp, f"PartEye{U}"),
                 f"crease_{s}": ([(eye, CREASE)], d_eyes, to_warp, f"PartEye{U}"),
                 f"lash_upper_{s}": ([(eye, EYE_SWAP), (smile, SMILE)], d_eyes, to_warp, f"PartEye{U}"),
                 f"eye_closed_{s}": ([(eye, EYE_SWAP), (smile, SMILE)], d_eyes, to_warp, f"PartEye{U}"),
                 f"eyebrow_{s}": ([(f"ParamBrow{U}Y", PM1), (eye, [0, 1]), (f"ParamBrow{U}Form", PM3)], d_eyes,
                                  to_warp, "PartBrow"),
                 f"hair_side_{s}": ([(f"ParamHairSide{U}", sk[f"hair_side_{s}"]), ("ParamAngleZ", Z_TUCK[s])],
                                    d_side, to_head, "PartHairSide")}
    assert set(spec) == {p["id"] for p in model["parts"]}

    place, pages = build_atlas(model)
    log(f"atlas: {len(pages)} page(s) of {PAGE}px")
    # One rig evaluation per distinct parameter set, returning only the meshes keyed there.
    uniq, n_forms = {}, 0
    for p in model["parts"]:
        for cp in grid(spec[p["id"]][0]):
            uniq.setdefault(json.dumps(cp, sort_keys=True), (cp, []))[1].append(p["id"])
            n_forms += 1
    jobs = [{**rig.to_rig(cp), "parts": ids} for cp, ids in uniq.values()]
    res = rig.run(jobs, [])["results"]
    lookup = {k: {pid: (np.array(o["verts"]).reshape(-1, 2), o["alpha"]) for pid, o in r.items()}
              for k, r in zip(uniq, res)}
    log(f"baked {n_forms} mesh keyforms from {len(jobs)} rig evaluations")

    mesh_index = {p["id"]: i for i, p in enumerate(model["parts"])}
    for p in model["parts"]:
        pid = p["id"]
        keys, parent, to_local, cub_part = spec[pid]
        forms = []
        for cp in grid(keys):
            v, alpha = lookup[json.dumps(cp, sort_keys=True)][pid]
            forms.append(MeshForm(to_local(v, cp), opacity=alpha))
        m = rig.meshes[pid]
        uv = np.array(m["uv"]).reshape(-1, 2)
        pg, ax, ay = place[pid]
        # moc3 UVs are stored v-down (row / height); the Core reports them flipped (1 - v), as hiyori shows.
        # The texture is the part PNG at its own size (tw, th), which differs from its canvas rect (w, h).
        uv = np.c_[(ax + uv[:, 0] * p["tw"]) / PAGE, (ay + uv[:, 1] * p["th"]) / PAGE]
        masks = [mesh_index[p["clip"]]] if p.get("clip") else []
        b.add_art_mesh(pid, uv, m["tri"], forms, keys=keys, part=part[cub_part], parent=parent, texture=pg,
                       masks=masks)

    moc = write(b.build(version=1))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{NAME}.moc3").write_bytes(moc)
    (OUT / f"{NAME}.{PAGE}").mkdir(exist_ok=True)
    for i, pg in enumerate(pages):
        Image.fromarray(pg).save(OUT / f"{NAME}.{PAGE}" / f"texture_{i:02d}.png", optimize=False)
    dump_json(OUT / f"{NAME}.model3.json", model3_json(len(pages)))
    dump_json(OUT / f"{NAME}.physics3.json", physics_json(rig.springs, rig.cub, body_angle[10] / 10))
    dump_json(OUT / f"{NAME}.cdi3.json", cdi_json([p["id"] for p in rig.cub], part_ids))
    if mono:
        dump_json(OUT / HIDE_MONOCLE_FILE, HIDE_MONOCLE)
    dump_json(OUT / f"{NAME}.vtube.json", vtube_json({p["id"] for p in rig.cub}, model))
    write_icon(model)
    log(f"wrote {OUT.relative_to(ROOT)}: moc3 {len(moc) / 1e6:.2f} MB, {len(spec)} meshes, {n_forms} mesh keyforms")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--name", default=DEFAULT_NAME, help="model name = output folder and file prefix (default: %(default)s)")
    ap.add_argument("--fit-spec", action="store_true",
                    help="print the physics fit spec (JSON, for tools/vts/tune_physics.mjs) and exit; no bake")
    ap.add_argument("--install", action="store_true",
                    help="after exporting, copy the export into VTube Studio's Live2DModels (found via tools/vts/locate.py)")
    args = ap.parse_args()
    try:
        set_name(args.name)
    except ValueError as e:
        sys.exit(str(e))
    if args.fit_spec:
        print(json.dumps(fit_spec()))
        sys.exit(0)
    if args.install and not (vts_models_dir() and vts_models_dir().is_dir()):   # check before the long bake
        sys.exit("--install: VTube Studio folder not found (drive unmounted?). Set VTS_DIR to the 'VTube Studio' "
                 "folder (the one containing 'VTube Studio.exe') or install it through Steam.")
    main()
    if args.install:
        install()
