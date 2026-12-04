"""move_instance_out (one level up, the inverse of move_instance) and several moves in ONE plan (regroup)."""

from __future__ import annotations

import warnings

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
CL = "soc_top.u_cluster"
AC = f"{CL}.u_accel"


def make(design, tmp_path, name="soc_v1"):
    root = design(name)
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def run(c, ops):
    p = c.post("/api/edit/plan", json={"operations": ops}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    findings0 = c.get("/api/summary").json()["issues"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    r = c.post("/api/recompile").json()
    assert r["status"] == "ok"
    return p, findings0, c.get("/api/summary").json()["issues"]


def exists(c, p):
    return c.get("/api/instance", params={"path": p}).status_code == 200


def test_move_out_maps_ports_parameters_and_removes_the_ports_it_alone_drove(design, tmp_path):
    root, c = make(design, tmp_path)
    p, before, after = run(c, [{"operation": "move_instance_out", "instance": f"{AC}.u_gpu"}])
    assert exists(c, f"{CL}.u_gpu") and not exists(c, f"{AC}.u_gpu")
    cl = (root / "rtl/cluster_top.sv").read_text()
    assert "gpu_top #(.ADDR_W((40)), .DATA_W((128))) u_gpu" in cl            # accel_top's parameters -> its values
    assert ".dft_in    (test_mode)" in cl and ".cfg_i     (cfg_bus[7:0])" in cl  # accel inputs -> what the cluster binds
    acc = (root / "rtl/accel_top.sv").read_text()
    assert "m_awaddr" not in acc and "output logic              irq" not in acc  # outputs only u_gpu drove are gone
    rep = p["report"]["hierarchy_moved"][0]
    assert set(rep["ports_removed"]) == {"m_awaddr", "m_awvalid", "m_wdata", "irq"}
    assert before == after                                                         # no new findings


def test_move_out_of_a_level_whose_outputs_it_drives_and_shared_nets(design, tmp_path):
    root, c = make(design, tmp_path, "soc_v1_rs")
    p, before, after = run(c, [{"operation": "move_instance_out", "instance": f"{AC}.u_pwr0"}])
    acc = (root / "rtl/accel_top.sv").read_text()
    assert "input logic iso0_i" in acc and "assign iso0 = iso0_i;" in acc         # accel's logic still reads iso0
    assert ".iso_o (u_accel_iso0)" in (root / "rtl/cluster_top.sv").read_text()
    assert p["report"]["hierarchy_moved"][0]["ports_added"] == ["input iso0_i"]
    assert before == after


def test_move_out_refusals(design, tmp_path):
    _, c = make(design, tmp_path)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "move_instance_out", "instance": "soc_top.u_smmu"}]}).json()
    assert p["status"] == "REJECTED" and "no level above" in reasons(p)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "move_instance_out", "instance": f"{AC}.u_gpu.g_gpc[0].u_gpc"}]}).json()
    assert p["status"] == "REJECTED" and "generate" in reasons(p)


def test_regroup_two_instances_into_one_sibling_in_one_plan(design, tmp_path):
    _, c = make(design, tmp_path)
    run(c, [{"operation": "move_instance", "instance": "soc_top.u_smmu", "into": "soc_top.u_noc"},
            {"operation": "move_instance", "instance": "soc_top.u_ddr", "into": "soc_top.u_noc"}])
    assert exists(c, "soc_top.u_noc.u_smmu") and exists(c, "soc_top.u_noc.u_ddr")


def test_two_moves_out_of_one_module_in_one_plan(design, tmp_path):
    _, c = make(design, tmp_path, "soc_v1_rs")
    run(c, [{"operation": "move_instance_out", "instance": f"{AC}.u_gpu"},
            {"operation": "move_instance_out", "instance": f"{AC}.u_pwr1"}])
    assert exists(c, f"{CL}.u_gpu") and exists(c, f"{CL}.u_pwr1")
