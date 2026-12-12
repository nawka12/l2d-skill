// Evaluate a .moc3 in the official Cubism Core for Web (tools/vendor/live2dcubismcore.min.js).
//
//   node tools/moc3/core_eval.mjs model.moc3 < params.json > out.json
//
// params.json: a list of {ParamId: value} dicts (missing params stay at default;
// {} = all defaults). Output JSON: Core/moc info, consistency, static drawable data,
// and one frame per param dict with every drawable's dynamic outputs.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const here = dirname(fileURLToPath(import.meta.url));
// Core prints a banner via console.log; keep stdout pure JSON.
console.log = (...a) => process.stderr.write(a.join(" ") + "\n");
const corePath = join(here, "..", "vendor", "live2dcubismcore.min.js");
const src = readFileSync(corePath, "utf8");
// The emscripten build probes CommonJS globals; shim them for this ES module.
const Core = new Function("require", "__dirname", "__filename", src + "\nreturn Live2DCubismCore;")(
  createRequire(import.meta.url), dirname(corePath), corePath);
// The emscripten runtime initialises asynchronously; poll until it answers.
for (let i = 0; ; i++) {
  try { Core.Version.csmGetVersion(); break; } catch (e) { if (i > 200) throw e; }
  await new Promise((r) => setTimeout(r, 10));
}
Core.Logging.csmSetLogFunction((msg) => process.stderr.write("[core] " + msg + "\n"));

const bytes = readFileSync(process.argv[2]);
const buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
const paramSets = JSON.parse(readFileSync(0, "utf8") || "[]");

const v = Core.Version.csmGetVersion();
const out = {
  coreVersion: `${v >>> 24}.${(v >> 16) & 0xff}.${v & 0xffff}`,
  latestMocVersion: Core.Version.csmGetLatestMocVersion(),
  consistent: Core.Moc.prototype.hasMocConsistency(buf),
};
const moc = out.consistent ? Core.Moc.fromArrayBuffer(buf) : null;
const model = moc && Core.Model.fromMoc(moc);
out.loaded = !!model;
if (model) {
  out.mocVersion = Core.Version.csmGetMocVersion(moc, buf);
  const ci = model.canvasinfo;
  out.canvas = { width: ci.CanvasWidth, height: ci.CanvasHeight, originX: ci.CanvasOriginX,
                 originY: ci.CanvasOriginY, pixelsPerUnit: ci.PixelsPerUnit };
  const P = model.parameters, D = model.drawables, A = (x) => Array.from(x);
  out.parameters = { ids: P.ids, min: A(P.minimumValues), max: A(P.maximumValues),
                     default: A(P.defaultValues), types: P.types && A(P.types) };
  out.parts = { ids: model.parts.ids, parents: A(model.parts.parentIndices) };
  out.drawables = {
    ids: D.ids, textureIndices: A(D.textureIndices), constantFlags: A(D.constantFlags),
    vertexCounts: A(D.vertexCounts), masks: D.masks.map(A), parentPartIndices: A(D.parentPartIndices),
    indices: D.indices.map(A), uvs: D.vertexUvs.map(A),
  };
  const idx = new Map(P.ids.map((id, i) => [id, i]));
  out.frames = paramSets.map((ps) => {
    P.values.set(P.defaultValues);
    for (const [k, val] of Object.entries(ps)) {
      if (!idx.has(k)) throw new Error("unknown parameter " + k);
      P.values[idx.get(k)] = val;
    }
    model.update();
    return {
      params: ps, vertexPositions: D.vertexPositions.map(A), opacities: A(D.opacities),
      drawOrders: A(D.drawOrders), renderOrders: A(D.renderOrders), dynamicFlags: A(D.dynamicFlags),
      multiplyColors: A(D.multiplyColors), screenColors: A(D.screenColors),
    };
  });
}
process.stdout.write(JSON.stringify(out));
