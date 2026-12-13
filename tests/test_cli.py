"""Exercise versioned reports and policies at the command entry points."""

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from pxr import Usd, UsdValidation

from usd_scene_audit import __version__, common, geometry, names_hierarchy, scene
from usd_scene_audit.cli import main
from usd_scene_audit.reporting import SCHEMA_VERSION

BROKEN_CODE = "out_of_range_face_vertex_indices"


def test_version_is_packaged_and_present_in_each_report(stage_path):
    assert f'version = "{__version__}"' in (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    for audit in (geometry, names_hierarchy, scene):
        report = audit.analyze(stage_path("static_mesh_clean.usda"), skip_builtin_validators=True)
        assert report["tool_version"] == __version__
        assert report["schema_version"] == SCHEMA_VERSION
        assert report["usd_version"] == ".".join(map(str, Usd.GetVersion()))


def test_all_opens_stage_and_traverses_once(stage_path, monkeypatch, capsys):
    from usd_scene_audit import reporting

    opens = []
    traversals = []
    original_open = common.open_stage
    original_traverse = common.prims_with_prototypes

    def open_once(*args, **kwargs):
        opens.append(args)
        return original_open(*args, **kwargs)

    def traverse_once(*args, **kwargs):
        traversals.append(args)
        return original_traverse(*args, **kwargs)

    monkeypatch.setattr(reporting, "open_stage", open_once)
    monkeypatch.setattr(reporting, "prims_with_prototypes", traverse_once)
    path = str(stage_path("static_mesh_clean.usda"))
    assert main(["all", path, "--format", "json", "--skip-builtin-validators"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(opens) == len(traversals) == 1
    assert {"stage.open", "stage.traverse"} <= report["phase_timings"].keys()
    assert set(report["audits"]) == {"geometry", "names", "scene"}
    assert all("findings" not in section for section in report["audits"].values())


def test_legacy_exit_codes_and_error_message(stage_path, tmp_path):
    run = [sys.executable, "-m", "usd_scene_audit.geometry"]
    broken = str(stage_path("static_mesh_out_of_range_indices.usda"))
    clean = str(stage_path("static_mesh_clean.usda"))
    opts = ["--fail-on", "serious", "--skip-builtin-validators"]
    bad = subprocess.run([*run, broken, *opts], capture_output=True, text=True)
    good = subprocess.run([*run, clean, *opts], capture_output=True, text=True)
    missing = subprocess.run([*run, str(tmp_path / "missing.usda"), *opts], capture_output=True, text=True)
    assert bad.returncode == 1 and BROKEN_CODE in bad.stdout
    assert good.returncode == 0 and "deprecated" in good.stderr
    assert missing.returncode == 2 and "Could not open stage" in missing.stderr
    assert "Traceback" not in missing.stderr


@pytest.mark.parametrize("domain", ["geometry", "names", "scene"])
def test_formats_share_the_same_finding_stream(domain, stage_path, capsys):
    filename = {
        "geometry": "static_mesh_out_of_range_indices.usda",
        "names": "golden_corpus/naming.usda",
        "scene": "assets_missing_texture.usda",
    }[domain]
    path = str(stage_path(filename))
    reports = {}
    for output_format in ("summary", "json", "sarif", "csv", "markdown"):
        assert main([domain, path, "--format", output_format, "--skip-builtin-validators"]) == 0
        reports[output_format] = capsys.readouterr().out
    findings = json.loads(reports["json"])["findings"]
    csv_rows = list(csv.DictReader(io.StringIO(reports["csv"])))
    sarif_results = json.loads(reports["sarif"])["runs"][0]["results"]
    assert findings and [row["code"] for row in csv_rows] == [row["code"] for row in findings]
    assert [row["ruleId"] for row in sarif_results] == [row["code"] for row in findings]
    assert "OpenUSD diagnostics:" in reports["summary"]
    assert "| Code | Severity | Prim path | Count | Message |" in reports["markdown"]


def _write_meshes(path, invalid):
    header = '#usda 1.0\n(\n    defaultPrim = "A"\n    metersPerUnit = 1\n    upAxis = "Y"\n)\n'
    body = ""
    for name in ("A", "B"):
        last_index = 9 if name in invalid else 2
        body += f'''def Mesh "{name}" {{
    point3f[] points = [(0,0,0), (1,0,0), (0,1,0)]
    int[] faceVertexCounts = [3]
    int[] faceVertexIndices = [0, 1, {last_index}]
}}
'''
    path.write_text(header + body, encoding="utf-8")


def test_baseline_tracks_new_unchanged_and_fixed_findings(tmp_path, capsys):
    stage = tmp_path / "subject.usda"
    baseline = tmp_path / "baseline.json"
    _write_meshes(stage, {"A"})
    args = ["geometry", str(stage), "--format", "json", "--skip-builtin-validators", "--fail-on", "serious"]
    assert main([*args, "--write-baseline", str(baseline)]) == 1
    capsys.readouterr()
    assert main([*args, "--baseline", str(baseline)]) == 0
    matching = json.loads(capsys.readouterr().out)
    assert matching["baseline"] == {"path": str(baseline), "new": 0, "fixed": 0, "unchanged": 1}
    assert matching["findings"] == []

    _write_meshes(stage, {"B"})
    assert main([*args, "--baseline", str(baseline)]) == 1
    edited = json.loads(capsys.readouterr().out)
    assert edited["baseline"] == {"path": str(baseline), "new": 1, "fixed": 1, "unchanged": 0}
    assert [(row["prim_path"], row["code"]) for row in edited["findings"]] == [("/B", BROKEN_CODE)]


def test_config_is_applied_and_cli_options_take_precedence(tmp_path, capsys):
    stage = tmp_path / "subject.usda"
    config = tmp_path / ".usd-audit.toml"
    _write_meshes(stage, {"A", "B"})
    config.write_text(
        f'''[audit]
fail_on = "serious"
fail_threshold = 0
skip_builtin_validators = true
audit_mode = "fast"

[[suppress]]
code = "{BROKEN_CODE}"
paths = ["/A"]
reason = "Reviewed legacy geometry"
''',
        encoding="utf-8",
    )
    args = ["geometry", str(stage), "--format", "json", "--audit-mode", "standard", "--only", BROKEN_CODE]
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["audit_mode"] == "standard"
    assert report["suppressions"]["count"] == 1
    assert report["suppressions"]["rules"][0]["reason"] == "Reviewed legacy geometry"
    assert [row["prim_path"] for row in report["findings"]] == ["/B"]
    assert main([*args, "--fail-on", "never", "--ignore", BROKEN_CODE]) == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []


def test_composition_diagnostics_survive_skipping_builtin_validators(tmp_path, capsys):
    stage = tmp_path / "missing_ref.usda"
    stage.write_text('#usda 1.0\ndef Xform "Broken" (prepend references = @absent.usda@) {}\n', encoding="utf-8")
    args = ["all", str(stage), "--skip-builtin-validators", "--fail-on", "serious"]
    assert main([*args, "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["diagnostic_count"] == 1
    diagnostic = report["diagnostics"][0]
    assert diagnostic["code"] == "usd_composition_error"
    assert diagnostic["prim_path"] == "/Broken"
    assert "absent.usda" in diagnostic["message"]
    assert main(args) == 1
    assert "OpenUSD diagnostics: 1" in capsys.readouterr().out


@pytest.mark.skipif(not hasattr(UsdValidation, "ValidationContext"), reason="OpenUSD validation bindings unavailable")
def test_builtin_validators_are_attributed_and_can_be_skipped(tmp_path, capsys):
    stage = tmp_path / "metadata.usda"
    stage.write_text('#usda 1.0\ndef Xform "Metadata" {}\n', encoding="utf-8")
    for domain in ("geometry", "names", "scene", "all"):
        args = [domain, str(stage), "--format", "json"]
        assert main(args) == 0
        findings = json.loads(capsys.readouterr().out)["findings"]
        assert any(
            row["domain"] == "openusd" and "StageMetadataChecker" in row["data"]["validator"] for row in findings
        )
        assert main([*args, "--skip-builtin-validators"]) == 0
        assert all(row["domain"] != "openusd" for row in json.loads(capsys.readouterr().out)["findings"])


def test_inactive_and_unloaded_payload_options_affect_combined_audit(tmp_path, capsys):
    stage = tmp_path / "inactive.usda"
    payload = tmp_path / "payload.usda"
    _write_meshes(payload, set())
    stage.write_text(
        f"""#usda 1.0
def Mesh "Inactive" (active = false) {{
    point3f[] points = [(0,0,0), (1,0,0), (0,1,0)]
    int[] faceVertexCounts = [3]
    int[] faceVertexIndices = [0, 1, 9]
}}
def Xform "Payload" (prepend payload = @{payload.name}@</A>) {{}}
""",
        encoding="utf-8",
    )
    args = ["all", str(stage), "--format", "json", "--skip-builtin-validators", "--load-none"]
    assert main(args) == 0
    default = json.loads(capsys.readouterr().out)
    assert default["traversal"]["skipped_inactive_prim_count"] == 1
    assert default["traversal"]["unloaded_payload_paths"] == ["/Payload"]
    assert any(row["code"] == "unloaded_payload" for row in default["findings"])
    assert main([*args, "--include-inactive"]) == 0
    included = json.loads(capsys.readouterr().out)
    assert included["traversal"]["skipped_inactive_prim_count"] == 0
    assert any(row["prim_path"] == "/Inactive" and row["code"] == BROKEN_CODE for row in included["findings"])


@pytest.mark.parametrize("cache", ["off", "face-hash"])
def test_parallel_mesh_order_and_cache(cache, stage_path, capsys):
    """The serialized audit is identical except for measured execution times."""
    path = str(stage_path("golden_corpus/geometry.usda"))

    def audit(jobs):
        assert (
            main(
                [
                    "geometry",
                    path,
                    "--format",
                    "json",
                    "--jobs",
                    str(jobs),
                    "--mesh-cache",
                    cache,
                    "--geometry-engine",
                    "numpy",
                ]
            )
            == 0
        )
        report = json.loads(capsys.readouterr().out)
        assert "stage.mesh_audit_wall" in report.pop("phase_timings")
        report.pop("elapsed_seconds")
        assert report["mesh_count"] > 1
        assert report["check_errors"]["count"] == 0
        return json.dumps(report)

    assert audit(1) == audit(4) == audit(-1)


def test_container_name_exceptions():
    """Scene prefix checks also allow plural payload and variant groups."""
    assert names_hierarchy.CONTAINER_NAMES == common.BASE_CONTAINER_NAMES
    assert scene.COMMON_CONTAINER_NAMES == common.BASE_CONTAINER_NAMES | {"payloads", "variants"}


@pytest.mark.parametrize("jobs", [0, -2, True, 1.5])
def test_invalid_jobs(jobs):
    with pytest.raises(ValueError, match="jobs"):
        geometry.analyze(Path("unopened.usda"), jobs=jobs)


def test_check_reference_is_current():
    import runpy

    generate = runpy.run_path(str(Path(__file__).parents[1] / "scripts/generate_check_reference.py"))
    assert generate["REFERENCE"].read_text(encoding="utf-8") == generate["render"]()


def test_native_binding_warnings_are_stable(stage_path):
    path = stage_path("golden_corpus/instancing_materials.usda")
    first = scene.analyze(path, skip_builtin_validators=True)["diagnostics"]
    second = scene.analyze(path, skip_builtin_validators=True)["diagnostics"]
    assert first == second
    assert any(
        item["prim_path"] == "/World/broken/Missing_0" and "MaterialBindingAPI" in item["message"] for item in first
    )
