"""Phase H: cross-hierarchy connect (PROMOTE_THROUGH_PORTS): atomic, validated, explicit refusals."""

from __future__ import annotations

import os
import stat

import pytest

from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import Connect
from socrtl.services.validation_service import apply_change_set, validate_plan, write_change_set

from .test_edit_planner import build, plan, reasons, result

PROMOTE = "PROMOTE_THROUGH_PORTS"

DFT = "module dft (input logic clk);\n    logic scan_en;\n    assign scan_en = clk;\nendmodule\n"
CORE = ("module core (\n    input logic clk,\n    input logic scan_mode\n);\n    logic q;\n"
        "    always_ff @(posedge clk) q <= scan_mode;\nendmodule\n")
CPU = "module cpu_ss (input logic clk);\n    core u_core (.clk(clk), .scan_mode());\nendmodule\n"
SOC = "module soc (input logic clk);\n    dft u_dft (.clk(clk));\n    cpu_ss u_cpu (.clk(clk));\nendmodule\n"
FILES = {"dft.sv": DFT, "core.sv": CORE, "cpu.sv": CPU, "soc.sv": SOC}


def conn(src, dst, **kw):
    return Connect(source=src, destination=dst, strategy=PROMOTE, **kw)


def validated(root, model, p):
    v = validate_plan(p, model, load_project(root / "project.yaml"))
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors,
                      [(s.name, s.detail) for s in v.stages if s.status == "FAIL"])
    return v


def test_up_and_down_route_exact_patch_and_validation(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    assert p.status == "PLANNED", reasons(p)
    assert result(root, p, "dft.sv") == (
        "module dft (input logic clk, output logic u_dft_scan_en);\n    logic scan_en;\n"
        "    assign scan_en = clk;\n    assign u_dft_scan_en = scan_en;\nendmodule\n")
    assert result(root, p, "cpu.sv") == (
        "module cpu_ss (input logic clk, input logic u_dft_scan_en);\n"
        "    core u_core (.clk(clk), .scan_mode(u_dft_scan_en));\nendmodule\n")
    assert result(root, p, "soc.sv") == (
        "module soc (input logic clk);\n    logic u_dft_scan_en;\n"
        "    dft u_dft (.clk(clk), .u_dft_scan_en(u_dft_scan_en));\n"
        "    cpu_ss u_cpu (.clk(clk), .u_dft_scan_en(u_dft_scan_en));\nendmodule\n")
    assert p.files_affected == ["cpu.sv", "dft.sv", "soc.sv"]  # core.sv is untouched: its port already exists
    # the report names every boundary, port and binding
    (pr,) = p.report["promotions"]
    assert pr["boundaries_crossed"] == ["soc.u_dft (out)", "soc.u_cpu (in)"]
    assert [(x["module"], x["direction"]) for x in pr["ports_added"]] == [("dft", "output"), ("cpu_ss", "input")]
    assert [b["instance"] for b in pr["bindings_added"]] == ["soc.u_dft", "soc.u_cpu", "soc.u_cpu.u_core"]
    assert pr["signal_added"] == {"module": "soc", "name": "u_dft_scan_en", "width": 1}
    assert pr["scope_common"] == "soc"
    v = validated(root, m, p)
    assert v.delta["findings_resolved"] == ["CONN001 soc.u_cpu.u_core.scan_mode (error)"]
    assert v.delta["ports"]["added"] == 2 and v.delta["instances"] == {"added": 0, "removed": 0}


def test_apply_then_recompile_reaches_the_destination(tmp_path, store):
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.query_service import QueryService
    root, m = build(tmp_path, store, FILES, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    p.validation = validated(root, m, p)
    p.status = "VALIDATED"
    write_change_set(p, tmp_path / "cs")
    assert apply_change_set(p, root)
    out = CompilationManager(store).compile_project(load_project(root / "project.yaml"))
    assert out.model.compilation.status.value == "ok"
    assert out.model.snapshot_id == p.validation.result_snapshot  # the validated snapshot IS the real one
    path = QueryService(out.model).get_connection_path("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode")
    assert path.edges
    assert not [f for f in out.model.check_findings if f.check_id == "CONN001"]


def test_down_only_route_with_a_bit_select(tmp_path, store):
    files = dict(FILES)
    files["soc.sv"] = ("module soc (input logic clk, input logic [3:0] bus);\n"
                       "    dft u_dft (.clk(clk));\n    cpu_ss u_cpu (.clk(clk));\nendmodule\n")
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.bus", "soc.u_cpu.u_core.scan_mode", bits="2"))
    assert p.status == "PLANNED", reasons(p)
    assert "    cpu_ss u_cpu (.clk(clk), .bus(bus[2]));\n" in result(root, p, "soc.sv")
    assert "module cpu_ss (input logic clk, input logic bus);" in result(root, p, "cpu.sv")
    assert "dft" not in p.files_affected and "dft.sv" not in p.files_affected
    assert p.report["promotions"][0]["signal_added"] is None  # no wire needed: the source is in the common scope
    validated(root, m, p)


def test_up_only_route_destination_in_the_common_scope(tmp_path, store):
    files = {
        "core.sv": "module core (input logic clk, output logic q);\n    assign q = clk;\nendmodule\n",
        "cpu.sv": "module cpu_ss (input logic clk);\n    core u_core (.clk(clk), .q());\nendmodule\n",
        "mon.sv": "module mon (input logic clk, input logic seen);\n    logic r;\n"
                  "    always_ff @(posedge clk) r <= seen;\nendmodule\n",
        "soc.sv": "module soc (input logic clk);\n    cpu_ss u_cpu (.clk(clk));\n"
                  "    mon u_mon (.clk(clk), .seen());\nendmodule\n",
    }
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_cpu.u_core.q", "soc.u_mon.seen"))
    assert p.status == "PLANNED", reasons(p)
    assert p.report["promotions"][0]["boundaries_crossed"] == ["soc.u_cpu.u_core (out)", "soc.u_cpu (out)"]
    assert "module core (input logic clk, output logic q, output logic u_core_q);" in result(root, p, "core.sv")
    assert "    assign u_core_q = q;\nendmodule\n" in result(root, p, "core.sv")
    soc = result(root, p, "soc.sv")
    assert "    logic u_core_q;\n" in soc and ".seen(u_core_q)" in soc
    validated(root, m, p)


def test_two_promotions_through_the_same_modules_in_one_plan(tmp_path, store):
    files = dict(FILES)
    files["dft.sv"] = ("module dft (input logic clk);\n    logic scan_en;\n    logic test_se;\n"
                       "    assign scan_en = clk;\n    assign test_se = ~clk;\nendmodule\n")
    files["core.sv"] = ("module core (input logic clk, input logic scan_mode, input logic test_mode);\n"
                        "    logic q;\n    always_ff @(posedge clk) q <= scan_mode ^ test_mode;\nendmodule\n")
    files["cpu.sv"] = "module cpu_ss (input logic clk);\n    core u_core (.clk(clk), .scan_mode(), .test_mode());\nendmodule\n"
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode", promoted_name="scan_en_w"),
             conn("soc.u_dft.test_se", "soc.u_cpu.u_core.test_mode", promoted_name="test_se_w"))
    assert p.status == "PLANNED", reasons(p)
    assert "module cpu_ss (input logic clk, input logic scan_en_w, input logic test_se_w);" in result(root, p, "cpu.sv")
    assert "module dft (input logic clk, output logic scan_en_w, output logic test_se_w);" in result(root, p, "dft.sv")
    soc = result(root, p, "soc.sv")
    assert ".scan_en_w(scan_en_w), .test_se_w(test_se_w));" in soc and soc.count("logic scan_en_w;") == 1
    validated(root, m, p)


def test_custom_promoted_name_and_collisions(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode", promoted_name="dft_scan"))
    assert p.status == "PLANNED" and "dft_scan" in result(root, p, "soc.sv")
    bad = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode", promoted_name="clk"))
    assert bad.rejected and "already exists" in reasons(bad)


def test_same_scope_and_constants_fall_back_to_a_plain_connect(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "soc")
    p = plan(root, m, conn("1'b0", "soc.u_cpu.u_core.scan_mode"))
    assert p.status == "PLANNED" and "promotions" not in p.report
    assert ".scan_mode(1'b0)" in result(root, p, "cpu.sv") and p.files_affected == ["cpu.sv"]


@pytest.mark.parametrize("mod_files, src, dst, needle", [
    # output destination
    ({"core.sv": "module core (input logic clk, output logic q);\n    assign q = clk;\nendmodule\n",
      "cpu.sv": "module cpu_ss (input logic clk);\n    core u_core (.clk(clk), .q());\nendmodule\n"},
     "soc.u_dft.scan_en", "soc.u_cpu.u_core.q", "only routes a signal TO an input"),
    # unknown source
    ({}, "soc.u_dft.nope", "soc.u_cpu.u_core.scan_mode", "unknown source"),
    # unknown destination
    ({}, "soc.u_dft.scan_en", "soc.u_cpu.u_core.nope", "unknown destination port"),
    # destination is the top-level boundary
    ({}, "soc.u_dft.scan_en", "soc.clk", "design boundary"),
])
def test_refusals(tmp_path, store, mod_files, src, dst, needle):
    files = {**FILES, **mod_files}
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn(src, dst))
    assert p.rejected and needle in reasons(p), reasons(p)
    assert p.edits == [] and p.patch == ""  # atomic: nothing is generated


def test_width_mismatch_is_refused(tmp_path, store):
    files = dict(FILES)
    files["dft.sv"] = "module dft (input logic clk);\n    logic [3:0] bus;\n    assign bus = {4{clk}};\nendmodule\n"
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_dft.bus", "soc.u_cpu.u_core.scan_mode"))
    assert p.rejected and "4 bit(s) but" in reasons(p)
    ok = plan(root, m, conn("soc.u_dft.bus", "soc.u_cpu.u_core.scan_mode", bits="1"))
    assert ok.status == "PLANNED" and "assign u_dft_bus = bus[1];" in result(root, ok, "dft.sv")
    validated(root, m, ok)


def test_a_connected_destination_is_refused(tmp_path, store):
    files = dict(FILES)
    files["cpu.sv"] = "module cpu_ss (input logic clk);\n    core u_core (.clk(clk), .scan_mode(clk));\nendmodule\n"
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    assert p.rejected and "already connected" in reasons(p)


def test_a_module_instantiated_twice_on_the_route_needs_shared_tie(tmp_path, store):
    files = dict(FILES)
    files["soc.sv"] = ("module soc (input logic clk);\n    dft u_dft (.clk(clk));\n"
                       "    cpu_ss u_cpu (.clk(clk));\n    cpu_ss u_cpu2 (.clk(clk));\nendmodule\n")
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    assert p.rejected and "module 'cpu_ss'" in reasons(p) and "soc.u_cpu2" in reasons(p) and "shared_tie" in reasons(p)
    assert p.edits == []


def test_generate_and_array_instances_are_refused(tmp_path, store):
    files = dict(FILES)
    files["soc.sv"] = ("module soc (input logic clk);\n    dft u_dft (.clk(clk));\n"
                       "    for (genvar i = 0; i < 1; i++) begin : g\n        cpu_ss u_cpu (.clk(clk));\n    end\nendmodule\n")
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.g[0].u_cpu.u_core.scan_mode"))
    assert p.rejected, "must not plan through a generate scope"


def test_ordered_connections_on_the_route_are_refused(tmp_path, store):
    files = dict(FILES)
    files["soc.sv"] = "module soc (input logic clk);\n    dft u_dft (clk);\n    cpu_ss u_cpu (.clk(clk));\nendmodule\n"
    root, m = build(tmp_path, store, files, "soc")
    p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    assert p.rejected and "ordered" in reasons(p)


def test_a_read_only_module_on_the_route_rejects_the_whole_plan(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "soc")
    f = root / "dft.sv"
    os.chmod(f, stat.S_IREAD)
    try:
        if os.access(f, os.W_OK):
            pytest.skip("cannot make a file read-only here")
        p = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
        assert p.rejected and "FILE_NOT_WRITABLE" in reasons(p)
        assert p.edits == [] and p.files_affected == []  # not even the editable modules are touched
    finally:
        os.chmod(f, stat.S_IWRITE | stat.S_IREAD)


def test_promotion_plans_are_deterministic_and_recorded_in_the_plan_id(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "soc")
    a = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    b = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode"))
    assert a.plan_id == b.plan_id and a.patch == b.patch
    c = plan(root, m, conn("soc.u_dft.scan_en", "soc.u_cpu.u_core.scan_mode", promoted_name="zz"))
    assert c.plan_id != a.plan_id


def test_same_scope_strategy_still_refuses_cross_scope_sources(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "soc")
    p = plan(root, m, Connect(source="soc.u_dft.scan_en", destination="soc.u_cpu.u_core.scan_mode"))
    assert p.rejected and "PROMOTE_THROUGH_PORTS" in reasons(p)
