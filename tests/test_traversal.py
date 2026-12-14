"""Coverage for skipped composition data and inactive geometry."""

from pxr import Sdf, Usd, UsdGeom

from usd_scene_audit.geometry import mesh_record
from usd_scene_audit.traversal import prototype_prims, stage_prims, traversal_coverage


def test_inactive_geometry_is_counted_and_can_be_audited() -> None:
    """Inspect a deactivated prim's available values when explicitly requested."""
    stage = Usd.Stage.CreateInMemory()
    UsdGeom.Xform.Define(stage, "/World")
    mesh = UsdGeom.Mesh.Define(stage, "/World/Deactivated")
    mesh.CreatePointsAttr([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)])
    mesh.CreateFaceVertexCountsAttr([3])
    mesh.CreateFaceVertexIndicesAttr([0, 1, 9])
    mesh.GetPrim().SetActive(False)
    stage.OverridePrim("/World/Undefined")
    stage.CreateClassPrim("/Template")

    assert [str(prim.GetPath()) for prim in stage_prims(stage)] == ["/World"]
    assert traversal_coverage(stage) == {
        "include_inactive": False,
        "skipped_inactive_prim_count": 1,
        "skipped_undefined_prim_count": 1,
        "skipped_abstract_prim_count": 1,
        "skipped_unloaded_prim_count": 0,
        "unloaded_payload_count": 0,
        "unloaded_payload_paths": [],
    }

    included = list(stage_prims(stage, include_inactive=True))
    assert [str(prim.GetPath()) for prim in included] == ["/World", "/World/Deactivated"]
    assert mesh_record(included[-1])["issues"]["out_of_range_face_vertex_indices"] == 1
    assert not included[-1].IsActive()
    assert traversal_coverage(stage, include_inactive=True)["skipped_inactive_prim_count"] == 0


def test_unloaded_payloads_appear_in_coverage(tmp_path) -> None:
    """A load-none audit can name its omitted payload roots."""
    payload = Usd.Stage.CreateNew(str(tmp_path / "payload.usda"))
    model = UsdGeom.Xform.Define(payload, "/Model")
    UsdGeom.Mesh.Define(payload, "/Model/Mesh")
    payload.SetDefaultPrim(model.GetPrim())
    payload.GetRootLayer().Save()

    path = str(tmp_path / "scene.usda")
    source = Usd.Stage.CreateNew(path)
    UsdGeom.Xform.Define(source, "/Asset").GetPrim().GetPayloads().AddPayload("./payload.usda")
    source.GetRootLayer().Save()

    unloaded = Usd.Stage.Open(path, load=Usd.Stage.LoadNone)
    assert not list(stage_prims(unloaded))
    assert traversal_coverage(unloaded)["skipped_unloaded_prim_count"] == 1
    assert traversal_coverage(unloaded)["unloaded_payload_count"] == 1
    assert traversal_coverage(unloaded)["unloaded_payload_paths"] == ["/Asset"]
    assert traversal_coverage(Usd.Stage.Open(path, load=Usd.Stage.LoadAll))["unloaded_payload_paths"] == []


def test_inactive_prims_inside_prototypes_are_counted_and_can_be_included() -> None:
    """Prototype paths may change between stage opens but coverage stays numeric."""
    layer = Sdf.Layer.CreateAnonymous("asset.usda")
    asset = Usd.Stage.Open(layer)
    model = UsdGeom.Xform.Define(asset, "/Model")
    UsdGeom.Mesh.Define(asset, "/Model/Disabled").GetPrim().SetActive(False)
    asset.SetDefaultPrim(model.GetPrim())

    stage = Usd.Stage.CreateInMemory()
    prim = stage.DefinePrim("/Instance")
    prim.GetReferences().AddReference(layer.identifier)
    prim.SetInstanceable(True)
    prototype = prim.GetPrototype()

    assert [item.GetName() for item in prototype_prims(prototype)] == [prototype.GetName()]
    assert [item.GetName() for item in prototype_prims(prototype, include_inactive=True)] == [
        prototype.GetName(),
        "Disabled",
    ]
    assert traversal_coverage(stage)["skipped_inactive_prim_count"] == 1
