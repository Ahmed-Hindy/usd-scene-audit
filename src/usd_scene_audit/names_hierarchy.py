"""Focused OpenUSD naming and hierarchy audit for a composed stage."""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path

from pxr import Usd, UsdGeom, UsdShade

from usd_scene_audit.common import (
    BASE_CONTAINER_NAMES,
    MAX_EXAMPLES,
    CheckErrorLog,
    add_example,
    normalized_path,
    prims_with_prototypes,
)
from usd_scene_audit.findings import Finding
from usd_scene_audit.reporting import AuditRun, stage_audit
from usd_scene_audit.naming_policy import (
    DEFAULT_MESH_CATEGORIES,
    DEFAULT_NAME_RULES,
    MeshCategoryPatterns,
    NameRule,
    compile_mesh_categories,
    compile_name_rules,
    load_naming_policy,
    validate_naming_policy,
)

# Records one name oddity: (oddity key, normalized prim path).
NoteOddity = Callable[[str, str], None]
ReportFinding = Callable[[str, str, str], None]
CONTAINER_NAMES = BASE_CONTAINER_NAMES
KNOWN_ALLOWED = {"__class__"} | CONTAINER_NAMES


def note_oddity(report: dict, oddity_counts: Counter[str], key: str, value: str) -> None:
    """Count an oddity and keep a bounded example."""
    oddity_counts[key] += 1
    add_example(report["name_oddities"][key], value)


def is_internal_generated(name: str) -> bool:
    """Return true for OpenUSD-generated prototype/class prims."""
    return name.startswith("__Prototype_") or name == "__class__"


def is_prefix_style_name(name: str, prefix_style_re: re.Pattern[str]) -> bool:
    """Return true for a loose vendor/package prefix naming convention."""
    if name in KNOWN_ALLOWED or is_internal_generated(name):
        return True
    return bool(prefix_style_re.fullmatch(name))


def new_report(stage_path: Path, stage: Usd.Stage, prims: list[Usd.Prim], prefix_style_pattern: str | None) -> dict:
    """Return the report skeleton, with every count at zero and every list empty."""
    return {
        "stage": str(stage_path),
        "default_prim": str(stage.GetDefaultPrim().GetPath()) if stage.GetDefaultPrim() else None,
        "prototype_count": len(stage.GetPrototypes()),
        "total_prims_including_prototypes": len(prims),
        "type_counts": {},
        "name_oddities": defaultdict(list),
        "naming_policy": {
            "prefix_style": {
                "enabled": bool(prefix_style_pattern),
                "pattern": prefix_style_pattern,
            },
        },
        "name_counts": {},
        "hierarchy": {
            "max_depth": 0,
            "max_depth_examples": [],
            "single_child_chain_count": 0,
            "single_child_chain_examples": [],
            "leaf_scope_count": 0,
            "leaf_scope_examples": [],
            "empty_scope_count": 0,
            "empty_scope_examples": [],
            "same_name_parent_child_count": 0,
            "same_name_parent_child_examples": [],
            "xform_mesh_same_name_count": 0,
            "xform_mesh_same_name_examples": [],
            "mesh_with_mesh_child_count": 0,
            "mesh_with_mesh_child_examples": [],
            "mesh_parent_type_counts": {},
            "deep_collision_like_mesh_count": 0,
            "deep_collision_like_mesh_examples": [],
        },
        "check_errors": {"count": 0, "examples": []},
        "elapsed_seconds": None,
    }


def note_hierarchy(hierarchy: dict, key: str, example: str, note: NoteOddity) -> None:
    """Count a hierarchy finding and keep a bounded example."""
    hierarchy[f"{key}_count"] += 1
    add_example(hierarchy[f"{key}_examples"], example)
    note(key, example)


def valid_parent(prim: Usd.Prim) -> Usd.Prim | None:
    """Return the prim's parent, or None at the pseudo-root boundary."""
    parent = prim.GetParent()
    return parent if parent and parent.IsValid() else None


def check_name(
    name: str,
    parent_name: str,
    norm_path: str,
    note: NoteOddity,
    prefix_style_re: re.Pattern[str] | None,
    name_rules: tuple[NameRule, ...] = DEFAULT_NAME_RULES,
) -> None:
    """Note naming-convention oddities for one prim name."""
    if prefix_style_re and not is_prefix_style_name(name, prefix_style_re):
        note("non_prefix_style", norm_path)
    if name.endswith("_"):
        note("trailing_underscore", norm_path)
    for rule in name_rules:
        if rule.require_parent_prefix and (not parent_name or not name.startswith(parent_name + "_")):
            continue
        if rule.pattern.search(name):
            note(rule.code, f"{norm_path}: {rule.message}" if rule.message else norm_path)


def check_convention(
    prim: Usd.Prim,
    norm_path: str,
    note: NoteOddity,
    policy: dict,
) -> None:
    """Apply configured rules to the prim's authored name."""
    name = prim.GetName()
    if name in policy.get("name_exceptions", ()):
        return
    pattern = policy.get("name_pattern")
    if pattern is not None and not re.fullmatch(pattern, name):
        note("policy_name_pattern", norm_path)
    if "max_length" in policy and len(name) > policy["max_length"]:
        note("policy_name_too_long", norm_path)

    tokens = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|_|$)|[A-Z]?[a-z]+|\d+", name)
    banned = {token.casefold() for token in policy.get("banned_tokens", ())}
    preferred = {key.casefold(): value for key, value in policy.get("preferred_terms", {}).items()}
    for token in tokens:
        folded = token.casefold()
        if folded in banned:
            note("policy_banned_token", f"{norm_path}: {token}")
        if folded in preferred and token != preferred[folded]:
            note("policy_preferred_term", f"{norm_path}: {token} -> {preferred[folded]}")

    type_name = prim.GetTypeName()
    for suffix, allowed_types in policy.get("suffix_type_rules", {}).items():
        if name.endswith(suffix) and type_name not in allowed_types:
            note(
                "policy_suffix_type",
                f"{norm_path}: {suffix} requires {', '.join(allowed_types)} (found {type_name})",
            )


def check_metadata_text(
    prim: Usd.Prim,
    norm_path: str,
    note: NoteOddity,
    allowed_terms: set[str],
    replacements: dict[str, str],
) -> None:
    """Check human-facing prim metadata for common writing mistakes."""
    for field, value in (("documentation", prim.GetDocumentation()), ("displayName", prim.GetDisplayName())):
        if not value:
            continue
        label = f"{norm_path} ({field})"
        if re.search(r"\s{2,}", value):
            note("text_repeated_whitespace", label)
        if re.search(r"\b([A-Za-z]+)\s+\1\b", value, flags=re.IGNORECASE):
            note("text_repeated_word", label)
        if len(value.split()) >= 3 and re.match(r"^[a-z]", value):
            note("text_lowercase_sentence_start", label)
        for typo, suggestion in replacements.items():
            if typo not in allowed_terms and re.search(rf"\b{re.escape(typo)}\b", value, flags=re.IGNORECASE):
                note("text_possible_spelling", f"{label}: {typo} -> {suggestion}")


def record_depth(hierarchy: dict, depth: int, norm_path: str) -> None:
    """Track the deepest prim paths seen so far."""
    if depth > hierarchy["max_depth"]:
        hierarchy["max_depth"] = depth
        hierarchy["max_depth_examples"] = [norm_path]
    elif depth == hierarchy["max_depth"]:
        add_example(hierarchy["max_depth_examples"], norm_path, 10)


def check_scope_and_chain(prim: Usd.Prim, name: str, norm_path: str, hierarchy: dict, note: NoteOddity) -> None:
    """Note empty or leaf Scopes and single-child chains that repeat the parent name."""
    children = list(prim.GetChildren())
    if prim.GetTypeName() == "Scope" and not children:
        note_hierarchy(hierarchy, "leaf_scope", norm_path, note)
        if not prim.HasAuthoredReferences() and not prim.HasPayload():
            note_hierarchy(hierarchy, "empty_scope", norm_path, note)

    if len(children) == 1 and not prim.IsA(UsdGeom.Mesh) and not prim.IsA(UsdShade.Material):
        child_name = children[0].GetName()
        if child_name == name or child_name.startswith(name):
            note_hierarchy(hierarchy, "single_child_chain", f"{norm_path} -> {child_name}", note)


def check_mesh_placement(
    prim: Usd.Prim,
    name: str,
    norm_path: str,
    parent: Usd.Prim | None,
    depth: int,
    hierarchy: dict,
    mesh_categories: MeshCategoryPatterns,
    note: NoteOddity,
) -> None:
    """Note meshes whose parent or depth suggests a hierarchy mistake."""
    parent_type = (parent.GetTypeName() if parent else "<none>") or "<untyped>"
    parent_types = hierarchy["mesh_parent_type_counts"]
    parent_types[parent_type] = parent_types.get(parent_type, 0) + 1
    if parent and parent.GetName() == name and parent.GetTypeName() == "Xform":
        note_hierarchy(hierarchy, "xform_mesh_same_name", norm_path, note)
    if parent and parent.IsA(UsdGeom.Mesh):
        note_hierarchy(hierarchy, "mesh_with_mesh_child", norm_path, note)
    if depth >= 5 and any(pattern.search(name) for pattern in mesh_categories.deep_collision_like):
        note_hierarchy(hierarchy, "deep_collision_like_mesh", norm_path, note)


def check_prim(
    prim: Usd.Prim,
    report: dict,
    note: NoteOddity,
    prefix_style_re: re.Pattern[str] | None,
    note_group: NoteOddity,
    *,
    name_rules: tuple[NameRule, ...] = DEFAULT_NAME_RULES,
    mesh_categories: MeshCategoryPatterns = DEFAULT_MESH_CATEGORIES,
) -> None:
    """Run every per-prim naming and hierarchy check."""
    path = str(prim.GetPath())
    norm_path = normalized_path(path)
    name = prim.GetName()
    parent = valid_parent(prim)
    hierarchy = report["hierarchy"]

    depth = len([part for part in path.split("/") if part])
    record_depth(hierarchy, depth, norm_path)
    check_name(name, parent.GetName() if parent else "", norm_path, note, prefix_style_re, name_rules)
    if parent and parent.GetName() == name and not is_internal_generated(parent.GetName()):
        note_hierarchy(hierarchy, "same_name_parent_child", norm_path, note_group)
    check_scope_and_chain(prim, name, norm_path, hierarchy, note_group)
    if prim.IsA(UsdGeom.Mesh):
        check_mesh_placement(prim, name, norm_path, parent, depth, hierarchy, mesh_categories, note_group)


def sibling_oddities(
    parent_child_names: dict[str, list[str]], oddity_counts: Counter[str], findings: list[Finding], run: AuditRun,
) -> tuple[list, list]:
    """Return (duplicate sibling examples, case collision examples), counting every group.

    These two counts are one per colliding sibling group, not one per prim
    (unlike note_oddity()), so each count pairs with one example string. Counts
    are exact; only the example lists are capped.
    """
    duplicate_sibling_examples: list[str] = []
    case_collision_examples: list[str] = []
    for parent_path, child_names in parent_child_names.items():
        by_lower: dict[str, set[str]] = defaultdict(set)
        for child_name in child_names:
            by_lower[child_name.lower()].add(child_name)
        for key, variants in by_lower.items():
            if len(variants) > 1:
                oddity_counts["case_collision_names"] += 1
                findings.append(Finding.create(
                    "case_collision_names", "names", run.paths.stable(parent_path),
                    identity=key, data={"names": sorted(variants)},
                ))
                if len(case_collision_examples) < MAX_EXAMPLES:
                    case_collision_examples.append(f"{normalized_path(parent_path)}: {', '.join(sorted(variants))}")
        # Sdf/Usd disallows true duplicate siblings, but keep the check for completeness.
        for child_name, count in Counter(child_names).items():
            if count > 1:
                oddity_counts["duplicate_sibling_names"] += 1
                findings.append(Finding.create(
                    "duplicate_sibling_names", "names", run.paths.stable(parent_path),
                    identity=child_name, data={"name": child_name, "siblings": count},
                ))
                if len(duplicate_sibling_examples) < MAX_EXAMPLES:
                    duplicate_sibling_examples.append(f"{normalized_path(parent_path)}/{child_name} x{count}")
    return duplicate_sibling_examples, case_collision_examples


@stage_audit
def analyze(
    stage_path: Path,
    prefix_style_pattern: str | None = None,
    *,
    naming_policy: dict | None = None,
    text_lint: bool = False,
    text_allowed_terms: set[str] | None = None,
    on_finding: ReportFinding | None = None,
    _run: AuditRun,
) -> dict:
    """Audit names and hierarchy while ignoring material reference resolution."""
    started = time.perf_counter()
    # No check in this module catches broadly today. The block is still reported
    # so all three audits expose the same contract and a gate can read one key.
    error_log = CheckErrorLog()
    policy = validate_naming_policy(naming_policy) if naming_policy is not None else {}
    if prefix_style_pattern is None:
        prefix_style_pattern = policy.get("prefix_style_pattern")
    prefix_style_re = re.compile(prefix_style_pattern) if prefix_style_pattern else None
    exempt_types = set(policy.get("prefix_style_exempt_types", ()))
    name_rules = compile_name_rules(policy)
    mesh_categories = compile_mesh_categories(policy)
    allowed_terms = {term.casefold() for term in (*policy.get("allowed_text_terms", ()), *(text_allowed_terms or ()))}
    replacements = {key.casefold(): value for key, value in policy.get("text_replacements", {}).items()}
    stage = _run.stage

    prims, _prototype_count = _run.inventory or prims_with_prototypes(stage)
    report = new_report(stage_path, stage, prims, prefix_style_pattern)
    if naming_policy is not None:
        report["naming_policy"]["convention"] = policy
    if exempt_types:
        report["naming_policy"]["prefix_style"]["exempt_types"] = sorted(exempt_types)
    if text_lint:
        report["naming_policy"]["text_lint"] = {"enabled": True, "allowed_terms": sorted(allowed_terms)}
    type_counts: Counter[str] = Counter()
    name_counts: Counter[str] = Counter()
    oddity_counts: Counter[str] = Counter()
    parent_child_names: dict[str, list[str]] = defaultdict(list)
    findings: list[Finding] = []

    for prim in prims:
        name = prim.GetName()
        type_counts[prim.GetTypeName() or "<untyped>"] += 1
        name_counts[name] += 1
        parent = valid_parent(prim)
        if parent:
            parent_child_names[str(parent.GetPath())].append(name)
        if is_internal_generated(name):
            continue

        path = _run.paths.stable(str(prim.GetPath()))
        norm_path = normalized_path(str(prim.GetPath()))

        def note(key: str, value: str) -> None:
            note_oddity(report, oddity_counts, key, value)
            findings.append(Finding.create(key, "names", path, data={"example": value}))
            if on_finding is not None:
                on_finding(key, norm_path, value)

        def note_group(key: str, value: str) -> None:
            findings.append(Finding.create(key, "names", path, data={"example": value}))

        check_prim(
            prim,
            report,
            note,
            None if prim.GetTypeName() in exempt_types else prefix_style_re,
            note_group,
            name_rules=name_rules,
            mesh_categories=mesh_categories,
        )
        if policy:
            check_convention(prim, norm_path, note, policy)
        if text_lint:
            check_metadata_text(prim, norm_path, note, allowed_terms, replacements)

    duplicate_sibling_examples, case_collision_examples = sibling_oddities(parent_child_names, oddity_counts, findings, _run)
    report["name_oddities"]["duplicate_sibling_names"] = duplicate_sibling_examples
    report["name_oddities"]["case_collision_names"] = case_collision_examples
    report["name_oddity_counts"] = dict(oddity_counts)
    report["type_counts"] = dict(type_counts.most_common())
    report["name_counts"] = {
        name: count
        for name, count in name_counts.most_common()
        if count > 20 and not is_internal_generated(name) and name not in CONTAINER_NAMES
    }
    report["name_oddities"] = dict(report["name_oddities"])
    report["check_errors"] = error_log.as_report()
    report["_findings"] = [finding.as_report() for finding in findings]
    report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", type=Path)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument(
        "--prefix-style-pattern",
        help="Optional regex for vendor/package prefix-style names. Disabled by default.",
    )
    parser.add_argument("--naming-policy", type=Path, help="JSON file containing naming and text rules.")
    parser.add_argument("--text-lint", action="store_true", help="Check documentation and display names.")
    parser.add_argument(
        "--text-allow-term", action="append", help="Exempt a term from text spelling checks. May be repeated."
    )
    args = parser.parse_args()

    if args.prefix_style_pattern:
        try:
            re.compile(args.prefix_style_pattern)
        except re.error as exc:
            parser.error(f"invalid --prefix-style-pattern: {exc}")

    try:
        naming_policy = load_naming_policy(args.naming_policy) if args.naming_policy else None
    except ValueError as exc:
        parser.error(str(exc))
    report = analyze(
        args.stage,
        prefix_style_pattern=args.prefix_style_pattern,
        naming_policy=naming_policy,
        text_lint=args.text_lint,
        text_allowed_terms=set(args.text_allow_term or ()),
    )
    payload = json.dumps(report, indent=2, sort_keys=True)
    if args.json_out:
        args.json_out.write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
