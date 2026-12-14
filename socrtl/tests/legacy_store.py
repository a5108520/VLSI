"""Write a snapshot the way versions up to 2026.12.25 did (schema 8: one row per object, promoted columns + JSON).

Databases from those versions are still opened and read; tests use this to build such a database::

    monkeypatch.setattr(store, "_save_packed", rows_writer(store))
"""

from __future__ import annotations

from typing import Any, Callable

from socrtl.model.persistence.store import TABLES, SnapshotStore, _sql_value


def save_rows(store: SnapshotStore, sid: str, model: Any) -> None:
    c = store.connection
    for t in TABLES:
        cols = ["snapshot_id", "id", *[c_ for c_, _ in t.columns], "data"]
        sql = f"INSERT INTO {t.name} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"
        c.executemany(sql, [
            (sid, getattr(e, t.id_attr), *[_sql_value(getattr(e, a)) for _, a in t.columns], e.model_dump_json())
            for e in getattr(model, t.attr)])


def rows_writer(store: SnapshotStore) -> Callable[[str, Any], None]:
    return lambda sid, model: save_rows(store, sid, model)
