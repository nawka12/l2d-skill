// Minimal Cubism Core viewer: official Core deformation + a plain WebGL2 renderer mirroring renderer.js (premultiplied alpha, stencil masks).
const $ = (id) => document.getElementById(id);
const errors = $('errors');
const showError = (e) => { errors.style.display = 'block'; errors.textContent += `${e?.stack || e?.message || e}\n`; };
addEventListener('error', (e) => showError(e.error || e.message));
addEventListener('unhandledrejection', (e) => showError(e.reason));

const q = new URLSearchParams(location.search);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
document.body.classList.toggle('clear', q.get('bg') === '0');
if (q.get('panel') === '0') $('panel').classList.add('hidden');

const VS = `#version 300 es
layout(location=0) in vec2 aPos; layout(location=1) in vec2 aUV;
uniform vec2 uRes, uOrg; out vec2 vUV;
void main() { vUV = vec2(aUV.x, 1.0 - aUV.y); vec2 p = aPos - uOrg; gl_Position = vec4(p.x / uRes.x * 2.0 - 1.0, 1.0 - p.y / uRes.y * 2.0, 0.0, 1.0); }`;
const FS = `#version 300 es
precision mediump float; in vec2 vUV; uniform sampler2D uTex; uniform float uAlpha, uCut; out vec4 o;
void main() { vec4 c = texture(uTex, vUV); if (c.a < uCut) discard; o = c * uAlpha; }`;

const loadImage = (url) => new Promise((res, rej) => {
  const img = new Image();
  img.onload = () => res(img); img.onerror = () => rej(new Error(`Failed to load ${url}`));
  img.src = url;
});
const fetchOk = async (url) => { const r = await fetch(url); if (!r.ok) throw new Error(`${r.status} ${url}`); return r; };

async function coreReady() { // the emscripten Core may initialise asynchronously
  for (let i = 0; i < 200; i++) {
    try { Live2DCubismCore.Version.csmGetVersion(); return; } catch { await new Promise((r) => setTimeout(r, 25)); }
  }
  throw new Error('Live2DCubismCore did not initialise');
}

async function main() {
  const modelUrl = new URL(q.get('model') || '../export/vts/avatar/avatar.model3.json', location.href);
  const sibling = (f) => new URL(f, modelUrl).href;
  const def = await (await fetchOk(modelUrl)).json();
  await coreReady();
  const mocBuf = await (await fetchOk(sibling(def.FileReferences.Moc))).arrayBuffer();
  if (Live2DCubismCore.Moc.prototype.hasMocConsistency(mocBuf) !== 1) throw new Error('moc3 failed the consistency check');
  const model = Live2DCubismCore.Model.fromMoc(Live2DCubismCore.Moc.fromArrayBuffer(mocBuf));
  const { CanvasWidth: CW, CanvasHeight: CH, CanvasOriginX: OX, CanvasOriginY: OY, PixelsPerUnit: PPU } = model.canvasinfo;
  const images = await Promise.all(def.FileReferences.Textures.map((t) => loadImage(sibling(t))));

  const canvas = $('c'), stage = $('stage');
  const gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, stencil: true, antialias: true });
  if (!gl) throw new Error('WebGL2 is not available');
  const prog = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]]) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(prog, s);
  }
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  const uRes = gl.getUniformLocation(prog, 'uRes'), uOrg = gl.getUniformLocation(prog, 'uOrg'), uAlpha = gl.getUniformLocation(prog, 'uAlpha'), uCut = gl.getUniformLocation(prog, 'uCut');

  const aniso = gl.getExtension('EXT_texture_filter_anisotropic');
  const texs = images.map((img) => {
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    if (aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 4);
    return tex;
  });

  const D = model.drawables, n = D.ids.length;
  const meshes = Array.from({ length: n }, (_, i) => {
    const pos = gl.createBuffer(), uv = gl.createBuffer(), vao = gl.createVertexArray(), ibo = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, pos); gl.bufferData(gl.ARRAY_BUFFER, D.vertexPositions[i].byteLength, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, uv); gl.bufferData(gl.ARRAY_BUFFER, D.vertexUvs[i], gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, D.indices[i], gl.STATIC_DRAW);
    return { pos, vao, count: D.indices[i].length, px: new Float32Array(D.vertexPositions[i].length) };
  });
  gl.bindVertexArray(null);
  $('msg').remove();

  const drawMesh = (i, alpha, cut) => {
    const m = meshes[i], v = D.vertexPositions[i], px = m.px;
    for (let k = 0; k < v.length; k += 2) { px[k] = v[k] * PPU + OX; px[k + 1] = OY - v[k + 1] * PPU; }
    gl.bindBuffer(gl.ARRAY_BUFFER, m.pos); gl.bufferSubData(gl.ARRAY_BUFFER, 0, px);
    gl.uniform1f(uAlpha, alpha); gl.uniform1f(uCut, cut);
    gl.bindTexture(gl.TEXTURE_2D, texs[D.textureIndices[i]]); gl.bindVertexArray(m.vao);
    gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_SHORT, 0);
  };
  const BLEND = [[gl.ONE, gl.ONE_MINUS_SRC_ALPHA], [gl.ONE, gl.ONE], [gl.DST_COLOR, gl.ONE_MINUS_SRC_ALPHA]];

  // view=x,y,w,h (canvas px) frames that region, as in index.html; default: the whole canvas.
  let view = { x: 0, y: 0, w: CW, h: CH };
  if (q.get('view')) {
    const [x, y, w, h] = q.get('view').split(',').map(Number);
    if ([x, y, w, h].every(Number.isFinite) && w > 0 && h > 0) view = { x, y, w, h };
    else showError(`bad view=${q.get('view')} (want x,y,w,h)`);
  }
  const fit = () => { // keep the viewed region's aspect inside the stage
    const s = Math.min(stage.clientWidth / view.w, stage.clientHeight / view.h);
    canvas.style.width = `${view.w * s}px`; canvas.style.height = `${view.h * s}px`;
  };
  new ResizeObserver(fit).observe(stage); fit();
  addEventListener('keydown', (e) => { if (e.key.toLowerCase() === 'h') $('panel').classList.toggle('hidden'); });

  // Panel: one slider per parameter; query overrides are the initial values, Reset restores them.
  const P = model.parameters, start = Array.from(P.defaultValues);
  P.ids.forEach((id, i) => { if (q.has(id)) start[i] = clamp(parseFloat(q.get(id)) || 0, P.minimumValues[i], P.maximumValues[i]); });
  const values = Float32Array.from(start), inputs = [];
  const panel = $('panel'), el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  P.ids.forEach((id, i) => {
    const row = el('label', 'row'), input = el('input'), out = el('output', '', values[i].toFixed(2));
    Object.assign(input, { type: 'range', min: P.minimumValues[i], max: P.maximumValues[i], step: 0.01, value: values[i] });
    input.oninput = () => { values[i] = +input.value; out.textContent = values[i].toFixed(2); };
    input.reset = () => { input.value = values[i] = start[i]; out.textContent = values[i].toFixed(2); };
    row.append(el('span', 'name', id.replace(/^Param/, '')), input, out);
    panel.append(row); inputs.push(input);
  });
  const reset = el('button', '', 'Reset'); reset.onclick = () => inputs.forEach((x) => x.reset());
  const bar = el('div', 'bar'); bar.append(reset); panel.append(bar);

  const order = Array.from({ length: n }, (_, i) => i);
  const frame = () => {
    P.values.set(values); model.update();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.stencilMask(0xff); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.disable(gl.CULL_FACE);
    gl.useProgram(prog); gl.uniform2f(uRes, view.w, view.h); gl.uniform2f(uOrg, view.x, view.y);
    order.sort((a, b) => D.renderOrders[a] - D.renderOrders[b]);
    for (const i of order) {
      if (!(D.dynamicFlags[i] & 1) || D.opacities[i] < 0.002) continue;
      const mask = D.masks[i], flags = D.constantFlags[i];
      if (mask.length) { // stencil = mask drawables, then draw only where stencil == 1 (or != 1 when inverted)
        gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.ALWAYS, 1, 0xff); gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
        gl.colorMask(false, false, false, false); for (const m of mask) drawMesh(m, 1, 0.5); gl.colorMask(true, true, true, true);
        gl.stencilFunc(flags & 8 ? gl.NOTEQUAL : gl.EQUAL, 1, 0xff); gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
      }
      gl.blendFunc(...BLEND[flags & 3]);
      drawMesh(i, D.opacities[i], 0);
      if (mask.length) { gl.disable(gl.STENCIL_TEST); gl.clear(gl.STENCIL_BUFFER_BIT); }
    }
    gl.bindVertexArray(null);
    document.documentElement.dataset.ready = '1';
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

main().catch((e) => { $('msg')?.remove(); showError(e); });
