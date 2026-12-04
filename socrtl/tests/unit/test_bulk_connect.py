"""bulk_connect: shared generate templates (all copies or nothing) and many destinations across the hierarchy."""

from __future__ import annotations

import warnings

import pytest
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


def bulk(dests, source="scan_mode", **kw):
    return {"operations": [{"operation": "bulk_connect", "destinations": dests, "source": source, **kw}]}


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def test_a_single_port_of_a_shared_template_is_still_refused(design, tmp_path):
    _, c = make(design, tmp_path)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "reconnect", "source": "scan_mode",
                                                       "destination": f"{G}[0].u_gpc.scan_en"}]}).json()
    assert p["status"] == "REJECTED" and "AMBIGUOUS_LOCATION" in reasons(p)


def test_partial_selection_of_a_template_is_refused_and_never_broadened(design, tmp_path):
    _, c = make(design, tmp_path)
    p = c.post("/api/edit/plan", json=bulk([f"{G}[0].u_gpc.scan_en", f"{G}[1].u_gpc.scan_en"], mode="reconnect")).json()
    assert p["status"] == "REJECTED"
    r = reasons(p)
    assert "2 of 4 selected" in r and f"{G}[2].u_gpc.scan_en" in r and "gpu_top.sv:34" in r


def test_all_copies_of_a_template_are_one_edit_validated_and_applied(design, tmp_path):
    root, c = make(design, tmp_path)
    dests = [f"{G}[{i}].u_gpc.scan_en" for i in range(4)]
    p = c.post("/api/edit/plan", json=bulk(dests, mode="reconnect")).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["report"]["edit_count"] == 1 and p["files_affected"] == ["rtl/gpu_top.sv"]
    b = p["report"]["bulk_connect"][0]
    assert b["kind"] == "template" and b["shared_by"] == 4 and b["destinations"] == dests
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert ".scan_en     (scan_mode)" in (root / "rtl/gpu_top.sv").read_text()
    # all four copies now read the same net
    for i in range(4):
        t = c.get("/api/drivers", params={"endpoint": f"{G}[{i}].u_gpc.scan_en"}).json()
        assert "scan_mode" in str(t)


def test_template_bulk_rejects_a_source_of_another_scope_and_a_template_driving_one_net(design, tmp_path):
    _, c = make(design, tmp_path)
    dests = [f"{G}[{i}].u_gpc.scan_en" for i in range(4)]
    p = c.post("/api/edit/plan", json=bulk(dests, source="soc_top.scan_mode", mode="reconnect")).json()
    assert p["status"] == "REJECTED" and "scope" in reasons(p)
    # routed through new ports, a signal of another scope CAN feed every copy (ONE edit of the statement)
    p = c.post("/api/edit/plan", json=bulk(dests, source="soc_top.scan_mode", mode="reconnect", strategy="PROMOTE_THROUGH_PORTS",
                                           promoted_name="top_scan")).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["report"]["bulk_connect"][0]["routed"] and p["patch"].count("(top_scan)") >= 1
    outs = [f"{G}[{i}].u_gpc.done_o" for i in range(2)]
    p = c.post("/api/edit/plan", json=bulk(outs, source="scan_mode", mode="reconnect")).json()
    assert p["status"] == "REJECTED" and "output" in reasons(p)


def test_many_destinations_share_one_promoted_route(design, tmp_path):
    root, c = make(design, tmp_path, ("rtl/cluster_top.sv", ".scan_enable (test_mode),", ".scan_enable (),"))
    dests = ["soc_top.u_cluster.u_accel.scan_enable", "soc_top.u_cluster.u_accel.u_gpu.scan_mode"]
    p = c.post("/api/edit/plan", json=bulk(dests, source="soc_top.scan_mode", strategy="PROMOTE_THROUGH_PORTS")).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["patch"].count("input  logic scan_mode") + p["patch"].count("input logic scan_mode") == 2  # cluster_top + accel_top, once each
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert (root / "rtl/cluster_top.sv").read_text().count("scan_mode") >= 2


def test_bulk_validation_errors_are_explicit(design, tmp_path):
    _, c = make(design, tmp_path)
    p = c.post("/api/edit/plan", json=bulk([])).json()
    assert p["status"] == "REJECTED"
    p = c.post("/api/edit/plan", json=bulk(["soc_top.u_ddr.nope"])).json()
    assert p["status"] == "REJECTED"
    p = c.post("/api/edit/plan", json=bulk([f"{G}[0].u_gpc.scan_en"], mode="reconnect", strategy="PROMOTE_THROUGH_PORTS")).json()
    assert p["status"] == "REJECTED"


def test_bulk_reconnect_across_the_hierarchy_replaces_the_binding(design, tmp_path):
    root, c = make(design, tmp_path)
    # u_accel.scan_enable is bound to cluster_top's test_mode; re-route it from the top-level scan_mode instead
    p = c.post("/api/edit/plan", json=bulk(["soc_top.u_cluster.u_accel.scan_enable"], source="soc_top.scan_mode",
                                           mode="reconnect", strategy="PROMOTE_THROUGH_PORTS")).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert ".scan_enable (scan_mode)" in (root / "rtl/cluster_top.sv").read_text()
