"""Restructuring, extended: expression bindings at the cut, .f registration, parent cleanup, flatten_instance, move_instance."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

from .test_build_graph import tree
from .test_extract_filelist import FLAT

warnings.filterwarnings("ignore", category=DeprecationWarning)


def client_for(root, tmp_path):
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir(exist_ok=True)
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


@pytest.fixture
def env(design, tmp_path):
    root = design("soc_v1")
    return root, client_for(root, tmp_path)


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def plan(c, op):
    return c.post("/api/edit/plan", json={"operations": [op]}).json()


def apply_ok(c, p):
    assert p["status"] == "VALIDATED", (reasons(p), [(s["name"], s["detail"]) for s in (p.get("validation") or {}).get("stages", []) if s["status"] != "PASS"], (p.get("validation") or {}).get("semantic_failures"), (p.get("validation") or {}).get("new_errors"))
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"


def ext(instances, module, name):
    return {"operation": "extract_hierarchy", "instances": instances, "module": module, "instance_name": name}


def test_an_expression_binding_is_carried_verbatim_into_the_new_module(env):
    root, c = env
    apply_ok(c, plan(c, ext(["soc_top.u_cpu", "soc_top.u_noc"], "cpu_noc", "u_cn")))   # u_cpu.irq_i({irq_smmu, irq_gpu})
    new = (root / "rtl/cpu_noc.sv").read_text()
    assert "{irq_smmu, irq_gpu}" in new and "input logic irq_smmu" in new and "input logic irq_gpu" in new
    assert c.get("/api/instance", params={"path": "soc_top.u_cn.u_cpu"}).status_code == 200


def test_nets_that_move_inside_leave_the_parent_declarations(env):
    root, c = env
    p = plan(c, ext(["soc_top.u_ddr", "soc_top.u_noc"], "mem_subsys", "u_mem"))
    h = p["report"]["hierarchy_extracted"][0]
    assert sorted(h["internal_nets_removed_from_parent"]) == ["ddr_awaddr", "ddr_awready", "ddr_awvalid", "ddr_wdata"]
    apply_ok(c, p)
    top = (root / "rtl/soc_top.sv").read_text()
    assert "ddr_awvalid" not in top and "cpu_awvalid, cpu_awready, gpu_awvalid, gpu_awready;" in top


def test_the_new_file_is_registered_in_the_filelist_of_the_parent(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    tree(root, FLAT)
    c = client_for(root, tmp_path)
    p = plan(c, ext(["soc_top.u_gpu", "soc_top.u_dma"], "accel", "u_accel"))
    assert p["files_affected"] == ["filelists/flat.f", "rtl/accel.sv", "rtl/soc_top.sv"], (reasons(p), p["files_affected"])
    assert p["report"]["hierarchy_extracted"][0]["registered_in"].startswith("filelists/flat.f")
    apply_ok(c, p)
    fl = (root / "filelists/flat.f").read_text()
    assert "${SOC_ROOT}/rtl/accel.sv\n${SOC_ROOT}/rtl/soc_top.sv" in fl                 # same style, just before the parent
    assert "project.yaml" not in p["files_affected"]


def test_flatten_dissolves_a_level_with_the_parameter_values_of_that_instance(env):
    root, c = env
    p = plan(c, {"operation": "flatten_instance", "instance": "soc_top.u_cluster"})
    assert p["report"]["hierarchy_flattened"][0]["moved"] == {"soc_top.u_cluster.u_accel": "soc_top.u_accel"}
    apply_ok(c, p)
    top = (root / "rtl/soc_top.sv").read_text()
    assert "cluster_top #(" not in top and ".ADDR_W((40))" in top and ".scan_enable (dft_en)" in top
    assert c.get("/api/instance", params={"path": "soc_top.u_accel.u_gpu"}).status_code == 200
    assert c.get("/api/instance", params={"path": "soc_top.u_cluster"}).status_code == 404


@pytest.mark.parametrize("inst, needle", [
    ("soc_top.u_cpu", "process"),                                                    # logic inside: not structural
    ("soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc", "generate"),
    ("soc_top", "top"),
])
def test_flatten_refusals(env, inst, needle):
    _, c = env
    p = plan(c, {"operation": "flatten_instance", "instance": inst})
    assert p["status"] == "REJECTED" and needle in reasons(p), reasons(p)


def test_move_an_instance_into_a_sibling(env):
    root, c = env
    p = plan(c, {"operation": "move_instance", "instance": "soc_top.u_smmu", "into": "soc_top.u_cluster"})
    m = p["report"]["hierarchy_moved"][0]
    assert m["new_path"] == "soc_top.u_cluster.u_smmu" and m["ports_added"]
    apply_ok(c, p)
    assert "smmu u_smmu" in (root / "rtl/cluster_top.sv").read_text()
    assert c.get("/api/instance", params={"path": "soc_top.u_cluster.u_smmu"}).status_code == 200
    assert c.get("/api/instance", params={"path": "soc_top.u_smmu"}).status_code == 404


@pytest.mark.parametrize("inst, into, needle", [
    ("soc_top.u_smmu", "soc_top.u_cluster.u_accel", "sibling"),
    ("soc_top.u_smmu", "soc_top.u_smmu", "sibling"),
    ("soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc", "soc_top.u_cluster.u_accel.u_gpu.g_gpc[1].u_gpc", "generate"),
])
def test_move_refusals(env, inst, into, needle):
    _, c = env
    p = plan(c, {"operation": "move_instance", "instance": inst, "into": into})
    assert p["status"] == "REJECTED" and needle in reasons(p), reasons(p)
