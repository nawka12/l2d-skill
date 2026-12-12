"""Section layout of the .moc3 format (column-oriented, one section per field).

Sources: AyagamiDev/docs moc3_file_format.md, OpenL2D moc3ingbird moc3.hexpat.
Each SECTIONS entry is (table, field, dtype, min_version); the file stores the
sections in exactly this order, each preceded by its u32 offset in the table at
0x40. Element counts come from the count table (COUNTS order).
"""

# moc3 version byte -> SDK version
VERSIONS = {1: "3.0", 2: "3.3", 3: "4.0", 4: "4.2", 5: "5.0"}

# Count-table order: (table name, min_version)
COUNTS = [
    ("parts", 1), ("deformers", 1), ("warp_deformers", 1), ("rotation_deformers", 1),
    ("art_meshes", 1), ("parameters", 1), ("part_keyforms", 1),
    ("warp_deformer_keyforms", 1), ("rotation_deformer_keyforms", 1),
    ("art_mesh_keyforms", 1), ("keyform_positions", 1), ("parameter_binding_indices", 1),
    ("keyform_bindings", 1), ("parameter_bindings", 1), ("keys", 1), ("uvs", 1),
    ("position_indices", 1), ("drawable_masks", 1), ("draw_order_groups", 1),
    ("draw_order_group_objects", 1), ("glues", 1), ("glue_infos", 1), ("glue_keyforms", 1),
    ("multiply_colors", 4), ("screen_colors", 4), ("blend_shape_parameter_bindings", 4),
    ("blend_shape_keyform_bindings", 4), ("blend_shapes_warp_deformers", 4),
    ("blend_shapes_art_meshes", 4), ("blend_shape_constraint_indices", 4),
    ("blend_shape_constraints", 4), ("blend_shape_constraint_values", 4),
    ("blend_shapes_parts", 5), ("blend_shapes_rotation_deformers", 5),
    ("blend_shapes_glues", 5),
]

# dtypes: "rt" = 8-byte runtime slot (zero in files), "id" = 64-byte NUL-padded name,
# otherwise a numpy dtype string (little-endian).
I, F, U8, U16, RT, ID = "<i4", "<f4", "u1", "<u2", "rt", "id"
_bs = lambda t, v: [(t, "target_index", I, v), (t, "keyform_binding_begin", I, v),
                    (t, "keyform_binding_count", I, v)]

SECTIONS = [
    ("parts", "runtime", RT, 1), ("parts", "ids", ID, 1),
    ("parts", "keyform_binding_index", I, 1), ("parts", "keyform_begin", I, 1),
    ("parts", "keyform_count", I, 1), ("parts", "is_visible", I, 1),
    ("parts", "is_enabled", I, 1), ("parts", "parent_part_index", I, 1),

    ("deformers", "runtime", RT, 1), ("deformers", "ids", ID, 1),
    ("deformers", "keyform_binding_index", I, 1), ("deformers", "is_visible", I, 1),
    ("deformers", "is_enabled", I, 1), ("deformers", "parent_part_index", I, 1),
    ("deformers", "parent_deformer_index", I, 1), ("deformers", "type", I, 1),
    ("deformers", "specific_index", I, 1),

    ("warp_deformers", "keyform_binding_index", I, 1), ("warp_deformers", "keyform_begin", I, 1),
    ("warp_deformers", "keyform_count", I, 1), ("warp_deformers", "vertex_count", I, 1),
    ("warp_deformers", "rows", I, 1), ("warp_deformers", "columns", I, 1),

    ("rotation_deformers", "keyform_binding_index", I, 1),
    ("rotation_deformers", "keyform_begin", I, 1), ("rotation_deformers", "keyform_count", I, 1),
    ("rotation_deformers", "base_angle", F, 1),

    ("art_meshes", "runtime0", RT, 1), ("art_meshes", "runtime1", RT, 1),
    ("art_meshes", "runtime2", RT, 1), ("art_meshes", "runtime3", RT, 1),
    ("art_meshes", "ids", ID, 1), ("art_meshes", "keyform_binding_index", I, 1),
    ("art_meshes", "keyform_begin", I, 1), ("art_meshes", "keyform_count", I, 1),
    ("art_meshes", "is_visible", I, 1), ("art_meshes", "is_enabled", I, 1),
    ("art_meshes", "parent_part_index", I, 1), ("art_meshes", "parent_deformer_index", I, 1),
    ("art_meshes", "texture_index", I, 1), ("art_meshes", "flags", U8, 1),
    ("art_meshes", "vertex_count", I, 1), ("art_meshes", "uv_begin", I, 1),
    ("art_meshes", "position_index_begin", I, 1), ("art_meshes", "position_index_count", I, 1),
    ("art_meshes", "mask_begin", I, 1), ("art_meshes", "mask_count", I, 1),

    ("parameters", "runtime", RT, 1), ("parameters", "ids", ID, 1),
    ("parameters", "max", F, 1), ("parameters", "min", F, 1), ("parameters", "default", F, 1),
    ("parameters", "is_repeat", I, 1), ("parameters", "decimal_places", I, 1),
    ("parameters", "binding_begin", I, 1), ("parameters", "binding_count", I, 1),

    ("part_keyforms", "draw_order", F, 1),
    ("warp_deformer_keyforms", "opacity", F, 1), ("warp_deformer_keyforms", "position_begin", I, 1),
    ("rotation_deformer_keyforms", "opacity", F, 1), ("rotation_deformer_keyforms", "angle", F, 1),
    ("rotation_deformer_keyforms", "origin_x", F, 1), ("rotation_deformer_keyforms", "origin_y", F, 1),
    ("rotation_deformer_keyforms", "scale", F, 1), ("rotation_deformer_keyforms", "reflect_x", I, 1),
    ("rotation_deformer_keyforms", "reflect_y", I, 1),
    ("art_mesh_keyforms", "opacity", F, 1), ("art_mesh_keyforms", "draw_order", F, 1),
    ("art_mesh_keyforms", "position_begin", I, 1),
    ("keyform_positions", "value", F, 1),
    ("parameter_binding_indices", "value", I, 1),
    ("keyform_bindings", "binding_index_begin", I, 1),
    ("keyform_bindings", "binding_index_count", I, 1),
    ("parameter_bindings", "keys_begin", I, 1), ("parameter_bindings", "keys_count", I, 1),
    ("keys", "value", F, 1),
    ("uvs", "value", F, 1),
    ("position_indices", "value", U16, 1),
    ("drawable_masks", "art_mesh_index", I, 1),
    ("draw_order_groups", "object_begin", I, 1), ("draw_order_groups", "object_count", I, 1),
    ("draw_order_groups", "object_total_count", I, 1),
    ("draw_order_groups", "max_draw_order", I, 1), ("draw_order_groups", "min_draw_order", I, 1),
    ("draw_order_group_objects", "type", I, 1), ("draw_order_group_objects", "index", I, 1),
    ("draw_order_group_objects", "group_index", I, 1),
    ("glues", "runtime", RT, 1), ("glues", "ids", ID, 1),
    ("glues", "keyform_binding_index", I, 1), ("glues", "keyform_begin", I, 1),
    ("glues", "keyform_count", I, 1), ("glues", "art_mesh_index_a", I, 1),
    ("glues", "art_mesh_index_b", I, 1), ("glues", "info_begin", I, 1),
    ("glues", "info_count", I, 1),
    ("glue_infos", "weight", F, 1), ("glue_infos", "position_index", U16, 1),
    ("glue_keyforms", "intensity", F, 1),
    # --- 3.3
    ("warp_deformers", "is_quad_source", I, 2),
    # --- 4.2
    ("parameters", "runtime_ext", RT, 4), ("parameters", "keys_begin", I, 4),
    ("parameters", "keys_count", I, 4),
    ("warp_deformers", "color_begin", I, 4), ("rotation_deformers", "color_begin", I, 4),
    ("art_meshes", "color_begin", I, 4),
    ("multiply_colors", "r", F, 4), ("multiply_colors", "g", F, 4), ("multiply_colors", "b", F, 4),
    ("screen_colors", "r", F, 4), ("screen_colors", "g", F, 4), ("screen_colors", "b", F, 4),
    ("parameters", "type", I, 4), ("parameters", "blend_shape_binding_begin", I, 4),
    ("parameters", "blend_shape_binding_count", I, 4),
    ("blend_shape_parameter_bindings", "keys_begin", I, 4),
    ("blend_shape_parameter_bindings", "keys_count", I, 4),
    ("blend_shape_parameter_bindings", "base_key_index", I, 4),
    ("blend_shape_keyform_bindings", "parameter_binding_index", I, 4),
    ("blend_shape_keyform_bindings", "keyform_begin", I, 4),
    ("blend_shape_keyform_bindings", "keyform_count", I, 4),
    ("blend_shape_keyform_bindings", "constraint_index_begin", I, 4),
    ("blend_shape_keyform_bindings", "constraint_index_count", I, 4),
    *_bs("blend_shapes_warp_deformers", 4), *_bs("blend_shapes_art_meshes", 4),
    ("blend_shape_constraint_indices", "value", I, 4),
    ("blend_shape_constraints", "parameter_index", I, 4),
    ("blend_shape_constraints", "value_begin", I, 4),
    ("blend_shape_constraints", "value_count", I, 4),
    ("blend_shape_constraint_values", "key", F, 4),
    ("blend_shape_constraint_values", "weight", F, 4),
    # --- 5.0
    ("warp_deformer_keyforms", "multiply_color_index", I, 5),
    ("warp_deformer_keyforms", "screen_color_index", I, 5),
    ("rotation_deformer_keyforms", "multiply_color_index", I, 5),
    ("rotation_deformer_keyforms", "screen_color_index", I, 5),
    ("art_mesh_keyforms", "multiply_color_index", I, 5),
    ("art_mesh_keyforms", "screen_color_index", I, 5),
    *_bs("blend_shapes_parts", 5), *_bs("blend_shapes_rotation_deformers", 5),
    *_bs("blend_shapes_glues", 5),
]
