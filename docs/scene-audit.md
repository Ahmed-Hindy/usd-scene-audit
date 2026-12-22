# Scene audit

Run this audit to review a composed stage's material assignments, shader inputs,
prim inventory, and authored dependencies.

```sh
uv --system-certs run usd-audit scene tests/fixtures/assets_missing_texture.usda --json-out usd_scene_audit.json
```

## Audit a directory

```sh
uv --system-certs run usd-audit scene --directory "Assets" --json-out package.json
```

The audit searches subfolders for stages named after their parent folder, such as
`Chair/Chair.usda`. If it finds any, it audits only those entry points across
the entire tree. Matching ignores case and prefers `.usd`, then `.usda`, `.usdc`,
and `.usdz` when a folder has several matches. If none match, it audits every
USD file, including individual layers.

One configuration applies to the whole directory. The report includes per-stage
results and counts shared textures once by identifier. If a stage fails to open,
the command keeps the other results and exits with code 2. Baseline comparisons
require a single stage.

## Composition and materials

Each stage report records its default prim, authored units and up axis, root
sublayers, payloads, and variant selections. Material counts distinguish
MaterialX and other render contexts from the universal surface output.

## Materials and shader inputs

The audit inventories materials and shaders, checks material surface outputs,
and computes material bindings for meshes and `UsdGeomSubset` prims. A mesh can
receive material coverage through its subsets. Binding coverage and usage
include all-purpose, preview and full materials. A separate count records meshes
without either a mesh or subset material, and unused materials remain visible in
the report.

Direct-binding checks flag missing targets and prim targets with the wrong type.
For a collection binding, the collection target and material target have
different roles, so the checker verifies the collection exists and tests the
material target as a `UsdShade.Material`. A relationship with two bad targets
contributes two findings.

For connected USD Preview Surface and related shader networks, the audit follows
`UsdPrimvarReader_*` nodes from bound materials to the primvars available on the
mesh. It follows inherited primvars and inspects material bindings for preview and
full material purposes. Findings can include the mesh, material, shader, and
required primvar. An unconnected `UsdUVTexture.inputs:st` uses a constant
coordinate. A UV primvar authored on a mesh with a core preview graph that has
no primvar reader can appear as an informational finding.

## Authored assets and textures

The audit examines authored asset paths in used layers and checks attributes,
time samples, lists, dictionaries, references, payloads, and variant content.
Asset values inside a variant are checked even when another variant is selected.
Reference list entries that only delete or reorder an existing target are
excluded from the dependency count.

OpenUSD's asset resolver (`Ar`) uses the stage's resolver context. Run the audit
in the same environment your DCC or publishing process uses, including resolver
plugins and search paths. A bare relative path such as `tex/color.exr` is a USD
search path. An explicitly relative path such as `./tex/color.exr` anchors to its
authoring layer. The same resolver handles paths into USD packages.

| Status | How to interpret it |
|---|---|
| Resolved | OpenUSD found the authored asset or at least one valid tile in the set. |
| Missing | An authored asset that the resolver could check failed to resolve. |
| Unverifiable | A variable sequence or resolver scheme remains unresolved in the current context. Inspect it with the intended renderer or resolver. |

The texture section identifies common image extensions and counts authored and
unique texture paths. The UDIM audit checks numeric tile files for `<UDIM>` and
`%04d` patterns. When it finds a sparse set, numerical gaps between the lowest
and highest resolved tiles are informational. A `<UDIM>` or `%04d` pattern
without a resolved tile appears under unverifiable assets and textures.

`authored_asset_count` counts authored references per layer. Missing and
unverifiable counts group occurrences by resolver identifier. Consult the exact
counts when example lists are capped. `texture_paths` and
`udim_tile_coverage_gaps` provide more context for texture triage.

## Composition and names

The report records the default prim, stage units and up axis, used layers,
prim types, and prototype coverage. It includes OpenUSD composition diagnostics
and reports loaded and unloaded payload coverage. Use `--include-inactive` to
inspect accessible inactive prims or `--load-none` to inventory unloaded payloads.

The `structure_findings` list covers model kinds, component nesting, purpose,
visibility and differences in authored linear units. For a unit disagreement,
compare the two layer identifiers and their meters-per-unit values before
rescaling any geometry. See the [check reference](check-reference.md) for
the conditions and remedies.

The scene naming pass checks repeated underscores, suspicious identifier
characters, and case-colliding sibling groups. Enable a project prefix convention
with `--prefix-style-pattern`. Use the names and hierarchy audit for a full naming
policy and hierarchy report. [Names and hierarchy audit](names-hierarchy-audit.md)

## Reading the report

`materials` contains exact coverage and target counts with bounded examples.
`assets` records resolver outcomes, texture counts, and tile coverage.
`findings` contains the reportable checks and acts as the input to filters,
baselines, and the exit gate. [Check reference](check-reference.md) ·
[Report schema](report-schema.md)
