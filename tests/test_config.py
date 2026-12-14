"""Test audit TOML discovery and finding suppression selectors."""

from __future__ import annotations

import json

import pytest

from usd_scene_audit.config import CONFIG_FILENAME, load_config


def test_config_discovers_nearest_and_prefers_explicit_file(tmp_path) -> None:
    """Discover from the stage location and let an explicit file take precedence."""
    config_path = tmp_path / CONFIG_FILENAME
    config_path.write_text('audit_mode = "fast"\n', encoding="utf-8")
    subdir = tmp_path / "project"
    subdir.mkdir()
    nearest = subdir / CONFIG_FILENAME
    nearest.write_text('[audit]\naudit_mode = "standard"\n', encoding="utf-8")
    stage = subdir / "scenes" / "asset.usda"

    assert load_config(stage).path == nearest.resolve()
    assert load_config(stage).options == {"audit_mode": "standard"}
    assert load_config(stage, config_path).options == {"audit_mode": "fast"}


@pytest.mark.parametrize(
    "audit_table",
    [
        'naming_policy = "policy.json"\n',
        "[audit.naming_policy]\nmax_length = 60\n",
    ],
)
def test_config_resolves_named_policy(audit_table, tmp_path) -> None:
    """Policies can be declared inline or loaded relative to the config file."""
    policy = {"max_length": 60}
    (tmp_path / "policy.json").write_text(json.dumps(policy), encoding="utf-8")
    (tmp_path / CONFIG_FILENAME).write_text(audit_table, encoding="utf-8")
    assert load_config(tmp_path / "sub" / "asset.usda").options == {"naming_policy": policy}


def test_config_matches_scoped_suppressions_and_keeps_reasons(tmp_path) -> None:
    """Match case-sensitive paths and require all provided selectors."""
    config_path = tmp_path / CONFIG_FILENAME
    config_path.write_text(
        """
[[suppress]]
code = "zero_area_triangles"
paths = ["/World/Collision/**"]
reason = "Accepted collision caps"

[[suppress]]
paths = ["/World/Helpers/*"]
reason = "Approved helper primitives"

[[suppress]]
code = "check_failure"
reason = "Known test fixture"
""",
        encoding="utf-8",
    )
    config = load_config(tmp_path / "scene.usda")

    assert config.is_suppressed("zero_area_triangles", "/World/Collision/One/Two")
    assert config.is_suppressed("zero_area_triangles", "/World/Collision")
    assert not config.is_suppressed("zero_area_triangles", "/World/collision")
    assert not config.is_suppressed("other", "/World/Collision/One/Two")
    assert not config.is_suppressed("zero_area_triangles", None)
    assert config.is_suppressed("other", "/World/Helpers/One")
    assert not config.is_suppressed("other", "/World/Helpers/One/Child")
    assert config.is_suppressed("check_failure", None)
    rule = config.get_suppression("other", "/World/Helpers/One")
    assert rule is not None and rule.reason == "Approved helper primitives"
    assert config.report_options()["suppressions"][1] == {
        "paths": ["/World/Helpers/*"],
        "reason": "Approved helper primitives",
    }


@pytest.mark.parametrize(
    ("contents", "error"),
    [
        ('[[suppress]]\ncode = "missing_points"\n', r"suppress\[0\].reason"),
        ('[[suppress]]\nreason = "Empty"\n', "requires a finding code"),
        ('[[suppress]]\npaths = ["World/*"]\nreason = "Relative"\n', "absolute prim-path"),
        ("[audit]\nzero_area_epsilon = true\n", "zero_area_epsilon"),
        ("[audit]\nframe = nan\n", "frame"),
        ("[audit]\nfail_threshold = true\n", "fail_threshold"),
        ('[audit]\naudit_mode = "bad"\n', "audit_mode"),
        ("[audit]\nunknown_option = 1\n", "unknown_option"),
        ('audit_mode = "fast"\n[audit]\naudit_mode = "standard"\n', "defined twice"),
    ],
)
def test_invalid_config_names_the_field(tmp_path, contents, error) -> None:
    """Reject malformed settings before opening a stage."""
    (tmp_path / CONFIG_FILENAME).write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError, match=error) as raised:
        load_config(tmp_path / "absent.usda")
    assert CONFIG_FILENAME in str(raised.value)
