# USD Scene Audit

Find broken mesh data, missing textures, and naming or material issues before publishing an OpenUSD scene. The command-line tool also checks geometry shared by instances.

## Run your first audit

Use Python 3.10+ and [uv](https://docs.astral.sh/uv/). Clone the repository and try the included sample scene.

```sh
git clone https://github.com/Ahmed-Hindy/usd-scene-audit.git
cd usd-scene-audit
uv --system-certs sync --locked
uv --system-certs run usd-audit all tests/fixtures/clean_all_domains.usda
```

The sample should report **1 mesh, 5 prims, 1 material, and 0 findings**. To check your own scene and save a report, replace `scene.usda` with your file path.

```sh
uv --system-certs run usd-audit all "scene.usda" --json-out report.json
```

Using the [v1.0.0 release](https://github.com/Ahmed-Hindy/usd-scene-audit/releases/tag/v1.0.0)? It ships [three separate commands](https://github.com/Ahmed-Hindy/usd-scene-audit/tree/v1.0.0#commands). The combined `usd-audit` command is available on `main`.

## Choose what to check

Keep `all` to run every audit, or replace it with one of these commands.

| Command | What it checks |
| --- | --- |
| [`geometry`](docs/geometry-audit.md) | Mesh topology, normals, primvars, bounds, and transforms |
| [`names`](docs/names-hierarchy-audit.md) | Prim names, hierarchy, and studio naming rules |
| [`scene`](docs/scene-audit.md) | Missing assets, texture paths, composition, and material bindings |

For a folder of assets, run `uv --system-certs run usd-audit scene --directory "Assets" --json-out package.json`. See [how the audit selects stages](docs/scene-audit.md#audit-a-directory).

The summary groups findings by severity and code. Look up a code in the [check reference](docs/check-reference.md) for suggested fixes.

## Catch new errors in CI

Save a baseline before editing the scene. Run the second command after your changes.

```sh
uv --system-certs run usd-audit all "scene.usda" --write-baseline baseline.json
uv --system-certs run usd-audit all "scene.usda" --baseline baseline.json --fail-on serious
```

The comparison counts new, fixed, and unchanged findings. With these options, new errors return exit code `1`. A successful check returns `0`, and invalid input or a failed run returns `2`.

[Configuration](docs/configuration.md) · [Report formats](docs/report-schema.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)
