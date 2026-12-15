"""Snapshot policy: Build & Check keeps a snapshot; auto snapshot keeps applied changes; cleanup."""

from __future__ import annotations

import sqlite3
import warnings

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api import create_app
from socrtl.apps.cli.main import app as cli
from socrtl.model.persistence import SnapshotStore
from socrtl.services import snapshot_service as SS
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

CONNECT = [{"operation": "connect", "source": "soc_top.scan_mode",
            "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode", "strategy": "PROMOTE_THROUGH_PORTS"}]


@pytest.fixture
def env(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return db, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def _apply(c) -> str:
    p = c.post("/api/edit/plan", json={"operations": CONNECT}).json()
    assert p["status"] == "VALIDATED", p
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    return p["plan_id"]


def _revert(c, pid: str) -> None:
    assert c.post("/api/edit/revert", json={"plan_id": pid, "confirm": True}).status_code == 200


def kinds(c) -> list[tuple[str, str]]:
    return [(r["snapshot_id"], r["kind"]) for r in c.get("/api/snapshots").json()]


def test_without_auto_snapshot_a_working_snapshot_is_replaced_by_the_next_compile(env):
    db, c = env
    base = kinds(c)
    assert base == [(base[0][0], "checkpoint")]                       # the first build is the baseline checkpoint
    assert c.get("/api/snapshots/settings").json() == {"auto": False}

    pid = _apply(c)
    r1 = c.post("/api/recompile").json()
    assert r1["kind"] == "working" and r1["discarded"] == []
    assert kinds(c) == [base[0], (r1["snapshot_id"], "working")]

    _revert(c, pid)                                                   # files back: the baseline snapshot is reused
    r2 = c.post("/api/recompile").json()
    assert r2["snapshot_id"] == base[0][0] and r2["discarded"] == [r1["snapshot_id"]]
    assert kinds(c) == [base[0]]                                      # the superseded working snapshot is gone, whole
    with SnapshotStore(db) as s:
        assert not s.exists(r1["snapshot_id"])
        assert s.connection.execute("SELECT COUNT(*) FROM endpoints WHERE snapshot_id=?", (r1["snapshot_id"],)).fetchone()[0] == 0

    _apply(c)
    r3 = c.post("/api/recompile", json={"checkpoint": True}).json()  # Build & Check keeps it
    assert r3["kind"] == "checkpoint"
    assert kinds(c)[-1] == (r3["snapshot_id"], "checkpoint")


def test_auto_snapshot_keeps_every_applied_change(env):
    _, c = env
    assert c.post("/api/snapshots/settings", json={"auto": True}).json()["auto"] is True
    pid = _apply(c)
    r1 = c.post("/api/recompile").json()
    assert r1["kind"] == "auto"
    _revert(c, pid)
    r2 = c.post("/api/recompile").json()
    assert r2["discarded"] == []
    assert (r1["snapshot_id"], "auto") in kinds(c)


def test_cleanup_lists_first_removes_after_and_never_touches_protected_snapshots(env):
    db, c = env
    c.post("/api/snapshots/settings", json={"auto": True})
    pid = _apply(c)
    a1 = c.post("/api/recompile").json()["snapshot_id"]
    _revert(c, pid)
    c.post("/api/recompile")
    first = c.get("/api/snapshots").json()[0]["snapshot_id"]
    u = c.get("/api/snapshots/usage").json()
    assert u["bytes"] > 0 and all(r["bytes"] > 0 for r in u["snapshots"])
    assert {r["snapshot_id"]: r["protected"] for r in u["snapshots"]}[first]  # latest + baseline

    dry = c.post("/api/snapshots/clean", json={}).json()
    assert [r["snapshot_id"] for r in dry["remove"]] == [a1] and not dry["done"] and dry["bytes"] > 0
    assert c.post("/api/snapshots/clean", json={"keep_auto": True}).json()["remove"] == []
    assert c.post("/api/snapshots/clean", json={"keep_last": 1}).json()["remove"] == []
    assert c.post("/api/snapshots/clean", json={"older_than_days": 1}).json()["remove"] == []
    assert c.post("/api/snapshots/clean", json={"keep_last": -1}).status_code == 422
    with SnapshotStore(db) as s:                                      # an artifact uses it: protected
        s.put_artifact("selection_set", "mine", {"entries": []}, a1)
    assert c.post("/api/snapshots/clean", json={}).json()["remove"] == []
    with SnapshotStore(db) as s:
        s.delete_artifact("selection_set", "mine")
    done = c.post("/api/snapshots/clean", json={"dry_run": False}).json()
    assert done["done"] and done["compacted"] and [r["snapshot_id"] for r in done["remove"]] == [a1]
    assert done["file_bytes_after"] < done["file_bytes"]
    assert [k for _, k in kinds(c)] == ["checkpoint"]
    assert c.get("/api/summary").status_code == 200                   # the app still works on what is left


def test_snapshot_rows_stay_immutable_outside_discard(env):
    db, _ = env
    with SnapshotStore(db) as s:
        sid = s.latest_snapshot_id()
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            s.connection.execute("DELETE FROM snapshots WHERE snapshot_id=?", (sid,))
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            s.connection.execute("DELETE FROM snapshot_chunks WHERE snapshot_id=?", (sid,))
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            s.connection.execute("UPDATE snapshots SET top='x'")
        assert s.exists(sid)


def test_cli_snapshots_list_auto_and_clean(env):
    db, c = env
    r = CliRunner()
    pid = _apply(c)
    c.post("/api/recompile", json={})
    out = r.invoke(cli, ["snapshots", "--db", str(db)])
    assert out.exit_code == 0, out.output
    assert "checkpoint" in out.output and "working" in out.output and "auto snapshot off" in out.output
    assert "MB" in out.output
    assert "auto snapshot on" in r.invoke(cli, ["snapshots", "auto", "on", "--db", str(db)]).output
    assert "auto snapshot off" in r.invoke(cli, ["snapshots", "auto", "off", "--db", str(db)]).output
    assert r.invoke(cli, ["snapshots", "auto", "maybe", "--db", str(db)]).exit_code != 0
    _revert(c, pid)
    with SnapshotStore(db) as s:                                      # a stale working snapshot left by an old version
        SS.set_auto(s, True)
    c.post("/api/recompile", json={})
    _apply(c)
    c.post("/api/recompile", json={})
    _revert(c, pid)
    c.post("/api/recompile", json={})
    dry = r.invoke(cli, ["snapshots", "clean", "--db", str(db)])
    assert dry.exit_code == 0 and "would remove" in dry.output and "Nothing removed" in dry.output
    done = r.invoke(cli, ["snapshots", "clean", "--yes", "--db", str(db)])
    assert done.exit_code == 0 and "removed 1 snapshot(s)" in done.output, done.output
    assert [k for _, k in kinds(c)] == ["checkpoint"]


def test_cli_compile_makes_a_checkpoint(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "d.db"
    out = CliRunner().invoke(cli, ["compile", str(root / "project.yaml"), "--db", str(db)])
    assert out.exit_code in (0, 1), out.output
    with SnapshotStore(db) as s:
        assert [r["kind"] for r in SS.listing(s)] == ["checkpoint"]
        assert s.get_artifact("checkpoint", s.latest_snapshot_id())


def test_old_database_delete_triggers_are_upgraded_once_even_with_concurrent_openers(env):
    import threading

    from socrtl.model.persistence.store import TABLES

    db, _ = env
    with SnapshotStore(db) as s:                                      # put back the pre-cleanup triggers
        c = s.connection
        for name in ["snapshots", *[t.name for t in TABLES]]:
            c.execute(f"DROP TRIGGER trg_{name}_del")
            c.execute(f"CREATE TRIGGER trg_{name}_del BEFORE DELETE ON {name} BEGIN SELECT RAISE(ABORT, 'snapshot is immutable'); END;")
    errors: list[BaseException] = []

    def opener() -> None:
        try:
            with SnapshotStore(db) as s:
                s.latest_snapshot_id()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
    threads = [threading.Thread(target=opener) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with SnapshotStore(db) as s:
        sql = s.connection.execute("SELECT sql FROM sqlite_master WHERE name='trg_endpoints_del'").fetchone()[0]
        assert "snapshot_discards" in sql
        with pytest.raises(sqlite3.DatabaseError, match="immutable"):
            s.connection.execute("DELETE FROM snapshot_chunks")


def test_a_code_change_under_the_same_version_is_a_new_snapshot(design, tmp_path, monkeypatch):
    """Byte-identical design files must not reuse a snapshot built by older code (stale findings / black boxes)."""
    import socrtl.services.compilation_service.manager as M
    from socrtl.buildinfo import code_fingerprint

    assert len(code_fingerprint()) == 16
    root = design("soc_v1")
    with SnapshotStore(tmp_path / "d.db") as st:
        a = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        again = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        assert again.model.snapshot_id == a.model.snapshot_id and again.created is False   # same code: reused
        monkeypatch.setattr(M, "code_fingerprint", lambda: "0123456789abcdef")             # the tool was updated
        b = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        assert b.created is True and b.model.snapshot_id != a.model.snapshot_id


def test_cleanup_of_picked_snapshots_any_kind_protected_ones_refused(env):
    db, c = env
    first = c.get("/api/snapshots").json()[0]["snapshot_id"]
    pid = _apply(c)
    ck = c.post("/api/recompile", json={"checkpoint": True}).json()["snapshot_id"]   # a checkpoint
    _revert(c, pid)
    assert c.post("/api/recompile").json()["snapshot_id"] == first                    # latest = the baseline again
    assert c.post("/api/snapshots/clean", json={}).json()["remove"] == []             # the rules never pick checkpoints
    r = c.post("/api/snapshots/clean", json={"snapshot_ids": [first]})
    assert r.status_code == 422 and "latest" in r.json()["detail"] and first in r.json()["detail"]
    assert c.post("/api/snapshots/clean", json={"snapshot_ids": ["snap-nope"]}).status_code == 422
    dry = c.post("/api/snapshots/clean", json={"snapshot_ids": [ck], "keep_last": 5}).json()   # picked: rules ignored
    assert [x["snapshot_id"] for x in dry["remove"]] == [ck] and not dry["done"]
    assert ck in [s for s, _ in kinds(c)]
    out = CliRunner().invoke(cli, ["snapshots", "clean", ck, "--yes", "--db", str(db)])
    assert out.exit_code == 0 and "removed 1 snapshot(s)" in out.output, out.output
    assert [s for s, _ in kinds(c)] == [first]
    bad = CliRunner().invoke(cli, ["snapshots", "clean", first, "--db", str(db)])
    assert bad.exit_code != 0 and "cannot remove" in bad.output


def test_a_database_built_by_older_code_is_flagged_and_rebuilt_on_open(env, design):
    from socrtl.apps import desktop
    from socrtl.buildinfo import built_by_older

    db, c = env
    with SnapshotStore(db) as s:
        sid = s.latest_snapshot_id()
        assert s.get_artifact("build", sid)["code"] and not built_by_older(s, sid)    # each compile records its code
        assert SS.protected(s).get(sid) != "used by build"                            # not a reference: cleanable
        s.delete_artifact("build", sid)                                                # = built before this record / by older code
        assert built_by_older(s, sid)
    assert c.get("/api/summary").json()["built_by_older"] is True                     # the GUI shows the banner
    assert desktop.needs_rebuild(db) is True
    root = design("soc_v1")
    desktop.compile_into(root / "project.yaml", db, say=lambda *_: None)              # what opening the project does now
    assert desktop.needs_rebuild(db) is False
    assert c.get("/api/summary").json()["built_by_older"] is False


def test_code_fingerprint_is_cached_per_user_but_follows_source_changes(tmp_path, monkeypatch):
    """Reading every source is slow on a network install: the fingerprint is cached under the files' sizes / times."""
    import json
    import os
    import time

    import socrtl.buildinfo as B

    pkg = tmp_path / "pkg"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "tests").mkdir()
    (pkg / "a.py").write_text("x = 1\n")
    (pkg / "sub" / "s.sql").write_text("select 1;\n")
    (pkg / "tests" / "t.py").write_text("ignored\n")
    monkeypatch.setattr(B, "_PKG", pkg)
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    first = B._compute()
    cache = json.loads((tmp_path / "home" / "code-fingerprint.json").read_text())
    assert cache[pkg.as_posix()]["code"] == first
    reads = []
    real = B.Path.read_bytes
    monkeypatch.setattr(B.Path, "read_bytes", lambda self: reads.append(self) or real(self))
    assert B._compute() == first and reads == []                       # unchanged: from the cache, nothing read
    (pkg / "tests" / "t.py").write_text("still ignored\n")
    assert B._compute() == first
    (pkg / "a.py").write_text("x = 2\n")                               # same size: the modification time differs
    t = time.time() + 5
    os.utime(pkg / "a.py", (t, t))
    second = B._compute()
    assert second != first and reads                                   # a source changed: read again
    (tmp_path / "home" / "code-fingerprint.json").write_text("not json")
    assert B._compute() == second                                      # a broken cache is ignored


@pytest.fixture
def legacy_env(design, tmp_path, monkeypatch):
    """A database whose first snapshot was saved as rows, as versions up to 2026.12.25 did."""
    from socrtl.tests.legacy_store import save_rows

    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with monkeypatch.context() as m, SnapshotStore(db) as st:
        m.setattr(SnapshotStore, "_save_packed", lambda self, sid, model: save_rows(self, sid, model))
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return db, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def test_new_snapshots_are_packed_and_not_archived_again(env):
    db, c = env
    base = kinds(c)[0][0]
    _apply(c)
    r = c.post("/api/recompile", json={"checkpoint": True}).json()
    assert r["archived"] == []                                           # packed snapshots are already compressed
    with SnapshotStore(db) as st:
        before = st.load(base)
        assert st.is_packed(base) and st.is_packed(r["snapshot_id"]) and st.archive(base) is False
        raw, packed = st.connection.execute(
            "SELECT SUM(raw_bytes), SUM(length(data)) FROM snapshot_chunks WHERE snapshot_id=?", (base,)).fetchone()
        assert packed * 5 < raw                                          # really smaller
        assert st.archived_bytes()[base] == packed
        assert st.rows_per_snapshot()[base] > 0
        assert {f.sha256 for f in before.files} <= st.all_file_hashes()
        assert sorted(st.snapshot_files(base)) == sorted((f.rel_path, f.path, f.sha256) for f in before.files)
    sizes = {s["snapshot_id"]: s["bytes"] for s in c.get("/api/snapshots/usage").json()["snapshots"]}
    assert sizes[base] == packed
    assert c.get("/api/summary", params={"snapshot": base}).json()["snapshot_id"] == base
    with SnapshotStore(db) as st:                                        # cleanup removes it whole
        assert st.discard([base]) == [base]
        assert not st.exists(base) and base not in st.archived_bytes()
        assert st.connection.execute("SELECT COUNT(*) FROM snapshot_chunks WHERE snapshot_id=?", (base,)).fetchone()[0] == 0


def test_older_snapshots_are_stored_compressed_and_read_back_identical(legacy_env):
    """Databases from older versions: a row-stored snapshot is archived (one compressed block) once a newer one is kept.
    Its content is the same (load gives the identical model), it stays immutable, and cleanup still removes it whole."""
    db, c = legacy_env
    base = kinds(c)[0][0]
    with SnapshotStore(db) as st:
        before = st.load(base)
    _apply(c)
    r = c.post("/api/recompile", json={"checkpoint": True}).json()      # an explicit build: kept
    new = r["snapshot_id"]
    assert r["archived"] == [base]
    with SnapshotStore(db) as st:
        assert st.is_archived(base) and not st.is_archived(new)
        assert st.load(base) == before                                   # identical content
        assert st.connection.execute("SELECT COUNT(*) FROM instances WHERE snapshot_id=?", (base,)).fetchone()[0] == 0
        assert st.is_packed(new)                                         # the new build is saved packed
        assert {f.sha256 for f in before.files} <= st.all_file_hashes()  # kept source copies of it are still in use
        assert sorted(st.snapshot_files(base)) == sorted((f.rel_path, f.path, f.sha256) for f in before.files)
        packed = st.archived_bytes()[base]
        raw = st.connection.execute("SELECT raw_bytes FROM snapshot_archive WHERE snapshot_id=?", (base,)).fetchone()[0]
        assert packed * 5 < raw                                          # really smaller
        for sql in ("UPDATE snapshot_archive SET codec='x'", "DELETE FROM snapshot_archive"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                st.connection.execute(sql)
        assert st.archive(base) is False                                 # already archived: nothing to do
    sizes = {s["snapshot_id"]: s["bytes"] for s in c.get("/api/snapshots/usage").json()["snapshots"]}
    assert sizes[base] == packed
    # the GUI reads an archived snapshot like any other
    assert c.get("/api/summary", params={"snapshot": base}).json()["snapshot_id"] == base
    # a cleanup that includes it removes it whole (rows and block)
    with SnapshotStore(db) as st:
        assert st.discard([base]) == [base]
        assert not st.exists(base) and base not in st.archived_bytes()


def test_the_server_keeps_at_most_two_designs_in_memory(env, monkeypatch):
    """A big design's model takes GBs: viewing old snapshots one after another must not keep them all loaded."""
    from socrtl.services.query_service import QueryService

    db, c = env
    base = kinds(c)[0][0]
    pid = _apply(c)
    s2 = c.post("/api/recompile", json={"checkpoint": True}).json()["snapshot_id"]
    _revert(c, pid)
    from pathlib import Path

    with SnapshotStore(db) as st:                                     # a third design: a comment in one file
        rtl = sorted(Path(st.load_head(base).project.root_dir).rglob("*.sv"))[0]
    rtl.write_text(rtl.read_text("utf-8") + "\n// another build\n", "utf-8")
    s3 = c.post("/api/recompile", json={"checkpoint": True}).json()["snapshot_id"]
    ids = [base, s2, s3]
    assert len(set(ids)) == 3, ids
    loads: list[str] = []
    real = QueryService.from_store.__func__
    monkeypatch.setattr(QueryService, "from_store", classmethod(lambda cls, st, sid=None: (loads.append(sid), real(cls, st, sid))[1]))
    for sid in (base, s2, s2, base, s3, base, s2):
        assert c.get("/api/summary", params={"snapshot": sid}).json()["snapshot_id"] == sid
    # base, s2 loaded; s2 and base cached; s3 evicts s2 (least recently used); base cached; s2 again
    assert loads == [base, s2, s3, s2]
