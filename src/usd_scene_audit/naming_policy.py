"""Load and validate studio naming policy data."""

from __future__ import annotations

import json
import re
from pathlib import Path


STRING_LIST_FIELDS = {
    "allowed_text_terms",
    "banned_tokens",
    "name_exceptions",
    "prefix_style_exempt_types",
}
STRING_MAP_FIELDS = {"preferred_terms", "text_replacements"}
PATTERN_FIELDS = {"name_pattern", "prefix_style_pattern"}
POLICY_FIELDS = STRING_LIST_FIELDS | STRING_MAP_FIELDS | PATTERN_FIELDS | {"max_length", "suffix_type_rules"}


def is_string_list(value) -> bool:
    """Return whether value is a list containing only strings."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def validate_pattern(field: str, pattern) -> None:
    """Check a configured regular expression and identify the field on error."""
    if not isinstance(pattern, str):
        raise ValueError(f"naming policy {field} must be a string")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"naming policy {field} has an invalid regular expression: {exc}") from exc


def validate_naming_policy(policy) -> dict:
    """Check a JSON decoded or inline naming policy for unsupported values."""
    if not isinstance(policy, dict):
        raise ValueError("Naming policy must be an object")
    if not all(isinstance(key, str) for key in policy):
        raise ValueError("Naming policy keys must be strings")
    unknown_keys = policy.keys() - POLICY_FIELDS
    if unknown_keys:
        raise ValueError(f"Unsupported naming policy keys: {', '.join(sorted(unknown_keys))}")

    for field in policy.keys() & PATTERN_FIELDS:
        validate_pattern(field, policy[field])
    if "max_length" in policy and (type(policy["max_length"]) is not int or policy["max_length"] < 1):
        raise ValueError("naming policy max_length must be a positive integer")
    for field in policy.keys() & STRING_LIST_FIELDS:
        if not is_string_list(policy[field]):
            raise ValueError(f"naming policy {field} must be a list of strings")
    for field in policy.keys() & STRING_MAP_FIELDS:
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
