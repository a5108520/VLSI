"""Run registered checks over a snapshot and filter their findings."""

from __future__ import annotations

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import CheckFinding, DesignModel, Severity

from . import checks as _checks  # noqa: F401  (registers CONN001..CONN012)
from . import interface_checks as _icheck  # noqa: F401  (registers IF001..IF007)
from .base import CheckContext, registered_checks

_ORDER = {Severity.NOTE: 0, Severity.WARNING: 1, Severity.ERROR: 2, Severity.FATAL: 3}


def run_checks(model: DesignModel, check_ids: list[str] | None = None) -> tuple[CheckFinding, ...]:
    """Pure function of the model. Canonical (stored) order is by finding id, so a snapshot
    round-trips equal; use ``sort_for_display`` for severity-first output."""
    ctx = CheckContext(model)
    chosen = registered_checks()
    if check_ids is not None:
        unknown = [c for c in check_ids if c not in chosen]
        if unknown:
            raise KeyError(f"unknown check id(s): {', '.join(unknown)}")
        chosen = {k: v for k, v in chosen.items() if k in check_ids}
    found: dict[str, CheckFinding] = {}
    for check in chosen.values():
        for f in check.run(ctx):
            found.setdefault(f.id, f)
    return tuple(sorted(found.values(), key=lambda f: f.id))


def sort_for_display(findings):
    """Severity descending, then check, instance, endpoint."""
    return sorted(findings, key=lambda f: (-_ORDER[f.severity], f.check_id, f.instance_path or "",
                                           f.endpoint_path or "", f.fingerprint))


def filter_findings(findings, severity: Severity | None = None, instance: str | None = None,
                    category: str | None = None, check_id: str | None = None):
    """``severity`` is a floor (warning shows warnings and errors); ``instance`` is the
    instance itself or anything below it."""
    out = []
    for f in findings:
        if severity is not None and _ORDER[f.severity] < _ORDER[severity]:
            continue
        if instance is not None:
            p = f.instance_path or ""
            if not (p == instance or p.startswith(instance + ".")):
                continue
        if category is not None and f.category != category:
            continue
        if check_id is not None and f.check_id != check_id:
            continue
        out.append(f)
    return out


class CheckRunner:
    """``run(snapshot_id)``: checks a stored snapshot (the shape given in the spec)."""

    def __init__(self, store: SnapshotStore) -> None:
        self.store = store

    def run(self, snapshot_id: str, check_ids: list[str] | None = None) -> tuple[CheckFinding, ...]:
        return run_checks(self.store.load(snapshot_id), check_ids)
