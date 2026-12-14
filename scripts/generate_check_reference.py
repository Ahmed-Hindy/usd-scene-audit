"""Generate the Markdown check reference from the production registry."""

from pathlib import Path

from usd_scene_audit.findings import REGISTRY

REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "check-reference.md"


def render() -> str:
    """Render stable rows grouped by check domain."""
    lines = [
        "# Audit check reference",
        "",
        "Regenerate with `uv --system-certs run python scripts/generate_check_reference.py`.",
        "Use the exact code with `--only`, `--ignore`, or a suppression rule.",
        "The domain below groups related checks. The JSON finding's domain identifies the audit that emitted it.",
        "The serious gate counts errors. The any gate also counts warnings and informational findings.",
        "",
        "## Runtime codes",
        "",
        "- `naming_policy:<code>` is a warning from a custom name rule. Review the matched pattern and the example in `data`.",
        "- The openusd domain uses identifiers and severity from the installed USD validators. Inspect `message`, `data.validator`, `data.sites`, and `data.layers` to locate the cause. Available identifiers depend on the USD build.",
    ]
    for domain in sorted({check.domain for check in REGISTRY.values()}):
        lines.extend(
            [
                "",
                f"## {domain.capitalize()}",
                "",
                "| Code | Severity | Meaning and cause | Suggested fix |",
                "|---|---|---|---|",
            ]
        )
        for code, check in sorted(REGISTRY.items()):
            if check.domain == domain:
                lines.append(f"| `{code}` | {check.severity.value} | {check.meaning} | {check.remediation} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    REFERENCE.write_text(render(), encoding="utf-8")
