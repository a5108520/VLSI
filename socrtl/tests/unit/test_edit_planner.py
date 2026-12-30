"""Phase G planners: every semantic operation, its layout handling and its refusals."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import (
    AddPort,
    AddSignal,
    Connect,
    Disconnect,
    Reconnect,
    RemovePort,
    RemoveSignal,
    RenameLocalSignal,
    TransformationEngine,
)
from socrtl.source.patch_engine import apply_patch


def build(tmp_path: Path, store, files: dict[str, str | bytes], top: str):
    """Write files + project.yaml (sources in dict order), compile; -> (root, model)."""
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode())
    names = "\n".join(f"      - {r}" for r in files)
    (tmp_path / "project.yaml").write_text(
        f'schema_version: "1.0"\nproject: {{name: t, top: {top}}}\nsources:\n  - language: systemverilog\n    files:\n{names}\n')
    model = CompilationManager(store).compile_project(load_project(tmp_path / "project.yaml")).model
    assert model.compilation.status.value == "ok", [d.message for d in model.diagnostics]
    return tmp_path, model


def plan(root, model, *ops):
    return TransformationEngine(model, root).plan(list(ops))


def result(root, p, rel: str) -> str:
    """The file text after the plan's patch (independent of the engine's own edit application)."""
    return apply_patch(p.patch, lambda r: (root / r).read_bytes())[rel].decode()


def reasons(p) -> str:
    return " | ".join(f"{c.id}: {c.detail}" for c in p.failures())


LEAF = """\
module leaf (
    input  logic clk,
    input  logic d,   // data in
    output logic q    // last port, with a comment
);
    assign q = d;
endmodule
"""
TOP = """\
module top (
    input logic clk,
    input logic d
);
    logic w;
    leaf u0 (
        .clk (clk),
        .d   (d),
        .q   (w)
    );
    leaf u1 (.clk(clk), .d(d), .q());
endmodule
"""


# ------------------------------------------------------------------------ add_port
def test_add_port_spec_patch(compile_design):
    root, out = compile_design("edit_usecase")
    p = plan(root, out.model, AddPort(module="gpu_top", name="scan_mode", direction="input", type="logic"))
    assert p.status == "PLANNED", reasons(p)
    assert p.patch.splitlines()[3:] == [
        "@@ -1,5 +1,6 @@", " module gpu_top (", "     input logic clk,", "-    input logic rst_n",
        "+    input logic rst_n,", "+    input logic scan_mode", " );", " ", "     gpc_top u_gpc0 ("] or \
        "+    input logic rst_n,\n+    input logic scan_mode\n" in p.patch
    assert p.files_affected == ["rtl/gpu_top.sv"] and len(p.edits) == 2
    assert p.expectations == [{"kind": "port_added", "module": "gpu_top", "name": "scan_mode",
                               "direction": "input", "width": 1, "type": "logic"}]
    assert p.plan_id.startswith("plan-")


def test_add_port_keeps_a_trailing_comment_attached_to_its_port(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    p = plan(root, m, AddPort(module="leaf", name="scan", direction="input", width=8))
    new = result(root, p, "leaf.sv")
    assert "    output logic q,    // last port, with a comment\n    input logic [7:0] scan\n);" in new
    # the ONLY differences from the original are the inserted comma and the new port line
    expected = LEAF.replace("output logic q    // last port, with a comment\n",
                            "output logic q,    // last port, with a comment\n    input logic [7:0] scan\n")
    assert new == expected


def test_add_port_in_a_single_line_and_empty_and_no_port_headers(tmp_path, store):
    files = {"a.sv": "module a (input logic x, output logic y); assign y = x; endmodule\n",
             "b.sv": "module b ();\nendmodule\n", "c.sv": "module c;\nendmodule\n",
             "d.sv": "module d (\n);\nendmodule\n",
             "top.sv": "module top; a ua(.x(1'b0), .y()); b ub(); c uc(); d ud(); endmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    assert "module a (input logic x, output logic y, input logic z);" in result(
        root, plan(root, m, AddPort(module="a", name="z", direction="input")), "a.sv")
    assert "module b (output logic [3:0] o);" in result(
        root, plan(root, m, AddPort(module="b", name="o", direction="output", width=4)), "b.sv")
    assert "module c (\n    input logic i\n);" in result(
        root, plan(root, m, AddPort(module="c", name="i", direction="input")), "c.sv")
    assert result(root, plan(root, m, AddPort(module="d", name="i", direction="input")), "d.sv") == \
        "module d (\n    input logic i\n);\nendmodule\n"


def test_two_ports_added_to_one_module_in_one_plan_extend_one_insertion(tmp_path, store):
    """Regression: two insertions at one anchor would give `,,` or a missing comma."""
    files = {"a.sv": "module a (input logic x, output logic y); assign y = x; endmodule\n",
             "b.sv": "module b ();\nendmodule\n", "c.sv": "module c;\nendmodule\n",
             "d.sv": "module d (\n);\nendmodule\n", "leaf.sv": LEAF,
             "top.sv": "module top; a ua(.x(1'b0), .y()); b ub(); c uc(); d ud();"
                       " leaf ul(.clk(1'b0), .d(1'b0), .q()); endmodule\n"}
    root, m = build(tmp_path, store, files, "top")

    def two(mod, rel):
        p = plan(root, m, AddPort(module=mod, name="p1", direction="input"),
                 AddPort(module=mod, name="p2", direction="output", width=4))
        assert p.status == "PLANNED", reasons(p)
        return result(root, p, rel)

    assert "module a (input logic x, output logic y, input logic p1, output logic [3:0] p2);" in two("a", "a.sv")
    assert "module b (input logic p1, output logic [3:0] p2);" in two("b", "b.sv")
    assert "module c (\n    input logic p1,\n    output logic [3:0] p2\n);" in two("c", "c.sv")
    assert two("d", "d.sv") == "module d (\n    input logic p1,\n    output logic [3:0] p2\n);\nendmodule\n"
    out = two("leaf", "leaf.sv")
    assert ("    output logic q,    // last port, with a comment\n"
            "    input logic p1,\n    output logic [3:0] p2\n);") in out
    # the same name twice in one plan is still a collision
    p = plan(root, m, AddPort(module="leaf", name="p1", direction="input"),
             AddPort(module="leaf", name="p1", direction="input"))
    assert p.rejected and "already exists" in reasons(p)
    p = plan(root, m, AddSignal(module="leaf", name="s"), AddSignal(module="leaf", name="s"))
    assert p.rejected and "already exists" in reasons(p)


def test_crlf_files_stay_crlf(tmp_path, store):
    crlf = LEAF.replace("\n", "\r\n").encode()
    root, m = build(tmp_path, store, {"leaf.sv": crlf, "top.sv": TOP}, "top")
    p = plan(root, m, AddPort(module="leaf", name="scan", direction="input"))
    new = apply_patch(p.patch, lambda r: (root / r).read_bytes())["leaf.sv"]
    assert b"\n" not in new.replace(b"\r\n", b"")  # no bare LF introduced
    assert b"    input logic scan\r\n);" in new
    assert new.count(b"\r\n") == crlf.count(b"\r\n") + 1


@pytest.mark.parametrize("name, why", [
    ("clk", "already exists"), ("w", "already exists"), ("u0", "already exists"),
    ("module", "reserved"), ("1bad", "pattern"), ("a-b", "pattern"),
])
def test_add_port_rejects_bad_or_taken_names(tmp_path, store, name, why):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    try:
        op = AddPort(module="top", name=name, direction="input")
    except ValueError:
        assert why == "pattern"
        return
    p = plan(root, m, op)
    assert p.rejected and why in reasons(p) and p.edits == [] and p.patch == ""


def test_add_port_rejects_unknown_module_bad_type_and_non_ansi(tmp_path, store):
    nonansi = "module na (clk, q);\n    input clk; output q;\n    assign q = clk;\nendmodule\n"
    root, m = build(tmp_path, store, {"na.sv": nonansi, "top.sv": "module top; logic w; na u(.clk(1'b0), .q(w)); endmodule\n"}, "top")
    p = plan(root, m, AddPort(module="nope", name="x", direction="input"))
    assert p.rejected and "unknown module 'nope'" in reasons(p)
    assert "unknown module 'na_'" in reasons(plan(root, m, AddPort(module="na_", name="x", direction="input")))
    na = plan(root, m, AddPort(module="na", name="x", direction="input"))  # non-ANSI: header list + declaration
    assert na.status == "PLANNED", reasons(na)
    assert "module na (clk, q, x);" in result(root, na, "na.sv") and "input logic x;" in result(root, na, "na.sv")
    bad = plan(root, m, AddPort(module="top", name="x", direction="input", type="logic; $display"))
    assert bad.rejected and "only simple types" in reasons(bad)


# --------------------------------------------------------------------- remove_port
def test_remove_port_everywhere_and_comma_handling(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF.replace("    assign q = d;", "    assign q = 1'b0;"),
                                      "top.sv": TOP}, "top")
    p = plan(root, m, RemovePort(module="leaf", name="d"))  # unused inside leaf now
    assert p.status == "PLANNED", reasons(p)
    leaf, top = result(root, p, "leaf.sv"), result(root, p, "top.sv")
    assert "    input  logic d," not in leaf and "input  logic clk,\n    output logic q    // last" in leaf
    assert ".d   (d)," not in top and ".clk (clk),\n        .q   (w)" in top
    assert "leaf u1 (.clk(clk), .q());" in top  # same-line list: one comma went with the item
    assert p.files_affected == ["leaf.sv", "top.sv"]


def test_remove_last_port_takes_the_preceding_comma(tmp_path, store):
    leaf = "module leaf (\n    input logic clk,\n    input logic x\n);\nendmodule\n"
    top = "module top; leaf u(.clk(1'b0), .x(1'b0)); endmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    p = plan(root, m, RemovePort(module="leaf", name="x"))
    assert result(root, p, "leaf.sv") == "module leaf (\n    input logic clk\n);\nendmodule\n"
    assert result(root, p, "top.sv") == "module top; leaf u(.clk(1'b0)); endmodule\n"


def test_remove_port_refuses_when_used_and_names_the_places(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    p = plan(root, m, RemovePort(module="leaf", name="d"))
    assert p.rejected and "still used by 1 reference" in reasons(p) and "leaf.sv:6" in reasons(p)


def test_remove_port_refuses_ordered_connections_and_unknown_ports(tmp_path, store):
    leaf = "module leaf (input logic a, input logic b);\nendmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": "module top; leaf u(1'b0, 1'b1); endmodule\n"}, "top")
    assert "ordered" in reasons(plan(root, m, RemovePort(module="leaf", name="a")))
    assert "no port 'zz'" in reasons(plan(root, m, RemovePort(module="leaf", name="zz")))


def test_remove_port_leaves_wildcard_instances_alone(tmp_path, store):
    leaf = "module leaf (input logic a, input logic b);\nendmodule\n"
    top = "module top; logic a, b; leaf u(.*); endmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    p = plan(root, m, RemovePort(module="leaf", name="b"))
    assert p.status == "PLANNED" and p.files_affected == ["leaf.sv"]  # `.*` needs no edit


# ------------------------------------------------------------------------- signals
def test_add_signal_goes_below_the_header_with_the_body_indent(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    new = result(root, plan(root, m, AddSignal(module="leaf", name="tmp", width=4)), "leaf.sv")
    assert new.startswith("module leaf (") and ");\n    logic [3:0] tmp;\n    assign q = d;" in new
    wire = result(root, plan(root, m, AddSignal(module="top", name="ww", type="wire")), "top.sv")
    assert ");\n    wire ww;\n    logic w;" in wire


def test_add_signal_in_a_one_line_module_stays_inside_the_module(tmp_path, store):
    """Regression: the end of the header's LINE is after `endmodule` here; the declaration must not go there."""
    root, m = build(tmp_path, store, {"leaf.sv": "module leaf (input logic a); endmodule\n",
                                      "top.sv": "module top; leaf u(.a(1'b0)); endmodule\n"}, "top")
    p = plan(root, m, AddSignal(module="top", name="s"))
    assert result(root, p, "top.sv") == "module top;\n    logic s; leaf u(.a(1'b0)); endmodule\n"


def test_add_signal_rejects_collisions(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    for n in ("w", "clk", "u0"):
        assert plan(root, m, AddSignal(module="top", name=n)).rejected


def test_remove_signal_single_and_multi_declarator(tmp_path, store):
    leaf = "module leaf (input logic i);\n    logic a, b, c;\n    logic only;\nendmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": "module top; leaf u(.i(1'b0)); endmodule\n"}, "top")
    assert result(root, plan(root, m, RemoveSignal(module="leaf", name="b")), "leaf.sv") == \
        "module leaf (input logic i);\n    logic a, c;\n    logic only;\nendmodule\n"
    assert result(root, plan(root, m, RemoveSignal(module="leaf", name="c")), "leaf.sv") == \
        "module leaf (input logic i);\n    logic a, b;\n    logic only;\nendmodule\n"
    assert result(root, plan(root, m, RemoveSignal(module="leaf", name="only")), "leaf.sv") == \
        "module leaf (input logic i);\n    logic a, b, c;\nendmodule\n"


def test_remove_signal_refuses_used_signals_and_ports(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    p = plan(root, m, RemoveSignal(module="top", name="w"))
    assert p.rejected and "still used by 1 reference" in reasons(p)
    assert "is a port" in reasons(plan(root, m, RemoveSignal(module="top", name="clk")))
    assert "no local declaration" in reasons(plan(root, m, RemoveSignal(module="top", name="nope")))


# ------------------------------------------------------------------------- rename
def test_rename_changes_every_reference_including_conditions(tmp_path, store):
    leaf = ("module leaf (input logic clk, input logic d, output logic q);\n"
            "    logic r;\n    always_ff @(posedge clk) begin\n        if (r) r <= d; else r <= ~d;\n    end\n"
            "    assign q = r;\nendmodule\n")
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": "module top; logic o; leaf u(.clk(1'b0), .d(1'b1), .q(o)); endmodule\n"}, "top")
    p = plan(root, m, RenameLocalSignal(module="leaf", old_name="r", new_name="state"))
    assert p.status == "PLANNED", reasons(p)
    new = result(root, p, "leaf.sv")
    assert new == leaf.replace("logic r;", "logic state;").replace("if (r) r <= d; else r <= ~d;",
                                                                   "if (state) state <= d; else state <= ~d;").replace(
        "assign q = r;", "assign q = state;")
    # declaration + `if (r)` + the two assignment targets... + `assign q = r`: 5 distinct locations
    assert len(p.edits) == 5
    assert p.report["summary"] == ["rename 'r' -> 'state' in leaf (5 location(s))"]


def test_rename_updates_port_connection_expressions_in_the_parent(tmp_path, store):
    top = "module top (input logic i);\n    logic w;\n    logic o;\n    leaf u(.a(i), .y(w));\n    assign o = w;\nendmodule\n"
    leaf = "module leaf (input logic a, output logic y);\n    assign y = a;\nendmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    new = result(root, plan(root, m, RenameLocalSignal(module="top", old_name="w", new_name="wire_y")), "top.sv")
    assert ".y(wire_y)" in new and "assign o = wire_y;" in new and "logic wire_y;" in new and " w;" not in new


def test_rename_refuses_unsafe_cases(tmp_path, store):
    leaf = "module leaf (input logic a, output logic y);\n    assign y = a;\nendmodule\n"
    top = ("module top (input logic a);\n    logic y;\n    leaf u(.a, .y);\n"          # `.a`, `.y` implicit
           "    logic z;\n    leaf v(.*);\nendmodule\n")
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    assert "implicit connection" in reasons(plan(root, m, RenameLocalSignal(module="top", old_name="y", new_name="yy"))) \
        or ".y connects by name" in reasons(plan(root, m, RenameLocalSignal(module="top", old_name="y", new_name="yy")))
    assert plan(root, m, RenameLocalSignal(module="top", old_name="y", new_name="yy")).rejected
    assert "is a port" in reasons(plan(root, m, RenameLocalSignal(module="top", old_name="a", new_name="aa")))
    assert "reserved" in reasons(plan(root, m, RenameLocalSignal(module="top", old_name="z", new_name="wire")))
    assert "already exists" in reasons(plan(root, m, RenameLocalSignal(module="top", old_name="z", new_name="y")))


def test_rename_refuses_hierarchical_references_and_unelaborated_generate(tmp_path, store):
    leaf = "module leaf (input logic a);\n    logic inner;\n    assign inner = a;\nendmodule\n"
    top = "module top; logic o; leaf u(.a(1'b0)); assign o = u.inner; endmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")
    p = plan(root, m, RenameLocalSignal(module="leaf", old_name="inner", new_name="x"))
    assert p.rejected and "hierarchical" in reasons(p)

    gen = ("module g #(parameter int ON = 0) (input logic a);\n    logic s;\n    assign s = a;\n"
           "    if (ON) begin : g_on\n        logic t;\n        assign t = s;\n    end\nendmodule\n")
    root2, m2 = build(tmp_path / "g", store, {"g.sv": gen, "top.sv": "module top; g u(.a(1'b0)); endmodule\n"}, "top")
    p2 = plan(root2, m2, RenameLocalSignal(module="g", old_name="s", new_name="s2"))
    assert p2.rejected and "generate branch is not elaborated" in reasons(p2)


# ------------------------------------------------------------------------ connect
def test_connect_spec_patch_and_expectation(compile_design):
    root, out = compile_design("edit_usecase")
    # the design from the spec already has gpc_top.scan_mode; gpu_top has no such signal yet -> add a port first
    m = out.model
    p0 = plan(root, m, Connect(source="scan_mode", destination="gpu_top.u_gpc0.scan_mode"))
    assert p0.rejected and "unknown source 'scan_mode'" in reasons(p0)


@pytest.fixture
def conn_design(tmp_path, store):
    leaf = ("module leaf (input logic clk, input logic [7:0] d, input logic en, input logic [3:0] k, output logic [7:0] q);\n"
            "    assign q = d & {8{en}} & {k, k};\nendmodule\n")
    top = ("module top (input logic clk, input logic [15:0] bus, input logic ena, output logic [7:0] o);\n"
           "    logic [7:0] w8;\n    logic [3:0] w4;\n    logic en;\n"
           "    leaf u0 (\n        .clk(clk),\n        .d(),\n        .en(ena),\n        .k(w4),\n        .q(w8)\n    );\n"
           "    leaf u1 (.clk(clk), .d(bus[7:0]), .en(), .k(), .q());\n"
           "    leaf u2 (.clk, .d(), .en(), .k(), .q());\n"
           "    leaf u3 (.*, .d(w8), .k(), .q());\n"
           "    assign o = w8;\nendmodule\n")
    return build(tmp_path, store, {"leaf.sv": leaf, "top.sv": top}, "top")


def test_connect_into_empty_parentheses_keeps_the_spacing(conn_design):
    root, m = conn_design
    p = plan(root, m, Connect(source="bus", bits="15:8", destination="top.u0.d"))
    assert p.status == "PLANNED", reasons(p)
    assert result(root, p, "top.sv").count("        .d(bus[15:8]),\n") == 1
    assert p.expectations[0]["source"] == "top.bus" and p.expectations[0]["source_bits"] == [8, 8]


def test_connect_to_a_constant_and_to_a_whole_net(conn_design):
    root, m = conn_design
    c = plan(root, m, Connect(source="1'b1", destination="top.u1.en"))
    assert "leaf u1 (.clk(clk), .d(bus[7:0]), .en(1'b1), .k(), .q());" in result(root, c, "top.sv")
    assert c.expectations[0]["constant"] == "1'b1" and c.expectations[0]["source"] is None
    w = plan(root, m, Connect(source="w4", destination="top.u1.k"))
    assert ".k(w4)" in result(root, w, "top.sv")


def test_connect_converts_implicit_name_and_appends_beside_wildcards(conn_design):
    root, m = conn_design
    # u2 uses `.clk` (implicit name) and has no explicit `.d` etc.; `.d()` is empty
    p = plan(root, m, Connect(source="w8", destination="top.u2.d"))
    assert "leaf u2 (.clk, .d(w8), .en(), .k(), .q());" in result(root, p, "top.sv")
    # `.*` auto-connects u3.en to the local `en`; an explicit override is appended after the last item
    p3 = plan(root, m, Reconnect(source="ena", destination="top.u3.en"))
    assert p3.status == "PLANNED", reasons(p3)
    assert "leaf u3 (.*, .d(w8), .k(), .q(), .en(ena));" in result(root, p3, "top.sv")
    # ...and that implicit connection counts as connected: `connect` refuses, `reconnect` is required
    assert "already connected to 'en'" in reasons(plan(root, m, Connect(source="ena", destination="top.u3.en")))


def test_connect_requires_reconnect_for_a_connected_port(conn_design):
    root, m = conn_design
    p = plan(root, m, Connect(source="w4", destination="top.u0.en"))
    assert p.rejected and "already connected to 'ena'" in reasons(p) and "reconnect" in reasons(p)
    r = plan(root, m, Reconnect(source="ena", destination="top.u0.k", bits=None, allow_width_mismatch=True))
    assert ".k(ena)" in result(root, r, "top.sv") and r.status == "PLANNED"


@pytest.mark.parametrize("op, needle", [
    (Connect(source="w4", destination="top.u0.d"), "width"),                       # 4 into an 8-bit port
    (Connect(source="nope", destination="top.u0.d"), "unknown source"),
    (Connect(source="top.u0.q", destination="top.u1.d"), "not in top"),            # child port: other scope
    (Connect(source="bus", bits="20:8", destination="top.u0.d"), "declared range"),
    (Connect(source="bus", bits="3:8", destination="top.u0.d"), "msb < lsb"),
    (Connect(source="ena", destination="top.nope.d"), "unknown destination"),
    (Connect(source="ena", destination="top.u0.clk.x"), "unknown destination"),
    (Connect(source="ena", destination="top.bus"), "design boundary"),
])
def test_connect_refusals(conn_design, op, needle):
    root, m = conn_design
    p = plan(root, m, op)
    assert p.rejected and needle in reasons(p) and p.edits == []


def test_connect_refuses_the_top_instance_and_driver_conflicts(conn_design):
    root, m = conn_design
    assert "design boundary" in reasons(plan(root, m, Connect(source="ena", destination="top.ena")))
    # u1.q driving `w8` (already driven by u0.q) would create multiple drivers
    p = plan(root, m, Connect(source="w8", destination="top.u1.q"))
    assert p.rejected and "multiple drivers" in reasons(p)
    q = plan(root, m, Connect(source="bus", destination="top.u1.q", allow_width_mismatch=True))
    assert q.rejected and "input port" in reasons(q)  # a child output cannot drive an input of the parent
    assert "constants may only connect to inputs" in reasons(plan(root, m, Connect(source="1'b0", destination="top.u1.q")))


def test_disconnect_variants(conn_design):
    root, m = conn_design
    named = result(root, plan(root, m, Disconnect(port="top.u0.en")), "top.sv")
    assert "        .en(),\n        .k(w4)" in named
    implicit = result(root, plan(root, m, Disconnect(port="top.u2.clk")), "top.sv")
    assert "leaf u2 (.clk(), .d()," in implicit
    wild = result(root, plan(root, m, Disconnect(port="top.u3.clk")), "top.sv")  # connected only by `.*`
    assert "leaf u3 (.*, .d(w8), .k(), .q(), .clk());" in wild
    already = plan(root, m, Disconnect(port="top.u1.en"))
    assert already.rejected and "already unconnected" in reasons(already)


def test_ordered_connections_are_never_edited(tmp_path, store):
    leaf = "module leaf (input logic a, input logic b);\nendmodule\n"
    root, m = build(tmp_path, store, {"leaf.sv": leaf, "top.sv": "module top; logic x, y; leaf u(x, y); endmodule\n"}, "top")
    p = plan(root, m, Disconnect(port="top.u.a"))
    assert p.rejected and "ordered" in reasons(p)


# ---------------------------------------------------------- source policy refusals
def test_replicated_instances_are_ambiguous(compile_design):
    root, out = compile_design("param_generate")
    p = plan(root, out.model, Connect(source="data", bits="3:0", destination="top.u_arr[0].d", allow_width_mismatch=True))
    assert p.rejected and "AMBIGUOUS_LOCATION" in reasons(p)
    q = plan(root, out.model, Disconnect(port="top.g_lane[0].u_lane.d"))
    assert q.rejected and "AMBIGUOUS_LOCATION" in reasons(q)


def test_generated_vendor_included_and_macro_sources_are_never_edited(compile_design):
    root, out = compile_design("origin_generated")
    p = plan(root, out.model, AddPort(module="gen_leaf", name="x", direction="input"))
    assert p.rejected and "ORIGIN_NOT_DIRECT:GENERATED_SOURCE" in reasons(p)
    root2, out2 = compile_design("macros_includes")
    p2 = plan(root2, out2.model, AddPort(module="inc_mod", name="x", direction="input"))
    assert p2.rejected and "ORIGIN_NOT_DIRECT:INCLUDED_SOURCE" in reasons(p2)
    p3 = plan(root2, out2.model, RemoveSignal(module="top", name="from_macro"))
    assert p3.rejected and "ORIGIN_NOT_DIRECT:MACRO_EXPANSION" in reasons(p3)


def test_stale_and_read_only_files_are_refused(compile_design):
    root, out = compile_design("edit_usecase")
    f = root / "rtl" / "gpu_top.sv"
    f.write_text("// edited after the compile\n" + f.read_text())
    p = plan(root, out.model, AddPort(module="gpu_top", name="x", direction="input"))
    assert p.rejected and "HASH_MISMATCH" in reasons(p)
    root2, out2 = compile_design("edit_usecase")
    g = root2 / "rtl" / "gpu_top.sv"
    os.chmod(g, stat.S_IREAD)
    try:
        if os.access(g, os.W_OK):
            pytest.skip("cannot make a file read-only here")
        assert "FILE_NOT_WRITABLE" in reasons(plan(root2, out2.model, AddPort(module="gpu_top", name="x", direction="input")))
    finally:
        os.chmod(g, stat.S_IWRITE | stat.S_IREAD)


def test_a_failed_base_snapshot_cannot_be_edited(compile_design):
    root, out = compile_design("syntax_error")
    p = plan(root, out.model, AddPort(module="top", name="x", direction="input"))
    assert p.rejected and "base snapshot" in reasons(p)


# ------------------------------------------------------------- atomicity / plans
def test_plans_are_atomic_one_bad_operation_rejects_everything(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    good = AddSignal(module="top", name="fresh")
    bad = AddSignal(module="top", name="w")
    p = plan(root, m, good, bad)
    assert p.rejected and p.edits == [] and p.patch == "" and p.files_affected == []
    assert any(c.id.startswith("op0:") and c.ok for c in p.preconditions)  # the good one was fine...
    assert any(c.id.startswith("op1:") and not c.ok for c in p.preconditions)  # ...the bad one decides


def test_independent_operations_combine_into_one_patch(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    p = plan(root, m, AddSignal(module="top", name="s1"), AddSignal(module="leaf", name="s2"))
    assert p.status == "PLANNED" and p.files_affected == ["leaf.sv", "top.sv"]
    assert "diff --git a/leaf.sv" in p.patch and "diff --git a/top.sv" in p.patch


def test_plans_are_deterministic(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    ops = [AddPort(module="leaf", name="z", direction="input"), AddSignal(module="top", name="s")]
    a, b = plan(root, m, *ops), plan(root, m, *ops)
    assert a.plan_id == b.plan_id and a.patch == b.patch and a.edits == b.edits
    assert plan(root, m, AddSignal(module="top", name="other")).plan_id != a.plan_id


def test_every_plan_records_its_preconditions_and_hashes(compile_design):
    root, out = compile_design("edit_usecase")
    p = plan(root, out.model, AddPort(module="gpu_top", name="scan_mode", direction="input"))
    ids = [c.id for c in p.preconditions]
    assert "op0:definition-exists" in ids and "op0:editable" in ids and "op0:name-unique" in ids
    assert ids[-1] == "edits-consistent" and all(c.ok for c in p.preconditions)
    assert set(p.original_hashes) == set(p.result_hashes) == {"rtl/gpu_top.sv"}
    assert p.original_hashes != p.result_hashes and p.base_snapshot == out.model.snapshot_id


def test_empty_request_is_rejected(compile_design):
    root, out = compile_design("edit_usecase")
    assert plan(root, out.model).rejected


# ------------------------------------------------- operations that refer to what an earlier one creates
def test_a_new_signal_can_be_declared_and_connected_in_one_atomic_plan(tmp_path, store):
    # u1.d is connected in TOP; use a design where it is open
    top = TOP.replace("leaf u1 (.clk(clk), .d(d), .q());", "leaf u1 (.clk(clk), .d(), .q());")
    root, m = build(tmp_path / "b", store, {"leaf.sv": LEAF, "top.sv": top}, "top")
    p = plan(root, m, AddSignal(module="top", name="fresh"), Connect(source="fresh", destination="top.u1.d"))
    assert p.status == "PLANNED", reasons(p)
    out = result(root, p, "top.sv")
    assert "    logic fresh;\n" in out and ".d(fresh)" in out
    order = plan(root, m, Connect(source="fresh", destination="top.u1.d"), AddSignal(module="top", name="fresh"))
    assert order.rejected and "unknown source 'fresh'" in reasons(order)  # declared AFTER use: refused


def test_a_new_port_can_be_declared_and_connected_in_one_plan(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    p = plan(root, m, AddPort(module="leaf", name="extra", direction="input"),
             Connect(source="d", destination="top.u0.extra"))
    assert p.status == "PLANNED", reasons(p)
    assert "input logic extra" in result(root, p, "leaf.sv") and ".extra(d)" in result(root, p, "top.sv")
    assert ".extra" not in result(root, p, "top.sv").split("leaf u1")[1].split(";")[0]  # u1 keeps it open


def test_the_whole_chain_validates_new_net_driven_by_an_output_and_read_by_a_new_pin(tmp_path, store):
    from socrtl.services.project_service import load_project
    from socrtl.services.validation_service import validate_plan

    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    proj = load_project(root / "project.yaml")
    p = plan(root, m, AddSignal(module="top", name="qq"),
             Connect(source="qq", destination="top.u1.q"),           # u1's open output now drives `qq`
             AddPort(module="leaf", name="extra", direction="input"),
             Connect(source="qq", destination="top.u0.extra"))        # ... and a NEW pin of u0 reads it
    assert p.status == "PLANNED", reasons(p)
    v = validate_plan(p, m, proj)
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    # the second instance got the new input too, unconnected: reported, not hidden
    assert any("top.u1.extra" in x for x in v.delta["findings_added"]), v.delta["findings_added"]


def test_pending_signals_are_scoped_to_their_module(tmp_path, store):
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": TOP}, "top")
    p = plan(root, m, AddSignal(module="leaf", name="inner"), Connect(source="inner", destination="top.u0.d"))
    assert p.rejected  # `inner` lives in leaf, not in top


def test_a_new_wire_without_a_driver_is_an_expected_finding_not_a_failure(tmp_path, store):
    from socrtl.services.project_service import load_project
    from socrtl.services.validation_service import validate_plan

    top = TOP.replace("leaf u1 (.clk(clk), .d(d), .q());", "leaf u1 (.clk(clk), .d(), .q());")
    root, m = build(tmp_path, store, {"leaf.sv": LEAF, "top.sv": top}, "top")
    p = plan(root, m, AddSignal(module="top", name="fresh"), Connect(source="fresh", destination="top.u1.d"))
    v = validate_plan(p, m, load_project(root / "project.yaml"))
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    assert any("CONN003" in x and "top.fresh" in x for x in v.delta["findings_added"])  # still reported


def test_reconnect_an_input_to_a_concatenation_of_bit_ranges(conn_design):
    root, m = conn_design
    p = plan(root, m, Reconnect(source="{bus[15:12], w4}", destination="top.u1.d"))
    assert p.status == "PLANNED", reasons(p)
    assert ".d({bus[15:12], w4})" in result(root, p, "top.sv")
    assert p.expectations[0]["parts"] == ["top.bus", "top.w4"]
    assert plan(root, m, Reconnect(source="{4=bus[15:12], 4=w4}", destination="top.u1.d")).status == "PLANNED"
    for bad in ("{6=bus[15:12], 2=w4}", "{bus[15:8], w4}", "{bus[15:12], nothing}", "{4'h0, {w4}}"):
        assert plan(root, m, Reconnect(source=bad, destination="top.u1.d")).status != "PLANNED", bad
