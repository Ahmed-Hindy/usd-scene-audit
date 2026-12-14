"""Regression tests for geometry audit helpers."""

from __future__ import annotations

import os

import numpy as np
import pytest
from pxr import Gf, Sdf, Usd, UsdGeom, Vt

from usd_scene_audit import geometry
from usd_scene_audit.geometry import (
    FaceAnalysisCache,
    analyze_face_geometry,
    mesh_record,
    resolve_face_analysis_engine,
    transform_determinant,
    validate_normals,
    validate_primvars,
)


def _triangle_mesh(stage: Usd.Stage, path: str) -> UsdGeom.Mesh:
    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(0, 0, 0), Gf.Vec3f(1, 0, 0), Gf.Vec3f(0, 1, 0)]))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray([3]))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray([0, 1, 2]))
    return mesh


def test_validate_primvars_uses_usd_scalar_cardinality() -> None:
    stage = Usd.Stage.CreateInMemory()
    mesh = _triangle_mesh(stage, "/World/Mesh")
    primvars = UsdGeom.PrimvarsAPI(mesh)
    for name, type_name, value in (
        ("color", Sdf.ValueTypeNames.Color3f, Gf.Vec3f(1, 0, 0)),
        ("direction", Sdf.ValueTypeNames.Vector3f, Gf.Vec3f(0, 1, 0)),
        ("label", Sdf.ValueTypeNames.String, "wood"),
    ):
        primvars.CreatePrimvar(name, type_name, UsdGeom.Tokens.constant).Set(value)

    assert validate_primvars(mesh.GetPrim(), point_count=3, face_count=1, face_vertex_count=3) == []


@pytest.mark.parametrize(
    "values, indices, expected",
    [
        ([], [0, 1, 2], {"issue": "primvar_index_out_of_range", "value_count": 0, "bad_index_examples": [0, 1, 2]}),
        (
            [1, 2, 3],
            [],
            {
                "issue": "primvar_length_mismatch",
                "interpolation": "vertex",
                "expected": 3,
                "actual": 0,
                "value_count": 3,
                "index_count": 0,
                "element_size": 1,
            },
        ),
    ],
)
def test_validate_primvars_rejects_empty_indexed_data(values, indices, expected) -> None:
    stage = Usd.Stage.CreateInMemory()
    mesh = _triangle_mesh(stage, "/World/Mesh")
    primvar = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("weights", Sdf.ValueTypeNames.FloatArray, UsdGeom.Tokens.vertex)
    primvar.Set(values)
    primvar.SetIndices(indices)

    assert validate_primvars(mesh.GetPrim(), point_count=3, face_count=1, face_vertex_count=3) == [
        {"primvar": "weights", **expected}
    ]


def test_validate_primvars_treats_blocked_indices_as_unindexed() -> None:
    stage = Usd.Stage.CreateInMemory()
    mesh = _triangle_mesh(stage, "/World/Mesh")
    primvar = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("weights", Sdf.ValueTypeNames.FloatArray, UsdGeom.Tokens.vertex)
    primvar.Set([1, 2, 3])
    primvar.SetIndices([0, 1, 2])
    primvar.BlockIndices()

    assert validate_primvars(mesh.GetPrim(), point_count=3, face_count=1, face_vertex_count=3) == []


@pytest.mark.parametrize("indexed", [False, True])
def test_validate_primvars_uses_logical_element_count(indexed: bool) -> None:
    """Primvars with elementSize describe grouped values, not multiplied values."""
    stage = Usd.Stage.CreateInMemory()
    mesh = _triangle_mesh(stage, "/World/Mesh")
    primvar = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(
        "weights",
        Sdf.ValueTypeNames.FloatArray,
        UsdGeom.Tokens.vertex,
        elementSize=2,
    )
    if indexed:
        primvar.Set(Vt.FloatArray([1, 2, 3, 4]))
        primvar.SetIndices([1, 0, 1])
    else:
        primvar.Set(Vt.FloatArray([1, 2, 3, 4, 5, 6]))

    issues = validate_primvars(mesh.GetPrim(), point_count=3, face_count=1, face_vertex_count=3)

    assert issues == []


def test_validate_primvars_reports_bad_element_grouping() -> None:
    """Invalid grouped primvars should report the grouping issue explicitly."""
    stage = Usd.Stage.CreateInMemory()
    mesh = _triangle_mesh(stage, "/World/Mesh")
    primvar = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(
        "weights",
        Sdf.ValueTypeNames.FloatArray,
        UsdGeom.Tokens.vertex,
        elementSize=2,
    )
    primvar.Set(Vt.FloatArray([1, 2, 3, 4, 5]))

    issues = validate_primvars(mesh.GetPrim(), point_count=3, face_count=1, face_vertex_count=3)

    assert any(issue["issue"] == "primvar_element_size_mismatch" for issue in issues)


def test_transform_determinant_includes_scale() -> None:
    """Negative scale should be visible to the determinant audit."""
    stage = Usd.Stage.CreateInMemory()
    xform = UsdGeom.Xform.Define(stage, "/World/Scaled")
    xform.AddScaleOp().Set(Gf.Vec3f(-1, 1, 1))
    mesh = _triangle_mesh(stage, "/World/Scaled/Mesh")
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())

    determinant = transform_determinant(mesh.GetPrim(), cache)

    assert determinant == -1.0


def test_validate_normals_handles_empty_authored_array() -> None:
    """Vectorized normal validation should preserve the old empty-array behavior."""
    stage = Usd.Stage.CreateInMemory()
    mesh = _triangle_mesh(stage, "/World/Mesh")
    mesh.CreateNormalsAttr(Vt.Vec3fArray([]))

    issues = validate_normals(mesh, point_count=3, face_count=1, face_vertex_count=3)

    assert issues == [
        {
            "issue": "normals_length_mismatch",
            "interpolation": "vertex",
            "expected": 3,
            "actual": 0,
        }
    ]


@pytest.fixture
def numba_engine() -> str:
    """Require the Numba backend in CI, where the extra is always installed."""
    try:
        engine = resolve_face_analysis_engine("numba")
        assert engine == "numba"
        return engine
    except RuntimeError as exc:
        if os.environ.get("USD_AUDIT_REQUIRE_NUMBA") == "1":
            pytest.fail(f"Numba extra is required: {exc}")
        pytest.skip("Numba extra is not installed")


def test_face_geometry_engines_report_same_issues(numba_engine: str) -> None:
    """NumPy and Numba face checks should agree on exact issue counts."""
    points = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    counts = np.array([3, 4, 3], dtype=np.int64)
    indices = np.array([0, 1, 2, 0, 1, 1, 3, 0, 3, 4], dtype=np.int64)

    numpy_issues, _ = analyze_face_geometry(counts, indices, points, 5, face_analysis_engine="numpy")
    numba_issues, _ = analyze_face_geometry(counts, indices, points, 5, face_analysis_engine=numba_engine)

    assert dict(numba_issues) == dict(numpy_issues)
    assert numba_issues["faces_with_repeated_vertices"] == 1
    assert numba_issues["zero_area_triangles"] == 2


def test_auto_face_engine_uses_numba_when_available(numba_engine: str) -> None:
    """Auto should use the faster real-stage face engine when the extra is installed."""
    assert resolve_face_analysis_engine("auto") == numba_engine


def test_mesh_record_skips_deep_face_checks_when_index_lengths_mismatch() -> None:
    """Mismatched face arrays should be reported without indexing past available data."""
    stage = Usd.Stage.CreateInMemory()
    mesh = UsdGeom.Mesh.Define(stage, "/World/BrokenMesh")
    mesh.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(0, 0, 0), Gf.Vec3f(1, 0, 0), Gf.Vec3f(0, 1, 0)]))
    mesh.CreateFaceVertexCountsAttr(Vt.IntArray([3]))
    mesh.CreateFaceVertexIndicesAttr(Vt.IntArray([0, 1]))
    cache = UsdGeom.XformCache(Usd.TimeCode.Default())

    record = mesh_record(mesh.GetPrim(), xform_cache=cache)

    assert record["issues"]["face_vertex_count_index_length_mismatch"] == 1


def test_fast_face_mode_skips_deep_face_checks() -> None:
    """Fast mode should keep cheap topology checks but skip exact deep face scans."""
    points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]], dtype=np.float64)
    counts = np.array([3, 2], dtype=np.int64)
    indices = np.array([0, 1, 2, 0, 1], dtype=np.int64)

    issues, _ = analyze_face_geometry(
        counts,
        indices,
        points,
        3,
        check_repeated_vertices=False,
        check_zero_area=False,
    )

    assert issues["one_or_two_vertex_faces"] == 1
    assert "zero_area_triangles" not in issues


def test_face_analysis_cache_reuses_duplicate_array_results() -> None:
    """Face cache should reuse results for identical arrays and thresholds."""
    points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]], dtype=np.float64)
    counts = np.array([3], dtype=np.int64)
    indices = np.array([0, 1, 2], dtype=np.int64)
    face_cache = FaceAnalysisCache(True)

    first, _ = analyze_face_geometry(counts, indices, points, 3, face_analysis_engine="numpy", face_cache=face_cache)
    second, _ = analyze_face_geometry(
        counts.copy(), indices.copy(), points.copy(), 3, face_analysis_engine="numpy", face_cache=face_cache
    )

    assert dict(first) == dict(second)
    assert face_cache.stats()["hits"] == 1


@pytest.mark.parametrize(
    ("cache_state", "expect_hashing"),
    [("none", False), ("disabled", False), ("enabled", True)],
)
def test_face_cache_hashes_arrays_only_when_enabled(monkeypatch, cache_state, expect_hashing) -> None:
    """With the cache off, building a cache key is pure overhead: a full hash pass per mesh.

    The enabled case is the positive control: it proves the patch really intercepts
    the call, so the disabled case cannot pass vacuously.
    """
    face_cache = {"none": None, "disabled": FaceAnalysisCache(False), "enabled": FaceAnalysisCache(True)}[cache_state]
    calls = []
    real_digest = geometry.array_digest
    monkeypatch.setattr(geometry, "array_digest", lambda array: calls.append(1) or real_digest(array))
    points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float64)
    counts = np.array([3], dtype=np.int64)
    indices = np.array([0, 1, 2], dtype=np.int64)

    issues, _ = analyze_face_geometry(counts, indices, points, 3, face_analysis_engine="numpy", face_cache=face_cache)

    assert dict(issues) == {}
    assert bool(calls) is expect_hashing


def test_analyze_with_mesh_cache_off_does_not_hash_arrays(monkeypatch, stage_path) -> None:
    """The default --mesh-cache off must not pay the hashing cost of face-hash."""
    calls = []
    real_digest = geometry.array_digest
    monkeypatch.setattr(geometry, "array_digest", lambda array: calls.append(1) or real_digest(array))

    off = geometry.analyze(stage_path("static_mesh_clean.usda"), mesh_cache_mode="off")
    assert calls == []
    assert off["mesh_cache"] == {"mode": "off", "entries": 0, "hits": 0, "misses": 0}

    geometry.analyze(stage_path("static_mesh_clean.usda"), mesh_cache_mode="face-hash")
    assert calls, "face-hash mode should still hash arrays to build cache keys"
