"""extract_hierarchy: group sibling instances into a new module, validated, applied, and the design follows."""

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


def op(instances, module="mem_subsys", name="u_mem", **kw):
    return {"operations": [{"operation": "extract_hierarchy", "instances": instances, "module": module, "instance_name": name, **kw}]}


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def test_group_two_siblings_validate_apply_and_the_design_follows(env):
    root, c = env
    before = (root / "rtl/soc_top.sv").read_text()
    p = c.post("/api/edit/plan", json=op(["soc_top.u_ddr", "soc_top.u_noc"])).json()
    assert p["status"] == "VALIDATED", (p["status"], reasons(p), p.get("validation"))
    assert sorted(p["files_affected"]) == ["project.yaml", "rtl/mem_subsys.sv", "rtl/soc_top.sv"]
    assert (root / "rtl/soc_top.sv").read_text() == before and not (root / "rtl/mem_subsys.sv").exists()
    h = p["report"]["hierarchy_extracted"][0]
    assert h["new_paths"] == ["soc_top.u_mem.u_ddr", "soc_top.u_mem.u_noc"] and h["ports"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    inst = c.get("/api/instance", params={"path": "soc_top.u_mem.u_ddr"})
    assert inst.status_code == 200 and inst.json()["definition"] == "ddr"
    assert c.get("/api/instance", params={"path": "soc_top.u_ddr"}).status_code == 404
    assert "mem_subsys u_mem" in (root / "rtl/soc_top.sv").read_text()
    assert "Compile does not prove functional equivalence" in (root / "rtl/mem_subsys.sv").read_text()


@pytest.mark.parametrize("instances, kw, needle", [
    (["soc_top.u_ddr", "soc_top.u_cluster.u_accel.u_gpu"], {}, "different parents"),                        # different parents
    (["soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc"], {}, "generate"),
    (["soc_top.u_ddr", "soc_top.u_noc"], {"module": "ddr"}, "module with that name exists"),                      # module name taken
    (["soc_top.u_ddr", "soc_top.u_noc"], {"name": "u_cpu"}, "already exists"),                            # instance name taken
    (["soc_top.nothing"], {}, "unknown instance"),
    (["soc_top"], {}, "the top cannot be moved"),
])
def test_refusals_explain_why_and_change_nothing(env, instances, kw, needle):
    root, c = env
    p = c.post("/api/edit/plan", json=op(instances, **kw)).json()
    assert p["status"] == "REJECTED" and needle in reasons(p), reasons(p)
    assert not (root / "rtl/mem_subsys.sv").exists()


def test_a_parent_module_used_twice_is_refused(env):
    _, c = env
    # gpc_top is instantiated 4 times through one generate loop: its parent scope is a generate, not a plain module
    p = c.post("/api/edit/plan", json=op(["soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc", "soc_top.u_cluster.u_accel.u_gpu.g_gpc[1].u_gpc"])).json()
    assert p["status"] == "REJECTED"


def test_an_internal_net_can_be_promoted_to_an_output_port(env):
    """irq_smmu only connects the two grouped instances: by default it stays inside; with `expose` it becomes an output port."""
    root, c = env
    ops = ["soc_top.u_cpu", "soc_top.u_smmu"]
    plain = c.post("/api/edit/plan", json=op(ops)).json()
    assert plain["status"] == "VALIDATED", reasons(plain)
    assert "irq_smmu" not in [x["name"] for x in plain["report"]["hierarchy_extracted"][0]["ports"]]
    p = c.post("/api/edit/plan", json=op(ops, expose=["irq_smmu"])).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    h = p["report"]["hierarchy_extracted"][0]
    assert {"name": "irq_smmu", "direction": "OUTBOUND"}.items() <= next(x for x in h["ports"] if x["name"] == "irq_smmu").items()
    assert "irq_smmu" not in h["internal_nets_removed_from_parent"]
    bad = c.post("/api/edit/plan", json=op(ops, expose=["no_such_net"])).json()
    assert bad["status"] == "REJECTED" and "no_such_net" in reasons(bad)
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"


def test_group_nets_endpoint_lists_boundary_and_internal_nets(env):
    _, c = env
    r = c.post("/api/group/nets", json={"instances": ["soc_top.u_cpu", "soc_top.u_smmu"]}).json()
    by = {n["net"]: n for n in r["nets"]}
    assert by["irq_smmu"]["promotable"] is True and by["irq_smmu"]["direction"] == "INTERNAL"
    assert any(not n["promotable"] for n in r["nets"])
    assert c.post("/api/group/nets", json={"instances": ["soc_top.nope"]}).status_code == 422
