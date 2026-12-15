from __future__ import annotations

import sqlite3

import pytest

import socrtl.model.persistence.store as store_mod
from socrtl.model.persistence import SnapshotStore, StoreError
from socrtl.model.persistence.store import SCHEMA_VERSION, TABLES
from socrtl.tests.legacy_store import rows_writer


def test_roundtrip_is_lossless(compile_design, store):
    _, out = compile_design("param_generate")
    assert store.load(out.model.snapshot_id) == out.model


def test_every_table_is_saved_packed(compile_design, store):
    """A snapshot is saved as compressed chunks per table, no per-object rows (176 GB on a 125k-instance design)."""
    _, out = compile_design("param_generate")
    sid = out.model.snapshot_id
    for t in TABLES:
        n = store.connection.execute(
            "SELECT COALESCE(SUM(n), 0) FROM snapshot_chunks WHERE snapshot_id=? AND tbl=?", (sid, t.attr)).fetchone()[0]
        assert n == len(getattr(out.model, t.attr)), t.attr
        assert store.connection.execute(f"SELECT COUNT(*) FROM {t.name}").fetchone()[0] == 0, t.name
    assert store.is_packed(sid)
    assert out.model.edges and out.model.endpoints and out.model.endpoint_summaries
    assert out.model.data_types and out.model.instance_parameters


def test_packed_chunks_split_and_keep_id_order(compile_design, store, monkeypatch):
    monkeypatch.setattr(store_mod, "CHUNK", 7)
    _, out = compile_design("soc_v1")
    sid = out.model.snapshot_id
    seqs = [r[0] for r in store.connection.execute(
        "SELECT seq FROM snapshot_chunks WHERE snapshot_id=? AND tbl='endpoints' ORDER BY seq", (sid,))]
    assert len(seqs) > 1 and seqs == list(range(len(seqs)))
    back = store.load(sid)
    assert back == out.model
    assert [e.id for e in back.endpoints] == sorted(e.id for e in out.model.endpoints)


def test_non_root_expressions_carry_no_dependencies(compile_design):
    """Dependencies are stored once, on the root of each expression tree (each node repeated its subtree's paths)."""
    _, out = compile_design("soc_v1")
    roots = [e for e in out.model.expressions if e.role is not None]
    assert roots and any(e.dependencies for e in roots)
    assert all(not e.dependencies for e in out.model.expressions if e.role is None)


def test_a_row_stored_snapshot_from_older_versions_is_still_read(compile_design, store, monkeypatch):
    monkeypatch.setattr(store, "_save_packed", rows_writer(store))
    _, out = compile_design("first_usecase")
    assert not store.is_packed(out.model.snapshot_id)
    assert store.load(out.model.snapshot_id) == out.model
    row = store.connection.execute(
        "SELECT path, is_top FROM instances WHERE snapshot_id=? AND parent_id IS NULL",
        (out.model.snapshot_id,)).fetchone()
    assert row == ("gpu_top", 1)


def test_database_enforces_immutability(compile_design, store):
    _, out = compile_design("first_usecase")
    sid, c = out.model.snapshot_id, store.connection
    for sql in (
        "UPDATE snapshot_chunks SET n=0",
        "DELETE FROM snapshot_chunks",
        "INSERT INTO snapshot_chunks(snapshot_id,tbl,seq,n,raw_bytes,data) "
        f"VALUES('{sid}','definitions',999,0,0,x'00')",
        "DELETE FROM snapshots",
        "UPDATE snapshots SET status='failed'",
        "UPDATE snapshots SET sealed=0",
        "INSERT INTO diagnostics(snapshot_id,id,severity,stage,code,region_id,data) "
        f"VALUES('{sid}','late','note','parse','c',NULL,'{{}}')",
    ):
        with pytest.raises(sqlite3.DatabaseError, match="immutable|sealed"):
            c.execute(sql)
    assert store.load(sid) == out.model


def test_snapshots_must_be_inserted_unsealed(store):
    with pytest.raises(sqlite3.DatabaseError, match="unsealed"):
        store.connection.execute(
            "INSERT INTO snapshots VALUES('s','ok','p','t','v','h','now',1,'{}')")


def test_failed_save_leaves_no_partial_snapshot(compile_design, store, tmp_path, monkeypatch):
    _, out = compile_design("first_usecase")
    other = SnapshotStore(tmp_path / "other.db")
    real, calls = store_mod._adapter, {"n": 0}

    class Boom:
        def __init__(self, ta):
            self.ta = ta

        def dump_json(self, part):
            calls["n"] += 1
            if calls["n"] > 3:
                raise RuntimeError("disk on fire")
            return self.ta.dump_json(part)

    monkeypatch.setattr(store_mod, "_adapter", lambda cls: Boom(real(cls)))
    with pytest.raises(RuntimeError):
        other.save(out.model)
    assert other.connection.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0] == 0
    assert other.connection.execute("SELECT COUNT(*) FROM snapshot_chunks").fetchone()[0] == 0
    monkeypatch.undo()
    assert other.save(out.model).created  # a clean retry works
    other.close()


def test_unknown_snapshot_and_latest(compile_design, store):
    with pytest.raises(StoreError, match="unknown snapshot"):
        store.load("snap-nope")
    assert store.latest_snapshot_id() is None
    _, out = compile_design("first_usecase")
    assert store.latest_snapshot_id() == out.model.snapshot_id


def test_unsupported_db_version_is_refused(tmp_path):
    p = tmp_path / "old.db"
    c = sqlite3.connect(p)
    c.execute("PRAGMA user_version = 99")
    c.close()
    with pytest.raises(StoreError, match="unsupported"):
        SnapshotStore(p)


def test_spec_table_names_exist_as_views(compile_design, store, monkeypatch):
    monkeypatch.setattr(store, "_save_packed", rows_writer(store))  # the views read row-stored snapshots
    _, out = compile_design("param_generate")
    sid, c = out.model.snapshot_id, store.connection
    n = lambda sql: c.execute(sql, (sid,)).fetchone()[0]  # noqa: E731
    assert n("SELECT COUNT(*) FROM compilation_snapshot WHERE snapshot_id=?") == 1
    assert n("SELECT COUNT(*) FROM port_binding WHERE snapshot_id=?") == len(out.model.port_connections)
    formals = n("SELECT COUNT(*) FROM formal_declaration WHERE snapshot_id=?")
    assert formals == len(out.model.ports) + len(out.model.parameters)
    kinds = {r[0] for r in c.execute(
        "SELECT DISTINCT formal_kind FROM formal_declaration WHERE snapshot_id=?", (sid,))}
    assert kinds == {"PORT", "PARAMETER"}


def test_range_edges_are_queryable_in_sql(compile_design, store, monkeypatch):
    monkeypatch.setattr(store, "_save_packed", rows_writer(store))  # row-stored snapshots (older versions)
    _, out = compile_design("soc_v1")
    c = store.connection
    rows = c.execute(
        "SELECT source_lsb, target_lsb, width, mapping FROM connectivity_edges "
        "WHERE snapshot_id=? AND source_id=? AND target_id=?",
        (out.model.snapshot_id, "ep:soc_top.u_cluster.u_accel.u_gpu.bus",
         "ep:soc_top.u_cluster.u_accel.u_gpu.g_gpc[2].u_gpc.data_i")).fetchall()
    assert rows == [(16, 0, 8, "DIRECT")]
    # CHECK constraints reject values outside the model's vocabularies
    with pytest.raises(sqlite3.DatabaseError):
        c.execute("INSERT INTO connectivity_edges(snapshot_id,id,kind,layer,source_id,target_id,"
                  "mapping,data) VALUES('x','y','BOGUS','HIERARCHICAL','a','b','DIRECT','{}')")


def test_v1_database_is_migrated_and_old_snapshots_stay_readable(tmp_path):
    p = tmp_path / "v1.db"
    SnapshotStore(p).close()
    c = sqlite3.connect(p)  # fabricate a v1 database: old edge table shape + user_version 1
    c.executescript("""
        DROP TABLE connectivity_edges;
        CREATE TABLE connectivity_edges (
            snapshot_id TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, source_id TEXT NOT NULL,
            target_id TEXT NOT NULL, via_id TEXT, region_id TEXT, data TEXT NOT NULL,
            PRIMARY KEY (snapshot_id, id));
        PRAGMA user_version = 1;
    """)
    c.close()
    with SnapshotStore(p) as s:
        cols = [r[1] for r in s.connection.execute("PRAGMA table_info(connectivity_edges)")]
        assert "mapping" in cols and "via_id" not in cols
        assert s.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    with SnapshotStore(p):  # idempotent
        pass


def test_v1_migration_refuses_if_old_edges_contain_data(tmp_path):
    p = tmp_path / "v1b.db"
    SnapshotStore(p).close()
    c = sqlite3.connect(p)
    c.executescript("""
        DROP TABLE connectivity_edges;
        CREATE TABLE connectivity_edges (snapshot_id TEXT, id TEXT, kind TEXT, source_id TEXT,
            target_id TEXT, via_id TEXT, region_id TEXT, data TEXT);
        INSERT INTO connectivity_edges VALUES ('s','e','DRIVES','a','b',NULL,NULL,'{}');
        PRAGMA user_version = 1;
    """)
    c.close()
    with pytest.raises(StoreError, match="cannot migrate"):
        SnapshotStore(p)


def test_v2_database_is_migrated_with_snapshot_rows_preserved(compile_design, tmp_path, monkeypatch):
    """v2 -> v3 rebuilds `expressions` and `connectivity_edges`; stored snapshots must survive."""
    if sqlite3.sqlite_version_info < (3, 35):
        pytest.skip(f"SQLite {sqlite3.sqlite_version} cannot ALTER TABLE ... DROP COLUMN (needs 3.35): "
                    "the test cannot fabricate a v2 database here (the migration itself is unaffected)")
    _, out = compile_design("soc_v1")
    p = tmp_path / "v2.db"
    with SnapshotStore(p) as s:
        monkeypatch.setattr(s, "_save_packed", rows_writer(s))
        s.save(out.model)
        sid = out.model.snapshot_id
        n_expr = s.connection.execute("SELECT COUNT(*) FROM expressions").fetchone()[0]
        n_edge = s.connection.execute("SELECT COUNT(*) FROM connectivity_edges").fetchone()[0]
    c = sqlite3.connect(p)  # regress to the v2 shape: drop v3 columns/tables
    c.executescript("""
        DROP INDEX ix_expr_owner; DROP INDEX ix_expr_endpoint; DROP INDEX ix_operands_expr;
        DROP TABLE expression_operands;
        ALTER TABLE expressions DROP COLUMN owner_id;
        ALTER TABLE expressions DROP COLUMN role;
        ALTER TABLE expressions DROP COLUMN endpoint_id;
        ALTER TABLE expressions DROP COLUMN width;
        ALTER TABLE connectivity_edges DROP COLUMN target_width;
        PRAGMA user_version = 2;
    """)
    c.close()
    with SnapshotStore(p) as s:
        assert s.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert s.connection.execute("SELECT COUNT(*) FROM expressions").fetchone()[0] == n_expr
        assert s.connection.execute("SELECT COUNT(*) FROM connectivity_edges").fetchone()[0] == n_edge
        cols = [r[1] for r in s.connection.execute("PRAGMA table_info(expressions)")]
        assert {"owner_id", "endpoint_id", "width"} <= set(cols)
        old = s.load(sid)  # still readable, data JSON is authoritative
        assert len(old.edges) == len(out.model.edges)
        # immutability triggers were re-installed on the rebuilt tables
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            s.connection.execute("UPDATE expressions SET kind='x'")
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            s.connection.execute("DELETE FROM connectivity_edges")
        assert s.save(out.model).created is False


def test_v3_database_gains_the_instance_syntax_table(tmp_path):
    p = tmp_path / "v3.db"
    SnapshotStore(p).close()
    c = sqlite3.connect(p)
    c.executescript("DROP TABLE instance_syntax; PRAGMA user_version = 3;")
    c.close()
    with SnapshotStore(p) as s:
        assert s.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert s.connection.execute("SELECT COUNT(*) FROM instance_syntax").fetchone()[0] == 0


def test_latest_means_the_last_compile_even_when_it_reused_an_older_snapshot(tmp_path, design):
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("edit_usecase")
    with SnapshotStore(tmp_path / "x.db") as s:
        mgr = CompilationManager(s)
        a = mgr.compile_project(load_project(root / "project.yaml")).model.snapshot_id
        f = root / "rtl" / "gpu_top.sv"
        orig = f.read_bytes()
        f.write_bytes(orig + b"// edit\n")
        b = mgr.compile_project(load_project(root / "project.yaml")).model.snapshot_id
        assert a != b and s.latest_snapshot_id() == b
        f.write_bytes(orig)  # restore: the compile REUSES snapshot a ...
        out = mgr.compile_project(load_project(root / "project.yaml"))
        assert not out.created and out.model.snapshot_id == a
        assert s.latest_snapshot_id() == a  # ... and that is what "latest" must now be
        assert [x["snapshot_id"] for x in s.list_snapshots()] == [a, b]  # still two snapshots, immutable


def test_a_v6_database_without_the_compile_log_is_upgraded_in_place(tmp_path):
    import sqlite3

    p = tmp_path / "v6.db"
    with SnapshotStore(p) as s:
        s.connection.execute("DROP TABLE compile_log")
        s.connection.execute("PRAGMA user_version = 6")
        s.connection.commit()
    with SnapshotStore(p) as s:
        assert s.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert s.latest_snapshot_id() is None
    assert sqlite3.connect(p).execute("SELECT COUNT(*) FROM compile_log").fetchone()[0] == 0


def test_load_head_and_load_tables_read_only_what_is_asked(compile_design, store, monkeypatch):
    """Knowing the project folder / the build errors must not read the whole design (a minute on 125k instances)."""
    _, out = compile_design("soc_v1")
    sid = out.model.snapshot_id
    head = store.load_head(sid)
    assert head.project == out.model.project and head.compilation == out.model.compilation
    seen: list[str] = []
    real = store_mod._adapter
    monkeypatch.setattr(store_mod, "_adapter", lambda cls: (seen.append(cls.__name__), real(cls))[1])
    got = store.load_tables(sid, ("diagnostics", "files"))
    assert got["diagnostics"] == out.model.diagnostics and got["files"] == out.model.files
    assert set(seen) == {"Diagnostic", "SourceFile"}
    with pytest.raises(StoreError, match="unknown snapshot"):
        store.load_head("snap-nope")


def test_the_collector_is_paused_while_a_design_loads_and_back_on_after(compile_design, store, monkeypatch):
    import gc

    from socrtl.model import gc_pause

    _, out = compile_design("first_usecase")
    states: list[bool] = []
    real = store.__class__._load
    monkeypatch.setattr(store.__class__, "_load", lambda self, sid: (states.append(gc.isenabled()), real(self, sid))[1])
    assert gc.isenabled()
    with gc_pause.paused():
        with gc_pause.paused():
            pass
        assert not gc.isenabled()          # nested: still paused
        store.load(out.model.snapshot_id)
    assert states == [False] and gc.isenabled()
