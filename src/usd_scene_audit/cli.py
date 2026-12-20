"""Command-line entry points, common output formats, and CI policies."""

from __future__ import annotations

import argparse
import csv
import inspect
import io
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from pxr import Tf

from usd_scene_audit import __version__, geometry, names_hierarchy, scene
from usd_scene_audit.config import AuditConfig, load_config
from usd_scene_audit.directory import USD_STAGE_EXTENSIONS
from usd_scene_audit.findings import REGISTRY
from usd_scene_audit.naming_policy import load_naming_policy, validate_pattern
from usd_scene_audit.reporting import (
    SCHEMA_VERSION,
    AuditRun,
    builtin_findings,
    finding_summary,
    provenance,
)

AUDITS = {"geometry": geometry.analyze, "names": names_hierarchy.analyze, "scene": scene.analyze}
SARIF_SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"


def nonnegative_int(value: str) -> int:
    """Parse an integer threshold including zero."""
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be a nonnegative integer")
    return number


def add_common_options(parser: argparse.ArgumentParser, *, directory: bool = False) -> None:
    """Register options shared by every audit command."""
    if directory:
        target = parser.add_mutually_exclusive_group(required=True)
        target.add_argument("stage", type=Path, nargs="?", default=None)
        target.add_argument("--directory", type=Path, help="Audit published stages in a package directory.")
    else:
        parser.add_argument("stage", type=Path)
    parser.add_argument("--config", type=Path, help="Load audit defaults and suppressions from a TOML file.")
    parser.add_argument("--format", choices=("summary", "json", "sarif", "markdown", "csv"), help="Stdout format.")
    parser.add_argument("--json-out", type=Path, help="Also write the full JSON report to this file.")
    parser.add_argument(
        "--only", action="append", metavar="CODE", help="Include only this finding code. Repeat to add codes."
    )
    parser.add_argument(
        "--ignore", action="append", metavar="CODE", help="Ignore this finding code. Repeat to add codes."
    )
    parser.add_argument(
        "--fail-on", choices=("never", "serious", "any"), help="Fail when finding occurrences exceed the threshold."
    )
    parser.add_argument(
        "--fail-threshold", type=nonnegative_int, help="Maximum allowed matching occurrences. Defaults to zero."
    )
    parser.add_argument("--baseline", type=Path, help="Only show findings absent from a previous JSON report.")
    parser.add_argument("--write-baseline", type=Path, help="Save current selected findings for later comparisons.")
    parser.add_argument(
        "--skip-builtin-validators", action=argparse.BooleanOptionalAction, help="Skip OpenUSD validators."
    )
    parser.add_argument(
        "--include-inactive", action=argparse.BooleanOptionalAction, help="Audit accessible inactive prims."
    )
    load = parser.add_mutually_exclusive_group()
    load.add_argument("--load-all", dest="load_payloads", action="store_true", help="Load all payloads (default).")
    load.add_argument("--load-none", dest="load_payloads", action="store_false", help="Leave payloads unloaded.")
    parser.add_argument("--version", action="version", version=__version__)


def add_audit_options(parser: argparse.ArgumentParser, domain: str) -> None:
    """Register the audit options relevant to a domain."""
    add_common_options(parser, directory=domain == "scene")
    if domain in {"geometry", "all"}:
        geometry.add_cli_options(parser)
    if domain in {"names", "scene", "all"}:
        parser.add_argument("--prefix-style-pattern", help="Optional full-match regex for prefix naming.")
    if domain in {"names", "geometry", "all"}:
        parser.add_argument("--naming-policy", type=Path, help="JSON file containing naming and category rules.")
    if domain in {"names", "all"}:
        parser.add_argument(
            "--text-lint", action=argparse.BooleanOptionalAction, help="Audit human-readable prim text."
        )
        parser.add_argument(
            "--text-allow-term", dest="text_allowed_terms", action="append", help="Exempt a spelling term."
        )


def combined_report(stage_path: Path, options: dict) -> dict:
    """Audit all domains using one stage open, traversal inventory, and validator run."""
    run = AuditRun(
        stage_path,
        load_payloads=options.get("load_payloads", True),
        include_inactive=options.get("include_inactive", False),
    )
    run.prepare_inventory()
    sections = {}
    findings = []
    seen = set()
    for name in AUDITS:
        # The names pass owns prefix checks in combined runs, including
        # policy-specific type exemptions that scene does not interpret.
        domain_options = options
        if name == "scene":
            domain_options = {key: value for key, value in options.items() if key != "prefix_style_pattern"}
        with run.timer.phase(f"audit.{name}"):
            section = dispatch(name, stage_path, domain_options, shared_run=run)
        for row in section.pop("findings"):
            key = finding_key(row)
            # Naming checks shared by scene and names can
            # duplicate a result across domains. Preserve occurrences within one audit.
            if name == "scene" and row["code"] in {"duplicate_sibling_names", "case_collision_names"} and key in seen:
                continue
            findings.append(row)
        if name == "names":
            seen.update(finding_key(row) for row in findings if row["domain"] == "names")
        sections[name] = section
    with run.timer.phase("stage.validation"):
        validators = [] if options.get("skip_builtin_validators") else builtin_findings(run.stage, run.paths)
    return run.finish({"stage": str(stage_path), "audits": sections}, findings, run.diagnostics, validators)


def dispatch(domain: str, stage_path: Path, options: dict, *, shared_run: AuditRun | None = None) -> dict:
    """Call the requested analyzer with only the options it accepts."""
    if domain == "all":
        return combined_report(stage_path, options)
    # Resolve from the modules so direct-call mocks and monkeypatches see the
    # same entry points as their console scripts.
    modules = {"geometry": geometry, "names": names_hierarchy, "scene": scene}
    analyze = modules[domain].analyze
    parameters = inspect.signature(AUDITS[domain]).parameters
    kwargs = {key: value for key, value in options.items() if key in parameters}
    if kwargs.get("text_allowed_terms") is not None:
        kwargs["text_allowed_terms"] = set(kwargs["text_allowed_terms"])
    if shared_run is not None:
        kwargs["_run"] = shared_run
    return analyze(stage_path, **kwargs)


def finding_key(row: dict) -> tuple[str, str | None, str | None]:
    """Return stable identity fields, excluding messages, counts, and timings."""
    return row["code"], row.get("prim_path") or row.get("normalized_path"), row.get("identity")


def load_baseline(path: Path) -> list[dict]:
    """Read a report with the versioned finding representation."""
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"baseline {path} must use report schema {SCHEMA_VERSION}")
    if "directory" in value:
        raise ValueError("a directory report cannot be used as a single-stage baseline")
    findings = value.get("findings")
    if not isinstance(findings, list):
        raise ValueError(f"baseline {path} has no findings list")
    if any(
        not isinstance(row, dict)
        or not isinstance(row.get("code"), str)
        or type(row.get("count", 1)) is not int
        or row.get("count", 1) < 1
        or any(
            row.get(field) is not None and not isinstance(row[field], str)
            for field in ("prim_path", "normalized_path", "identity")
        )
        for row in findings
    ):
        raise ValueError(f"baseline {path} contains an invalid finding identity")
    return findings


def apply_filters(report: dict, args: dict, config: AuditConfig, *, summarize: bool = True) -> None:
    """Apply code selection and config rules to the canonical finding stream."""
    keep = set(args.get("only", []))
    ignore = set(args.get("ignore", []))
    findings = []
    suppressed = Counter()
    for row in report["findings"]:
        if (keep and row["code"] not in keep) or row["code"] in ignore:
            continue
        rule = config.get_suppression(row["code"], row.get("prim_path"))
        if rule:
            suppressed[rule] += row.get("count", 1)
        else:
            findings.append(row)
    report["findings"] = findings
    if not summarize:
        return
    report["finding_summary"] = finding_summary(findings)
    if config.path is not None:
        report["configuration"] = config.report_options()
        report["suppressions"] = {
            "count": sum(suppressed.values()),
            "rules": [{**rule.as_report(), "count": count} for rule, count in suppressed.items()],
        }


def apply_baseline(report: dict, previous: list[dict], baseline_path: Path) -> None:
    """Keep only new findings and record the change in stable identities."""
    before = set(map(finding_key, previous))
    current = set(map(finding_key, report["findings"]))
    report["baseline"] = {
        "path": str(baseline_path),
        "new": len(current - before),
        "fixed": len(before - current),
        "unchanged": len(before & current),
    }
    report["findings"] = [row for row in report["findings"] if finding_key(row) not in before]
    report["finding_summary"] = finding_summary(report["findings"])


def write_json(path: Path, report: dict) -> None:
    """Replace a JSON artifact only after serializing it successfully."""
    payload = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def sarif(report: dict) -> dict:
    """Serialize current findings as SARIF 2.1.0."""
    rules = {}
    results = []
    stage_uri = Path(report["stage"]).resolve().as_uri()
    for row in report["findings"]:
        code = row["code"]
        check = REGISTRY.get(code)
        rule = {"id": code}
        if check:
            rule["shortDescription"] = {"text": check.meaning}
            rule["help"] = {"text": check.remediation}
        rules[code] = rule
        uri = Path(row["stage"]).resolve().as_uri() if "stage" in row else stage_uri
        location = {"physicalLocation": {"artifactLocation": {"uri": uri}}}
        if row["prim_path"]:
            location["logicalLocations"] = [{"fullyQualifiedName": row["prim_path"], "kind": "prim"}]
        results.append(
            {
                "ruleId": code,
                "level": "note" if row["severity"] == "info" else row["severity"],
                "message": {"text": row["message"]},
                "locations": [location],
                "properties": {"occurrenceCount": row["count"], "domain": row["domain"]},
            }
        )
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "usd-scene-audit", "version": __version__, "rules": list(rules.values())}},
                "results": results,
            }
        ],
    }


def render_summary(domain: str, report: dict) -> str:
    """Render stage coverage, severity counts, and the most frequent findings."""
    lines = [f"Stage: {report['stage']}"]
    if domain == "geometry":
        lines.append(f"Meshes scanned: {report['mesh_count']} (prototypes: {report['prototype_count']})")
        if report.get("non_mesh_counts"):
            lines.append(f"Non-mesh geometry scanned: {report['non_mesh_counts']}")
        if report["unaudited_mesh_count"]:
            lines.append(f"Meshes with no record: {report['unaudited_mesh_count']}")
    if domain == "names":
        lines.append(f"Prims scanned: {report['total_prims_including_prototypes']}")
    if "directory" in report:
        lines = [
            f"Directory: {report['directory']}",
            f"Stages audited: {report['audited_stage_count']}/{report['stage_count']}",
        ]
        lines.extend(f"Failed: {item['stage']} ({item['error']})" for item in report["failures"])
    elif domain == "scene":
        lines.append(
            f"Prims scanned: {report['prims']['total']} | Materials: {report['materials']['material_prim_count']}"
        )
    if domain == "all":
        audits = report["audits"]
        lines.append(
            f"Meshes: {audits['geometry']['mesh_count']} | Prims: {audits['scene']['prims']['total']}"
            f" | Materials: {audits['scene']['materials']['material_prim_count']}"
        )
    summary = report["finding_summary"]
    severity = " | ".join(f"{count} {level}" for level, count in summary["by_severity"].items())
    lines.append(f"Findings: {summary['total']} ({severity})")
    lines.append(f"OpenUSD diagnostics: {report['diagnostic_count']}")
    if report.get("traversal", {}).get("unloaded_payload_count"):
        lines.append(f"Unloaded payloads: {report['traversal']['unloaded_payload_count']}")
    if "baseline" in report:
        baseline = report["baseline"]
        lines.append(f"Baseline: {baseline['new']} new, {baseline['fixed']} fixed, {baseline['unchanged']} unchanged")
    if report.get("suppressions", {}).get("count", 0):
        lines.append(f"Suppressed findings: {report['suppressions']['count']}")
    for code, count in Counter(summary["by_code"]).most_common(10):
        lines.append(f"  {code}: {count}")
    return "\n".join(lines)


def render(domain: str, report: dict, output_format: str) -> str:
    """Serialize one report in the selected stdout format."""
    if output_format == "summary":
        return render_summary(domain, report)
    if output_format in {"json", "sarif"}:
        payload = sarif(report) if output_format == "sarif" else report
        return json.dumps(payload, indent=2, ensure_ascii=False)
    columns = ("code", "severity", "prim_path", "count", "message")
    headings = ("Code", "Severity", "Prim path", "Count", "Message")
    if "directory" in report:
        columns = ("stage", *columns)
        headings = ("Stage", *headings)
    rows = [[str(row.get(key) if row.get(key) is not None else "") for key in columns] for row in report["findings"]]
    if output_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(columns)
        writer.writerows(rows)
        return output.getvalue().rstrip("\r\n")
    table = [list(headings), ["---"] * len(headings), *rows]
    return "\n".join(
        [
            f"# USD audit\n\nStage: {report['stage']}\n",
            *("| " + " | ".join(cell.replace("|", r"\|").replace("\n", " ") for cell in row) + " |" for row in table),
        ]
    )


def exit_status(report: dict, policy: str, threshold: int) -> int:
    """Return one when permitted finding occurrences are exceeded."""
    summary = report["finding_summary"]
    if policy == "serious":
        return int(summary["by_severity"]["error"] > threshold)
    if policy == "any":
        return int(summary["total"] > threshold)
    return 0


def directory_report(path: Path, options: dict, config: AuditConfig) -> dict:
    """Audit each published stage with a single package-wide policy."""

    def audit_stage(stage: Path) -> dict:
        report = dispatch("scene", stage, options)
        apply_filters(report, options, config)
        return report

    package = scene.analyze_directory(path, analyze_stage=audit_stage)
    reports = package["reports"]
    rows = [dict(row, stage=report["stage"]) for report in reports for row in report["findings"]]
    package.update(
        provenance(),
        stage=str(path),
        findings=rows,
        finding_summary=finding_summary(rows),
        diagnostic_count=sum(report["diagnostic_count"] for report in reports),
    )
    return package


def run(parser: argparse.ArgumentParser, domain: str, given: dict) -> int:
    """Resolve effective options and execute the audit and its output policy."""
    try:
        directory = given.get("directory")
        stage_path = directory or given["stage"]
        if directory and ("baseline" in given or "write_baseline" in given):
            raise ValueError("baselines require a single input stage")
        if directory and "json_out" in given and given["json_out"].resolve().suffix.lower() in USD_STAGE_EXTENSIONS:
            raise ValueError("a directory report cannot overwrite a USD file")
        config = load_config(stage_path, given.get("config"))
        options = {**config.options, **given}
        if "naming_policy" in given:
            options["naming_policy"] = load_naming_policy(given["naming_policy"])
        if "prefix_style_pattern" in options:
            validate_pattern("--prefix-style-pattern", options["prefix_style_pattern"])
        for selector in ("only", "ignore"):
            if any(not item.strip() for item in options.get(selector, [])):
                raise ValueError(f"--{selector} requires a nonempty finding code")
        outputs = [given[key].resolve() for key in ("json_out", "write_baseline") if key in given]
        if len(set(outputs)) != len(outputs):
            raise ValueError("--json-out and --write-baseline need different output paths")
        if stage_path.resolve() in outputs:
            raise ValueError("an output path cannot overwrite the input stage")
        baseline_path = given.get("baseline")
        baseline = load_baseline(baseline_path) if baseline_path else None
        if directory:
            report = directory_report(directory, options, config)
        else:
            report = dispatch(domain, stage_path, options)
            apply_filters(report, options, config)
        report["cli"] = {
            "audit": domain,
            "format": options.get("format", "summary"),
            "only": options.get("only", []),
            "ignore": options.get("ignore", []),
            "fail_on": options.get("fail_on", "never"),
            "fail_threshold": options.get("fail_threshold", 0),
        }
        if path := given.get("write_baseline"):
            write_json(path, report)
        if baseline is not None:
            comparison = {"findings": baseline}
            apply_filters(comparison, options, config, summarize=False)
            apply_baseline(report, comparison["findings"], baseline_path)
        if path := given.get("json_out"):
            write_json(path, report)
        print(render(domain, report, report["cli"]["format"]))
        if report.get("failed_stage_count"):
            return 2
        return exit_status(report, report["cli"]["fail_on"], report["cli"]["fail_threshold"])
    except (OSError, ValueError, RuntimeError, Tf.ErrorException) as error:
        parser.error(str(error))


def legacy_main(domain: str, argv: list[str] | None = None) -> int:
    """Run a legacy audit name with the same backend as its subcommand."""
    command = {"geometry": "usd-geometry-audit", "names": "usd-names-hierarchy-audit", "scene": "usd-scene-audit"}[
        domain
    ]
    parser = argparse.ArgumentParser(prog=command, argument_default=argparse.SUPPRESS)
    add_audit_options(parser, domain)
    given = vars(parser.parse_args(argv))
    if domain in {"scene", "names"}:
        given.setdefault("format", "json")
    print(f"{command} is deprecated. Use usd-audit {domain}.", file=sys.stderr)
    return run(parser, domain, given)


def main(argv: list[str] | None = None) -> int:
    """Run a single audit or combine all three domains."""
    parser = argparse.ArgumentParser(prog="usd-audit", description="Audit a composed OpenUSD stage.")
    parser.add_argument("--version", action="version", version=__version__)
    subcommands = parser.add_subparsers(dest="domain", required=True)
    for domain in (*AUDITS, "all"):
        command = subcommands.add_parser(domain, argument_default=argparse.SUPPRESS)
        add_audit_options(command, domain)
        command.set_defaults(command_parser=command)
    options = vars(parser.parse_args(argv))
    return run(options.pop("command_parser"), options.pop("domain"), options)


if __name__ == "__main__":
    raise SystemExit(main())
