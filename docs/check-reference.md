# Audit check reference

Regenerate with `uv --system-certs run python scripts/generate_check_reference.py`.
Use the exact code with `--only`, `--ignore`, or a suppression rule.
The domain below groups related checks. The JSON finding's domain identifies the audit that emitted it.
The serious gate counts errors. The any gate also counts warnings and informational findings.

## Runtime codes

- `naming_policy:<code>` is a warning from a custom name rule. Review the matched pattern and the example in `data`.
- The openusd domain uses identifiers and severity from the installed USD validators. Inspect `message`, `data.validator`, `data.sites`, and `data.layers` to locate the cause. Available identifiers depend on the USD build.

## Assets

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `missing_authored_asset` | error | The USD resolver could not find an authored asset. | Make the asset available to the same resolver context or update the path. |
| `udim_tile_coverage_gap` | info | A numeric gap exists between observed UDIM tiles. | Review whether the sparse tile layout is intentional. |
| `unverifiable_asset` | info | Existence depends on an unresolved pattern or resolver scheme. | Check the intended resolver or inspect the authored asset family. |

## Audit

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `check_failed` | error | An audit check could not complete. | Inspect the recorded exception and repair the data or runtime. |
| `unloaded_payload` | warning | A payload is unloaded and its contents were skipped. | Load payloads for complete coverage. |
| `usd_composition_error` | error | OpenUSD could not compose part of the stage. | Repair the referenced asset, target prim, or composition arc. |
| `usd_diagnostic_error` | error | OpenUSD reported an error during the audit. | Inspect the message and the affected prim or layer. |
| `usd_diagnostic_status` | info | OpenUSD emitted a status message during the audit. | Review the message for context. |
| `usd_diagnostic_warning` | warning | OpenUSD reported a warning during the audit. | Inspect the message and the affected prim or layer. |
| `usd_validation_unavailable` | info | OpenUSD has no Python ValidationContext in this runtime. | Use a newer OpenUSD runtime to include built-in validators. |

## Geometry

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `animated_large_point_displacement` | warning | Point displacement exceeds the configured ratio. | Check the deformation, transforms, and units. |
| `animated_non_finite_points` | error | Sampled points contain NaN or infinity. | Repair the deformation at the recorded time. |
| `animated_point_count_change` | error | The point count changes over time. | Check the topology and point data across samples. |
| `animated_points_outside_static_extent` | warning | Sampled geometry exceeds a static extent. | Author an extent that covers deformation. |
| `animated_topology_change` | warning | Face topology changes across sampled times. | Review whether varying topology is intentional. |
| `authored_extent_mismatch` | warning | The authored extent disagrees with point bounds. | Recompute extent at the affected audit time. |
| `corner_index_out_of_range` | error | A corner index is outside the mesh point array. | Repair corner indices. |
| `corner_sharpness_count_mismatch` | error | Corner sharpness and corner index counts differ. | Author one sharpness per corner. |
| `crease_index_count_mismatch` | error | Crease lengths disagree with their index array. | Rebuild crease indices and lengths together. |
| `crease_index_out_of_range` | error | A crease index is outside the mesh point array. | Repair crease indices. |
| `crease_length_too_short` | error | A crease has fewer than two points. | Remove or correct the crease. |
| `crease_sharpness_count_mismatch` | error | Crease sharpness count disagrees with crease or segment count. | Author one sharpness per crease or segment. |
| `curve_point_count_mismatch` | error | Curve vertex counts disagree with the points array. | Re-export curve counts and points together. |
| `duplicate_geom_subset_indices` | warning | An element appears more than once within one subset. | Remove duplicate indices. |
| `duplicate_hole_indices` | warning | The same face appears more than once in holeIndices. | Keep each hole face once. |
| `empty_or_negative_faces` | error | Faces have zero or negative vertex counts. | Remove invalid faces and rebuild topology. |
| `empty_points` | error | The authored points array is empty. | Author points or remove the empty mesh. |
| `extent_wrong_type` | warning | Extent has an incompatible type or shape. | Author two three-component bounds corners. |
| `face_vertex_count_index_length_mismatch` | error | The face counts do not sum to the index array length. | Rebuild or re-export the mesh topology. |
| `face_vertex_counts_wrong_type` | error | Face counts are not a one-dimensional integer array. | Re-export faceVertexCounts as an int array. |
| `face_vertex_indices_wrong_type` | error | Face indices are not a one-dimensional integer array. | Re-export faceVertexIndices as an int array. |
| `faces_with_repeated_vertices` | warning | A polygon references the same point more than once. | Repair duplicate corners in the affected faces. |
| `geom_subset_index_out_of_range` | error | A subset index exceeds the available elements. | Update indices for the mesh topology. |
| `geom_subset_indices_wrong_type` | error | A subset's indices have the wrong type. | Author the indices as an integer array. |
| `geom_subset_invalid_family` | error | The geometry subset family violates its overlap or coverage rule. | Repair subset members or their family type. |
| `geometry_array_length_mismatch` | error | A per-element array length disagrees with the positions or target count. | Rebuild the affected arrays together. |
| `geometry_array_wrong_type` | error | A geometry array has an incompatible USD type or shape. | Re-export the attribute with the schema's array type. |
| `geometry_samples_outside_stage_range` | warning | Geometry samples lie outside the authored stage range. | Check the stage range against the authored samples. |
| `hole_index_out_of_range` | error | A hole index is outside the mesh face array. | Repair the hole face indices. |
| `huge_coordinate_points` | warning | Coordinates exceed the configured magnitude. | Verify units, transforms, and intentional placement. |
| `invalid_basis_curve_layout` | error | The basis curve type, wrap, or control-point layout is incompatible. | Match control points to the chosen basis and wrap. |
| `invalid_curve_vertex_count` | error | A curve has an invalid vertex count. | Repair the curve layout or remove collapsed curves. |
| `invalid_instance_orientations` | error | Instance orientations contain invalid quaternion values. | Use finite valid instance quaternions. |
| `invalid_instance_scales` | error | Instance scales contain invalid values. | Repair invalid scales before export. |
| `invalid_nurbs_curve_order` | error | A NURBS curve has an incompatible order. | Set an order valid for the control-point count. |
| `invalid_subdivision_scheme` | error | The subdivision scheme token is invalid. | Author a supported UsdGeomMesh subdivision scheme. |
| `invalid_widths_interpolation` | error | Widths use an unsupported interpolation. | Author widths with supported geometry interpolation. |
| `invisible_instance_id_out_of_range` | warning | An invisible ID does not map to an instance. | Update invisibleIds to match the current instance IDs. |
| `missing_face_vertex_counts` | error | Face counts are missing. | Author one vertex count per face. |
| `missing_face_vertex_indices` | error | Face indices are missing. | Author point indices per face. |
| `missing_geometry_array` | error | An expected geometry array has no value. | Author the named array at the audit time. |
| `missing_points` | error | The mesh has no points value. | Author points at the audit time. |
| `near_zero_transform_determinant` | error | The transform is effectively singular. | Repair zero scale or another degenerate transform. |
| `negative_face_vertex_indices` | error | Faces refer to negative point indices. | Replace invalid indices with valid zero-based point indices. |
| `negative_transform_determinant` | warning | The transform reverses handedness. | Verify mirroring and normals in the target pipeline. |
| `non_finite_points` | error | Positions contain NaN or infinity. | Fix the source geometry or deformation causing invalid positions. |
| `normals_length_mismatch` | warning | Normal cardinality disagrees with interpolation. | Recompute normals with the intended interpolation. |
| `normals_non_finite` | error | Normals contain NaN or infinity. | Recompute normals after repairing degenerate faces. |
| `normals_wrong_type` | warning | Normals have an incompatible type or shape. | Author a three-component normal array. |
| `one_or_two_vertex_faces` | error | Faces have too few vertices to form a polygon. | Remove or repair collapsed polygons. |
| `out_of_range_face_vertex_indices` | error | Faces refer to points outside the points array. | Rebuild the faces against the current points array. |
| `points_wrong_type` | error | Points have an incompatible USD type or shape. | Re-export the points attribute as three-component positions. |
| `primvar_element_size_mismatch` | warning | A primvar array cannot be divided into elementSize groups. | Repair the array or its elementSize metadata. |
| `primvar_index_out_of_range` | error | A primvar index refers outside its value table. | Repair the indexed primvar against its grouped value table. |
| `primvar_indices_wrong_type` | error | Primvar indices use an incompatible type. | Author indices as an int array. |
| `primvar_length_mismatch` | warning | Primvar cardinality disagrees with interpolation. | Match the value or index count to interpolation and topology. |
| `prototype_index_out_of_range` | error | An instance selects an index outside the prototype relationship. | Repair protoIndices against the prototype target order. |
| `subdivision_attribute_wrong_type` | error | A subdivision attribute has the wrong type. | Re-export subdivision attributes with schema types. |
| `subdivision_crease_data_ignored` | warning | Creases or corners are authored on a non-subdividing mesh. | Review the subdivision scheme or remove unused creases and corners. |
| `uv_empty` | warning | An authored UV channel contains no values. | Populate the UV channel or remove it. |
| `uv_unusual_interpolation` | warning | UVs use an unusual interpolation. | Verify the UV mapping and use vertex or faceVarying as appropriate. |
| `zero_area_triangles` | warning | A triangle has area at or below the configured tolerance. | Repair collapsed or collinear triangles. |

## Hierarchy

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `asset_model_kind_missing` | info | An asset-model root has no authored kind. | Author the intended model kind if required by downstream tools. |
| `deep_collision_like_mesh` | info | A collision-like Mesh appears deep in the hierarchy. | Verify placement in the collision pipeline. |
| `empty_scope` | info | A Scope has no children, references, or payload. | Remove an unused scope or add its intended children. |
| `invalid_model_hierarchy` | warning | Authored kind does not compose into a valid model hierarchy. | Give parent models valid grouping kinds. |
| `leaf_scope` | info | A Scope has no composed children. | Check whether the empty scope is intentional. |
| `mesh_with_mesh_child` | warning | A Mesh has a Mesh child. | Review the intended grouping and transforms. |
| `model_group_without_child_models` | info | A group model contains no child models. | Review the group kind or add the intended child models. |
| `nested_component_model` | warning | A component model contains another model. | Place participating models under a valid group or assembly. |
| `same_name_parent_child` | warning | The child repeats its parent's name. | Review duplicate grouping or rename the child. |
| `single_child_chain` | info | A single child repeats the parent name or prefix. | Review whether the grouping level is needed. |
| `xform_mesh_same_name` | warning | A Mesh repeats its Xform parent's name. | Use distinct transform and shape names if required. |

## Materials

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `direct_binding_targets_missing` | error | A material binding points at a missing prim or collection. | Repair the binding target or compose the missing definition. |
| `direct_binding_targets_not_material` | error | A material binding target is not a Material. | Bind to the intended UsdShade Material. |
| `geom_subset_without_computed_material` | info | A geometry subset has no computed material. | Bind a material if this subset is intended for shading. |
| `material_unused_texture_coordinates` | info | The material does not consume an authored texture coordinate primvar. | Review the shader network or remove unused coordinates. |
| `materials_without_surface_output` | warning | A material has no connected universal surface output. | Review the renderer-specific outputs or connect a surface shader. |
| `mesh_without_computed_material` | info | A mesh has no computed mesh-level material. | Check whether material comes from subsets or should be bound on the mesh. |
| `mesh_without_mesh_or_subset_material` | warning | No material is computed on the mesh or any subset. | Bind a material if the mesh is intended to render shaded. |
| `shader_primvar_invalid_name` | error | A shader requests an invalid primvar name. | Choose a valid primvar identifier without the reserved indices suffix. |
| `shader_primvar_not_authored` | warning | A bound shader reads an unauthored primvar. | Author the primvar, inherit it, or change the shader input. |
| `shader_primvar_type_mismatch` | warning | A bound shader reads a primvar of an incompatible type. | Match the primvar type to the reader. |
| `unbound_material_prim` | info | A Material is not used by any audited mesh or subset. | Check if the unused Material is intentional. |

## Naming

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `case_collision_names` | warning | Sibling names differ only by letter case. | Choose names that stay distinct in case-insensitive consumers. |
| `double_underscore` | warning | A prim name contains consecutive underscores. | Check for an unintended separator. |
| `duplicate_sibling_names` | error | Siblings have the same name. | Give each sibling a unique name. |
| `lowercase_token_in_name` | warning | A name contains a token with unexpected casing. | Check the source naming convention. |
| `non_ascii_identifier_chars` | warning | A prim name contains a character outside the ASCII identifier set. | Verify that downstream tools support the character. |
| `non_prefix_style` | warning | A name fails the configured prefix pattern. | Rename it or update the naming policy. |
| `policy_banned_token` | warning | A prim name contains a banned token. | Remove or replace the banned token. |
| `policy_name_pattern` | warning | A prim name fails the configured pattern. | Rename the prim to match the policy. |
| `policy_name_too_long` | warning | A prim name exceeds the configured maximum length. | Shorten the name. |
| `policy_preferred_term` | warning | A prim name contains a term with a preferred replacement. | Use the preferred term from the policy. |
| `policy_suffix_type` | warning | A suffix is used on a disallowed prim type. | Rename the prim or use a matching type. |
| `possible_foliage_typo` | warning | A name contains a possible misspelling of foliage. | Check the source name and spelling policy. |
| `possible_tunnel_typo` | warning | A name contains a possible misspelling of tunnel. | Check the source name and spelling policy. |
| `text_lowercase_sentence_start` | warning | A sentence may begin with a lowercase letter. | Check the capitalization of the text. |
| `text_possible_spelling` | warning | Display text may contain a misspelling. | Check spelling or add an allowed term. |
| `text_repeated_whitespace` | warning | Display text contains repeated whitespace. | Remove extra whitespace. |
| `text_repeated_word` | warning | Display text contains a repeated word. | Remove the unintended repetition. |
| `trailing_col_underscore` | warning | A collision-like suffix ends in an underscore. | Check the collision name against the intended convention. |
| `trailing_underscore` | warning | A name ends in an underscore. | Check whether an expected suffix is missing. |
| `truncated_collision_suffix` | warning | A child name may have a truncated collision suffix. | Verify the intended collision suffix. |

## Scene

| Code | Severity | Meaning and cause | Suggested fix |
|---|---|---|---|
| `geometry_always_invisible` | info | Geometry inherits default invisibility with no visible sample found. | Check authored visibility on the prim and its ancestors. |
| `instanceable_without_shared_content` | info | An instanceable prim does not compose a shared prototype. | Check composition arcs or remove the obsolete instanceable flag. |
| `layer_unit_disagreement` | warning | A participating layer authors different linear units. | Reconcile the layers' units and check referenced asset scale. |
| `model_extents_hint_missing` | info | A boundable model has no authored extents hint. | Author an extents hint where consumers need fast model bounds. |
| `prototype_transform_op_ignored` | warning | An authored PointInstancer prototype transform op is absent from xformOpOrder. | Add the intended op to the order or remove obsolete authored data. |
| `purpose_counterpart_missing` | info | A render representation has no proxy counterpart, or vice versa. | Review the intended render and proxy representation pair. |
| `purpose_overrides_ancestor` | info | A prim overrides its inherited imageable purpose. | Check whether a separate purpose under this parent is intended. |
