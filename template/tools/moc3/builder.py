"""Build a brand-new Model in code.

Objects are described semantically (ids, parent refs, keyform grids); build()
derives every index table: parameter bindings + keys, keyform bindings,
keyform/position/uv/index/mask pools, draw order group, specific indices.

Keyform grids: `keys=[("ParamA", [k0, k1, ...]), ("ParamB", [...])]` and one form
per grid point, ordered with the FIRST parameter varying fastest
(form index = iA + nA * iB). No keys = exactly one form.

Coordinates are moc-native (see NOTES.md): root objects use canvas units
(pixels / PPU, origin at canvas origin, +y down); children of a rotation
deformer use its local frame (usually pixels: give the root rotation deformer
scale 1/PPU); children of a warp deformer use its 0..1 grid space.
"""
from dataclasses import dataclass, field
from math import prod

import numpy as np

from .model import Canvas, Model


@dataclass
class RotationForm:
    angle: float = 0.0            # degrees, clockwise on screen
    x: float = 0.0                # origin in the parent's space
    y: float = 0.0
    scale: float = 1.0
    opacity: float = 1.0
    reflect_x: bool = False
    reflect_y: bool = False


@dataclass
class WarpForm:
    positions: np.ndarray         # ((rows+1)*(cols+1), 2), row-major from top-left
    opacity: float = 1.0


@dataclass
class MeshForm:
    positions: np.ndarray         # (vertex_count, 2)
    opacity: float = 1.0
    draw_order: float = 500.0


@dataclass
class _Obj:
    id: str
    keys: list
    forms: list
    part: int
    parent: int                   # deformer index or -1
    extra: dict = field(default_factory=dict)


BLEND_NORMAL, BLEND_ADD, BLEND_MULTIPLY = 0, 1, 2


class Builder:
    def __init__(self, width, height, pixels_per_unit=None, origin=None):
        ppu = pixels_per_unit or max(width, height)
        ox, oy = origin if origin is not None else (width / 2, height / 2)
        self.canvas = Canvas(ppu, ox, oy, width, height, 0)
        self.params, self.parts, self.deformers, self.meshes = [], [], [], []

    # -- objects ---------------------------------------------------------------
    def add_parameter(self, id, min, max, default, repeat=False, decimal_places=3):
        self.params.append(dict(id=id, min=min, max=max, default=default, repeat=repeat,
                                decimal_places=decimal_places))
        return len(self.params) - 1

    def add_part(self, id, parent=-1, visible=True, enabled=True, draw_order=500.0):
        self.parts.append(dict(id=id, parent=parent, visible=visible, enabled=enabled,
                               draw_order=draw_order))
        return len(self.parts) - 1

    def add_rotation_deformer(self, id, forms, keys=(), part=-1, parent=-1, base_angle=0.0):
        return self._add_deformer(_Obj(id, list(keys), list(forms), part, parent,
                                       dict(type=1, base_angle=base_angle)))

    def add_warp_deformer(self, id, rows, columns, forms, keys=(), part=-1, parent=-1,
                          bilinear=False):
        n = (rows + 1) * (columns + 1)
        forms = [WarpForm(np.asarray(f.positions, np.float32).reshape(n, 2), f.opacity)
                 for f in forms]
        return self._add_deformer(_Obj(id, list(keys), forms, part, parent,
                                       dict(type=0, rows=rows, columns=columns,
                                            bilinear=bilinear, vertex_count=n)))

    def add_art_mesh(self, id, uvs, indices, forms, keys=(), part=-1, parent=-1, texture=0,
                     masks=(), blend_mode=BLEND_NORMAL, double_sided=True, invert_mask=False):
        uvs = np.asarray(uvs, np.float32).reshape(-1, 2)
        forms = [MeshForm(np.asarray(f.positions, np.float32).reshape(len(uvs), 2), f.opacity,
                          f.draw_order) for f in forms]
        if not -1 <= parent < len(self.deformers):
            raise ValueError(f"{id}: unknown parent deformer {parent}")
        flags = blend_mode | (4 if double_sided else 0) | (8 if invert_mask else 0)
        obj = _Obj(id, list(keys), forms, part, parent,
                   dict(uvs=uvs, indices=np.asarray(indices, np.uint16).reshape(-1),
                        texture=texture, masks=list(masks), flags=flags))
        self._check(obj)
        self.meshes.append(obj)
        return len(self.meshes) - 1

    def _add_deformer(self, obj):
        if not -1 <= obj.parent < len(self.deformers):
            raise ValueError(f"{obj.id}: parent deformer must be added first")
        self._check(obj)
        self.deformers.append(obj)
        return len(self.deformers) - 1

    def _check(self, obj):
        ids = [p["id"] for p in self.params]
        for pid, ks in obj.keys:
            if pid not in ids:
                raise ValueError(f"{obj.id}: unknown parameter {pid}")
            if list(ks) != sorted(ks) or len(set(ks)) != len(ks):
                raise ValueError(f"{obj.id}: keys for {pid} must be strictly increasing")
        need = prod(len(k) for _, k in obj.keys)
        if len(obj.forms) != need:
            raise ValueError(f"{obj.id}: {len(obj.forms)} forms, key grid needs {need}")

    # -- build -----------------------------------------------------------------
    def build(self, version=1) -> Model:
        if version not in (1, 2, 3):
            raise ValueError("builder emits moc3 versions 1..3 (no colors/blend shapes)")
        m = Model(version=version, canvas=self.canvas)
        cols = {}                                     # (table, field) -> list

        def put(t, **kw):
            for f, val in kw.items():
                cols.setdefault((t, f), []).append(val)

        # Parameter bindings: one per distinct (param, keys); grouped by parameter.
        pids = [p["id"] for p in self.params]
        objs = self.deformers + self.meshes
        per_param = {pid: [] for pid in pids}
        for o in objs:
            for pid, ks in o.keys:
                ks = tuple(float(k) for k in ks)
                if ks not in per_param[pid]:
                    per_param[pid].append(ks)
        pb_index, keys = {}, []
        for p in self.params:
            ks_list = per_param[p["id"]]
            put("parameters", ids=p["id"], max=p["max"], min=p["min"], default=p["default"],
                is_repeat=int(p["repeat"]), decimal_places=p["decimal_places"],
                binding_begin=len(pb_index) if ks_list else -1, binding_count=len(ks_list))
            for ks in ks_list:
                pb_index[(p["id"], ks)] = len(pb_index)
                put("parameter_bindings", keys_begin=len(keys), keys_count=len(ks))
                keys += ks
        m.keys.value = np.array(keys, np.float32)

        # Keyform bindings: one per distinct ordered list of parameter bindings.
        kb_index, pbi = {}, []

        def kb(o_keys):
            sig = tuple(pb_index[(pid, tuple(float(k) for k in ks))] for pid, ks in o_keys)
            if sig not in kb_index:
                kb_index[sig] = len(kb_index)
                put("keyform_bindings", binding_index_begin=len(pbi), binding_index_count=len(sig))
                pbi.extend(sig)
            return kb_index[sig]

        for i, p in enumerate(self.parts):
            put("parts", ids=p["id"], keyform_binding_index=kb([]), keyform_begin=i,
                keyform_count=1, is_visible=int(p["visible"]), is_enabled=int(p["enabled"]),
                parent_part_index=p["parent"])
            put("part_keyforms", draw_order=p["draw_order"])

        positions = []                                # list of (n,2) arrays -> pool
        pos_len = [0]

        def add_positions(a):
            begin = pos_len[0]
            positions.append(a)
            pos_len[0] += a.size
            return begin

        n_warp = n_rot = 0
        for o in self.deformers:
            e, b = o.extra, kb(o.keys)
            specific = n_warp if e["type"] == 0 else n_rot
            put("deformers", ids=o.id, keyform_binding_index=b, is_visible=1, is_enabled=1,
                parent_part_index=o.part, parent_deformer_index=o.parent, type=e["type"],
                specific_index=specific)
            if e["type"] == 0:
                put("warp_deformers", keyform_binding_index=b,
                    keyform_begin=len(cols.get(("warp_deformer_keyforms", "opacity"), [])),
                    keyform_count=len(o.forms), vertex_count=e["vertex_count"],
                    rows=e["rows"], columns=e["columns"], is_quad_source=int(e["bilinear"]))
                for f in o.forms:
                    put("warp_deformer_keyforms", opacity=f.opacity,
                        position_begin=add_positions(f.positions))
                n_warp += 1
            else:
                put("rotation_deformers", keyform_binding_index=b,
                    keyform_begin=len(cols.get(("rotation_deformer_keyforms", "opacity"), [])),
                    keyform_count=len(o.forms), base_angle=e["base_angle"])
                for f in o.forms:
                    put("rotation_deformer_keyforms", opacity=f.opacity, angle=f.angle,
                        origin_x=f.x, origin_y=f.y, scale=f.scale, reflect_x=int(f.reflect_x),
                        reflect_y=int(f.reflect_y))
                n_rot += 1

        uv_len = idx_len = 0
        masks, uvs, indices = [], [], []
        for i, o in enumerate(self.meshes):
            e = o.extra
            put("art_meshes", ids=o.id, keyform_binding_index=kb(o.keys),
                keyform_begin=len(cols.get(("art_mesh_keyforms", "opacity"), [])),
                keyform_count=len(o.forms), is_visible=1, is_enabled=1,
                parent_part_index=o.part, parent_deformer_index=o.parent,
                texture_index=e["texture"], flags=e["flags"], vertex_count=len(e["uvs"]),
                uv_begin=uv_len, position_index_begin=idx_len,
                position_index_count=len(e["indices"]), mask_begin=len(masks),
                mask_count=len(e["masks"]))
            for f in o.forms:
                put("art_mesh_keyforms", opacity=f.opacity, draw_order=f.draw_order,
                    position_begin=add_positions(f.positions))
            masks += e["masks"]
            uvs.append(e["uvs"])
            indices.append(e["indices"])
            uv_len += e["uvs"].size
            idx_len += len(e["indices"])
            put("draw_order_group_objects", type=0, index=i, group_index=-1)

        draw_orders = [int(f.draw_order) for o in self.meshes for f in o.forms]
        if self.meshes:
            put("draw_order_groups", object_begin=0, object_count=len(self.meshes),
                object_total_count=len(self.meshes), max_draw_order=max(draw_orders),
                min_draw_order=min(draw_orders))

        m.parameter_binding_indices.value = np.array(pbi, np.int32)
        m.keyform_positions.value = (np.concatenate([p.reshape(-1) for p in positions])
                                     if positions else np.zeros(0, np.float32))
        m.uvs.value = np.concatenate([u.reshape(-1) for u in uvs]) if uvs else []
        m.position_indices.value = np.concatenate(indices) if indices else []
        m.drawable_masks.art_mesh_index = np.array(masks, np.int32)
        for (t, f), vals in cols.items():
            setattr(getattr(m, t), f, vals if f == "ids" else np.array(vals))
        return m
