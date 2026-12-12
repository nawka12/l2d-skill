"""Reference evaluator: our own implementation of the moc3 deformation math.

evaluate(model, {param_id: value}) -> dict with, per art mesh, vertex positions
in Core output space (canvas units, +y UP, as Cubism Core reports them),
opacities, integer draw orders, render orders and visibility.

Covers: multi-parameter keyform interpolation, out-of-key-range hiding, warp
deformers (inside the grid only), rotation deformers (incl. reflect), deformer
chains, opacity, draw order groups. Matches Cubism Core 5.1 (see test_moc3.py).
Not covered: blend shapes, glue, colors, warp extrapolation, part/deformer
is_visible/is_enabled flags, repeat parameters.
"""
import math
from itertools import product

import numpy as np

KEY_EPS = 1e-3   # Core: a value 8e-4 past the last key still shows, 1e-3 hides


def _weights(m, kb, values):
    """Keyform (offset, weight) pairs for keyform binding kb; first binding varies fastest.

    Within KEY_EPS of the key range the outermost form holds (no extrapolation);
    further out the object is hidden (None), like the Core.
    """
    b, n = m.keyform_bindings.binding_index_begin[kb], m.keyform_bindings.binding_index_count[kb]
    axes, stride = [], 1
    for pb in m.parameter_binding_indices.value[b:b + n]:
        kb0, kn = m.parameter_bindings.keys_begin[pb], m.parameter_bindings.keys_count[pb]
        keys = m.keys.value[kb0:kb0 + kn].astype(np.float64)
        v = values[_binding_param(m, pb)]
        if v < keys[0] - KEY_EPS or v >= keys[-1] + KEY_EPS:
            return None
        if kn == 1 or v <= keys[0]:
            lo, t = 0, 0.0
        elif v >= keys[-1]:
            lo, t = kn - 2, 1.0
        else:
            lo = int(np.searchsorted(keys, v, side="right")) - 1
            t = (v - keys[lo]) / (keys[lo + 1] - keys[lo])
        axes.append([(lo * stride, 1 - t)] + ([((lo + 1) * stride, t)] if kn > 1 else []))
        stride *= kn
    out = []
    for combo in product(*axes):
        w = math.prod(c[1] for c in combo)
        if w:
            out.append((sum(c[0] for c in combo), w))
    return out or [(0, 1.0)]


def _binding_param(m, pb):
    p = m.parameters
    hit = np.nonzero((p.binding_begin <= pb) & (pb < p.binding_begin + p.binding_count))[0]
    return int(hit[0])


def _mix(ws, begin, get):
    return sum(w * get(begin + off) for off, w in ws)


def _rot(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s], [s, c]])


def _warp(grid, rows, cols, bilinear, pts):
    g = grid.reshape(rows + 1, cols + 1, 2)
    gx, gy = pts[:, 0] * cols, pts[:, 1] * rows
    if np.any((pts < 0) | (pts >= 1)):
        raise NotImplementedError("warp extrapolation (points outside 0..1) not implemented")
    ix, iy = gx.astype(int), gy.astype(int)
    tx, ty = (gx - ix)[:, None], (gy - iy)[:, None]
    a, b, c, d = g[iy, ix], g[iy, ix + 1], g[iy + 1, ix], g[iy + 1, ix + 1]
    if bilinear:
        return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty
    upper = (tx + ty) < 1          # triangle ABC (top-left) vs BDC (bottom-right)
    return np.where(upper, a + (b - a) * tx + (c - a) * ty, d + (c - d) * (1 - tx) + (b - d) * (1 - ty))


def evaluate(m, params=None):
    if m.glues.ids or (m.version >= 4 and len(m.blend_shape_keyform_bindings.keyform_begin)):
        raise NotImplementedError("glue / blend shapes are not implemented")
    values = m.parameters.default.astype(np.float64).copy()
    for k, v in (params or {}).items():
        values[m.parameters.ids.index(k)] = v
    values = np.clip(values, m.parameters.min, m.parameters.max)     # the Core clamps too
    P = m.keyform_positions.value.astype(np.float64)
    pts = lambda K, n: lambda k: P[K.position_begin[k]:K.position_begin[k] + 2 * n].reshape(n, 2)

    # Deformers (parents precede children). Entry: (apply(points), opacity, scale for
    # child rotation deformers), or None when hidden (a key range exceeded, here or above).
    D, W, R = m.deformers, m.warp_deformers, m.rotation_deformers
    xf = []
    for i in range(len(D.ids)):
        parent, s = D.parent_deformer_index[i], D.specific_index[i]
        up = xf[parent] if parent >= 0 else (lambda x: x, 1.0, 1.0)
        table = W if D.type[i] == 0 else R
        ws = _weights(m, table.keyform_binding_index[s], values)
        if up is None or ws is None:
            xf.append(None)
            continue
        p_apply, p_op, p_scale = up
        kb0 = table.keyform_begin[s]
        if D.type[i] == 0:
            K = m.warp_deformer_keyforms
            grid = p_apply(_mix(ws, kb0, pts(K, W.vertex_count[s])))
            op = _mix(ws, kb0, lambda k: float(K.opacity[k]))
            quad = m.version >= 2 and W.is_quad_source[s]
            xf.append((lambda x, g=grid, r=W.rows[s], c=W.columns[s], q=quad: _warp(g, r, c, q, x),
                       op * p_op, p_scale))
        else:
            K = m.rotation_deformer_keyforms
            get = lambda f: _mix(ws, kb0, lambda k: float(f[k]))
            origin = np.array([[get(K.origin_x), get(K.origin_y)]])
            angle, scale, op = get(K.angle), get(K.scale), get(K.opacity)
            first = kb0 + min(o for o, _ in ws)      # reflect flags: lowest-index form
            flip = np.array([-1.0 if K.reflect_x[first] else 1.0,
                             -1.0 if K.reflect_y[first] else 1.0])
            if parent >= 0:   # angle offset: how the parent turns a short "up" vector
                a, b = p_apply(np.vstack([origin, origin + [0.0, -0.1]]))
                v = b - a
                if v.any():
                    angle += math.degrees(math.atan2(v[1], v[0])) + 90.0
                origin = a[None]
            total = scale * p_scale
            rot = _rot(angle + R.base_angle[s])
            xf.append((lambda x, o=origin, M=rot, sc=total, fl=flip: o + (x * fl * sc) @ M.T,
                       op * p_op, total))

    # Art meshes. Hidden ones get NaN outputs (the Core leaves them stale) and sort first.
    A, K = m.art_meshes, m.art_mesh_keyforms
    positions, opacities, orders, visible = [], [], [], []
    for i in range(len(A.ids)):
        ws = _weights(m, A.keyform_binding_index[i], values)
        d = A.parent_deformer_index[i]
        up = xf[d] if d >= 0 else (lambda x: x, 1.0, 1.0)
        n, b = A.vertex_count[i], A.keyform_begin[i]
        visible.append(ws is not None and up is not None)
        if not visible[-1]:
            positions.append(np.full((n, 2), np.nan))
            opacities.append(np.nan)
            orders.append(None)
            continue
        apply, d_op, _ = up
        pos = apply(_mix(ws, b, pts(K, n)))
        positions.append(pos * [1, -1])            # Core reports +y up
        opacities.append(_mix(ws, b, lambda k: float(K.opacity[k])) * d_op)
        orders.append(int(_mix(ws, b, lambda k: float(K.draw_order[k])) + 0.001))

    # Render order: depth-sort each draw order group (ties keep object order),
    # recursing into part groups; hidden objects sort at the group minimum.
    def part_order(i):
        ws = _weights(m, m.parts.keyform_binding_index[i], values)
        return ws and int(_mix(ws, m.parts.keyform_begin[i],
                               lambda k: float(m.part_keyforms.draw_order[k])) + 0.001)
    G, O, seq = m.draw_order_groups, m.draw_order_group_objects, []

    def flatten(g):
        lo, hi = G.min_draw_order[g], G.max_draw_order[g]

        def key(j):
            o = part_order(O.index[j]) if O.type[j] else orders[O.index[j]]
            return (lo if o is None else min(max(o, lo), hi), j)
        for j in sorted(range(G.object_begin[g], G.object_begin[g] + G.object_count[g]), key=key):
            if O.type[j] == 0:
                seq.append(O.index[j])
            elif O.group_index[j] >= 0:
                flatten(O.group_index[j])

    if len(G.object_begin):
        flatten(0)
    render = np.zeros(len(A.ids), int)
    render[seq] = np.arange(len(seq))
    return dict(positions=positions, opacities=np.array(opacities),
                draw_orders=np.array([-1 if o is None else o for o in orders]),
                render_orders=render, visible=np.array(visible))
