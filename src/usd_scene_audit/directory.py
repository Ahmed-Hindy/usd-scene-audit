"""Discover published USD stages and summarize their scene audits."""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

USD_STAGE_EXTENSIONS = (".usd", ".usda", ".usdc", ".usdz")


def discover_stages(directory: Path) -> tuple[list[Path], str, list[Path]]:
    """Prefer one matching publish per asset directory, falling back to all USD files."""
    if not directory.is_dir():
        raise ValueError(f"Not a directory: {directory}")

    candidates = sorted(
        (path for path in directory.rglob("*") if path.suffix.lower() in USD_STAGE_EXTENSIONS and path.is_file()),
        key=lambda path: (str(path).casefold(), str(path)),
    )
    publishes: dict[Path, list[Path]] = defaultdict(list)
    for path in candidates:
        if path.stem.casefold() == path.parent.name.casefold():
            publishes[path.parent].append(path)
    if not publishes:
        return candidates, "all_usd_files", []

    selected = []
    skipped = []
    for group in publishes.values():
        group.sort(key=lambda path: USD_STAGE_EXTENSIONS.index(path.suffix.lower()))
        selected.append(group[0])
        skipped.extend(group[1:])
    return selected, "parent_name_entry_points", skipped


def _summary(reports: list[dict]) -> dict:
    """Sum exact counts across stages, deduplicating shared texture identifiers."""
    materials = (
        "material_prim_count",
        "shader_prim_count",
        "mesh_count",
        "geom_subset_count",
        "mesh_with_computed_material",
        "mesh_without_computed_material",
        "geom_subset_with_computed_material",
        "geom_subset_without_computed_material",
        "mesh_without_mesh_or_subset_material",
        "bound_materials_used_by_mesh_count",
        "materials_without_surface_output_count",
        "material_with_any_surface_output",
        "material_without_any_surface_output",
        "material_with_mtlx_surface_output",
        "unbound_material_prim_count",
        "direct_binding_relation_count",
        "direct_binding_targets_missing_count",
        "direct_binding_targets_not_material_count",
    )
    contexts: Counter[str] = Counter()
    extensions: Counter[str] = Counter()
    textures: set[str] = set()
    for report in reports:
        contexts.update(report["materials"]["surface_output_context_counts"])
        extensions.update(report["assets"]["texture_extensions"])
        textures.update(report["assets"]["texture_paths"])

    def total(section: str, key: str) -> int:
        return sum(report[section][key] for report in reports)

    return {
        "layers": sum(report["layer_count"] for report in reports),
        "prototypes": sum(report["prototype_count"] for report in reports),
        "missing_authored_assets": total("assets", "missing_authored_asset_count"),
        "authored_textures": total("assets", "authored_texture_count"),
        "unique_textures": len(textures),
        "missing_textures": total("assets", "missing_texture_count"),
        "udim_sets": total("assets", "udim_set_count"),
        "missing_udim_tiles": total("assets", "missing_udim_tile_count"),
        "udim_tile_coverage_gaps": total("assets", "udim_tile_coverage_gap_count"),
        "texture_extensions": dict(sorted(extensions.items())),
        "naming_suspicious": total("naming", "suspicious_count"),
        "duplicate_sibling_names": total("naming", "duplicate_sibling_count"),
        "case_collision_names": total("naming", "case_collision_count"),
        "composition": {
            "stages_without_default_prim": total("composition", "default_prim_missing"),
            "stages_with_authored_meters_per_unit": total("composition", "has_authored_meters_per_unit"),
            "stages_with_authored_up_axis": total("composition", "has_authored_up_axis"),
            "root_sublayers": total("composition", "root_sublayer_count"),
            "authored_payload_prims": total("composition", "authored_payload_prim_count"),
            "variant_sets": total("composition", "variant_set_count"),
            "variant_selections": total("composition", "variant_selection_count"),
            "invalid_variant_selections": total("composition", "invalid_variant_selection_count"),
        },
        "materials": {
            **{key: total("materials", key) for key in materials},
            "surface_output_context_counts": dict(sorted(contexts.items())),
        },
    }


def analyze_directory(
    directory: Path,
    prefix_style_pattern: str | None = None,
    *,
    analyze_stage: Callable[[Path], dict] | None = None,
) -> dict:
    """Audit published stages independently, retaining failures and full per-stage reports."""
    from . import scene

    started = time.perf_counter()
    stages, strategy, skipped = discover_stages(directory)
    if not stages:
        raise ValueError(f"No USD stages found in directory: {directory}")

    reports = []
    failures = []
    for path in stages:
        try:
            report = (
                analyze_stage(path)
                if analyze_stage is not None
                else scene.analyze(path, prefix_style_pattern=prefix_style_pattern)
            )
        except Exception as exc:
            failures.append({"stage": str(path), "error": str(exc)})
        else:
            reports.append(report)

    return {
        "directory": str(directory),
        "discovery": {
            "strategy": strategy,
            "stage_count": len(stages),
            "extensions": list(USD_STAGE_EXTENSIONS),
            "skipped_duplicate_entry_points": [str(path) for path in skipped],
        },
        "stage_count": len(stages),
        "audited_stage_count": len(reports),
        "failed_stage_count": len(failures),
        "failures": failures,
        "summary": _summary(reports),
        "reports": reports,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
    }
