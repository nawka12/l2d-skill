// Procedural motion: pointer following, idle sway, breathing and auto-blink. update() returns auto param values.
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const smoothstep01 = (t) => { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); };
const rand = (a, b) => a + Math.random() * (b - a);

// Critically damped easing toward a target (Unity-style SmoothDamp).
class Damped {
  constructor(time) { this.time = time; this.x = 0; this.v = 0; }
  step(target, dt) {
    const o = 2 / this.time, k = o * dt, e = 1 / (1 + k + 0.48 * k * k + 0.235 * k * k * k);
    const ch = this.x - target, tmp = (this.v + o * ch) * dt;
    this.v = (this.v - o * tmp) * e;
    return (this.x = target + (ch + tmp) * e);
  }
}

// Blink: close 70 ms, hold 40 ms, open 130 ms. Every 2-6 s, sometimes twice in a row.
class Blinker {
  constructor() { this.t = -1; this.next = rand(2, 6); }
  update(dt) {
    if (this.t < 0) {
      this.next -= dt;
      if (this.next > 0) return 1;
      this.t = 0;
    }
    this.t += dt;
    const t = this.t;
    if (t >= 0.24) { this.t = -1; this.next = Math.random() < 0.2 ? rand(0.12, 0.25) : rand(2, 6); return 1; }
    if (t < 0.07) return 1 - smoothstep01(t / 0.07);
    if (t < 0.11) return 0;
    return smoothstep01((t - 0.11) / 0.13);
  }
}

export class Motion {
  constructor() {
    this.t = 0; this.lastMove = 0; this.nx = 0; this.ny = 0; // pointer relative to face, -1..1 (y up)
    this.blink = new Blinker();
    const d = (time) => new Damped(time);
    this.head = [d(0.3), d(0.3), d(0.3)]; this.eye = [d(0.1), d(0.1)]; this.body = [d(0.6), d(0.6), d(0.6)]; this.idle = d(1.2);
  }

  pointer(nx, ny) { this.nx = clamp(nx, -1, 1); this.ny = clamp(ny, -1, 1); this.lastMove = this.t; }

  update(dt) {
    this.t += dt;
    const t = this.t, { nx, ny } = this, w = this.idle.step(this.t - this.lastMove > 3 ? 1 : 0, dt);
    const sin = (period, phase = 0) => Math.sin((2 * Math.PI * t) / period + phase) * w;
    const ax = nx * 30 + 7 * sin(6.7), ay = ny * 20 + 3.5 * sin(8.9, 1), az = -nx * ny * 10 + 3 * sin(11, 2);
    const blink = this.blink.update(dt);
    return {
      ParamAngleX: this.head[0].step(ax, dt), ParamAngleY: this.head[1].step(ay, dt), ParamAngleZ: this.head[2].step(az, dt),
      ParamEyeBallX: this.eye[0].step(clamp(nx * 1.2, -1, 1) + 0.25 * sin(5.3), dt),
      ParamEyeBallY: this.eye[1].step(clamp(ny * 1.2, -1, 1) + 0.15 * sin(7.1, 2), dt),
      // Body follows the head like the exported vtube.json (FaceAngle -> BodyAngle at 1/3; FaceAngleY drives AngleY
      // x1.5, so BodyY = AngleY / 4.5; rig AngleZ is counter-clockwise, BodyAngleZ clockwise, hence the minus).
      ParamBodyAngleX: this.body[0].step(ax / 3 + 1.5 * sin(9.3, 0.5), dt),
      ParamBodyAngleY: this.body[1].step(ay / 4.5, dt),
      ParamBodyAngleZ: this.body[2].step(-az / 3 + 2 * sin(12.7, 1.3), dt),
      ParamEyeLOpen: blink, ParamEyeROpen: blink,
      ParamBreath: 0.5 - 0.5 * Math.cos((2 * Math.PI * t) / 3.5),
    };
  }
}
