"""REST endpoints behind the engineer workbench: definitions overview, snapshot compare, connection path."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture
def env(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def test_definitions_have_instance_counts_ports_and_sources(env):
    _, c = env
    d = {x["name"]: x for x in c.get("/api/definitions").json()}
    assert d["gpc_top"]["instances"] == 4 and d["ddr"]["instances"] == 1
    assert d["gpc_top"]["ports"] > 0 and d["gpc_top"]["file"] == "rtl/gpc_top.sv" and d["gpc_top"]["line"]
    assert d["soc_top"]["kind"] == "SV_MODULE" and d["soc_top"]["language"] == "systemverilog"
    rows = c.get("/api/definitions").json()
    assert rows[0]["instances"] >= rows[-1]["instances"]                    # most used first
    assert sum(x["issues"] for x in rows) > 0                              # findings attributed to their module


def test_snapshot_compare_reports_what_an_edit_changed(env):
    _, c = env
    a = c.get("/api/snapshots").json()[-1]["snapshot_id"]
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "connect", "source": "soc_top.scan_mode",
                                                       "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
                                                       "strategy": "PROMOTE_THROUGH_PORTS"}]}).json()
    assert p["status"] == "VALIDATED", p["preconditions"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    b = c.post("/api/recompile").json()["snapshot_id"]
    d = c.get("/api/snapshots/diff", params={"a": a, "b": b}).json()
    assert d["summary"]["ports"]["added"] > 0 and d["ports_added"]
    assert any(x["port"].endswith("u_gpu.scan_mode") for x in d["connections_changed"])
    assert any(x["check"] == "CONN001" for x in d["findings_removed"])
    assert d["files_changed"]
    same = c.get("/api/snapshots/diff", params={"a": b, "b": b}).json()
    assert not same["instances_added"] and not same["connections_changed"]
    assert c.get("/api/snapshots/diff", params={"a": "nope", "b": b}).status_code == 404


def test_connection_path_between_two_points(env):
    _, c = env
    r = c.get("/api/path", params={"src": "soc_top.dft_en",
                                   "dst": "soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc.scan_en"}).json()
    hops = [(e["source"], e["target"]) for e in r["edges"]]
    assert hops and hops[0][0] == "soc_top.dft_en" and hops[-1][1].endswith("g_gpc[0].u_gpc.scan_en")


def test_snapshots_list_checkpoints_made_by_build_and_check(env):
    _, c = env
    first = c.get("/api/snapshots").json()
    assert first[0]["checkpoint"] is True                                   # the first compile is a checkpoint
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "connect", "source": "soc_top.scan_mode",
                                                       "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
                                                       "strategy": "PROMOTE_THROUGH_PORTS"}]}).json()
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    b = c.post("/api/recompile").json()["snapshot_id"]                     # after an apply: a working snapshot
    rows = c.get("/api/snapshots").json()
    assert rows[-1]["snapshot_id"] == b and rows[-1]["checkpoint"] is False and "checkpoint_at" not in rows[-1]
    again = c.post("/api/recompile", json={"checkpoint": True}).json()["snapshot_id"]   # Build & Check
    assert again == b                                                       # same files: the same (immutable) snapshot
    last = c.get("/api/snapshots").json()[-1]
    assert last["checkpoint"] is True and last["checkpoint_at"][:4].isdigit()
