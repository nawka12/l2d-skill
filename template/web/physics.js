// One damped spring (pendulum) per hair part. Output: sway angle in degrees (positive = clockwise on screen,
// so the hair tip swings to the viewer's left). Input: head angle (X + Z) and its velocity.
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

// freq Hz, damp = damping ratio, gv = deg of sway per deg/s of head velocity, gz = deg of sway per deg of head Z,
// max = sway limit in deg. Side hair is the most springy, hair_back the stiffest.
export const HAIR = {
  hair_front:  { freq: 2.4, damp: 0.25, gv: 0.025, gz: 0.10, max: 2.5 },
  hair_side_l: { freq: 1.7, damp: 0.15, gv: 0.040, gz: 0.20, max: 4.5 },
  hair_side_r: { freq: 1.85, damp: 0.15, gv: 0.040, gz: 0.20, max: 4.5 },
  hair_back:   { freq: 3.4, damp: 0.50, gv: 0.012, gz: 0.05, max: 1.5 },
};

export class HairPhysics {
  constructor() {
    this.state = Object.fromEntries(Object.keys(HAIR).map((id) => [id, { s: 0, v: 0 }]));
    this.q = null; // previous head angle
    this.qd = 0; // filtered head velocity, deg/s
  }

  target(id, P, qd) {
    const c = HAIR[id];
    return clamp(c.gz * P.ParamAngleZ + c.gv * qd, -c.max, c.max);
  }

  // Jump straight to the rest state for the current params (deterministic output for still mode).
  snap(P) {
    for (const id in HAIR) Object.assign(this.state[id], { s: this.target(id, P, 0), v: 0 });
    this.q = P.ParamAngleX + P.ParamAngleZ;
    this.qd = 0;
  }

  step(P, dt) {
    if (dt <= 0) return;
    const q = P.ParamAngleX + P.ParamAngleZ;
    if (this.q === null) this.q = q;
    const raw = clamp((q - this.q) / dt, -200, 200);
    this.q = q;
    this.qd += (raw - this.qd) * (1 - Math.exp(-dt / 0.05));
    const n = Math.ceil(dt * 120), h = dt / n;
    for (const id in HAIR) {
      const c = HAIR[id], st = this.state[id], w = 2 * Math.PI * c.freq, eq = this.target(id, P, this.qd);
      for (let i = 0; i < n; i++) {
        st.v += (-w * w * (st.s - eq) - 2 * c.damp * w * st.v) * h;
        st.s += st.v * h;
      }
      st.s = clamp(st.s, -c.max * 1.3, c.max * 1.3);
    }
  }

  sway(id) { return this.state[id].s; }
}
