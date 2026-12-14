"""Checks for composed scene structure and layer metadata."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pxr import Kind, Sdf, Usd, UsdGeom

from usd_scene_audit.traversal import skip_reason

if TYPE_CHECKING:
    from usd_scene_audit.geometry import CheckErrorLog


@dataclass(frozen=True)
class PrimContext:
    """Ancestor opinions needed when checking a prim and its children."""

    component: str | None = None
    purpose: tuple[str, str] | None = None
    visibility: tuple[Usd.Attribute, ...] = ()


def layer_unit_findings(stage: Usd.Stage, used_layers: Iterable[Sdf.Layer], error_log: CheckErrorLog) -> list[dict]:
    """Compare authored linear units across the layers used by the stage."""
    # Prefer a stage-level opinion over one on a referenced or sublayered asset.
    layers = dict.fromkeys([stage.GetSessionLayer(), stage.GetRootLayer(), *used_layers])
    authored = []
    for layer in layers:
        identifier = layer.GetDisplayName() if layer.anonymous else layer.identifier
        try:
            if layer.pseudoRoot.HasInfo("metersPerUnit"):
                units = layer.pseudoRoot.GetInfo("metersPerUnit")
                if math.isfinite(units) and units > 0:
                    authored.append((identifier, units))
        except Exception as error:  # noqa: BLE001 - preserve the audit and record the unavailable check
            error_log.record("layer_unit_findings", identifier, error)
    if not authored:
        return []
    reference, reference_units = authored[0]
    return [
        {
            "code": "layer_unit_disagreement",
            "prim_path": "/",
            "reference_layer": reference,
            "reference_meters_per_unit": reference_units,
            "layer": layer,
            "meters_per_unit": units,
        }
        for layer, units in authored[1:]
        if not UsdGeom.LinearUnitsAre(units, reference_units)
    ]


def check_model(prim: Usd.Prim, path: str, component: str | None, findings: list[dict]) -> str | None:
    """Validate model kind and return the nearest component for descendant checks."""
    model = Usd.ModelAPI(prim)
    kind = model.GetKind()
    is_component = Kind.Registry.IsA(kind, Kind.Tokens.component)
    is_model_kind = Kind.Registry.IsA(kind, Kind.Tokens.model)
    if is_component and component:
        findings.append({"code": "nested_component_model", "prim_path": path, "component_ancestor": component})
    elif kind == Kind.Tokens.model or (is_model_kind and not model.IsModel()):
        findings.append({"code": "invalid_model_hierarchy", "prim_path": path, "kind": kind})
    elif not kind and model.GetAssetInfo() and prim.IsA(UsdGeom.Imageable):
        findings.append({"code": "asset_model_kind_missing", "prim_path": path})

    if model.IsGroup() and not any(
        child.IsModel() for child in prim.GetFilteredChildren(Usd.TraverseInstanceProxies())
    ):
        findings.append({"code": "model_group_without_child_models", "prim_path": path, "kind": kind})
    if (
        kind != Kind.Tokens.model
        and model.IsModel()
        and prim.IsA(UsdGeom.Imageable)
        and not UsdGeom.ModelAPI(prim).GetExtentsHintAttr().HasAuthoredValue()
    ):
        findings.append({"code": "model_extents_hint_missing", "prim_path": path, "kind": kind})

    return path if is_component else component


def always_invisible(attributes: tuple[Usd.Attribute, ...]) -> bool:
    """Test held visibility samples across a prim and its visible ancestors."""
    times = sorted({time for attr in attributes for time in attr.GetTimeSamples()})
    if not times:
        return any(attr.Get() == UsdGeom.Tokens.invisible for attr in attributes)
    return all(any(attr.Get(time) == UsdGeom.Tokens.invisible for attr in attributes) for time in times)


def check_imageable(
    prim: Usd.Prim,
    path: str,
    context: PrimContext,
    purposes: dict[str, dict[str, str]],
    findings: list[dict],
) -> PrimContext:
    """Record authored purpose and visibility issues and propagate opinions."""
    imageable = UsdGeom.Imageable(prim)
    if not imageable:
        return context
    purpose_attr = imageable.GetPurposeAttr()
    purpose = context.purpose
    if purpose_attr.HasAuthoredValue():
        value = purpose_attr.Get()
        if purpose and value != purpose[1] and purpose[1] != UsdGeom.Tokens.default_:
            findings.append(
                {
                    "code": "purpose_overrides_ancestor",
                    "prim_path": path,
                    "purpose": value,
                    "ancestor_path": purpose[0],
                    "ancestor_purpose": purpose[1],
                }
            )
        purpose = (path, value)
    visibility_attr = imageable.GetVisibilityAttr()
    visibility = context.visibility
    if visibility_attr.HasAuthoredValue():
        visibility += (visibility_attr,)
    if prim.IsA(UsdGeom.Boundable):
        if purpose and purpose[1] in (UsdGeom.Tokens.render, UsdGeom.Tokens.proxy):
            purposes[context.component or "/"].setdefault(purpose[1], path)
        if visibility and always_invisible(visibility):
            findings.append({"code": "geometry_always_invisible", "prim_path": path})
    return PrimContext(context.component, purpose, visibility)


def check_instancing(
    prim: Usd.Prim,
    path: str,
    checked_prototypes: set[Sdf.Path],
    findings: list[dict],
) -> None:
    """Catch a no-op instancing flag and transform ops ignored on point prototypes."""
    if (
        prim.IsActive()
        and prim.IsLoaded()
        and prim.IsInstanceable()
        and not prim.IsInstance()
        and not prim.HasAuthoredReferences()
        and not prim.HasAuthoredPayloads()
    ):
        findings.append({"code": "instanceable_without_shared_content", "prim_path": path})
    if not prim.IsA(UsdGeom.PointInstancer):
        return

    targets = UsdGeom.PointInstancer(prim).GetPrototypesRel().GetForwardedTargets()
    for target in targets:
        if not target.IsPrimPath() or target in checked_prototypes:
            continue
        checked_prototypes.add(target)
        prototype = prim.GetStage().GetPrimAtPath(target)
        xformable = UsdGeom.Xformable(prototype)
        if not xformable:
            continue
        ordered = {op.GetAttr().GetName() for op in xformable.GetOrderedXformOps()}
        ignored = sorted(
            attr.GetName()
            for attr in prototype.GetAuthoredAttributes()
            if attr.GetName().startswith("xformOp:") and attr.HasAuthoredValue() and attr.GetName() not in ordered
        )
        if ignored:
            findings.append(
                {
                    "code": "prototype_transform_op_ignored",
                    "prim_path": str(target),
                    "instancer_path": path,
                    "ops": ignored,
                }
            )


def contextual_prims(prims: Iterable[Usd.Prim], *, include_inactive: bool) -> Iterable[Usd.Prim]:
    """Walk each instance in scene order for inherited visibility and purpose."""
    for prim in prims:
        if prim.IsInPrototype() or prim.IsPrototype():
            continue
        if prim.IsInstance() and include_inactive:
            predicate = Usd.TraverseInstanceProxies(Usd.PrimAllPrimsPredicate)
            for proxy in Usd.PrimRange(prim, predicate):
                if skip_reason(proxy, include_inactive=True) is None:
                    yield proxy
        elif prim.IsInstance():
            yield from Usd.PrimRange(prim, Usd.TraverseInstanceProxies())
        else:
            yield prim


def analyze_structure(
    stage: Usd.Stage,
    prims: Iterable[Usd.Prim],
    used_layers: Iterable[Sdf.Layer],
    shown: Callable[[str], str],
    error_log: CheckErrorLog,
    *,
    include_inactive: bool = False,
) -> list[dict]:
    """Inspect hierarchy, visibility, purpose, instancing, and authored units."""
    findings = layer_unit_findings(stage, used_layers, error_log)
    contexts: dict[str, PrimContext] = {}
    purposes: dict[str, dict[str, str]] = defaultdict(dict)
    checked_prototypes: set[Sdf.Path] = set()
    for prim in contextual_prims(prims, include_inactive=include_inactive):
        path = str(prim.GetPath())
        inherited = contexts.get(str(prim.GetParent().GetPath()), PrimContext())
        component = check_model(prim, path, inherited.component, findings)
        context = PrimContext(component, inherited.purpose, inherited.visibility)
        contexts[path] = check_imageable(prim, path, context, purposes, findings)
        if not prim.IsInstanceProxy() or shown(str(prim.GetPrimInPrototype().GetPath())) == path:
            check_instancing(prim, path, checked_prototypes, findings)

    for scope, observed in sorted(purposes.items()):
        if len(observed) == 1:
            purpose, example = next(iter(observed.items()))
            findings.append(
                {
                    "code": "purpose_counterpart_missing",
                    "prim_path": scope,
                    "purpose": purpose,
                    "example_prim_path": example,
                    "missing_purpose": UsdGeom.Tokens.proxy
                    if purpose == UsdGeom.Tokens.render
                    else UsdGeom.Tokens.render,
                }
            )
    return findings
