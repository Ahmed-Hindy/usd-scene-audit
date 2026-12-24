# CI gating with baselines

Save a baseline of the known-good state, then fail the build only on new findings.

```sh
uv run usd-audit all scene.usda --write-baseline baseline.json
uv run usd-audit all scene.usda --baseline baseline.json --fail-on serious
```

The comparison counts new, fixed, and unchanged findings.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | New findings at or above the `--fail-on` threshold |
| `2` | Invalid input or a failed run |

See [configuration](configuration.md) and [report schema](report-schema.md) for related options.
