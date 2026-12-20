"""Audit a composed OpenUSD stage for naming and material assignment issues."""

from __future__ import annotations

import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pxr import Ar, Sdf, Usd, UsdGeom, UsdShade

from usd_scene_audit.common import (
    BASE_CONTAINER_NAMES,
    CheckErrorLog,
    PrototypePaths,
    add_example,
    prims_with_prototypes,
)
from usd_scene_audit.directory import analyze_directory as analyze_directory
from usd_scene_audit.directory import discover_stages as discover_stages
from usd_scene_audit.findings import Finding
from usd_scene_audit.reporting import AuditRun, record_check_failures, relative_asset, stage_audit
from usd_scene_audit.scene_structure import analyze_structure

MAX_EXAMPLES = 40  # Keep the scene report's smaller per-category example lists.

# A URI scheme must be detected before anchoring, because anchoring a path
# collapses the "//" in "scheme://host" into "scheme:/host". The scheme requires
# two or more characters so a Windows drive letter ("C://tex/a.exr") is not
# mistaken for a URI.
ASSET_URI_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]+://")

# Asset paths that stand in for a family of files rather than one file. Their
# existence cannot be decided by resolving the authored string.
UDIM_TOKEN_PATTERN = re.compile(r"<UDIM>|%0?4d", re.IGNORECASE)
TEXTURE_EXTENSIONS = {".bmp", ".dds", ".exr", ".hdr", ".jpeg", ".jpg", ".png", ".tga", ".tif", ".tiff", ".tx"}

# Frame-sequence tokens. Both alternatives are bounded deliberately:
#   - "$F" needs a non-alphanumeric follower, so the Houdini-style "$F4" matches
#     while variable names such as "$FX", "$FONTS", and "$FOOTAGE" do not.
#   - a "####" run must sit between "." or "_" delimiters, so "beauty.####.exr"
#     matches while directory names such as "v###" or "notes##draft" do not.
SEQUENCE_TOKEN_PATTERN = re.compile(
    r"<f\d*>|<n\d*>|<frame>|\$F\d*(?![A-Za-z0-9])|[._]#{2,}(?=[._])",
    re.IGNORECASE,
)

# Tiles tried when probing whether a UDIM texture set exists at all. Probing can
# only ever upgrade an asset to "resolved"; a failed probe never reports missing,
# because tile numbering is asset-specific.
UDIM_PROBE_TILES = ("1001", "1002")

# The scene audit accepts plural payload and variant containers used in asset
# packaging. The names audit keeps its narrower naming-policy preset.
COMMON_CONTAINER_NAMES = BASE_CONTAINER_NAMES | {"payloads", "variants"}

PRIMVAR_READER_TYPES = {
    "float": Sdf.ValueTypeNames.Float,
    "float2": Sdf.ValueTypeNames.Float2,
    "float3": Sdf.ValueTypeNames.Float3,
    "float4": Sdf.ValueTypeNames.Float4,
    "int": Sdf.ValueTypeNames.Int,
    "string": Sdf.ValueTypeNames.String,
    "normal": Sdf.ValueTypeNames.Normal3f,
    "point": Sdf.ValueTypeNames.Point3f,
    "vector": Sdf.ValueTypeNames.Vector3f,
    "matrix": Sdf.ValueTypeNames.Matrix4d,
}


def direct_material_targets(prim: Usd.Prim) -> list[str]:
    """Return authored material binding targets directly on this prim."""
    targets: list[str] = []
    for rel in prim.GetRelationships():
        name = rel.GetName()
        if name == "material:binding" or name.startswith("material:binding:"):
            for target in rel.GetTargets():
                targets.append(str(target))
    return targets


def computed_material_bindings(stage: Usd.Stage, prim_paths: list[str]) -> dict[str, set[str]]:
    """Collect material paths across all supported binding purposes once."""
    bindings = {path: set() for path in prim_paths}
    prims = [stage.GetPrimAtPath(path) for path in prim_paths]
    for purpose in (UsdShade.Tokens.allPurpose, UsdShade.Tokens.preview, UsdShade.Tokens.full):
        materials, _ = UsdShade.MaterialBindingAPI.ComputeBoundMaterials(prims, purpose)
        for path, material in zip(prim_paths, materials):
            if material:
                bindings[path].add(str(material.GetPath()))
    return bindings


# Sdf.ListOp fields whose items a layer actually adds. deletedItems removes
# items and orderedItems only reorders items added elsewhere, so an asset named
# there is not authored by this layer: counting it reported a reference the
# layer explicitly deletes as a missing asset.
LIST_OP_FIELDS = (
    "explicitItems",
    "addedItems",
    "prependedItems",
    "appendedItems",
)


def collect_asset_paths(value, assets: set[str]) -> None:
    """Add every authored asset path found in an Sdf field value to ``assets``."""
    if hasattr(value, "assetPath"):
        # Sdf.Reference and Sdf.Payload. Their primPath is an Sdf.Path, which
        # holds no asset path, so it is not walked.
        if value.assetPath:
            assets.add(value.assetPath)
        return
    if isinstance(value, Sdf.AssetPath):
        # Only the authored path. resolvedPath is derived from it, so adding
        # both counted a single reference twice.
        if value.path:
            assets.add(value.path)
        return
    for list_attr in LIST_OP_FIELDS:
        if hasattr(value, list_attr):
            collect_asset_paths(getattr(value, list_attr), assets)
    if isinstance(value, dict):
        for key, item in value.items():
            collect_asset_paths(key, assets)
            collect_asset_paths(item, assets)
    elif isinstance(value, (list, tuple, set, Sdf.AssetPathArray)):
        # Sdf.AssetPathArray is an asset[] value, as a default or a time sample.
        # It is a Vt array, not a Python sequence type, so it needs naming here.
        for item in value:
            collect_asset_paths(item, assets)


def collect_spec_asset_paths(layer: Sdf.Layer, spec, assets: set[str], error_log: CheckErrorLog | None) -> None:
    """Walk one spec's fields, then its child prims, properties, and variants.

    Every variant is walked, selected or not: this collects what the layer
    authors, and an unselected variant is authored content a consumer can
    select at any time.
    """
    for field_name in spec.ListInfoKeys():
        try:
            collect_asset_paths(spec.GetInfo(field_name), assets)
        except Exception as error:  # noqa: BLE001 - recorded below; see CheckErrorLog
            # An unreadable field could hide an asset reference, which is the
            # very thing this walk exists to find. Skipping is acceptable;
            # skipping silently is not.
            if error_log is not None:
                error_log.record("authored_asset_paths", f"{layer.identifier}:{spec.path}.{field_name}", error)
    for child_spec in getattr(spec, "nameChildren", ()):
        collect_spec_asset_paths(layer, child_spec, assets, error_log)
    for prop_spec in getattr(spec, "properties", ()):
        collect_spec_asset_paths(layer, prop_spec, assets, error_log)
    for variant_set in getattr(spec, "variantSets", {}).values():
        for variant in variant_set.variants.values():
            collect_spec_asset_paths(layer, variant.primSpec, assets, error_log)


def authored_asset_paths(layer: Sdf.Layer, error_log: CheckErrorLog | None = None) -> set[str]:
    """Collect authored asset paths from a layer by walking Sdf fields."""
    assets: set[str] = set()
    for root in layer.rootPrims:
        collect_spec_asset_paths(layer, root, assets, error_log)
    return assets


def has_variable_tokens(asset_path: str) -> bool:
    """Return true when an asset path names a family of files, not one file."""
    return bool(UDIM_TOKEN_PATTERN.search(asset_path) or SEQUENCE_TOKEN_PATTERN.search(asset_path))


def asset_identifier(layer: Sdf.Layer, asset_path: str) -> str:
    """Anchor an authored asset path against the layer that authored it.

    Uses ``Sdf.ComputeAssetPathRelativeToLayer``, which is the only accessor that
    preserves a layer's *package* context. Anchoring against ``layer.realPath``
    silently discards it: for a layer loaded out of a ``.usdz``, ``realPath`` is
    the path of the package file, so a layer-relative asset anchors to a sibling
    of the archive instead of into it.

        packaged layer realPath    : /show/packed.usdz
        realPath anchoring         : /show/tex/color.png              (wrong)
        ComputeAssetPathRelativeToLayer: /show/packed.usdz[tex/color.png]  (right)

    An explicitly relative path such as ``./tex/color.exr`` anchors to the layer
    directory whether or not the file exists, which is what lets a missing asset
    be reported with its expected location.

    A *bare* relative path such as ``tex/color.exr`` is a USD search path. USD
    resolves it against the resolver's search path rather than the layer, so it
    is returned unanchored when it does not resolve -- it has no single expected
    location, and which directory it resolves from can depend on the process
    working directory. That is USD's semantics, not a choice made here.
    """
    if ASSET_URI_PATTERN.match(asset_path):
        return asset_path
    if layer.anonymous:
        return asset_path
    return Sdf.ComputeAssetPathRelativeToLayer(layer, asset_path)


def local_udim_numbers(pattern_path: Path) -> set[int]:
    """Read tile numbers from regular files matching the exact filename pattern."""
    name_parts = UDIM_TOKEN_PATTERN.split(os.path.normcase(pattern_path.name))
    if len(name_parts) == 1:
        return set()
    # Capture the token position, since unrelated parts of the name may contain
    # numbers too. A repeated token must name the same tile.
    filename_pattern = re.compile(
        re.escape(name_parts[0]) + r"(?P<tile>[0-9]{4})" + r"(?P=tile)".join(re.escape(part) for part in name_parts[1:])
    )
    numbers = set()
    try:
        for candidate in pattern_path.parent.iterdir():
            match = filename_pattern.fullmatch(os.path.normcase(candidate.name))
            if match and int(match["tile"]) >= 1001 and candidate.is_file():
                numbers.add(int(match["tile"]))
    except OSError:
        # A resolver may still find files outside this directory or filesystem.
        pass
    return numbers


def resolve_udim_numbers(layer: Sdf.Layer, asset_path: str, identifier: str) -> set[int]:
    """Find numeric UDIM tiles using local discovery and Ar resolution."""
    resolver = Ar.GetResolver()
    candidates = {int(tile) for tile in UDIM_PROBE_TILES}
    if not ASSET_URI_PATTERN.match(identifier) and not Ar.IsPackageRelativePath(identifier):
        paths = [Path(identifier)]
        if not paths[0].is_absolute() and not asset_path.startswith(("./", "../", ".\\", "..\\")):
            # A bare path can name a sibling of its authoring layer or a file
            # on the resolver search path. Confirm every candidate through Ar.
            paths.append(Path(asset_identifier(layer, f"./{asset_path}")))
            for context in resolver.GetCurrentContext().Get():
                if isinstance(context, Ar.DefaultResolverContext):
                    paths.extend(Path(directory) / identifier for directory in context.GetSearchPath())
        for path in paths:
            candidates.update(local_udim_numbers(path))

    numbers = set()
    for tile in sorted(candidates):
        probe = UDIM_TOKEN_PATTERN.sub(str(tile), asset_path)
        resolved = str(resolver.Resolve(asset_identifier(layer, probe)))
        if resolved and (
            ASSET_URI_PATTERN.match(resolved) or Ar.IsPackageRelativePath(resolved) or not Path(resolved).is_dir()
        ):
            numbers.add(tile)
    return numbers


def classify_asset(layer: Sdf.Layer, asset_path: str) -> tuple[str, str, set[int]]:
    """Classify an authored asset path as resolved, missing, or unverifiable.

    Resolution goes through ``Ar`` rather than ``os.path``, so package-relative
    paths into ``.usdz`` archives and paths served by a custom resolver are
    judged correctly. Also return the numbers of any resolved UDIM tiles.
    """
    resolver = Ar.GetResolver()
    identifier = asset_identifier(layer, asset_path)

    if UDIM_TOKEN_PATTERN.search(asset_path):
        tiles = resolve_udim_numbers(layer, asset_path, identifier)
        return ("resolved" if tiles else "unverifiable"), identifier, tiles

    if has_variable_tokens(asset_path):
        return "unverifiable", identifier, set()

    if resolver.Resolve(identifier):
        return "resolved", identifier, set()

    if ASSET_URI_PATTERN.match(asset_path):
        # No registered resolver claimed this scheme, so existence cannot be
        # decided locally. Calling it missing would be a guess, and a stage that
        # legitimately references cloud assets would report false findings on any
        # machine without the matching resolver plugin installed.
        return "unverifiable", identifier, set()

    return "missing", identifier, set()


def classify_authored_asset(layer: Sdf.Layer, asset_path: str) -> tuple[str, str]:
    """Return the classification and resolver identifier of an authored asset."""
    status, identifier, _tiles = classify_asset(layer, asset_path)
    return status, identifier


def is_expected_prefix_name(name: str, prefix_style_re: re.Pattern[str]) -> bool:
    """Check a loose vendor/package prefix naming convention."""
    if name in COMMON_CONTAINER_NAMES:
        return True
    if name == "__class__" or name.startswith("__Prototype_"):
        return True
    return bool(prefix_style_re.fullmatch(name))


@dataclass
class PrimInventory:
    """Prims the later passes need, collected in one traversal, in traversal order.

    Paths here are real prim paths, used for lookups; reports show them through
    ``shown`` (see PrototypePaths).
    """

    shown: Callable[[str], str]
    type_counts: Counter[str] = field(default_factory=Counter)
    child_names_by_parent: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    # A list, not a set: materials_without_surface_output is reported in this
    # order, and set order changes with the per-process string hash seed.
    material_paths: list[str] = field(default_factory=list)
    mesh_paths: list[str] = field(default_factory=list)
    geom_subset_paths: list[str] = field(default_factory=list)
    subsets_by_parent_mesh: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))


def new_report(stage_path: Path, stage: Usd.Stage, used_layers: list[Sdf.Layer], prefix_style_pattern) -> dict:
    """Return the report skeleton, with every count at zero and every list empty."""
    root_layer = stage.GetRootLayer()
    default_prim = stage.GetDefaultPrim()
    return {
        "stage": str(stage_path),
        "root_layer": root_layer.identifier,
        "default_prim": str(default_prim.GetPath()) if default_prim else None,
        "meters_per_unit": UsdGeom.GetStageMetersPerUnit(stage),
        "up_axis": UsdGeom.GetStageUpAxis(stage),
        "layer_count": len(used_layers),
        "composition": {
            "default_prim_missing": not bool(default_prim),
            "has_authored_meters_per_unit": root_layer.pseudoRoot.HasInfo("metersPerUnit"),
            "has_authored_up_axis": root_layer.pseudoRoot.HasInfo("upAxis"),
            "root_sublayer_count": len(root_layer.subLayerPaths),
            "authored_payload_prim_count": 0,
            "variant_set_count": 0,
            "variant_selection_count": 0,
            "invalid_variant_selection_count": 0,
            "invalid_variant_selections": [],
        },
        "prims": {},
        "prototype_count": 0,
        "naming_policy": {
            "prefix_style": {
                "enabled": bool(prefix_style_pattern),
                "pattern": prefix_style_pattern,
            },
        },
        "naming": {
            "suspicious_count": 0,
            "non_prefix_style_count": 0,
            "duplicate_sibling_count": 0,
            "duplicate_sibling_names": [],
            "case_collision_count": 0,
            "case_collision_names": [],
            "examples": defaultdict(list),
        },
        "materials": {
            "material_prim_count": 0,
            "shader_prim_count": 0,
            "mesh_count": 0,
            "geom_subset_count": 0,
            "mesh_with_computed_material": 0,
            "mesh_without_computed_material": 0,
            "geom_subset_with_computed_material": 0,
            "geom_subset_without_computed_material": 0,
            "mesh_without_mesh_or_subset_material": 0,
            "bound_materials_used_by_mesh_count": 0,
            "unbound_material_prim_count": 0,
            "direct_binding_relation_count": 0,
            "direct_binding_targets_missing_count": 0,
            "direct_binding_targets_missing": [],
            "direct_binding_targets_not_material_count": 0,
            "direct_binding_targets_not_material": [],
            "mesh_without_material_examples": [],
            "mesh_without_mesh_or_subset_material_examples": [],
            "geom_subset_without_material_examples": [],
            "materials_without_surface_output": [],
            "materials_without_surface_output_count": 0,
            "material_with_any_surface_output": 0,
            "material_without_any_surface_output": 0,
            "materials_without_any_surface_output": [],
            "material_with_mtlx_surface_output": 0,
            "surface_output_context_counts": {},
            "surface_outputs_without_source": [],
            "primvar_findings": [],
        },
        "assets": {
            "authored_asset_count": 0,
            "resolved_asset_count": 0,
            "missing_authored_asset_count": 0,
            "missing_authored_assets": [],
            "unverifiable_asset_count": 0,
            "unverifiable_assets": [],
            "authored_texture_count": 0,
            "unique_texture_count": 0,
            "missing_texture_count": 0,
            "missing_textures": [],
            "unverifiable_texture_count": 0,
            "unverifiable_textures": [],
            "udim_set_count": 0,
            # Sparse UDIMs are valid. A coverage gap alone never proves a tile is missing.
            "missing_udim_tile_count": 0,
            "udim_tile_coverage_gap_count": 0,
            "udim_tile_coverage_gaps": [],
            "texture_extensions": {},
            "texture_paths": [],
        },
        "check_errors": {"count": 0, "examples": []},
        "elapsed_seconds": None,
    }


def check_prim_name(
    name: str,
    shown_path: str,
    naming: dict,
    prefix_style_re: re.Pattern[str] | None,
    findings: list[Finding],
) -> None:
    """Record suspicious characters and prefix-policy violations in one prim name."""
    if name == "__class__" or name.startswith("__Prototype_"):
        return
    # No separate whitespace check: SdfPath rejects prim names containing
    # whitespace on authoring and on read (.usda and .usdc), so a composed
    # stage cannot hold one -- and the identifier-char check below would
    # flag it regardless. tests/test_scene_audit.py pins that assumption.
    if re.search(r"[^A-Za-z0-9_]", name):
        naming["suspicious_count"] += 1
        add_example(naming["examples"]["non_ascii_identifier_chars"], shown_path, MAX_EXAMPLES)
        findings.append(Finding.create("non_ascii_identifier_chars", "scene", shown_path))
    if "__" in name:
        naming["suspicious_count"] += 1
        add_example(naming["examples"]["double_underscore"], shown_path, MAX_EXAMPLES)
        findings.append(Finding.create("double_underscore", "scene", shown_path))
    if prefix_style_re and not is_expected_prefix_name(name, prefix_style_re):
        naming["non_prefix_style_count"] += 1
        add_example(naming["examples"]["non_prefix_style"], shown_path, MAX_EXAMPLES)
        findings.append(Finding.create("non_prefix_style", "scene", shown_path))


def check_direct_bindings(
    stage: Usd.Stage,
    prim: Usd.Prim,
    shown: Callable[[str], str],
    materials: dict,
    findings: list[Finding],
) -> None:
    """Record direct material-binding targets that are missing or are not a Material."""
    targets = direct_material_targets(prim)
    materials["direct_binding_relation_count"] += len(targets)
    source = shown(str(prim.GetPath()))
    for target in targets:
        if Sdf.Path(target).IsPropertyPath():
            # material:binding:collection:* names a collection first and the
            # material second. A collection target is not a material, so it is
            # only a finding when the collection does not exist.
            if not Usd.CollectionAPI.GetCollection(stage, Sdf.Path(target)):
                materials["direct_binding_targets_missing_count"] += 1
                findings.append(
                    Finding.create(
                        "direct_binding_targets_missing",
                        "scene",
                        source,
                        identity=shown(target),
                        data={"target": shown(target), "collection": True},
                    )
                )
                add_example(
                    materials["direct_binding_targets_missing"],
                    f"{source} -> {shown(target)} (collection)",
                    MAX_EXAMPLES,
                )
            continue
        target_prim = stage.GetPrimAtPath(target)
        if not target_prim:
            materials["direct_binding_targets_missing_count"] += 1
            findings.append(
                Finding.create(
                    "direct_binding_targets_missing",
                    "scene",
                    source,
                    identity=shown(target),
                    data={"target": shown(target)},
                )
            )
            add_example(materials["direct_binding_targets_missing"], f"{source} -> {shown(target)}", MAX_EXAMPLES)
        elif not target_prim.IsA(UsdShade.Material):
            materials["direct_binding_targets_not_material_count"] += 1
            findings.append(
                Finding.create(
                    "direct_binding_targets_not_material",
                    "scene",
                    source,
                    identity=shown(target),
                    data={"target": shown(target), "type": target_prim.GetTypeName()},
                )
            )
            add_example(
                materials["direct_binding_targets_not_material"],
                f"{source} -> {shown(target)} ({target_prim.GetTypeName() or '<untyped>'})",
                MAX_EXAMPLES,
            )


def enclosing_mesh(prim: Usd.Prim) -> Usd.Prim | None:
    """Return the nearest Mesh ancestor of a prim, or None."""
    parent = prim.GetParent()
    while parent and parent.IsValid() and not parent.IsA(UsdGeom.Mesh):
        parent = parent.GetParent()
    return parent if parent and parent.IsValid() and parent.IsA(UsdGeom.Mesh) else None


def inventory_prim(prim: Usd.Prim, path: str, inventory: PrimInventory, materials: dict) -> None:
    """Record a prim's type and file it under the categories later passes need."""
    inventory.type_counts[prim.GetTypeName() or "<untyped>"] += 1
    parent_path = str(prim.GetParent().GetPath()) if prim.GetParent() else "/"
    inventory.child_names_by_parent[parent_path].append(prim.GetName())
    if prim.IsA(UsdShade.Material):
        inventory.material_paths.append(path)
    if prim.IsA(UsdShade.Shader):
        materials["shader_prim_count"] += 1
    if prim.IsA(UsdGeom.Mesh):
        inventory.mesh_paths.append(path)
    if prim.IsA(UsdGeom.Subset):
        inventory.geom_subset_paths.append(path)
        mesh = enclosing_mesh(prim)
        if mesh:
            inventory.subsets_by_parent_mesh[str(mesh.GetPath())].append(path)


def inventory_composition(prim: Usd.Prim, shown_path: str, composition: dict) -> None:
    """Count payloads and variant selections during the shared prim traversal."""
    if prim.HasAuthoredPayloads():
        composition["authored_payload_prim_count"] += 1
    variants = prim.GetVariantSets()
    for name in variants.GetNames():
        composition["variant_set_count"] += 1
        variant = variants.GetVariantSet(name)
        selection = variant.GetVariantSelection()
        if not selection:
            continue
        composition["variant_selection_count"] += 1
        if selection not in variant.GetVariantNames():
            composition["invalid_variant_selection_count"] += 1
            add_example(composition["invalid_variant_selections"], f"{shown_path}: {name}={selection}", MAX_EXAMPLES)


def scan_prims(
    stage: Usd.Stage,
    prims: list[Usd.Prim],
    report: dict,
    prefix_style_re: re.Pattern[str] | None,
    findings: list[Finding],
) -> PrimInventory:
    """Run the per-prim checks and collect the inventory the later passes need."""
    # Prototypes are walked in a stable order and reported under stable names;
    # lookups keep using the real prim paths. See PrototypePaths.
    inventory = PrimInventory(shown=PrototypePaths(stage).stable)
    for prim in prims:
        path = str(prim.GetPath())
        check_prim_name(prim.GetName(), inventory.shown(path), report["naming"], prefix_style_re, findings)
        inventory_prim(prim, path, inventory, report["materials"])
        inventory_composition(prim, inventory.shown(path), report["composition"])
        check_direct_bindings(stage, prim, inventory.shown, report["materials"], findings)
    return inventory


def check_sibling_names(inventory: PrimInventory, naming: dict, findings: list[Finding]) -> None:
    """Record duplicate and case-colliding sibling names.

    Counts are one per colliding group, matching usd-names-hierarchy-audit.
    """
    for parent, names in inventory.child_names_by_parent.items():
        shown_parent = inventory.shown(parent)
        for name, count in Counter(names).items():
            if count > 1:
                naming["duplicate_sibling_count"] += 1
                findings.append(
                    Finding.create(
                        "duplicate_sibling_names",
                        "scene",
                        shown_parent,
                        identity=name,
                        data={"name": name, "siblings": count},
                    )
                )
                add_example(naming["duplicate_sibling_names"], f"{shown_parent}/{name} x{count}", MAX_EXAMPLES)
        by_lower: dict[str, set[str]] = defaultdict(set)
        for name in names:
            by_lower[name.lower()].add(name)
        for key, originals in by_lower.items():
            if len(originals) > 1:
                naming["case_collision_count"] += 1
                findings.append(
                    Finding.create(
                        "case_collision_names",
                        "scene",
                        shown_parent,
                        identity=key,
                        data={"names": sorted(originals)},
                    )
                )
                add_example(
                    naming["case_collision_names"], f"{shown_parent}: {', '.join(sorted(originals))}", MAX_EXAMPLES
                )


def material_shader_network(material: UsdShade.Material) -> tuple[list[UsdShade.Shader], bool]:
    """Find shaders feeding material terminals, or candidate shaders in a draft material."""
    terminals = [
        source.GetPrim() for output in material.GetOutputs() for source in output.GetValueProducingAttributes(True)
    ]
    if not terminals:
        # A draft material can already be bound before its outputs are connected.
        # Check its readers, but absence of readers is inconclusive for such a graph.
        return [UsdShade.Shader(prim) for prim in Usd.PrimRange(material.GetPrim()) if prim.IsA(UsdShade.Shader)], False

    shaders: dict[Sdf.Path, UsdShade.Shader] = {}
    while terminals:
        prim = terminals.pop()
        if prim.GetPath() in shaders or not prim.IsA(UsdShade.Shader):
            continue
        shader = UsdShade.Shader(prim)
        shaders[prim.GetPath()] = shader
        terminals.extend(
            source.GetPrim()
            for shader_input in shader.GetInputs()
            for source in shader_input.GetValueProducingAttributes(True)
        )
    return [shaders[path] for path in sorted(shaders)], True


def primvar_reader_names(shader: UsdShade.Shader) -> set[str]:
    """Resolve names supplied by a reader's inputs, including material interfaces."""
    varname = shader.GetInput("varname")
    names = set()
    if varname:
        for source in varname.GetValueProducingAttributes():
            if not UsdShade.Input.IsInput(source) or source.GetTypeName() not in (
                Sdf.ValueTypeNames.String,
                Sdf.ValueTypeNames.Token,
            ):
                continue
            values = [source.Get(), *(source.Get(time) for time in source.GetTimeSamples())]
            names.update(value for value in values if isinstance(value, str) and value)
    return names


def material_primvar_requirements(
    material: UsdShade.Material,
) -> tuple[list[tuple[str, str, Sdf.ValueTypeName | None]], bool]:
    """Return shader reader requirements and whether a connected preview graph has no readers."""
    shaders, has_terminal = material_shader_network(material)
    shader_ids = set()
    requirements = []
    for shader in shaders:
        shader_id = shader.GetIdAttr().Get() or ""
        shader_ids.add(shader_id)
        if shader_id.startswith("UsdPrimvarReader_"):
            expected_type = PRIMVAR_READER_TYPES.get(shader_id.removeprefix("UsdPrimvarReader_"))
            requirements.extend(
                (str(shader.GetPath()), name, expected_type) for name in sorted(primvar_reader_names(shader))
            )

    # An unconnected UsdUVTexture.inputs:st uses constant (0, 0) and never
    # implies a read of primvars:st. Other shader systems can read UVs without
    # a UsdPrimvarReader, so absence is only known for a core preview graph.
    no_readers = (
        has_terminal
        and "UsdPreviewSurface" in shader_ids
        and shader_ids
        <= {
            "UsdPreviewSurface",
            "UsdUVTexture",
            "UsdTransform2d",
        }
    )
    return requirements, no_readers


def check_material_primvars(
    stage: Usd.Stage,
    inventory: PrimInventory,
    bound_materials: dict[str, set[str]],
) -> list[dict]:
    """Compare bound material readers with values available on their mesh."""
    findings = []
    networks: dict[str, tuple[list[tuple[str, str, Sdf.ValueTypeName | None]], bool]] = {}
    shown = inventory.shown
    for mesh_path in inventory.mesh_paths:
        material_paths = bound_materials[mesh_path].union(
            *(bound_materials[path] for path in inventory.subsets_by_parent_mesh.get(mesh_path, []))
        )
        if not material_paths:
            continue
        api = UsdGeom.PrimvarsAPI(stage.GetPrimAtPath(mesh_path))
        for material_path in sorted(material_paths):
            if material_path not in networks:
                material = UsdShade.Material(stage.GetPrimAtPath(material_path))
                networks[material_path] = material_primvar_requirements(material)
            requirements, no_readers = networks[material_path]
            for shader_path, name, expected_type in requirements:
                finding = {
                    "prim_path": shown(mesh_path),
                    "material_path": shown(material_path),
                    "shader_path": shown(shader_path),
                    "primvar": name,
                }
                full_name = name if name.startswith("primvars:") else f"primvars:{name}"
                if not Sdf.Path.IsValidNamespacedIdentifier(full_name) or not UsdGeom.Primvar.IsValidPrimvarName(
                    full_name
                ):
                    findings.append({"code": "shader_primvar_invalid_name", **finding})
                    continue
                primvar = api.FindPrimvarWithInheritance(name)
                if not primvar or not primvar.HasValue():
                    findings.append({"code": "shader_primvar_not_authored", **finding})
                elif expected_type and primvar.GetTypeName().scalarType.type != expected_type.type:
                    findings.append(
                        {
                            "code": "shader_primvar_type_mismatch",
                            **finding,
                            "expected_type": str(expected_type),
                            "actual_type": str(primvar.GetTypeName()),
                        }
                    )

            if no_readers:
                for primvar in api.GetAuthoredPrimvars():
                    type_name = primvar.GetTypeName()
                    name = primvar.GetPrimvarName()
                    is_uv = type_name.role == "TextureCoordinate" or (
                        name == "st" and type_name.scalarType == Sdf.ValueTypeNames.Float2
                    )
                    if is_uv and primvar.HasValue():
                        findings.append(
                            {
                                "code": "material_unused_texture_coordinates",
                                "prim_path": shown(mesh_path),
                                "material_path": shown(material_path),
                                "primvar": name,
                            }
                        )
    return findings


def material_surface_outputs(material: UsdShade.Material) -> list[tuple[str, UsdShade.Output]]:
    """Enumerate authored outputs, excluding the schema's unauthored universal surface."""
    outputs = []
    for output in material.GetOutputs():
        parts = output.GetFullName().split(":")[1:]
        if parts[-1] == "surface":
            outputs.append((":".join(parts[:-1]) or "universal", output))
    return outputs


def check_material_bindings(
    stage: Usd.Stage, inventory: PrimInventory, materials: dict, findings: list[Finding]
) -> None:
    """Record meshes and subsets without a computed material, and unused or incomplete materials."""
    shown = inventory.shown
    bindings = computed_material_bindings(stage, inventory.mesh_paths + inventory.geom_subset_paths)
    computed_materials = {material for paths in bindings.values() for material in paths}
    mesh_has_material = {path for path in inventory.mesh_paths if bindings[path]}
    subset_has_material = {path for path in inventory.geom_subset_paths if bindings[path]}

    materials["mesh_with_computed_material"] = len(mesh_has_material)
    materials["mesh_without_computed_material"] = len(inventory.mesh_paths) - len(mesh_has_material)
    for mesh_path in inventory.mesh_paths:
        if not bindings[mesh_path]:
            add_example(materials["mesh_without_material_examples"], shown(mesh_path), MAX_EXAMPLES)
            findings.append(Finding.create("mesh_without_computed_material", "scene", shown(mesh_path)))

    materials["geom_subset_with_computed_material"] = len(subset_has_material)
    materials["geom_subset_without_computed_material"] = len(inventory.geom_subset_paths) - len(subset_has_material)
    for subset_path in inventory.geom_subset_paths:
        if not bindings[subset_path]:
            add_example(materials["geom_subset_without_material_examples"], shown(subset_path), MAX_EXAMPLES)
            findings.append(Finding.create("geom_subset_without_computed_material", "scene", shown(subset_path)))

    for mesh_path in inventory.mesh_paths:
        subsets = inventory.subsets_by_parent_mesh.get(mesh_path, [])
        if mesh_path in mesh_has_material or any(subset in subset_has_material for subset in subsets):
            continue
        materials["mesh_without_mesh_or_subset_material"] += 1
        add_example(materials["mesh_without_mesh_or_subset_material_examples"], shown(mesh_path), MAX_EXAMPLES)
        findings.append(Finding.create("mesh_without_mesh_or_subset_material", "scene", shown(mesh_path)))

    contexts: Counter[str] = Counter()
    for material_path in inventory.material_paths:
        material = UsdShade.Material(stage.GetPrimAtPath(material_path))
        outputs = material_surface_outputs(material)
        if outputs:
            materials["material_with_any_surface_output"] += 1
        else:
            materials["material_without_any_surface_output"] += 1
            add_example(materials["materials_without_any_surface_output"], shown(material_path), MAX_EXAMPLES)
        for context, output in outputs:
            contexts[context] += 1
            if context == "mtlx":
                materials["material_with_mtlx_surface_output"] += 1
            if not output.HasConnectedSource():
                add_example(
                    materials["surface_outputs_without_source"], f"{shown(material_path)} ({context})", MAX_EXAMPLES
                )

        # Keep the existing universal output check independent of renderer-specific outputs.
        surface = material.GetSurfaceOutput()
        if not surface or not surface.HasConnectedSource():
            materials["materials_without_surface_output_count"] += 1
            add_example(materials["materials_without_surface_output"], shown(material_path), MAX_EXAMPLES)
            findings.append(Finding.create("materials_without_surface_output", "scene", shown(material_path)))

    materials["surface_output_context_counts"] = dict(sorted(contexts.items()))
    materials["material_prim_count"] = len(inventory.material_paths)
    materials["mesh_count"] = len(inventory.mesh_paths)
    materials["geom_subset_count"] = len(inventory.geom_subset_paths)
    materials["bound_materials_used_by_mesh_count"] = len(computed_materials)
    unbound = [path for path in inventory.material_paths if path not in computed_materials]
    materials["unbound_material_prim_count"] = len(unbound)
    findings.extend(Finding.create("unbound_material_prim", "scene", shown(path)) for path in unbound)
    materials["primvar_findings"] = check_material_primvars(stage, inventory, bindings)
    findings.extend(
        Finding.create(
            row["code"],
            "scene",
            row["prim_path"],
            identity="|".join(str(row.get(key, "")) for key in ("material_path", "shader_path", "primvar")),
            data=row,
        )
        for row in materials["primvar_findings"]
    )


def check_assets(
    used_layers: list[Sdf.Layer],
    assets_report: dict,
    error_log: CheckErrorLog,
    findings: list[Finding],
    stage_path: Path,
) -> None:
    """Classify every authored asset path in the used layers as resolved, missing, or unverifiable."""
    missing_assets: dict[str, set[str]] = defaultdict(set)
    unverifiable_assets: dict[str, set[str]] = defaultdict(set)
    textures: dict[str, str] = {}
    udim_sets: dict[str, set[int]] = defaultdict(set)
    for layer in used_layers:
        for asset in authored_asset_paths(layer, error_log):
            status, identifier, tiles = classify_asset(layer, asset)
            assets_report["authored_asset_count"] += 1
            texture_path = Ar.SplitPackageRelativePathInner(asset)[1] if Ar.IsPackageRelativePath(asset) else asset
            extension = Path(texture_path).suffix.lower()
            if extension in TEXTURE_EXTENSIONS:
                assets_report["authored_texture_count"] += 1
                textures[identifier] = extension
                if UDIM_TOKEN_PATTERN.search(asset):
                    udim_sets[identifier].update(tiles)
            if status == "resolved":
                assets_report["resolved_asset_count"] += 1
            elif status == "missing":
                missing_assets[identifier].add(layer.identifier)
            else:
                unverifiable_assets[identifier].add(layer.identifier)

    for key, code, found in (
        ("missing_authored_assets", "missing_authored_asset", missing_assets),
        ("unverifiable_assets", "unverifiable_asset", unverifiable_assets),
    ):
        for asset, layers in sorted(found.items()):
            add_example(assets_report[key], f"{asset} (authored from {len(layers)} layer(s))", limit=120)
            findings.append(
                Finding.create(
                    code,
                    "scene",
                    identity=relative_asset(asset, stage_path),
                    data={"asset": asset, "layers": sorted(layers)},
                )
            )
    assets_report["missing_authored_asset_count"] = len(missing_assets)
    assets_report["unverifiable_asset_count"] = len(unverifiable_assets)
    for key, found in (("missing", missing_assets), ("unverifiable", unverifiable_assets)):
        matches = sorted(textures.keys() & found.keys())
        assets_report[f"{key}_texture_count"] = len(matches)
        assets_report[f"{key}_textures"] = matches[:120]
    assets_report["unique_texture_count"] = len(textures)
    assets_report["texture_paths"] = sorted(textures)
    assets_report["texture_extensions"] = dict(sorted(Counter(textures.values()).items()))
    assets_report["udim_set_count"] = len(udim_sets)
    for identifier, tiles in sorted(udim_sets.items()):
        if not tiles:
            continue
        gaps = sorted(set(range(min(tiles), max(tiles) + 1)) - tiles)
        assets_report["udim_tile_coverage_gap_count"] += len(gaps)
        if gaps:
            findings.append(
                Finding.create(
                    "udim_tile_coverage_gap",
                    "scene",
                    identity=relative_asset(identifier, stage_path),
                    count=len(gaps),
                    data={"asset": identifier, "tiles": gaps},
                )
            )
        for tile in gaps:
            add_example(assets_report["udim_tile_coverage_gaps"], f"{identifier} (tile {tile})", limit=120)


def sorted_used_layers(stage: Usd.Stage) -> list[Sdf.Layer]:
    """Return the stage's used layers in a run-independent order.

    GetUsedLayers() order follows memory addresses, so it changes between runs.
    Sorting keeps the order of recorded check_errors, which is capped, identical
    across runs. Anonymous identifiers embed an address, so those layers sort
    after file-backed ones and by their display name.
    """
    return sorted(
        stage.GetUsedLayers(),
        key=lambda layer: (layer.anonymous, layer.GetDisplayName() if layer.anonymous else layer.identifier),
    )


@stage_audit
def analyze(stage_path: Path, prefix_style_pattern: str | None = None, *, _run: AuditRun) -> dict:
    """Audit naming, material bindings, and authored asset references on a composed stage."""
    start = time.perf_counter()
    error_log = CheckErrorLog()
    prefix_style_re = re.compile(prefix_style_pattern) if prefix_style_pattern else None
    stage = _run.stage
    findings: list[Finding] = []

    used_layers = sorted_used_layers(stage)
    report = new_report(stage_path, stage, used_layers, prefix_style_pattern)

    prims, report["prototype_count"] = _run.inventory or (
        prims_with_prototypes(stage, include_inactive=True) if _run.include_inactive else prims_with_prototypes(stage)
    )
    inventory = scan_prims(stage, prims, report, prefix_style_re, findings)
    check_sibling_names(inventory, report["naming"], findings)
    check_material_bindings(stage, inventory, report["materials"], findings)
    report["structure_findings"] = analyze_structure(
        stage, prims, used_layers, inventory.shown, error_log, include_inactive=_run.include_inactive
    )
    findings.extend(
        Finding.create(
            row["code"],
            "scene",
            row["prim_path"],
            data=row,
            identity=relative_asset(row["layer"], stage_path) if "layer" in row else None,
        )
        for row in report["structure_findings"]
    )
    with Ar.ResolverContextBinder(stage.GetPathResolverContext()):
        check_assets(used_layers, report["assets"], error_log, findings, stage_path)

    report["prims"] = {
        "total": sum(inventory.type_counts.values()),
        "by_type": dict(inventory.type_counts.most_common()),
    }
    report["check_errors"] = error_log.as_report()
    findings.extend(record_check_failures(error_log.failures))
    report["_findings"] = [finding.as_report() for finding in findings]
    report["elapsed_seconds"] = round(time.perf_counter() - start, 3)
    # Convert defaultdicts for JSON stability.
    report["naming"]["examples"] = dict(report["naming"]["examples"])
    return report


def main() -> int:
    """Run the legacy scene audit command."""
    from usd_scene_audit.cli import legacy_main

    return legacy_main("scene")


if __name__ == "__main__":
    raise SystemExit(main())
