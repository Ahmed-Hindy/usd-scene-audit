"""Regression tests for optional naming policy checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from pxr import Usd, UsdGeom

from usd_scene_audit import geometry, names_hierarchy, scene


def _write_named_stage(path: Path) -> None:
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.Xform.Define(stage, "/World/PlainName")
    UsdGeom.Xform.Define(stage, "/World/USD_ASSET_PrefixName")
    stage.GetRootLayer().Save()


def test_scene_audit_prefix_policy_is_off_by_default(tmp_path: Path) -> None:
    """Generic USD scene audits should not require vendor-prefix naming by default."""
    stage_path = tmp_path / "scene.usda"
    _write_named_stage(stage_path)

    report = scene.analyze(stage_path)

    assert report["naming_policy"]["prefix_style"] == {"enabled": False, "pattern": None}
    assert report["naming"]["non_prefix_style_count"] == 0
    assert "non_prefix_style" not in report["naming"]["examples"]


def test_scene_audit_prefix_policy_can_be_enabled(tmp_path: Path) -> None:
    """Prefix-style naming can be opted into with a custom regex."""
    stage_path = tmp_path / "scene.usda"
    _write_named_stage(stage_path)

    report = scene.analyze(stage_path, prefix_style_pattern=r"USD_[A-Z]+_[A-Za-z0-9]+")

    assert report["naming_policy"]["prefix_style"] == {
        "enabled": True,
        "pattern": r"USD_[A-Z]+_[A-Za-z0-9]+",
    }
    assert report["naming"]["non_prefix_style_count"] == 2
    assert report["naming"]["examples"]["non_prefix_style"] == ["/World", "/World/PlainName"]


def test_names_hierarchy_prefix_policy_is_off_by_default(tmp_path: Path) -> None:
    """Naming/hierarchy audits should avoid prefix-style oddities unless requested."""
    stage_path = tmp_path / "scene.usda"
    _write_named_stage(stage_path)

    report = names_hierarchy.analyze(stage_path)

    assert report["naming_policy"]["prefix_style"] == {"enabled": False, "pattern": None}
    assert "non_prefix_style" not in report["name_oddity_counts"]


def test_names_hierarchy_prefix_policy_can_be_enabled(tmp_path: Path) -> None:
    """Naming/hierarchy audits should report prefix mismatches when a policy is supplied."""
    stage_path = tmp_path / "scene.usda"
    _write_named_stage(stage_path)

    report = names_hierarchy.analyze(stage_path, prefix_style_pattern=r"USD_[A-Z]+_[A-Za-z0-9]+")

    assert report["naming_policy"]["prefix_style"] == {
        "enabled": True,
        "pattern": r"USD_[A-Z]+_[A-Za-z0-9]+",
    }
    assert report["name_oddity_counts"]["non_prefix_style"] == 2
    assert report["name_oddities"]["non_prefix_style"] == ["/World", "/World/PlainName"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("preferred_terms", []),
        ("banned_tokens", [4]),
        ("suffix_type_rules", {"_COL": "Mesh"}),
        ("name_pattern", "["),
        ("name_pattern", 123),
        ("prefix_style_pattern", False),
        ("prefix_style_pattern", "("),
        ("prefix_style_exempt_types", {"Shader": True}),
        ("suffix_type_rules", {"_COL": ["Mesh", 1]}),
        ("text_replacements", {"teh": ["the"]}),
        ("allowed_text_terms", [True]),
        ("name_exceptions", "Scope"),
        ("max_length", True),
        ("max_length", False),
        ("max_length", 0),
    ],
)
def test_malformed_naming_policy_is_rejected_before_audit(tmp_path, monkeypatch, capsys, field, value) -> None:
    """Report schema failures as an argument error even when the stage is absent."""
    path = tmp_path / "malformed.json"
    path.write_text(json.dumps({field: value}), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        names_hierarchy.load_naming_policy(path)

    monkeypatch.setattr(sys, "argv", ["usd-names-hierarchy-audit", "absent.usda", "--naming-policy", str(path)])
    with pytest.raises(SystemExit) as failure:
        names_hierarchy.main()
    assert failure.value.code == 2
    stderr = capsys.readouterr().err
    assert f"naming policy {field}" in stderr
    assert "Traceback" not in stderr


def test_names_hierarchy_audits_conventions_and_human_facing_text(tmp_path: Path) -> None:
    """Apply a valid policy and lint enabled text fields."""
    stage_path = tmp_path / "conventions.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    prim = UsdGeom.Xform.Define(stage, "/TempAsset_COL").GetPrim()
    prim.SetDocumentation("teh asset has  repeated whitespace")
    UsdGeom.Scope.Define(stage, "/Scope")
    stage.GetRootLayer().Save()
    policy_path = tmp_path / "naming-policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "max_length": 10,
                "banned_tokens": ["temp"],
                "prefix_style_pattern": "^TempAsset_COL$",
                "prefix_style_exempt_types": ["Scope"],
                "suffix_type_rules": {"_COL": ["Mesh"]},
                "text_replacements": {"teh": "the"},
            }
        ),
        encoding="utf-8",
    )

    findings = []
    report = names_hierarchy.analyze(
        stage_path,
        naming_policy=names_hierarchy.load_naming_policy(policy_path),
        text_lint=True,
        on_finding=lambda *finding: findings.append(finding),
    )
    counts = report["name_oddity_counts"]
    assert counts["policy_name_too_long"] == 1
    assert counts["policy_banned_token"] == 1
    assert counts["policy_suffix_type"] == 1
    assert counts["text_possible_spelling"] == 1
    assert counts["text_repeated_whitespace"] == 1
    assert "non_prefix_style" not in counts
    assert report["naming_policy"]["prefix_style"] == {
        "enabled": True,
        "pattern": "^TempAsset_COL$",
        "exempt_types": ["Scope"],
    }
    assert ("policy_banned_token", "/TempAsset_COL", "/TempAsset_COL: Temp") in findings


def test_naming_policy_replaces_studio_rules_for_both_audits(tmp_path: Path) -> None:
    """Keep the preset behavior and allow one file to customize both audits."""
    stage_path = tmp_path / "studio.usda"
    stage = Usd.Stage.CreateNew(str(stage_path))
    for path in ("/World/Asset_COL", "/World/Asset_Hull"):
        mesh = UsdGeom.Mesh.Define(stage, path)
        mesh.CreatePointsAttr([(0, 0, 0), (1, 0, 0), (2, 0, 0)])
        mesh.CreateFaceVertexCountsAttr([3])
        mesh.CreateFaceVertexIndicesAttr([0, 1, 2])
    UsdGeom.Xform.Define(stage, "/World/Tunel")
    stage.GetRootLayer().Save()
    default_names = names_hierarchy.analyze(stage_path)
    default_geometry = geometry.analyze(stage_path, audit_mode="standard")
    assert default_names["name_oddities"]["possible_tunnel_typo"] == ["/World/Tunel"]
    assert default_geometry["examples"]["zero_area_triangles"][0]["path"] == "/World/Asset_Hull"

    policy_path = tmp_path / "custom.json"
    policy_path.write_text(
        json.dumps(
            {
                "name_rules": [
                    {
                        "pattern": "_COL$",
                        "code": "use_hull_suffix",
                        "message": "Use the Hull suffix.",
                    }
                ],
                "mesh_categories": {"collision_like": ["_Hull$"]},
            }
        ),
        encoding="utf-8",
    )
    policy = names_hierarchy.load_naming_policy(policy_path)
    names = names_hierarchy.analyze(stage_path, naming_policy=policy)
    custom = next(row for row in names["findings"] if row["code"] == "naming_policy:use_hull_suffix")
    assert custom["message"] == "Use the Hull suffix."
    geometry_report = geometry.analyze(stage_path, audit_mode="standard", naming_policy=policy)
    assert "possible_tunnel_typo" not in names["name_oddities"]
    assert names["name_oddities"]["naming_policy:use_hull_suffix"] == ["/World/Asset_COL: Use the Hull suffix."]
    assert geometry_report["examples"]["zero_area_triangles"][0]["path"] == "/World/Asset_COL"


def _write_case_collision_stage(path: Path, group_count: int) -> None:
    """Write ``group_count`` parents, each holding a two-spelling case collision.

    One extra parent holds three spellings of the same name, which must still
    count as a single colliding group.
    """
    stage = Usd.Stage.CreateNew(str(path))
    for i in range(group_count - 1):
        UsdGeom.Xform.Define(stage, f"/Group_{i}/part")
        UsdGeom.Xform.Define(stage, f"/Group_{i}/Part")
    for spelling in ("part", "Part", "PART"):
        UsdGeom.Xform.Define(stage, f"/Triple/{spelling}")
    stage.GetRootLayer().Save()


def test_names_hierarchy_counts_every_case_collision_beyond_example_limit(tmp_path: Path) -> None:
    """Oddity counts must not be clipped to the example-list size, and count one per sibling group."""
    stage_path = tmp_path / "scene.usda"
    group_count = names_hierarchy.MAX_EXAMPLES + 20
    _write_case_collision_stage(stage_path, group_count)

    report = names_hierarchy.analyze(stage_path)

    assert report["name_oddity_counts"]["case_collision_names"] == group_count
    assert len(report["name_oddities"]["case_collision_names"]) == names_hierarchy.MAX_EXAMPLES


def test_names_hierarchy_counts_every_duplicate_sibling_beyond_example_limit(tmp_path: Path, monkeypatch) -> None:
    """USD cannot author duplicate siblings, so feed each prim twice to reach the branch."""
    stage_path = tmp_path / "scene.usda"
    parent_count = names_hierarchy.MAX_EXAMPLES + 20
    stage = Usd.Stage.CreateNew(str(stage_path))
    for i in range(parent_count):
        UsdGeom.Xform.Define(stage, f"/Group_{i}/child")
    stage.GetRootLayer().Save()
    real_traversal = names_hierarchy.prims_with_prototypes

    def doubled(stage):
        prims, prototypes = real_traversal(stage)
        return prims * 2, prototypes

    monkeypatch.setattr(names_hierarchy, "prims_with_prototypes", doubled)

    report = names_hierarchy.analyze(stage_path)

    # Each doubled /Group_i is one duplicate group under "/", and each doubled
    # child is one more under its parent.
    assert report["name_oddity_counts"]["duplicate_sibling_names"] == 2 * parent_count
    assert len(report["name_oddities"]["duplicate_sibling_names"]) == names_hierarchy.MAX_EXAMPLES
