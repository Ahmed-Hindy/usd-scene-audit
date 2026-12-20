"""Directory discovery and aggregation regression tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pxr import Sdf, Usd, UsdGeom, UsdShade

from usd_scene_audit import directory, scene
from usd_scene_audit.cli import main


def _write_named_stage(path: Path) -> None:
    stage = Usd.Stage.CreateNew(str(path))
    root = UsdGeom.Xform.Define(stage, "/World")
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.Xform.Define(stage, "/World/PlainName")
    UsdGeom.Xform.Define(stage, "/World/USD_ASSET_PrefixName")
    stage.GetRootLayer().Save()


def test_scene_audit_directory_prefers_parent_name_published_stages(tmp_path: Path) -> None:
    """Directory audits should skip implementation layers when publishes are identifiable."""
    first_asset = tmp_path / "FirstAsset"
    second_asset = tmp_path / "SecondAsset"
    first_asset.mkdir()
    second_asset.mkdir()
    _write_named_stage(first_asset / "FirstAsset.usda")
    _write_named_stage(second_asset / "SecondAsset.usd")
    _write_named_stage(first_asset / "geo.usd")

    report = scene.analyze_directory(tmp_path)

    assert report["discovery"] == {
        "strategy": "parent_name_entry_points",
        "stage_count": 2,
        "extensions": [".usd", ".usda", ".usdc", ".usdz"],
        "skipped_duplicate_entry_points": [],
    }
    assert report["stage_count"] == 2
    assert report["audited_stage_count"] == 2
    assert report["failed_stage_count"] == 0
    assert {Path(item["stage"]).name for item in report["reports"]} == {"FirstAsset.usda", "SecondAsset.usd"}


def test_scene_audit_directory_prefers_usd_when_publish_formats_overlap(tmp_path: Path) -> None:
    """Directory discovery should not double-count alternate publish formats."""
    asset = tmp_path / "Asset"
    asset.mkdir()
    _write_named_stage(asset / "Asset.usd")
    _write_named_stage(asset / "Asset.usda")

    stages, strategy, skipped = directory.discover_stages(tmp_path)

    assert strategy == "parent_name_entry_points"
    assert [stage.name for stage in stages] == ["Asset.usd"]
    assert [stage.name for stage in skipped] == ["Asset.usda"]


def test_scene_audit_directory_deduplicates_shared_texture_paths(tmp_path: Path) -> None:
    """Aggregate unique texture counts should not repeat a shared texture per stage."""
    texture_dir = tmp_path / "textures"
    texture_dir.mkdir()
    (texture_dir / "shared.png").write_bytes(b"")
    for name in ("FirstAsset", "SecondAsset"):
        asset_dir = tmp_path / name
        asset_dir.mkdir()
        stage = Usd.Stage.CreateNew(str(asset_dir / f"{name}.usda"))
        shader = UsdShade.Shader.Define(stage, "/Shader")
        shader.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath("../textures/shared.png"))
        stage.GetRootLayer().Save()

    report = directory.analyze_directory(tmp_path)

    assert report["summary"]["authored_textures"] == 2
    assert report["summary"]["unique_textures"] == 1


def test_directory_falls_back_to_all_files_and_preserves_failed_stages(tmp_path: Path) -> None:
    bad = tmp_path / "broken.usda"
    bad.write_text("invalid", encoding="utf-8")
    _write_named_stage(tmp_path / "working.usda")
    (tmp_path / "ignored.txt").touch()

    report = directory.analyze_directory(tmp_path, prefix_style_pattern="USD_.*")
    assert report["discovery"]["strategy"] == "all_usd_files"
    assert report["stage_count"] == 2
    assert report["audited_stage_count"] == report["failed_stage_count"] == 1
    assert report["failures"][0]["stage"] == str(bad)
    assert report["failures"][0]["error"]
    assert report["reports"][0]["naming"]["non_prefix_style_count"] == 2


def test_directory_rejects_invalid_roots_and_empty_directories(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Not a directory"):
        directory.discover_stages(tmp_path / "absent")
    with pytest.raises(ValueError, match="No USD stages"):
        directory.analyze_directory(tmp_path)


def test_directory_sums_exact_counts_instead_of_sample_lengths(tmp_path: Path) -> None:
    _write_named_stage(tmp_path / "first.usda")
    _write_named_stage(tmp_path / "second.usda")

    def analyze_stage(path: Path) -> dict:
        report = scene.analyze(path)
        report["naming"]["case_collision_count"] = 150
        report["naming"]["duplicate_sibling_count"] = 151
        report["composition"]["invalid_variant_selection_count"] = 152
        report["materials"]["surface_output_context_counts"] = {"mtlx": 3}
        return report

    summary = directory.analyze_directory(tmp_path, analyze_stage=analyze_stage)["summary"]
    assert summary["case_collision_names"] == 300
    assert summary["duplicate_sibling_names"] == 302
    assert summary["composition"]["invalid_variant_selections"] == 304
    assert summary["materials"]["surface_output_context_counts"] == {"mtlx": 6}


def test_directory_cli_reports_sources_and_gates(tmp_path, capsys, stage_path):
    source = tmp_path / "Sample.usda"
    source.write_bytes(stage_path("assets_missing_texture.usda").read_bytes())
    report = tmp_path / "package.json"
    command = ["scene", "--directory", str(tmp_path), "--only", "missing_authored_asset"]
    assert main([*command, "--json-out", str(report), "--fail-on", "serious"]) == 1
    assert "Stages audited: 1/1" in capsys.readouterr().out
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["finding_summary"]["by_code"] == {"missing_authored_asset": 1}
    assert data["findings"][0]["stage"] == str(source)
    assert main([*command, "--format", "sarif"]) == 0
    loc = json.loads(capsys.readouterr().out)["runs"][0]["results"][0]["locations"][0]
    assert loc["physicalLocation"]["artifactLocation"]["uri"] == source.resolve().as_uri()
    assert main([*command, "--format", "csv"]) == 0
    assert capsys.readouterr().out.startswith("stage,code,")
    assert main([*command, "--format", "markdown"]) == 0
    assert "| Stage |" in capsys.readouterr().out
    with pytest.raises(SystemExit) as error:
        main(["scene", str(source), "--baseline", str(report)])
    assert error.value.code == 2


def test_directory_cli_reports_partial_failures(tmp_path, capsys):
    _write_named_stage(tmp_path / "asset.usda")
    (tmp_path / "broken.usda").write_text("bad layer", encoding="utf-8")
    assert main(["scene", "--directory", str(tmp_path), "--format", "json"]) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["audited_stage_count"] == data["failed_stage_count"] == 1
    assert Path(data["failures"][0]["stage"]).name == "broken.usda"


def test_directory_cli_rejects_conflicting_paths(tmp_path):
    stage = tmp_path / "asset.usda"
    _write_named_stage(stage)
    original = stage.read_bytes()
    for extra in (
        [str(stage)],
        ["--json-out", str(stage)],
        ["--write-baseline", str(stage)],
        ["--baseline", str(stage)],
    ):
        with pytest.raises(SystemExit) as error:
            main(["scene", "--directory", str(tmp_path), *extra])
        assert error.value.code == 2
    assert stage.read_bytes() == original
