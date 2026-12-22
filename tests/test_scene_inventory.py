"""Scene inventory regressions for renderer outputs, textures and composition."""

from pathlib import Path

from pxr import Sdf, Usd, UsdGeom, UsdShade

from usd_scene_audit import scene


def test_scene_audit_recognizes_materialx_surface_output(tmp_path: Path) -> None:
    """Renderer-specific MaterialX outputs should count as material outputs."""
    stage_path = tmp_path / "materialx.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    material = UsdShade.Material.Define(stage, "/Material")
    shader = UsdShade.Shader.Define(stage, "/Material/standard_surface")
    shader.CreateIdAttr("ND_standard_surface_surfaceshader")
    shader.CreateOutput("surface", Sdf.ValueTypeNames.Token)
    material.CreateSurfaceOutput("mtlx").ConnectToSource(shader.ConnectableAPI(), "surface")
    stage.GetRootLayer().Save()

    report = scene.analyze(stage_path)

    assert report["materials"]["material_with_any_surface_output"] == 1
    assert report["materials"]["material_with_mtlx_surface_output"] == 1
    assert report["materials"]["material_without_any_surface_output"] == 0
    assert report["materials"]["surface_output_context_counts"] == {"mtlx": 1}


def test_scene_audit_reports_texture_udim_gaps(tmp_path: Path) -> None:
    """Sparse UDIMs expose coverage gaps without declaring missing tiles."""
    texture_dir = tmp_path / "textures"
    texture_dir.mkdir()
    (texture_dir / "albedo.1001.png").write_bytes(b"")
    (texture_dir / "albedo.1003.png").write_bytes(b"")
    stage_path = tmp_path / "textures.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    shader = UsdShade.Shader.Define(stage, "/Shader")
    shader.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("textures/albedo.<UDIM>.png"))
    stage.GetRootLayer().Save()

    report = scene.analyze(stage_path)

    assert report["assets"]["authored_texture_count"] == 1
    assert report["assets"]["unique_texture_count"] == 1
    assert report["assets"]["missing_texture_count"] == 0
    assert report["assets"]["udim_set_count"] == 1
    assert report["assets"]["missing_udim_tile_count"] == 0
    assert report["assets"]["udim_tile_coverage_gap_count"] == 1
    assert report["assets"]["udim_tile_coverage_gaps"][0].endswith("albedo.<UDIM>.png (tile 1002)")


def test_scene_audit_reports_composition_metadata(tmp_path: Path) -> None:
    """Composition metadata should distinguish authored stage settings from defaults."""
    stage_path = tmp_path / "composition.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    root = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 0.01)
    variant_set = root.GetPrim().GetVariantSets().AddVariantSet("lod")
    variant_set.AddVariant("high")
    variant_set.SetVariantSelection("high")
    stage.GetRootLayer().Save()

    report = scene.analyze(stage_path)

    assert report["composition"] == {
        "default_prim_missing": False,
        "has_authored_meters_per_unit": True,
        "has_authored_up_axis": True,
        "root_sublayer_count": 0,
        "authored_payload_prim_count": 0,
        "variant_set_count": 1,
        "variant_selection_count": 1,
        "invalid_variant_selection_count": 0,
        "invalid_variant_selections": [],
    }


def test_unconnected_and_unauthored_surfaces_are_distinct(tmp_path: Path) -> None:
    stage_path = tmp_path / "draft.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    UsdShade.Material.Define(stage, "/Empty")
    material = UsdShade.Material.Define(stage, "/Draft")
    material.CreateSurfaceOutput().GetAttr().SetDocumentation("Draft")
    material.CreateSurfaceOutput("studio:render")
    stage.GetRootLayer().Save()

    materials = scene.analyze(stage_path)["materials"]
    assert materials["materials_without_surface_output_count"] == 2
    assert materials["material_with_any_surface_output"] == 1
    assert materials["materials_without_any_surface_output"] == ["/Empty"]
    assert materials["surface_output_context_counts"] == {"studio:render": 1, "universal": 1}
    assert sorted(materials["surface_outputs_without_source"]) == ["/Draft (studio:render)", "/Draft (universal)"]


def test_invalid_selection_count_is_not_capped_by_example_limit(tmp_path: Path) -> None:
    stage_path = tmp_path / "variants.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    for index in range(scene.MAX_EXAMPLES + 1):
        prim = UsdGeom.Xform.Define(stage, f"/Asset{index}").GetPrim()
        variants = prim.GetVariantSets().AddVariantSet("lod")
        variants.AddVariant("low")
        variants.SetVariantSelection("unavailable")
    stage.GetRootLayer().Save()

    composition = scene.analyze(stage_path)["composition"]
    assert composition["invalid_variant_selection_count"] == scene.MAX_EXAMPLES + 1
    assert len(composition["invalid_variant_selections"]) == scene.MAX_EXAMPLES
