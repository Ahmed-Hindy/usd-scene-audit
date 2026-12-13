"""USD traversal options and coverage reporting shared by all audits."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

from pxr import Usd


def skip_reason(prim: Usd.Prim, *, include_inactive: bool) -> str | None:
    """Explain why a composed prim is outside the requested audit traversal."""
    if not prim.IsActive() and not include_inactive:
        return "inactive"
    if not prim.IsDefined():
        return "undefined"
    if prim.IsAbstract():
        return "abstract"
    # USD considers every inactive prim unloaded even when its authored data is
    # directly available. This is distinct from having an unloaded payload.
    if prim.IsActive() and not prim.IsLoaded():
        return "unloaded"
    return None


def stage_prims(stage: Usd.Stage, *, include_inactive: bool = False) -> Iterator[Usd.Prim]:
    """Yield ordinary composed prims in USD traversal order."""
    if not include_inactive:
        yield from stage.Traverse()
        return
    yield from (prim for prim in stage.TraverseAll() if skip_reason(prim, include_inactive=True) is None)


def prototype_prims(prototype: Usd.Prim, *, include_inactive: bool = False) -> Iterator[Usd.Prim]:
    """Yield composed prims in one instancing prototype."""
    if not include_inactive:
        yield from Usd.PrimRange(prototype)
        return
    yield from (prim for prim in Usd.PrimRange.AllPrims(prototype) if skip_reason(prim, include_inactive=True) is None)


def traversal_coverage(stage: Usd.Stage, *, include_inactive: bool = False, skips: Counter | None = None) -> dict:
    """Count visible skipped prims and list the stage's known unloaded payloads.

    Descendants uncomposed by deactivation or unloading are unavailable to USD
    traversal, so the counts cover prims which USD can see on this stage.
    """
    if skips is None:
        skips = Counter(skip_reason(prim, include_inactive=include_inactive) for prim in stage.TraverseAll())
        for prototype in stage.GetPrototypes():
            skips.update(
                skip_reason(prim, include_inactive=include_inactive) for prim in Usd.PrimRange.AllPrims(prototype)
            )
    unloaded = sorted(str(path) for path in set(stage.FindLoadable()) - set(stage.GetLoadSet()))
    return {
        "include_inactive": include_inactive,
        "skipped_inactive_prim_count": skips["inactive"],
        "skipped_undefined_prim_count": skips["undefined"],
        "skipped_abstract_prim_count": skips["abstract"],
        "skipped_unloaded_prim_count": skips["unloaded"],
        "unloaded_payload_count": len(unloaded),
        "unloaded_payload_paths": unloaded,
    }
