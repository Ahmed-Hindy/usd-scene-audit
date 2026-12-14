"""Audit configuration discovery, validation, and finding suppressions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from usd_scene_audit.naming_policy import is_string_list, load_naming_policy, validate_naming_policy, validate_pattern

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


CONFIG_FILENAME = ".usd-audit.toml"


def matches_prim_path(path: str, glob: str) -> bool:
    """Match USD prim path components with `*`, or recurse with `**`."""
    components = path.strip("/").split("/") if path != "/" else []
    patterns = glob.lstrip("/").split("/") if glob != "/" else []
    positions = {0}
    for pattern in patterns:
        if pattern == "**":
            positions = set(range(min(positions), len(components) + 1))
        else:
            positions = {
                index + 1 for index in positions if index < len(components) and fnmatchcase(components[index], pattern)
            }
        if not positions:
            return False
    return len(components) in positions


@dataclass(frozen=True)
class Suppression:
    """An accepted finding exception with its review reason."""

    reason: str
    code: str | None = None
    paths: tuple[str, ...] = ()

    def matches(self, code: str, prim_path: str | None) -> bool:
        """Check whether the finding satisfies all configured selectors."""
        if self.code is not None and self.code != code:
            return False
        return not self.paths or (
            prim_path is not None and any(matches_prim_path(prim_path, glob) for glob in self.paths)
        )

    def as_report(self) -> dict:
        """Return the rule's configured selectors and reason."""
        result = {"reason": self.reason}
        if self.code is not None:
            result["code"] = self.code
        if self.paths:
            result["paths"] = list(self.paths)
        return result


@dataclass(frozen=True)
class AuditConfig:
    """Validated defaults and suppression rules from a shared TOML file."""

    path: Path | None
    options: dict
    suppressions: tuple[Suppression, ...]

    def get_suppression(self, code: str, prim_path: str | None) -> Suppression | None:
        """Return the first matching rule in declaration order."""
        return next((rule for rule in self.suppressions if rule.matches(code, prim_path)), None)

    def is_suppressed(self, code: str, prim_path: str | None) -> bool:
        """Return whether a rule suppresses the finding."""
        return self.get_suppression(code, prim_path) is not None

    def report_options(self) -> dict:
        """Return serializable config provenance for inclusion in a report."""
        return {
            "path": str(self.path) if self.path is not None else None,
            "options": self.options,
            "suppressions": [rule.as_report() for rule in self.suppressions],
        }


def find_config(stage: Path) -> Path | None:
    """Return the nearest config file above the stage or input directory."""
    stage = stage.resolve()
    directory = stage if stage.is_dir() else stage.parent
    return next(
        (
            parent / CONFIG_FILENAME
            for parent in (directory, *directory.parents)
            if (parent / CONFIG_FILENAME).is_file()
        ),
        None,
    )


def validate_options(options: dict, directory: Path) -> dict:
    """Validate audit defaults and resolve file paths relative to their config."""
    from usd_scene_audit.geometry import AUDIT_MODES, FACE_ANALYSIS_ENGINES, MESH_CACHE_MODES

    choices = {
        "audit_mode": AUDIT_MODES,
        "time_samples": ("none", "attribute", "stage-range"),
        "geometry_engine": FACE_ANALYSIS_ENGINES,
        "mesh_cache_mode": MESH_CACHE_MODES,
        "fail_on": ("never", "serious", "any"),
    }
    nonnegative_numbers = {"zero_area_epsilon", "huge_coord_threshold", "extent_tolerance", "max_displacement_ratio"}
    booleans = {"text_lint", "skip_builtin_validators", "include_inactive", "load_payloads"}
    supported = (
        choices.keys()
        | nonnegative_numbers
        | booleans
        | {
            "jobs",
            "max_samples",
            "fail_threshold",
            "frame",
            "naming_policy",
            "prefix_style_pattern",
            "text_allowed_terms",
        }
    )
    unknown = options.keys() - supported
    if unknown:
        raise ValueError(f"Unsupported audit config keys: {', '.join(sorted(unknown))}")
    for key, values in choices.items():
        if key in options and options[key] not in values:
            raise ValueError(f"{key} must be one of: {', '.join(values)}")
    for key in sorted(options.keys() & (nonnegative_numbers | {"frame"})):
        value = options[key]
        try:
            finite = type(value) in (int, float) and math.isfinite(value)
        except OverflowError:
            finite = False
        if not finite or (key in nonnegative_numbers and value < 0):
            qualifier = "non-negative, finite" if key in nonnegative_numbers else "finite"
            raise ValueError(f"{key} must be a {qualifier} number")
    for key in sorted(options.keys() & booleans):
        if not isinstance(options[key], bool):
            raise ValueError(f"{key} must be a boolean")
    for key in ("jobs", "max_samples"):
        if key in options and (
            type(options[key]) is not int or (options[key] < 1 and (key != "jobs" or options[key] != -1))
        ):
            raise ValueError(f"Invalid {key} value")
    if "fail_threshold" in options and (type(options["fail_threshold"]) is not int or options["fail_threshold"] < 0):
        raise ValueError("fail_threshold must be a non-negative integer")
    if "prefix_style_pattern" in options:
        validate_pattern("prefix_style_pattern", options["prefix_style_pattern"])
    if "text_allowed_terms" in options and not is_string_list(options["text_allowed_terms"]):
        raise ValueError("text_allowed_terms must be a list of strings")
    if "naming_policy" in options:
        policy = options["naming_policy"]
        if isinstance(policy, str):
            if not policy.strip():
                raise ValueError("naming_policy file path must be a nonempty string")
            policy = load_naming_policy(directory / policy)
        else:
            policy = validate_naming_policy(policy)
        options["naming_policy"] = policy
    return options


def parse_suppressions(rules) -> tuple[Suppression, ...]:
    """Validate the ordered suppression table array."""
    if not isinstance(rules, list):
        raise ValueError("suppress must be a list of suppression tables")
    suppressions = []
    for index, rule in enumerate(rules):
        field = f"suppress[{index}]"
        if not isinstance(rule, dict) or rule.keys() - {"code", "paths", "reason"}:
            raise ValueError(f"{field} must contain only code, paths, and reason")
        reason = rule.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"{field}.reason is required and must be a nonempty string")
        code = rule.get("code")
        if code is not None and (not isinstance(code, str) or not code.strip()):
            raise ValueError(f"{field}.code must be a nonempty string")
        paths = rule.get("paths", [])
        if not is_string_list(paths) or any(not path.startswith("/") or "//" in path for path in paths):
            raise ValueError(f"{field}.paths must be a list of absolute prim-path globs")
        if code is None and not paths:
            raise ValueError(f"{field} requires a finding code, a prim-path glob, or both")
        suppressions.append(Suppression(reason.strip(), code.strip() if code else None, tuple(paths)))
    return tuple(suppressions)


def load_config(stage: Path, explicit_path: Path | None = None) -> AuditConfig:
    """Load explicit or discovered defaults and suppressions for an audit."""
    path = explicit_path.resolve() if explicit_path is not None else find_config(stage)
    if path is None:
        return AuditConfig(None, {}, ())
    try:
        with path.open("rb") as source:
            document = tomllib.load(source)
        options = document.pop("audit", {})
        if not isinstance(options, dict):
            raise ValueError("audit must be a table")
        suppressions = parse_suppressions(document.pop("suppress", []))
        duplicates = document.keys() & options.keys()
        if duplicates:
            raise ValueError(f"Audit options defined twice: {', '.join(sorted(duplicates))}")
        options = validate_options(document | options, path.parent)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid audit config {path}: {exc}") from exc
    return AuditConfig(path, options, suppressions)
