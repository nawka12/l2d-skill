# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "scipy"]
# ///
"""Bake our rig (web/rig.js) into a Cubism model for VTube Studio:  uv run tools/export_vts.py [--name N] [--install]

Writes export/vts/<name>/ (default name "avatar"): <name>.moc3, <name>.model3.json, <name>.physics3.json,
<name>.cdi3.json, <name>.vtube.json and <name>.4096/texture_00.png. Deterministic. Progress goes to
export/vts/export.log. --install copies the folder into VTube Studio (located by tools/vts/locate.py, or $VTS_DIR).

The rig is evaluated in Node (tools/vts/rig_eval.mjs) at every keyform grid point, so the keyforms are the rig's
own vertex positions; each art mesh is our exact rig grid (vertex i = rig vertex i). Hierarchy:

  Rotation_Body      root, angle on BodyAngleZ (pivot = body bottom-centre)     -> body (BodyX x BodyY x Breath)
    Rotation_Head    Z x BodyZ x BodyX x BodyY x Breath, pivot = the body's neck point
                                                                                 -> face, nose, glasses, cheek, mouths
                                                                                    (X x Y, + the keys below)
      Warp_Eyes      X x Y: the feature turn (parallax + perspective)           -> eyes, irises, lids, brows (local only)
      Rotation_HairSide / Rotation_HairBack   X x Y: their constant turn shift   -> side / back hair (sway)
                     hair_front: X x Y x sway directly under Rotation_Head
    Rotation_Neck    half the head angle, same keys and pivot                   -> neck (X x Y x Z x BodyZ x Breath)

Body yaw (BodyX) / pitch (BodyY) are non-rigid on the body mesh (keyed directly; the rig's body transform is a sum of
per-parameter terms, piecewise linear in BodyX with the kink at 0, so 3 x 2 x 2 keys are exact) but a pure shift of
the neck point and the whole neck: they only move the Rotation_Head / Rotation_Neck origins (asserted below).
Face expression params (sums of per-parameter terms, linear in each, so keyed at their ends only): both mouth meshes
are X x Y x MouthOpenY x MouthForm(-1, 1) x MouthX(-1, 1) (form = quadratic corner lift + widening, X = shift + tilt);
the generated blush mesh (cheek) is X x Y x Cheek(0, 1), its opacity = Cheek. Each brow is BrowY(-1, 1) x
EyeOpen(0, 1) x BrowForm(-1, 0, 1) (form = quadratic bend along the brow, piecewise linear with the kink at 0).
Eye smile (raised lower lid, arched closed eye): lashes and eye_closed are EyeOpen(EYE_SWAP) x EyeSmile(0, 1); the
eye white is EyeOpen(EYE_WHITE) x EyeSmile(SMILE_WHITE) (its lid clip is piecewise); irises follow through the mask.
VTS maps MouthSmile to MouthForm and, from 0.6 up, to Cheek (blush only for a real smile; Live2D clamps the negative
part to 0); MouthX to MouthX; BrowLeftY / BrowRightY to both BrowY and BrowForm (as hiyori does); MouthSmile from
0.5 up to both EyeSmile params (a neutral face gives no eye smile).
Rigid transforms (body/head angles, pivots, neck shifts) are fitted from rig output, not copied from rig.js.
Parameter conventions: Cubism's +AngleZ tilts clockwise on screen (checked on hiyori and 4 other official models);
our rig's is counter-clockwise, so AngleZ is negated. Our rig's +BodyAngleZ is already clockwise: not negated (so
VTS's FaceAngleZ leans the body the same way it tilts the head). Hair params: +1 = tip swings to the viewer's right
(hiyori's ParamHairFront convention) = -(rig sway range).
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
SWAY_RANGE = 1.3                            # physics.js clamps the sway to +-1.3 * max: hair param +-1 = that

HAIR_PARAMS = {"hair_front": "ParamHairFront", "hair_side_l": "ParamHairSideL",
               "hair_side_r": "ParamHairSideR", "hair_back": "ParamHairBack"}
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
}
GROUP_NAMES = {"ParamGroupFace": "Face", "ParamGroupEyes": "Eyes", "ParamGroupEyeballs": "Eyeballs",
               "ParamGroupBrows": "Brows", "ParamGroupMouth": "Mouth", "ParamGroupBody": "Body",
               "ParamGroupHair": "Hair"}
# Cubism part objects (organisation only; draw order is the mesh order = model.json order).
PARTS = {"PartCore": "Core", "PartHairBack": "Hair Back", "PartBody": "Body", "PartFace": "Face",
         "PartEyeR": "Eye R", "PartEyeL": "Eye L", "PartBrow": "Brows", "PartMouth": "Mouth",
         "PartGlasses": "Glasses", "PartHairFront": "Hair Front", "PartHairSide": "Hair Side"}

# Keys. AngleX/Y: 7 keys placed for the tanh soft limit (max interpolation error 1.5% of the turn).
XY = [-30, -20.5, -11.5, 0, 11.5, 20.5, 30]
XY_NECK = [-30, -16, 0, 16, 30]             # the neck only moves ~1/4 of the nose
Z5, B2, BR2, PM1 = [-30, -15, 0, 15, 30], [-10, 10], [0, 1], [-1, 1]
PM3 = [-1, 0, 1]                            # brow form: piecewise linear, kink at 0
B3 = [-10, 0, 10]                           # body yaw: piecewise linear, kink at 0
# Side hair shortens (tucks) on the lowered side only; its sway x tuck shape goes like (1 - tuck)^2.5 there.
Z_TUCK = {"r": [-30, -22.5, -15, -7.5, 0, 30], "l": [-30, 0, 7.5, 15, 22.5, 30]}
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
HAIR3, HAIR5 = [-1, 0, 1], [-1, -0.5, 0, 0.5, 1]

# Probe grid for Warp_Eyes: a fake rig part whose id makes it a K_EYE feature with no local deformation.
WARP_EYES = {"id": "eyebrow__warp_probe", "file": "", "x": 595, "y": 562, "w": 540, "h": 256}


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
        self.params, self.hair, self.meshes = info["params"], info["hair"], info["meshes"]
        self.cub = [dict(id=p["id"], min=p["min"], max=p["max"], default=p["def"]) for p in self.params]
        self.cub += [dict(id=pid, min=-1, max=1, default=0) for pid in HAIR_PARAMS.values()]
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
        sway = {part: -cp[pid] * SWAY_RANGE * self.hair[part]["max"] for part, pid in HAIR_PARAMS.items()}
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
    order = sorted(parts, key=lambda p: (-p["h"], -p["w"], p["id"]))
    place, page, x, y, shelf = {}, 0, 0, 0, 0
    for p in order:
        w, h = p["w"] + 2 * MARGIN, p["h"] + 2 * MARGIN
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
        assert img.shape[:2] == (p["h"], p["w"]), p["id"]
        pg, x, y = place[p["id"]]
        pages[pg][y - MARGIN:y + p["h"] + MARGIN, x - MARGIN:x + p["w"] + MARGIN] = bleed(img)
    return place, pages


# ---------------------------------------------------------------- physics / cdi / model3
def physics_json(hair):
    """One pendulum per hair param, modelled on hiyori's hair settings. See tune notes in the report."""
    # Static gain: rig sway = gz * AngleZ (deg); Cubism's pendulum settles at the input angle, output in radians
    # times Scale. Input: AngleZ (Angle, weight W) normalised +-30 -> +-NORM deg. So
    #   param = Scale * rad(Z/30 * NORM * W/100)  ==  gz * Z / (SWAY_RANGE * max)
    NORM, W_Z = 10.0, 60
    # Dynamics: fitted by tools/vts/tune_physics.mjs (a port of the Cubism Framework pendulum driven by the same
    # head motion as physics.js at 60 fps; it roughly halves the RMS error vs. no sway). AngleX enters as a root
    # translation (weight W_X); BodyAngleX too, which physics.js ignores (VTS links it to head turns).
    W_X, W_BODY = 20, 20
    dyn = {"hair_front": dict(radius=15, mobility=0.9, delay=0.9, accel=1),
           "hair_side_l": dict(radius=20, mobility=0.9, delay=0.7, accel=2),
           "hair_side_r": dict(radius=15, mobility=0.9, delay=1, accel=0.8),
           "hair_back": dict(radius=15, mobility=0.85, delay=0.9, accel=1.2)}
    names = {"hair_front": "Hair Front", "hair_side_l": "Hair Side L", "hair_side_r": "Hair Side R",
             "hair_back": "Hair Back"}
    settings, dictionary = [], []
    for i, (part, pid) in enumerate(HAIR_PARAMS.items(), 1):
        c, d = hair[part], dyn[part]
        scale = c["gz"] * 30 / (SWAY_RANGE * c["max"]) / np.radians(NORM * W_Z / 100)
        settings.append({
            "Id": f"PhysicsSetting{i}",
            "Input": [
                {"Source": {"Target": "Parameter", "Id": "ParamAngleX"}, "Weight": W_X, "Type": "X", "Reflect": False},
                {"Source": {"Target": "Parameter", "Id": "ParamAngleZ"}, "Weight": W_Z, "Type": "Angle",
                 "Reflect": False},
                {"Source": {"Target": "Parameter", "Id": "ParamBodyAngleX"}, "Weight": W_BODY, "Type": "X",
                 "Reflect": False}],
            "Output": [{"Destination": {"Target": "Parameter", "Id": pid}, "VertexIndex": 1,
                        "Scale": round(float(scale), 3), "Weight": 100, "Type": "Angle", "Reflect": False}],
            "Vertices": [
                {"Position": {"X": 0, "Y": 0}, "Mobility": 1, "Delay": 1, "Acceleration": 1, "Radius": 0},
                {"Position": {"X": 0, "Y": d["radius"]}, "Mobility": d["mobility"], "Delay": d["delay"],
                 "Acceleration": d["accel"], "Radius": d["radius"]}],
            "Normalization": {"Position": {"Minimum": -10, "Default": 0, "Maximum": 10},
                              "Angle": {"Minimum": -NORM, "Default": 0, "Maximum": NORM}}})
        dictionary.append({"Id": f"PhysicsSetting{i}", "Name": names[part]})
    return {"Version": 3, "Meta": {
        "PhysicsSettingCount": len(settings),
        "TotalInputCount": sum(len(s["Input"]) for s in settings),
        "TotalOutputCount": sum(len(s["Output"]) for s in settings),
        "VertexCount": sum(len(s["Vertices"]) for s in settings),
        "EffectiveForces": {"Gravity": {"X": 0, "Y": -1}, "Wind": {"X": 0, "Y": 0}},
        "PhysicsDictionary": dictionary}, "PhysicsSettings": settings}


def cdi_json(param_ids):
    return {"Version": 3,
            "Parameters": [{"Id": i, "GroupId": PARAM_META[i][1], "Name": PARAM_META[i][0]} for i in param_ids],
            "ParameterGroups": [{"Id": g, "GroupId": "", "Name": n} for g, n in GROUP_NAMES.items()],
            "Parts": [{"Id": i, "Name": n} for i, n in PARTS.items()],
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


def vtube_json(cdi_ids):
    d = json.loads(TEMPLATE.read_text())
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
    side = round(ICON_FACE_SCALE * face["w"])
    x, y = round(c["x"] - side / 2), round(c["y"] - side / 2)
    with Image.open(next(p for p in (ROOT / "assets" / "raw" / f"master.{x}" for x in ("png", "jpg", "jpeg"))
                         if p.exists())) as src:     # read-only
        icon = src.convert("RGB").crop((x, y, x + side, y + side)).resize((256, 256), Image.LANCZOS)
    icon.save(OUT / "icon.png", optimize=False)


def install():
    dest = vts_models_dir() / NAME
    vt = dest / f"{NAME}.vtube.json"
    keep = {}                      # state VTS saved (model position, save counter); everything else is ours
    if vt.exists():
        prev = json.loads(vt.read_text())
        keep = {k: prev[k] for k in ("SavedModelPosition", "ModelSaveMetadata") if k in prev}
    shutil.copytree(OUT, dest, dirs_exist_ok=True)   # also keeps files VTS added (items_pinned_to_model.json)
    if keep:
        dump_json(vt, {**json.loads(vt.read_text()), **keep})
    log(f"installed {OUT.relative_to(ROOT)} -> {dest} (kept VTS-saved {', '.join(keep) or 'nothing'})")


# ---------------------------------------------------------------- bake
def main():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("")
    model = json.loads((ROOT / "assets" / "model.json").read_text())
    A = model["anchors"]
    n = np.array([A["neck"]["x"], A["neck"]["y"]])
    W, H = model["canvas"]["w"], model["canvas"]["h"]
    ppu, origin = float(W), np.array([W / 2, H / 2])        # Cubism export convention (PPU = width, centred)
    rig = RigEval()
    log(f"rig: {len(rig.meshes)} meshes, {sum(len(m['rest']) // 2 for m in rig.meshes.values())} vertices")

    # --- rigid transforms, fitted from rig output
    rest = {k: np.array(m["rest"]).reshape(-1, 2) for k, m in rig.meshes.items()}
    body3 = ("ParamBodyAngleX", "ParamBodyAngleY", "ParamBreath")       # body params besides the roll (BodyZ)
    shifts = [dict(zip(body3, c)) for c in product(B3, B3, BR2)]
    probe = [{"ParamBodyAngleZ": bz} for bz in (-10, 10)] + [{"ParamAngleZ": z} for z in (-30, 30)] + shifts
    probe += [{**c, "ParamBodyAngleZ": bz} for c in shifts[::5] for bz in (-10, 10)]
    r = rig.eval(probe, ["body", "face", "neck"])
    body_fit = {bz: fit_affine(rest["body"], o["body"][0]) for bz, o in zip((-10, 10), r)}
    A10, t10 = body_fit[10]
    pivot = np.linalg.solve(np.eye(2) - A10, t10)            # body roll pivot (fixed point)
    body_angle = {bz: angle_of(body_fit[bz][0]) for bz in (-10, 10)}
    for bz, (Ab, tb) in body_fit.items():                     # the roll is a pure rotation about the pivot
        assert np.abs(Ab - rot(body_angle[bz])).max() < 1e-6 and np.abs(Ab @ pivot + tb - pivot).max() < 1e-2
    head_angle = {z: angle_of(fit_affine(rest["face"], o["face"][0])[0]) for z, o in zip((-30, 30), r[2:4])}
    for z, o in zip((-30, 30), r[2:4]):                      # head pivot must be anchors.neck
        assert np.abs(rot(head_angle[z]) @ (rest["face"] - n).T + n[:, None] - o["face"][0].T).max() < 1e-2
    # Neck point shift (canvas px, unrolled body) per (BodyX, BodyY, Breath): the head group follows it rigidly,
    # and so does the whole neck (the rig keeps yaw/pitch rigid there) -- then both roll with the body.
    neck_d, neck_v = {}, {}
    for c, o in zip(shifts, r[4:4 + len(shifts)]):
        k = tuple(c[p] for p in body3)
        neck_d[k], neck_v[k] = (o["face"][0] - rest["face"]).mean(0), o["neck"][0]
        assert np.abs(o["face"][0] - rest["face"] - neck_d[k]).max() < 1e-3, f"head does not follow rigidly at {c}"
    for (bx, by, br), v in neck_v.items():    # the neck mesh is keyed on Breath only: yaw/pitch must shift it rigidly
        sh = neck_d[(bx, by, br)] - neck_d[(0, 0, br)]
        assert np.abs(v - neck_v[(0, 0, br)] - sh).max() < 1e-3, f"neck: body yaw/pitch is not a shift at {bx, by, br}"
    for c, o in zip(probe[4 + len(shifts):], r[4 + len(shifts):]):   # ... and rolls with the body about the pivot
        R = rot(body_angle[c["ParamBodyAngleZ"]])
        sh = R @ (n + neck_d[tuple(c[p] for p in body3)] - pivot) + pivot - n     # head: translated, not rotated
        assert np.abs(o["face"][0] - rest["face"] - sh).max() < 1e-2, f"head does not follow the rolled body at {c}"
    log(f"body pivot {pivot.round(2)}, angle(BZ=10) {body_angle[10]:.4f} deg, head angle(Z=30) "
        f"{head_angle[30]:.4f} deg, neck shift BX=10 {neck_d[(10, 0, 0)].round(3)}, BY=10 "
        f"{neck_d[(0, 10, 0)].round(3)}, breath=1 {neck_d[(0, 0, 1)].round(3)}")

    def body_roll(cp):    # Rotation_Body angle
        return lerp_keys(cp.get("ParamBodyAngleZ", 0), B2, [body_angle[-10], body_angle[10]])

    def head_rel(cp):     # Rotation_Head angle relative to Rotation_Body
        return lerp_keys(cp.get("ParamAngleZ", 0), [-30, 30], [head_angle[-30], head_angle[30]]) - body_roll(cp)

    def frame_origin(cp):  # Rotation_Head / Rotation_Neck origin in the body frame (px); keys only
        return n + neck_d[tuple(cp.get(p, 0) for p in body3)] - pivot

    b = Builder(W, H, pixels_per_unit=ppu, origin=tuple(origin))
    for p in rig.cub:
        b.add_parameter(p["id"], p["min"], p["max"], p["default"])
    part = {pid: b.add_part(pid) for pid in PARTS}

    # --- deformers
    d_body = b.add_rotation_deformer(
        "Rotation_Body", part=part["PartCore"], keys=[("ParamBodyAngleZ", B2)],
        forms=[RotationForm(angle=body_angle[bz], x=(pivot[0] - origin[0]) / ppu, y=(pivot[1] - origin[1]) / ppu,
                            scale=1 / ppu) for bz in B2])
    head_keys = [("ParamAngleZ", [-30, 30]), ("ParamBodyAngleZ", B2), ("ParamBodyAngleX", B3),
                 ("ParamBodyAngleY", B2), ("ParamBreath", BR2)]
    d_head = b.add_rotation_deformer(
        "Rotation_Head", part=part["PartCore"], parent=d_body, keys=head_keys,
        forms=[RotationForm(angle=head_rel(c), x=frame_origin(c)[0], y=frame_origin(c)[1]) for c in grid(head_keys)])
    d_neck = b.add_rotation_deformer(
        "Rotation_Neck", part=part["PartBody"], parent=d_body, keys=head_keys,
        forms=[RotationForm(angle=head_rel(c) / 2, x=frame_origin(c)[0], y=frame_origin(c)[1])
               for c in grid(head_keys)])

    xy_keys = [("ParamAngleX", XY), ("ParamAngleY", XY)]
    xy = grid(xy_keys)
    r = rig.eval(xy, ["hair_side_l", "hair_back", WARP_EYES["id"]], extra=[WARP_EYES])
    probe_mesh = rig.run([], [WARP_EYES])["meshes"][WARP_EYES["id"]]
    cols = int(round(1 / probe_mesh["uv"][2])) if len(probe_mesh["uv"]) > 2 else 1
    rows = len(probe_mesh["uv"]) // 2 // (cols + 1) - 1
    d_eyes = b.add_warp_deformer("Warp_Eyes", rows, cols, part=part["PartFace"], parent=d_head, keys=xy_keys,
                                 forms=[WarpForm(o[WARP_EYES["id"]][0] - n) for o in r])
    shift = {}
    for pid in ("hair_side_l", "hair_back"):
        d = [o[pid][0] - rest[pid] for o in r]
        assert max(np.abs(x - x[0]).max() for x in d) < 1e-3, f"{pid}: turn is not a pure shift"
        shift[pid] = [x[0] for x in d]
    d_side = b.add_rotation_deformer("Rotation_HairSide", part=part["PartHairSide"], parent=d_head, keys=xy_keys,
                                     forms=[RotationForm(x=s[0], y=s[1]) for s in shift["hair_side_l"]])
    d_back = b.add_rotation_deformer("Rotation_HairBack", part=part["PartHairBack"], parent=d_head, keys=xy_keys,
                                     forms=[RotationForm(x=s[0], y=s[1]) for s in shift["hair_back"]])
    log(f"deformers: Warp_Eyes {cols}x{rows} cells")

    # --- art meshes: (keys, parent, local-space transform, part, masks)
    wx, wy, ww, wh = (WARP_EYES[k] for k in ("x", "y", "w", "h"))

    def to_head(v, cp):    # canvas px at BX = Breath = 0 -> Rotation_Head frame
        return (rot(-head_rel(cp)) @ (v - n).T).T

    def to_neck(v, cp):    # canvas px -> Rotation_Neck frame (through the body rotation)
        ba = body_roll(cp)
        o = pivot + rot(ba) @ frame_origin(cp)
        return (rot(-(ba + head_rel(cp) / 2)) @ (v - o).T).T

    to_warp = lambda v, cp: (v - [wx, wy]) / [ww, wh]           # noqa: E731
    to_body = lambda v, cp: v - pivot                            # noqa: E731
    side = {"l": "L", "r": "R"}
    mouth_keys = [("ParamMouthOpenY", MOUTH), ("ParamMouthForm", PM1), ("ParamMouthX", PM1)]   # linear: ends only
    spec = {"hair_back": ([("ParamHairBack", HAIR3)], d_back, to_head, "PartHairBack"),
            "body": ([("ParamBodyAngleX", B3), ("ParamBodyAngleY", B2), ("ParamBreath", BR2)], d_body, to_body,
                     "PartBody"),
            "neck": ([("ParamAngleX", XY_NECK), ("ParamAngleY", XY_NECK), ("ParamAngleZ", Z5),
                      ("ParamBodyAngleZ", B2), ("ParamBreath", BR2)], d_neck, to_neck, "PartBody"),
            "face": (xy_keys, d_head, to_head, "PartFace"),
            "nose": (xy_keys, d_head, to_head, "PartFace"),
            "cheek": (xy_keys + [("ParamCheek", BR2)], d_head, to_head, "PartFace"),     # opacity = Cheek
            "mouth_closed": (xy_keys + mouth_keys, d_head, to_head, "PartMouth"),
            "mouth_open": (xy_keys + mouth_keys, d_head, to_head, "PartMouth"),
            "glasses": (xy_keys, d_head, to_head, "PartGlasses"),
            "hair_front": (xy_keys + [("ParamHairFront", HAIR3)], d_head, to_head, "PartHairFront")}
    for s, S in side.items():
        eye = f"ParamEye{S}Open"
        smile = f"ParamEye{S}Smile"
        spec |= {f"eye_white_{s}": ([(eye, EYE_WHITE), (smile, SMILE_WHITE)], d_eyes, to_warp, f"PartEye{S}"),
                 f"iris_{s}": ([(eye, EYE_SWAP), ("ParamEyeBallX", PM1), ("ParamEyeBallY", PM1)], d_eyes, to_warp,
                               f"PartEye{S}"),
                 f"lash_lower_{s}": ([(eye, EYE_SWAP), (smile, SMILE)], d_eyes, to_warp, f"PartEye{S}"),
                 f"crease_{s}": ([(eye, CREASE)], d_eyes, to_warp, f"PartEye{S}"),
                 f"lash_upper_{s}": ([(eye, EYE_SWAP), (smile, SMILE)], d_eyes, to_warp, f"PartEye{S}"),
                 f"eye_closed_{s}": ([(eye, EYE_SWAP), (smile, SMILE)], d_eyes, to_warp, f"PartEye{S}"),
                 f"eyebrow_{s}": ([(f"ParamBrow{S}Y", PM1), (eye, [0, 1]), (f"ParamBrow{S}Form", PM3)], d_eyes,
                                  to_warp, "PartBrow"),
                 f"hair_side_{s}": ([(f"ParamHairSide{S}", HAIR5), ("ParamAngleZ", Z_TUCK[s])], d_side, to_head,
                                    "PartHairSide")}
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
        uv = np.c_[(ax + uv[:, 0] * p["w"]) / PAGE, (ay + uv[:, 1] * p["h"]) / PAGE]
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
    dump_json(OUT / f"{NAME}.physics3.json", physics_json(rig.hair))
    dump_json(OUT / f"{NAME}.cdi3.json", cdi_json([p["id"] for p in rig.cub]))
    dump_json(OUT / f"{NAME}.vtube.json", vtube_json({p["id"] for p in rig.cub}))
    write_icon(model)
    log(f"wrote {OUT.relative_to(ROOT)}: moc3 {len(moc) / 1e6:.2f} MB, {len(spec)} meshes, {n_forms} mesh keyforms")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--name", default=DEFAULT_NAME, help="model name = output folder and file prefix (default: %(default)s)")
    ap.add_argument("--install", action="store_true",
                    help="after exporting, copy the export into VTube Studio's Live2DModels (found via tools/vts/locate.py)")
    args = ap.parse_args()
    try:
        set_name(args.name)
    except ValueError as e:
        sys.exit(str(e))
    if args.install and not (vts_models_dir() and vts_models_dir().is_dir()):   # check before the long bake
        sys.exit("--install: VTube Studio folder not found (drive unmounted?). Set VTS_DIR to the 'VTube Studio' "
                 "folder (the one containing 'VTube Studio.exe') or install it through Steam.")
    main()
    if args.install:
        install()
