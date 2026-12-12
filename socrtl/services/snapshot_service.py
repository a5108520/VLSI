"""Which snapshots the database keeps, and cleaning up the rest.

Every compile records a full, immutable snapshot of the design model (tens of MB on a real SoC). Kinds:

* **checkpoint** - made by Build & Check (GUI), ``socbuilder compile``, a project's first build / desktop open, and the end of
  a recipe run. Kept until a cleanup that explicitly includes checkpoints.
* **auto** - the snapshot of an applied change (apply / revert / recipe step) while *auto snapshot* is on. Kept.
* **working** - the snapshot of an applied change while auto snapshot is off (the default): the model has to follow the
  files, so the design is still recompiled, but the NEXT compile discards it (it is superseded). At most one exists.

Never discarded: the latest snapshot, the first one (baseline), and any snapshot an artifact (selection set, export plan,
...) refers to. A snapshot is discarded whole (``SnapshotStore.discard``); none is ever modified.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import asdict, dataclass
from typing import Any

from socrtl.model.persistence import SnapshotStore

_MARKS = ("checkpoint", "auto")


class SnapshotPolicyError(Exception):
    pass


def _now() -> str:
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds")


def settings(store: SnapshotStore) -> dict[str, Any]:
    return {"auto": False, **(store.get_artifact("settings", "snapshots") or {})}


def set_auto(store: SnapshotStore, on: bool) -> dict[str, Any]:
    s = {**settings(store), "auto": bool(on)}
    store.put_artifact("settings", "snapshots", s)
    return s


def mark_checkpoint(store: SnapshotStore, snapshot_id: str, **extra: Any) -> None:
    store.put_artifact("checkpoint", snapshot_id, {"at": _now(), **extra}, snapshot_id)


def _marks(store: SnapshotStore) -> dict[str, dict[str, dict[str, Any]]]:
    return {k: {a["name"]: a for a in store.list_artifacts(k)} for k in _MARKS}


def protected(store: SnapshotStore) -> dict[str, str]:
    """Snapshots that are never discarded, with the reason."""
    rows = store.list_snapshots()
    out: dict[str, str] = {}
    if rows:
        out[rows[0]["snapshot_id"]] = "first build (baseline)"
    for kind, name, sid in store.connection.execute(
            "SELECT kind, name, snapshot_id FROM artifacts WHERE snapshot_id IS NOT NULL "
            "AND kind NOT IN (?, ?, 'settings', 'build')", _MARKS):
        out.setdefault(sid, f"used by {kind.replace('_', ' ')} '{name}'")
    latest = store.latest_snapshot_id()
    if latest:
        out[latest] = "latest"
    return out


def kind_of(sid: str, marks: dict[str, dict[str, dict[str, Any]]], first: str | None) -> str:
    if sid in marks["checkpoint"] or sid == first:
        return "checkpoint"
    return "auto" if sid in marks["auto"] else "working"


def listing(store: SnapshotStore, sizes: bool = False) -> list[dict[str, Any]]:
    """Every snapshot (oldest first): ``kind``, ``protected`` (reason or None), ``at`` (checkpoint time), and with
    ``sizes`` an estimate ``bytes`` (its share of the used part of the file)."""
    rows = store.list_snapshots()
    marks = _marks(store)
    prot = protected(store)
    first = rows[0]["snapshot_id"] if rows else None
    share: dict[str, int] = {}
    if sizes and rows:
        per = store.rows_per_snapshot()               # snapshots kept as rows (the latest)
        packed = store.archived_bytes()               # older snapshots: one compressed block each
        use = store.file_usage()
        used = max(0, use["bytes"] - use["free_bytes"] - sum(packed.values()))
        total = sum(per.values()) or 1
        share = {sid: int(used * n / total) for sid, n in per.items()}
        share.update(packed)
    out = []
    for r in rows:
        sid = r["snapshot_id"]
        k = kind_of(sid, marks, first)
        mark = marks.get(k, {}).get(sid, {})
        out.append({**r, "kind": k, "checkpoint": k == "checkpoint", "at": mark.get("at") or r["created_at"],
                    **({"checkpoint_at": mark["at"]} if k == "checkpoint" and mark.get("at") else {}),
                    **({"recipe": mark["recipe"]} if mark.get("recipe") else {}),
                    "protected": prot.get(sid), **({"bytes": share.get(sid, 0)} if sizes else {})})
    return out


def after_compile(store: SnapshotStore, previous: str | None, new: str, *, checkpoint: bool = False,
                  **extra: Any) -> dict[str, Any]:
    """Apply the policy after a compile that produced ``new`` (``previous`` = the latest before it).

    ``checkpoint``: mark ``new`` as a checkpoint (an explicit build). Otherwise (an applied change) with auto snapshot on,
    ``new`` is kept as ``auto``. Either way, with auto snapshot off a superseded WORKING ``previous`` is discarded. Then
    every other snapshot is stored compressed (``SnapshotStore.archive_older``): only ``new`` keeps its rows."""
    marks = _marks(store)
    if checkpoint:
        mark_checkpoint(store, new, **extra)
    elif settings(store)["auto"] and new not in marks["checkpoint"]:
        store.put_artifact("auto", new, {"at": _now(), **extra}, new)
    discarded: list[str] = []
    if previous and previous != new and not settings(store)["auto"]:
        rows = store.list_snapshots()
        first = rows[0]["snapshot_id"] if rows else None
        if kind_of(previous, marks, first) == "working" and previous not in protected(store):
            discarded = store.discard([previous])
    archived = store.archive_older(keep=new)
    return {"snapshot_id": new, "archived": archived, "kind": "checkpoint" if checkpoint else kind_of(new, _marks(store), None),
            "discarded": discarded}


@dataclass
class CleanPlan:
    remove: list[dict[str, Any]]
    keep: list[dict[str, Any]]
    bytes: int            # estimated size the removed snapshots take
    file_bytes: int
    free_bytes: int       # already free inside the file (compact returns it too)
    done: bool = False
    compacted: bool = False
    file_bytes_after: int | None = None
    kept_sources_removed: int = 0   # copies kept for review reports that no snapshot uses any more

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def plan_clean(store: SnapshotStore, *, keep_last: int = 0, older_than_days: float | None = None,
               include_checkpoints: bool = False, keep_auto: bool = False, ids: list[str] | None = None) -> CleanPlan:
    """What a cleanup would remove.

    ``ids``: exactly these snapshots (any kind, checkpoints included: the user picked them); refused as a whole if one is
    unknown or protected (latest, first build, used by an artifact) - the message says which and why. The rules are
    then ignored. Without ``ids``: working and auto snapshots (``keep_auto`` keeps auto ones; ``include_checkpoints``
    also checkpoints), except the protected ones, the ``keep_last`` newest of the candidates and, with
    ``older_than_days``, the younger ones."""
    if keep_last < 0:
        raise SnapshotPolicyError("keep_last must be >= 0")
    rows = listing(store, sizes=True)
    if ids is not None:
        by = {r["snapshot_id"]: r for r in rows}
        want = list(dict.fromkeys(ids))
        unknown = [s for s in want if s not in by]
        if unknown:
            raise SnapshotPolicyError(f"unknown snapshot(s): {', '.join(unknown)}")
        prot = [f"{s} ({by[s]['protected']})" for s in want if by[s]["protected"]]
        if prot:
            raise SnapshotPolicyError(f"cannot remove: {'; '.join(prot)}")
        sel = set(want)
        cand = [r for r in rows if r["snapshot_id"] in sel]
        use = store.file_usage()
        return CleanPlan(remove=cand, keep=[r for r in rows if r["snapshot_id"] not in sel],
                         bytes=sum(r["bytes"] for r in cand), file_bytes=use["bytes"], free_bytes=use["free_bytes"])
    kinds = {"working"} | (set() if keep_auto else {"auto"}) | ({"checkpoint"} if include_checkpoints else set())
    cand = [r for r in rows if not r["protected"] and r["kind"] in kinds]
    if older_than_days is not None:
        cut = _dt.datetime.now(_dt.UTC) - _dt.timedelta(days=older_than_days)

        def old(r: dict[str, Any]) -> bool:
            try:
                t = _dt.datetime.fromisoformat(str(r["created_at"]).replace("Z", "+00:00"))
            except ValueError:
                return False
            return (t if t.tzinfo else t.replace(tzinfo=_dt.UTC)) < cut
        cand = [r for r in cand if old(r)]
    if keep_last:
        cand = cand[:-keep_last] if len(cand) > keep_last else []
    ids = {r["snapshot_id"] for r in cand}
    use = store.file_usage()
    return CleanPlan(remove=cand, keep=[r for r in rows if r["snapshot_id"] not in ids], bytes=sum(r["bytes"] for r in cand),
                     file_bytes=use["bytes"], free_bytes=use["free_bytes"])


def clean(store: SnapshotStore, *, compact: bool = True, **kw: Any) -> CleanPlan:
    """Discard what ``plan_clean`` lists, store the other older snapshots compressed (a database from before that
    format), then (``compact``) VACUUM so the file shrinks."""
    p = plan_clean(store, **kw)
    store.discard([r["snapshot_id"] for r in p.remove])
    archived = store.archive_older()
    if compact and (p.remove or p.free_bytes or archived):
        store.compact()
        p.compacted = True
    if p.remove:
        from socrtl.services.review_service import prune_sources

        p.kept_sources_removed = prune_sources(store)
    p.done = True
    p.file_bytes_after = store.file_usage()["bytes"]
    return p


def mb(n: int | None) -> str:
    return "-" if n is None else f"{n / 1048576:.1f} MB"
