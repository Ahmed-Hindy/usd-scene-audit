"""Regression stages for the scene structure audit."""

import pytest
from pxr import Kind, Sdf, Usd, UsdGeom

from usd_scene_audit import scene


def test_cross_layer_units_identify_both_layers_and_values(tmp_path) -> None:
    """A reference and a sublayer with authored centimeter units disagree with the stage."""
    for name in ("sub", "asset"):
        layer_stage = Usd.Stage.CreateNew(str(tmp_path / f"{name}.usda"))
        UsdGeom.SetStageMetersPerUnit(layer_stage, 0.01)
        model = UsdGeom.Xform.Define(layer_stage, f"/{name}").GetPrim()
        layer_stage.SetDefaultPrim(model)
        layer_stage.GetRootLayer().Save()

    path = tmp_path / "scene.usda"
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    stage.GetRootLayer().subLayerPaths.append("./sub.usda")
    stage.DefinePrim("/Referenced", "Xform").GetReferences().AddReference("./asset.usda")
    stage.GetRootLayer().Save()

    findings = scene.analyze(path)["structure_findings"]
    units = [f for f in findings if f["code"] == "layer_unit_disagreement"]
    assert len(units) == 2
    assert {f["layer"].rsplit("/", 1)[-1] for f in units} == {"asset.usda", "sub.usda"}
    assert all(f["reference_layer"].endswith("/scene.usda") for f in units)
    assert all(f["reference_meters_per_unit"] == 1.0 and f["meters_per_unit"] == 0.01 for f in units)


def test_model_hierarchy_kinds_and_missing_extents_hint(tmp_path) -> None:
    """Only components and groups form a valid contiguous model hierarchy."""
    path = tmp_path / "model_kinds.usda"
    stage = Usd.Stage.CreateNew(str(path))
    component = UsdGeom.Xform.Define(stage, "/Component").GetPrim()
    Usd.ModelAPI(component).SetKind(Kind.Tokens.component)
    child = UsdGeom.Xform.Define(stage, "/Component/Child").GetPrim()
    Usd.ModelAPI(child).SetKind(Kind.Tokens.component)
    group = UsdGeom.Xform.Define(stage, "/EmptyAssembly").GetPrim()
    Usd.ModelAPI(group).SetKind(Kind.Tokens.assembly)
    abstract = UsdGeom.Xform.Define(stage, "/InvalidModel").GetPrim()
    Usd.ModelAPI(abstract).SetKind(Kind.Tokens.model)
    unpublished = UsdGeom.Xform.Define(stage, "/AssetWithoutKind").GetPrim()
    Usd.ModelAPI(unpublished).SetAssetName("asset")
    UsdGeom.ModelAPI(component).SetExtentsHint([(-1.0, -1.0, -1.0), (1.0, 1.0, 1.0)])
    stage.GetRootLayer().Save()

    outcomes = {(f["code"], f["prim_path"]) for f in scene.analyze(path)["structure_findings"]}
    assert outcomes == {
        ("nested_component_model", "/Component/Child"),
        ("model_group_without_child_models", "/EmptyAssembly"),
        ("invalid_model_hierarchy", "/InvalidModel"),
        ("asset_model_kind_missing", "/AssetWithoutKind"),
        ("model_extents_hint_missing", "/EmptyAssembly"),
    }


@pytest.mark.parametrize("purpose,counterpart", [("render", "proxy"), ("proxy", "render")])
def test_purpose_counterpart_and_visibility(tmp_path, purpose, counterpart) -> None:
    """Purpose inheritance and sampled visibility contribute to diagnostics."""
    path = tmp_path / "purpose.usda"
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/Asset")
    Usd.ModelAPI(root.GetPrim()).SetKind(Kind.Tokens.component)
    root.GetPurposeAttr().Set(purpose)
    root.GetVisibilityAttr().Set(UsdGeom.Tokens.invisible)
    hidden = UsdGeom.Mesh.Define(stage, "/Asset/Hidden")
    hidden.GetVisibilityAttr().Set(UsdGeom.Tokens.inherited, 1.0)
    hidden.GetVisibilityAttr().Set(UsdGeom.Tokens.invisible, 2.0)
    override = UsdGeom.Mesh.Define(stage, "/Asset/Override")
    override.GetPurposeAttr().Set(UsdGeom.Tokens.guide)

    animated = UsdGeom.Mesh.Define(stage, "/Animated")
    animated.GetVisibilityAttr().Set(UsdGeom.Tokens.invisible, 1.0)
    animated.GetVisibilityAttr().Set(UsdGeom.Tokens.inherited, 2.0)
    stage.GetRootLayer().Save()

    outcomes = {(f["code"], f["prim_path"]): f for f in scene.analyze(path)["structure_findings"]}
    assert outcomes[("purpose_counterpart_missing", "/Asset")]["missing_purpose"] == counterpart
    assert outcomes[("purpose_overrides_ancestor", "/Asset/Override")]["ancestor_path"] == "/Asset"
    assert ("geometry_always_invisible", "/Asset/Hidden") in outcomes
    assert ("geometry_always_invisible", "/Animated") not in outcomes

    override.GetPurposeAttr().Set(counterpart)
    stage.GetRootLayer().Save()
    assert not any(f["code"] == "purpose_counterpart_missing" for f in scene.analyze(path)["structure_findings"])


def test_instancing_flags_require_shared_content_and_prototype_ops_are_ordered(tmp_path) -> None:
    """Transforms explicitly ordered on prototypes and native instances remain valid."""
    path = tmp_path / "instancing.usda"
    stage = Usd.Stage.CreateNew(str(path))
    no_op = UsdGeom.Xform.Define(stage, "/NoOp").GetPrim()
    no_op.SetInstanceable(True)
    prototype = UsdGeom.Xform.Define(stage, "/Prototype")
    prototype.AddTranslateOp().Set((1.0, 2.0, 3.0))
    prototype.GetPrim().CreateAttribute("xformOp:scale", Sdf.ValueTypeNames.Double3).Set((2.0, 2.0, 2.0))
    instancer = UsdGeom.PointInstancer.Define(stage, "/Instancer")
    instancer.GetPrototypesRel().SetTargets([prototype.GetPath()])
    instance = UsdGeom.Xform.Define(stage, "/Instance")
    instance.GetPrim().GetReferences().AddInternalReference(prototype.GetPath())
    instance.GetPrim().SetInstanceable(True)
    stage.GetRootLayer().Save()

    outcomes = {(f["code"], f["prim_path"]): f for f in scene.analyze(path)["structure_findings"]}
    assert set(outcomes) == {
        ("instanceable_without_shared_content", "/NoOp"),
        ("prototype_transform_op_ignored", "/Prototype"),
    }
    assert outcomes[("prototype_transform_op_ignored", "/Prototype")]["ops"] == ["xformOp:scale"]


def test_instance_context_preserves_group_children_and_hidden_geometry(tmp_path):
    path = tmp_path / "groups.usda"
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/Group").GetPrim()
    Usd.ModelAPI(root).SetKind("group")
    mesh = UsdGeom.Mesh.Define(stage, "/Group/Mesh")
    Usd.ModelAPI(mesh.GetPrim()).SetKind("component")
    for name in ["/A", "/B"]:
        instance = UsdGeom.Xform.Define(stage, name)
        instance.GetPrim().GetReferences().AddInternalReference(root.GetPath())
        instance.GetPrim().SetInstanceable(True)
        if name == "/B":
            instance.GetVisibilityAttr().Set("invisible")
    stage.GetRootLayer().Save()
    rows = scene.analyze(path)["structure_findings"]
    assert not any(row["code"] == "model_group_without_child_models" for row in rows)
    assert [row["prim_path"] for row in rows if row["code"] == "geometry_always_invisible"] == ["/B/Mesh"]


def test_instance_structure_honors_inactive_option(tmp_path):
    """Inactive proxies inherit visibility from each instance when requested."""
    path = tmp_path / "inactive.usda"
    stage = Usd.Stage.CreateNew(str(path))
    source = UsdGeom.Xform.Define(stage, "/Source")
    UsdGeom.Mesh.Define(stage, "/Source/Child").GetPrim().SetActive(False)
    for name in ["/Visible", "/Hidden"]:
        instance = UsdGeom.Xform.Define(stage, name)
        instance.GetPrim().GetReferences().AddInternalReference(source.GetPath())
        instance.GetPrim().SetInstanceable(True)
        if name == "/Hidden":
            instance.GetVisibilityAttr().Set("invisible")
    stage.GetRootLayer().Save()

    def hidden_paths(include_inactive):
        rows = scene.analyze(path, include_inactive=include_inactive)["structure_findings"]
        return [row["prim_path"] for row in rows if row["code"] == "geometry_always_invisible"]

    assert hidden_paths(False) == []
    assert hidden_paths(True) == ["/Hidden/Child"]
