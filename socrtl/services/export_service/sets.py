"""Named selection sets and stored export plans (rows of the mutable `artifacts` table; never part of a snapshot).

A selection set stores the user's ENTRIES (instance paths / glob patterns), not resolved ids, so it can be
re-resolved against any later snapshot; an entry that no longer matches is reported, not dropped silently.
A stored plan keeps its request and reproducibility hash: re-running it refuses when the design changed.
"""

from __future__ import annotations

import re
from pathlib import Path

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel

from .models import DesignSelection, ExportRequest
from .selection import SelectionError, select_instances

SET_KIND = "selection_set"
PLAN_KIND = "export_plan"
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
GLOB = re.compile(r"[*\[]")


class SetError(Exception):
    pass


def _check(name: str) -> None:
    if not NAME_RE.match(name):
        raise SetError(f"invalid name {name!r}: use letters, digits, _ . - (max 64)")


def resolve_entries(model: DesignModel, entries: list[str], name: str = "selection") -> DesignSelection:
    paths = [e for e in entries if not GLOB.search(e)]
    patterns = [e for e in entries if GLOB.search(e)]
    return select_instances(model, name, paths=paths, patterns=patterns)


def save_set(store: SnapshotStore, model: DesignModel, name: str, entries: list[str]) -> DesignSelection:
    _check(name)
    sel = resolve_entries(model, entries, name)  # refuses to store a set that selects nothing now
    store.put_artifact(SET_KIND, name, {"entries": entries, "count": len(sel.object_paths)}, model.snapshot_id)
    return sel


def load_set(store: SnapshotStore, model: DesignModel, name: str) -> DesignSelection:
    body = store.get_artifact(SET_KIND, name)
    if body is None:
        known = [r["name"] for r in store.list_artifacts(SET_KIND)]
        raise SetError(f"no selection set {name!r}" + (f" (known: {', '.join(known)})" if known else ""))
    try:
        return resolve_entries(model, body["entries"], name)
    except SelectionError as exc:
        raise SetError(f"selection set {name!r} no longer resolves in snapshot {model.snapshot_id}: {exc}") from exc


def save_plan(store: SnapshotStore, plan) -> str:
    store.put_artifact(PLAN_KIND, plan.export_id, {"request": plan.request.model_dump(mode="json"),
                                                   "entries": plan.selection.object_paths if plan.selection else [],
                                                   "reproducibility_hash": plan.reproducibility_hash, "status": plan.status},
                       plan.base_snapshot_id)
    return plan.export_id


def load_plan(store: SnapshotStore, plan_id: str) -> tuple[ExportRequest, list[str], str]:
    body = store.get_artifact(PLAN_KIND, plan_id)
    if body is None:
        raise SetError(f"no stored plan {plan_id!r}")
    return ExportRequest(**body["request"]), body["entries"], body["reproducibility_hash"]
