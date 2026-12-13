// Scripted rig showreel: a fixed 1920x1080 stage, a keyframed timeline and a parameter HUD.
// Deterministic: frame i always simulates the rig with dt = 1/60 and values for t = i / fps.
// ?capture=1 disables the real-time loop; drive it with window.showreel.renderFrame(i) (see tools/render_showreel.py).
import { PARAMS, Rig } from './rig.js';
import { Renderer } from './renderer.js';
import { Physics } from './physics.js';

const $ = (id) => document.getElementById(id);
const errors = $('errors');
const showError = (e) => { errors.style.display = 'block'; errors.textContent += `${e?.stack || e?.message || e}\n`; };
addEventListener('error', (e) => showError(e.error || e.message));
addEventListener('unhandledrejection', (e) => showError(e.reason));

const FPS = 60, DT = 1 / 60;
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (x) => 0.5 - 0.5 * Math.cos(Math.PI * clamp(x, 0, 1)); // sine in-out, 0..1

// Keyframes [[t, v], ...] with sine ease-in-out between keys (zero velocity at every key: sweeps and holds).
function seq(u, keys) {
  if (u <= keys[0][0]) return keys[0][1];
  for (let i = 0; i < keys.length - 1; i++) {
    const [t0, v0] = keys[i], [t1, v1] = keys[i + 1];
    if (u < t1) return lerp(v0, v1, ease((u - t0) / (t1 - t0)));
  }
  return keys[keys.length - 1][1];
}
// Keyframes with a flowing cubic (Hermite, tangents from neighbours, zero at local extrema): no stop at every key.
function flow(u, keys) {
  const n = keys.length;
  if (u <= keys[0][0]) return keys[0][1];
  if (u >= keys[n - 1][0]) return keys[n - 1][1];
  const tan = (i) => {
    if (i === 0 || i === n - 1) return 0;
    const a = keys[i][1] - keys[i - 1][1], b = keys[i + 1][1] - keys[i][1];
    return a * b <= 0 ? 0 : (keys[i + 1][1] - keys[i - 1][1]) / (keys[i + 1][0] - keys[i - 1][0]);
  };
  let i = 0;
  while (u >= keys[i + 1][0]) i++;
  const [t0, v0] = keys[i], [t1, v1] = keys[i + 1], h = t1 - t0, s = (u - t0) / h, s2 = s * s, s3 = s2 * s;
  return (2 * s3 - 3 * s2 + 1) * v0 + (s3 - 2 * s2 + s) * h * tan(i) + (-2 * s3 + 3 * s2) * v1 + (s3 - s2) * h * tan(i + 1);
}
// Eye open value for a blink starting at t0: fast close, short hold, slower open.
const blink = (u, t0, hold = 0.04) => seq(u, [[t0, 1], [t0 + 0.07, 0], [t0 + 0.07 + hold, 0], [t0 + 0.07 + hold + 0.14, 1]]);
// Slow lid for winks / the demo blink: closes, holds, opens.
const lid = (u, t0, t1, t2, t3) => seq(u, [[t0, 1], [t1, 0], [t2, 0], [t3, 1]]);
// Syllable-like mouth: [start, length, peak] each; fast attack, brief plateau, quick release; silence between words.
const mouth = (u, syl) => Math.max(0, ...syl.map(([t, d, pk]) => seq(u, [[t, 0], [t + 0.05, pk], [t + 0.09, pk * 0.85], [t + d, 0]])));
// Circles: radius r (deg) turns n times over T seconds with eased amplitude in/out.
const circle = (u, T, n, r) => {
  const env = ease(u / 0.6) * ease((T - u) / 0.6), ph = 2 * Math.PI * n * (u / T);
  return { ParamAngleX: r * env * Math.sin(ph), ParamAngleY: -r * env * Math.cos(ph) };
};

const SYL_TALK = [
  [0.25, 0.16, 0.8], [0.45, 0.13, 0.5], [0.64, 0.18, 0.9],
  [1.05, 0.14, 0.6], [1.24, 0.2, 1.0], [1.48, 0.12, 0.45],
  [1.9, 0.15, 0.7], [2.08, 0.12, 0.4], [2.25, 0.16, 0.85], [2.45, 0.13, 0.55],
  [3.0, 0.14, 0.65], [3.2, 0.5, 1.0],
];
const SYL_ALL = [[0.55, 0.15, 0.7], [0.75, 0.13, 0.45], [0.95, 0.17, 0.85], [2.2, 0.14, 0.6], [2.4, 0.15, 0.9], [2.62, 0.13, 0.5], [2.85, 0.3, 0.8]];

// Sections: dur seconds, title, driven = highlighted params, f(u) -> param values (rest default), mesh flag optional.
const SECTIONS = [
  { title: 'Idle + breath', dur: 3.4, driven: ['ParamBreath', 'ParamEyeLOpen', 'ParamEyeROpen'],
    f: (u) => ({ ParamEyeLOpen: blink(u, 1.6), ParamEyeROpen: blink(u, 1.6) }) },
  { title: 'Angle X', dur: 3.8, driven: ['ParamAngleX'],
    f: (u) => ({ ParamAngleX: seq(u, [[0, 0], [0.8, 30], [1.2, 30], [2.5, -30], [2.9, -30], [3.8, 0]]) }) },
  { title: 'Angle Y', dur: 3.4, driven: ['ParamAngleY'],
    f: (u) => ({ ParamAngleY: seq(u, [[0, 0], [0.7, 30], [1.1, 30], [2.2, -30], [2.55, -30], [3.4, 0]]) }) },
  { title: 'Angle X + Y', dur: 3.8, driven: ['ParamAngleX', 'ParamAngleY'], f: (u) => circle(u, 3.8, 2, 28) },
  { title: 'Angle Z', dur: 3.6, driven: ['ParamAngleZ'],
    f: (u) => ({ ParamAngleZ: seq(u, [[0, 0], [0.6, 30], [1.3, 30], [2.2, -30], [2.9, -30], [3.6, 0]]) }) },
  { title: 'Eye ball', dur: 4.2, driven: ['ParamEyeBallX', 'ParamEyeBallY', 'ParamAngleX', 'ParamAngleY'],
    f: (u) => ({
      ParamEyeBallX: seq(u, [[0, 0], [0.4, 1], [0.75, 1], [1.2, -1], [1.5, -1], [1.9, 0], [2.9, 0], [3.2, 0.9], [3.8, 0.9], [4.2, 0]]),
      ParamEyeBallY: seq(u, [[0, 0], [1.9, 0], [2.2, 1], [2.45, 1], [2.8, -1], [3.0, -1], [3.2, 0.4], [3.8, 0.4], [4.2, 0]]),
      ParamAngleX: seq(u, [[0, 0], [3.1, 0], [3.6, 7], [3.9, 7], [4.2, 0]]),
      ParamAngleY: seq(u, [[0, 0], [3.1, 0], [3.6, 3], [3.9, 3], [4.2, 0]]),
    }) },
  { title: 'Blink + wink', dur: 3.6, driven: ['ParamEyeLOpen', 'ParamEyeROpen'],
    f: (u) => ({
      ParamEyeLOpen: Math.min(lid(u, 0.3, 0.45, 0.75, 1.0), lid(u, 1.35, 1.55, 1.95, 2.25)),
      ParamEyeROpen: Math.min(lid(u, 0.3, 0.45, 0.75, 1.0), lid(u, 2.45, 2.65, 3.05, 3.35)),
    }) },
  { title: 'Brows', dur: 4.2, driven: ['ParamBrowLY', 'ParamBrowRY'],
    f: (u) => ({
      ParamBrowLY: seq(u, [[0, 0], [0.5, 1], [1.0, 1], [1.6, -1], [2.1, -1], [2.6, 0], [2.9, 1], [3.15, 1], [3.4, 0], [4.2, 0]]),
      ParamBrowRY: seq(u, [[0, 0], [0.5, 1], [1.0, 1], [1.6, -1], [2.1, -1], [2.6, 0], [3.4, 0], [3.7, -1], [3.9, -1], [4.2, 0]]),
    }) },
  { title: 'Mouth', dur: 3.8, driven: ['ParamMouthOpenY'], f: (u) => ({ ParamMouthOpenY: mouth(u, SYL_TALK) }) },
  { title: 'Body X', dur: 3.8, driven: ['ParamBodyAngleX', 'ParamAngleZ', 'ParamAngleX'],
    f: (u) => {
      const b = (t) => seq(t, [[0, 0], [0.8, 10], [1.3, 10], [2.5, -10], [3.0, -10], [3.8, 0]]);
      return { ParamBodyAngleX: b(u), ParamAngleZ: 0.9 * b(u - 0.15), ParamAngleX: -0.3 * b(u - 0.15) };
    } },
  { title: 'Hair physics', dur: 4.0, driven: ['ParamAngleX'],
    f: (u) => { // quick shake (about 3 cycles), then dead stop so the hair swings and settles
      const v = u - 0.4, T = 1.2, env = ease(v / 0.12) * ease((T - v) / 0.1);
      return { ParamAngleX: v > 0 && v < T ? 22 * env * Math.sin(2 * Math.PI * 2.6 * v) : 0 };
    } },
  { title: 'Mesh', dur: 4.0, driven: ['ParamAngleX', 'ParamAngleY'], mesh: [0.25, 3.75], f: (u) => circle(u, 4.0, 1, 26) },
  { title: 'All together', dur: 4.4, driven: PARAMS.map((p) => p.id),
    f: (u) => ({
      ParamAngleX: flow(u, [[0, 0], [0.7, 16], [1.5, -10], [2.3, -18], [3.1, 6], [3.7, 0]]),
      ParamAngleY: flow(u, [[0, 0], [0.5, -8], [1.2, 10], [2.0, 6], [2.8, -6], [3.7, 0]]),
      ParamAngleZ: flow(u, [[0, 0], [0.9, -10], [1.8, 12], [2.6, -6], [3.4, 3], [3.7, 0]]),
      ParamEyeBallX: flow(u, [[0, 0], [0.4, 0.7], [1.2, -0.5], [2.0, 0.8], [2.8, -0.7], [3.4, 0], [3.7, 0]]),
      ParamEyeBallY: flow(u, [[0, 0], [0.6, 0.3], [1.4, -0.2], [2.2, 0.4], [3.0, 0], [3.7, 0]]),
      ParamBrowLY: flow(u, [[0, 0], [0.8, 0.8], [1.6, 0], [2.4, 0.6], [3.2, 0], [3.7, 0]]),
      ParamBrowRY: flow(u, [[0, 0], [0.8, 0.6], [1.6, 0], [2.4, -0.4], [3.2, 0], [3.7, 0]]),
      ParamBodyAngleX: flow(u, [[0, 0], [1, 5], [2, -5], [3, 3], [3.7, 0]]),
      ParamMouthOpenY: mouth(u, SYL_ALL),
      ParamEyeLOpen: Math.min(blink(u, 1.7), blink(u, 3.9, 0.06)),
      ParamEyeROpen: Math.min(blink(u, 1.7), blink(u, 3.9, 0.06)),
    }) },
];
const STARTS = [];
let DURATION = 0;
for (const s of SECTIONS) { STARTS.push(DURATION); DURATION += s.dur; }

const PERIOD = 3.6; // breath cycle, s
function evalAt(t) {
  let si = SECTIONS.length - 1;
  while (si > 0 && t < STARTS[si]) si--;
  const sec = SECTIONS[si], u = t - STARTS[si], v = {};
  for (const p of PARAMS) v[p.id] = p.def;
  Object.assign(v, sec.f(u));
  v.ParamBreath = 0.5 - 0.5 * Math.cos(2 * Math.PI * t / PERIOD);
  for (const p of PARAMS) v[p.id] = clamp(v[p.id], p.min, p.max);
  return { v, si, u, sec, mesh: !!sec.mesh && u >= sec.mesh[0] && u <= sec.mesh[1] };
}

// ---- HUD ----
const rowsEl = $('rows'), rows = PARAMS.map((p) => {
  const sym = p.min < 0, row = document.createElement('div');
  row.className = 'row';
  row.innerHTML = `<span class="name">${p.id}</span><div class="track">${sym ? '<i class="mid"></i>' : ''}<i class="fill"></i><i class="knob"></i></div><output></output>`;
  rowsEl.append(row);
  return { p, sym, row, fill: row.querySelector('.fill'), knob: row.querySelector('.knob'), out: row.querySelector('output') };
});
const ticks = STARTS.slice(1).map((s) => { const d = document.createElement('i'); d.className = 'tick'; d.style.left = `${s / DURATION * 100}%`; $('progress').append(d); return d; });
let shownSection = -1;
const mmss = (t) => `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(Math.floor(t % 60)).padStart(2, '0')}`;

function syncHud(e, t) {
  if (e.si !== shownSection) {
    shownSection = e.si;
    $('idx').textContent = `${String(e.si + 1).padStart(2, '0')} / ${SECTIONS.length}`;
    $('title').textContent = e.sec.title;
    for (const r of rows) r.row.classList.toggle('on', e.sec.driven.includes(r.p.id));
  }
  $('head').style.setProperty('opacity', String(0.35 + 0.65 * ease(e.u / 0.25)));
  for (const r of rows) {
    const { p, sym } = r, x = e.v[p.id], pos = (x - p.min) / (p.max - p.min) * 100;
    const a = sym ? Math.min(50, pos) : 0, b = sym ? Math.max(50, pos) : pos;
    r.fill.style.left = `${a}%`; r.fill.style.width = `${b - a}%`; r.knob.style.left = `${pos}%`;
    r.out.textContent = sym ? `${x >= 0 ? '+' : ''}${x.toFixed(p.max > 5 ? 1 : 2)}` : x.toFixed(2);
  }
  $('mesh').classList.toggle('on', e.mesh);
  $('time').textContent = `${mmss(t)} / ${mmss(Math.round(DURATION))}`;
  $('bar').style.width = `${t / DURATION * 100}%`;
}

// ---- Stage fit (scale 1 at 1920x1080) ----
const stage = $('stage');
const fit = () => {
  const s = Math.min(innerWidth / 1920, innerHeight / 1080);
  stage.style.transform = `translate(${(innerWidth - 1920 * s) / 2}px, ${(innerHeight - 1080 * s) / 2}px) scale(${s})`;
};
addEventListener('resize', fit); fit();

// ---- Deterministic stepping ----
const q = new URLSearchParams(location.search);
const capture = q.get('capture') === '1';
let rig, renderer, cur = -1; // cur = last simulated frame index

function stepTo(i) {
  if (i <= cur) { rig.physics = new Physics(rig.springs, rig.bodyRot); cur = -1; } // rewinding: re-simulate from frame 0
  let e;
  for (cur = cur + 1; cur <= i; cur++) { e = evalAt(cur / FPS); rig.update(e.v, DT, false); }
  cur = i;
  return e;
}
function drawFrame(i) {
  const e = stepTo(i), t = i / FPS;
  renderer.draw(rig.parts, { mesh: e.mesh });
  syncHud(e, t);
}
const nextPaint = () => new Promise((r) => requestAnimationFrame(() => r()));

async function init() {
  const model = await (await fetch('../assets/model.json')).json();
  rig = new Rig(model);
  renderer = new Renderer($('c'), model.canvas);
  await renderer.load(rig.parts, '../assets/');
  await document.fonts.ready;
  drawFrame(0);
  await nextPaint();
  document.documentElement.dataset.ready = '1';
}

const ready = init();
window.showreel = {
  duration: DURATION, fps: FPS, ready, sections: SECTIONS.map((s, i) => ({ title: s.title, start: STARTS[i], dur: s.dur })),
  async renderFrame(i) { await ready; drawFrame(i); await nextPaint(); },
};
ready.then(() => {
  if (capture) return;
  let t0 = null; // real-time playback, looping; every frame in between is still simulated at dt = 1/60
  const total = Math.round(DURATION * FPS);
  const loop = (now) => {
    t0 ??= now;
    let i = Math.floor((now - t0) / 1000 * FPS);
    if (i >= total) { t0 = now; i = 0; }
    if (i !== cur) drawFrame(i);
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}).catch(showError);
