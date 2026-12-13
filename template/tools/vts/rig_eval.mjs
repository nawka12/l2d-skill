// Evaluate web/rig.js (the real rig, in Node) at many parameter sets, for the VTS exporter and its checks.
//
//   node tools/vts/rig_eval.mjs < request.json > result.json
//
// request: { extraParts: [model.json-style part defs added to the rig, e.g. probe grids],
//            jobs: [{ params: {ParamId: rigValue}, sway: {spring_id: degrees}, parts: [ids], bodyAt: [x, y, x, y, ...] }] }
// Rig params missing from a job take their defaults. Every physics output the model has is set directly (physics
// bypassed), by its id (the rig's springs, of physics.js SPRINGS hair_front hair_side_l hair_side_r hair_back ahoge
// monocle_chain skirt arm_r arm_l = degrees, bust = -1..1); ids a job leaves out are 0. bodyAt: canvas points where
// the job also reads the torso's own transform (bodyT, through the body mesh with its rest swapped for these points;
// bust sway must be 0), returned as result id "bodyAt".
// result: { params: the rig's params, springs: its springs, bodyRot: its body roll (deg / unit), bust: BUST,
//          armBend: {arm_r, arm_l: bend ramp start t0} (if the model has arms), meshes: {id: {rest, uv, tri}},
//          results: [{id: {verts, alpha}}] }
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const { Rig, BUST } = await import(join(root, 'web', 'rig.js'));

const req = JSON.parse(readFileSync(0, 'utf8'));
const model = JSON.parse(readFileSync(join(root, 'assets', 'model.json'), 'utf8'));
model.parts.push(...(req.extraParts ?? []));
const rig = new Rig(model);
rig.physics.snap = () => {}; // sway comes from the job, not from the spring

const A = (x) => Array.from(x);
const out = { params: rig.params, springs: rig.springs, bodyRot: rig.bodyRot, bust: BUST, meshes: {}, results: [],
  armBend: Object.fromEntries(['arm_r', 'arm_l'].filter((id) => rig.by[id]).map((id) => [id, rig.by[id].bend0])) };
for (const p of rig.parts) out.meshes[p.id] = { rest: A(p.rest), uv: A(p.uv), tri: A(p.tri) };
for (const job of req.jobs) {
  const P = Object.fromEntries(rig.params.map((p) => [p.id, job.params?.[p.id] ?? p.def]));
  for (const id in rig.physics.state) Object.assign(rig.physics.state[id], { s: job.sway?.[id] ?? 0, v: 0 });
  rig.update(P, 0, true);
  const r = {};
  for (const id of job.parts ?? rig.parts.map((p) => p.id)) r[id] = { verts: A(rig.by[id].verts), alpha: rig.by[id].alpha };
  if (job.bodyAt) {
    if (job.sway?.bust) throw new Error('bodyAt needs bust sway 0');
    const body = rig.by.body, keep = [body.rest, body.verts];
    [body.rest, body.verts] = [Float32Array.from(job.bodyAt), new Float32Array(job.bodyAt.length)];
    rig.update(P, 0, true);
    r.bodyAt = { verts: A(body.verts), alpha: 1 };
    [body.rest, body.verts] = keep;
  }
  out.results.push(r);
}
process.stdout.write(JSON.stringify(out));
