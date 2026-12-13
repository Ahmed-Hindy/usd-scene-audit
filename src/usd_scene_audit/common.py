"""Shared USD traversal, path, and report helpers."""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pxr import Tf, Usd

from usd_scene_audit.traversal import prototype_prims, skip_reason, stage_prims

MAX_EXAMPLES = 80
BASE_CONTAINER_NAMES = frozenset({"geo", "mtl", "materials", "render", "proxy", "lod", "payload"})


def add_example(bucket: list, value: Any, limit: int = MAX_EXAMPLES) -> None:
    """Append a candidate up to the report's example cap."""
    if len(bucket) < limit:
        bucket.append(value)


def normalized_path(path: str) -> str:
    """Collapse generated prototype numbers for easier cross-run comparison."""
    return PROTOTYPE_ROOT_PATTERN.sub("/<prototype>", path)


def open_stage(stage_path: Path, *, load: Usd.Stage.InitialLoadSet = Usd.Stage.LoadAll) -> Usd.Stage:
    """Open a stage and raise a readable error when USD cannot open it."""
    try:
        stage = Usd.Stage.Open(str(stage_path), load=load)
    except Tf.ErrorException as error:
        details = " ".join(str(error).split())
        raise RuntimeError(f"Could not open stage {stage_path}: {details}") from error
    if stage is None:
        raise RuntimeError(f"Could not open stage: {stage_path}")
    return stage


class PhaseTimer:
    """Collect wall-clock timings for broad audit phases."""

    def __init__(self) -> None:
        self.timings: defaultdict[str, float] = defaultdict(float)

    @contextmanager
    def phase(self, name: str):
        """Accumulate elapsed seconds under a named phase."""
        started = time.perf_counter()
        try:
            yield
        finally:
            self.timings[name] += time.perf_counter() - started

    def merge(self, other: PhaseTimer) -> None:
        """Add another worker's accumulated phase times."""
        for phase, elapsed in other.timings.items():
            self.timings[phase] += elapsed

    def rounded(self) -> dict[str, float]:
        """Return timings rounded for stable JSON output."""
        return {key: round(value, 3) for key, value in sorted(self.timings.items())}


class CheckErrorLog:
    """Record checks that failed to run.

    A check that raised and a check that passed used to produce identical
    output: nothing. For an audit tool that is the worst failure mode, because
    "0 issues" cannot be distinguished from "the analysis partially failed".

    Failures are recorded rather than narrowed away on purpose. One unusual prim
    must not abort a multi-minute audit of a large stage, so the broad catch
    stays -- what changes is that it is no longer silent. The recorded exception
    types are what will tell us which excepts can safely be narrowed later.
    """

    def __init__(self, limit: int = 40) -> None:
        self.entries: list[dict[str, str]] = []
        self.failures: list[dict[str, str]] = []
        self.count = 0
        self.limit = limit

    def record(self, check: str, subject: str, error: BaseException) -> None:
        """Record one failed check, keeping the example list bounded."""
        self.count += 1
        row = {"check": check, "subject": subject, "error": f"{type(error).__name__}: {error}"}
        self.failures.append(row)
        add_example(self.entries, row, self.limit)

    def merge(self, other: CheckErrorLog) -> None:
        """Append a worker's errors while keeping the traversal-order cap."""
        self.count += other.count
        self.failures.extend(other.failures)
        remaining = max(0, self.limit - len(self.entries))
        self.entries.extend(other.entries[:remaining])

    def as_report(self) -> dict[str, Any]:
        """Return a JSON-friendly summary of failed checks."""
        return {"count": self.count, "examples": self.entries}


PROTOTYPE_ROOT_PATTERN = re.compile(r"^/__Prototype_\d+")


class PrototypePaths:
    """Stable names and a stable order for a stage's instancing prototypes.

    OpenUSD numbers prototypes ``/__Prototype_1``, ``/__Prototype_2``, ... in an
    order that changes between opens of the same stage, even in one process
    with one hash seed. A report that iterates ``GetPrototypes()`` or prints a
    raw prototype path therefore differs from run to run.

    Each prototype is named after its first instance in sorted path order, with
    any enclosing prototype resolved the same way, so ``/__Prototype_7/Body``
    is reported as ``/World/Asset_0/Body`` -- the instance-proxy path of the
    first instance that shares it. Prototypes are visited in that order.

    Only report output uses these names. Lookups such as material binding
    resolution keep the real prototype path, because an instance proxy can
    resolve differently.
    """

    def __init__(self, stage: Usd.Stage) -> None:
        self._prototypes = {str(prototype.GetPath()): prototype for prototype in stage.GetPrototypes()}
        self._labels: dict[str, str] = {}

    def label(self, prototype_root: str) -> str:
        """Return the stable name for a prototype root path."""
        if prototype_root not in self._labels:
            instances = self._prototypes[prototype_root].GetInstances()
            # Nesting is acyclic, so resolving enclosing prototypes terminates.
            self._labels[prototype_root] = min(
                (self.stable(str(instance.GetPath())) for instance in instances), default=prototype_root
            )
        return self._labels[prototype_root]

    def stable(self, path: str) -> str:
        """Return ``path`` with a leading prototype root replaced by its stable name."""
        match = PROTOTYPE_ROOT_PATTERN.match(path)
        if match is None or match.group(0) not in self._prototypes:
            return path
        return self.label(match.group(0)) + path[match.end() :]

    def ordered(self) -> list[Usd.Prim]:
        """Return the prototypes sorted by stable name."""
        return [self._prototypes[root] for root in sorted(self._prototypes, key=self.label)]

    def __len__(self) -> int:
        return len(self._prototypes)


def iter_prims_with_prototypes(
    stage: Usd.Stage,
    *,
    include_inactive: bool = False,
    paths: PrototypePaths | None = None,
    skips: Counter | None = None,
):
    """Yield ordinary and prototype prims in stable traversal order."""
    paths = PrototypePaths(stage) if paths is None else paths
    if skips is not None:
        ranges = [stage.TraverseAll(), *(Usd.PrimRange.AllPrims(proto) for proto in paths.ordered())]
        for prim_range in ranges:
            for prim in prim_range:
                reason = skip_reason(prim, include_inactive=include_inactive)
                if reason is None:
                    yield prim
                else:
                    skips[reason] += 1
        return
    yield from stage_prims(stage, include_inactive=include_inactive)
    for prototype in paths.ordered():
        yield from prototype_prims(prototype, include_inactive=include_inactive)


def prims_with_prototypes(
    stage: Usd.Stage,
    *,
    include_inactive: bool = False,
    paths: PrototypePaths | None = None,
    skips: Counter | None = None,
) -> tuple[list[Usd.Prim], int]:
    """Return a reusable traversal and its number of instancing prototypes."""
    paths = PrototypePaths(stage) if paths is None else paths
    return list(iter_prims_with_prototypes(stage, include_inactive=include_inactive, paths=paths, skips=skips)), len(
        paths
    )
