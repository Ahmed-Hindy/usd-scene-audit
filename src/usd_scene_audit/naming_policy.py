"""Load and validate studio naming policy data."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

STRING_LIST_FIELDS = {
    "allowed_text_terms",
    "banned_tokens",
    "name_exceptions",
    "prefix_style_exempt_types",
}
STRING_MAP_FIELDS = {"preferred_terms", "text_replacements"}
PATTERN_FIELDS = {"name_pattern", "prefix_style_pattern"}
POLICY_FIELDS = (
    STRING_LIST_FIELDS
    | STRING_MAP_FIELDS
    | PATTERN_FIELDS
    | {
        "max_length",
        "mesh_categories",
        "name_rules",
        "suffix_type_rules",
    }
)
MESH_CATEGORY_FIELDS = {"collision_like", "unknown_helper_like", "deep_collision_like"}
STUDIO_DEFAULT = json.loads(files("usd_scene_audit").joinpath("studio-default.json").read_text(encoding="utf-8"))


@dataclass(frozen=True)
class NameRule:
    """One studio-specific name pattern and its associated finding."""

    pattern: re.Pattern[str]
    code: str
    message: str | None = None
    require_parent_prefix: bool = False


@dataclass(frozen=True)
class MeshCategoryPatterns:
    """Patterns tested against the name, path, and deep-name check respectively."""

    collision_like: tuple[re.Pattern[str], ...]
    unknown_helper_like: tuple[re.Pattern[str], ...]
    deep_collision_like: tuple[re.Pattern[str], ...]


def compile_name_rules(policy: dict) -> tuple[NameRule, ...]:
    """Resolve an explicit name-rule list or use the packaged studio preset."""
    if "name_rules" in policy:
        return tuple(
            NameRule(
                re.compile(rule["pattern"]),
                f"naming_policy:{rule['code']}",
                rule["message"],
                rule.get("require_parent_prefix", False),
            )
            for rule in policy["name_rules"]
        )
    return DEFAULT_NAME_RULES


def compile_mesh_categories(policy: dict) -> MeshCategoryPatterns:
    """Override only the category pattern lists present in a custom policy."""
    if "mesh_categories" not in policy:
        return DEFAULT_MESH_CATEGORIES
    return MeshCategoryPatterns(
        **{
            category: tuple(re.compile(pattern) for pattern in patterns)
            for category, patterns in (STUDIO_DEFAULT["mesh_categories"] | policy["mesh_categories"]).items()
        }
    )


DEFAULT_NAME_RULES = tuple(
    NameRule(re.compile(rule["pattern"]), rule["code"], require_parent_prefix=rule.get("require_parent_prefix", False))
    for rule in STUDIO_DEFAULT["name_rules"]
)
DEFAULT_MESH_CATEGORIES = MeshCategoryPatterns(
    **{
        category: tuple(re.compile(pattern) for pattern in patterns)
        for category, patterns in STUDIO_DEFAULT["mesh_categories"].items()
    }
)


def is_string_list(value) -> bool:
    """Return whether value is a list containing only strings."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def validate_pattern(field: str, pattern) -> None:
    """Check a configured regular expression and identify the field on error."""
    if not isinstance(pattern, str):
        raise ValueError(f"naming policy {field} must be a string")
    try:
        re.compile(pattern)
    except (re.error, OverflowError) as exc:
        raise ValueError(f"naming policy {field} has an invalid regular expression: {exc}") from exc


def validate_name_rules(rules) -> None:
    """Check custom finding regexes, identifiers, messages and optional scope."""
    if not isinstance(rules, list):
        raise ValueError("naming policy name_rules must be a list of rule objects")
    required = {"pattern", "code", "message"}
    codes = set()
    for index, rule in enumerate(rules):
        field = f"name_rules[{index}]"
        if not isinstance(rule, dict) or not required <= rule.keys() <= required | {"require_parent_prefix"}:
            raise ValueError(f"naming policy {field} requires pattern, code, and message")
        validate_pattern(f"{field}.pattern", rule["pattern"])
        code = rule["code"]
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", code):
            raise ValueError(f"naming policy {field}.code must contain only letters, digits, underscores, or hyphens")
        if code in codes:
            raise ValueError(f"naming policy {field}.code duplicates {code!r}")
        codes.add(code)
        if not isinstance(rule["message"], str) or not rule["message"].strip():
            raise ValueError(f"naming policy {field}.message must be a nonempty string")
        if "require_parent_prefix" in rule and not isinstance(rule["require_parent_prefix"], bool):
            raise ValueError(f"naming policy {field}.require_parent_prefix must be a boolean")


def validate_naming_policy(policy) -> dict:
    """Check a JSON decoded or inline naming policy for unsupported values."""
    if not isinstance(policy, dict):
        raise ValueError("Naming policy must be an object")
    if not all(isinstance(key, str) for key in policy):
        raise ValueError("Naming policy keys must be strings")
    unknown_keys = policy.keys() - POLICY_FIELDS
    if unknown_keys:
        raise ValueError(f"Unsupported naming policy keys: {', '.join(sorted(unknown_keys))}")

    for field in sorted(policy.keys() & PATTERN_FIELDS):
        validate_pattern(field, policy[field])
    if "max_length" in policy and (type(policy["max_length"]) is not int or policy["max_length"] < 1):
        raise ValueError("naming policy max_length must be a positive integer")
    for field in sorted(policy.keys() & STRING_LIST_FIELDS):
        if not is_string_list(policy[field]):
            raise ValueError(f"naming policy {field} must be a list of strings")
    for field in sorted(policy.keys() & STRING_MAP_FIELDS):
        values = policy[field]
        if not isinstance(values, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in values.items()
        ):
            raise ValueError(f"naming policy {field} must map strings to strings")
    if "suffix_type_rules" in policy:
        values = policy["suffix_type_rules"]
        if not isinstance(values, dict) or not all(
            isinstance(key, str) and is_string_list(value) for key, value in values.items()
        ):
            raise ValueError("naming policy suffix_type_rules must map suffix strings to lists of type strings")

    if "name_rules" in policy:
        validate_name_rules(policy["name_rules"])
    if "mesh_categories" in policy:
        categories = policy["mesh_categories"]
        if not isinstance(categories, dict) or categories.keys() - MESH_CATEGORY_FIELDS:
            raise ValueError(
                "naming policy mesh_categories supports collision_like, unknown_helper_like, and deep_collision_like"
            )
        for field, values in categories.items():
            if not is_string_list(values):
                raise ValueError(f"naming policy mesh_categories.{field} must be a list of regex strings")
            for index, pattern in enumerate(values):
                validate_pattern(f"mesh_categories.{field}[{index}]", pattern)
    return policy


def load_naming_policy(path: Path) -> dict:
    """Read a UTF-8 JSON naming policy and validate its fields."""
    try:
        policy = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Could not read naming policy {path}: {exc}") from exc
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid naming policy JSON in {path}: {exc}") from exc
    return validate_naming_policy(policy)
