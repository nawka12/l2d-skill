// Parameters + deformers. Rig.update(params, dt) fills part.verts (canvas px) and part.alpha for the renderer.
import { HairPhysics } from './physics.js';

// Cubism-style ids. Conventions: AngleX + = looks to viewer's right, AngleY + = up, AngleZ + = tilts to viewer's left,
// EyeBallX + = right, EyeBallY + = up, BrowY + = up, BodyAngleX + = turns to viewer's right,
// BodyAngleY + = chest up, BodyAngleZ + = leans right (clockwise on screen, unlike AngleZ).
export const PARAMS = [
  { id: 'ParamAngleX', label: 'Head X', min: -30, max: 30, def: 0 },
  { id: 'ParamAngleY', label: 'Head Y', min: -30, max: 30, def: 0 },
  { id: 'ParamAngleZ', label: 'Head Z', min: -30, max: 30, def: 0 },
  { id: 'ParamEyeLOpen', label: 'Eye L open', min: 0, max: 1, def: 1 },
  { id: 'ParamEyeROpen', label: 'Eye R open', min: 0, max: 1, def: 1 },
  { id: 'ParamEyeLSmile', label: 'Eye L Smile', min: 0, max: 1, def: 0 },
  { id: 'ParamEyeRSmile', label: 'Eye R Smile', min: 0, max: 1, def: 0 },
  { id: 'ParamEyeBallX', label: 'Eye X', min: -1, max: 1, def: 0 },
  { id: 'ParamEyeBallY', label: 'Eye Y', min: -1, max: 1, def: 0 },
  { id: 'ParamBrowLY', label: 'Brow L', min: -1, max: 1, def: 0 },
  { id: 'ParamBrowRY', label: 'Brow R', min: -1, max: 1, def: 0 },
  { id: 'ParamBrowLForm', label: 'Brow L Form', min: -1, max: 1, def: 0 },
  { id: 'ParamBrowRForm', label: 'Brow R Form', min: -1, max: 1, def: 0 },
  { id: 'ParamMouthOpenY', label: 'Mouth', min: 0, max: 1, def: 0 },
  { id: 'ParamMouthForm', label: 'Mouth Form', min: -1, max: 1, def: 0 },
  { id: 'ParamMouthX', label: 'Mouth X', min: -1, max: 1, def: 0 },
  { id: 'ParamCheek', label: 'Cheek', min: 0, max: 1, def: 0 },
  { id: 'ParamBodyAngleX', label: 'Body X', min: -10, max: 10, def: 0 },
  { id: 'ParamBodyAngleY', label: 'Body Y', min: -10, max: 10, def: 0 },
  { id: 'ParamBodyAngleZ', label: 'Body Z', min: -10, max: 10, def: 0 },
  { id: 'ParamBreath', label: 'Breath', min: 0, max: 1, def: 0 },
];

// Head turn (AngleX/Y), Live2D style: the head outline stays put and the layers slide across it (parallax).
// A layer moves k * S, where S is the soft-limited turn: S(a) = S_MAX * tanh(TURN_GAIN * a / 30) / tanh(TURN_GAIN).
const TURN_X = 0.075, TURN_Y = 0.05; // S_MAX (the nose's shift at +-30) as a fraction of face width / face height
const TURN_GAIN = 1.2; // how soon the turn saturates
const K = {
  nose: 1, glasses: 0.95, mouth_closed: 0.7, mouth_open: 0.7, cheek: 0.6, face: 0.1,
  hair_front: 0.55, hair_side_l: 0.3, hair_side_r: 0.3, hair_back: -0.3,
};
const K_EYE = 0.8; // eye whites, irises, lids, closed eyes, brows
const FEATURES = /^(eye_white|iris|lash_|crease|eye_closed|eyebrow|mouth|nose|glasses|cheek)/;
// Face base: the outline moves only K.face; inside the face oval the skin (blush, shading) drifts up to K_FACE_IN,
// and around the chin tip up to K_CHIN. Oval: centered on face_center, reaching the chin, FACE_RX * face width wide.
const K_FACE_IN = 0.45, K_CHIN = 0.25, FACE_RX = 0.42, CHIN_R = 0.25; // CHIN_R: falloff radius / face width
const K_HAIR_EDGE = 0.15; // hair_front: outer edges and top move this much, the middle of the bangs K.hair_front
// Perspective on the features at +-30: horizontal scale near the far / near eye, vertical scale (AngleY).
const PERSP_FAR = 0.85, PERSP_NEAR = 1.05, PERSP_Y = 0.94;
const BODY_ROT = 0.3; // deg of body rotation per ParamBodyAngleZ unit
// Body yaw (BodyAngleX) / pitch (BodyAngleY), 2D fake: the upper torso slides by BODY_YAW * body width / rises by
// BODY_PITCH * body height at +-10, weighted 0 at the body's bottom edge rising to 1 at BODY_W_TOP (fraction of the
// body height below its top: shoulders and neck move rigidly). The far shoulder narrows by up to BODY_PERSP * body
// width, growing as ((|u| - PERSP_U0) / (1 - PERSP_U0))^2 with u = -1..1 across the body (the neck stays rigid).
const BODY_YAW = 0.02, BODY_PITCH = 0.0125, BODY_PERSP = 0.015, BODY_W_TOP = 0.2, PERSP_U0 = 0.2;
const BREATH_SCALE = 0.01;
// Side hair on the lowered side of a Z tilt is shortened by up to this fraction (at |Z| = 30) toward its root,
// so it stays off the shoulders.
const HAIR_TUCK = 0.35;
// Blink: the upper lash slides down (and flattens to LID_SCALE) while the eye white is clipped along its lower edge;
// the lower lash rises LASH_RISE of the eye height. Between SWAP_LO and SWAP_HI the open-eye art hands over to eye_closed_*.
const LID_SCALE = 0.5, LID_TUCK = 2, LASH_RISE = 0.1, SWAP_LO = 0.045, SWAP_HI = 0.05;
// Eye smile (happy eyes), linear in the param: the lower lash rises a further SMILE_RISE of the eye height (the eye white
// is clipped there and the closing lid meets it), and the closed art bends into an arch: its centre rises CLOSED_ARCH px,
// falling off as 1 - t^2 with t = (x - mesh centre) / CLOSED_HW (corners ~fixed, the outer spikes droop).
const SMILE_RISE = 0.12, CLOSED_ARCH = 30, CLOSED_HW = 66;
// Mouth form (+1 = smile): each mouth mesh bends quadratically across its width, the centre fixed and the mesh edges
// rising MOUTH_LIFT * half-width; it also widens by MOUTH_WIDEN. -1 mirrors both (frown, narrower). Linear in the param.
const MOUTH_LIFT = 0.42, MOUTH_WIDEN = 0.05;
// Mouth X (+ = viewer's right): both mouths shift MOUTH_SHIFT * the closed mouth's width and tilt (leading edge up
// MOUTH_TILT px). Linear in the param.
const MOUTH_SHIFT = 0.12, MOUTH_TILT = 3;
// Brow form (-1 = angry, +1 = happy): each brow bends quadratically along its length, dy = a + b t + c t^2 (px, +y down,
// t = -1 at the outer end .. +1 at the inner end, toward the nose), with [a, b, c] = BROW_ANGRY * -form or
// BROW_HAPPY * form. Angry: inner end down ~13 px, outer end up ~8, arch flattened; happy: inner end up ~5, middle up 6.
// Piecewise linear in the param (kink at 0).
const BROW_ANGRY = [9, 13, -10], BROW_HAPPY = [-6, -2.5, 3.5];
const DEG = Math.PI / 180;

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;
const smoothstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };

// Eye whites get a fine grid so the lid clip edge stays crisp; the neck one so it bends smoothly; the mouths and brows
// narrow columns so the mouth-form / brow-form bends stay smooth.
const CELL = 40, EYE_CELL = 8, NECK_CELL = 10, MOUTH_CELL_X = 10, BEND_CELL_X = 12, MAX_GRID = 24;
const BENT = /^(eyebrow|eye_closed)_[lr]$/; // (not the exporter's eyebrow__warp_probe)
function makeMesh(def) {
  const cell = def.id.startsWith('eye_white') ? EYE_CELL : def.id === 'neck' ? NECK_CELL : CELL;
  const cellX = def.id.startsWith('mouth') ? MOUTH_CELL_X : BENT.test(def.id) ? BEND_CELL_X : cell;
  const cols = clamp(Math.ceil(def.w / cellX), 1, MAX_GRID), rows = clamp(Math.ceil(def.h / cell), 1, MAX_GRID);
  const n = (cols + 1) * (rows + 1), rest = new Float32Array(n * 2), uv = new Float32Array(n * 2);
  const tri = [], lines = [];
  for (let j = 0, k = 0; j <= rows; j++) {
    for (let i = 0; i <= cols; i++, k += 2) {
      uv[k] = i / cols; uv[k + 1] = j / rows;
      rest[k] = def.x + uv[k] * def.w; rest[k + 1] = def.y + uv[k + 1] * def.h;
    }
  }
  for (let j = 0; j < rows; j++) {
    for (let i = 0; i < cols; i++) {
      const a = j * (cols + 1) + i, b = a + 1, c = a + cols + 1, d = c + 1;
      tri.push(a, c, b, b, c, d);
      lines.push(a, b, a, c);
      if (i === cols - 1) lines.push(b, d);
      if (j === rows - 1) lines.push(c, d);
    }
  }
  return { rest, uv, verts: new Float32Array(rest), tri: new Uint16Array(tri), lines: new Uint16Array(lines) };
}

// Lid line (canvas y) at x: rest profile of the lash's lower edge, moved/flattened like the lash itself.
function lidAt(l, x) {
  const f = clamp((x - l.x0) / l.dx, 0, l.y.length - 1), i = Math.min(Math.floor(f), l.y.length - 2);
  const y = lerp(l.y[i], l.y[i + 1], f - i);
  return l.top + (y - l.top) * l.sc + l.d - LID_TUCK;
}

// Per-column profile value at x (neck top / fade start), linearly interpolated.
function profileAt(pr, key, x) {
  const v = pr[key], f = clamp((x - pr.x0) / pr.dx, 0, v.length - 1), i = Math.min(Math.floor(f), v.length - 2);
  return lerp(v[i], v[i + 1], f - i);
}

export class Rig {
  constructor(model) {
    this.model = model;
    this.A = model.anchors;
    const face = model.parts.find((p) => p.id === 'face');
    this.oval = { rx: FACE_RX * face.w, ry: this.A.neck.y - this.A.face_center.y };
    this.faceW = 2 * this.oval.rx; this.faceH = face.h;
    this.physics = new HairPhysics();
    this.parts = model.parts.map((def) => ({
      id: def.id, def, ...makeMesh(def), alpha: 1, tx: 0, ty: 0, sy: 1, py: 0, sway: 0, lid: null, bend: null,
      k: K[def.id] ?? K_EYE, feature: FEATURES.test(def.id),
    }));
    this.by = Object.fromEntries(this.parts.map((p) => [p.id, p]));
  }

  // snap = jump physics to rest (deterministic stills), otherwise integrate over dt.
  update(P, dt, snap = false) {
    const { A, by, oval } = this;
    if (snap) this.physics.snap(P); else this.physics.step(P, dt);
    this.setLocal(P);

    // Body: breathing scale from the bottom + yaw slide / pitch rise of the upper torso, then rotate (Z) around
    // bottom-center. Each is linear in its parameter (yaw: piecewise, kink at 0).
    const bd = by.body.def, bx = bd.x + bd.w / 2, byb = bd.y + bd.h, top = bd.y + BODY_W_TOP * bd.h;
    const ba = P.ParamBodyAngleZ * BODY_ROT * DEG, bc = Math.cos(ba), bs = Math.sin(ba), bsy = 1 + BREATH_SCALE * P.ParamBreath;
    const tx = P.ParamBodyAngleX / 10, sgx = Math.sign(tx), rise = BODY_PITCH * bd.h * P.ParamBodyAngleY / 10;
    const bodyT = (x, y) => {
      const w = smoothstep(byb, top, y), f = clamp((sgx * (x - bx) / (bd.w / 2) - PERSP_U0) / (1 - PERSP_U0), 0, 1);
      const dx = x - bx + w * tx * bd.w * (BODY_YAW - BODY_PERSP * f * f), dy = (y - byb) * bsy - w * rise;
      return [bx + bc * dx - bs * dy, byb + bs * dx + bc * dy];
    };
    const nx = A.neck.x, ny = A.neck.y, [nbx, nby] = bodyT(nx, ny);
    const hox = nbx - nx, hoy = nby - ny; // head group follows the body's neck

    // Head group: Z rotation around the neck (chin), then follow the body.
    const rz = -P.ParamAngleZ * DEG, zc = Math.cos(rz), zs = Math.sin(rz);
    const headT = (x, y) => { const dx = x - nx, dy = y - ny; return [nx + zc * dx - zs * dy + hox, ny + zs * dx + zc * dy + hoy]; };

    // Turn: soft-limited parallax shift (px at k = 1); AngleY + = up = -y. ux/uy = -1..1.
    const soft = (a) => Math.tanh(TURN_GAIN * a / 30) / Math.tanh(TURN_GAIN);
    const ux = soft(P.ParamAngleX), uy = soft(P.ParamAngleY);
    const SX = TURN_X * this.faceW * ux, SY = -TURN_Y * this.faceH * uy;
    const cx = A.face_center.x, cy = A.face_center.y, chinR = CHIN_R * this.faceW;
    // Face base shift weight: K.face on the outline, more inside the oval and around the chin tip.
    const faceK = (x, y) => {
      const ex = (x - cx) / oval.rx, ey = (y - cy) / oval.ry, cdx = x - nx, cdy = y - ny;
      const wo = Math.max(0, 1 - ex * ex - ey * ey) ** 2, wc = Math.max(0, 1 - (cdx * cdx + cdy * cdy) / (chinR * chinR)) ** 2;
      return K.face + (K_FACE_IN - K.face) * wo + (K_CHIN - K.face) * wc;
    };
    // Features: the far eye narrows, the near one widens (f'(u) = 1 - b|ux| - a ux u/E, so f' = PERSP_FAR at the
    // far eye and PERSP_NEAR at the near one); AngleY squashes them toward the nose.
    const E = (A.eye_l.x - A.eye_r.x) / 2, pa = (PERSP_NEAR - PERSP_FAR) / 2, pb = 1 - (PERSP_NEAR + PERSP_FAR) / 2;
    const fy = A.nose.y, syF = 1 - (1 - PERSP_Y) * Math.abs(uy);
    const persp = (x) => {
      const u = clamp(x - cx, -2 * E, 2 * E), rest = x - cx - u; // quadratic within 2E, linear past it
      const c0 = 1 - pb * Math.abs(ux), du = c0 - pa * ux * u / E; // slope at u, continued past the clamp
      return cx + c0 * u - pa * ux * u * u / (2 * E) + rest * du;
    };
    const hf = by.hair_front.def, hfx = hf.x + hf.w / 2, hfw = hf.w / 2;
    const turnT = (p, x, y) => {
      let k = p.k;
      if (p.feature) { x = persp(x); y = fy + (y - fy) * syF; }
      else if (p.id === 'face' || p.id === 'neck') k = faceK(x, y);
      else if (p.id === 'hair_front') {
        const ex = (x - hfx) / hfw;
        k = K_HAIR_EDGE + (k - K_HAIR_EDGE) * Math.max(0, 1 - ex * ex) * smoothstep(hf.y, hf.y + hf.h / 2, y);
      }
      return [x + k * SX, y + k * SY];
    };
    const np = A.neck_profile;

    for (const p of this.parts) {
      const { rest, verts } = p;
      if (p.id === 'body') {
        for (let i = 0; i < rest.length; i += 2) [verts[i], verts[i + 1]] = bodyT(rest[i], rest[i + 1]);
        continue;
      }
      if (p.id === 'neck') { // top follows the head (as the face does there), bottom the body
        for (let i = 0; i < rest.length; i += 2) {
          const x = rest[i], y = rest[i + 1], top = profileAt(np, 'top', x), bot = profileAt(np, 'bottom', x);
          const [tx, ty] = turnT(p, x, y), [hx, hy] = headT(tx, ty), [qx, qy] = bodyT(x, y), s = smoothstep(top, bot, y);
          verts[i] = lerp(hx, qx, s); verts[i + 1] = lerp(hy, qy, s);
        }
        continue;
      }
      const d = p.def;
      const sw = p.sway * DEG, rootX = d.x + d.w / 2, rootY = d.y;
      // hair_side_r is on the image left: it is the lowered side when Z > 0 (head tilts to the viewer's left)
      const tuck = p.id.startsWith('hair_side') ? HAIR_TUCK * clamp((p.id === 'hair_side_r' ? 1 : -1) * P.ParamAngleZ / 30, 0, 1) : 0;
      for (let i = 0; i < rest.length; i += 2) {
        let x = rest[i], y = rest[i + 1];
        if (tuck) y = rootY + (y - rootY) * (1 - tuck * clamp((y - rootY) / d.h, 0, 1));
        if (sw) { // hair sway around the root (top edge), weighted by distance^1.5
          const a = sw * Math.pow(clamp((y - rootY) / d.h, 0, 1), 1.5), c = Math.cos(a), s = Math.sin(a);
          const dx = x - rootX, dy = y - rootY;
          x = rootX + c * dx - s * dy; y = rootY + s * dx + c * dy;
        }
        x += p.tx; y = p.py + (y + p.ty - p.py) * p.sy;
        if (p.bend) { const b = p.bend, u = rest[i] - b.cx, t = u / b.hw; x += b.wide * u + b.dx; y -= (b.lift * t + b.tilt) * t; }
        if (p.lid) y = Math.min(Math.max(y, lidAt(p.lid, x)), p.lid.bottom); // keep only what is below the lid
        [x, y] = turnT(p, x, y);
        [verts[i], verts[i + 1]] = headT(x, y);
      }
    }
  }

  // Per-part local deformation (before the head group): blink, eyeballs, brows, mouth, blush, hair sway.
  // bend (mouth form / X, brow form, closed-eye smile): x += wide * u + dx, y -= (lift * t + tilt) * t, u = rest x - cx, t = u / hw.
  setLocal(P) {
    const { A, by } = this;
    for (const p of this.parts) { p.tx = p.ty = p.py = p.sway = 0; p.sy = 1; p.alpha = 1; p.lid = p.bend = null; }
    for (const s of ['l', 'r']) {
      const open = clamp(P[s === 'l' ? 'ParamEyeLOpen' : 'ParamEyeROpen'], 0, 1), e = 1 - open;
      const rc = A[`eye_${s}_rect`], pr = A[`lid_${s}`], swap = smoothstep(SWAP_LO, SWAP_HI, open), bottom = rc.y + rc.h;
      const sm = clamp(P[`ParamEye${s.toUpperCase()}Smile`], 0, 1), up = SMILE_RISE * rc.h * sm;
      const sc = lerp(LID_SCALE, 1, open), rise = LASH_RISE * rc.h * e + up;
      // total slide so the lowest lid line reaches the (raised) bottom of the eye when closed
      const dmax = bottom - LASH_RISE * rc.h - up - (pr.top + (Math.min(...pr.y) - pr.top) * LID_SCALE) + LID_TUCK - 6, d = e * dmax;
      for (const id of ['eye_white', 'iris', 'lash_lower', 'crease', 'lash_upper']) by[`${id}_${s}`].alpha = swap;
      by[`crease_${s}`].alpha = swap * smoothstep(0.4, 0.9, open);
      Object.assign(by[`lash_upper_${s}`], { py: pr.top, sy: sc, ty: d / sc });
      by[`lash_lower_${s}`].ty = -rise;
      by[`eye_white_${s}`].lid = e > 0.001 || sm > 0.001 ? { x0: pr.x0, dx: pr.dx, y: pr.y, top: pr.top, sc, d, bottom: bottom - rise } : null;
      by[`iris_${s}`].tx = P.ParamEyeBallX * 0.15 * rc.w;
      by[`iris_${s}`].ty = -P.ParamEyeBallY * 0.12 * rc.h;
      const ec = by[`eye_closed_${s}`];
      ec.alpha = 1 - swap; // closed art is drawn where the lid ends: stays home (smile only arches it)
      ec.ty = -CLOSED_ARCH * sm;
      ec.bend = { cx: ec.def.x + ec.def.w / 2, hw: CLOSED_HW, lift: -CLOSED_ARCH * sm, tilt: 0, wide: 0, dx: 0 };
      const bf = clamp(P[`ParamBrow${s.toUpperCase()}Form`], -1, 1), [a, b, c] = (bf < 0 ? BROW_ANGRY : BROW_HAPPY).map((k) => k * Math.abs(bf));
      const br = by[`eyebrow_${s}`], dir = s === 'r' ? 1 : -1; // eyebrow_r is on the image left: its inner end is +x
      br.ty = -P[`ParamBrow${s.toUpperCase()}Y`] * 10 + e * 4 + a;
      br.bend = { cx: br.def.x + br.def.w / 2, hw: br.def.w / 2, lift: -c, tilt: -b * dir, wide: 0, dx: 0 };
    }
    const m = clamp(P.ParamMouthOpenY, 0, 1), mo = by.mouth_open, oa = smoothstep(0, 0.2, m);
    Object.assign(mo, { sy: lerp(0.35, 1, m), py: mo.def.y + 0.3 * mo.def.h, alpha: oa });
    by.mouth_closed.alpha = 1 - oa;
    by.cheek.alpha = clamp(P.ParamCheek, 0, 1); // blush
    const mf = clamp(P.ParamMouthForm, -1, 1), mx = clamp(P.ParamMouthX, -1, 1), dx = mx * MOUTH_SHIFT * by.mouth_closed.def.w;
    for (const mp of [by.mouth_closed, mo]) {
      const hw = mp.def.w / 2;
      mp.bend = { cx: A.mouth.x, hw, lift: mf * MOUTH_LIFT * hw, wide: mf * MOUTH_WIDEN, dx, tilt: mx * MOUTH_TILT };
    }
    for (const id in this.physics.state) by[id].sway = this.physics.sway(id);
  }
}
