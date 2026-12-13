"""Fixtures for instancers, curves, and point clouds."""

import pytest
from pxr import Gf, Usd, UsdGeom

from usd_scene_audit import geometry


def test_audits_non_mesh_prims(tmp_path):
    path = tmp_path / "mixed_geometry.usda"
    stage = Usd.Stage.CreateNew(str(path))
    instancer = UsdGeom.PointInstancer.Define(stage, "/BadInstancer")
    instancer.CreatePositionsAttr([(0, 0, 0), (1, 0, 0)])
    instancer.CreateProtoIndicesAttr([0, 7])
    instancer.CreatePrototypesRel()
    instancer.CreateVelocitiesAttr([(0, 0, 0)])
    instancer.CreateIdsAttr([-7, 1000])
    instancer.CreateInvisibleIdsAttr([-7, 250])
    instancer.CreateScalesAttr([(0, 1, 1), (-1, 1, 1)])
    instancer.CreateOrientationsAttr([Gf.Quath(1), Gf.Quath(2)])

    curves = UsdGeom.BasisCurves.Define(stage, "/BadCurves")
    curves.CreatePointsAttr([(0, 0, 0), (1, 0, 0)])
    curves.CreateCurveVertexCountsAttr([9])
    curves.CreateWidthsAttr([0.2])
    curves.SetWidthsInterpolation("vertex")

    cloud = UsdGeom.Points.Define(stage, "/BadCloud")
    cloud.CreatePointsAttr([(0, 0, 0), (1, float("nan"), 0)])
    cloud.CreateWidthsAttr([0.1])
    cloud.CreateIdsAttr([1])

    nurbs = UsdGeom.NurbsCurves.Define(stage, "/BadNurbs")
    nurbs.CreatePointsAttr([(0, 0, 0), (1, 0, 0)])
    nurbs.CreateCurveVertexCountsAttr([2])
    nurbs.CreateOrderAttr([4])
    nurbs.CreatePointWeightsAttr([1.0, 1.0])
    stage.GetRootLayer().Save()

    report = geometry.analyze(path, geometry_engine="numpy")
    records = {record["path"]: record for record in report["non_mesh_records"]}

    assert report["non_mesh_counts"] == {"PointInstancer": 1, "BasisCurves": 1, "NurbsCurves": 1, "Points": 1}
    assert report["mesh_count"] == 0
    assert records["/BadInstancer"]["issues"] == {
        "prototype_index_out_of_range": 1,
        "geometry_array_length_mismatch": 1,
        "invisible_instance_id_out_of_range": 1,
        "invalid_instance_orientations": 1,
        "invalid_instance_scales": 1,
    }
    assert records["/BadInstancer"]["details"]["prototype_index_out_of_range"][0]["bad_index_examples"] == [0, 7]
    assert records["/BadInstancer"]["details"]["invisible_instance_id_out_of_range"][0]["bad_id_examples"] == [250]
    assert records["/BadCurves"]["issues"] == {
        "curve_point_count_mismatch": 1,
        "invalid_curve_vertex_count": 1,
        "geometry_array_length_mismatch": 1,
    }
    assert records["/BadCloud"]["issues"] == {"geometry_array_length_mismatch": 2, "non_finite_points": 1}
    assert records["/BadNurbs"]["issues"] == {"invalid_nurbs_curve_order": 1}
    assert report["summary_counts"]["geometry_array_length_mismatch"] == 4
    assert report["serious_geometry_failures"] == 11


@pytest.mark.parametrize(
    ("curve_type", "basis", "wrap", "point_count", "width_count"),
    [
        ("linear", "bezier", "nonperiodic", 2, 2),
        ("cubic", "bezier", "nonperiodic", 7, 3),
        ("cubic", "bezier", "periodic", 6, 2),
        ("cubic", "bspline", "pinned", 2, 2),
    ],
)
def test_valid_basis_curve_layouts_and_varying_widths(tmp_path, curve_type, basis, wrap, point_count, width_count):
    path = tmp_path / "valid_curves.usda"
    stage = Usd.Stage.CreateNew(str(path))
    curves = UsdGeom.BasisCurves.Define(stage, "/Curves")
    curves.CreateTypeAttr(curve_type)
    curves.CreateBasisAttr(basis)
    curves.CreateWrapAttr(wrap)
    curves.CreatePointsAttr([(0, position, 0) for position in range(point_count)])
    curves.CreateCurveVertexCountsAttr([point_count])
    curves.CreateWidthsAttr([0.2] * width_count)
    curves.SetWidthsInterpolation("varying")
    stage.GetRootLayer().Save()

    report = geometry.analyze(path, geometry_engine="numpy")
    assert report["non_mesh_counts"] == {"BasisCurves": 1}
    assert report["non_mesh_records"] == []
    assert report["summary_counts"] == {}
