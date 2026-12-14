# USD Scene Audit

Audit composed OpenUSD stages for geometry defects, naming and hierarchy
problems, material bindings, and authored asset references. The audits include
instance prototypes so shared geometry is checked once.

## Installation

```sh
uv --system-certs sync
uv --system-certs run usd-audit all tests/fixtures/clean_all_domains.usda
```

Install the optional Numba engine with `uv --system-certs sync --extra numba`
when the audit spends significant time on exact mesh face checks.

The examples use paths relative to the repository root. On Windows, PowerShell
also accepts these paths. Quote paths with spaces, such as
`"C:\Assets\OpenChessSet\chess_set.usda"`.

## Commands

| Command | What it checks | Guide |
|---|---|---|
| `usd-audit geometry` | Mesh topology, points, normals, primvars, extents, transforms, subdivision, subsets, and supported non-mesh geometry | [Geometry audit](docs/geometry-audit.md) |
| `usd-audit names` | Prim names, sibling collisions, hierarchy structure, project naming conventions, and optional metadata text | [Names and hierarchy audit](docs/names-hierarchy-audit.md) |
| `usd-audit scene` | Stage composition, authored assets and texture patterns, material coverage, and shader primvar requirements | [Scene audit](docs/scene-audit.md) |
| `usd-audit all` | All three audits using one composed stage and one summary | [Report schema](docs/report-schema.md) |

```sh
uv --system-certs run usd-audit geometry tests/fixtures/static_mesh_out_of_range_indices.usda
uv --system-certs run usd-audit names tests/fixtures/golden_corpus/naming.usda
uv --system-certs run usd-audit scene tests/fixtures/assets_missing_texture.usda
```

The older commands `usd-geometry-audit`, `usd-names-hierarchy-audit`, and
`usd-scene-audit` map to the corresponding subcommands and emit a deprecation
notice. The legacy scene and names commands keep JSON as the default stdout
format. Use `--format summary` for console output. The USD Working Group's OpenChessSet is a larger example with referenced
geometry and MaterialX assets.
[OpenChessSet](https://github.com/usd-wg/assets/tree/main/full_assets/OpenChessSet)

## Reports and CI

The default console summary groups findings by severity and code. Select
`--format json`, `--format sarif`, `--format markdown`, or `--format csv` for stdout.
Use `--json-out` to save the full JSON report alongside any console output.

```sh
uv --system-certs run usd-audit all tests/fixtures/clean_all_domains.usda --json-out usd_audit.json
```

Use `--only CODE` or `--ignore CODE` to select findings by code. Repeat the flags
to select multiple codes. Each finding carries a severity, a prim path when one
is available, a message, and an occurrence count. The check reference describes
the built-in codes and their remedies. [Check reference](docs/check-reference.md)

Use `--fail-on serious` to gate error-level findings and `--fail-on any` to gate
every severity. `--fail-threshold N` allows up to N matching occurrences.
The default policy `--fail-on never` allows any number of findings.

| Exit code | Meaning |
|---|---|
| 0 | Audit completed within the selected threshold |
| 1 | Findings exceeded the selected threshold |
| 2 | Invalid input, an unopenable stage, or an audit execution error |

```sh
uv --system-certs run usd-audit all tests/fixtures/clean_all_domains.usda --write-baseline usd_audit_baseline.json
uv --system-certs run usd-audit all tests/fixtures/clean_all_domains.usda --baseline usd_audit_baseline.json --fail-on serious
```

A baseline limits the actionable report and exit gate to new finding identities.
The report also counts fixed and unchanged identities. Shared thresholds, naming
policies, and reviewed exceptions can live in `.usd-audit.toml`.
[Audit configuration](docs/configuration.md)

Every run records OpenUSD diagnostics and validator results. The
`--skip-builtin-validators` switch runs the project's checks alone. By default,
payloads load during the audit. Use `--load-none` for a composition inventory with
payloads unloaded and `--include-inactive` to check inactive prims accessible to
OpenUSD. The report records traversal coverage.

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)
