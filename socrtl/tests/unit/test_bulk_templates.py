"""bulk_disconnect / bulk_set_parameter: a shared generate template is edited once, only when every copy is selected."""

from __future__ import annotations

import warnings

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
G = "soc_top.u_cluster.u_accel.u_gpu.g_gpc"


def make(design, tmp_path, edit=None):
    root = design("soc_v1")
    if edit:
        f = root / edit[0]
        f.write_text(f.read_text().replace(edit[1], edit[2]))
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def test_disconnect_of_a_shared_template_needs_every_copy(design, tmp_path):
    root, c = make(design, tmp_path)
    ports = [f"{G}[{i}].u_gpc.scan_en" for i in range(4)]
    one = c.post("/api/edit/plan", json={"operations": [{"operation": "disconnect", "port": ports[0]}]}).json()
    assert "AMBIGUOUS_LOCATION" in reasons(one)                                  # a single copy is still refused
    part = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "ports": ports[:3]}]}).json()
    assert part["status"] == "REJECTED" and "3 of 4 selected" in reasons(part)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "ports": ports}]}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["report"]["edit_count"] == 1 and p["report"]["bulk_disconnect"][0]["shared_by"] == 4
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert ".scan_en     ()" in (root / "rtl/gpu_top.sv").read_text()


def test_set_parameter_on_every_copy_of_a_shared_template(design, tmp_path):
    root, c = make(design, tmp_path, ("rtl/gpc_top.sv", "module gpc_top (", "module gpc_top #(parameter int DEPTH = 4) ("))
    inst = [f"{G}[{i}].u_gpc" for i in range(4)]
    single = c.post("/api/edit/plan", json={"operations": [{"operation": "set_parameter", "instance": inst[0],
                                                            "name": "DEPTH", "value": 6}]}).json()
    assert "AMBIGUOUS_LOCATION" in reasons(single)
    part = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_set_parameter", "instances": inst[:2],
                                                          "name": "DEPTH", "value": 6}]}).json()
    assert part["status"] == "REJECTED" and "2 of 4 selected" in reasons(part)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_set_parameter", "instances": inst,
                                                       "name": "DEPTH", "value": 6}]}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["report"]["edit_count"] == 1 and p["report"]["bulk_set_parameter"][0]["shared_by"] == 4
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert "gpc_top #(.DEPTH(6)) u_gpc" in (root / "rtl/gpu_top.sv").read_text()
    for i in inst:
        assert c.get("/api/instance", params={"path": i}).json()["parameters"]["DEPTH"] == "6"


def test_per_copy_mapping_gives_each_generate_copy_its_own_bit(design, tmp_path):
    root, c = make(design, tmp_path)
    ports = [f"{G}[{i}].u_gpc.scan_en" for i in range(4)]
    body = {"operation": "bulk_connect", "destinations": ports, "source": "cfg_i", "mode": "reconnect",
            "per_copy": "bit", "genvar": "i"}
    p = c.post("/api/edit/plan", json={"operations": [body]}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["report"]["edit_count"] == 1 and ".scan_en     (cfg_i[i])" in p["patch"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    t = c.get("/api/trace", params={"endpoint": f"{G}[2].u_gpc.scan_en", "direction": "drivers", "depth": 1}).json()
    e = next(x for x in t["edges"] if x["target"] == f"{G}[2].u_gpc.scan_en")
    assert e["source"].endswith("u_gpu.cfg_i") and e["source_lsb"] == 2                 # copy 2 reads cfg_i[2]


def test_per_copy_mapping_is_proven_and_refused_when_it_cannot_fit(design, tmp_path):
    _, c = make(design, tmp_path)
    ports = [f"{G}[{i}].u_gpc.scan_en" for i in range(4)]
    base = {"operation": "bulk_connect", "destinations": ports, "source": "cfg_i", "mode": "reconnect"}
    wrong = c.post("/api/edit/plan", json={"operations": [{**base, "per_copy": "bit", "genvar": "j"}]}).json()
    assert wrong["status"] == "FAILED"                                  # a wrong loop variable never reaches the files
    wide = c.post("/api/edit/plan", json={"operations": [{**base, "per_copy": "slice", "slice_width": 4, "genvar": "i",
                                                              "allow_width_mismatch": True}]}).json()
    assert wide["status"] == "REJECTED" and "too narrow" in reasons(wide)
    nog = c.post("/api/edit/plan", json={"operations": [{**base, "per_copy": "bit"}]}).json()
    assert nog["status"] == "REJECTED" and "genvar" in reasons(nog)
