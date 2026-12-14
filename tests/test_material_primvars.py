"""Scene material requirements and authored mesh primvars."""

import pytest
from pxr import Sdf, Usd, UsdGeom, UsdShade

from usd_scene_audit import scene


@pytest.mark.parametrize("purpose", [UsdShade.Tokens.allPurpose, UsdShade.Tokens.preview, UsdShade.Tokens.full])
def test_bound_reader_reports_missing_primvar_even_on_draft_material(tmp_path, purpose) -> None:
    """A binding can expose an invalid reader before the network has terminals."""
    path = tmp_path / "draft.usda"
    stage = Usd.Stage.CreateNew(str(path))
    mesh = UsdGeom.Mesh.Define(stage, "/Mesh")
    material = UsdShade.Material.Define(stage, "/Material")
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material, materialPurpose=purpose)
    reader = UsdShade.Shader.Define(stage, "/Material/Reader")
    reader.CreateIdAttr("UsdPrimvarReader_float2")
    reader.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
    stage.GetRootLayer().Save()

    report = scene.analyze(path)
    assert report["materials"]["mesh_with_computed_material"] == 1
    assert report["materials"]["unbound_material_prim_count"] == 0
    assert (
        not {"mesh_without_computed_material", "mesh_without_mesh_or_subset_material", "unbound_material_prim"}
        & report["finding_summary"]["by_code"].keys()
    )
    assert report["materials"]["primvar_findings"] == [
        {
            "code": "shader_primvar_not_authored",
            "prim_path": "/Mesh",
            "material_path": "/Material",
            "shader_path": "/Material/Reader",
            "primvar": "st",
        }
    ]

    reader.GetInput("varname").Set("indices")
    stage.GetRootLayer().Save()
    invalid = scene.analyze(path)
    assert invalid["finding_summary"]["by_code"]["shader_primvar_invalid_name"] == 1
    assert invalid["materials"]["primvar_findings"][0]["primvar"] == "indices"


def test_reader_follows_node_graph_and_material_input_to_inherited_primvar(tmp_path) -> None:
    """Interface inputs, subset bindings, and inherited values compose together."""
    path = tmp_path / "connected.usda"
    stage = Usd.Stage.CreateNew(str(path))
    world = UsdGeom.Xform.Define(stage, "/World")
    inherited = UsdGeom.PrimvarsAPI(world.GetPrim()).CreatePrimvar("uv", Sdf.ValueTypeNames.TexCoord2f)
    inherited.Set((0.0, 0.0))
    mesh = UsdGeom.Mesh.Define(stage, "/World/Mesh")
    subset = UsdGeom.Subset.Define(stage, "/World/Mesh/Subset")
    material = UsdShade.Material.Define(stage, "/Material")
    UsdShade.MaterialBindingAPI.Apply(subset.GetPrim()).Bind(material)
    interface = material.CreateInput("uvName", Sdf.ValueTypeNames.String)
    interface.Set("uv")
    graph = UsdShade.NodeGraph.Define(stage, "/Material/Graph")
    graph_input = graph.CreateInput("uvName", Sdf.ValueTypeNames.String)
    assert graph_input.ConnectToSource(interface)
    reader = UsdShade.Shader.Define(stage, "/Material/Graph/Reader")
    reader.CreateIdAttr("UsdPrimvarReader_float2")
    assert reader.CreateInput("varname", Sdf.ValueTypeNames.String).ConnectToSource(graph_input)
    graph_output = graph.CreateOutput("uv", Sdf.ValueTypeNames.Float2)
    assert graph_output.ConnectToSource(reader.CreateOutput("result", Sdf.ValueTypeNames.Float2))
    surface = UsdShade.Shader.Define(stage, "/Material/Preview")
    surface.CreateIdAttr("UsdPreviewSurface")
    assert surface.CreateInput("coordinates", Sdf.ValueTypeNames.Float2).ConnectToSource(graph_output)
    assert material.CreateSurfaceOutput().ConnectToSource(surface.CreateOutput("surface", Sdf.ValueTypeNames.Token))
    unused = UsdShade.Shader.Define(stage, "/Material/Unused")
    unused.CreateIdAttr("UsdPrimvarReader_float2")
    unused.CreateInput("varname", Sdf.ValueTypeNames.String).Set("unused")
    stage.GetRootLayer().Save()

    assert scene.analyze(path)["materials"]["primvar_findings"] == []

    UsdGeom.PrimvarsAPI(mesh.GetPrim()).CreatePrimvar("uv", Sdf.ValueTypeNames.Float3Array).Set([(0.0, 0.0, 0.0)])
    stage.GetRootLayer().Save()
    findings = scene.analyze(path)["materials"]["primvar_findings"]
    assert [(f["code"], f["primvar"], f["expected_type"], f["actual_type"]) for f in findings] == [
        ("shader_primvar_type_mismatch", "uv", "float2", "float3[]"),
    ]


def test_texture_st_fallback_does_not_read_a_mesh_primvar(tmp_path) -> None:
    """The preview texture's default coordinates are constant, not the st primvar."""
    path = tmp_path / "constant_uv.usda"
    stage = Usd.Stage.CreateNew(str(path))
    mesh = UsdGeom.Mesh.Define(stage, "/Mesh")
    material = UsdShade.Material.Define(stage, "/Material")
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material)
    texture = UsdShade.Shader.Define(stage, "/Material/Texture")
    texture.CreateIdAttr("UsdUVTexture")
    surface = UsdShade.Shader.Define(stage, "/Material/Preview")
    surface.CreateIdAttr("UsdPreviewSurface")
    assert surface.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).ConnectToSource(
        texture.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)
    )
    assert material.CreateSurfaceOutput().ConnectToSource(surface.CreateOutput("surface", Sdf.ValueTypeNames.Token))
    stage.GetRootLayer().Save()

    assert scene.analyze(path)["materials"]["primvar_findings"] == []

    uv = UsdGeom.PrimvarsAPI(mesh.GetPrim()).CreatePrimvar("st", Sdf.ValueTypeNames.TexCoord2fArray)
    uv.Set([(0.0, 0.0)])
    stage.GetRootLayer().Save()
    assert [f["code"] for f in scene.analyze(path)["materials"]["primvar_findings"]] == [
        "material_unused_texture_coordinates",
    ]
