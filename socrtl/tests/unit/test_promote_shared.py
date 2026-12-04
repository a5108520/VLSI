"""PROMOTE_THROUGH_PORTS through a module with several instances: refused unless the engineer gives shared_tie."""

from __future__ import annotations

import warnings

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

from .test_build_graph import tree

warnings.filterwarnings("ignore", category=DeprecationWarning)

DESIGN = {
    "project.yaml": 'schema_version: "1.0"\nproject: {name: shr, top: top}\nsources:\n  - language: systemverilog\n'
                    '    files: [rtl/leaf.sv, rtl/mid.sv, rtl/top.sv]\n',
    "rtl/leaf.sv": "module leaf (input logic clk, input logic te, output logic q);\n    always_ff @(posedge clk) q <= te;\nendmodule\n",
    "rtl/mid.sv": "module mid (input logic clk, output logic q);\n    leaf u_l (.clk(clk), .q(q));\nendmodule\n",
    "rtl/top.sv": "module top (input logic clk, input logic tm, output logic q0, output logic q1);\n"
                  "    mid u_m0 (.clk(clk), .q(q0));\n    mid u_m1 (.clk(clk), .q(q1));\nendmodule\n",
}


def env(tmp_path):
    root = tree(tmp_path / "shr", DESIGN)
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def test_shared_module_route_needs_an_explicit_tie_then_validates(tmp_path):
    root, c = env(tmp_path)
    op = {"operation": "connect", "source": "top.tm", "destination": "top.u_m0.u_l.te", "strategy": "PROMOTE_THROUGH_PORTS"}
    no = c.post("/api/edit/plan", json={"operations": [op]}).json()
    assert no["status"] == "REJECTED" and "shared_tie" in reasons(no) and "top.u_m1" in reasons(no)
    ok = c.post("/api/edit/plan", json={"operations": [{**op, "shared_tie": "1'b0"}]}).json()
    assert ok["status"] == "VALIDATED", (reasons(ok), ok.get("validation"))
    assert c.post("/api/edit/apply", json={"plan_id": ok["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    top = (root / "rtl/top.sv").read_text()
    assert ".tm(tm)" in top and ".tm(1'b0)" in top                                # u_m0 routed, u_m1 tied as asked
    bad = c.post("/api/edit/plan", json={"operations": [{**op, "destination": "top.u_m1.u_l.te", "shared_tie": "oops"}]}).json()
    assert bad["status"] == "REJECTED"
