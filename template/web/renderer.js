// Plain WebGL2 renderer: textured grid meshes in canvas coordinates, premultiplied alpha, stencil-clipped irises.
const VS = `#version 300 es
layout(location=0) in vec2 aPos; layout(location=1) in vec2 aUV;
uniform vec2 uRes, uOrg; out vec2 vUV; // canvas units: uOrg = top-left of the framed region, uRes = its size
void main() { vUV = aUV; vec2 p = (aPos - uOrg) / uRes; gl_Position = vec4(p.x * 2.0 - 1.0, 1.0 - p.y * 2.0, 0.0, 1.0); }`;
const FS = `#version 300 es
precision mediump float; in vec2 vUV; uniform sampler2D uTex; uniform float uAlpha, uCut; out vec4 o;
void main() { vec4 c = texture(uTex, vUV); if (c.a < uCut) discard; o = c * uAlpha; }`;
const FS_WIRE = `#version 300 es
precision mediump float; out vec4 o;
void main() { o = vec4(0.0, 0.7, 0.35, 0.7); }`;

function program(gl, vs, fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}

const loadImage = (url) => new Promise((res, rej) => {
  const img = new Image();
  img.onload = () => res(img); img.onerror = () => rej(new Error(`Failed to load ${url}`));
  img.src = url;
});

export class Renderer {
  constructor(canvas, canvasSize) {
    // The drawing buffer follows the canvas's displayed CSS size x devicePixelRatio (see resize), not the model canvas.
    const gl = this.gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, stencil: true, antialias: true });
    if (!gl) throw new Error('WebGL2 is not available');
    this.canvas = canvas; this.size = canvasSize;
    this.view = { x: 0, y: 0, w: canvasSize.w, h: canvasSize.h }; // region of the model canvas shown, canvas units
    this.prog = program(gl, VS, FS); this.wire = program(gl, VS, FS_WIRE);
    this.u = {};
    for (const [k, p] of [['main', this.prog], ['wire', this.wire]]) {
      this.u[k] = { res: gl.getUniformLocation(p, 'uRes'), org: gl.getUniformLocation(p, 'uOrg'), alpha: gl.getUniformLocation(p, 'uAlpha'), cut: gl.getUniformLocation(p, 'uCut') };
    }
    this.anisotropy = gl.getExtension('EXT_texture_filter_anisotropic');
  }

  // parts: Rig parts (rest uv/tri/lines + def.file). Loads every texture before resolving.
  async load(parts, baseUrl) {
    const gl = this.gl, images = await Promise.all(parts.map((p) => loadImage(baseUrl + p.def.file)));
    this.gpu = new Map();
    parts.forEach((p, i) => {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, images[i]);
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (this.anisotropy) gl.texParameterf(gl.TEXTURE_2D, this.anisotropy.TEXTURE_MAX_ANISOTROPY_EXT, 4);

      const pos = gl.createBuffer(), uv = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, pos); gl.bufferData(gl.ARRAY_BUFFER, p.verts.byteLength, gl.DYNAMIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, uv); gl.bufferData(gl.ARRAY_BUFFER, p.uv, gl.STATIC_DRAW);
      const vao = (index, withUV) => {
        const v = gl.createVertexArray(); gl.bindVertexArray(v);
        gl.bindBuffer(gl.ARRAY_BUFFER, pos); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        if (withUV) { gl.bindBuffer(gl.ARRAY_BUFFER, uv); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0); }
        const ibo = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, index, gl.STATIC_DRAW);
        return v;
      };
      this.gpu.set(p.id, { tex, pos, triVao: vao(p.tri, true), lineVao: vao(p.lines, false) });
    });
    gl.bindVertexArray(null);
  }

  setView(v) { this.view = v; }

  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2), c = this.canvas;
    const w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  }

  setRegion(u) {
    const v = this.view;
    this.gl.uniform2f(u.res, v.w, v.h); this.gl.uniform2f(u.org, v.x, v.y);
  }

  drawMesh(p, alpha, cut) {
    const gl = this.gl, g = this.gpu.get(p.id);
    gl.uniform1f(this.u.main.alpha, alpha); gl.uniform1f(this.u.main.cut, cut);
    gl.bindTexture(gl.TEXTURE_2D, g.tex); gl.bindVertexArray(g.triVao);
    gl.drawElements(gl.TRIANGLES, p.tri.length, gl.UNSIGNED_SHORT, 0);
  }

  draw(parts, { mesh = false } = {}) {
    const gl = this.gl, by = this.by ??= new Map(parts.map((p) => [p.id, p]));
    this.resize();
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.stencilMask(0xff); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    // Upload deformed vertices
    for (const p of parts) { gl.bindBuffer(gl.ARRAY_BUFFER, this.gpu.get(p.id).pos); gl.bufferSubData(gl.ARRAY_BUFFER, 0, p.verts); }

    gl.useProgram(this.prog); this.setRegion(this.u.main);
    for (const p of parts) {
      if (p.alpha < 0.002) continue;
      const clip = p.def.clip && by.get(p.def.clip);
      if (clip) { // stencil = deformed eye white, then draw the iris only where stencil == 1
        gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.ALWAYS, 1, 0xff); gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
        gl.colorMask(false, false, false, false); this.drawMesh(clip, 1, 0.5); gl.colorMask(true, true, true, true);
        gl.stencilFunc(gl.EQUAL, 1, 0xff); gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
      }
      this.drawMesh(p, p.alpha, 0);
      if (clip) { gl.disable(gl.STENCIL_TEST); gl.clear(gl.STENCIL_BUFFER_BIT); }
    }

    if (mesh) {
      gl.useProgram(this.wire); this.setRegion(this.u.wire);
      for (const p of parts) {
        if (p.alpha < 0.002) continue;
        gl.bindVertexArray(this.gpu.get(p.id).lineVao); gl.drawElements(gl.LINES, p.lines.length, gl.UNSIGNED_SHORT, 0);
      }
    }
    gl.bindVertexArray(null);
  }
}
