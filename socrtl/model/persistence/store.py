"""SQLite snapshot store.

Snapshots are immutable: ``save`` inserts a complete snapshot in one
transaction and seals it; the database itself (triggers) refuses any later
UPDATE/DELETE or INSERT into a sealed snapshot. Saving a model whose snapshot
ID already exists is a no-op (same ID == same inputs == same content).

Storage: a snapshot is saved PACKED (``snapshot_chunks``): every table of it as
compressed chunks of about 20,000 objects, in id order. Rows with promoted
columns, 17 indexes and a JSON copy each took 176 GB on a 125k-instance design.
Databases from before keep their forms readable: the latest snapshot as rows,
older ones as ONE compressed block each (``snapshot_archive``). ``load`` reads all
three, and content never changes: a snapshot is archived only after its block
was read back and found identical (``archive``).

NOTE: use a local disk for the database. SQLite file locking is unreliable on
network shares (SMB/NFS), and WAL mode is deliberately NOT enabled for that
reason.
"""

from __future__ import annotations

import json
import os
import sqlite3
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from socrtl.model.schema.design_model import DesignModel
from socrtl.model.schema.entities import (
    CheckFinding,
    Compilation,
    ConnectivityEdge,
    DataType,
    Definition,
    DefinitionSyntax,
    Diagnostic,
    Endpoint,
    EndpointConnectivitySummary,
    Expression,
    ExpressionOperand,
    Instance,
    InstanceParameter,
    InstanceSyntax,
    InterfaceGroup,
    Parameter,
    Port,
    PortConnection,
    Process,
    ProcessTree,
    Project,
    Reference,
    Signal,
    SourceFile,
    SourceRegion,
)

SCHEMA_VERSION = 10
CHUNK = 20_000          # objects per packed chunk
_LEVEL = 3              # zlib level: near level 6's size, about twice as fast on tens of GB of JSON


class StoreError(Exception):
    pass


@dataclass(frozen=True)
class _Table:
    name: str
    attr: str  # DesignModel field
    cls: type[BaseModel]
    columns: tuple[tuple[str, str], ...]  # (sql column, entity attribute)
    id_attr: str = "id"
    where: str | None = None  # restricts which rows of a shared table this entry loads


# Insert order only matters for readability: all FKs are deferred.
TABLES: tuple[_Table, ...] = (
    _Table("source_files", "files", SourceFile,
           (("path", "path"), ("rel_path", "rel_path"), ("sha256", "sha256"), ("origin", "origin"))),
    _Table("source_regions", "regions", SourceRegion,
           (("file_id", "file_id"), ("start_byte", "start_byte"), ("end_byte", "end_byte"),
            ("origin", "origin"))),
    _Table("definitions", "definitions", Definition,
           (("name", "name"), ("kind", "kind"), ("region_id", "region_id"))),
    _Table("ports", "ports", Port,
           (("definition_id", "definition_id"), ("name", "name"), ("direction", "direction"),
            ("idx", "index"), ("region_id", "region_id"))),
    _Table("parameters", "parameters", Parameter,
           (("definition_id", "definition_id"), ("name", "name"), ("region_id", "region_id"))),
    _Table("signals", "signals", Signal,
           (("definition_id", "definition_id"), ("name", "name"), ("kind", "kind"),
            ("port_id", "port_id"), ("region_id", "region_id"))),
    _Table("processes", "processes", Process,
           (("definition_id", "definition_id"), ("kind", "kind"), ("region_id", "region_id"))),
    _Table("instances", "instances", Instance,
           (("path", "path"), ("parent_id", "parent_id"), ("definition_id", "definition_id"),
            ("is_top", "is_top"), ("region_id", "region_id"))),
    _Table("definition_syntax", "definition_syntax", DefinitionSyntax,
           (("definition_id", "definition_id"), ("ports_style", "ports_style"))),
    _Table("endpoint_references", "references", Reference,
           (("definition_id", "definition_id"), ("target_definition_id", "target_definition_id"),
            ("target_name", "target_name"), ("region_id", "region_id"), ("hierarchical", "hierarchical"))),
    _Table("instance_syntax", "instance_syntax", InstanceSyntax,
           (("instance_id", "instance_id"), ("statement_region_id", "statement_region_id"),
            ("instances_in_statement", "instances_in_statement"))),
    _Table("expressions", "expressions", Expression,
           (("kind", "kind"), ("text", "text"), ("region_id", "region_id"),
            ("owner_id", "owner_id"), ("role", "role"), ("endpoint_id", "endpoint_id"),
            ("width", "width"))),
    _Table("expression_operands", "expression_operands", ExpressionOperand,
           (("expression_id", "expression_id"), ("ordinal", "ordinal"),
            ("operand_id", "operand_id"))),
    _Table("process_trees", "process_trees", ProcessTree,
           (("instance_id", "instance_id"), ("process", "process"), ("kind", "kind"), ("region_id", "region_id"))),
    _Table("port_connections", "port_connections", PortConnection,
           (("instance_id", "instance_id"), ("port_name", "port_name"), ("port_id", "port_id"),
            ("expression_id", "expression_id"), ("region_id", "region_id"))),
    _Table("data_types", "data_types", DataType,
           (("text", "text"), ("width", "width"), ("signed", "signed"))),
    _Table("instance_parameters", "instance_parameters", InstanceParameter,
           (("instance_id", "instance_id"), ("name", "name"), ("value", "value"))),
    _Table("endpoints", "endpoints", Endpoint,
           (("instance_id", "instance_id"), ("kind", "kind"), ("name", "name"), ("path", "path"),
            ("direction", "direction"), ("data_type_id", "data_type_id"), ("width", "width"),
            ("region_id", "region_id"))),
    _Table("connectivity_edges", "edges", ConnectivityEdge,
           (("kind", "kind"), ("layer", "layer"), ("source_id", "source_id"),
            ("source_lsb", "source_lsb"), ("target_id", "target_id"),
            ("target_lsb", "target_lsb"), ("width", "width"),
            ("target_width", "target_width"), ("mapping", "mapping"),
            ("binding_id", "binding_id"), ("region_id", "region_id")),
           where="layer = 'HIERARCHICAL'"),
    _Table("connectivity_edges", "resolved_edges", ConnectivityEdge,
           (("kind", "kind"), ("layer", "layer"), ("source_id", "source_id"),
            ("source_lsb", "source_lsb"), ("target_id", "target_id"),
            ("target_lsb", "target_lsb"), ("width", "width"),
            ("target_width", "target_width"), ("mapping", "mapping"),
            ("binding_id", "binding_id"), ("region_id", "region_id")),
           where="layer = 'RESOLVED'"),
    _Table("endpoint_connectivity_summary", "endpoint_summaries", EndpointConnectivitySummary,
           (("width", "width"), ("in_edges", "in_edges"), ("out_edges", "out_edges"),
            ("has_unknown_in", "has_unknown_in"), ("has_const_in", "has_const_in"),
            ("fully_driven", "fully_driven")), id_attr="endpoint_id"),
    _Table("interface_groups", "interface_groups", InterfaceGroup,
           (("instance_id", "instance_id"), ("name", "name"), ("kind", "kind"),
            ("protocol", "protocol"), ("role", "role"), ("source", "source"))),
    _Table("check_findings", "check_findings", CheckFinding,
           (("check_id", "check_id"), ("severity", "severity"), ("category", "category"),
            ("instance_id", "instance_id"), ("endpoint_id", "endpoint_id"),
            ("region_id", "region_id"), ("fingerprint", "fingerprint"))),
    _Table("diagnostics", "diagnostics", Diagnostic,
           (("severity", "severity"), ("stage", "stage"), ("code", "code"),
            ("region_id", "region_id"))),
)


def _trigger_ddl() -> str:
    return "\n".join(_trigger_parts())


def _trigger_parts() -> list[str]:
    parts = [
        # snapshots: insert unsealed only; the sole legal UPDATE is sealed 0->1.
        "CREATE TRIGGER IF NOT EXISTS trg_snapshots_ins BEFORE INSERT ON snapshots "
        "WHEN NEW.sealed != 0 BEGIN SELECT RAISE(ABORT, 'snapshots must be inserted unsealed'); END;",
        "CREATE TRIGGER IF NOT EXISTS trg_snapshots_upd BEFORE UPDATE ON snapshots "
        "WHEN NOT (OLD.sealed = 0 AND NEW.sealed = 1 AND OLD.snapshot_id = NEW.snapshot_id "
        "AND OLD.data = NEW.data) "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
        # delete: only a whole snapshot, only through SnapshotStore.discard (its id is in snapshot_discards)
        "CREATE TRIGGER IF NOT EXISTS trg_snapshots_del BEFORE DELETE ON snapshots "
        "WHEN NOT EXISTS (SELECT 1 FROM snapshot_discards WHERE snapshot_id = OLD.snapshot_id) "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
    ]
    for t in TABLES:
        parts += [
            f"CREATE TRIGGER IF NOT EXISTS trg_{t.name}_ins BEFORE INSERT ON {t.name} "
            f"WHEN EXISTS (SELECT 1 FROM snapshots WHERE snapshot_id = NEW.snapshot_id "
            f"AND sealed = 1) BEGIN SELECT RAISE(ABORT, 'snapshot is sealed'); END;",
            f"CREATE TRIGGER IF NOT EXISTS trg_{t.name}_upd BEFORE UPDATE ON {t.name} "
            f"BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
            f"CREATE TRIGGER IF NOT EXISTS trg_{t.name}_del BEFORE DELETE ON {t.name} "
            f"WHEN NOT EXISTS (SELECT 1 FROM snapshot_discards WHERE snapshot_id = OLD.snapshot_id) "
            f"BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
        ]
    parts += [   # a packed snapshot: chunks written while it is unsealed, never changed, removed only with it
        "CREATE TRIGGER IF NOT EXISTS trg_snapshot_chunks_ins BEFORE INSERT ON snapshot_chunks "
        "WHEN EXISTS (SELECT 1 FROM snapshots WHERE snapshot_id = NEW.snapshot_id AND sealed = 1) "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is sealed'); END;",
        "CREATE TRIGGER IF NOT EXISTS trg_snapshot_chunks_upd BEFORE UPDATE ON snapshot_chunks "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
        "CREATE TRIGGER IF NOT EXISTS trg_snapshot_chunks_del BEFORE DELETE ON snapshot_chunks "
        "WHEN NOT EXISTS (SELECT 1 FROM snapshot_discards WHERE snapshot_id = OLD.snapshot_id) "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
    ]
    parts += [   # a compressed snapshot: written once, never changed, removed only with its snapshot
        "CREATE TRIGGER IF NOT EXISTS trg_snapshot_archive_upd BEFORE UPDATE ON snapshot_archive "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
        "CREATE TRIGGER IF NOT EXISTS trg_snapshot_archive_del BEFORE DELETE ON snapshot_archive "
        "WHEN NOT EXISTS (SELECT 1 FROM snapshot_discards WHERE snapshot_id = OLD.snapshot_id) "
        "BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;",
    ]
    return parts


def _sql_value(v: Any) -> Any:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, str):
        return str(v)  # plain str, not a StrEnum
    return v


@dataclass(frozen=True)
class SaveResult:
    snapshot_id: str
    created: bool


class SnapshotStore:
    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        self.path = Path(path)
        self._read_only = bool(read_only)
        self._tables: set[str] | None = None
        if str(self.path) != ":memory:" and not self._read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        if self._read_only and str(self.path) != ":memory:":
            if not self.path.is_file():
                raise StoreError(f"database not found: {self.path}")
            uri = self.path.resolve().as_uri() + "?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        else:
            self._conn = sqlite3.connect(str(self.path), isolation_level=None)
            self._conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SnapshotStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    @property
    def read_only(self) -> bool:
        return self._read_only

    def ensure_writable(self) -> None:
        if self._read_only:
            raise StoreError(f"database {self.path} is opened read-only")

    def _has_table(self, name: str) -> bool:
        if self._tables is None:
            self._tables = {
                r[0] for r in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                ).fetchall()
            }
        return name in self._tables

    def _init_schema(self) -> None:
        ver = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if ver not in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, SCHEMA_VERSION):
            raise StoreError(
                f"database schema version {ver} unsupported (expected <= {SCHEMA_VERSION}; "
                "upgrade SoC Builder to open this database, or rebuild it)"
            )
        if self._read_only:
            # Never mutate PRAGMA user_version or run DDL when opened read-only: a newer tool
            # reading a shared older database must not silently upgrade it and break teammates.
            return
        rebuilt: list[str] = []
        if ver in (1, 2):
            rebuilt = self._prepare_migration(ver)  # v3 -> v4 only adds a table
        ddl = resources.files("socrtl.model.persistence").joinpath("schema.sql").read_text("utf-8")
        self._conn.executescript(ddl)
        for table in rebuilt:
            self._finish_rebuild(table)
        self._upgrade_delete_triggers()
        self._conn.executescript(_trigger_ddl())
        self._tables = None

    def _upgrade_delete_triggers(self) -> None:
        """Databases from before cleanup have delete triggers that refuse everything: replace them once (under a write
        lock, re-checked, so concurrent openers do not race) by the ones that let ``discard`` remove a whole snapshot."""
        def old() -> bool:
            row = self._conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='trg_snapshots_del'").fetchone()
            return row is not None and "snapshot_discards" not in row[0]
        if not old():
            return
        c = self._conn
        c.execute("BEGIN IMMEDIATE")
        try:
            if old():
                for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
                    if name.startswith("trg_") and name.endswith("_del"):
                        c.execute(f'DROP TRIGGER "{name}"')
                for ddl in _trigger_parts():          # the new ones in the same transaction: never unprotected
                    if " BEFORE DELETE " in ddl:
                        c.execute(ddl)
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise

    def _prepare_migration(self, ver: int) -> list[str]:
        """Older databases: tables whose shape changed are renamed aside, recreated by the
        new schema, then their rows copied back (see ``_finish_rebuild``). Existing
        snapshots stay readable; they simply lack the newer facts."""
        c = self._conn
        if ver == 1:
            # v1 connectivity_edges was never populated; replacing it loses nothing.
            n = c.execute("SELECT COUNT(*) FROM connectivity_edges").fetchone()[0]
            if n:
                raise StoreError("cannot migrate: v1 connectivity_edges unexpectedly contains rows")
            c.execute("DROP TABLE connectivity_edges")
            tables = ["expressions"]
        else:
            tables = ["expressions", "connectivity_edges"]
        for t in tables:
            c.execute(f"ALTER TABLE {t} RENAME TO {t}__old")
            for (name,) in c.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? "
                    "AND sql IS NOT NULL", (f"{t}__old",)).fetchall():
                c.execute(f'DROP INDEX "{name}"')
        return tables

    def _finish_rebuild(self, table: str) -> None:
        c = self._conn
        old_cols = [r[1] for r in c.execute(f"PRAGMA table_info({table}__old)")]
        new_cols = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        common = ", ".join(x for x in old_cols if x in new_cols)
        c.execute(f"INSERT INTO {table} ({common}) SELECT {common} FROM {table}__old")
        c.execute(f"DROP TABLE {table}__old")

    # ------------------------------------------------------------------ write
    def save(self, model: DesignModel) -> SaveResult:
        self.ensure_writable()
        sid = model.snapshot_id
        c = self._conn
        c.execute("BEGIN IMMEDIATE")
        try:
            row = c.execute("SELECT sealed FROM snapshots WHERE snapshot_id = ?", (sid,)).fetchone()
            if row is not None:
                c.execute("INSERT INTO compile_log (snapshot_id) VALUES (?)", (sid,))
                c.execute("COMMIT")
                return SaveResult(sid, created=False)
            comp = model.compilation
            c.execute(
                "INSERT INTO snapshots (snapshot_id, status, project_name, top, tool_version, "
                "input_hash, created_at, sealed, data) VALUES (?,?,?,?,?,?,?,0,?)",
                (sid, str(comp.status), model.project.name, model.project.top, comp.tool_version,
                 comp.input_hash, comp.created_at,
                 json.dumps({"project": model.project.model_dump(mode="json"),
                             "compilation": comp.model_dump(mode="json")}, sort_keys=True)))
            self._save_packed(sid, model)
            c.execute("UPDATE snapshots SET sealed = 1 WHERE snapshot_id = ?", (sid,))
            c.execute("INSERT INTO compile_log (snapshot_id) VALUES (?)", (sid,))
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        return SaveResult(sid, created=True)

    def _save_packed(self, sid: str, model: DesignModel) -> None:
        """Every table of ``model`` as compressed chunks (inside the caller's transaction). Objects are sorted by id, as
        rows were loaded, so a snapshot loads back in the same order whatever form it is stored in. Serialising (pydantic
        core) and compressing run on several threads, one chunk each; chunks are written in order as they finish."""
        with ThreadPoolExecutor(max_workers=_workers()) as pool:
            for t in TABLES:
                items = sorted(getattr(model, t.attr), key=lambda e, a=t.id_attr: getattr(e, a))  # type: ignore[misc]
                ta = _adapter(t.cls)
                parts = [items[i:i + CHUNK] for i in range(0, len(items), CHUNK)]

                def pack(part: list[Any], ta: Any = ta) -> tuple[int, int, bytes]:
                    raw = ta.dump_json(part)
                    return len(part), len(raw), zlib.compress(raw, _LEVEL)

                self._conn.executemany(
                    "INSERT INTO snapshot_chunks (snapshot_id, tbl, seq, n, raw_bytes, data) VALUES (?,?,?,?,?,?)",
                    ((sid, t.attr, seq, n, raw, blob) for seq, (n, raw, blob) in enumerate(pool.map(pack, parts))))

    def is_packed(self, snapshot_id: str) -> bool:
        if not self._has_table("snapshot_chunks"):
            return False
        return self._conn.execute("SELECT 1 FROM snapshot_chunks WHERE snapshot_id = ? LIMIT 1",
                                  (snapshot_id,)).fetchone() is not None

    def load_tables(self, snapshot_id: str, attrs: tuple[str, ...]) -> dict[str, tuple[Any, ...]]:
        """Only some tables of a snapshot (``DesignModel`` field names, e.g. ``("diagnostics", "regions", "files")``):
        what reading the build's errors needs, without the whole design (a minute and GBs on 125k instances). A snapshot
        stored in an older form is read whole."""
        from socrtl.model.gc_pause import paused

        if not self.exists(snapshot_id):
            raise StoreError(f"unknown snapshot: {snapshot_id}")
        if not self.is_packed(snapshot_id):
            m = self.load(snapshot_id)
            return {a: getattr(m, a) for a in attrs}
        with paused():
            return self._load_packed(snapshot_id, set(attrs))

    def _load_packed(self, snapshot_id: str, only: set[str] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=_workers()) as pool:
            for t in TABLES:
                if only is not None and t.attr not in only:
                    continue
                blobs = [r[0] for r in self._conn.execute(
                    "SELECT data FROM snapshot_chunks WHERE snapshot_id = ? AND tbl = ? ORDER BY seq", (snapshot_id, t.attr))]
                ta = _adapter(t.cls)
                items: list[Any] = []
                for part in pool.map(lambda b, ta=ta: ta.validate_json(zlib.decompress(b)), blobs):
                    items.extend(part)
                out[t.attr] = tuple(items)
        return out

    # ------------------------------------------------------------------ compressed storage of older snapshots
    def is_archived(self, snapshot_id: str) -> bool:
        if not self._has_table("snapshot_archive"):
            return False
        return self._conn.execute("SELECT 1 FROM snapshot_archive WHERE snapshot_id = ?", (snapshot_id,)).fetchone() is not None

    def archive(self, snapshot_id: str) -> bool:
        """Store ``snapshot_id`` as one compressed block instead of rows (its content is unchanged). The block is read
        back and compared with the snapshot first; only then are its rows removed, in one transaction. False when it is
        already archived; StoreError when the read-back differs (nothing is changed then)."""
        self.ensure_writable()
        if not self.exists(snapshot_id) or self.is_archived(snapshot_id) or self.is_packed(snapshot_id):
            return False   # a packed snapshot is already compressed
        model = self.load(snapshot_id)
        raw = model.model_dump_json().encode("utf-8")
        blob = zlib.compress(raw, 6)
        if DesignModel.model_validate_json(zlib.decompress(blob)) != model:
            raise StoreError(f"snapshot {snapshot_id}: the compressed copy does not read back identical; kept as rows")
        c = self._conn
        c.execute("BEGIN IMMEDIATE")
        try:
            files = json.dumps([[f.rel_path, f.path, f.sha256] for f in model.files])
            c.execute("INSERT INTO snapshot_archive (snapshot_id, codec, raw_bytes, files, data) VALUES (?,?,?,?,?)",
                      (snapshot_id, "zlib", len(raw), files, blob))
            c.execute("INSERT OR IGNORE INTO snapshot_discards (snapshot_id) VALUES (?)", (snapshot_id,))
            for t in {t.name for t in TABLES}:
                c.execute(f"DELETE FROM {t} WHERE snapshot_id = ?", (snapshot_id,))
            c.execute("DELETE FROM snapshot_discards")
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        return True

    def archive_older(self, keep: str | None = None) -> list[str]:
        """Archive every snapshot that still has rows except ``keep`` (default: the latest). When that leaves more than
        half of the file free, the file is compacted once (VACUUM), so the database really gets smaller."""
        keep = keep or self.latest_snapshot_id()
        todo = [sid for (sid,) in self._conn.execute(
            "SELECT s.snapshot_id FROM snapshots s WHERE s.sealed = 1 AND s.snapshot_id != ? "
            "AND NOT EXISTS (SELECT 1 FROM snapshot_archive a WHERE a.snapshot_id = s.snapshot_id) "
            "AND EXISTS (SELECT 1 FROM instances i WHERE i.snapshot_id = s.snapshot_id)", (keep or "",)).fetchall()]
        done = [sid for sid in todo if self.archive(sid)]
        if done and str(self.path) != ":memory:":
            use = self.file_usage()
            if use["bytes"] and use["free_bytes"] > use["bytes"] // 2:
                self.compact()
        return done

    def snapshot_files(self, snapshot_id: str) -> list[tuple[str, str, str]]:
        """(rel_path, path, sha256) of every source file of a snapshot, in either storage form."""
        row = (self._conn.execute("SELECT files FROM snapshot_archive WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
               if self._has_table("snapshot_archive") else None)
        if row is not None:
            return [tuple(x) for x in json.loads(row[0])]  # type: ignore[misc]
        if self.is_packed(snapshot_id):
            return [(f.rel_path, f.path, f.sha256) for f in self._packed_files(snapshot_id)]
        return [tuple(r) for r in self._conn.execute(  # type: ignore[misc]
            "SELECT rel_path, path, sha256 FROM source_files WHERE snapshot_id = ?", (snapshot_id,))]

    def all_file_hashes(self) -> set[str]:
        """The sha256 of every source file any snapshot in the database uses (both storage forms)."""
        out = {r[0] for r in self._conn.execute("SELECT DISTINCT sha256 FROM source_files")}
        if self._has_table("snapshot_archive"):
            for (files,) in self._conn.execute("SELECT files FROM snapshot_archive"):
                out.update(x[2] for x in json.loads(files))
        if self._has_table("snapshot_chunks"):
            for (sid,) in self._conn.execute("SELECT DISTINCT snapshot_id FROM snapshot_chunks WHERE tbl = 'files'").fetchall():
                out.update(f.sha256 for f in self._packed_files(sid))
        return out

    def _packed_files(self, snapshot_id: str) -> list[SourceFile]:
        ta = _adapter(SourceFile)
        out: list[SourceFile] = []
        for (blob,) in self._conn.execute(
                "SELECT data FROM snapshot_chunks WHERE snapshot_id = ? AND tbl = 'files' ORDER BY seq", (snapshot_id,)):
            out.extend(ta.validate_json(zlib.decompress(blob)))
        return out

    def archived_bytes(self) -> dict[str, int]:
        """Bytes each compressed snapshot (archived or packed) takes in the file."""
        out = ({sid: n for sid, n in self._conn.execute("SELECT snapshot_id, length(data) FROM snapshot_archive")}
               if self._has_table("snapshot_archive") else {})
        if self._has_table("snapshot_chunks"):
            for sid, n in self._conn.execute("SELECT snapshot_id, SUM(length(data)) FROM snapshot_chunks GROUP BY snapshot_id"):
                out[sid] = out.get(sid, 0) + int(n)
        return out

    # ------------------------------------------------------------------ discard (cleanup)
    def discard(self, snapshot_ids: list[str]) -> list[str]:
        """Remove whole snapshots (every row of each, its compile-log entries and checkpoint / auto marks) in one
        transaction. Nothing of a snapshot is ever modified: it exists completely or not at all. Which snapshots may
        go is decided by the caller (``snapshot_service``: never the latest, nor one an artifact refers to)."""
        self.ensure_writable()
        ids = [s for s in dict.fromkeys(snapshot_ids) if self.exists(s)]
        if not ids:
            return []
        c = self._conn
        c.execute("BEGIN IMMEDIATE")
        try:
            c.executemany("INSERT OR IGNORE INTO snapshot_discards (snapshot_id) VALUES (?)", [(s,) for s in ids])
            for sid in ids:
                for t in TABLES:
                    c.execute(f"DELETE FROM {t.name} WHERE snapshot_id = ?", (sid,))
                c.execute("DELETE FROM snapshot_archive WHERE snapshot_id = ?", (sid,))
                c.execute("DELETE FROM snapshot_chunks WHERE snapshot_id = ?", (sid,))
                c.execute("DELETE FROM snapshots WHERE snapshot_id = ?", (sid,))
                c.execute("DELETE FROM compile_log WHERE snapshot_id = ?", (sid,))
                c.execute("DELETE FROM artifacts WHERE kind IN ('checkpoint', 'auto', 'build') AND name = ?", (sid,))
            c.execute("DELETE FROM snapshot_discards")
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        return ids

    def file_usage(self) -> dict[str, int]:
        """Database file: total bytes and bytes in free pages (reused by later snapshots; ``compact`` returns them)."""
        ps = self._conn.execute("PRAGMA page_size").fetchone()[0]
        n = self._conn.execute("PRAGMA page_count").fetchone()[0]
        free = self._conn.execute("PRAGMA freelist_count").fetchone()[0]
        return {"bytes": ps * n, "free_bytes": ps * free}

    def rows_per_snapshot(self) -> dict[str, int]:
        """Rows each snapshot holds over all snapshot tables (its share of the file)."""
        out: dict[str, int] = {}
        for t in TABLES:
            if not self._has_table(t.name):
                continue
            for sid, k in self._conn.execute(f"SELECT snapshot_id, COUNT(*) FROM {t.name} GROUP BY snapshot_id"):
                out[sid] = out.get(sid, 0) + k
        if self._has_table("snapshot_chunks"):
            for sid, k in self._conn.execute("SELECT snapshot_id, SUM(n) FROM snapshot_chunks GROUP BY snapshot_id"):
                out[sid] = out.get(sid, 0) + int(k)
        return out

    def compact(self) -> None:
        """VACUUM: give the free pages back to the file system (rewrites the file; needs that much free disk)."""
        self.ensure_writable()
        self._conn.execute("VACUUM")

    # ------------------------------------------------------------------- read
    def exists(self, snapshot_id: str) -> bool:
        if not self._has_table("snapshots"):
            return False
        return self._conn.execute(
            "SELECT 1 FROM snapshots WHERE snapshot_id = ? AND sealed = 1", (snapshot_id,)
        ).fetchone() is not None

    def latest_snapshot_id(self) -> str | None:
        """The snapshot the most recent compile produced (a reused snapshot counts: the tree may have
        been restored to an older state). Databases without a compile log fall back to creation order."""
        if not self._has_table("snapshots"):
            return None
        if self._has_table("compile_log"):
            row = self._conn.execute(
                "SELECT l.snapshot_id FROM compile_log l JOIN snapshots s ON s.snapshot_id = l.snapshot_id "
                "WHERE s.sealed = 1 ORDER BY l.seq DESC LIMIT 1").fetchone()
            if row:
                return row[0]
        row = self._conn.execute(
            "SELECT snapshot_id FROM snapshots WHERE sealed = 1 "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------------ named artifacts (selection sets, export plans)
    def put_artifact(self, kind: str, name: str, body: dict[str, Any], snapshot_id: str | None = None) -> None:
        self.ensure_writable()
        import datetime
        self._conn.execute(
            "INSERT OR REPLACE INTO artifacts (kind, name, snapshot_id, created, body) VALUES (?,?,?,?,?)",
            (kind, name, snapshot_id, datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
             json.dumps(body, sort_keys=True)))

    def get_artifact(self, kind: str, name: str) -> dict[str, Any] | None:
        if not self._has_table("artifacts"):
            return None
        row = self._conn.execute("SELECT body FROM artifacts WHERE kind=? AND name=?", (kind, name)).fetchone()
        return json.loads(row[0]) if row else None

    def list_artifacts(self, kind: str) -> list[dict[str, Any]]:
        if not self._has_table("artifacts"):
            return []
        return [{"name": n, "snapshot_id": s, "created": c, **json.loads(b)}
                for n, s, c, b in self._conn.execute(
                    "SELECT name, snapshot_id, created, body FROM artifacts WHERE kind=? ORDER BY name", (kind,))]

    def delete_artifact(self, kind: str, name: str) -> bool:
        self.ensure_writable()
        return self._conn.execute("DELETE FROM artifacts WHERE kind=? AND name=?", (kind, name)).rowcount > 0

    def list_snapshots(self) -> list[dict[str, str]]:
        if not self._has_table("snapshots"):
            return []
        cur = self._conn.execute(
            "SELECT snapshot_id, status, project_name, top, created_at FROM snapshots "
            "WHERE sealed = 1 ORDER BY created_at, rowid")
        keys = ("snapshot_id", "status", "project_name", "top", "created_at")
        return [dict(zip(keys, r, strict=True)) for r in cur.fetchall()]

    def load(self, snapshot_id: str) -> DesignModel:
        from socrtl.model.gc_pause import paused

        with paused():   # millions of objects: the collector would rescan them while they are made (a third slower)
            return self._load(snapshot_id)

    def load_head(self, snapshot_id: str) -> SnapshotHead:
        """Only the project and compilation records of a snapshot (what knowing the project folder needs): reading the
        whole design for that took a minute and GBs on a 125k-instance design."""
        row = self._conn.execute("SELECT data FROM snapshots WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
        if row is None:
            raise StoreError(f"unknown snapshot: {snapshot_id}")
        head = json.loads(row[0])
        return SnapshotHead(Project.model_validate(head["project"]), Compilation.model_validate(head["compilation"]))

    def _load(self, snapshot_id: str) -> DesignModel:
        row = self._conn.execute(
            "SELECT data FROM snapshots WHERE snapshot_id = ? AND sealed = 1", (snapshot_id,)
        ).fetchone()
        if row is None:
            raise StoreError(f"unknown snapshot: {snapshot_id}")
        arc = (self._conn.execute("SELECT codec, data FROM snapshot_archive WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
               if self._has_table("snapshot_archive") else None)
        if arc is not None:
            if arc[0] != "zlib":
                raise StoreError(f"snapshot {snapshot_id}: unknown storage codec {arc[0]!r} (made by a newer SoC Builder?)")
            return DesignModel.model_validate_json(zlib.decompress(arc[1]))
        head = json.loads(row[0])
        fields: dict[str, Any] = {
            "project": Project.model_validate(head["project"]),
            "compilation": Compilation.model_validate(head["compilation"]),
        }
        if self.is_packed(snapshot_id):
            return DesignModel(**fields, **self._load_packed(snapshot_id))
        for t in TABLES:
            if not self._has_table(t.name):
                fields[t.attr] = ()
                continue
            extra = f" AND {t.where}" if t.where else ""
            rows = self._conn.execute(
                f"SELECT data FROM {t.name} WHERE snapshot_id = ?{extra} ORDER BY id", (snapshot_id,)
            ).fetchall()
            fields[t.attr] = tuple(t.cls.model_validate_json(r[0]) for r in rows)
        return DesignModel(**fields)


@dataclass(frozen=True)
class SnapshotHead:
    project: Project
    compilation: Compilation


_ADAPTERS: dict[type, Any] = {}


def _adapter(cls: type[BaseModel]) -> Any:
    """pydantic TypeAdapter of ``list[cls]``: a whole chunk is serialised / validated in one call (pydantic core)."""
    if cls not in _ADAPTERS:
        from pydantic import TypeAdapter

        _ADAPTERS[cls] = TypeAdapter(list[cls])  # type: ignore[valid-type]
    return _ADAPTERS[cls]


def _workers() -> int:
    return max(1, min(8, (os.cpu_count() or 2) - 1))
