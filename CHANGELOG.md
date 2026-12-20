# Changelog

## Unreleased

### Added

- Audit a folder of USD assets with `usd-audit scene --directory` and trace each finding to its stage.
- Scene reports include authored stage metadata, payloads, variants, and MaterialX surface outputs.
- Geometry can use multiple mesh workers with `--jobs`. Reports retain traversal order and shared face-cache statistics.

- `usd-audit` runs geometry, names, scene, or all audits. The combined command shares one stage open. All commands support summary, JSON, SARIF, Markdown, and CSV output.
- Reports identify the tool, schema, and OpenUSD versions. The shared finding model supports code filters, severity gates, and baseline comparisons.
- `.usd-audit.toml` provides stage-relative config discovery, overridable defaults, and reviewable finding suppressions. JSON naming policies now cover text lint and studio-specific naming and mesh category rules.
- Reports capture OpenUSD diagnostics and validator results, with traversal counts for inactive prims and unloaded payloads.
- Geometry checks cover subdivision creases and corners, hole and subset indices, point instancers, points, curves, and opt-in time sampling.
- Scene checks compare shader readers against primvars on bound meshes and resolve numeric texture tiles for `<UDIM>` and `%04d` patterns.
- CI runs tests on Linux, macOS, and Windows under Python 3.10–3.13, with lint, formatting, lockfile, and coverage checks.
- Geometry: `points_wrong_type`, `face_vertex_counts_wrong_type`, `face_vertex_indices_wrong_type`, `normals_wrong_type`, and `extent_wrong_type` findings for attributes authored with a value type the checks cannot use. They replace crashes and silently truncated indices ([#48](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/48)).
- Geometry: `unaudited_mesh_count`. A check that raises now costs only its own findings and is reported in `check_errors`; the rest of the mesh's record is kept.
- Scene: exact `naming.case_collision_count`, `naming.duplicate_sibling_count`, `materials.direct_binding_targets_missing_count`, and `materials.direct_binding_targets_not_material_count` next to their capped example lists ([#47](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/47)).
- Python API: `geometry.MeshCheckSettings` and the `DEFAULT_*` constants shared by `analyze()` and the CLI.

### Changed

- Geometry counts scalar primvars as one value and validates authored empty index arrays.
- Naming policies reject malformed types and regexes before the audit begins, with a field-specific CLI error.
- Reports are identical across runs. Prims inside instancing prototypes are reported at the path of their first instance instead of `/__Prototype_N/...`, whose numbering changes on every open ([#49](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/49)).
- Scene: a valid `material:binding:collection:*` relationship no longer reports its collection as a missing binding target.
- Scene: the asset walk now finds asset paths in `asset[]` values and inside variants, selected or not, and no longer reports references a layer deletes or only reorders ([#55](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/55)).
- `names_hierarchy`: case-collision and duplicate-sibling counts are no longer capped at 80 ([#37](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/37)).
- `MeshCheckSettings` rejects negative or non-finite thresholds, and `analyze()` validates them before opening the stage.
- Requesting the Numba engine without Numba installed raises instead of silently reporting no repeated-vertex or zero-area findings.
- Geometry: missing, empty, or unusable `points`, `faceVertexCounts`, or `faceVertexIndices` are reported once. Checks that compare against them are skipped instead of reporting every index as out of range and every primvar as the wrong length ([#54](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/54)).

### Deprecated

- The standalone benchmark and audit executables `usd-geometry-audit`, `usd-names-hierarchy-audit`, and `usd-scene-audit` emit a notice directing callers to `usd-audit geometry`, `usd-audit names`, or `usd-audit scene`.
- Passing options positionally to `geometry.analyze()`, `geometry.mesh_record()`, or `geometry.analyze_face_geometry()`. These calls still work and emit a `DeprecationWarning`. Pass options by keyword; for `mesh_record()`, group thresholds with `settings=MeshCheckSettings(...)`. Positional options will stop working in the next major release.
