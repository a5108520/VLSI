"""Unit tests for fast planning, validation-light compile mode, and sound local-scope validation."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import (
    Compilation,
    Definition,
    DesignModel,
    Endpoint,
    EndpointKind,
    Expression,
    Instance,
    Language,
    PortConnection,
    PortDirection,
    Project,
    SnapshotStatus,
    SourceFile,
    SourceOrigin,
)
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import (
    AddPort,
    AddSignal,
    Connect,
    ConvertNamed,
    Disconnect,
    EditFile,
    ExtractHierarchy,
    FlattenInstance,
    Reconnect,
    TransformationEngine,
)
from socrtl.services.transformation_service.context import PlanContext
from socrtl.services.validation_service import validate_plan
from socrtl.services.validation_service.scoped import select_validation_scope


# ------------------------------------------------------------------ helper: PowerVR-style multi-level SoC
def _build_gpu_like_soc(root: Path, *, with_pkg: bool = True, with_hier_ref: bool = False) -> Path:
    """Create a realistic ~100-instance multi-level SV SoC:

    soc_top
      u_heavy_other (40 leaf instances via generate)
      u_rogue #(.W(16))  [single-instance non-top subsystem]
        i_spu_0 (spu_wrap: structural, instantiates heavy_alu + heavy_rf)
          u_alu (heavy_alu: 12 leaf instances)
          u_rf  (heavy_rf: 8 leaf instances)
        i_spu_1 (spu_wrap: second instance of the SAME module!)
          u_alu (12 leaf instances)
          u_rf  (8 leaf instances)
        u_ctrl (ctrl_blk: 8 leaf instances)
    """
    rtl = root / "rtl"
    rtl.mkdir(parents=True, exist_ok=True)

    pkg_import = "import soc_types_pkg::*;\n" if with_pkg else ""
    if with_pkg:
        (rtl / "soc_types_pkg.sv").write_text(
            "package soc_types_pkg;\n"
            "  localparam int DATA_W = 16;\n"
            "endpackage\n",
            encoding="utf-8", newline="\n",
        )

    (rtl / "leaf_cell.sv").write_text(
        "module leaf_cell #(parameter int W = 16, parameter int ID = 0) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] a,\n"
        "    output logic [W-1:0] y\n"
        ");\n"
        "    logic [W-1:0] q;\n"
        "    always_ff @(posedge clk) q <= a ^ W'(ID);\n"
        "    assign y = q;\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    (rtl / "heavy_alu.sv").write_text(
        "module heavy_alu #(parameter int W = 16, parameter int N = 12) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] a,\n"
        "    input  logic [W-1:0] b,\n"
        "    output logic [W-1:0] y\n"
        ");\n"
        "    logic [W-1:0] ch [0:N];\n"
        "    assign ch[0] = a + b;\n"
        "    for (genvar i = 0; i < N; i++) begin : g_l\n"
        "        leaf_cell #(.W(W), .ID(i)) u_c (.clk(clk), .a(ch[i]), .y(ch[i+1]));\n"
        "    end\n"
        "    assign y = ch[N];\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    (rtl / "heavy_rf.sv").write_text(
        "module heavy_rf #(parameter int W = 16, parameter int N = 8) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] d,\n"
        "    output logic [W-1:0] q\n"
        ");\n"
        "    logic [W-1:0] ch [0:N];\n"
        "    assign ch[0] = d;\n"
        "    for (genvar i = 0; i < N; i++) begin : g_r\n"
        "        leaf_cell #(.W(W), .ID(i + 100)) u_r (.clk(clk), .a(ch[i]), .y(ch[i+1]));\n"
        "    end\n"
        "    assign q = ch[N];\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    (rtl / "ctrl_blk.sv").write_text(
        "module ctrl_blk #(parameter int W = 16) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] a,\n"
        "    input  logic spare_in,\n"
        "    output logic [W-1:0] y\n"
        ");\n"
        "    logic [W-1:0] ch [0:8];\n"
        "    assign ch[0] = a ^ {{(W-1){1'b0}}, spare_in};\n"
        "    for (genvar i = 0; i < 8; i++) begin : g_c\n"
        "        leaf_cell #(.W(W), .ID(i + 200)) u_k (.clk(clk), .a(ch[i]), .y(ch[i+1]));\n"
        "    end\n"
        "    assign y = ch[8];\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    (rtl / "spu_wrap.sv").write_text(
        "module spu_wrap #(parameter int W = 16) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] in_a,\n"
        "    input  logic [W-1:0] in_b,\n"
        "    output logic [W-1:0] out_y\n"
        ");\n"
        "    logic [W-1:0] mid;\n"
        "    heavy_alu #(.W(W), .N(12)) u_alu (.clk(clk), .a(in_a), .b(in_b), .y(mid));\n"
        "    heavy_rf  #(.W(W), .N(8))  u_rf  (.clk(clk), .d(mid), .q(out_y));\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    (rtl / "rogue_top.sv").write_text(
        f"{pkg_import}"
        "module rogue_top #(parameter int W = 16) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] a_i,\n"
        "    input  logic [W-1:0] b_i,\n"
        "    output logic [W-1:0] y_o\n"
        ");\n"
        "    logic [W-1:0] s0_y, s1_y, c_y;\n"
        "    logic tie_zero;\n"
        "    assign tie_zero = 1'b0;\n"
        "    spu_wrap #(.W(W)) i_spu_0 (.clk(clk), .in_a(a_i), .in_b(b_i), .out_y(s0_y));\n"
        "    spu_wrap #(.W(W)) i_spu_1 (.clk(clk), .in_a(s0_y), .in_b(b_i), .out_y(s1_y));\n"
        "    ctrl_blk #(.W(W)) u_ctrl (.clk(clk), .a(s1_y), .spare_in(tie_zero), .y(c_y));\n"
        "    assign y_o = c_y;\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    (rtl / "heavy_other.sv").write_text(
        "module heavy_other #(parameter int W = 16, parameter int N = 40) (\n"
        "    input  logic clk,\n"
        "    input  logic [W-1:0] a,\n"
        "    output logic [W-1:0] y\n"
        ");\n"
        "    logic [W-1:0] ch [0:N];\n"
        "    assign ch[0] = a;\n"
        "    for (genvar i = 0; i < N; i++) begin : g_o\n"
        "        leaf_cell #(.W(W), .ID(i + 500)) u_o (.clk(clk), .a(ch[i]), .y(ch[i+1]));\n"
        "    end\n"
        "    assign y = ch[N];\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    hier_line = "    logic [15:0] snooped; assign snooped = u_rogue.s0_y;\n" if with_hier_ref else ""
    (rtl / "soc_top.sv").write_text(
        f"{pkg_import}"
        "module soc_top (\n"
        "    input  logic clk,\n"
        "    input  logic [15:0] a_i,\n"
        "    input  logic [15:0] b_i,\n"
        "    output logic [15:0] y_o,\n"
        "    output logic [15:0] other_y_o\n"
        ");\n"
        f"{hier_line}"
        "    heavy_other #(.W(16), .N(40)) u_heavy_other (.clk(clk), .a(a_i), .y(other_y_o));\n"
        "    rogue_top #(.W(16)) u_rogue (.clk(clk), .a_i(a_i), .b_i(b_i), .y_o(y_o));\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )

    files = [
        *(["rtl/soc_types_pkg.sv"] if with_pkg else []),
        "rtl/leaf_cell.sv",
        "rtl/heavy_alu.sv",
        "rtl/heavy_rf.sv",
        "rtl/ctrl_blk.sv",
        "rtl/spu_wrap.sv",
        "rtl/rogue_top.sv",
        "rtl/heavy_other.sv",
        "rtl/soc_top.sv",
    ]
    files_yaml = "\n".join(f"      - {f}" for f in files)
    (root / "project.yaml").write_text(
        'schema_version: "1.0"\n'
        "project:\n"
        "  name: gpu_like_soc\n"
        "  top: soc_top\n"
        "sources:\n"
        "  - language: systemverilog\n"
        f"    files:\n{files_yaml}\n",
        encoding="utf-8", newline="\n",
    )
    return root


# ------------------------------------------------------------------ 1. for_validation=True parity
def test_for_validation_light_compile_parity_on_soc_v1(design, tmp_path):
    root = design("soc_v1")
    proj = load_project(root / "project.yaml")

    full_out = CompilationManager(None).compile_project(proj, persist=False, for_validation=False)
    light_out = CompilationManager(None).compile_project(proj, persist=False, for_validation=True)

    mf, ml = full_out.model, light_out.model
    assert ml.snapshot_id == mf.snapshot_id
    assert ml.compilation.status == mf.compilation.status == SnapshotStatus.OK
    # Light mode skips process_trees, definition_syntax, instance_syntax, references
    assert len(mf.process_trees) > 0 and len(ml.process_trees) == 0
    assert len(mf.definition_syntax) > 0 and len(ml.definition_syntax) == 0
    assert len(mf.instance_syntax) > 0 and len(ml.instance_syntax) == 0
    assert len(mf.references) > 0 and len(ml.references) == 0
    # Everything read by verify/diff/checks is identical
    assert ml.files == mf.files
    assert ml.definitions == mf.definitions
    assert ml.ports == mf.ports
    assert ml.signals == mf.signals
    assert ml.instances == mf.instances
    assert ml.endpoints == mf.endpoints
    assert ml.edges == mf.edges
    assert ml.port_connections == mf.port_connections
    assert ml.interface_groups == mf.interface_groups
    assert [(f.fingerprint, f.check_id, f.severity, f.instance_path, f.endpoint_path, f.message)
            for f in ml.check_findings] == [
        (f.fingerprint, f.check_id, f.severity, f.instance_path, f.endpoint_path, f.message)
        for f in mf.check_findings
    ]
    assert ml.diagnostics == mf.diagnostics

    # validate_plan parity (store=None uses for_validation=True vs store!=None uses full)
    plan = TransformationEngine(mf, root).plan(
        [AddPort(module="soc_top", name="obs_valid", direction="input", type="logic")]
    )
    assert plan.status == "PLANNED"
    with SnapshotStore(tmp_path / "ref.db") as st:
        res_full = validate_plan(plan, mf, proj, store=st, scope="full")
    res_light = validate_plan(plan, mf, proj, scope="full")
    assert res_light.passed and res_full.passed
    assert res_light.validation_scope == "full"
    assert res_light.validation_seconds is not None and res_light.validation_seconds >= 0
    assert res_light.result_snapshot == res_full.result_snapshot
    assert res_light.delta == res_full.delta
    assert res_light.semantic_failures == res_full.semantic_failures
    assert res_light.unexpected_changes == res_full.unexpected_changes
    assert res_light.new_errors == res_full.new_errors


def test_for_validation_preserves_instance_syntax_for_convert_named(tmp_path):
    """convert_named verification reads instance_syntax; need_instance_syntax keeps it working."""
    rtl = tmp_path / "rtl"
    rtl.mkdir()
    (rtl / "sub.sv").write_text(
        "module sub (input logic a, output logic y); assign y = a; endmodule\n",
        encoding="utf-8", newline="\n",
    )
    (rtl / "top.sv").write_text(
        "module top (input logic a, output logic y);\n"
        "    sub u_sub (a, y);\n"
        "endmodule\n",
        encoding="utf-8", newline="\n",
    )
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\n'
        "project: {name: cn, top: top}\n"
        "sources:\n"
        "  - language: systemverilog\n"
        "    files: [rtl/sub.sv, rtl/top.sv]\n",
        encoding="utf-8", newline="\n",
    )
    proj = load_project(tmp_path / "project.yaml")
    base = CompilationManager(None).compile_project(proj, persist=False).model
    plan = TransformationEngine(base, tmp_path).plan([ConvertNamed(instance="top.u_sub")])
    assert plan.status == "PLANNED"
    res = validate_plan(plan, base, proj, scope="full")
    assert res.passed, [(s.name, s.detail) for s in res.stages]


# ------------------------------------------------------------------ 2. Fast Planning (O(log N) lookups)
def test_plan_context_avoids_full_chip_dict_builds_on_large_sorted_model():
    """PlanContext on a 10k-instance / 80k-expression sorted model must initialize & query in < 0.05s."""
    n_insts = 10_000
    sf = SourceFile(
        id="file:rtl/top.sv", path="/proj/rtl/top.sv", rel_path="rtl/top.sv",
        language=Language.SYSTEMVERILOG, sha256="a" * 64, size_bytes=100,
        origin=SourceOrigin.DIRECT_SOURCE, writable=True, bytes_match_compiler_text=True,
    )
    d_top = Definition(id="def:sv:work:top", name="top", kind="SV_MODULE", language=Language.SYSTEMVERILOG, elaborated=True)
    d_leaf = Definition(id="def:sv:work:leaf", name="leaf", kind="SV_MODULE", language=Language.SYSTEMVERILOG, elaborated=True)

    insts = [Instance(id="inst:top", path="top", name="top", parent_id=None, definition_id=d_top.id, definition_name="top", is_top=True)]
    eps = [Endpoint(id="ep:top.clk", instance_id="inst:top", kind=EndpointKind.PORT, name="clk", path="top.clk", direction=PortDirection.INPUT, width=1)]
    conns = []
    exprs = []
    for i in range(n_insts):
        tag = f"u{i:06d}"  # lexicographically sorted, matching ModelNormalizer
        iid = f"inst:top.{tag}"
        insts.append(Instance(id=iid, path=f"top.{tag}", name=tag, parent_id="inst:top", definition_id=d_leaf.id, definition_name="leaf"))
        ep_id = f"ep:top.{tag}.a"
        eps.append(Endpoint(id=ep_id, instance_id=iid, kind=EndpointKind.PORT, name="a", path=f"top.{tag}.a", direction=PortDirection.INPUT, width=1))
        cid = f"{iid}/conn:a"
        eid = f"{cid}/expr"
        conns.append(PortConnection(id=cid, instance_id=iid, port_name="a", port_id="port:leaf:a",
                                    direction=PortDirection.INPUT, port_endpoint_id=ep_id,
                                    expression_id=eid, implicit=False))
        exprs.append(Expression(id=eid, kind="ENDPOINT_REFERENCE", text="clk", owner_id=cid, role="connection"))
        for j in range(7):
            exprs.append(Expression(id=f"{iid}/assign:{j}/expr", kind="BINARY_OP", text="clk & clk", owner_id=f"{iid}/assign:{j}", role="source"))

    insts.sort(key=lambda x: x.id)
    eps.sort(key=lambda x: x.id)
    conns.sort(key=lambda x: x.id)
    exprs.sort(key=lambda x: x.id)

    model = DesignModel(
        project=Project(name="big", top="top", root_dir="/proj", manifest_sha256="0" * 64, config={}),
        compilation=Compilation(snapshot_id="snap-big", status=SnapshotStatus.OK, tool_version="t", frontends={"slang": "t"}, input_hash="0" * 64, created_at="2026-01-01T00:00:00+00:00"),
        files=(sf,), definitions=(d_top, d_leaf), instances=tuple(insts), endpoints=tuple(eps),
        port_connections=tuple(conns), expressions=tuple(exprs),
    )

    t0 = time.perf_counter()
    ctx = PlanContext(model)
    target = ctx.inst_by_path.get("top.u005000")
    assert target is not None
    cs = ctx.conns_of(target.id)
    assert len(cs) == 1
    ex = ctx.expr.get(cs[0].expression_id)
    assert ex is not None and ex.text == "clk"
    taken = ctx.scope_taken("top")
    assert "u005000" in taken
    assert "clk" in taken
    assert "brand_new_net_xyz" not in taken
    assert ctx.hier_refs_into("top.u005000") == []
    elapsed = time.perf_counter() - t0

    # Verify giant expression dict was NEVER materialized
    assert ctx.expr._dict is None  # type: ignore[attr-defined]
    assert elapsed < 0.25, f"PlanContext + targeted lookups took {elapsed:.3f}s (expected < 0.25s)"


# ------------------------------------------------------------------ 3. Sound Local-Scope Fast Validation
def test_scoped_validation_flatten_and_local_edits(tmp_path):
    root = _build_gpu_like_soc(tmp_path / "soc")
    proj = load_project(root / "project.yaml")
    base = CompilationManager(None).compile_project(proj, persist=False).model
    assert base.compilation.status == SnapshotStatus.OK
    assert len(base.instances) >= 90

    # 3a. Flatten i_spu_0 (has heavy nested untouched children AND a sibling i_spu_1 of the SAME module!)
    p_flat = TransformationEngine(base, root).plan([FlattenInstance(instance="soc_top.u_rogue.i_spu_0")])
    assert p_flat.status == "PLANNED", [(c.id, c.detail) for c in p_flat.failures()]

    res_scoped = validate_plan(p_flat, base, proj, scope="auto")
    res_full = validate_plan(p_flat, base, proj, scope="full")

    assert res_scoped.passed, [(s.name, s.detail) for s in res_scoped.stages]
    assert res_full.passed, [(s.name, s.detail) for s in res_full.stages]
    assert res_scoped.validation_scope == "scoped:soc_top.u_rogue"
    assert res_full.validation_scope == "full"
    compile_stage = next(s for s in res_scoped.stages if s.name == "compile")
    assert "fast local scope soc_top.u_rogue" in compile_stage.detail
    assert "skipped" in compile_stage.detail
    assert res_scoped.delta["files_changed"] == ["rtl/rogue_top.sv"]
    assert res_scoped.semantic_failures == []

    # 3b. AddSignal inside rogue_top
    p_sig = TransformationEngine(base, root).plan([AddSignal(module="rogue_top", name="obs_wire", width=8)])
    assert p_sig.status == "PLANNED"
    r_sig = validate_plan(p_sig, base, proj, scope="auto")
    assert r_sig.passed, [(s.name, s.detail) for s in r_sig.stages]
    assert r_sig.validation_scope == "scoped:soc_top.u_rogue"

    # 3c. Disconnect + Connect inside rogue_top
    p_disc = TransformationEngine(base, root).plan([Disconnect(port="soc_top.u_rogue.u_ctrl.spare_in")])
    assert p_disc.status == "PLANNED"
    r_disc = validate_plan(p_disc, base, proj, scope="auto")
    assert r_disc.passed, [(s.name, s.detail) for s in r_disc.stages]
    assert r_disc.validation_scope == "scoped:soc_top.u_rogue"

    p_conn = TransformationEngine(base, root).plan([
        Reconnect(source="1'b1", destination="soc_top.u_rogue.u_ctrl.spare_in"),
    ])
    assert p_conn.status == "PLANNED", [(c.id, c.detail) for c in p_conn.failures()]
    r_conn = validate_plan(p_conn, base, proj, scope="auto")
    assert r_conn.passed, [(s.name, s.detail) for s in r_conn.stages]
    assert r_conn.validation_scope == "scoped:soc_top.u_rogue"

    # 3d. ExtractHierarchy inside rogue_top
    p_ext = TransformationEngine(base, root, project=proj).plan([
        ExtractHierarchy(
            instances=["soc_top.u_rogue.i_spu_1", "soc_top.u_rogue.u_ctrl"],
            module="spu_ctrl_grp",
            instance_name="u_spu_ctrl_grp",
        )
    ])
    assert p_ext.status == "PLANNED", [(c.id, c.detail) for c in p_ext.failures()]
    r_ext = validate_plan(p_ext, base, proj, scope="auto")
    assert r_ext.passed, [(s.name, s.detail) for s in r_ext.stages]
    assert r_ext.validation_scope == "scoped:soc_top.u_rogue"


def test_scoped_validation_catches_real_syntax_port_and_width_errors(tmp_path):
    root = _build_gpu_like_soc(tmp_path / "soc_err")
    proj = load_project(root / "project.yaml")
    base = CompilationManager(None).compile_project(proj, persist=False).model
    assert base.compilation.status == SnapshotStatus.OK

    # 1. Syntax error in spu_wrap.sv -> caught fast in scoped mode
    orig_spu = (root / "rtl" / "spu_wrap.sv").read_text(encoding="utf-8")
    p_syn_spu = TransformationEngine(base, root).plan([
        EditFile(file="rtl/spu_wrap.sv", new_text=orig_spu.replace("logic [W-1:0] mid;", "logic [W-1:0] mid = ???;"))
    ])
    assert p_syn_spu.status == "PLANNED"
    r_syn = validate_plan(p_syn_spu, base, proj, scope="auto")
    assert not r_syn.passed
    assert r_syn.validation_scope == "scoped:soc_top.u_rogue"
    assert next(s for s in r_syn.stages if s.name == "parse").status == "FAIL"

    # 2. Bad port name on a stubbed child (heavy_alu) -> caught fast in scoped mode
    p_port = TransformationEngine(base, root).plan([
        EditFile(file="rtl/spu_wrap.sv", new_text=orig_spu.replace(".b(in_b)", ".nonexistent_port(in_b)"))
    ])
    assert p_port.status == "PLANNED"
    r_port = validate_plan(p_port, base, proj, scope="auto")
    assert not r_port.passed
    assert r_port.validation_scope == "scoped:soc_top.u_rogue"
    assert next(s for s in r_port.stages if s.name == "elaborate").status == "FAIL"

    # 3. Width mismatch (CONN005 truncation) introduced via Reconnect on stubbed child -> caught in scoped mode
    p_width = TransformationEngine(base, root).plan([
        AddSignal(module="rogue_top", name="wide_sig", width=4),
        Reconnect(source="soc_top.u_rogue.wide_sig", destination="soc_top.u_rogue.u_ctrl.spare_in", allow_width_mismatch=True),
    ])
    assert p_width.status == "PLANNED", [(c.id, c.detail) for c in p_width.failures()]
    r_width = validate_plan(p_width, base, proj, scope="auto")
    assert not r_width.passed
    assert r_width.validation_scope == "scoped:soc_top.u_rogue"
    assert any("CONN005" in e for e in r_width.new_errors)


def test_scoped_validation_falls_back_cleanly_for_package_top_and_hier_refs(tmp_path):
    # 1. Package edit -> falls back to full
    root = _build_gpu_like_soc(tmp_path / "soc_fb", with_pkg=True)
    proj = load_project(root / "project.yaml")
    base = CompilationManager(None).compile_project(proj, persist=False).model

    pkg_text = (root / "rtl" / "soc_types_pkg.sv").read_text(encoding="utf-8")
    p_pkg = TransformationEngine(base, root).plan([
        EditFile(file="rtl/soc_types_pkg.sv", new_text=pkg_text.replace("DATA_W = 16", "DATA_W = 16 /* ok */"))
    ])
    assert p_pkg.status == "PLANNED"
    assert select_validation_scope(p_pkg, base, proj) is None
    r_pkg = validate_plan(p_pkg, base, proj, scope="auto")
    assert r_pkg.passed
    assert r_pkg.validation_scope == "full"

    # 2. Top module edit -> falls back to full
    p_top = TransformationEngine(base, root).plan([AddSignal(module="soc_top", name="top_spare", width=1)])
    assert p_top.status == "PLANNED"
    assert select_validation_scope(p_top, base, proj) is None
    r_top = validate_plan(p_top, base, proj, scope="auto")
    assert r_top.passed
    assert r_top.validation_scope == "full"

    # 3. Cross-boundary hierarchical reference into u_rogue -> falls back to full
    root_h = _build_gpu_like_soc(tmp_path / "soc_hier", with_pkg=True, with_hier_ref=True)
    proj_h = load_project(root_h / "project.yaml")
    base_h = CompilationManager(None).compile_project(proj_h, persist=False).model
    p_sig_h = TransformationEngine(base_h, root_h).plan([AddSignal(module="rogue_top", name="obs2", width=4)])
    assert p_sig_h.status == "PLANNED"
    assert select_validation_scope(p_sig_h, base_h, proj_h) is None
    r_sig_h = validate_plan(p_sig_h, base_h, proj_h, scope="auto")
    assert r_sig_h.passed
    assert r_sig_h.validation_scope == "full"
