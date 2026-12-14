# JSON report schema 2

Archive a full report with `--json-out report.json` or print one with `--format json`.
The versioned format adds a shared findings list and common metadata to the
original domain summaries. Consumers should check `schema_version` before
reading a report and tolerate additional keys. The CLI rejects baselines from
other schema versions.

## Common fields

| Field | Value |
|---|---|
| `stage` | Input stage path |
| `tool_version`, `usd_version` | Installed package and OpenUSD runtime versions as strings |
| `schema_version` | Integer, currently 2 |
| `findings` | Array of actionable findings after CLI selection, suppressions and comparison |
| `finding_summary` | Occurrences summed as `total`, `by_code` and `by_severity` |
| `diagnostics`, `diagnostic_count` | Composition and analysis diagnostics and their count |
| `traversal` | Inactive policy, skipped prim counts, unloaded payload count and paths |
| `phase_timings` | Seconds by phase. Nested and concurrent phases can overlap |
| `cli` | Command, format, code filters and exit policy for CLI runs |
| `configuration`, `suppressions` | When configured, file settings, matched suppression reasons and occurrence counts |
| `baseline` | When comparing, the input path and counts of new, fixed and unchanged identities |

Each finding has a string `code`, emitting `domain`, `severity` (error, warning or
info), `message`, positive occurrence `count` and a check-specific `data` object.
The `prim_path` and `normalized_path` can be null for a layer or stage finding.
A prototype can be represented by its first instance in sorted path order.
The optional `identity` distinguishes subjects such as target paths or assets
that share a code and prim. OpenUSD findings preserve property paths in
`data.sites` and use the owning prim for suppression. Identities include
related sites or the unresolved asset when needed. Refresh baselines created
with earlier versions of this PR to pick up the more specific identities. A mesh with several bad indices can have one
finding with a count greater than one. [Check reference](check-reference.md)

## Domain sections

Standalone reports include the domain fields directly. Combined reports put
them under `audits.geometry`, `audits.names` and `audits.scene`. Each section
has its own `options` and raw summary. The combined list merges shared naming
checks and includes stage diagnostics and built-in validation once.

- [Geometry](geometry-audit.md) includes `mesh_count`, `unaudited_mesh_count`,
  `thresholds`, `time_code`, `mesh_cache`, `summary_counts`, `category_issue_counts`,
  `serious_geometry_failures`, bounded `examples` and rankings. When applicable
  it includes `non_mesh_counts`, `non_mesh_records` and `time_sampling`.
- [Names](names-hierarchy-audit.md) includes `total_prims_including_prototypes`,
  `type_counts`, `naming_policy`, `name_oddity_counts`, bounded `name_oddities`
  and a `hierarchy` object with structural counts and examples.
- [Scene](scene-audit.md) includes `prims`, `naming`, `materials` and `assets`.
  Material coverage, binding targets, shader primvar findings and texture tile
  coverage have separate counts or details in their respective sections.

Use the top-level findings and summary for automation. Domain inventory,
bounded examples, diagnostic counts and individual check summaries describe
the full scan, even when the selected findings are empty. An exception in a
guarded check produces a `check_failed` finding and a `check_errors` record.

## Comparison and validation

The CLI applies code selection, then [suppression rules](configuration.md).
`--write-baseline` saves that selection before comparison. `--baseline`
applies the same filters to previous findings and compares unique combinations
of code, prim path (falling back to normalized path) and identity. Changed
messages, timings or counts alone do not create new identities. The exit
threshold uses occurrences of newly selected findings.

Composition errors come from the stage. Where available, a diagnostic trap
also collects messages on the opening thread. A scoped USD diagnostic delegate
captures worker warnings during each analysis. Repeated warnings with the same
source, severity and message are collapsed. The delegate is process-wide, so
run unrelated USD workloads in separate processes for isolated diagnostics.
Built-in validation uses OpenUSD's
ValidationContext separately. The project consumes installed validators and
keeps its configurable checks local to the run to avoid changing the host
application's global validator registry. A missing context produces an
informational finding. Use `--skip-builtin-validators` to omit this pass.
