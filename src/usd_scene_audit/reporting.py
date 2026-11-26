"""Shared stage session, provenance, OpenUSD validation, and report assembly."""

from __future__ import annotations

import functools
import inspect
import re
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from pxr import Tf, Usd, UsdValidation

from usd_scene_audit import __version__
from usd_scene_audit.common import PhaseTimer, PrototypePaths, open_stage, prims_with_prototypes
from usd_scene_audit.findings import Finding, Severity
from usd_scene_audit.traversal import traversal_coverage

SCHEMA_VERSION = 2
_ANON_IDENTIFIER = re.compile(r"anon:[0-9a-f]+:", re.IGNORECASE)


def provenance() -> dict:
    """Return version information common to every JSON report."""
    return {
        "tool_version": __version__,
        "schema_version": SCHEMA_VERSION,
        "usd_version": ".".join(map(str, Usd.GetVersion())),
    }


def finding_summary(findings: list[dict]) -> dict:
    """Summarize finding occurrences by severity and code."""
    severities = dict.fromkeys((str(level.value) for level in Severity), 0)
    codes: Counter = Counter()
    for item in findings:
        severities[item["severity"]] += item["count"]
        codes[item["code"]] += item["count"]
    return {"total": sum(severities.values()), "by_severity": severities, "by_code": dict(sorted(codes.items()))}


def relative_asset(identifier: str, stage_path: Path) -> str:
    """Use stage-relative baseline keys for filesystem assets in the stage tree."""
    try:
        return Path(identifier).relative_to(stage_path.resolve().parent).as_posix()
    except (OSError, ValueError):
        return identifier


def record_check_failures(records: list[dict]) -> list[Finding]:
    """Convert check failures into first-class findings, independently of the example cap."""
    return [
        Finding.create(
            "check_failed", "audit", row["subject"] if row["subject"].startswith("/") else None,
            message=row["error"], identity=row["check"], data=row,
        )
        for row in records
    ]


def _path_of_site(site) -> str | None:
    if site.IsProperty():
        prop = site.GetProperty()
        if prop:
            return str(prop.GetPrimPath())
    if site.IsPrim():
        prim = site.GetPrim()
        if prim:
            return str(prim.GetPath())
    return None


def builtin_findings(stage: Usd.Stage, paths: PrototypePaths) -> list[Finding]:
    """Run the USD validators installed with the current runtime."""
    if not hasattr(UsdValidation, "ValidationContext"):
        return [Finding.create("usd_validation_unavailable", "audit")]
    registry = UsdValidation.ValidationRegistry()
    validators = [
        registry.GetOrLoadValidatorByName(item.name)
        for item in sorted(registry.GetAllValidatorMetadata(), key=lambda item: item.name)
        if not item.isSuite and item.name.startswith("usd") and item.name.split(":", 1)[0] in {
            "usdValidation", "usdGeomValidators", "usdShadeValidators", "usdSkelValidators",
            "usdUtilsValidators", "usdPhysicsValidators",
        }
    ]
    if not validators:
        return []
    context = UsdValidation.ValidationContext(validators)
    severity_by_type = {
        UsdValidation.ValidationErrorType.Error: Severity.ERROR,
        UsdValidation.ValidationErrorType.Warn: Severity.WARNING,
        UsdValidation.ValidationErrorType.Info: Severity.INFO,
    }
    results = []
    for error in context.Validate(stage):
        severity = severity_by_type.get(error.GetType())
        if severity is None:
            continue
        sites = error.GetSites()
        sites_with_paths = sorted({paths.stable(path) for site in sites if (path := _path_of_site(site))})
        prim_path = sites_with_paths[0] if sites_with_paths else None
        layers = sorted({
            _ANON_IDENTIFIER.sub("anon:", layer.identifier)
            for site in sites if (layer := site.GetLayer()) is not None
        })
        message = _ANON_IDENTIFIER.sub("anon:", error.GetMessage())
        code = str(error.GetIdentifier())
        validator = str(error.GetValidator().GetMetadata().name)
        results.append(Finding(
            code, "openusd", severity, prim_path, prim_path, message, None, 1,
            {"validator": validator, "sites": sites_with_paths, "layers": layers},
        ))
    return sorted(results, key=lambda item: (item.code, item.prim_path or "", item.message))


def stage_diagnostics(stage: Usd.Stage, trapped) -> list[dict]:
    """Collect composition failures and diagnostics observed on the audit thread."""
    result = []
    for error in stage.GetCompositionErrors():
        raw_path = str(error.rootSite.path)
        result.append({
            "code": "usd_composition_error",
            "severity": "error",
            "source": str(error.errorType),
            "prim_path": raw_path or None,
            "message": _ANON_IDENTIFIER.sub("anon:", str(error)),
        })
    if trapped is None:
        return sorted(result, key=lambda item: (item["prim_path"] or "", item["message"]))
    for severity, entries in (
        ("error", trapped.GetErrors()), ("warning", trapped.GetWarnings()), ("status", trapped.GetStatuses()),
    ):
        for entry in entries:
            # Stage composition has typed errors above. Its warning includes a
            # transient stage pointer and duplicates those same messages.
            if entry.sourceFunction.rsplit("::", 1)[-1] == "_ReportErrors":
                continue
            result.append({
                "code": f"usd_diagnostic_{severity}",
                "severity": "info" if severity == "status" else severity,
                "source": entry.sourceFunction,
                "prim_path": None,
                "message": _ANON_IDENTIFIER.sub("anon:", entry.commentary),
            })
    return sorted(result, key=lambda item: (item["code"], item["prim_path"] or "", item["message"]))


class AuditRun:
    """Hold one composed stage, its stable paths, and shared timing state."""

    def __init__(self, path: Path, *, load_payloads: bool = True, include_inactive: bool = False) -> None:
        self.path = path
        self.timer = PhaseTimer()
        self.include_inactive = include_inactive
        self.load_payloads = load_payloads
        self._stage: Usd.Stage | None = None
        self._paths: PrototypePaths | None = None
        self.inventory = None

    @property
    def stage(self) -> Usd.Stage:
        """Compose once when a validator first needs the stage."""
        if self._stage is None:
            with self.timer.phase("stage.open"):
                load = Usd.Stage.LoadAll if self.load_payloads else Usd.Stage.LoadNone
                self._stage = open_stage(self.path, load=load)
        return self._stage

    @property
    def paths(self) -> PrototypePaths:
        """Reuse stable prototype labels across all audit passes."""
        if self._paths is None:
            self._paths = PrototypePaths(self.stage)
        return self._paths

    def prepare_inventory(self) -> None:
        """Materialize a reusable traversal for a combined audit."""
        stage = self.stage
        with self.timer.phase("stage.traverse"):
            self.inventory = prims_with_prototypes(stage, include_inactive=self.include_inactive, paths=self.paths)

    def finish(
        self, report: dict, findings: list[dict], diagnostics: list[dict], validators: list[Finding],
    ) -> dict:
        """Attach common stage observations to a standalone or combined report."""
        diagnostic_findings = [
            Finding.create(
                row["code"], "audit", row["prim_path"], identity=row["source"],
                message=row["message"], data={"source": row["source"]},
            ).as_report()
            for row in diagnostics
        ]
        coverage = traversal_coverage(self.stage, include_inactive=self.include_inactive)
        skipped = [
            Finding.create("unloaded_payload", "audit", self.paths.stable(path)).as_report()
            for path in coverage["unloaded_payload_paths"]
        ]
        findings = findings + diagnostic_findings + skipped + [item.as_report() for item in validators]
        report["traversal"] = coverage
        report.update(provenance())
        report["diagnostics"] = diagnostics
        report["diagnostic_count"] = len(diagnostics)
        report["findings"] = findings
        report["finding_summary"] = finding_summary(findings)
        report["phase_timings"] = self.timer.rounded()
        return report


def _report_options(parameters: dict) -> dict[str, Any]:
    """Make effective Python options safe to archive as JSON."""
    return {
        key: sorted(value) if isinstance(value, set) else value
        for key, value in parameters.items()
        if key not in {"stage_path", "_run", "on_finding"} and not callable(value)
    }


def stage_audit(function):
    """Supply a shared or standalone stage and attach common report fields."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def analyze(
        stage_path: Path, *args, skip_builtin_validators: bool = False,
        include_inactive: bool = False, load_payloads: bool = True, _run: AuditRun | None = None, **kwargs,
    ):
        with diagnostic_trap(enabled=_run is None) as trapped:
            run = _run or AuditRun(Path(stage_path), load_payloads=load_payloads, include_inactive=include_inactive)
            bound = signature.bind(stage_path, *args, _run=run, **kwargs)
            bound.apply_defaults()
            report = function(*bound.args, **bound.kwargs)
            findings = report.pop("_findings")
            report["options"] = {
                **_report_options(bound.arguments),
                "skip_builtin_validators": skip_builtin_validators,
                "include_inactive": run.include_inactive,
                "load_payloads": run.load_payloads,
            }
            if _run is not None:
                report.update(provenance())
                report["findings"] = findings
                report["finding_summary"] = finding_summary(findings)
                return report
            with run.timer.phase("stage.validation"):
                validators = [] if skip_builtin_validators else builtin_findings(run.stage, run.paths)
            diagnostics = stage_diagnostics(run.stage, trapped)
        return run.finish(report, findings, diagnostics, validators)

    public_parameters = [param for param in signature.parameters.values() if param.name != "_run"]
    public_parameters.extend(
        inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=bool)
        for name, default in (("skip_builtin_validators", False), ("include_inactive", False), ("load_payloads", True))
    )
    analyze.__signature__ = signature.replace(parameters=public_parameters)
    return analyze



def diagnostic_trap(*, enabled: bool = True):
    """Capture diagnostics when the installed OpenUSD Python API supports it."""
    return Tf.DiagnosticTrap() if enabled and hasattr(Tf, "DiagnosticTrap") else nullcontext()
