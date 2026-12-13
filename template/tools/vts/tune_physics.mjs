// Fit the Cubism physics3 pendulum of every physics output to its spring in web/physics.js:
//
//   node tools/vts/tune_physics.mjs [--only id,id] [--eval] [--fps 60] [--curves FILE] [--spec FILE]
//
// Drives the physics.js spring and the pendulum with the same scripted motion at 60 fps (MOTION: head X/Z for hair,
// ahoge and chain, body X/Z for skirt and arms, head Y + body Y for the bust) and searches the pendulum (radius,
// mobility, delay, acceleration, the weights/signs of its X inputs; for the bust also Scale and Reflect) that minimises
// the squared difference of the output parameter. The rig's curve is mapped to the param exactly as the exporter does
// (param = sign * sway / sway range, +-1 = +-max*over). Static gains (Scale/Reflect of the Angle input, solved from the
// spring's rest coefficients) stay as the exporter solves them; the fit only reports the least-squares Scale it would
// prefer. The Cubism side is a port of the Cubism Framework's CubismPhysics (updateParticles, normalizeParameterValue,
// getOutputAngle): a model of what VTS runs, not VTS itself.
//
// The settings (and this model's springs and body roll, so a bust-up model fits its own) come from
// `uv run tools/export_vts.py --fit-spec` (or --spec FILE with its output). "before" is the
// dynamics currently in the exporter's PHYSICS table; --eval only evaluates it. Prints JSON (the fitted dynamics, to
// paste into PHYSICS, and RMS / max error in param units) on stdout and a table on stderr; --curves FILE also writes
// the time series (tools/vts/plot_physics_fit.py plots them). --fps sets the step rate (60 = the fit; 30 / 144 with
// --eval check that the fitted dynamics hold when VTS runs at another frame rate).
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Physics } from '../../web/physics.js';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const argv = process.argv.slice(2), opt = (n) => { const i = argv.indexOf(n); return i < 0 ? null : argv[i + 1]; };
const FPS = Number(opt('--fps') ?? 60), DT = 1 / FPS, T = 12, N = Math.round(T * FPS), AIR = 5, THRESH = 0.001;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

// ---- scripted motion, Cubism parameter values (AngleZ is negated for the rig below), per channel and time (s)
const bump = (t, t0, dur, a) => (t >= t0 && t < t0 + dur ? a * Math.sin(Math.PI * (t - t0) / dur) : 0);           // one swing
const shake = (t, t0, dur, a, hz) => (t >= t0 && t < t0 + dur ? a * Math.sin(Math.PI * (t - t0) / dur) * Math.sin(2 * Math.PI * hz * (t - t0)) : 0);
const hold = (t, t0, t1, a, r) => a * clamp(Math.min(t - t0, t1 - t) / r, 0, 1);                                    // ramp, hold, ramp
const MOTION = {
  // Peak speeds stay near what tracking delivers (head <= ~100 deg/s, body <= ~15 units/s): the rig's springs clip at
  // their max, and a motion that clips them all the time says little about the dynamics.
  ParamAngleX: (t) => bump(t, 0.3, 1.1, 28) + hold(t, 2.5, 4, 20, 0.5) + shake(t, 4.5, 3, 15, 0.9) + shake(t, 8, 4, 20, 0.5),
  ParamAngleZ: (t) => hold(t, 1, 3, 18, 0.3) + shake(t, 4, 2.5, 12, 1) + bump(t, 8, 4, 15),
  ParamAngleY: (t) => shake(t, 0.5, 2.5, 8, 0.8) + hold(t, 6, 8, 12, 0.4) + shake(t, 9, 3, 6, 1.5),
  ParamBodyAngleX: (t) => bump(t, 0.5, 1.5, 6) + hold(t, 3, 5, 5, 0.5) + shake(t, 6, 3, 4, 0.6) + shake(t, 9, 3, 5, 0.5),
  ParamBodyAngleZ: (t) => hold(t, 1, 4.5, 8, 0.6) + shake(t, 6, 3, 6, 0.7) + bump(t, 10, 2, 6),
  ParamBodyAngleY: (t) => bump(t, 0.5, 1.2, 6) + shake(t, 3, 3, 4, 1) + hold(t, 8, 10.5, 8, 0.5),
};
// The channels each output sees (the rest stay at 0): what physics.js's spring for it is driven by.
const DRIVE = (sid) => sid === 'bust' ? ['ParamAngleY', 'ParamBodyAngleY']
  : ['skirt', 'arm_r', 'arm_l'].includes(sid) ? ['ParamBodyAngleX', 'ParamBodyAngleZ'] : ['ParamAngleX', 'ParamAngleZ'];

// ---- the rig side: physics.js stepped with the same motion, as the output param
function rigResponse(o, drive, spec) {
  const ph = new Physics(spec.springs, spec.bodyRot), out = [], P = { ParamAngleX: 0, ParamAngleY: 0, ParamAngleZ: 0, ParamBodyAngleX: 0, ParamBodyAngleY: 0, ParamBodyAngleZ: 0 };
  ph.snap(P);
  for (let i = 0; i < N; i++) {
    for (const k of drive) P[k] = MOTION[k](i * DT);
    ph.step({ ...P, ParamAngleZ: -P.ParamAngleZ }, DT); // our rig's AngleZ is counter-clockwise: negated vs Cubism
    out.push(clamp(o.sign * ph.sway(o.id) / o.range, -1, 1));
  }
  return out;
}

// ---- Cubism pendulum (two particles), Framework semantics
const normalize = (v, min, max, nmin, nmax, inverted) => { // default = middle of both ranges
  v = clamp(v, min, max);
  const mid = (min + max) / 2, nmid = (nmin + nmax) / 2, d = v - mid;
  const r = d > 0 ? d * (nmax - nmid) / (max - mid) + nmid : d < 0 ? d * (nmin - nmid) / (min - mid) + nmid : nmid;
  return inverted ? r : -r;
};
const rad2dir = (r) => [Math.sin(r), Math.cos(r)];
const dirToRad = (f, t) => { let r = Math.atan2(t[1], t[0]) - Math.atan2(f[1], f[0]); while (r < -Math.PI) r += 2 * Math.PI; while (r > Math.PI) r -= 2 * Math.PI; return r; };

// An output's pendulum: the setting's inputs normalised once (they do not depend on the fitted numbers).
// dyn = { radius, mobility, delay, accel, w: [weight per input, signed: a negative one is Reflect], scale }
function makePendulum(o, paramRange, drive) {
  const s = o.setting, N10 = s.Normalization.Angle.Maximum;
  const ins = s.Input.map((inp) => {
    const id = inp.Source.Id, [lo, hi] = paramRange[id], isAngle = inp.Type === 'Angle';
    const nrm = isAngle ? [s.Normalization.Angle.Minimum, N10] : [s.Normalization.Position.Minimum, s.Normalization.Position.Maximum];
    const series = Float64Array.from({ length: N }, (_, i) => normalize(drive.includes(id) ? MOTION[id](i * DT) : 0, lo, hi, nrm[0], nrm[1], false));
    return { id, isAngle, series, fitted: !isAngle && drive.includes(id), w: inp.Weight * (inp.Reflect ? -1 : 1) };
  });
  // raw angle output (rad, before Scale) for the dynamics
  const raw = (d) => {
    const out = new Float64Array(N);
    let pos = [0, d.radius], vel = [0, 0], lastGrav = [0, 1];
    for (let i = 0; i < N; i++) {
      let tx = 0, ty = 0, ang = 0;
      ins.forEach((inp, j) => { const v = inp.series[i] * d.w[j] / 100; if (inp.isAngle) ang += v; else tx += v; });
      const ra = -ang * Math.PI / 180, rx = tx * Math.cos(ra) - ty * Math.sin(ra);
      ty = rx * Math.sin(ra) + ty * Math.cos(ra); tx = rx; // the Framework's own order (y uses the new x)
      const grav = rad2dir(ang * Math.PI / 180), last = pos.slice(), delay = d.delay * DT * 30;
      const force = [grav[0] * d.accel, grav[1] * d.accel];
      let dir = [pos[0] - tx, pos[1] - ty];
      const r = dirToRad(lastGrav, grav) / AIR;
      dir = [Math.cos(r) * dir[0] - Math.sin(r) * dir[1], Math.sin(r) * dir[0] + Math.cos(r) * dir[1]];
      pos = [tx + dir[0] + vel[0] * delay + force[0] * delay * delay, ty + dir[1] + vel[1] * delay + force[1] * delay * delay];
      const nd = [pos[0] - tx, pos[1] - ty], len = Math.hypot(...nd);
      pos = [tx + nd[0] / len * d.radius, ty + nd[1] / len * d.radius];
      if (Math.abs(pos[0]) < THRESH * 10) pos[0] = 0;
      vel = [(pos[0] - last[0]) / delay * d.mobility, (pos[1] - last[1]) / delay * d.mobility];
      lastGrav = grav;
      out[i] = dirToRad([0, 1], [pos[0] - tx, pos[1] - ty]);
    }
    return out;
  };
  return { ins, raw, response: (d) => { const r = raw(d); return Array.from(r, (v) => clamp(v * d.scale, -1, 1)); } };
}

const stats = (y, t) => {
  let e2 = 0, mx = 0, s2 = 0;
  for (let i = 0; i < N; i++) { const e = y[i] - t[i]; e2 += e * e; mx = Math.max(mx, Math.abs(e)); s2 += t[i] * t[i]; }
  return { rms: Math.sqrt(e2 / N), max: mx, rmsIfStill: Math.sqrt(s2 / N) };
};

// ---- fit: pattern search on a lattice, from several seeded starts
// Search bounds: hiyori-like ranges (hair radius, delay and accel left the Editor's usual ones before; keep to them).
const SPACE = [['radius', 0.5, 3, 30], ['mobility', 0.01, 0.5, 0.99], ['delay', 0.05, 0.4, 2], ['accel', 0.05, 0.2, 4]];
const WEIGHT = [1, -100, 100]; // q, lo, hi
const SCALE = [0.001, -20, 20];
const rng = (seed) => () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

function fit(o, pend, target, start, freeScale) {
  const fw = pend.ins.map((inp, j) => (inp.fitted ? j : -1)).filter((j) => j >= 0);
  const axes = [...SPACE.map(([k, q, lo, hi]) => ({ get: (d) => d[k], set: (d, v) => { d[k] = v; }, q, lo, hi })),
    ...fw.map((j) => ({ get: (d) => d.w[j], set: (d, v) => { d.w[j] = v; }, q: WEIGHT[0], lo: WEIGHT[1], hi: WEIGHT[2] }))];
  const quant = (a, v) => +(Math.round(clamp(v, a.lo, a.hi) / a.q) * a.q).toFixed(4);
  const evalD = (d) => {
    let err = 0, y;
    if (freeScale) { // least-squares Scale (closed form on the unclamped output), then the real clamped one
      const r = pend.raw(d); let rt = 0, rr = 0;
      for (let i = 0; i < N; i++) { rt += r[i] * target[i]; rr += r[i] * r[i]; }
      d.scale = rr > 0 ? +clamp(rt / rr, SCALE[1], SCALE[2]).toFixed(3) : 0;
      y = Array.from(r, (v) => clamp(v * d.scale, -1, 1));
    } else y = pend.response(d);
    for (let i = 0; i < N; i++) err += (y[i] - target[i]) ** 2;
    return err;
  };
  const clone = (d) => ({ ...d, w: d.w.slice() });
  const search = (d0) => {
    let d = clone(d0);
    for (const a of axes) a.set(d, quant(a, a.get(d)));
    let best = evalD(d);
    for (const mult of [16, 8, 4, 2, 1]) {
      for (let improved = true, it = 0; improved && it < 40; it++) {
        improved = false;
        for (const a of axes) for (const sgn of [1, -1]) {
          const c = clone(d);
          a.set(c, quant(a, a.get(d) + sgn * mult * a.q));
          if (a.get(c) === a.get(d)) continue;
          const e = evalD(c);
          if (e < best - 1e-12) { d = c; best = e; improved = true; }
        }
      }
    }
    return { d, err: best };
  };
  const rand = rng(1234);
  const starts = [start];
  for (let i = 0; i < 40; i++) {
    const d = clone(start);
    for (const [k, , lo, hi] of SPACE) d[k] = lo + rand() * (hi - lo);
    fw.forEach((j) => { d.w[j] = (rand() * 2 - 1) * 100; });
    starts.push(d);
  }
  let best = null;
  for (const s0 of starts) { const r = search(s0); if (!best || r.err < best.err) best = r; }
  if (freeScale && fw.reduce((a, j) => a + best.d.w[j], 0) < 0) { // mirror pair (all inputs and Scale negated): take the + one
    for (const j of fw) best.d.w[j] = -best.d.w[j];
  }
  evalD(best.d); // sets d.scale for the free-scale case
  return best.d;
}

// ---- main
const spec = JSON.parse(opt('--spec') ? readFileSync(opt('--spec'), 'utf8')
  : execFileSync('uv', ['run', join(ROOT, 'tools', 'export_vts.py'), '--fit-spec'], { encoding: 'utf8', maxBuffer: 1 << 26 }));
const only = opt('--only')?.split(','), evalOnly = argv.includes('--eval');
const round = (v, n = 4) => +v.toFixed(n);
const result = {}, curves = { dt: DT, outputs: {} };
for (const o of spec.outputs) {
  if (only && !only.includes(o.id)) continue;
  const drive = DRIVE(o.id), target = rigResponse(o, drive, spec), pend = makePendulum(o, spec.paramRange, drive);
  const v1 = o.setting.Vertices[1], out0 = o.setting.Output[0];
  const hasRest = Object.keys(spec.springs[o.id].rest).length > 0; // static gain solved by the exporter, else Scale is fitted
  const before = { radius: v1.Radius, mobility: v1.Mobility, delay: v1.Delay, accel: v1.Acceleration, w: pend.ins.map((i) => i.w),
    scale: out0.Scale * (out0.Reflect ? -1 : 1) };
  const after = evalOnly ? before : fit(o, pend, target, before, !hasRest);
  const yb = pend.response(before), ya = pend.response(after);
  // the Scale the fitted dynamics would prefer (least squares) vs the exporter's: a check on the static gain
  const r = pend.raw(after); let rt = 0, rr = 0;
  for (let i = 0; i < N; i++) { rt += r[i] * target[i]; rr += r[i] * r[i]; }
  const sb = stats(yb, target), sa = stats(ya, target);
  const key = (inp) => (pend.ins.filter((i) => i.id === inp.id).length > 1 ? `${inp.id}:${inp.isAngle ? 'Angle' : 'X'}` : inp.id);
  const entry = (d, st) => ({ radius: d.radius, mobility: d.mobility, delay: d.delay, accel: d.accel,
    inputs: Object.fromEntries(pend.ins.map((inp, j) => [key(inp), d.w[j]])), scale: d.scale,
    rms: round(st.rms), max: round(st.max) });
  result[o.id] = { drive, rmsIfStill: round(sa.rmsIfStill), before: entry(before, sb), after: entry(after, sa),
    scaleLsOverExporter: hasRest ? round(rt / rr / Math.abs(after.scale), 3) : null };
  curves.outputs[o.id] = { param: o.param, rig: target.map((v) => round(v, 5)), before: yb.map((v) => round(v, 5)), after: ya.map((v) => round(v, 5)) };
}
console.error('output          rms still | before: rms     max | after: rms     max   radius mob  delay accel inputs');
for (const [id, r] of Object.entries(result)) {
  const a = r.after;
  console.error(`${id.padEnd(15)} ${r.rmsIfStill.toFixed(4)} |         ${r.before.rms.toFixed(4)} ${r.before.max.toFixed(4)} |        ${a.rms.toFixed(4)} ${a.max.toFixed(4)}  `
    + `${String(a.radius).padStart(6)} ${a.mobility.toFixed(2)} ${a.delay.toFixed(2)} ${a.accel.toFixed(2)}  ${JSON.stringify(a.inputs)} scale ${a.scale}`
    + (r.scaleLsOverExporter != null ? `  (LS scale / exporter's: ${r.scaleLsOverExporter})` : ''));
}
console.log(JSON.stringify(result, null, 1));
if (opt('--curves')) writeFileSync(opt('--curves'), JSON.stringify(curves));
