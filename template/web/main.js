import { Rig } from './rig.js';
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
// bg: 0 = transparent, a number 1-255 = that gray, anything else = a CSS color (e.g. bg=%23e0e0e0)
const bg = q.get('bg');
document.body.classList.toggle('clear', bg === '0');
if (bg && bg !== '0') document.body.style.background = /^\d+$/.test(bg) ? `rgb(${bg},${bg},${bg})` : bg;
if (q.get('panel') === '0') $('panel').classList.add('hidden');

async function main() {
  const model = await (await fetch('../assets/model.json')).json();
  const canvas = $('c'), stage = $('stage');
  const rig = new Rig(model), renderer = new Renderer(canvas, model.canvas);
  // tex=<dir> (relative to the project root) loads the part textures from <dir>/parts/ instead of assets/parts/
  // (tools/check_cuts.py's marker textures); the rig still reads assets/model.json.
  await renderer.load(rig.parts, q.get('tex') ? `../${q.get('tex')}/` : '../assets/');
  $('msg').remove();

  // view=x,y,w,h (canvas units) frames that region; view=head frames hair_back's bbox plus a 10% margin each side.
  let view = { x: 0, y: 0, w: model.canvas.w, h: model.canvas.h };
  const vq = q.get('view');
  if (vq === 'head') {
    const hb = rig.by.hair_back.def, mx = 0.1 * hb.w, my = 0.1 * hb.h;
    view = { x: hb.x - mx, y: hb.y - my, w: hb.w + 2 * mx, h: hb.h + 2 * my };
  } else if (vq) {
    const [x, y, w, h] = vq.split(',').map(Number);
    if ([x, y, w, h].every(Number.isFinite) && w > 0 && h > 0) view = { x, y, w, h };
    else showError(`bad view=${vq} (want x,y,w,h or head)`);
  }
  renderer.setView(view);

  // Fit the viewed region to the stage, keeping its aspect ratio. The drawing buffer is sized from this CSS size.
  const fit = () => {
    const s = Math.min(stage.clientWidth / view.w, stage.clientHeight / view.h);
    canvas.style.width = `${view.w * s}px`; canvas.style.height = `${view.h * s}px`;
  };
  new ResizeObserver(fit).observe(stage); fit();

  const overrides = {}, state = { mesh: q.get('mesh') === '1' }, mic = new Mic(), motion = new Motion();
  for (const p of rig.params) if (q.has(p.id)) overrides[p.id] = clamp(parseFloat(q.get(p.id)) || 0, p.min, p.max);
  const panel = buildPanel($('panel'), { params: rig.params, overrides, state, mic });
  addEventListener('keydown', (e) => { if (e.key.toLowerCase() === 'h') $('panel').classList.toggle('hidden'); });

  if (!still) addEventListener('pointermove', (e) => { // pointer relative to the face on screen, -1..1, y up
    const r = canvas.getBoundingClientRect(), k = r.width / view.w, half = r.width / 2, fc = model.anchors.face_center;
    motion.pointer((e.clientX - (r.left + (fc.x - view.x) * k)) / half, ((r.top + (fc.y - view.y) * k) - e.clientY) / half);
  });

  // sway=id:value,id:value pins those physics outputs (degrees; bust -1..1) in still mode, for pose sheets.
  const sway = q.get('sway');
  if (sway && still) {
    for (const kv of sway.split(',')) {
      const [id, v] = kv.split(':');
      if (id in rig.physics.state && Number.isFinite(parseFloat(v))) rig.physics.pins[id] = parseFloat(v);
      else showError(`bad sway=${kv} (want id:value, id one of ${Object.keys(rig.physics.state).join(' ')})`);
    }
  }

  const values = {};
  const draw = (dt) => {
    rig.update(values, dt, still);
    renderer.draw(rig.parts, state);
    panel.sync(values);
    document.documentElement.dataset.ready = '1';
  };
  if (q.get('manual') === '1') {
    // manual=1: no animation loop; the page is stepped from outside (tools/physics_clip.py) with a fixed dt, so
    // the physics is deterministic. stepFrame({ParamId: value}, dt) renders one frame; other params take their defaults.
    window.stepFrame = (params, dt) => {
      for (const p of rig.params) values[p.id] = params[p.id] ?? p.def;
      draw(dt);
    };
    document.documentElement.dataset.manual = '1';
    return;
  }
  let last = 0;
  const frame = (now) => {
    const dt = last ? Math.min((now - last) / 1000, 0.05) : 1 / 60;
    last = now;
    const auto = still ? {} : motion.update(dt);
    if (mic.active) auto.ParamMouthOpenY = mic.update(dt);
    for (const p of rig.params) values[p.id] = overrides[p.id] ?? auto[p.id] ?? p.def;
    draw(dt);
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

main().catch((e) => { $('msg')?.remove(); showError(e); });
