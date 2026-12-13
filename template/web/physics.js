// Secondary motion: one damped spring per entry of SPRINGS, each outputting a single scalar (degrees of sway, or s in
// [-1, 1] for the bust) that the rig applies around the entry's root. A scalar per id is all the exporter has to bake.
// A model runs the springs of the parts it has (springsFor). Bust-up vs full body (web/rig.js FULL_BODY: the model has
// arm / skirt / legs parts): the bust-up values are the template's (tuned on a chin-length bob), the full-body ones were
// tuned on the full-body example (long hair; arms as parts, where a stronger body roll keeps the arm seam out of sight).
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export const BODY_ROT = { full: 0.5, bust: 0.3 }; // deg of body rotation per ParamBodyAngleZ unit (the rig rotates the body by this)

// Inputs (u), named like the params they come from. hz and bz are both "tilt toward the viewer's left" in degrees, so a
// positive coefficient counter-rotates (hangs under gravity) in either; sway is positive = clockwise on screen:
//   hx, hy, hz = ParamAngleX / Y / Z      bx, by = ParamBodyAngleX / Y      bz = -ParamBodyAngleZ * BODY_ROT (deg)
const INPUTS = ['hx', 'hy', 'hz', 'bx', 'by', 'bz'];
export const inputs = (P, bodyRot) => ({
  hx: P.ParamAngleX, hy: P.ParamAngleY, hz: P.ParamAngleZ,
  bx: P.ParamBodyAngleX, by: P.ParamBodyAngleY, bz: -P.ParamBodyAngleZ * bodyRot,
});

// root: 'top' / 'bottom' = centre of the part's top / bottom edge, else the name of a model anchor.
// rest: equilibrium = sum of coef * u (gravity); vel: + coef * (low-passed du/dt, units/s), the tip lags the motion.
// freq Hz, damp = damping ratio, max = hard limit (deg; s for the bust), over = state limit as a multiple of max.
// Springy ones (ahoge, chain) are light, the hair is stiffer toward hair_back, the arms and skirt are heavy.
const hair = ({ gv, gz, ...c }) => ({ root: 'top', over: 1.3, gv, gz, ...c, rest: { hz: gz }, vel: { hx: gv, hz: gv } });
export const SPRINGS = {
  // hair (gz also hangs the hair at large head tilt: the part rotates by gz * AngleZ against the head's tilt)
  hair_front:  hair({ freq: 2.4, damp: 0.25, gv: 0.025, gz: 0.10, max: 2.5 }),
  hair_side_l: hair({ freq: 1.7, damp: 0.15, gv: 0.040, gz: 0.50, max: 16 }),
  hair_side_r: hair({ freq: 1.85, damp: 0.15, gv: 0.040, gz: 0.50, max: 16 }),
  hair_back:   hair({ freq: 3.4, damp: 0.50, gv: 0.012, gz: 0.40, max: 13 }),
  ahoge: { root: 'bottom', freq: 3.0, damp: 0.12, max: 10, rest: { hz: 0.08 }, vel: { hx: 0.10, hz: 0.10 } },
  // The head does not roll with the body in the rig, so only the head's tilt hangs the chain (no bz term).
  monocle_chain: { root: 'chain_root', freq: 1.2, damp: 0.08, max: 35, rest: { hz: 0.9 }, vel: { hx: 0.16, hz: 0.16 } },
  skirt: { root: 'hip', freq: 2.0, damp: 0.30, max: 4, rest: { bz: 0.6 }, vel: { bx: 0.25, bz: 0.5 } },
  arm_r: { root: 'shoulder_r', freq: 1.8, damp: 0.25, max: 3, rest: { bz: 0.5 }, vel: { bx: 0.175, bz: 0.35 } },
  arm_l: { root: 'shoulder_l', freq: 1.8, damp: 0.25, max: 3, rest: { bz: 0.5 }, vel: { bx: 0.175, bz: 0.35 } },
  // vertical bounce: s > 0 = the chest drops. Driven by the head / body going up (the chest lags behind).
  bust: { freq: 3.2, damp: 0.18, max: 1, rest: {}, vel: { hy: 0.025, by: 0.04 } },
};
// Bust-up: the template's hair gravity (short hair tilts with the head instead of hanging), and no bust spring (its
// ellipses, rig.js BUST, were fitted to a full-body torso drawn without its arms).
const BUST_UP_HAIR = { hair_side_l: { gz: 0.20, max: 4.5 }, hair_side_r: { gz: 0.20, max: 4.5 }, hair_back: { gz: 0.05, max: 1.5 } };

// The springs a model runs: those of the part ids it has (bust: full body only), with the bust-up hair unless full.
export function springsFor(ids, full) {
  const out = {};
  for (const [id, c] of Object.entries(SPRINGS)) {
    if (id === 'bust' ? !full : !ids.has(id)) continue;
    out[id] = full || !BUST_UP_HAIR[id] ? c : hair({ ...c, ...BUST_UP_HAIR[id] });
  }
  return out;
}

export class Physics {
  constructor(springs = SPRINGS, bodyRot = BODY_ROT.full) {
    this.springs = springs;
    this.bodyRot = bodyRot;
    this.state = Object.fromEntries(Object.keys(springs).map((id) => [id, { s: 0, v: 0 }]));
    this.prev = null; // previous inputs
    this.vel = Object.fromEntries(INPUTS.map((k) => [k, 0])); // filtered input velocity, units/s
    this.pins = {}; // id -> value: snap() sets these instead of the target (viewer sway= parameter)
  }

  target(id, u, vel) {
    const c = this.springs[id];
    let t = 0;
    for (const k in c.rest) t += c.rest[k] * u[k];
    for (const k in c.vel) t += c.vel[k] * vel[k];
    return clamp(t, -c.max, c.max);
  }

  // Jump straight to the rest state for the current params (deterministic output for still mode).
  snap(P) {
    const u = inputs(P, this.bodyRot), zero = Object.fromEntries(INPUTS.map((k) => [k, 0]));
    for (const id in this.springs) Object.assign(this.state[id], { s: this.pins[id] ?? this.target(id, u, zero), v: 0 });
    this.prev = u;
    this.vel = zero;
  }

  step(P, dt) {
    if (dt <= 0) return;
    const u = inputs(P, this.bodyRot), f = 1 - Math.exp(-dt / 0.05);
    this.prev ??= u;
    for (const k of INPUTS) this.vel[k] += (clamp((u[k] - this.prev[k]) / dt, -200, 200) - this.vel[k]) * f;
    this.prev = u;
    const n = Math.ceil(dt * 120), h = dt / n;
    for (const id in this.springs) {
      const c = this.springs[id], st = this.state[id], w = 2 * Math.PI * c.freq, eq = this.target(id, u, this.vel);
      for (let i = 0; i < n; i++) {
        st.v += (-w * w * (st.s - eq) - 2 * c.damp * w * st.v) * h;
        st.s += st.v * h;
      }
      st.s = clamp(st.s, -c.max * (c.over ?? 1), c.max * (c.over ?? 1));
    }
  }

  sway(id) { return this.state[id].s; }
}
