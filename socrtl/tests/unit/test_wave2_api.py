"""Wave 2 backend API and CLI integration tests."""

from __future__ import annotations

import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api.app import create_app
from socrtl.apps.cli.main import app as cli
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"
GPU = "soc_top.u_cluster.u_accel.u_gpu"


@pytest.fixture()
def soc_env(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_WAIVERS", raising=False)
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl", "waivers.yaml"))
    db = tmp_path / "design.db"
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db, out.model.snapshot_id


def _make_mini_project(tmp_path: Path, name: str = "mini") -> tuple[Path, Path]:
    root = tmp_path / name
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "sub.sv").write_text(
        "module sub #(parameter int W = 8) (\n"
        "  input  logic clk,\n"
        "  input  logic rst_n,\n"
        "  input  logic [W-1:0] d,\n"
        "  output logic [W-1:0] q\n"
        ");\n"
        "  always_ff @(posedge clk or negedge rst_n) begin\n"
        "    if (!rst_n) q <= '0;\n"
        "    else        q <= d;\n"
        "  end\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (root / "rtl" / "top.sv").write_text(
        "module top (\n"
        "  input  logic clk,\n"
        "  input  logic rst_n,\n"
        "  input  logic [7:0] din,\n"
        "  output logic [7:0] dout\n"
        ");\n"
        "  logic [7:0] mid;\n"
        "  sub #(.W(8)) u_a (.clk(clk), .rst_n(rst_n), .d(din), .q(mid));\n"
        "  sub #(.W(8)) u_b (.clk(clk), .rst_n(rst_n), .d(mid), .q(dout));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (root / "project.yaml").write_text(
        'schema_version: "1.0"\n'
        "project:\n"
        f"  name: {name}\n"
        "  top: top\n"
        "sources:\n"
        "  - language: systemverilog\n"
        "    files:\n"
        "      - rtl/sub.sv\n"
        "      - rtl/top.sv\n",
        encoding="utf-8",
    )
    db = tmp_path / f"{name}.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db


# ------------------------------------------------------------------ 1. Read-only DB & StoreError
def test_readonly_open_does_not_upgrade_older_db_and_future_version_returns_409(soc_env, tmp_path):
    root, db, _sid = soc_env
    # Downgrade user_version to 9 (compatible older DB) and verify read-only API calls do NOT bump it back to 10
    conn = sqlite3.connect(str(db))
    conn.execute("PRAGMA user_version = 9")
    conn.close()

    c = TestClient(create_app(db, root / "project.yaml"))
    assert c.get("/api/snapshots").status_code == 200
    assert c.get("/api/summary").status_code == 200
    assert c.get("/api/snapshots/settings").status_code == 200
    assert c.get("/api/bulk_selections").status_code == 200

    conn = sqlite3.connect(str(db))
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 9
    # Now set an unsupported future schema version
    conn.execute("PRAGMA user_version = 99")
    conn.close()

    c2 = TestClient(create_app(db, root / "project.yaml"))
    r_snap = c2.get("/api/snapshots")
    assert r_snap.status_code == 409 and "99" in r_snap.json()["detail"]
    r_sum = c2.get("/api/summary")
    assert r_sum.status_code == 409 and "99" in r_sum.json()["detail"]

    # CLI catches StoreError cleanly (exit code 2, no raw traceback)
    runner = CliRunner()
    out_check = runner.invoke(cli, ["check", "--db", str(db)])
    assert out_check.exit_code == 2 and "99" in out_check.output and "Traceback" not in out_check.output
    out_snaps = runner.invoke(cli, ["snapshots", "--db", str(db)])
    assert out_snaps.exit_code == 2 and "99" in out_snaps.output and "Traceback" not in out_snaps.output

    # app command exposes --db
    help_out = runner.invoke(cli, ["app", "--help"])
    assert help_out.exit_code == 0 and "--db" in re.sub(r"\x1b\[[0-9;]*m", "", help_out.output)


def test_app_open_returns_409_on_unsupported_db(tmp_path, monkeypatch):
    root, _db = _make_mini_project(tmp_path, "app409")
    db_dir = root / "db"
    db_dir.mkdir(parents=True, exist_ok=True)
    bad_db = db_dir / "design.db"
    conn = sqlite3.connect(str(bad_db))
    conn.execute("PRAGMA user_version = 99")
    conn.close()

    c = TestClient(create_app(app_mode=True))
    r = c.post("/api/app/open", json={"project": str(root / "project.yaml"), "rebuild": False})
    assert r.status_code == 409 and "99" in r.json()["detail"]


# ------------------------------------------------------------------ 2. Prune logic_service cache
def test_logic_service_cache_pruned_when_snapshots_evicted(tmp_path):
    from socrtl.services.logic_service import service as LS

    root, db = _make_mini_project(tmp_path, "logic_prune")
    LS.clear_cache()
    sids: list[str] = []
    with SnapshotStore(db) as st:
        sids.append(st.latest_snapshot_id())
        for i in range(2):
            p = root / "rtl" / "top.sv"
            p.write_text(p.read_text("utf-8") + f"\n// rev {i}\n", encoding="utf-8")
            out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
            sids.append(out.model.snapshot_id)

    c = TestClient(create_app(db, root / "project.yaml"))
    assert c.get("/api/logic", params={"instance": "top.u_a", "snapshot": sids[0]}).status_code == 200
    assert any(k[0] == sids[0] for k in LS._CACHE)
    # Load two more snapshots so sids[0] is evicted from the 2-entry model cache
    assert c.get("/api/summary", params={"snapshot": sids[1]}).status_code == 200
    assert c.get("/api/summary", params={"snapshot": sids[2]}).status_code == 200
    assert not any(k[0] == sids[0] for k in LS._CACHE)


# ------------------------------------------------------------------ 3. Waiver management endpoints
def test_waiver_management_endpoints(soc_env):
    root, db, _sid = soc_env
    pf = root / "project.yaml"
    pf.write_text(pf.read_text("utf-8") + "\n# keep this comment\n", encoding="utf-8")
    (root / "team").mkdir()
    team_w = root / "team" / "team_waivers.yaml"
    team_w.write_text(
        "waivers:\n"
        "  - check: CONN007\n"
        "    reason: team tie-off waiver\n"
        "  - check: CONN005\n"
        "    where: soc_top.u_nonexistent\n"
        "    reason: stale team waiver\n",
        encoding="utf-8",
    )

    c = TestClient(create_app(db, pf))
    # Register team waiver file
    r_addf = c.post("/api/waivers/files", json={"path": "team/team_waivers.yaml"})
    assert r_addf.status_code == 200
    w_list = r_addf.json()["waivers"]
    assert len(w_list) == 2
    assert all(w["file"] and w["file_index"] is not None for w in w_list)
    assert w_list[0]["file_index"] == 0 and w_list[1]["file_index"] == 1
    assert r_addf.json()["stale"] == [1]

    # Add waiver with until (past date rejected)
    r_past = c.post("/api/waivers", json={"check": "CONN001", "reason": "old", "until": "2020-01-01"})
    assert r_past.status_code == 422 and "past" in r_past.json()["detail"]

    # Add waiver targeting team file with future until
    r_add = c.post(
        "/api/waivers",
        json={"check": "CONN001", "reason": "open scan_mode", "until": "2099-12-31", "file": "team/team_waivers.yaml"},
    )
    assert r_add.status_code == 200
    added = next(w for w in r_add.json()["waivers"] if w["check"] == "CONN001")
    assert added["until"] == "2099-12-31" and Path(added["file"]).name == "team_waivers.yaml"

    # Reject unknown waiver file target
    assert c.post("/api/waivers", json={"check": "CONN003", "reason": "x", "file": "other.yaml"}).status_code == 422

    # PUT /api/waivers/{index}: update reason and by, keep until untouched
    idx = added["index"]
    r_upd = c.put(f"/api/waivers/{idx}", json={"reason": "updated reason", "by": "alice"})
    assert r_upd.status_code == 200
    upd_entry = next(w for w in r_upd.json()["waivers"] if w["index"] == idx)
    assert upd_entry["reason"] == "updated reason" and upd_entry["by"] == "alice" and upd_entry["until"] == "2099-12-31"

    # POST /api/waivers/prune removes the stale waiver (#1)
    r_prune = c.post("/api/waivers/prune")
    assert r_prune.status_code == 200 and r_prune.json()["removed"] == 1
    assert r_prune.json()["stale"] == [] and len(r_prune.json()["waivers"]) == 2

    # DELETE /api/waivers/{index}
    r_del = c.delete("/api/waivers/0")
    assert r_del.status_code == 200 and len(r_del.json()["waivers"]) == 1
    assert c.delete("/api/waivers/99").status_code == 404

    # DELETE /api/waivers/files?path=... preserves comments in project.yaml
    r_rmf = c.delete("/api/waivers/files", params={"path": str(team_w)})
    assert r_rmf.status_code == 200 and r_rmf.json()["files"] == []
    pf_text = pf.read_text("utf-8")
    assert "# keep this comment" in pf_text and "team_waivers.yaml" not in pf_text
    assert c.delete("/api/waivers/files", params={"path": "team/team_waivers.yaml"}).status_code == 404


# ------------------------------------------------------------------ 4. Bulk selections delete
def test_bulk_selections_delete(soc_env):
    root, db, _sid = soc_env
    c = TestClient(create_app(db, root / "project.yaml"))
    assert c.post("/api/bulk_selections", json={"name": "my_set", "paths": ["soc_top.u_cpu"]}).status_code == 200
    assert any(x["name"] == "my_set" for x in c.get("/api/bulk_selections").json())
    r_del = c.delete("/api/bulk_selections/my_set")
    assert r_del.status_code == 200 and r_del.json() == {"deleted": "my_set"}
    assert not any(x["name"] == "my_set" for x in c.get("/api/bulk_selections").json())
    assert c.delete("/api/bulk_selections/my_set").status_code == 404


# ------------------------------------------------------------------ 5. Trace & Path options
def test_trace_and_path_options(tmp_path):
    root, db = _make_mini_project(tmp_path, "trace_opts")
    c = TestClient(create_app(db, root / "project.yaml"))

    # Without stop_at_ff: traces all the way from top.din to top.dout
    t_full = c.get("/api/trace", params={"endpoint": "top.din", "direction": "loads"}).json()
    full_paths = {n["path"] for n in t_full["nodes"]}
    assert "top.dout" in full_paths

    # With stop_at_ff=true: stops at u_a.q, does not reach top.dout
    t_ff = c.get("/api/trace", params={"endpoint": "top.din", "direction": "loads", "stop_at_ff": True}).json()
    ff_paths = {n["path"] for n in t_ff["nodes"]}
    assert "top.dout" not in ff_paths and any("flip-flop" in n for n in t_ff["notes"])

    # With ignore_clk_rst=true
    t_noclk = c.get(
        "/api/trace",
        params={"endpoint": "top.u_a.q", "direction": "drivers", "ignore_clk_rst": True},
    ).json()
    assert not any(n["path"].endswith(".clk") or n["path"].endswith(".rst_n") for n in t_noclk["nodes"])

    # Invalid bits -> 422
    assert c.get("/api/trace", params={"endpoint": "top.din", "bits": "2:5"}).status_code == 422

    # GET /api/path with src_bits and dst_bits
    p_ok = c.get(
        "/api/path",
        params={"src": "top.din", "dst": "top.u_a.d", "src_bits": "3:0", "dst_bits": "3:0"},
    )
    assert p_ok.status_code == 200 and p_ok.json()["bits"] == [0, 4] and len(p_ok.json()["edges"]) >= 1
    assert c.get("/api/path", params={"src": "top.din", "dst": "top.u_a.d", "src_bits": "bad"}).status_code == 422
    assert c.get("/api/path", params={"src": "top.din", "dst": "top.u_a.d", "dst_bits": "1:4"}).status_code == 422


# ------------------------------------------------------------------ 6. Snapshot diff completeness
def test_snapshots_diff_completeness(tmp_path):
    root, db = _make_mini_project(tmp_path, "diff_test")
    with SnapshotStore(db) as st:
        s1 = st.latest_snapshot_id()
        top_sv = root / "rtl" / "top.sv"
        # Change instance parameter W from 8 to 4 on u_a, leave u_b.d unconnected -> creates CONN001 finding & edge diff
        top_sv.write_text(
            "module top (\n"
            "  input  logic clk,\n"
            "  input  logic rst_n,\n"
            "  input  logic [7:0] din,\n"
            "  output logic [7:0] dout\n"
            ");\n"
            "  logic [3:0] mid;\n"
            "  sub #(.W(4)) u_a (.clk(clk), .rst_n(rst_n), .d(din[3:0]), .q(mid));\n"
            "  sub #(.W(8)) u_b (.clk(clk), .rst_n(rst_n), .d(), .q(dout));\n"
            "endmodule\n",
            encoding="utf-8",
        )
        s2 = CompilationManager(st).compile_project(load_project(root / "project.yaml")).model.snapshot_id

    c = TestClient(create_app(db, root / "project.yaml"))
    d = c.get("/api/snapshots/diff", params={"a": s1, "b": s2}).json()
    assert any(x["instance"] == "top.u_a" and x["parameter"] == "W" and x["old"] == "8" and x["new"] == "4"
               for x in d["instance_parameters_changed"])
    assert len(d["edges_added"]) > 0 or len(d["edges_removed"]) > 0
    assert len(d["endpoints_changed"]) > 0
    assert "totals" in d and "truncated" in d
    assert d["totals"]["instance_parameters_changed"] == len(d["instance_parameters_changed"])
    assert len(d["findings_added"]) >= 1
    f0 = d["findings_added"][0]
    assert {"check", "endpoint", "severity", "instance", "message"} <= set(f0)

    # Verify truncation metadata when limit=1
    d_lim = c.get("/api/snapshots/diff", params={"a": s1, "b": s2, "limit": 1}).json()
    if d_lim["totals"]["endpoints_changed"] > 1:
        assert d_lim["truncated"]["endpoints_changed"] is True
        assert len(d_lim["endpoints_changed"]) == 1


# ------------------------------------------------------------------ 7. Redo after pruned working snapshot
def test_redo_after_pruned_working_snapshot(soc_env):
    root, db, _s0 = soc_env
    c = TestClient(create_app(db, root / "project.yaml"))
    # Confirm auto snapshot is OFF (default)
    assert c.get("/api/snapshots/settings").json()["auto"] is False

    # Step 1: plan & apply P1 (add signal w_redo_1 in soc_top) -> recompile -> S1 (working)
    p1 = c.post("/api/edit/plan", json={
        "operations": [{"operation": "add_signal", "module": "soc_top", "name": "w_redo_1", "width": 1}],
        "validate_plan": True,
    }).json()
    assert p1["status"] == "VALIDATED"
    assert c.post("/api/edit/apply", json={"plan_id": p1["plan_id"], "confirm": True}).status_code == 200
    s1 = c.post("/api/recompile", json={"checkpoint": False}).json()["snapshot_id"]

    # Step 2: plan & apply P2 (add signal w_redo_2 in soc_top) based on S1 -> recompile -> S2 (prunes S1!)
    p2 = c.post("/api/edit/plan", json={
        "operations": [{"operation": "add_signal", "module": "soc_top", "name": "w_redo_2", "width": 1}],
        "validate_plan": True,
    }).json()
    assert p2["status"] == "VALIDATED" and p2["base_snapshot"] == s1
    assert c.post("/api/edit/apply", json={"plan_id": p2["plan_id"], "confirm": True}).status_code == 200
    rec2 = c.post("/api/recompile", json={"checkpoint": False}).json()
    assert s1 in rec2["discarded"]

    # Step 3: revert P2 (restores S1 file bytes on disk while DB still only has S0 and S2; S1 is gone!)
    assert c.post("/api/edit/revert", json={"plan_id": p2["plan_id"], "confirm": True}).status_code == 200
    assert s1 not in {x["snapshot_id"] for x in c.get("/api/snapshots").json()}

    # Step 4: Redo P2! Must succeed via can_reapply even though base_snapshot S1 was pruned!
    redo = c.post("/api/edit/apply", json={"plan_id": p2["plan_id"], "confirm": True})
    assert redo.status_code == 200 and redo.json()["applied"] is True

    # Step 5: Revert P2, tamper with soc_top.sv so original_hashes no longer match -> Redo must return 409!
    assert c.post("/api/edit/revert", json={"plan_id": p2["plan_id"], "confirm": True}).status_code == 200
    top_sv = root / "rtl" / "soc_top.sv"
    top_sv.write_text(top_sv.read_text("utf-8") + "\n// manual edit\n", encoding="utf-8")
    redo_bad = c.post("/api/edit/apply", json={"plan_id": p2["plan_id"], "confirm": True})
    assert redo_bad.status_code == 409 and "changed" in redo_bad.json()["detail"]


# ------------------------------------------------------------------ 8. Async non-blocking equiv
def test_async_equiv_nonblocking_and_cancel(soc_env, monkeypatch):
    from socrtl.services import equiv_service as EQ

    root, db, _sid = soc_env
    started = threading.Event()
    release = threading.Event()
    seen_cancel = threading.Event()

    def fake_check(proj, dbp, ch_root, *, scope=None, since=None, depth=8, out_root=None, say=None, cancel=None):
        if say:
            say("checking 1 module(s) ...")
        started.set()
        while not release.is_set():
            if cancel is not None and cancel.is_set():
                seen_cancel.set()
                raise EQ.EquivError("cancelled")
            time.sleep(0.02)
        if say:
            say("done")
        return {
            "scope": scope or "soc_top",
            "folder": str(root / "reports" / "equiv" / "fake"),
            "summary": {"EQUIVALENT": 1, "NOT PROVEN": 0, "INTERFACE CHANGED": 0, "NOT CHECKED": 0, "unchanged": 0},
            "modules": [],
        }

    monkeypatch.setattr(EQ, "check", fake_check)
    c = TestClient(create_app(db, root / "project.yaml"))

    # 1) Start + non-blocking check + cancel
    r = c.post("/api/equiv/start", json={"scope": "soc_top"})
    assert r.status_code == 200 and r.json()["job_id"]
    assert started.wait(timeout=3.0)
    # Global lock is NOT held -> summary & progress answer immediately
    assert c.get("/api/summary").status_code == 200
    prog = c.get("/api/equiv/progress").json()
    assert prog["running"] is True and prog["done"] is False and "checking 1 module(s) ..." in prog["progress"]
    # Second concurrent start is refused (409)
    assert c.post("/api/equiv/start", json={}).status_code == 409
    # Cancel
    rc = c.post("/api/equiv/cancel")
    assert rc.status_code == 200 and rc.json()["cancelled"] is True
    assert seen_cancel.wait(timeout=3.0)
    for _ in range(50):
        prog = c.get("/api/equiv/progress").json()
        if prog["done"]:
            break
        time.sleep(0.02)
    assert prog["running"] is False and prog["done"] is True and prog["cancelled"] is True

    # 2) Happy path completion
    started.clear()
    release.set()
    r2 = c.post("/api/equiv/start", json={"scope": "soc_top"})
    assert r2.status_code == 200
    for _ in range(50):
        prog2 = c.get("/api/equiv/progress").json()
        if prog2["done"]:
            break
        time.sleep(0.02)
    assert prog2["done"] is True and prog2["error"] is None and prog2["result"]["summary"]["EQUIVALENT"] == 1


# ------------------------------------------------------------------ 9. Export path_style
def test_export_forwards_path_style_and_variables(soc_env, tmp_path):
    root, db, _sid = soc_env
    c = TestClient(create_app(db, root / "project.yaml"))
    pf_before = (root / "project.yaml").read_text("utf-8")

    # Plan with VARIABLE path_style and new_variables (preview only: apply_variables=False)
    r = c.post("/api/export/plan", json={
        "mode": "FULL",
        "path_style": "VARIABLE",
        "new_variables": {"SOC_ROOT": str(root)},
        "apply_variables": False,
    })
    assert r.status_code == 200
    assert "${SOC_ROOT}/" in r.json()["files"]["filelists/export.f"]
    assert (root / "project.yaml").read_text("utf-8") == pf_before  # not mutated

    # Invalid path_style -> 422
    r_bad = c.post("/api/export/plan", json={"mode": "FULL", "path_style": "BOGUS"})
    assert r_bad.status_code == 422

    # Export run forwards path_style cleanly
    out_dir = tmp_path / "exp_out"
    r_run = c.post("/api/export/run", json={
        "mode": "FULL",
        "output_directory": str(out_dir),
        "path_style": "ABSOLUTE",
    })
    assert r_run.status_code == 200 and r_run.json()["validation"]["passed"] is True
