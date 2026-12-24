# USD Scene Audit

A command-line linter for OpenUSD scenes. It finds broken meshes, missing textures, bad naming, and unbound materials before you publish.

| Audit | Checks |
| --- | --- |
| [`geometry`](docs/geometry-audit.md) | Mesh topology, normals, primvars, bounds, transforms |
| [`names`](docs/names-hierarchy-audit.md) | Prim names, hierarchy, studio naming policy |
| [`scene`](docs/scene-audit.md) | Missing assets/textures, composition, material bindings |

## Quick start

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/Ahmed-Hindy/usd-scene-audit.git && cd usd-scene-audit
uv sync --locked
uv run usd-audit all tests/fixtures/clean_all_domains.usda        # expect 0 findings
uv run usd-audit all scene.usda --json-out report.json            # your scene
uv run usd-audit scene --directory Assets --json-out package.json # a folder
```

Replace `all` with `geometry`, `names`, or `scene` to run one audit. Each finding has a code and severity; the [check reference](docs/check-reference.md) explains how to fix it.

## More

[CI gating](docs/ci-gating.md) · [Architecture](docs/architecture.md) · [Configuration](docs/configuration.md) · [Report schema](docs/report-schema.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)
