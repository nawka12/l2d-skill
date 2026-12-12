// Fit Cubism physics3 pendulum settings to our hair springs (web/physics.js):  node tools/vts/tune_physics.mjs
//
// Drives both with the same head motion at 60 fps (AngleX/AngleZ sweeps + a held tilt) and grid-searches each hair's
// pendulum (radius, mobility, delay, acceleration) and the AngleX input weight to minimise the squared difference
// of the hair parameter. The Cubism side is a port of the Cubism Framework's CubismPhysics (updateParticles,
// normalizeParameterValue, getOutputAngle); it is a model of what VTS runs, not VTS itself.
// Prints the best settings as JSON (pasted into export_vts.py's physics_json).
import { HAIR, HairPhysics } from '../../web/physics.js';

const FPS = 60, DT = 1 / FPS, T = 8, SWAY_RANGE = 1.3, NORM = 10, W_Z = 60, AIR = 5, THRESH = 0.001;

// Head motion (Cubism convention: Z_cub = -Z_rig): quick turns, a held tilt, a shake, then rest.
const motion = (t) => {
  const x = t < 1 ? 30 * Math.sin(Math.PI * t) : t < 2.5 ? 0 : t < 3 ? 25 : t < 4 ? 25 * Math.cos(6 * (t - 3)) : 0;
  const z = t < 1 ? 0 : t < 1.2 ? 100 * (t - 1) : t < 2.5 ? 20 : t < 2.7 ? 20 - 100 * (t - 2.5) : t < 4 ? 0
    : t < 5.5 ? 15 * Math.sin(5 * (t - 4)) : 0;
  return { x, z };
};
const N = Math.round(T * FPS);

function rigResponse(id) {
  const ph = new HairPhysics(), out = [];
  ph.snap({ ParamAngleX: 0, ParamAngleZ: 0 });
  for (let i = 0; i < N; i++) {
    const { x, z } = motion(i * DT);
    ph.step({ ParamAngleX: x, ParamAngleZ: -z }, DT);
    out.push(-ph.sway(id) / (SWAY_RANGE * HAIR[id].max)); // hair param, Cubism sign
  }
  return out;
}

// --- Cubism pendulum (two particles), Framework semantics
const normalize = (v, min, max, nmin, nmax, inverted) => { // default = middle of both ranges
  v = Math.min(Math.max(v, min), max);
  const mid = (min + max) / 2, nmid = (nmin + nmax) / 2, d = v - mid;
  const r = d > 0 ? d * (nmax - nmid) / (max - mid) + nmid : d < 0 ? d * (nmin - nmid) / (min - mid) + nmid : nmid;
  return inverted ? r : -r;
};
const rad2dir = (r) => [Math.sin(r), Math.cos(r)];
const dirToRad = (f, t) => { let r = Math.atan2(t[1], t[0]) - Math.atan2(f[1], f[0]); while (r < -Math.PI) r += 2 * Math.PI; while (r > Math.PI) r -= 2 * Math.PI; return r; };

function cubismResponse(s) {
  const p = [{ pos: [0, 0] }, { pos: [0, s.radius], vel: [0, 0], lastGrav: [0, 1] }], out = [];
  for (let i = 0; i < N; i++) {
    const { x, z } = motion(i * DT);
    let tx = normalize(x, -30, 30, -10, 10, false) * s.wx, ty = 0;
    const ang = normalize(z, -30, 30, -NORM, NORM, false) * W_Z / 100;
    const ra = -ang * Math.PI / 180;
    tx = tx * Math.cos(ra) - ty * Math.sin(ra); ty = tx * Math.sin(ra) + ty * Math.cos(ra); // Framework's own order
    p[0].pos = [tx, ty];
    const grav = rad2dir(ang * Math.PI / 180), q = p[1], last = q.pos.slice(), delay = s.delay * DT * 30;
    const force = [grav[0] * s.accel, grav[1] * s.accel];
    let dir = [q.pos[0] - p[0].pos[0], q.pos[1] - p[0].pos[1]];
    const r = dirToRad(q.lastGrav, grav) / AIR;
    dir = [Math.cos(r) * dir[0] - Math.sin(r) * dir[1], Math.sin(r) * dir[0] + Math.cos(r) * dir[1]];
    q.pos = [p[0].pos[0] + dir[0] + q.vel[0] * delay + force[0] * delay * delay,
      p[0].pos[1] + dir[1] + q.vel[1] * delay + force[1] * delay * delay];
    const nd = [q.pos[0] - p[0].pos[0], q.pos[1] - p[0].pos[1]], len = Math.hypot(...nd);
    q.pos = [p[0].pos[0] + nd[0] / len * s.radius, p[0].pos[1] + nd[1] / len * s.radius];
    if (Math.abs(q.pos[0]) < THRESH * 10) q.pos[0] = 0;
    q.vel = [(q.pos[0] - last[0]) / delay * s.mobility, (q.pos[1] - last[1]) / delay * s.mobility];
    q.lastGrav = grav;
    const tr = [q.pos[0] - p[0].pos[0], q.pos[1] - p[0].pos[1]];
    out.push(Math.min(1, Math.max(-1, dirToRad([0, 1], tr) * s.scale)));
  }
  return out;
}

const best = {};
for (const id of Object.keys(HAIR)) {
  const c = HAIR[id], target = rigResponse(id);
  const scale = c.gz * 30 / (SWAY_RANGE * c.max) / (NORM * W_Z / 100 * Math.PI / 180);
  // sign check: the static tilt must give the same sign as the rig
  let b = { err: Infinity };
  for (const radius of [3, 5, 8, 10, 12, 15, 20])
    for (const mobility of [0.8, 0.85, 0.9, 0.95, 0.98])
      for (const delay of [0.5, 0.6, 0.7, 0.8, 0.9, 1])
        for (const accel of [0.8, 1, 1.2, 1.5, 2])
          for (const wx of [0, 0.2, 0.4, 0.6, 0.8, 1]) {
            const s = { radius, mobility, delay, accel, wx, scale }, y = cubismResponse(s);
            let err = 0;
            for (let i = 0; i < N; i++) err += (y[i] - target[i]) ** 2;
            if (err < b.err) b = { ...s, err };
          }
  const flat = target.map(() => 0).reduce((a, _, i) => a + target[i] ** 2, 0);
  best[id] = { radius: b.radius, mobility: b.mobility, delay: b.delay, accel: b.accel, weightX: Math.round(b.wx * 100),
    scale: +scale.toFixed(3), rms: +Math.sqrt(b.err / N).toFixed(4), rmsIfStill: +Math.sqrt(flat / N).toFixed(4) };
}
console.log(JSON.stringify(best, null, 1));
