"""Undo: an applied change set can be reverted while its files are unchanged; history lists applies and reverts."""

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


def plan_apply(c, ops):
    p = c.post("/api/edit/plan", json={"operations": ops}).json()
    assert p["status"] == "VALIDATED", p["preconditions"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    return p


def test_revert_restores_files_and_deletes_created_ones(env):
    root, c = env
    before = (root / "rtl/soc_top.sv").read_bytes()
    p = plan_apply(c, [{"operation": "extract_hierarchy", "instances": ["soc_top.u_ddr", "soc_top.u_noc"],
                        "module": "mem_subsys", "instance_name": "u_mem"}])
    assert (root / "rtl/mem_subsys.sv").is_file()
    h = c.get("/api/edit/history").json()
    assert h[0]["plan_id"] == p["plan_id"] and h[0]["state"] == "applied" and "rtl/mem_subsys.sv" in h[0]["created"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 409   # not twice
    r = c.post("/api/edit/revert", json={"plan_id": p["plan_id"], "confirm": True})
    assert r.status_code == 200, r.text
    assert (root / "rtl/soc_top.sv").read_bytes() == before and not (root / "rtl/mem_subsys.sv").exists()
    assert c.get("/api/edit/history").json()[0]["state"] == "reverted"
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert c.get("/api/instance", params={"path": "soc_top.u_ddr"}).status_code == 200


def test_revert_refuses_when_a_file_changed_after_the_apply(env):
    root, c = env
    p = plan_apply(c, [{"operation": "add_signal", "module": "soc_top", "name": "dbg_w"}])
    f = root / "rtl/soc_top.sv"
    f.write_text(f.read_text() + "\n// hand edit\n")
    r = c.post("/api/edit/revert", json={"plan_id": p["plan_id"], "confirm": True})
    assert r.status_code == 409 and "changed after" in r.json()["detail"]
    assert "hand edit" in f.read_text()                                         # nothing lost
    assert c.post("/api/edit/revert", json={"plan_id": p["plan_id"]}).status_code == 400   # confirm required
