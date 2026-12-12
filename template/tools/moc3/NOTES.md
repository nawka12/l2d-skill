# moc3 notes (for Milestone 2)

Files: `schema.py` (section order), `model.py` (`read`/`write`, column tables),
`builder.py` (new models), `evaluate.py` (our deformer math), `core_eval.mjs` +
`core.py` (official Core runner), `test_moc3.py` (acceptance). "Verified" below means
checked against Cubism Core for Web 5.1.0 (it reads moc3 versions 1 to 5).

## Layout
- Header 0x40 (`MOC3`, version byte, endian byte 0), then the u32 offset table at
  0x40 (0x780 bytes), counts at 0x7c0 (0x80 bytes, or 0x100 for v5), then the 64-byte canvas.
- After that comes one section per field, in `schema.SECTIONS` order. Each starts
  on a 64-byte boundary (id sections on 4). Empty sections point at the aligned cursor.
  The file is padded to 64 bytes. Runtime slots (8 B per object) are zero.
  With these rules all 37 VTS samples (v1, v2, v3, v5) round-trip byte-exact.
- Slices are (begin, count). Position/UV begins count floats (2 per vertex);
  `position_index_begin` counts indices.

## Coordinate spaces
- Canvas: `pixel = unit * PPU + origin` (origin in pixels), +y down in the file.
  The Core reports vertex positions in units with **+y up** (y negated). Verified.
- Root meshes and deformers store canvas units.
- Child of a rotation deformer: `p_parent = origin + R(angle + base_angle) * (scale * flip(p))`.
  `R` is `[[c,-s],[s,c]]` in y-down space, so a positive angle turns clockwise on screen.
  `flip` negates x/y for `reflect_x/y`; the flag comes from the lowest-index form in the interpolation cell.
  Cubism exports give root rotation deformers `scale = 1/PPU` (wanko 1/1200,
  hiyori 1/2976), so their children are in pixels around the origin. Verified.
- Child of a warp deformer: 0..1 across the grid, (0,0) = top-left point. x maps to
  `columns`, y to `rows`. Grid points are row-major, stored in the parent's space.
  - Inside the grid, v1 always uses the triangle split (A+(B-A)x+(C-A)y if x+y<1, else the BDC triangle).
  - From v2 on, `is_quad_source=1` selects bilinear. Verified both.
  - Outside [0,1): extrapolation per the AyagamiDev doc. **Not implemented here.**
- Deformer chains (verified):
  - A warp under a rotation deformer has its grid points mapped by it.
  - A rotation under a rotation stacks the transforms.
  - A rotation under a warp: its origin is warped, and its angle gains the angle of
    the warped `(0,-0.1)` vector from the origin. Its scale is inherited from the nearest rotation ancestor.

## Keyform interpolation
- Each object has a keyform binding: an ordered list of parameter bindings (param + strictly increasing keys).
- Forms fill the full grid with the **first binding varying fastest**:
  `form = i0 + n0*(i1 + n1*i2...)`.
- Positions, opacity, draw order, and rotation angle/origin/scale are multilinear in the cell around the parameter values.
- Parameter values are clamped to [min, max] (verified).
- Inside the key range you interpolate. Up to ~1e-3 past an end key, the end form holds: there's no extrapolation.
  Further out, the object is **hidden**: its Core `dynamicFlags` bit0 is 0 and its outputs
  are left stale. The hiding spreads to every descendant of a deformer, and hidden meshes sort to the group minimum.
  A single-key binding is an on/off switch. Verified.
- Mesh opacity = form opacity × the opacity of every ancestor deformer (× runtime part opacity, default 1).

## Draw order, render order, masks
- Mesh draw order is interpolated, then `int(v + 0.001)`. That value is the Core's `drawOrders`.
- Draw order groups (group 0 = root) list objects in back-to-front base order.
- Each group is sorted stably by `clamp(order, min, max)` ascending; ties keep list order.
  A part object (type 1) expands its own group (`group_index`) in place.
- `renderOrders[i]` is the mesh's position in the flattened list, with 0 drawn first (back). Verified.
- Masks: `mask_begin/count` index `drawable_masks.art_mesh_index`; the Core reports them as `drawables.masks`.
  A masked mesh is clipped to the union of its masks' alpha.
- `flags` (= Core `constantFlags`): bits 0-1 are the blend mode (0 normal, 1 add, 2 multiply).
  Bit 2 is double-sided (no culling) and bit 3 inverts the mask.

## Unknown or unverified fields (defaults we write)
- `canvas.flags` bit0 ("reverse Y"): 0 in every sample. Its effect is untested.
- `is_visible` / `is_enabled` on parts, deformers and meshes: always 1 in the samples. We write 1.
  The evaluator ignores them.
- `parameters.decimal_places`: the doc calls it a snap type (0 floor, 1 snap, 3 normal). Every sample uses 3, so we write 3.
- `binding_begin` is -1 for a parameter with no bindings (sample convention).
  Every other empty slice points at the running cursor.
- Draw group min/max look like the min/max draw order of the group's direct objects. The builder uses that.
- Parts get one form, `draw_order` 500, on an empty keyform binding.
  Part depth only matters for part draw groups, which the builder doesn't emit.
- v4.2+ data (multiply/screen colors, blend shapes, parameter key lists) and glue are read and written but not modelled.
  The builder emits v1 to v3 only, and the evaluator refuses glue and blend shapes.
- From-scratch output uses **v1 (SDK 3.0)**: the lowest version, and it has every feature we need.
  VTS ships v1 models (hiyori, wanko). Use v2+ only if you need bilinear warps.
