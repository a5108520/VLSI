"""Run registered checks over a snapshot and filter their findings."""

from __future__ import annotations

from typing import Any

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import CheckFinding, DesignModel, Severity

from . import checks as _checks  # noqa: F401  (registers CONN001..CONN012, COMB001)
from . import interface_checks as _icheck  # noqa: F401  (registers IF001..IF007)
from .base import CheckContext, registered_checks

_ORDER = {Severity.NOTE: 0, Severity.WARNING: 1, Severity.ERROR: 2, Severity.FATAL: 3}


def run_checks(model: DesignModel, check_ids: list[str] | None = None,
               *, config: dict[str, Any] | None = None) -> tuple[CheckFinding, ...]:
    """Pure function of the model. Canonical (stored) order is by finding id, so a snapshot
    round-trips equal; use ``sort_for_display`` for severity-first output.

    Optional ``config`` (or ``model.project.config["checks"]`` from ``project.yaml``):
    ``{"disable": ["CONN002"], "severity": {"CONN005": "warning"}}``.
    """
    ctx = CheckContext(model)
    chosen = registered_checks()
    cfg = config if config is not None else ((model.project.config or {}).get("checks") or {})
    disabled = set(cfg.get("disable") or ())
    sev_overrides: dict[str, Severity] = {
        cid: (sev if isinstance(sev, Severity) else Severity(str(sev).lower()))
        for cid, sev in (cfg.get("severity") or {}).items()
    }
    if check_ids is not None:
        unknown = [c for c in check_ids if c not in chosen]
        if unknown:
            raise KeyError(f"unknown check id(s): {', '.join(unknown)}")
        chosen = {k: v for k, v in chosen.items() if k in check_ids}
    elif disabled:
        chosen = {k: v for k, v in chosen.items() if k not in disabled}
    found: dict[str, CheckFinding] = {}
    for check in chosen.values():
        override = sev_overrides.get(check.check_id)
        for f in check.run(ctx):
            if override is not None and f.severity != override:
                f = f.model_copy(update={"severity": override})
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

    def run(self, snapshot_id: str, check_ids: list[str] | None = None,
            *, config: dict[str, Any] | None = None) -> tuple[CheckFinding, ...]:
        return run_checks(self.store.load(snapshot_id), check_ids, config=config)
