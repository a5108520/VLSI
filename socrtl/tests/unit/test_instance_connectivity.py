"""Instance connectivity trace: all connected instances/cells and per-port net / from / to table."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.query_service import QueryService

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture
def soc_env(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "soc.db"
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db, out.model


def test_instance_connectivity_resolved_and_direct(soc_env):
    _, _, m = soc_env
    q = QueryService(m)
    gpu = "soc_top.u_cluster.u_accel.u_gpu"

    res = q.instance_connectivity(gpu, mode="resolved")
    assert res["instance"] == gpu and res["definition"] == "gpu_top" and res["mode"] == "resolved"
    assert res["peer_count"] > 0 and res["port_count"] == 11
    by_port = {}
    for r in res["rows"]:
        by_port.setdefault(r["target_port"], []).append(r)

    # scan_mode is unconnected
    assert any(r["peer_kind"] == "unconnected" for r in by_port["scan_mode"])
    # tie_lo is tied to constant
    assert any(r["peer_kind"] == "constant" and r["from_instance"] == "<const>" for r in by_port["tie_lo"])
    # connected ports have explicit from/to matching direction
    for r in res["rows"]:
        if r["peer_kind"] != "unconnected":
            if r["link_direction"] == "in":
                assert r["to_instance"] == gpu and r["to_port"] == r["target_port"]
            else:
                assert r["from_instance"] == gpu and r["from_port"] == r["target_port"]
    # peer summary matches connected rows
    assert sum(p["total_links"] for p in res["peers"]) == sum(1 for r in res["rows"] if r["peer_kind"] != "unconnected")

    direct = q.instance_connectivity(gpu, mode="direct")
    assert direct["mode"] == "direct" and direct["peer_count"] > 0
    # In direct mode, immediate parent (u_accel) appears as a peer for boundary-routed signals
    assert any(p["instance"] == "soc_top.u_cluster.u_accel" for p in direct["peers"])

    top = q.instance_connectivity("soc_top", mode="direct")
    assert top["is_top"] is True and top["peer_count"] > 0


def test_instance_connectivity_api(soc_env):
    root, db, _ = soc_env
    c = TestClient(create_app(db, project=root / "project.yaml"))
    gpu = "soc_top.u_cluster.u_accel.u_gpu"

    r = c.get("/api/instance/connectivity", params={"path": gpu, "mode": "resolved"})
    assert r.status_code == 200
    body = r.json()
    assert body["instance"] == gpu and body["peers"] and body["rows"]

    assert c.get("/api/instance/connectivity", params={"path": gpu, "mode": "bad"}).status_code == 422
    assert c.get("/api/instance/connectivity", params={"path": "soc_top.nope"}).status_code == 404
