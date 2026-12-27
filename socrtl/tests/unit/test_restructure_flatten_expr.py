"""flatten_instance expression bindings: concatenations, slices, operators, parameters, and outer expressions."""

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


def make(tmp_path: Path, files: dict[str, str]):
    root = tmp_path / "proj"
    (root / "rtl").mkdir(parents=True)
    for n, t in files.items():
        (root / "rtl" / n).write_bytes(t.encode())
    listed = "\n".join(f"      - rtl/{n}" for n in files)
    (root / "project.yaml").write_bytes(
        f'schema_version: "1.0"\nproject:\n  name: p\n  top: soc_top\nsources:\n  - language: systemverilog\n    files:\n{listed}\n'.encode()
    )
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        assert out.model.compilation.status.value == "ok", out.model.diagnostics
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p: dict) -> str:
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def flatten_ok(c: TestClient, inst: str = "soc_top.u_sub"):
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "flatten_instance", "instance": inst}]}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    before = c.get("/api/summary").json()["issues"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    return p, before, c.get("/api/summary").json()["issues"]


def flatten_rejected(c: TestClient, inst: str = "soc_top.u_sub") -> dict:
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "flatten_instance", "instance": inst}]}).json()
    assert p["status"] == "REJECTED", (p["status"], reasons(p))
    return p


def exists(c: TestClient, path: str) -> bool:
    return c.get("/api/instance", params={"path": path}).status_code == 200


def test_flatten_input_and_output_concatenations_and_slices(tmp_path):
    """Covers the reported concatenation pattern on both inputs and outputs, with ports, internal nets, constants, and slices."""
    leaf = """\
module leaf_io (
    input  logic [7:0] id_in,
    input  logic [4:0] mixed_in,
    input  logic [7:0] slice_in,
    output logic [7:0] id_out
);
    assign id_out = id_in ^ {3'b0, mixed_in} ^ slice_in;
endmodule
"""
    sub = """\
module sub_concat (
    input  logic [3:0] i_rgx_mercer_local_number_mercer_local1_id,
    input  logic [3:0] i_rgx_mercer_local_number_mercer_local0_id,
    input  logic [7:0] bus_a,
    input  logic [7:0] bus_b,
    output logic [3:0] out_hi,
    output logic [3:0] out_lo
);
    logic [3:0] mid_hi;
    logic [3:0] mid_lo;

    leaf_io u_first (
        .id_in    ({i_rgx_mercer_local_number_mercer_local1_id,i_rgx_mercer_local_number_mercer_local0_id}),
        .mixed_in ({1'b0, i_rgx_mercer_local_number_mercer_local0_id}),
        .slice_in ({bus_a[3:0], bus_b[7:4]}),
        .id_out   ({mid_hi, mid_lo})
    );

    leaf_io u_second (
        .id_in    ({mid_hi, mid_lo}),
        .mixed_in ({1'b1, mid_lo}),
        .slice_in ({bus_a[7:4], bus_b[3:0]}),
        .id_out   ({out_hi, out_lo})
    );
endmodule
"""
    top = """\
module soc_top (
    input  logic [3:0] top_id1,
    input  logic [3:0] top_id0,
    input  logic [7:0] top_a,
    input  logic [7:0] top_b,
    output logic [3:0] top_out_hi,
    output logic [3:0] top_out_lo
);
    sub_concat u_sub (
        .i_rgx_mercer_local_number_mercer_local1_id (top_id1),
        .i_rgx_mercer_local_number_mercer_local0_id (top_id0),
        .bus_a  (top_a),
        .bus_b  (top_b),
        .out_hi (top_out_hi),
        .out_lo (top_out_lo)
    );
endmodule
"""
    root, c = make(tmp_path, {"leaf_io.sv": leaf, "sub_concat.sv": sub, "soc_top.sv": top})
    _, before, after = flatten_ok(c)
    assert not exists(c, "soc_top.u_sub")
    assert exists(c, "soc_top.u_first") and exists(c, "soc_top.u_second")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "{top_id1,top_id0}" in soc, soc
    assert "{1'b0, top_id0}" in soc, soc
    assert "{top_a[3:0], top_b[7:4]}" in soc, soc
    assert "{u_sub_mid_hi, u_sub_mid_lo}" in soc, soc
    assert "{1'b1, u_sub_mid_lo}" in soc, soc
    assert "{top_out_hi, top_out_lo}" in soc, soc
    assert before == after


def test_flatten_operators_parameters_literals_comments_and_pkg(tmp_path):
    """Covers ~, &, ternary, {N{a}}, a[W-1:0], numeric literals, comments, $signed, and pkg::PARAM."""
    pkg = """\
package fl_pkg;
    localparam logic [3:0] MAGIC = 4'hA;
endpackage
"""
    leaf = """\
module leaf_op (
    input  logic       rst_i,
    input  logic [3:0] masked_i,
    input  logic [7:0] rep_i,
    input  logic [3:0] lit_i,
    input  logic [3:0] pkg_i,
    output logic [7:0] q_o
);
    assign q_o = rst_i ? (rep_i ^ {masked_i, lit_i ^ pkg_i}) : 8'h00;
endmodule
"""
    sub = """\
module sub_op #(
    parameter int N = 2,
    parameter int W = 4
) (
    input  logic       rst_n,
    input  logic [7:0] a,
    input  logic [7:0] b,
    output logic [7:0] y
);
    leaf_op u_op (
        .rst_i    (~rst_n),
        .masked_i (a[W-1:0] & b[W-1:0]),
        .rep_i    ({N{a[3:0]}}),
        .lit_i    ((a[3:0] & 4'hA) | (b[3:0] & 4'sb0101) /* keep a */),
        .pkg_i    (rst_n ? (fl_pkg::MAGIC ^ 4'd5) : '0),
        .q_o      (y)
    );
endmodule
"""
    top = """\
module soc_top (
    input  logic       top_rst_n,
    input  logic [7:0] top_a,
    input  logic [7:0] top_b,
    output logic [7:0] top_y
);
    sub_op #(.N(2), .W(4)) u_sub (
        .rst_n (top_rst_n),
        .a     (top_a),
        .b     (top_b),
        .y     (top_y)
    );
endmodule
"""
    root, c = make(tmp_path, {"fl_pkg.sv": pkg, "leaf_op.sv": leaf, "sub_op.sv": sub, "soc_top.sv": top})
    _, before, after = flatten_ok(c)
    assert exists(c, "soc_top.u_op") and not exists(c, "soc_top.u_sub")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "~top_rst_n" in soc, soc
    assert "top_a[(4)-1:0] & top_b[(4)-1:0]" in soc, soc
    assert "{(2){top_a[3:0]}}" in soc, soc
    assert "4'hA" in soc and "4'sb0101" in soc and "/* keep a */" in soc, soc
    assert "fl_pkg::MAGIC ^ 4'd5" in soc and "'0" in soc, soc
    assert before == after


def test_flatten_outer_expression_bindings_preserve_precedence_and_lvalues(tmp_path):
    """Outer parent expressions substitute safely: non-atomic inputs are parenthesized inside operators,
    atomic concatenations stay unparenthesized on both inputs and outputs."""
    leaf = """\
module leaf_expr (
    input  logic [3:0] a,
    input  logic [7:0] b,
    input  logic       c,
    input  logic [4:0] d,
    output logic [7:0] q
);
    assign q = {a ^ d[3:0], b[3:0] ^ {4{c ^ d[4]}}};
endmodule
"""
    sub = """\
module sub_outer (
    input  logic [3:0] in_or,
    input  logic [7:0] in_cat,
    input  logic       in_inv,
    input  logic       en_raw,
    output logic [3:0] out_hi,
    output logic [3:0] out_lo
);
    leaf_expr u_leaf (
        .a (~in_or),
        .b (~in_cat),
        .c (in_inv),
        .d ({en_raw, in_or}),
        .q ({out_hi, out_lo})
    );
endmodule
"""
    top = """\
module soc_top (
    input  logic [3:0] x,
    input  logic [3:0] y,
    input  logic [3:0] hi,
    input  logic [3:0] lo,
    input  logic       en,
    output logic [1:0] r3,
    output logic [1:0] r2,
    output logic [3:0] r_lo
);
    sub_outer u_sub (
        .in_or  (x | y),
        .in_cat ({hi, lo}),
        .in_inv (~en),
        .en_raw (en),
        .out_hi ({r3, r2}),
        .out_lo (r_lo)
    );
endmodule
"""
    root, c = make(tmp_path, {"leaf_expr.sv": leaf, "sub_outer.sv": sub, "soc_top.sv": top})
    _, before, after = flatten_ok(c)
    assert exists(c, "soc_top.u_leaf") and not exists(c, "soc_top.u_sub")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert re.search(r"\.a\s*\(\s*~\(x \| y\)\s*\)", soc), soc          # parenthesized to preserve precedence
    assert re.search(r"\.b\s*\(\s*~\{hi, lo\}\s*\)", soc), soc           # atomic concat needs no extra parens
    assert re.search(r"\.c\s*\(\s*~en\s*\)", soc), soc                   # standalone outer expr needs no parens
    assert re.search(r"\.d\s*\(\s*\{en, \(x \| y\)\}\s*\)", soc), soc    # non-atomic inside concat gets parens
    assert re.search(r"\.q\s*\(\s*\{\{r3, r2\}, r_lo\}\s*\)", soc), soc  # nested LHS output concat has no parens
    assert before == after


def test_flatten_rejects_open_port_inside_expression(tmp_path):
    leaf = "module lf (input logic [7:0] d, output logic [7:0] q); assign q = d; endmodule\n"
    sub = """\
module sub_m (input logic [3:0] a, input logic [3:0] b, output logic [7:0] y);
    lf u_lf (.d({a, b}), .q(y));
endmodule
"""
    top = """\
module soc_top (input logic [3:0] a, output logic [7:0] y);
    sub_m u_sub (.a(a), .b(), .y(y));
endmodule
"""
    _, c = make(tmp_path, {"lf.sv": leaf, "sub_m.sv": sub, "soc_top.sv": top})
    p = flatten_rejected(c)
    assert "open port" in reasons(p) and "b" in reasons(p), reasons(p)


def test_flatten_rejects_non_foldable_inout_slice(tmp_path):
    """Non-foldable slice of an inout port bound to a concatenation cannot use a directional assign proxy."""
    leaf = "module lf (inout wire [1:0] p, output logic [1:0] q); assign q = p; endmodule\n"
    sub = """\
module sub_m (inout wire [3:0] io, output logic [1:0] y);
    lf u_lf (.p(io[1:0]), .q(y));
endmodule
"""
    top = """\
module soc_top (inout wire [1:0] h, inout wire [1:0] l, output logic [1:0] y);
    sub_m u_sub (.io({h, l}), .y(y));
endmodule
"""
    _, c = make(tmp_path, {"lf.sv": leaf, "sub_m.sv": sub, "soc_top.sv": top})
    p = flatten_rejected(c)
    assert "selects bits" in reasons(p) and "io" in reasons(p), reasons(p)


def test_flatten_rejects_localparam_and_unknown_identifier_in_expression(tmp_path):
    leaf = "module lf (input logic [3:0] d, output logic [3:0] q); assign q = d; endmodule\n"
    sub_lp = """\
module sub_m (input logic [3:0] a, output logic [3:0] y);
    localparam logic [3:0] K = 4'h5;
    lf u_lf (.d(a ^ K), .q(y));
endmodule
"""
    top = """\
module soc_top (input logic [3:0] a, output logic [3:0] y);
    sub_m u_sub (.a(a), .y(y));
endmodule
"""
    _, c = make(tmp_path / "lp", {"lf.sv": leaf, "sub_m.sv": sub_lp, "soc_top.sv": top})
    p = flatten_rejected(c)
    assert "localparam" in reasons(p) and "K" in reasons(p), reasons(p)

    sub_fn = """\
module sub_m (input logic [3:0] a, output logic [3:0] y);
    function automatic logic [3:0] my_fn(input logic [3:0] v);
        return ~v;
    endfunction
    lf u_lf (.d(my_fn(a)), .q(y));
endmodule
"""
    _, c2 = make(tmp_path / "fn", {"lf.sv": leaf, "sub_m.sv": sub_fn, "soc_top.sv": top})
    p2 = flatten_rejected(c2)
    assert "my_fn" in reasons(p2), reasons(p2)


def test_flatten_rejects_bit_selected_parameter_in_expression(tmp_path):
    leaf = "module lf (input logic [3:0] d, output logic [3:0] q); assign q = d; endmodule\n"
    sub = """\
module sub_m #(parameter logic [3:0] P = 4'hA) (input logic [2:0] a, output logic [3:0] y);
    lf u_lf (.d({P[0], a}), .q(y));
endmodule
"""
    top = """\
module soc_top (input logic [2:0] a, output logic [3:0] y);
    sub_m #(.P(4'h5)) u_sub (.a(a), .y(y));
endmodule
"""
    _, c = make(tmp_path, {"lf.sv": leaf, "sub_m.sv": sub, "soc_top.sv": top})
    p = flatten_rejected(c)
    assert "P" in reasons(p) and "bit-selected" in reasons(p), reasons(p)


def test_flatten_rejects_hierarchical_reference_in_expression(tmp_path):
    leaf = "module lf (input logic [3:0] d, output logic [3:0] q); assign q = d; endmodule\n"
    sub = """\
module sub_m (input logic [3:0] a, output logic [3:0] y);
    logic [3:0] mid;
    lf u_a (.d(a), .q(mid));
    lf u_b (.d({u_a.q[1:0], mid[1:0]}), .q(y));
endmodule
"""
    top = """\
module soc_top (input logic [3:0] a, output logic [3:0] y);
    sub_m u_sub (.a(a), .y(y));
endmodule
"""
    _, c = make(tmp_path, {"lf.sv": leaf, "sub_m.sv": sub, "soc_top.sv": top})
    p = flatten_rejected(c)
    assert "u_a.q" in reasons(p), reasons(p)


def test_flatten_constant_folded_concat_and_inout_concat(tmp_path):
    """Covers constant-folded concat ({4'h0, 4'hF}), standalone $signed / parameterized slice, and inout concat."""
    leaf = """\
module lf_io (
    input  logic [7:0] d_const,
    input  logic [3:0] d_slice,
    inout  wire  [7:0] pad,
    output logic [7:0] q
);
    assign q = d_const ^ {4'b0, d_slice} ^ pad;
endmodule
"""
    sub = """\
module sub_m #(parameter int W = 4) (
    input  logic [3:0] c_hi,
    input  logic [3:0] c_lo,
    input  logic [7:0] bus,
    inout  wire  [3:0] io_hi,
    inout  wire  [3:0] io_lo,
    output logic [7:0] y
);
    lf_io u_lf (
        .d_const ({c_hi, c_lo}),
        .d_slice (bus[W-1:0]),
        .pad     ({io_hi, io_lo}),
        .q       (y)
    );
endmodule
"""
    top = """\
module soc_top (
    input  logic [7:0] top_bus,
    inout  wire  [3:0] top_io_hi,
    inout  wire  [3:0] top_io_lo,
    output logic [7:0] top_y
);
    sub_m #(.W(4)) u_sub (
        .c_hi  (4'h0),
        .c_lo  (4'hF),
        .bus   (top_bus),
        .io_hi (top_io_hi),
        .io_lo (top_io_lo),
        .y     (top_y)
    );
endmodule
"""
    root, c = make(tmp_path, {"lf_io.sv": leaf, "sub_m.sv": sub, "soc_top.sv": top})
    _, before, after = flatten_ok(c)
    assert exists(c, "soc_top.u_lf") and not exists(c, "soc_top.u_sub")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "{4'h0, 4'hF}" in soc, soc
    assert "top_bus[(4)-1:0]" in soc, soc
    assert "{top_io_hi, top_io_lo}" in soc, soc
    assert after["error"] == 0 and after["warning"] == 0 and after["note"] <= before["note"]

