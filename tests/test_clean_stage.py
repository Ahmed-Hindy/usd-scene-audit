"""End-to-end findings for the clean composed-stage and unused material fixtures."""

from usd_scene_audit import geometry, names_hierarchy, scene


def test_clean_all_domains(stage_path) -> None:
    """A stage with valid geometry, naming, and material binding is clean."""
    path = stage_path("clean_all_domains.usda")
    geometry_report = geometry.analyze(path, geometry_engine="numpy")
    assert geometry_report["mesh_count"] == 1
    assert geometry_report["summary_counts"] == {}
    assert geometry_report["unaudited_mesh_count"] == 0

    names_report = names_hierarchy.analyze(path)
    assert names_report["name_oddity_counts"] == {}
    assert all(value == 0 for key, value in names_report["hierarchy"].items() if key.endswith("_count"))

    scene_report = scene.analyze(path)
    for report in (scene_report, names_report, geometry_report):
        assert report["findings"] == []
    assert scene_report["materials"]["mesh_with_computed_material"] == 1
    for report in (scene_report, names_report, geometry_report):
        assert report["findings"] == []
    assert scene_report["materials"]["mesh_without_mesh_or_subset_material"] == 0
    assert scene_report["materials"]["unbound_material_prim_count"] == 0
    assert scene_report["materials"]["materials_without_surface_output_count"] == 0
    assert scene_report["materials"]["direct_binding_targets_missing_count"] == 0
    assert scene_report["materials"]["direct_binding_targets_not_material_count"] == 0
    assert scene_report["assets"]["missing_authored_asset_count"] == 0
    assert scene_report["assets"]["unverifiable_asset_count"] == 0
    assert scene_report["naming"]["suspicious_count"] == 0
    assert scene_report["naming"]["case_collision_count"] == 0
    assert scene_report["naming"]["duplicate_sibling_count"] == 0


def test_unused_material_has_a_valid_surface(stage_path) -> None:
    """Count the unbound material without reporting a missing surface output."""
    materials = scene.analyze(stage_path("material_unbound.usda"))["materials"]
    assert materials["material_prim_count"] == 1
    assert materials["unbound_material_prim_count"] == 1
    assert materials["materials_without_surface_output_count"] == 0
