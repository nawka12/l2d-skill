import { PARAMS, Rig } from './rig.js';
import { Renderer } from './renderer.js';
import { Motion } from './motion.js';
import { Mic } from './lipsync.js';
import { buildPanel } from './ui.js';

const $ = (id) => document.getElementById(id);
const errors = $('errors');
const showError = (e) => { errors.style.display = 'block'; errors.textContent += `${e?.stack || e?.message || e}\n`; };
addEventListener('error', (e) => showError(e.error || e.message));
addEventListener('unhandledrejection', (e) => showError(e.reason));

const q = new URLSearchParams(location.search);
const still = q.get('still') === '1';
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
document.body.classList.toggle('clear', q.get('bg') === '0');
if (q.get('panel') === '0') $('panel').classList.add('hidden');

async function main() {
  const model = await (await fetch('../assets/model.json')).json();
  const canvas = $('c'), stage = $('stage'), { w: CW, h: CH } = model.canvas;
  const rig = new Rig(model), renderer = new Renderer(canvas, model.canvas);
  await renderer.load(rig.parts, '../assets/');
  $('msg').remove();

  // Fit the canvas to the stage, keeping the aspect ratio.
  const fit = () => {
    const s = Math.min(stage.clientWidth / CW, stage.clientHeight / CH);
    canvas.style.width = `${CW * s}px`; canvas.style.height = `${CH * s}px`;
  };
  new ResizeObserver(fit).observe(stage); fit();

  const overrides = {}, state = { mesh: q.get('mesh') === '1' }, mic = new Mic(), motion = new Motion();
  for (const p of PARAMS) if (q.has(p.id)) overrides[p.id] = clamp(parseFloat(q.get(p.id)) || 0, p.min, p.max);
  const panel = buildPanel($('panel'), { params: PARAMS, overrides, state, mic });
  addEventListener('keydown', (e) => { if (e.key.toLowerCase() === 'h') $('panel').classList.toggle('hidden'); });

  if (!still) addEventListener('pointermove', (e) => { // pointer relative to the face on screen, -1..1, y up
    const r = canvas.getBoundingClientRect(), k = r.width / CW, half = r.width / 2, fc = model.anchors.face_center;
    motion.pointer((e.clientX - (r.left + fc.x * k)) / half, ((r.top + fc.y * k) - e.clientY) / half);
  });

  const values = {};
  let last = 0;
  const frame = (now) => {
    const dt = last ? Math.min((now - last) / 1000, 0.05) : 1 / 60;
    last = now;
    const auto = still ? {} : motion.update(dt);
    if (mic.active) auto.ParamMouthOpenY = mic.update(dt);
    for (const p of PARAMS) values[p.id] = overrides[p.id] ?? auto[p.id] ?? p.def;
    rig.update(values, dt, still);
    renderer.draw(rig.parts, state);
    panel.sync(values);
    document.documentElement.dataset.ready = '1';
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

main().catch((e) => { $('msg')?.remove(); showError(e); });
