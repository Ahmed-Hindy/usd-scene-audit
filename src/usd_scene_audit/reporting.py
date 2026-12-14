"""Shared stage session, provenance, OpenUSD validation, and report assembly."""

from __future__ import annotations

import functools
import inspect
import json
import re
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from pxr import Sdf, Tf, Usd, UsdUtils, UsdValidation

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
            "check_failed",
            "audit",
            row["subject"] if row["subject"].startswith("/") else None,
            message=row["error"],
            identity=row["check"],
            data=row,
        )
        for row in records
    ]


def _path_of_site(site) -> str | None:
    """Keep the full subject path even for layer-only validation sites."""
    if site.IsProperty() and (prop := site.GetProperty()):
        return str(prop.GetPath())
    if site.IsPrim() and (prim := site.GetPrim()):
        return str(prim.GetPath())
    if site.IsValidSpecInLayer():
        spec = site.GetPropertySpec() or site.GetPrimSpec()
        if spec:
            return str(spec.path)
    return None


def validator_identity(code, message, subjects, layers, stage_path):
    """Distinguish affected properties, related sites and missing assets."""
    # USD 26.05 exposes unresolved filenames only in the validator message.
    if code == "usdUtilsValidators:MissingReferenceValidator.UnresolvableDependency":
        match = re.search(r"external dependency '(.*)'[.]?$", message)
        return relative_asset(match.group(1), stage_path) if match else message
    if not layers and (not subjects or (len(subjects) == 1 and Sdf.Path(subjects[0]).IsAbsoluteRootOrPrimPath())):
        return None
    relative_layers = sorted(relative_asset(layer, stage_path) for layer in layers)
    return json.dumps([subjects, relative_layers], separators=(",", ":"))


def builtin_findings(stage: Usd.Stage, paths: PrototypePaths) -> list[Finding]:
    """Run the USD validators installed with the current runtime."""
    if not hasattr(UsdValidation, "ValidationContext"):
        return [Finding.create("usd_validation_unavailable", "audit")]
    registry = UsdValidation.ValidationRegistry()
    validators = [
        registry.GetOrLoadValidatorByName(item.name)
        for item in sorted(registry.GetAllValidatorMetadata(), key=lambda item: item.name)
        if not item.isSuite
        and item.name.startswith("usd")
        and item.name.split(":", 1)[0]
        in {
            "usdValidation",
            "usdGeomValidators",
            "usdShadeValidators",
            "usdSkelValidators",
            "usdUtilsValidators",
            "usdPhysicsValidators",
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
        if prim_path and Sdf.Path(prim_path).IsPropertyPath():
            prim_path = str(Sdf.Path(prim_path).GetPrimPath())
        layers = sorted(
            {
                _ANON_IDENTIFIER.sub("anon:", layer.identifier)
                for site in sites
                if (layer := site.GetLayer()) is not None
            }
        )
        message = _ANON_IDENTIFIER.sub("anon:", error.GetMessage())
        code = str(error.GetIdentifier())
        validator = str(error.GetValidator().GetMetadata().name)
        results.append(
            Finding(
                code,
                "openusd",
                severity,
                prim_path,
                prim_path,
                message,
                validator_identity(code, message, sites_with_paths, layers, Path(stage.GetRootLayer().identifier)),
                1,
                {"validator": validator, "sites": sites_with_paths, "layers": layers},
            )
        )
    return sorted(results, key=lambda item: (item.code, item.prim_path or "", item.message))


def stage_diagnostics(stage: Usd.Stage, trapped) -> list[dict]:
    """Collect composition failures and diagnostics observed on the audit thread."""
    result = []
    for error in stage.GetCompositionErrors():
        raw_path = str(error.rootSite.path)
        result.append(
            {
                "code": "usd_composition_error",
                "severity": "error",
                "source": str(error.errorType),
                "prim_path": raw_path or None,
                "message": _ANON_IDENTIFIER.sub("anon:", str(error)),
            }
        )
    if trapped is None:
        return sorted(result, key=lambda item: (item["prim_path"] or "", item["message"]))
    for severity, entries in (
        ("error", trapped.GetErrors()),
        ("warning", trapped.GetWarnings()),
        ("status", trapped.GetStatuses()),
    ):
        for entry in entries:
            # Stage composition has typed errors above. Its warning includes a
            # transient stage pointer and duplicates those same messages.
            if entry.sourceFunction.rsplit("::", 1)[-1] == "_ReportErrors":
                continue
            result.append(
                {
                    "code": f"usd_diagnostic_{severity}",
                    "severity": "info" if severity == "status" else severity,
                    "source": entry.sourceFunction,
                    "prim_path": None,
                    "message": _ANON_IDENTIFIER.sub("anon:", entry.commentary),
                }
            )
    return sorted(result, key=lambda item: (item["code"], item["prim_path"] or "", item["message"]))


def analysis_diagnostics(entries, paths: PrototypePaths) -> list[dict]:
    """Collapse repeated native warnings from parallel material-binding queries."""
    unique = {}
    for entry in entries:
        source = entry.sourceFunction.rsplit("::", 1)[-1]
        if source == "_ReportErrors":
            continue
        message = _ANON_IDENTIFIER.sub("anon:", entry.commentary)
        message = re.sub(r"/__Prototype_\d+", lambda match: paths.stable(match.group()), message)
        match = re.search(r"prim at path \((/[^)]+)\)", message)
        kind = {"TF_DIAGNOSTIC_STATUS_TYPE": "status", "TF_DIAGNOSTIC_ERROR_TYPE": "error"}.get(
            entry.diagnosticCodeString, "warning"
        )
        unique[kind, source, message] = {
            "code": f"usd_diagnostic_{kind}",
            "severity": "info" if kind == "status" else kind,
            "source": source,
            "message": message,
            "prim_path": match.group(1) if match else None,
        }
    return [unique[key] for key in sorted(unique)]


class AuditRun:
    """Hold one composed stage, its stable paths, and shared timing state."""

    def __init__(self, path: Path, *, load_payloads: bool = True, include_inactive: bool = False) -> None:
        self.path = path
        self.timer = PhaseTimer()
        self.include_inactive = include_inactive
        self.load_payloads = load_payloads
        self.diagnostics = []
        self._stage: Usd.Stage | None = None
        self._paths: PrototypePaths | None = None
        self.inventory = None
        self.skips = None

    @property
    def stage(self) -> Usd.Stage:
        """Compose once when a validator first needs the stage."""
        if self._stage is None:
            with self.timer.phase("stage.open"):
                load = Usd.Stage.LoadAll if self.load_payloads else Usd.Stage.LoadNone
                # Capture composition here. Later batched USD operations can
                # distribute warnings unpredictably across native threads.
                with diagnostic_trap() as trapped:
                    self._stage = open_stage(self.path, load=load)
                    self.diagnostics = stage_diagnostics(self._stage, trapped)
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
            self.skips = Counter()
            self.inventory = prims_with_prototypes(
                stage, skips=self.skips, include_inactive=self.include_inactive, paths=self.paths
            )

    def finish(
        self,
        report: dict,
        findings: list[dict],
        diagnostics: list[dict],
        validators: list[Finding],
    ) -> dict:
        """Attach common stage observations to a standalone or combined report."""
        diagnostic_findings = [
            Finding.create(
                row["code"],
                "audit",
                row["prim_path"],
                identity=row["source"],
                message=row["message"],
                data={"source": row["source"]},
            ).as_report()
            for row in diagnostics
        ]
        coverage = traversal_coverage(self.stage, skips=self.skips, include_inactive=self.include_inactive)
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
        if key not in {"stage_path", "_run", "on_finding", "jobs"} and not callable(value)
    }


def stage_audit(function):
    """Supply a shared or standalone stage and attach common report fields."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def analyze(
        stage_path: Path,
        *args,
        skip_builtin_validators: bool = False,
        include_inactive: bool = False,
        load_payloads: bool = True,
        _run: AuditRun | None = None,
        **kwargs,
    ):
        run = _run or AuditRun(Path(stage_path), load_payloads=load_payloads, include_inactive=include_inactive)
        bound = signature.bind(stage_path, *args, _run=run, **kwargs)
        bound.apply_defaults()
        # The delegate observes native worker threads too. Release it even if
        # validation raises, before the caller resumes work in the host process.
        delegate = UsdUtils.CoalescingDiagnosticDelegate()
        try:
            report = function(*bound.args, **bound.kwargs)
            entries = delegate.TakeUncoalescedDiagnostics()
        finally:
            del delegate
        if entries:
            run.diagnostics.extend(analysis_diagnostics(entries, run.paths))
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
        return run.finish(report, findings, run.diagnostics, validators)

    public_parameters = [param for param in signature.parameters.values() if param.name != "_run"]
    public_parameters.extend(
        inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=bool)
        for name, default in (("skip_builtin_validators", False), ("include_inactive", False), ("load_payloads", True))
    )
    analyze.__signature__ = signature.replace(parameters=public_parameters)
    return analyze


def diagnostic_trap():
    """Capture diagnostics when the installed OpenUSD Python API supports it."""
    return Tf.DiagnosticTrap() if hasattr(Tf, "DiagnosticTrap") else nullcontext()
