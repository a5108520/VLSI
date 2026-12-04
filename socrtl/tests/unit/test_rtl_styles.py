"""RTL styles that edits used to refuse: positional / .name / .* connections (convert_named), non-ANSI port lists, inout."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

from .test_build_graph import tree

warnings.filterwarnings("ignore", category=DeprecationWarning)

DESIGN = {
    "project.yaml": 'schema_version: "1.0"\nproject: {name: sty, top: top}\nsources:\n  - language: systemverilog\n'
                    '    files: [rtl/leaf.sv, rtl/leaf_na.sv, rtl/pad.sv, rtl/top.sv]\n',
    "rtl/leaf.sv": "module leaf (input logic clk, input logic d, output logic q);\n    always_ff @(posedge clk) q <= d;\nendmodule\n",
    "rtl/leaf_na.sv": "module leaf_na (a, b, spare, q);\n    input logic a;\n    input logic b;\n    input logic spare;\n"
                      "    output logic q;\n    assign q = a & b;\nendmodule\n",
    "rtl/pad.sv": "module pad (inout wire io, input logic oe, input logic o, output logic i);\n"
                  "    assign io = oe ? o : 1'bz;\n    assign i = io;\nendmodule\n",
    "rtl/top.sv": ("module top (input logic clk, input logic d, input logic d0, input logic d1, inout wire pin,\n"
                   "            output logic q, output logic q0, output logic q1, output logic q3, output logic pi);\n"
                   "    leaf u0 (clk, d0, q0);\n"
                   "    leaf u1 (.clk, .d(d1), .q(q1));\n"
                   "    leaf u2 (.clk(clk), .*);\n"
                   "    leaf_na u3 (.a(clk), .b(d0), .spare(1'b0), .q(q3));\n"
                   "    pad u4 (.oe(1'b0), .o(d), .i(pi));\n"
                   "endmodule\n"),
}


@pytest.fixture
def env(tmp_path):
    root = tree(tmp_path / "sty", DESIGN)
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        assert CompilationManager(st).compile_project(load_project(root / "project.yaml")).model.compilation.status.value == "ok"
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def plan(c, *ops):
    return c.post("/api/edit/plan", json={"operations": list(ops)}).json()


def apply_ok(c, p):
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"


def test_positional_dotname_and_wildcard_become_named_without_changing_connectivity(env):
    root, c = env
    before = c.post("/api/edit/plan", json={"operations": [{"operation": "disconnect", "port": "top.u0.d"}]}).json()
    assert before["status"] == "REJECTED" and "convert" in reasons(before).lower()       # the old refusal points the way
    p = plan(c, {"operation": "convert_named", "instance": "top.u0"}, {"operation": "convert_named", "instance": "top.u1"},
             {"operation": "convert_named", "instance": "top.u2"})
    apply_ok(c, p)
    top = (root / "rtl/top.sv").read_text()
    assert "leaf u0 (.clk(clk), .d(d0), .q(q0));" in top
    assert "leaf u1 (.clk(clk), .d(d1), .q(q1));" in top
    assert "leaf u2 (.clk(clk), .d(d), .q(q));" in top
    after = plan(c, {"operation": "disconnect", "port": "top.u0.d"})                       # now editable
    assert after["status"] == "VALIDATED", reasons(after)
    again = plan(c, {"operation": "convert_named", "instance": "top.u0"})
    assert again["status"] == "REJECTED" and "already named" in reasons(again)


def test_non_ansi_add_and_remove_port(env):
    root, c = env
    p = plan(c, {"operation": "add_port", "module": "leaf_na", "name": "en", "direction": "input"})
    apply_ok(c, p)
    na = (root / "rtl/leaf_na.sv").read_text()
    assert "module leaf_na (a, b, spare, q, en);" in na and "input logic en;" in na
    p = plan(c, {"operation": "remove_port", "module": "leaf_na", "name": "spare"})
    apply_ok(c, p)
    na = (root / "rtl/leaf_na.sv").read_text()
    assert "spare" not in na and ".spare(" not in (root / "rtl/top.sv").read_text()
    used = plan(c, {"operation": "remove_port", "module": "leaf_na", "name": "b"})
    assert used["status"] == "REJECTED" and "still used" in reasons(used)               # b feeds the assign


def test_inout_port_connects_to_an_inout_net(env):
    root, c = env
    p = plan(c, {"operation": "connect", "source": "pin", "destination": "top.u4.io"})
    apply_ok(c, p)
    assert ".io(pin)" in (root / "rtl/top.sv").read_text()
    bad = plan(c, {"operation": "connect", "source": "d", "destination": "top.u4.io"})   # an input port is not a net
    assert bad["status"] == "REJECTED"
