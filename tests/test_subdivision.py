"""Subdivision and geometry subset checks through the public geometry audit."""

from usd_scene_audit import geometry


def test_reports_subdivision_and_subset_defects_at_audit_time(tmp_path):
    path = tmp_path / "subdivision_defects.usda"
    path.write_text(
        """#usda 1.0

def Mesh "Broken"
{
    point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
    int[] faceVertexCounts = [3, 3]
    int[] faceVertexIndices = [0, 1, 2, 2, 1, 3]
    int[] creaseIndices = [0, 1, 2]
    int[] creaseLengths = [2]
    float[] creaseSharpnesses = [1, 2]
    int[] cornerIndices = [-1, 8]
    float[] cornerSharpnesses = [1]
    int[] holeIndices = [0, 0, 55]
    uniform token subdivisionScheme = "unknown"

    def GeomSubset "BadFaces"
    {
        int[] indices = [0, 0, 42]
    }

    def GeomSubset "BadPoints"
    {
        uniform token elementType = "point"
        int[] indices = [3, 4]
    }
}

def Mesh "Valid"
{
    point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    int[] faceVertexCounts = [3]
    int[] faceVertexIndices = [0, 1, 2]
    int[] creaseIndices = [0, 1, 2]
    int[] creaseLengths = [3]
    float[] creaseSharpnesses = [1, 2]
    int[] cornerIndices = [1]
    float[] cornerSharpnesses = [1]
    int[] holeIndices = [0]
    uniform token subdivisionScheme = "loop"
    uniform token subsetFamily:materialBind:familyType = "partition"

    def GeomSubset "Partition"
    {
        int[] indices = [0]
        uniform token familyName = "materialBind"
    }
}

def Mesh "IgnoredCrease"
{
    point3f[] points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    int[] faceVertexCounts = [3]
    int[] faceVertexIndices = [0, 1, 2]
    int[] creaseIndices = [0, 1]
    int[] creaseLengths = [2]
    float[] creaseSharpnesses = [1]
    uniform token subdivisionScheme = "none"
    uniform token subsetFamily:materialBind:familyType = "partition"

    def GeomSubset "MissingPartitionIndices"
    {
        int[] indices = []
        uniform token familyName = "materialBind"
    }
}
""",
        encoding="utf-8",
    )
    report = geometry.analyze(path, geometry_engine="numpy")
    records = {record["path"]: record for record in report["worst_meshes"]}

    assert records["/Broken"]["issues"] == {
        "invalid_subdivision_scheme": 1,
        "crease_index_count_mismatch": 1,
        "crease_sharpness_count_mismatch": 1,
        "corner_sharpness_count_mismatch": 1,
        "corner_index_out_of_range": 1,
        "hole_index_out_of_range": 1,
        "duplicate_hole_indices": 1,
        "geom_subset_index_out_of_range": 2,
        "duplicate_geom_subset_indices": 1,
    }
    assert records["/Broken"]["details"]["geom_subset_index_out_of_range"] == [
        {
            "issue": "geom_subset_index_out_of_range",
            "subset": "BadFaces",
            "element_type": "face",
            "bad_index_examples": [42],
        },
        {
            "issue": "geom_subset_index_out_of_range",
            "subset": "BadPoints",
            "element_type": "point",
            "bad_index_examples": [4],
        },
    ]
    assert records["/Valid"]["issues"] == {}
    assert records["/IgnoredCrease"]["issues"] == {
        "subdivision_crease_data_ignored": 1,
        "geom_subset_invalid_family": 1,
    }
    assert report["serious_geometry_failures"] == 9
