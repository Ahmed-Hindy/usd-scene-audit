# Names and hierarchy audit

Run this audit to review prim names and organization in a composed stage.

```sh
uv --system-certs run usd-audit names tests/fixtures/golden_corpus/naming.usda --json-out usd_names_audit.json
```

## Naming and hierarchy checks

The naming pass checks sibling case collisions, trailing underscores, and the
selected studio rules. It counts one finding per collision group under each
parent. The report tracks frequently repeated names separately.

The hierarchy pass records the deepest prim paths, empty or leaf Scopes,
redundant parent-child names and single-child chains, meshes nested under other
meshes, and deeply nested collision-like meshes. `hierarchy` includes counts and
examples for each check and a breakdown of mesh parent types.

The audit covers instance prototypes. The report uses `/<prototype>/...` in
normalized paths so OpenUSD's generated prototype numbers stay out of comparisons.
Canonical findings can carry representative scene paths for annotations and
prim-path suppressions.

## Optional project conventions

Prefix validation is opt-in. Supply a regular expression that matches the entire
name. The audit exempts known container names and generated internal names.
Scene prefix checks also allow the plural container names `payloads` and `variants`.

```sh
uv --system-certs run usd-audit names tests/fixtures/golden_corpus/naming.usda --prefix-style-pattern 'USD_[A-Z]+_[A-Za-z0-9]+'
```

Provide a JSON policy to set project conventions. You can also load the same
policy through `.usd-audit.toml`. [Audit configuration](configuration.md)

```sh
uv --system-certs run usd-audit names tests/fixtures/golden_corpus/naming.usda --naming-policy docs/naming_policy.example.json --text-lint
```

| Policy key | Purpose |
|---|---|
| `prefix_style_pattern` | Full-match prefix convention. The CLI flag takes precedence. |
| `prefix_style_exempt_types` | List of USD type names exempt from prefix checks. |
| `name_pattern` | Full-match expression for project prim names. |
| `max_length` | Positive integer limit on the name length. |
| `name_exceptions` | Exact names exempt from the full-name regex, length, token, and suffix rules. |
| `banned_tokens` | Tokens to flag, matched case-insensitively. |
| `preferred_terms` | Mapping from spelling or case variants to preferred forms. |
| `suffix_type_rules` | Mapping from name suffixes to lists of permitted USD types. |
| `name_rules` | Replacement list for the bundled studio regex rules. |
| `mesh_categories` | Pattern lists for collision names, helper paths, and deeply nested collision meshes. |
| `text_replacements` | Spelling corrections for documentation and display names. |
| `allowed_text_terms` | Spelling exemptions for text metadata. Repeat `--text-allow-term` for additional exemptions. |

The [bundled studio preset](../src/usd_scene_audit/studio-default.json) preserves
the original typo and collision name checks. Supply `"name_rules": []` to disable
this preset's name rules. A custom rule has a regex `pattern`, a unique `code`,
and a `message`. An optional `require_parent_prefix` boolean limits the rule to
prims whose names begin with their parent name followed by an underscore.
The finding code for a custom rule is `naming_policy:<code>`.

```json
{
  "name_rules": [
    {
      "pattern": "_copy[0-9]*$",
      "code": "temporary_copy",
      "message": "Rename this temporary copy before publishing."
    }
  ]
}
```

Text lint checks `documentation` and `displayName` for repeated words,
repeated whitespace, lowercase sentence starts, and configured spelling
replacements. Enable it with `--text-lint` or the corresponding config option.

## Reading the report

Use `findings` and `finding_summary` for filters, gates, or baselines.
`name_oddity_counts` contains exact totals, and `name_oddities` retains a bounded
sample for each code. `type_counts` and `hierarchy` describe the traversed prims.
See the code meanings and JSON fields in the reference docs.
[Check reference](check-reference.md) · [Report schema](report-schema.md)
