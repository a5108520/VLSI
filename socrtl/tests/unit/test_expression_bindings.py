"""Expression bindings ({a, b}, a[3:2] & b[1:0]) across a module boundary: move_instance_out materialises them as a NEW net +
assign in the grandparent; extract_hierarchy carries them verbatim. Validation recompiles and compares (validate_plan)."""

from __future__ import annotations

import re
import warnings
from pathlib import Path

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

LEAF = """\
module leaf (input logic [7:0] d, input logic [1:0] e, output logic [7:0] q);
    assign q = d ^ {6'b0, e};
endmodule
"""
# Q holds ONE instance (u_x); its d / e bindings are expressions over Q's ports
Q_TOP = """\
module q_top (input logic [3:0] a, input logic [3:0] b, output logic [7:0] y);
    leaf u_x (.d({a, b}), .e(a[3:2] & b[1:0]), .q(y));
endmodule
"""
Q_TOP_LOCALPARAM = """\
module q_top (input logic [3:0] a, input logic [3:0] b, output logic [7:0] y);
    localparam logic [1:0] K = 2'd1;
    leaf u_x (.d({a, b}), .e(a[3:2] & K), .q(y));
endmodule
"""
SOC_NESTED = """\
module soc_top (input logic [3:0] a, input logic [3:0] b, output logic [7:0] y);
    q_top u_q (.a(a), .b(b), .y(y));
endmodule
"""
# the same leaf, bound by expressions directly under the top (extract_hierarchy)
SOC_FLAT = """\
module soc_top (input logic [3:0] a, input logic [3:0] b, output logic [7:0] y);
    leaf u_x (.d({a, b}), .e(a[3:2] & b[1:0]), .q(y));
endmodule
"""


def make(tmp_path: Path, files: dict[str, str]):
    root = tmp_path / "proj"
    (root / "rtl").mkdir(parents=True)
    for n, t in files.items():
        (root / "rtl" / n).write_bytes(t.encode())
    listed = "\n".join(f"      - rtl/{n}" for n in files)
    (root / "project.yaml").write_bytes(
        f'schema_version: "1.0"\nproject:\n  name: p\n  top: soc_top\nsources:\n  - language: systemverilog\n    files:\n{listed}\n'.encode())
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        assert out.model.compilation.status.value == "ok"
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def run(c, ops):
    p = c.post("/api/edit/plan", json={"operations": ops}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    before = c.get("/api/summary").json()["issues"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    return p, before, c.get("/api/summary").json()["issues"]


def exists(c, path):
    return c.get("/api/instance", params={"path": path}).status_code == 200


def test_move_out_materialises_concatenation_and_slice_bindings(tmp_path):
    root, c = make(tmp_path, {"leaf.sv": LEAF, "q_top.sv": Q_TOP, "soc_top.sv": SOC_NESTED})
    p, before, after = run(c, [{"operation": "move_instance_out", "instance": "soc_top.u_q.u_x"}])
    assert exists(c, "soc_top.u_x") and not exists(c, "soc_top.u_q.u_x")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert re.search(r"assign\s+u_x_d\s*=\s*\{\s*a\s*,\s*b\s*\}\s*;", soc), soc            # concatenation -> net + assign
    assert re.search(r"assign\s+u_x_e\s*=\s*a\s*\[\s*3\s*:\s*2\s*\]\s*&\s*b\s*\[\s*1\s*:\s*0\s*\]\s*;", soc), soc  # slice operator
    assert re.search(r"\.d\s*\(\s*u_x_d\s*\)", soc) and re.search(r"\.e\s*\(\s*u_x_e\s*\)", soc), soc
    assert set(p["report"]["hierarchy_moved"][0]["expression_nets"].values()) == {"u_x_d", "u_x_e"}
    assert before == after                                                                    # no new findings


def test_move_out_refuses_an_operand_that_is_not_a_net_port_or_parameter(tmp_path):
    _, c = make(tmp_path, {"leaf.sv": LEAF, "q_top.sv": Q_TOP_LOCALPARAM, "soc_top.sv": SOC_NESTED})
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "move_instance_out", "instance": "soc_top.u_q.u_x"}]}).json()
    assert p["status"] == "REJECTED"
    assert "not a net, port or parameter" in reasons(p) or "localparam" in reasons(p), reasons(p)


def test_extract_hierarchy_carries_concatenation_and_slice_bindings(tmp_path):
    root, c = make(tmp_path, {"leaf.sv": LEAF, "soc_top.sv": SOC_FLAT})
    _, before, after = run(c, [{"operation": "extract_hierarchy", "instances": ["soc_top.u_x"], "module": "wrap_top",
                                "instance_name": "u_w"}])
    assert exists(c, "soc_top.u_w.u_x")
    wrap = (root / "rtl/wrap_top.sv").read_text()
    assert re.search(r"\.d\s*\(\s*\{\s*a\s*,\s*b\s*\}\s*\)", wrap), wrap                       # kept verbatim inside the new module
    assert re.search(r"\.e\s*\(\s*a\s*\[\s*3\s*:\s*2\s*\]\s*&\s*b\s*\[\s*1\s*:\s*0\s*\]\s*\)", wrap), wrap
    assert before == after