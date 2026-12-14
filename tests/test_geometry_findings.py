"""Time-specific and typed geometry validation through the public audit."""

from pxr import Usd, UsdGeom

from usd_scene_audit import geometry
from usd_scene_audit.cli import main


def test_subset_partition_is_evaluated_at_requested_frame(tmp_path):
    path = tmp_path / "family.usda"
    stage = Usd.Stage.CreateNew(str(path))
    mesh = UsdGeom.Mesh.Define(stage, "/M")
    mesh.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)])
    mesh.CreateFaceVertexCountsAttr([3, 3])
    mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 2, 1, 3])
    subset = UsdGeom.Subset.Define(stage, "/M/S")
    subset.CreateFamilyNameAttr("parts")
    UsdGeom.Subset.SetFamilyType(mesh, "parts", "partition")
    indices = subset.CreateIndicesAttr()
    for i, values in enumerate([[0, 1], [0], [0, 0]], 1):
        indices.Set(values, i)
    stage.GetRootLayer().Save()

    def summary(frame):
        return geometry.analyze(path, frame=frame, skip_builtin_validators=True)["summary_counts"]

    assert summary(1) == {}
    assert summary(2) == {"geom_subset_invalid_family": 1}
    assert summary(3) == {"geom_subset_invalid_family": 1, "duplicate_geom_subset_indices": 1}


def test_primvar_index_type_precedes_cardinality(tmp_path):
    path = tmp_path / "weights.usda"
    path.write_text(
        """#usda 1.0
def Mesh "M" {
    point3f[] points = [(0,0,0),(1,0,0),(0,1,0)]
    int[] faceVertexCounts = [3]
    int[] faceVertexIndices = [0,1,2]
    float[] primvars:weights = [1,2] (interpolation = "vertex")
    float[] primvars:weights:indices = [0.5,1.5,0.5]
    int[] primvars:ids = [0,1]
    int primvars:ids:indices = 1
}
""",
        encoding="utf-8",
    )
    assert geometry.analyze(path, skip_builtin_validators=True)["summary_counts"] == {"primvar_indices_wrong_type": 2}


def test_exact_stage_endpoint():
    stage = Usd.Stage.CreateInMemory()
    stage.SetStartTimeCode(-0.8)
    stage.SetEndTimeCode(0.2)
    mesh = UsdGeom.Mesh.Define(stage, "/M")
    mesh.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (0, 1, 0)])
    attr = mesh.CreateFaceVertexIndicesAttr()
    attr.Set([0, 1, 2], -0.8)
    attr.Set([0, 2, 1], 0.2)
    settings = geometry.MeshCheckSettings(time_samples="stage-range", max_samples=2)
    assert list(geometry.sampled_mesh_issues(mesh, settings)) == [
        {"issue": "animated_topology_change", "previous_time": -0.8, "time": 0.2}
    ]


def test_count_all_bad_prototype_indices(tmp_path):
    path = tmp_path / "instancer.usda"
    stage = Usd.Stage.CreateNew(str(path))
    prim = UsdGeom.PointInstancer.Define(stage, "/I")
    prim.CreateProtoIndicesAttr([0, 7])
    prim.CreatePositionsAttr([(0, 0, 0)] * 2)
    stage.GetRootLayer().Save()
    assert (
        main(
            [
                "geometry",
                str(path),
                "--only",
                "prototype_index_out_of_range",
                "--fail-on",
                "serious",
                "--fail-threshold",
                "1",
            ]
        )
        == 1
    )


def test_canonical_index_examples(stage_path):
    report = geometry.analyze(stage_path("static_mesh_out_of_range_indices.usda"))
    row = next(row for row in report["findings"] if row["code"] == "out_of_range_face_vertex_indices")
    assert row["data"]["details"] == [99]
