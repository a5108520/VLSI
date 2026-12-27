"""Restructuring SV patterns: constant concats, slice folding/proxies, split buses, multi-dim/indexed selects, .sig, localparams."""

from __future__ import annotations

import re
import warnings
from pathlib import Path

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service.engine import TransformationEngine
from socrtl.services.transformation_service.models import FlattenInstance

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
    return root, out.model, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p: dict) -> str:
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def run_ok(c: TestClient, ops: list[dict]):
    p = c.post("/api/edit/plan", json={"operations": ops}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    return p


def exists(c: TestClient, path: str) -> bool:
    return c.get("/api/instance", params={"path": path}).status_code == 200


# ======================================================================== 1. Pure constants & concats with constants
def test_extract_move_and_move_out_handle_pure_constant_expressions_and_const_concats(tmp_path):
    """Pure constant expressions ({4{1'b0}}, ~1'b0, {2'b01, 2'b10}) and mixed const concats ({1'b0, sig}, {2'b01, a[3:0], b})."""
    leaf = """\
module lf (
    input  logic [3:0] z_rep,
    input  logic       inv_one,
    input  logic [3:0] two_lit,
    input  logic [4:0] z_sig,
    input  logic [7:0] mix,
    output logic [7:0] q
);
    assign q = {z_rep, two_lit} ^ {3'b0, z_sig} ^ mix ^ {8{inv_one}};
endmodule
"""
    top = """\
module soc_top (
    input  logic [3:0] sig,
    input  logic [7:0] a,
    input  logic [1:0] b,
    output logic [7:0] y
);
    lf u_lf (
        .z_rep   ({4{1'b0}}),
        .inv_one (~1'b0),
        .two_lit ({2'b01, 2'b10}),
        .z_sig   ({1'b0, sig}),
        .mix     ({2'b01, a[3:0], b}),
        .q       (y)
    );
endmodule
"""
    root, _, c = make(tmp_path, {"lf.sv": leaf, "soc_top.sv": top})
    run_ok(c, [{"operation": "extract_hierarchy", "instances": ["soc_top.u_lf"], "module": "wrap_c", "instance_name": "u_w"}])
    wrap = (root / "rtl/wrap_c.sv").read_text()
    assert "{4{1'b0}}" in wrap and "~1'b0" in wrap and "{2'b01, 2'b10}" in wrap, wrap
    assert "{1'b0, sig}" in wrap and "{2'b01, a[3:0], b}" in wrap, wrap
    assert exists(c, "soc_top.u_w.u_lf")

    # Now move_instance_out back up: pure constants stay verbatim (no extra assign nets for them)
    p = run_ok(c, [{"operation": "move_instance_out", "instance": "soc_top.u_w.u_lf"}])
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "{4{1'b0}}" in soc and "~1'b0" in soc and "{2'b01, 2'b10}" in soc, soc
    enets = p["report"]["hierarchy_moved"][0]["expression_nets"]
    assert "u_lf.z_rep" not in enets and "u_lf.inv_one" not in enets and "u_lf.two_lit" not in enets, enets
    assert "u_lf.z_sig" in enets and "u_lf.mix" in enets, enets


# ======================================================================== 2. Flatten slice folding & proxy nets
def test_flatten_folds_constant_slices_and_materializes_proxies_for_non_foldable_slices(tmp_path):
    """Parent binds .p_sl(bus[15:8]) -> child slices p_sl[3:0], p_sl[5], p_sl[2 +: 4], p_sl[5 -: 2] fold directly;
    parent binds .p_cat({a, b}), .p_const(4'hA), .o_cat({o1, o0}) -> child slices materialize proxy wires + assigns."""
    leaf = """\
module lf_s (
    input  logic [3:0] s_part,
    input  logic       s_bit,
    input  logic [3:0] s_plus,
    input  logic [1:0] s_minus,
    input  logic [3:0] from_cat,
    input  logic [1:0] from_const,
    output logic [3:0] q_lo,
    output logic [3:0] q_hi,
    output logic [3:0] q_fold
);
    assign q_lo   = s_part ^ s_plus ^ from_cat;
    assign q_hi   = {s_bit, s_minus, 1'b0} ^ {2'b0, from_const};
    assign q_fold = s_part & from_cat;
endmodule
"""
    sub = """\
module sub_s (
    input  logic [7:0] p_sl,
    input  logic [7:0] p_cat,
    input  logic [3:0] p_const,
    output logic [7:0] o_cat,
    output logic [7:0] o_sl
);
    lf_s u_lf (
        .s_part     (p_sl[3:0]),
        .s_bit      (p_sl[5]),
        .s_plus     (p_sl[2 +: 4]),
        .s_minus    (p_sl[5 -: 2]),
        .from_cat   (p_cat[3:0]),
        .from_const (p_const[1:0]),
        .q_lo       (o_cat[3:0]),
        .q_hi       (o_cat[7:4]),
        .q_fold     (o_sl[3:0])
    );
    // drive upper nibble of o_sl via a second small leaf so all bits of o_sl are driven
    lf_s u_lf2 (
        .s_part     (p_sl[7:4]),
        .s_bit      (p_sl[0]),
        .s_plus     (p_sl[0 +: 4]),
        .s_minus    (p_sl[1 -: 2]),
        .from_cat   (p_cat[7:4]),
        .from_const (p_const[3:2]),
        .q_lo       (),
        .q_hi       (),
        .q_fold     (o_sl[7:4])
    );
endmodule
"""
    top = """\
module soc_top (
    input  logic [15:0] bus,
    input  logic [3:0]  a,
    input  logic [3:0]  b,
    output logic [3:0]  o1,
    output logic [3:0]  o0,
    output logic [15:0] out_bus
);
    assign out_bus[7:0] = 8'h00;
    sub_s u_sub (
        .p_sl    (bus[15:8]),
        .p_cat   ({a, b}),
        .p_const (4'hA),
        .o_cat   ({o1, o0}),
        .o_sl    (out_bus[15:8])
    );
endmodule
"""
    root, _, c = make(tmp_path, {"lf_s.sv": leaf, "sub_s.sv": sub, "soc_top.sv": top})
    run_ok(c, [{"operation": "flatten_instance", "instance": "soc_top.u_sub"}])
    assert exists(c, "soc_top.u_lf") and not exists(c, "soc_top.u_sub")
    soc = (root / "rtl/soc_top.sv").read_text()
    # Folded constant slices on both input and output!
    assert "bus[11:8]" in soc and "bus[13]" in soc and "bus[13:10]" in soc and "bus[13:12]" in soc, soc
    assert "out_bus[11:8]" in soc and "out_bus[15:12]" in soc, soc
    # Materialized proxy nets + assigns for non-foldable slices!
    assert re.search(r"assign\s+u_sub_p_cat\s*=\s*\{a,\s*b\}\s*;", soc), soc
    assert re.search(r"assign\s+u_sub_p_const\s*=\s*4'hA\s*;", soc), soc
    assert re.search(r"assign\s+\{o1,\s*o0\}\s*=\s*u_sub_o_cat\s*;", soc), soc
    assert "u_sub_p_cat[3:0]" in soc and "u_sub_p_const[1:0]" in soc and "u_sub_o_cat[3:0]" in soc, soc


# ======================================================================== 3. move_instance_out outer slices/concats/exprs
def test_move_out_handles_outer_slices_concats_expressions_and_slice_folding(tmp_path):
    """move_instance_out with outer input expr/slice/concat, output driven to slice/concat, and output read from slice."""
    leaf = """\
module lf_m (
    input  logic [3:0] d_fold,
    input  logic [3:0] d_proxy,
    input  logic [3:0] d_expr,
    input  logic [3:0] d_read_out,
    output logic [7:0] q_cat,
    output logic [3:0] q_sl
);
    assign q_cat = {d_fold ^ d_proxy, d_expr ^ d_read_out};
    assign q_sl  = d_fold & d_read_out;
endmodule
"""
    drv = "module drv4 (input logic [3:0] a, output logic [3:0] y); assign y = ~a; endmodule\n"
    q_mod = """\
module q_top (
    input  logic [7:0] in_sl,
    input  logic [7:0] in_cat,
    input  logic [3:0] in_expr,
    output logic [3:0] out_drv,
    output logic [7:0] out_cat,
    output logic [3:0] out_sl
);
    drv4 u_drv (.a(in_expr), .y(out_drv));
    lf_m u_x (
        .d_fold     (in_sl[3:0]),
        .d_proxy    (in_cat[3:0]),
        .d_expr     (in_expr),
        .d_read_out (out_drv),
        .q_cat      (out_cat),
        .q_sl       (out_sl)
    );
endmodule
"""
    top = """\
module soc_top (
    input  logic [15:0] wide_in,
    input  logic [3:0]  a,
    input  logic [3:0]  b,
    output logic [7:0]  wide_out,
    output logic [3:0]  cat_hi,
    output logic [3:0]  cat_lo
);
    q_top u_q (
        .in_sl   (wide_in[15:8]),
        .in_cat  ({a, b}),
        .in_expr (a | b),
        .out_drv (wide_out[3:0]),
        .out_cat ({cat_hi, cat_lo}),
        .out_sl  (wide_out[7:4])
    );
endmodule
"""
    root, _, c = make(tmp_path, {"lf_m.sv": leaf, "drv4.sv": drv, "q_top.sv": q_mod, "soc_top.sv": top})
    run_ok(c, [{"operation": "move_instance_out", "instance": "soc_top.u_q.u_x"}])
    assert exists(c, "soc_top.u_x") and not exists(c, "soc_top.u_q.u_x")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "wide_in[11:8]" in soc, soc                          # folded constant slice
    assert re.search(r"assign\s+u_q_in_cat\s*=\s*\{a,\s*b\}\s*;", soc), soc  # proxy for sliced concat
    assert "u_q_in_cat[3:0]" in soc, soc
    assert ".d_expr     (a | b)" in soc, soc                    # outer expression carried directly
    assert ".d_read_out (wide_out[3:0])" in soc, soc            # output-read port bound to slice
    assert ".q_cat      ({cat_hi, cat_lo})" in soc, soc         # output port bound to concat lvalue
    assert ".q_sl       (wide_out[7:4])" in soc, soc            # output port bound to slice lvalue


# ======================================================================== 4. Multi-dim & indexed part-selects
def test_multi_dim_and_indexed_part_selects_across_flatten_extract_and_move_out(tmp_path):
    """arr[0][3:0], bus[i +: 4], and bus[7 -: 4] across extract_hierarchy, flatten_instance, and move_instance_out."""
    leaf = """\
module lf_md (
    input  logic [3:0] md_in,
    input  logic [3:0] dyn_in,
    input  logic [3:0] down_in,
    output logic [3:0] q
);
    assign q = md_in ^ dyn_in ^ down_in;
endmodule
"""
    top = """\
module soc_top (
    input  logic [1:0][7:0] arr,
    input  logic [15:0]     bus,
    input  logic [3:0]      idx,
    output logic [3:0]      y
);
    lf_md u_md (
        .md_in   (arr[0][3:0]),
        .dyn_in  (bus[idx +: 4]),
        .down_in (bus[7 -: 4]),
        .q       (y)
    );
endmodule
"""
    root, _, c = make(tmp_path, {"lf_md.sv": leaf, "soc_top.sv": top})
    # 1) extract_hierarchy: idx in bus[idx +: 4] must also become a port of wrap_md!
    run_ok(c, [{"operation": "extract_hierarchy", "instances": ["soc_top.u_md"], "module": "wrap_md", "instance_name": "u_w"}])
    wrap = (root / "rtl/wrap_md.sv").read_text()
    assert "arr[0][3:0]" in wrap and "bus[idx +: 4]" in wrap and "bus[7 -: 4]" in wrap, wrap
    assert "input logic [3:0] idx" in wrap, wrap

    # 2) flatten_instance back into soc_top
    run_ok(c, [{"operation": "flatten_instance", "instance": "soc_top.u_w"}])
    assert exists(c, "soc_top.u_md") and not exists(c, "soc_top.u_w")
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "arr[0][3:0]" in soc and "bus[idx +: 4]" in soc and "bus[7 -: 4]" in soc, soc

    # 3) extract again and move_instance_out
    run_ok(c, [{"operation": "extract_hierarchy", "instances": ["soc_top.u_md"], "module": "wrap_md2", "instance_name": "u_w2"}])
    run_ok(c, [{"operation": "move_instance_out", "instance": "soc_top.u_w2.u_md"}])
    assert exists(c, "soc_top.u_md") and not exists(c, "soc_top.u_w2.u_md")
    soc2 = (root / "rtl/soc_top.sv").read_text()
    assert "arr[0][3:0]" in soc2 and "bus[idx +: 4]" in soc2 and "bus[7 -: 4]" in soc2, soc2


# ======================================================================== 5. Split-slice bus in boundary.py / extract / move / move_out
def test_split_slice_bus_extract_move_and_move_out(tmp_path):
    """u_lo drives bus[3:0] while u_hi (external) drives bus[7:4] and u_rd (selected) reads {1'b0, bus[7:4]}."""
    drv = "module drv4 (input logic [3:0] a, output logic [3:0] q); assign q = ~a; endmodule\n"
    rd = "module rd5 (input logic [4:0] d, output logic [4:0] y); assign y = d; endmodule\n"
    top = """\
module soc_top (
    input  logic [3:0] in_lo,
    input  logic [3:0] in_hi,
    output logic [7:0] bus_obs,
    output logic [4:0] rd_obs
);
    logic [7:0] bus;
    drv4 u_lo (.a(in_lo), .q(bus[3:0]));
    drv4 u_hi (.a(in_hi), .q(bus[7:4]));
    rd5  u_rd (.d({1'b0, bus[7:4]}), .y(rd_obs));
    assign bus_obs = bus;
endmodule
"""
    root, _, c = make(tmp_path / "ext", {"drv4.sv": drv, "rd5.sv": rd, "soc_top.sv": top})
    # Extract [u_lo, u_rd] without u_hi -> dedicated slice port bus_3_0 bound to bus[3:0], plus input bus for u_rd!
    run_ok(c, [{"operation": "extract_hierarchy", "instances": ["soc_top.u_lo", "soc_top.u_rd"],
                "module": "sub_split", "instance_name": "u_sp"}])
    wrap = (root / "rtl/sub_split.sv").read_text()
    soc = (root / "rtl/soc_top.sv").read_text()
    assert "output logic [3:0] bus_3_0" in wrap and "input logic [7:0] bus" in wrap, wrap
    assert ".q(bus_3_0)" in wrap and ".d({1'b0, bus[7:4]})" in wrap, wrap
    assert ".bus_3_0(bus[3:0])" in soc and ".bus(bus)" in soc, soc

    # Now test move_instance_out of u_lo out of a parent where u_hi drives bus[7:4]
    q_split = """\
module q_sp (
    input  logic [3:0] in_lo,
    input  logic [3:0] in_hi,
    output logic [7:0] bus_o
);
    logic [7:0] bus;
    drv4 u_lo (.a(in_lo), .q(bus[3:0]));
    drv4 u_hi (.a(in_hi), .q(bus[7:4]));
    assign bus_o = bus;
endmodule
"""
    top_q = """\
module soc_top (
    input  logic [3:0] in_lo,
    input  logic [3:0] in_hi,
    output logic [7:0] bus_obs
);
    q_sp u_q (.in_lo(in_lo), .in_hi(in_hi), .bus_o(bus_obs));
endmodule
"""
    root2, _, c2 = make(tmp_path / "mout", {"drv4.sv": drv, "q_sp.sv": q_split, "soc_top.sv": top_q})
    run_ok(c2, [{"operation": "move_instance_out", "instance": "soc_top.u_q.u_lo"}])
    assert exists(c2, "soc_top.u_lo") and not exists(c2, "soc_top.u_q.u_lo")
    qtxt = (root2 / "rtl/q_sp.sv").read_text()
    assert "assign bus[3:0] = bus_3_0_i;" in qtxt, qtxt

    # Now test move_instance of u_lo into a sibling u_sib while u_hi keeps driving bus[7:4]
    sib = "module sib_m (input logic [3:0] dummy_i, output logic [3:0] dummy_o); assign dummy_o = dummy_i; endmodule\n"
    top_mv = """\
module soc_top (
    input  logic [3:0] in_lo,
    input  logic [3:0] in_hi,
    input  logic [3:0] d_i,
    output logic [3:0] d_o,
    output logic [7:0] bus_obs
);
    logic [7:0] bus;
    drv4  u_lo  (.a(in_lo), .q(bus[3:0]));
    drv4  u_hi  (.a(in_hi), .q(bus[7:4]));
    sib_m u_sib (.dummy_i(d_i), .dummy_o(d_o));
    assign bus_obs = bus;
endmodule
"""
    root3, _, c3 = make(tmp_path / "mvin", {"drv4.sv": drv, "sib_m.sv": sib, "soc_top.sv": top_mv})
    run_ok(c3, [{"operation": "move_instance", "instance": "soc_top.u_lo", "into": "soc_top.u_sib"}])
    assert exists(c3, "soc_top.u_sib.u_lo") and not exists(c3, "soc_top.u_lo")
    assert ".bus_3_0(bus[3:0])" in (root3 / "rtl/soc_top.sv").read_text()
    assert ".q(bus_3_0)" in (root3 / "rtl/sib_m.sv").read_text()


# ======================================================================== 6. Implicit named (.sig) & resolved localparams
def test_implicit_named_connections_in_flatten_and_move_out(tmp_path):
    """Implicit named (.sig) on outer instance and children works in both flatten_instance and move_instance_out."""
    leaf = "module lf_imp (input logic [3:0] a, input logic [3:0] b, output logic [3:0] y); assign y = a ^ b; endmodule\n"
    sub = """\
module sub_imp (input logic [3:0] a, input logic [3:0] b, output logic [3:0] y);
    logic [3:0] mid;
    lf_imp u_c1 (.a, .b, .y(mid));
    lf_imp u_c2 (.a(mid), .b, .y);
endmodule
"""
    top = """\
module soc_top (input logic [3:0] a, input logic [3:0] b, output logic [3:0] y);
    sub_imp u_sub (.a, .b, .y);
endmodule
"""
    # Test flatten_instance with .sig on both u_sub and u_c1 / u_c2
    root1, _, c1 = make(tmp_path / "fl", {"lf_imp.sv": leaf, "sub_imp.sv": sub, "soc_top.sv": top})
    run_ok(c1, [{"operation": "flatten_instance", "instance": "soc_top.u_sub"}])
    assert exists(c1, "soc_top.u_c1") and exists(c1, "soc_top.u_c2") and not exists(c1, "soc_top.u_sub")
    soc1 = (root1 / "rtl/soc_top.sv").read_text()
    assert ".a(a)" in soc1 and ".b(b)" in soc1 and ".y(y)" in soc1, soc1

    # Test move_instance_out with .sig on u_c2
    root2, _, c2 = make(tmp_path / "mo", {"lf_imp.sv": leaf, "sub_imp.sv": sub, "soc_top.sv": top})
    run_ok(c2, [{"operation": "move_instance_out", "instance": "soc_top.u_sub.u_c2"}])
    assert exists(c2, "soc_top.u_c2") and not exists(c2, "soc_top.u_sub.u_c2")


def test_flatten_substitutes_localparam_when_present_in_parameter_values(tmp_path):
    """When an instance's parameter_values already carries a localparam's elaborated value, flatten_instance substitutes it."""
    leaf = "module lf_lp (input logic [3:0] d, output logic [3:0] q); assign q = d; endmodule\n"
    sub = """\
module sub_lp (input logic [3:0] a, output logic [3:0] y);
    localparam logic [3:0] MASK = 4'hA;
    lf_lp u_lf (.d(a & MASK), .q(y));
endmodule
"""
    top = """\
module soc_top (input logic [3:0] a, output logic [3:0] y);
    sub_lp u_sub (.a(a), .y(y));
endmodule
"""
    root, model, _ = make(tmp_path, {"lf_lp.sv": leaf, "sub_lp.sv": sub, "soc_top.sv": top})
    # Inject elaborated localparam value into u_sub.parameter_values (as frontends/callers may provide)
    u_sub = next(i for i in model.instances if i.path == "soc_top.u_sub")
    u_sub.parameter_values["MASK"] = "4'hA"
    plan = TransformationEngine(model, root).plan([FlattenInstance(instance="soc_top.u_sub")])
    assert plan.status == "PLANNED", [p.detail for p in plan.preconditions if not p.ok]
    edited = plan.edits[0].replacement
    assert "a & (4'hA)" in edited, edited
