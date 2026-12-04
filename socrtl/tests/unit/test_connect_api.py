"""Phase I (backend): advisory candidate ranking and the plan -> validate -> apply REST flow."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.connection_service import rank_candidates
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

GPU_SCAN = "soc_top.u_cluster.u_accel.u_gpu.scan_mode"


@pytest.fixture
def soc(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "work" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db


@pytest.fixture
def client(soc):
    root, db = soc
    return TestClient(create_app(db, project=root / "project.yaml"))


# ------------------------------------------------------------------ candidate ranking
def test_the_intended_source_ranks_first_with_reasons(client):
    r = client.get("/api/candidates", params={"port": GPU_SCAN, "limit": 8})
    assert r.status_code == 200
    body = r.json()
    top = body["candidates"][0]
    assert top["path"] == "soc_top.scan_mode" and top["strategy"] == "PROMOTE_THROUGH_PORTS"
    assert top["boundaries"] == 2 and top["width_status"] == "match"
    assert any("same name" in x for x in top["reasons"]) and any("PROMOTE_THROUGH_PORTS" in x for x in top["reasons"])
    assert top["request"] == {"operation": "connect", "source": "soc_top.scan_mode", "destination": GPU_SCAN,
                              "bits": None, "strategy": "PROMOTE_THROUGH_PORTS"}
    scores = [c["score"] for c in body["candidates"]]
    assert scores == sorted(scores, reverse=True)
    assert "Advisory" in body["note"] and body["currently_connected"] is None
    assert body["excluded"]["inside the destination instance"] > 0


def test_same_scope_candidates_need_no_promotion_and_a_name_alone_decides_nothing(client):
    body = client.get("/api/candidates", params={"port": GPU_SCAN, "limit": 50}).json()
    same = [c for c in body["candidates"] if c["strategy"] == "SAME_SCOPE"]
    assert same and all(c["boundaries"] == 0 and c["instance_path"] == "soc_top.u_cluster.u_accel" for c in same)
    # a similarly named, but undriven or foreign-class signal never outranks real evidence silently:
    # every candidate carries its reasons and a numeric score, and none is auto-selected
    assert all(c["reasons"] for c in body["candidates"])
    only_local = client.get("/api/candidates", params={"port": GPU_SCAN, "promote": "false"}).json()
    assert all(c["strategy"] == "SAME_SCOPE" for c in only_local["candidates"])
    assert only_local["excluded"].get("other scope (promotion not requested)", 0) > 0


def test_narrower_sources_are_excluded_and_wider_ones_suggest_bits(design, tmp_path):
    from .test_edit_planner import build
    files = {
        "leaf.sv": "module leaf (input logic clk, input logic [3:0] d);\n    logic q;\n"
                   "    always_ff @(posedge clk) q <= ^d;\nendmodule\n",
        "top.sv": "module top (input logic clk, input logic [7:0] wide, input logic [1:0] thin, input logic [3:0] d);\n"
                  "    leaf u (.clk(clk), .d());\nendmodule\n"}
    with SnapshotStore(tmp_path / "x.db") as st:
        root, m = build(tmp_path / "p", st, files, "top")
        res = rank_candidates(m, "top.u.d")
    by = {c.name: c for c in res.candidates}
    assert "thin" not in by and res.excluded["narrower than the port"] >= 1
    assert by["wide"].width_status == "wider" and by["wide"].suggested_bits == "3:0"
    assert by["wide"].request["bits"] == "3:0"
    assert by["d"].width_status == "match" and by["d"].score > by["wide"].score  # same name + exact width
    assert res.candidates[0].name == "d"


def test_candidate_errors(client):
    assert client.get("/api/candidates", params={"port": "soc_top.nope"}).status_code == 404
    assert client.get("/api/candidates", params={"port": "soc_top.scan_mode"}).status_code == 422  # top boundary
    assert client.get("/api/candidates", params={"port": "soc_top.u_cluster.u_accel.u_gpu.irq"}).status_code == 422


# --------------------------------------------------------------- plan / validate / apply
def promote_body(**kw):
    return {"operations": [{"operation": "connect", "source": "soc_top.scan_mode", "destination": GPU_SCAN,
                            "strategy": "PROMOTE_THROUGH_PORTS"}], **kw}


def test_full_flow_plan_validate_review_apply_recompile(soc, client):
    root, db = soc
    before = {p.name: p.read_bytes() for p in root.rglob("*.sv")}
    r = client.post("/api/edit/plan", json=promote_body())
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["status"] == "VALIDATED" and plan["validation"]["passed"] is True
    assert plan["report"]["promotions"][0]["boundaries_crossed"]
    assert "diff --git" in plan["patch"] and plan["validation"]["delta"]["findings_resolved"]
    assert {p.name: p.read_bytes() for p in root.rglob("*.sv")} == before  # planning wrote nothing
    pid = plan["plan_id"]

    # the stored change set can be fetched for review
    assert client.get(f"/api/edit/plans/{pid}").json()["patch"] == plan["patch"]
    assert (db.parent / "changes" / pid / "rtl-change.patch").is_file()

    # no confirmation -> nothing happens
    assert client.post("/api/edit/apply", json={"plan_id": pid}).status_code == 400
    assert {p.name: p.read_bytes() for p in root.rglob("*.sv")} == before

    ok = client.post("/api/edit/apply", json={"plan_id": pid, "confirm": True})
    assert ok.status_code == 200 and ok.json()["applied"] and ok.json()["recompile_required"]
    assert {p.name: p.read_bytes() for p in root.rglob("*.sv")} != before

    # the real recompile lands on exactly the snapshot the validation predicted
    rc = client.post("/api/recompile").json()
    assert rc["status"] == "ok" and rc["snapshot_id"] == plan["validation"]["result_snapshot"]
    after = client.get("/api/findings", params={"check": "CONN001"}).json()
    assert not [f for f in after if f["endpoint_path"] == GPU_SCAN]
    # applying the same change set again is refused: the files no longer match the plan
    assert client.post("/api/edit/apply", json={"plan_id": pid, "confirm": True}).status_code == 409


def test_rejected_plans_report_reasons_and_are_not_appliable(client):
    body = {"operations": [{"operation": "connect", "source": "soc_top.scan_mode", "destination": GPU_SCAN}]}
    plan = client.post("/api/edit/plan", json=body).json()  # SAME_SCOPE: the source is in another scope
    assert plan["status"] == "REJECTED" and plan["edits"] == []
    assert any("PROMOTE_THROUGH_PORTS" in p["detail"] for p in plan["preconditions"] if not p["ok"])
    r = client.post("/api/edit/apply", json={"plan_id": plan["plan_id"], "confirm": True})
    assert r.status_code == 409


def test_plan_without_validation_is_only_planned(client):
    plan = client.post("/api/edit/plan", json=promote_body(validate_plan=False)).json()
    assert plan["status"] == "PLANNED" and plan["validation"] is None
    assert client.post("/api/edit/apply", json={"plan_id": plan["plan_id"], "confirm": True}).status_code == 409


def test_bad_requests_are_422_or_404(client):
    assert client.post("/api/edit/plan", json={"operations": [{"operation": "drop_table"}]}).status_code == 422
    assert client.post("/api/edit/plan", json=promote_body(snapshot="snap-0000000000000000")).status_code == 404
    assert client.get("/api/edit/plans/plan-0123456789abcdef").status_code == 404
    assert client.get("/api/edit/plans/..%2F..%2Fetc").status_code in (404, 422)
    assert client.post("/api/edit/apply", json={"plan_id": "../../x", "confirm": True}).status_code == 422


def test_openapi_documents_the_edit_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in ("/api/candidates", "/api/edit/plan", "/api/edit/apply", "/api/edit/plans/{plan_id}", "/api/recompile"):
        assert p in paths
