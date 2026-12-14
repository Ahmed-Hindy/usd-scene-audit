"""Canonical finding records and the check registry."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from usd_scene_audit.common import normalized_path


class Severity(str, Enum):
    """Levels used in reports, output formats, and CLI gates."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class Check:
    """Stable metadata for an audit check."""

    severity: Severity
    domain: str
    meaning: str
    remediation: str
    weight: int = 1


def check(severity: Severity, domain: str, meaning: str, remediation: str, weight: int = 1) -> Check:
    """Declare one check and its documented help."""
    return Check(severity, domain, meaning, remediation, weight)


E, W, INFO = Severity.ERROR, Severity.WARNING, Severity.INFO
REGISTRY = {
    "uv_unusual_interpolation": check(
        W,
        "geometry",
        "UVs use an unusual interpolation.",
        "Verify the UV mapping and use vertex or faceVarying as appropriate.",
    ),
    "uv_empty": check(
        W, "geometry", "An authored UV channel contains no values.", "Populate the UV channel or remove it."
    ),
    "normals_non_finite": check(
        E, "geometry", "Normals contain NaN or infinity.", "Recompute normals after repairing degenerate faces."
    ),
    "missing_points": check(E, "geometry", "The mesh has no points value.", "Author points at the audit time.", 1000),
    "missing_face_vertex_counts": check(
        E, "geometry", "Face counts are missing.", "Author one vertex count per face.", 1000
    ),
    "missing_face_vertex_indices": check(
        E, "geometry", "Face indices are missing.", "Author point indices per face.", 1000
    ),
    "points_wrong_type": check(
        E,
        "geometry",
        "Points have an incompatible USD type or shape.",
        "Re-export the points attribute as three-component positions.",
        1000,
    ),
    "face_vertex_counts_wrong_type": check(
        E,
        "geometry",
        "Face counts are not a one-dimensional integer array.",
        "Re-export faceVertexCounts as an int array.",
        1000,
    ),
    "face_vertex_indices_wrong_type": check(
        E,
        "geometry",
        "Face indices are not a one-dimensional integer array.",
        "Re-export faceVertexIndices as an int array.",
        1000,
    ),
    "face_vertex_count_index_length_mismatch": check(
        E,
        "geometry",
        "The face counts do not sum to the index array length.",
        "Rebuild or re-export the mesh topology.",
        800,
    ),
    "negative_face_vertex_indices": check(
        E,
        "geometry",
        "Faces refer to negative point indices.",
        "Replace invalid indices with valid zero-based point indices.",
        500,
    ),
    "out_of_range_face_vertex_indices": check(
        E,
        "geometry",
        "Faces refer to points outside the points array.",
        "Rebuild the faces against the current points array.",
        500,
    ),
    "non_finite_points": check(
        E,
        "geometry",
        "Positions contain NaN or infinity.",
        "Fix the source geometry or deformation causing invalid positions.",
        500,
    ),
    "empty_points": check(
        E, "geometry", "The authored points array is empty.", "Author points or remove the empty mesh.", 300
    ),
    "empty_or_negative_faces": check(
        E, "geometry", "Faces have zero or negative vertex counts.", "Remove invalid faces and rebuild topology.", 250
    ),
    "one_or_two_vertex_faces": check(
        E, "geometry", "Faces have too few vertices to form a polygon.", "Remove or repair collapsed polygons.", 100
    ),
    "faces_with_repeated_vertices": check(
        W,
        "geometry",
        "A polygon references the same point more than once.",
        "Repair duplicate corners in the affected faces.",
        50,
    ),
    "zero_area_triangles": check(
        W,
        "geometry",
        "A triangle has area at or below the configured tolerance.",
        "Repair collapsed or collinear triangles.",
        20,
    ),
    "primvar_length_mismatch": check(
        W,
        "geometry",
        "Primvar cardinality disagrees with interpolation.",
        "Match the value or index count to interpolation and topology.",
        100,
    ),
    "primvar_indices_wrong_type": check(
        E, "geometry", "Primvar indices use an incompatible type.", "Author indices as an int array.", 100
    ),
    "shader_primvar_invalid_name": check(
        E,
        "materials",
        "A shader requests an invalid primvar name.",
        "Choose a valid primvar identifier without the reserved indices suffix.",
    ),
    "primvar_element_size_mismatch": check(
        W,
        "geometry",
        "A primvar array cannot be divided into elementSize groups.",
        "Repair the array or its elementSize metadata.",
        100,
    ),
    "primvar_index_out_of_range": check(
        E,
        "geometry",
        "A primvar index refers outside its value table.",
        "Repair the indexed primvar against its grouped value table.",
        100,
    ),
    "normals_length_mismatch": check(
        W,
        "geometry",
        "Normal cardinality disagrees with interpolation.",
        "Recompute normals with the intended interpolation.",
        50,
    ),
    "normals_wrong_type": check(
        W, "geometry", "Normals have an incompatible type or shape.", "Author a three-component normal array.", 100
    ),
    "authored_extent_mismatch": check(
        W,
        "geometry",
        "The authored extent disagrees with point bounds.",
        "Recompute extent at the affected audit time.",
        10,
    ),
    "extent_wrong_type": check(
        W, "geometry", "Extent has an incompatible type or shape.", "Author two three-component bounds corners.", 10
    ),
    "negative_transform_determinant": check(
        W, "geometry", "The transform reverses handedness.", "Verify mirroring and normals in the target pipeline.", 5
    ),
    "near_zero_transform_determinant": check(
        E,
        "geometry",
        "The transform is effectively singular.",
        "Repair zero scale or another degenerate transform.",
        100,
    ),
    "huge_coordinate_points": check(
        W,
        "geometry",
        "Coordinates exceed the configured magnitude.",
        "Verify units, transforms, and intentional placement.",
    ),
    "non_prefix_style": check(
        W, "naming", "A name fails the configured prefix pattern.", "Rename it or update the naming policy."
    ),
    "trailing_underscore": check(
        W, "naming", "A name ends in an underscore.", "Check whether an expected suffix is missing."
    ),
    "trailing_col_underscore": check(
        W,
        "naming",
        "A collision-like suffix ends in an underscore.",
        "Check the collision name against the intended convention.",
    ),
    "truncated_collision_suffix": check(
        W, "naming", "A child name may have a truncated collision suffix.", "Verify the intended collision suffix."
    ),
    "possible_tunnel_typo": check(
        W, "naming", "A name contains a possible misspelling of tunnel.", "Check the source name and spelling policy."
    ),
    "possible_foliage_typo": check(
        W, "naming", "A name contains a possible misspelling of foliage.", "Check the source name and spelling policy."
    ),
    "lowercase_token_in_name": check(
        W, "naming", "A name contains a token with unexpected casing.", "Check the source naming convention."
    ),
    "non_ascii_identifier_chars": check(
        W,
        "naming",
        "A prim name contains a character outside the ASCII identifier set.",
        "Verify that downstream tools support the character.",
    ),
    "double_underscore": check(
        W, "naming", "A prim name contains consecutive underscores.", "Check for an unintended separator."
    ),
    "duplicate_sibling_names": check(E, "naming", "Siblings have the same name.", "Give each sibling a unique name."),
    "case_collision_names": check(
        W,
        "naming",
        "Sibling names differ only by letter case.",
        "Choose names that stay distinct in case-insensitive consumers.",
    ),
    "single_child_chain": check(
        INFO,
        "hierarchy",
        "A single child repeats the parent name or prefix.",
        "Review whether the grouping level is needed.",
    ),
    "leaf_scope": check(
        INFO, "hierarchy", "A Scope has no composed children.", "Check whether the empty scope is intentional."
    ),
    "empty_scope": check(
        INFO,
        "hierarchy",
        "A Scope has no children, references, or payload.",
        "Remove an unused scope or add its intended children.",
    ),
    "same_name_parent_child": check(
        W, "hierarchy", "The child repeats its parent's name.", "Review duplicate grouping or rename the child."
    ),
    "xform_mesh_same_name": check(
        W, "hierarchy", "A Mesh repeats its Xform parent's name.", "Use distinct transform and shape names if required."
    ),
    "mesh_with_mesh_child": check(
        W, "hierarchy", "A Mesh has a Mesh child.", "Review the intended grouping and transforms."
    ),
    "deep_collision_like_mesh": check(
        INFO,
        "hierarchy",
        "A collision-like Mesh appears deep in the hierarchy.",
        "Verify placement in the collision pipeline.",
    ),
    "direct_binding_targets_missing": check(
        E,
        "materials",
        "A material binding points at a missing prim or collection.",
        "Repair the binding target or compose the missing definition.",
    ),
    "direct_binding_targets_not_material": check(
        E, "materials", "A material binding target is not a Material.", "Bind to the intended UsdShade Material."
    ),
    "mesh_without_computed_material": check(
        INFO,
        "materials",
        "A mesh has no computed mesh-level material.",
        "Check whether material comes from subsets or should be bound on the mesh.",
    ),
    "geom_subset_without_computed_material": check(
        INFO,
        "materials",
        "A geometry subset has no computed material.",
        "Bind a material if this subset is intended for shading.",
    ),
    "mesh_without_mesh_or_subset_material": check(
        W,
        "materials",
        "No material is computed on the mesh or any subset.",
        "Bind a material if the mesh is intended to render shaded.",
    ),
    "materials_without_surface_output": check(
        W,
        "materials",
        "A material has no connected universal surface output.",
        "Review the renderer-specific outputs or connect a surface shader.",
    ),
    "unbound_material_prim": check(
        INFO,
        "materials",
        "A Material is not used by any audited mesh or subset.",
        "Check if the unused Material is intentional.",
    ),
    "missing_authored_asset": check(
        E,
        "assets",
        "The USD resolver could not find an authored asset.",
        "Make the asset available to the same resolver context or update the path.",
    ),
    "unverifiable_asset": check(
        INFO,
        "assets",
        "Existence depends on an unresolved pattern or resolver scheme.",
        "Check the intended resolver or inspect the authored asset family.",
    ),
    "crease_index_count_mismatch": check(
        E,
        "geometry",
        "Crease lengths disagree with their index array.",
        "Rebuild crease indices and lengths together.",
        800,
    ),
    "crease_length_too_short": check(
        E, "geometry", "A crease has fewer than two points.", "Remove or correct the crease.", 250
    ),
    "crease_sharpness_count_mismatch": check(
        E,
        "geometry",
        "Crease sharpness count disagrees with crease or segment count.",
        "Author one sharpness per crease or segment.",
        100,
    ),
    "crease_index_out_of_range": check(
        E, "geometry", "A crease index is outside the mesh point array.", "Repair crease indices.", 500
    ),
    "corner_sharpness_count_mismatch": check(
        E, "geometry", "Corner sharpness and corner index counts differ.", "Author one sharpness per corner.", 100
    ),
    "corner_index_out_of_range": check(
        E, "geometry", "A corner index is outside the mesh point array.", "Repair corner indices.", 500
    ),
    "hole_index_out_of_range": check(
        E, "geometry", "A hole index is outside the mesh face array.", "Repair the hole face indices.", 500
    ),
    "geom_subset_index_out_of_range": check(
        E, "geometry", "A subset index exceeds the available elements.", "Update indices for the mesh topology.", 500
    ),
    "geom_subset_indices_wrong_type": check(
        E, "geometry", "A subset's indices have the wrong type.", "Author the indices as an integer array.", 500
    ),
    "subdivision_attribute_wrong_type": check(
        E,
        "geometry",
        "A subdivision attribute has the wrong type.",
        "Re-export subdivision attributes with schema types.",
        500,
    ),
    "geom_subset_invalid_family": check(
        E,
        "geometry",
        "The geometry subset family violates its overlap or coverage rule.",
        "Repair subset members or their family type.",
        100,
    ),
    "invalid_subdivision_scheme": check(
        E,
        "geometry",
        "The subdivision scheme token is invalid.",
        "Author a supported UsdGeomMesh subdivision scheme.",
        100,
    ),
    "duplicate_hole_indices": check(
        W, "geometry", "The same face appears more than once in holeIndices.", "Keep each hole face once."
    ),
    "duplicate_geom_subset_indices": check(
        W, "geometry", "An element appears more than once within one subset.", "Remove duplicate indices."
    ),
    "subdivision_crease_data_ignored": check(
        W,
        "geometry",
        "Creases or corners are authored on a non-subdividing mesh.",
        "Review the subdivision scheme or remove unused creases and corners.",
    ),
    "policy_name_pattern": check(
        W, "naming", "A prim name fails the configured pattern.", "Rename the prim to match the policy."
    ),
    "policy_name_too_long": check(
        W, "naming", "A prim name exceeds the configured maximum length.", "Shorten the name."
    ),
    "policy_banned_token": check(
        W, "naming", "A prim name contains a banned token.", "Remove or replace the banned token."
    ),
    "policy_preferred_term": check(
        W,
        "naming",
        "A prim name contains a term with a preferred replacement.",
        "Use the preferred term from the policy.",
    ),
    "policy_suffix_type": check(
        W, "naming", "A suffix is used on a disallowed prim type.", "Rename the prim or use a matching type."
    ),
    "text_repeated_whitespace": check(
        W, "naming", "Display text contains repeated whitespace.", "Remove extra whitespace."
    ),
    "text_repeated_word": check(
        W, "naming", "Display text contains a repeated word.", "Remove the unintended repetition."
    ),
    "text_lowercase_sentence_start": check(
        W, "naming", "A sentence may begin with a lowercase letter.", "Check the capitalization of the text."
    ),
    "text_possible_spelling": check(
        W, "naming", "Display text may contain a misspelling.", "Check spelling or add an allowed term."
    ),
    "udim_tile_coverage_gap": check(
        INFO,
        "assets",
        "A numeric gap exists between observed UDIM tiles.",
        "Review whether the sparse tile layout is intentional.",
    ),
    "animated_non_finite_points": check(
        E, "geometry", "Sampled points contain NaN or infinity.", "Repair the deformation at the recorded time.", 500
    ),
    "animated_point_count_change": check(
        E, "geometry", "The point count changes over time.", "Check the topology and point data across samples.", 250
    ),
    "animated_topology_change": check(
        W,
        "geometry",
        "Face topology changes across sampled times.",
        "Review whether varying topology is intentional.",
        100,
    ),
    "animated_large_point_displacement": check(
        W,
        "geometry",
        "Point displacement exceeds the configured ratio.",
        "Check the deformation, transforms, and units.",
        50,
    ),
    "animated_points_outside_static_extent": check(
        W, "geometry", "Sampled geometry exceeds a static extent.", "Author an extent that covers deformation.", 10
    ),
    "geometry_samples_outside_stage_range": check(
        W,
        "geometry",
        "Geometry samples lie outside the authored stage range.",
        "Check the stage range against the authored samples.",
    ),
    "shader_primvar_not_authored": check(
        W,
        "materials",
        "A bound shader reads an unauthored primvar.",
        "Author the primvar, inherit it, or change the shader input.",
    ),
    "shader_primvar_type_mismatch": check(
        W,
        "materials",
        "A bound shader reads a primvar of an incompatible type.",
        "Match the primvar type to the reader.",
    ),
    "material_unused_texture_coordinates": check(
        INFO,
        "materials",
        "The material does not consume an authored texture coordinate primvar.",
        "Review the shader network or remove unused coordinates.",
    ),
    "unloaded_payload": check(
        W, "audit", "A payload is unloaded and its contents were skipped.", "Load payloads for complete coverage."
    ),
    "missing_geometry_array": check(
        E, "geometry", "An expected geometry array has no value.", "Author the named array at the audit time.", 1000
    ),
    "geometry_array_wrong_type": check(
        E,
        "geometry",
        "A geometry array has an incompatible USD type or shape.",
        "Re-export the attribute with the schema's array type.",
        1000,
    ),
    "geometry_array_length_mismatch": check(
        E,
        "geometry",
        "A per-element array length disagrees with the positions or target count.",
        "Rebuild the affected arrays together.",
        100,
    ),
    "prototype_index_out_of_range": check(
        E,
        "geometry",
        "An instance selects an index outside the prototype relationship.",
        "Repair protoIndices against the prototype target order.",
        500,
    ),
    "invalid_instance_orientations": check(
        E,
        "geometry",
        "Instance orientations contain invalid quaternion values.",
        "Use finite valid instance quaternions.",
        100,
    ),
    "invalid_instance_scales": check(
        E, "geometry", "Instance scales contain invalid values.", "Repair invalid scales before export.", 100
    ),
    "curve_point_count_mismatch": check(
        E,
        "geometry",
        "Curve vertex counts disagree with the points array.",
        "Re-export curve counts and points together.",
        800,
    ),
    "invalid_curve_vertex_count": check(
        E,
        "geometry",
        "A curve has an invalid vertex count.",
        "Repair the curve layout or remove collapsed curves.",
        250,
    ),
    "invalid_basis_curve_layout": check(
        E,
        "geometry",
        "The basis curve type, wrap, or control-point layout is incompatible.",
        "Match control points to the chosen basis and wrap.",
        250,
    ),
    "invalid_nurbs_curve_order": check(
        E,
        "geometry",
        "A NURBS curve has an incompatible order.",
        "Set an order valid for the control-point count.",
        250,
    ),
    "invalid_widths_interpolation": check(
        E,
        "geometry",
        "Widths use an unsupported interpolation.",
        "Author widths with supported geometry interpolation.",
        100,
    ),
    "invisible_instance_id_out_of_range": check(
        W,
        "geometry",
        "An invisible ID does not map to an instance.",
        "Update invisibleIds to match the current instance IDs.",
        1,
    ),
    "layer_unit_disagreement": check(
        W,
        "scene",
        "A participating layer authors different linear units.",
        "Reconcile the layers' units and check referenced asset scale.",
    ),
    "nested_component_model": check(
        W,
        "hierarchy",
        "A component model contains another model.",
        "Place participating models under a valid group or assembly.",
    ),
    "invalid_model_hierarchy": check(
        W,
        "hierarchy",
        "Authored kind does not compose into a valid model hierarchy.",
        "Give parent models valid grouping kinds.",
    ),
    "prototype_transform_op_ignored": check(
        W,
        "scene",
        "An authored PointInstancer prototype transform op is absent from xformOpOrder.",
        "Add the intended op to the order or remove obsolete authored data.",
    ),
    "asset_model_kind_missing": check(
        INFO,
        "hierarchy",
        "An asset-model root has no authored kind.",
        "Author the intended model kind if required by downstream tools.",
    ),
    "model_group_without_child_models": check(
        INFO,
        "hierarchy",
        "A group model contains no child models.",
        "Review the group kind or add the intended child models.",
    ),
    "model_extents_hint_missing": check(
        INFO,
        "scene",
        "A boundable model has no authored extents hint.",
        "Author an extents hint where consumers need fast model bounds.",
    ),
    "purpose_counterpart_missing": check(
        INFO,
        "scene",
        "A render representation has no proxy counterpart, or vice versa.",
        "Review the intended render and proxy representation pair.",
    ),
    "purpose_overrides_ancestor": check(
        INFO,
        "scene",
        "A prim overrides its inherited imageable purpose.",
        "Check whether a separate purpose under this parent is intended.",
    ),
    "geometry_always_invisible": check(
        INFO,
        "scene",
        "Geometry inherits default invisibility with no visible sample found.",
        "Check authored visibility on the prim and its ancestors.",
    ),
    "instanceable_without_shared_content": check(
        INFO,
        "scene",
        "An instanceable prim does not compose a shared prototype.",
        "Check composition arcs or remove the obsolete instanceable flag.",
    ),
    "check_failed": check(
        E,
        "audit",
        "An audit check could not complete.",
        "Inspect the recorded exception and repair the data or runtime.",
    ),
    "usd_composition_error": check(
        E,
        "audit",
        "OpenUSD could not compose part of the stage.",
        "Repair the referenced asset, target prim, or composition arc.",
    ),
    "usd_diagnostic_warning": check(
        W,
        "audit",
        "OpenUSD reported a warning during the audit.",
        "Inspect the message and the affected prim or layer.",
    ),
    "usd_diagnostic_error": check(
        E, "audit", "OpenUSD reported an error during the audit.", "Inspect the message and the affected prim or layer."
    ),
    "usd_validation_unavailable": check(
        INFO,
        "audit",
        "OpenUSD has no Python ValidationContext in this runtime.",
        "Use a newer OpenUSD runtime to include built-in validators.",
    ),
    "usd_diagnostic_status": check(
        INFO, "audit", "OpenUSD emitted a status message during the audit.", "Review the message for context."
    ),
}

ISSUE_WEIGHTS = {code: entry.weight for code, entry in REGISTRY.items() if entry.domain == "geometry"}
SERIOUS_ISSUE_NAMES = frozenset(
    code for code, entry in REGISTRY.items() if entry.domain == "geometry" and entry.severity is Severity.ERROR
)


@dataclass(frozen=True)
class Finding:
    """A complete finding for one check and subject, with optional occurrence count."""

    code: str
    domain: str
    severity: Severity
    prim_path: str | None
    normalized_path: str | None
    message: str
    identity: str | None = None
    count: int = 1
    data: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        code: str,
        domain: str,
        prim_path: str | None = None,
        *,
        message: str | None = None,
        identity: str | None = None,
        count: int = 1,
        data: dict[str, Any] | None = None,
    ) -> Finding:
        """Create a finding using the registry's severity and default message."""
        entry = REGISTRY.get(code)
        if entry is None:
            if not code.startswith("naming_policy:"):
                raise KeyError(code)
            entry = Check(Severity.WARNING, "naming", "A custom naming rule matched.", "Apply the naming policy.")
        return cls(
            code,
            domain,
            entry.severity,
            prim_path,
            normalized_path(prim_path) if prim_path else None,
            message or entry.meaning,
            identity,
            count,
            data or {},
        )

    def as_report(self) -> dict[str, Any]:
        """Return the JSON representation."""
        return asdict(self)
