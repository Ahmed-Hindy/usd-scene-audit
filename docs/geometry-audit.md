# USD Geometry Audit Details

`usd-audit geometry` is intended for large OpenUSD stages where correctness matters more than a fast shallow scan.

## Mesh Inclusion

The command scans:

- `stage.Traverse()`
- every prim under `stage.GetPrototypes()`

This is important for instanceable USD assets because ordinary traversal sees only the instance prims, not the prototype mesh contents.

Standalone `geometry.analyze()` consumes `iter_prims_with_prototypes` directly
and retains only meshes and supported non-mesh geometry for analysis. The
combined `all` command builds one shared inventory for its three passes.
The [face cache benchmark](#cache-key-benchmark) compares duplicate and unique
inputs against the old key and cache-off runs.

## Indexed primvars

The index attribute must be an integer array of USD type `int[]`. Nonempty
indices into an empty value table produce `primvar_index_out_of_range`. An
authored empty vertex index array on a nonempty mesh produces
`primvar_length_mismatch`. Blocking the index attribute selects unindexed
validation. Both empty cases are covered by
`test_validate_primvars_rejects_empty_indexed_data` in
[the geometry tests](../tests/test_geometry.py).

## Other geometry schemas

The audit also checks `PointInstancer`, `Points`, and curves. Instancer checks cover prototype indices, array lengths, invisible IDs, positions, scales, and orientations. Curve checks cover vertex counts, point data, and widths, including the segment-based varying interpolation on BasisCurves. Points checks cover positions, widths, and IDs.

When these prims are present, `non_mesh_counts` lists their counts by schema and `non_mesh_records` shows up to 40 prims with findings. Findings from every checked prim contribute to `summary_counts`. The largest and worst mesh lists still describe meshes.

## Time Samples

Mesh attributes are read at one time code per audit, chosen in this order:

1. An explicitly requested `--frame`.
2. The stage's authored `startTimeCode`, when it has one.
3. `Usd.TimeCode.EarliestTime()`.

This matters because USD attribute resolution distinguishes an attribute's *default value* from its *time samples*. Deforming geometry — simulation caches, cloth, crowd agents, imported Alembic — normally authors `points` purely as time samples with no default value at all. Reading such an attribute at `Usd.TimeCode.Default()` resolves to nothing, which previously made every animated mesh look like it was missing its points, and in turn made every face-vertex index look out of range.

### Why one concrete time code, not `EarliestTime()` everywhere

`EarliestTime()` is not a single moment. It resolves *each attribute* at that attribute's own first authored sample. Several checks compare two attributes against each other — authored `extent` against computed point bounds, authored `normals` length against the point count — so a mesh whose attributes are sampled over different frame ranges would be compared across two different moments.

A cache with pre-roll on `points` but `extent` authored only over the shot range reports an extent mismatch that exists at no real frame. Preferring the stage's authored `startTimeCode` keeps every attribute on the same frame, and makes the default audit describe the shot rather than whatever pre-roll sample happens to sort earliest. `tests/fixtures/animated_preroll_extent.usda` pins this behaviour.

`EarliestTime()` remains the fallback for stages with no authored time range: it resolves to the first authored sample when one exists and falls back to the default value otherwise, so static geometry is handled correctly too.

### Selecting a frame

```sh
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --frame 1001
```

Reports record `requested_frame` (the value passed, or `null`) and `time_code` (the numeric frame evaluated, or `"earliest"`/`"default"`), so a report states which moment in time it describes.

### Comparing time samples

```bash
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --time-samples attribute --max-samples 100
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --time-samples stage-range --max-samples 24
```

The default audit runs at one time code. Enable `--time-samples attribute` to check the authored point, topology, and extent sample times. Use `stage-range` for one-time-code increments starting at the authored stage start, including the end. A stage without an authored range uses the attribute sample times.

`--max-samples` caps the evaluations per mesh. The audit spreads selected samples across the range and includes both endpoints when the budget allows. Defects at unsampled times can be missed. The JSON report records the options under `time_sampling` and the cost under `phase_timings["mesh.time_samples"]`.

The sampling pass detects non-finite points, point counts changing against unchanged topology, changes in the face topology, animated points exceeding a static extent, and authored samples outside the stage range. It also warns when the largest point displacement between samples with the same topology exceeds `--max-displacement-ratio` times the earlier bounding-box diagonal. The default ratio is 10.

## Mesh Categories

Every mesh is included. Categories only make the report easier to read:

- `render_like`: default category
- `collision_like`: names containing `_COL`, ending in `_C` or `_CO`, or containing `collision`
- `unknown_helper_like`: helper/proxy/guide path tokens

## Output

The JSON report contains:

- `requested_frame` and `time_code`: the moment in time the audit describes
- `summary_counts`: total issue counts
- `category_counts`: mesh counts by category
- `category_issue_counts`: issue counts by category
- `worst_meshes`: issue-ranked mesh records
- `largest_meshes_by_points`
- `largest_meshes_by_faces`
- `largest_meshes_by_extent`
- bounded examples for each issue type
- `check_errors`: checks that raised instead of running. A failing check costs only its own findings; the rest of that mesh's record is kept. Treat a non-zero count as "this report is incomplete", not as a clean result.
- `unaudited_mesh_count`: meshes counted in `mesh_count` that have no record at all, because a failure escaped every per-check guard. Each one also appears in `check_errors`.

### Wrongly typed attributes

Attribute getters return the value type a layer authored, not the schema type. When `points`, `faceVertexCounts`, `faceVertexIndices`, `normals`, or `extent` is authored with a value the checks cannot use, the audit reports `points_wrong_type`, `face_vertex_counts_wrong_type`, `face_vertex_indices_wrong_type`, `normals_wrong_type`, or `extent_wrong_type`. Examples are `float[] normals`, a scalar `int faceVertexCounts`, and `float[]` or `bool[]` face-vertex indices, which would otherwise be truncated into plausible-looking topology. Each detail records `authored_type`, `expected_type`, and a `reason`.

An unusable topology attribute is then treated like a missing one, and the three topology codes count toward `serious_geometry_failures`.

A missing, empty, or unusable attribute is reported once, as its own finding. Checks that would compare against it are skipped rather than run against a count of zero:

- Without usable `points`, face-vertex indices are not range-checked, and `vertex`/`varying` normals and primvars are not length-checked. Negative indices are still reported.
- Without usable `faceVertexCounts`, `uniform` and `faceVarying` normals and primvars are not length-checked.
- Without usable counts *and* indices, `face_vertex_count_index_length_mismatch` is not reported.
- When counts and indices are both usable but disagree, including when one of them is empty, `face_vertex_count_index_length_mismatch` is the finding. `uniform` and `faceVarying` normals and primvars are not also checked, because it is not known which side is right. Consistent empty arrays describe a mesh with no faces, so face-rate primvars on it are still reported.

Otherwise one defect would repeat as a finding for every index and every primvar. Numeric arrays of the right shape, such as `double3[]` or `half3[]` points or `int64[]` indices, are audited normally.

## Default Thresholds

- zero-area triangle area: `1e-12`
- huge coordinate warning: absolute component over `1e6`
- authored extent mismatch: greater than `1e-4`

Override them with:

```sh
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --zero-area-epsilon 1e-10 --huge-coord-threshold 100000 --extent-tolerance 1e-3
```

## Audit Modes

`--audit-mode exhaustive` is the default and preserves the original exact behavior. It runs all supported checks on all mesh categories.

`--audit-mode standard` keeps all cheap topology, index, point, bounds, normal, primvar, and transform checks. It still scans render/helper meshes for repeated vertices and zero-area fan triangles, but only runs repeated-vertex face checks on collision-like meshes. This is meant for production triage where collision zero-area triangles are usually lower signal than render-mesh issues.

`--audit-mode fast` keeps the cheap topology/index/point/bounds/transform checks and skips exact deep face scans, normals, and primvars. Use this mode when you need a quick answer about serious mesh-array corruption before committing to the full exact audit.

Every report records `audit_mode` so downstream comparisons can tell exact and reduced-scope audits apart.

## Acceleration

The expensive part of the audit is the exact per-face geometry pass: repeated vertex checks and fan-triangulated zero-area triangle checks. The default `--geometry-engine auto` uses Numba when the optional extra is installed and falls back to NumPy otherwise.

Install the optional extra with:

```sh
uv --system-certs sync --extra numba
```

Force a specific engine with:

```sh
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --geometry-engine numba
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --geometry-engine numpy
```

The JSON report includes both `geometry_engine`, the requested mode, and `face_analysis_engine`, the engine actually used. Numba only accelerates numeric mesh-array checks; USD composition, prototype traversal, attribute reads, JSON writing, normal validation, and primvar validation still run through the Python/OpenUSD path.

On one optimized full-scene USD audit, Numba matched the NumPy findings and reduced exact audit time from about 68 seconds to about 44 seconds. Keep benchmarking per scene, because the speedup only applies to the face-check portion of the run.

## Timing And Caching

Reports include `phase_timings`, which breaks the audit into broad buckets such as stage open, traversal, attribute reads, point checks, face checks, primvars, normals, bounds/extent checks, and transforms.

`--mesh-cache face-hash` caches face-check results for duplicate point/count/index arrays. This is exact, but not automatically faster: hashing large arrays costs time, and scenes with few duplicate mesh arrays may lose performance. The report includes `mesh_cache` stats with entries, hits, and misses so the cache can be evaluated per asset.

Example:

```sh
uv --system-certs run usd-audit geometry tests/fixtures/animated_points_valid.usda --audit-mode standard --mesh-cache face-hash --json-out usd_geometry_audit_standard_cached.json
```

### Cache key benchmark

The cache now uses SHA-256 over the array bytes and includes each array's shape and dtype in its key. An in-memory NumPy benchmark on a Ryzen 9 5950X with Windows and Python 3.13.11 audited 20 meshes of 125,000 triangles each. Triangles use distinct vertices with random float32 coordinates. The repeated run reused the same point values across all meshes, and the unique run offset each mesh's points. Counts and indices were identical across both runs. Times are the median of five runs through `analyze_face_geometry()`.

| Point arrays | Cache off | Previous BLAKE2b key | SHA-256 key | Cache hits |
| --- | ---: | ---: | ---: | ---: |
| Repeated | 0.445 s | 0.258 s | 0.107 s | 19 |
| Unique | 0.405 s | 0.650 s | 0.474 s | 0 |

The new key reduced hash overhead on both inputs. The cache stays opt-in because a run with zero hits still pays for hashing.

## Parallel mesh checks

Use `--jobs 4` for four mesh workers or `--jobs -1` for the logical CPU count.
The default is one worker. Bounded batches of threads read one composed stage.
Each worker owns a transform cache and shares the synchronized face cache.
Results merge in traversal order so rankings, errors and bounded examples
are stable across worker counts. The worker count is excluded from report
options. Exclude `elapsed_seconds` and `phase_timings` when comparing reports.
Mesh phase timings sum worker durations. Use `stage.mesh_audit_wall` for the
elapsed time of the mesh loop.

A Windows benchmark used Python 3.13, OpenUSD 26.5, NumPy and 20 meshes with
125,000 triangles each in a local USDC stage. All meshes shared the same
random float32 point values and consecutive vertex indices. These are median
wall times of five full geometry analyses with built-in validators disabled.

| Face cache | 1 worker | 4 workers | Hits in either run |
|---|---:|---:|---:|
| off | 1.162 s | 0.361 s | 0 |
| face-hash | 0.787 s | 0.251 s | 19 |

This workload spends much of its time in native array operations. Small meshes
and Python-heavy checks can see less benefit. More workers increase peak memory.

## Large Scene Performance Notes

One large USD scene audit showed that the original bottleneck was not Numba-sized face math. It was authored normal validation walking huge normal arrays in Python. Vectorized normal and indexed-primvar checks reduced the full exact audit from roughly 11 minutes to about 68 seconds on the test machine.

Measured full-stage timings after optimization:

- `--audit-mode fast`: about 26 seconds; reduced-scope triage, no findings on this asset.
- `--audit-mode standard --geometry-engine numpy`: about 62 seconds; same `32` zero-area render-triangle findings as exhaustive for this asset.
- `--audit-mode standard --geometry-engine numba`: about 45 seconds; same findings as NumPy.
- `--audit-mode exhaustive --geometry-engine numpy`: about 68 seconds; exact full audit.
- `--audit-mode exhaustive --geometry-engine numba`: about 44 seconds; exact full audit with same findings as NumPy.
- `--audit-mode exhaustive --mesh-cache face-hash`: about 62 seconds; exact full audit, with `641` duplicate face-array cache hits.

These timings were measured before [#36](https://github.com/Ahmed-Hindy/usd-scene-audit/issues/36) was fixed. At that point the default `--mesh-cache off` still hashed every mesh's face arrays, so the `off` rows include hashing work that no longer happens. That makes the `face-hash` row look better than it would now. Re-measure before relying on the cache comparison.
