# Contributing

Use Python 3.10–3.13 and the locked project environment. The optional Numba
backend lets you run both per-face engines from the test suite.

```sh
uv --system-certs sync --locked --all-extras --dev
uv --system-certs lock --check
uv --system-certs run --no-sync ruff check
uv --system-certs run --no-sync ruff format --check
uv --system-certs run --no-sync pytest --cov=usd_scene_audit
```

## Adding a check

1. Add a registry entry in `src/usd_scene_audit/findings.py`. Give the finding a
   stable code, appropriate severity, clear description, and actionable remedy.
2. Emit a `Finding` from the responsible audit. Supply the prim path when one is
   available. For per-asset, per-property, or per-relationship findings that
   need to be distinguished at the same prim, use stable identity data.
3. Record any bounded examples alongside an exact count. Keep volatile details
   such as timings out of the finding identity so reports can compare repeated runs.
4. Regenerate the check reference using the command listed in its header.
   [Check reference](docs/check-reference.md)

## Adding a fixture

Write a small `.usda` under `tests/fixtures/` with just enough scene content to
exercise the check. Author stage metadata unless the check concerns missing
metadata. Use the `stage_path` fixture to resolve its path in a focused test,
and keep one clean fixture for a false-positive regression. The golden runner
discovers standalone `.usda` fixtures automatically.

On Linux or macOS, regenerate golden JSON after a deliberate report change.

```sh
USD_AUDIT_UPDATE_GOLDEN=1 uv --system-certs run pytest tests/test_golden_reports.py
uv --system-certs run pytest tests/test_golden_reports.py
```

In PowerShell, set `$env:USD_AUDIT_UPDATE_GOLDEN = "1"` before the first command
and clear that variable before verifying the snapshots. Review the JSON diff for
unexpected changes. [Fixture corpus](tests/fixtures/README.md)
