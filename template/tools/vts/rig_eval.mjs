// Evaluate web/rig.js (the real rig, in Node) at many parameter sets, for the VTS exporter and its checks.
//
//   node tools/vts/rig_eval.mjs < request.json > result.json
//
// request: { extraParts: [model.json-style part defs added to the rig, e.g. probe grids],
//            jobs: [{ params: {ParamId: rigValue}, sway: {hair_part_id: degrees}, parts: [ids] }] }
// Rig params missing from a job take their defaults. Hair sway is set directly (physics bypassed).
// result: { params: PARAMS, hair: HAIR, meshes: {id: {rest, uv, tri}}, results: [{id: {verts, alpha}}] }
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const { Rig, PARAMS } = await import(join(root, 'web', 'rig.js'));
const { HAIR } = await import(join(root, 'web', 'physics.js'));

const req = JSON.parse(readFileSync(0, 'utf8'));
const model = JSON.parse(readFileSync(join(root, 'assets', 'model.json'), 'utf8'));
model.parts.push(...(req.extraParts ?? []));
const rig = new Rig(model);
rig.physics.snap = () => {}; // sway comes from the job, not from the spring

const A = (x) => Array.from(x);
const out = { params: PARAMS, hair: HAIR, meshes: {}, results: [] };
for (const p of rig.parts) out.meshes[p.id] = { rest: A(p.rest), uv: A(p.uv), tri: A(p.tri) };
for (const job of req.jobs) {
  const P = Object.fromEntries(PARAMS.map((p) => [p.id, job.params?.[p.id] ?? p.def]));
  for (const id in rig.physics.state) Object.assign(rig.physics.state[id], { s: job.sway?.[id] ?? 0, v: 0 });
  rig.update(P, 0, true);
  const r = {};
  for (const id of job.parts ?? rig.parts.map((p) => p.id)) r[id] = { verts: A(rig.by[id].verts), alpha: rig.by[id].alpha };
  out.results.push(r);
}
process.stdout.write(JSON.stringify(out));
