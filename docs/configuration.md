# Audit configuration

Save shared settings in `.usd-audit.toml`. The audit searches upward from the
input stage's directory and uses the closest config file. Use `--config PATH` to
select a file explicitly. Command-line flags override settings from the config,
and settings omitted from both use the tool's defaults.

```toml
[audit]
audit_mode = "standard"
geometry_engine = "numpy"
zero_area_epsilon = 1e-12
huge_coord_threshold = 1e6
extent_tolerance = 1e-4
fail_on = "serious"
naming_policy = "naming-policy.json"

[[suppress]]
code = "zero_area_triangles"
paths = ["/World/Collision/**"]
reason = "Collision hulls have intentionally degenerate caps."
```

Use the names `mesh_cache_mode`, `frame`, `prefix_style_pattern`, `text_lint`,
`text_allowed_terms`, `fail_threshold`, `jobs`, `time_samples`, `max_samples`,
`max_displacement_ratio`, `include_inactive`, `load_payloads`, and `skip_builtin_validators` for their
corresponding audit options. Each command applies the settings it supports.
Option keys can also be written at the top level instead of under `[audit]`.

`naming_policy` can reference a JSON file relative to the config's directory.
To define policy rules inline, put the policy fields under
`[audit.naming_policy]`. See the [example policy](naming_policy.example.json)
for supported naming and text rules.

Each suppression needs a reviewable `reason` and at least one selector
(`code` or `paths`). When both are present, the finding must match the exact code
and one of the case-sensitive absolute USD prim-path globs. Use `*` within one
path component and `**` as an entire component for zero or more levels of
descendants. If more than one rule matches, the first rule receives the count.
The report includes suppression counts and reasons.
