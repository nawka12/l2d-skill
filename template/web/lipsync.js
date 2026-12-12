// Microphone -> mouth openness: RMS level, noise gate, gain, attack/release smoothing.
export class Mic {
  constructor() { this.active = false; this.level = 0; this.gain = 10; this.gate = 0.015; }

  async start() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true }); // throws if denied
    this.ctx = new AudioContext();
    this.analyser = this.ctx.createAnalyser(); this.analyser.fftSize = 1024;
    this.ctx.createMediaStreamSource(stream).connect(this.analyser);
    this.stream = stream; this.buf = new Float32Array(this.analyser.fftSize);
    this.active = true;
  }

  stop() {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close();
    this.active = false; this.level = 0;
  }

  update(dt) {
    this.analyser.getFloatTimeDomainData(this.buf);
    let sum = 0;
    for (const v of this.buf) sum += v * v;
    const rms = Math.sqrt(sum / this.buf.length);
    const target = Math.min(1, Math.max(0, rms - this.gate) * this.gain);
    const tau = target > this.level ? 0.03 : 0.12; // fast attack, slower release
    this.level += (target - this.level) * (1 - Math.exp(-dt / tau));
    return this.level;
  }
}
