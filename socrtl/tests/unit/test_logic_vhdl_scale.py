"""Tests for VHDL process_trees, lazy logic_service indexing, SV casez/casex/inside, streaming .fecache, and CLI edit parity."""

from __future__ import annotations

import gzip
import json
import time
import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.frontends.base import CompileRequest, FrontendExport, SourceSpec
from socrtl.frontends.ghdl import GhdlFrontend
from socrtl.frontends.slang import SlangFrontend
from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel
from socrtl.model.schema.entities import (
    Compilation,
    Definition,
    Endpoint,
    Expression,
    ExpressionOperand,
    Instance,
    Project,
)
from socrtl.model.schema.enums import (
    DefinitionKind,
    EndpointKind,
    Language,
    PortDirection,
    SnapshotStatus,
)
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.compilation_service.inputs import cache_get, cache_put
from socrtl.services.logic_service.builder import _index, build_logic_graph, drivers_of, prune_index
from socrtl.services.logic_service.ir import Op
from socrtl.services.logic_service.service import clear_cache, logic_graph, region_table
from socrtl.services.project_service import load_project

from .test_logic_builder import driven, src
from .test_process_trees import compile_one

warnings.filterwarnings("ignore", category=DeprecationWarning)
runner = CliRunner()


def _run_cli(*args):
    return runner.invoke(cli, [str(a) for a in args])


def _compile_vhdl(tmp_path: Path, name: str, vhdl: str, std: str = "08"):
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{name}.vhd").write_text(vhdl, encoding="utf-8")
    (root / "project.yaml").write_text(
        f"schema_version: '1.0'\n"
        f"project: {{name: {name}, top: {name}}}\n"
        f"compiler:\n  ghdl:\n    std: '{std}'\n"
        f"sources:\n  - language: vhdl\n    files: [{name}.vhd]\n",
        encoding="utf-8",
    )
    st = SnapshotStore(tmp_path / f"{name}.db")
    m = CompilationManager(st).compile_project(load_project(root / "project.yaml")).model
    assert m.compilation.status.value == "ok", [(d.severity, d.message) for d in m.diagnostics]
    return st, m


# ------------------------------------------------------------------ 1. VHDL process_trees & logic graph
VHDL_RTL = """\
library ieee;
use ieee.std_logic_1164.all;

entity vlogic is
  port (
    clk   : in  std_logic;
    rst_n : in  std_logic;
    rst   : in  std_logic;
    en    : in  std_logic;
    sel   : in  std_logic_vector(1 downto 0);
    a     : in  std_logic_vector(7 downto 0);
    b     : in  std_logic_vector(7 downto 0);
    q_en  : out std_logic_vector(7 downto 0);
    q_ev  : out std_logic_vector(7 downto 0);
    y_if  : out std_logic_vector(7 downto 0);
    y_cas : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of vlogic is
begin
  -- Clocked DFF with async active-low reset + enable + operator expression
  p_reg_en: process(clk, rst_n)
  begin
    if rst_n = '0' then
      q_en <= (others => '0');
    elsif rising_edge(clk) then
      if en = '1' then
        q_en <= a and b;
      end if;
    end if;
  end process;

  -- Clocked DFF with async active-high reset + clk'event and clk = '1'
  p_reg_ev: process(clk, rst)
  begin
    if rst = '1' then
      q_ev <= (others => '0');
    elsif clk'event and clk = '1' then
      q_ev <= a or b;
    end if;
  end process;

  -- Combinational if / elsif / else
  p_comb_if: process(sel, a, b)
  begin
    if sel = "00" then
      y_if <= a;
    elsif sel = "01" then
      y_if <= b;
    else
      y_if <= a xor b;
    end if;
  end process;

  -- Combinational case with multi-choice branch and others
  p_comb_case: process(all)
  begin
    case sel is
      when "00"        => y_cas <= a;
      when "01" | "10" => y_cas <= b;
      when others      => y_cas <= (others => '0');
    end case;
  end process;
end architecture;
"""

VHDL_OPAQUE = """\
library ieee;
use ieee.std_logic_1164.all;

entity vopaque is
  port (
    a : in  std_logic_vector(7 downto 0);
    y_loop : out std_logic_vector(7 downto 0);
    y_var  : out std_logic_vector(7 downto 0)
  );
end entity;

architecture rtl of vopaque is
begin
  p_loop: process(a)
  begin
    for i in 0 to 7 loop
      y_loop(i) <= a(7 - i);
    end loop;
  end process;

  p_var: process(a)
    variable tmp : std_logic_vector(7 downto 0);
  begin
    tmp := not a;
    y_var <= tmp;
  end process;
end architecture;
"""


@pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")
def test_vhdl_clocked_and_combinational_processes_build_real_logic_nodes(tmp_path):
    st, m = _compile_vhdl(tmp_path, "vlogic", VHDL_RTL)
    try:
        assert len(m.process_trees) == 4
        g = build_logic_graph(m, "vlogic")
        assert not g.partial and not g.notes
        ops = {n.op for n in g.nodes}
        assert Op.PROCESS not in ops, [n for n in g.nodes if n.op == Op.PROCESS]
        assert Op.UNKNOWN not in ops, [n for n in g.nodes if n.op == Op.UNKNOWN]

        # 1) Clocked DFF with async active-low reset + enable + AND data cone
        _, (dff_en,) = driven(g, "q_en")
        assert dff_en.op == Op.DFF and dff_en.language == "VHDL" and dff_en.width == 8
        assert dff_en.params == {
            "edge": "posedge", "rst_kind": "async", "rst_active": "low", "rst_value": "8'b00000000"
        }
        assert src(g, dff_en, "clk").label == "clk"
        assert src(g, dff_en, "rst").label == "rst_n"
        en_node = src(g, dff_en, "en")
        assert en_node.op == Op.EQ and src(g, en_node, "a").label == "en"
        d_and = src(g, dff_en, "d")
        assert d_and.op == Op.AND and {src(g, d_and, "a").label, src(g, d_and, "b").label} == {"a", "b"}

        # 2) Clocked DFF with async active-high reset + clk'event and clk = '1'
        _, (dff_ev,) = driven(g, "q_ev")
        assert dff_ev.op == Op.DFF
        assert dff_ev.params == {
            "edge": "posedge", "rst_kind": "async", "rst_active": "high", "rst_value": "8'b00000000"
        }
        assert src(g, dff_ev, "clk").label == "clk"
        assert src(g, dff_ev, "rst").label == "rst"
        assert src(g, dff_ev, "d").op == Op.OR

        # 3) Combinational if/elsif/else -> nested MUX with EQ selectors and XOR leaf
        _, (mux_if,) = driven(g, "y_if")
        assert mux_if.op == Op.MUX
        assert src(g, mux_if, "sel").op == Op.EQ
        assert src(g, mux_if, "true").label == "a"
        mux_elsif = src(g, mux_if, "false")
        assert mux_elsif.op == Op.MUX and src(g, mux_elsif, "true").label == "b"
        assert src(g, mux_elsif, "false").op == Op.XOR

        # 4) Combinational case with multi-choice "01" | "10" and others -> MUX + CEQ + LOR
        _, (mux_cas,) = driven(g, "y_cas")
        assert mux_cas.op == Op.MUX
        assert src(g, mux_cas, "sel").op == Op.CEQ
        assert src(g, mux_cas, "true").label == "a"
        mux_cas2 = src(g, mux_cas, "false")
        assert mux_cas2.op == Op.MUX
        sel_or = src(g, mux_cas2, "sel")
        assert sel_or.op == Op.LOR and len(sel_or.pins) == 2
        assert src(g, mux_cas2, "true").label == "b"
        assert src(g, mux_cas2, "false").op == Op.CONST

        # Provenance: region_table resolves VHDL source file for operators
        regs = region_table(m, g)
        assert any(r["file"].endswith("vlogic.vhd") for r in regs.values())
    finally:
        st.close()


@pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")
def test_vhdl_unsupported_loop_and_variable_fall_back_to_opaque_process(tmp_path):
    st, m = _compile_vhdl(tmp_path, "vopaque", VHDL_OPAQUE)
    try:
        g = build_logic_graph(m, "vopaque")
        _, (p_loop,) = driven(g, "y_loop")
        assert p_loop.op == Op.PROCESS and "loop" in (p_loop.reason or "").lower()
        assert any(src(g, p_loop, p.name).label == "a" for p in p_loop.pins)

        _, (p_var,) = driven(g, "y_var")
        assert p_var.op == Op.PROCESS and "variable" in (p_var.reason or "").lower()
        assert any(src(g, p_var, p.name).label == "a" for p in p_var.pins)
    finally:
        st.close()


# ------------------------------------------------------------------ 2. Lazy per-instance indexing
def _synthetic_multi_instance_model(n_insts: int = 300, *, reverse_sort: bool = False) -> DesignModel:
    """Synthetic multi-instance DesignModel with expressions/operands on every instance."""
    defs = (
        Definition(id="def:sv:work:leaf", name="leaf", kind=DefinitionKind.SV_MODULE,
                   language=Language.SYSTEMVERILOG, elaborated=True),
    )
    insts = []
    eps = []
    exprs = []
    ops = []
    for i in range(n_insts):
        path = f"top.u_{i:04d}"
        iid = f"inst:{path}"
        insts.append(Instance(
            id=iid, path=path, name=f"u_{i:04d}", parent_id=None,
            definition_id="def:sv:work:leaf", definition_name="leaf",
        ))
        ep_a = f"ep:{path}.a"
        ep_b = f"ep:{path}.b"
        ep_y = f"ep:{path}.y"
        eps.extend([
            Endpoint(id=ep_a, instance_id=iid, kind=EndpointKind.PORT, name="a", path=f"{path}.a",
                     direction=PortDirection.INPUT, width=8),
            Endpoint(id=ep_b, instance_id=iid, kind=EndpointKind.PORT, name="b", path=f"{path}.b",
                     direction=PortDirection.INPUT, width=8),
            Endpoint(id=ep_y, instance_id=iid, kind=EndpointKind.PORT, name="y", path=f"{path}.y",
                     direction=PortDirection.OUTPUT, width=8),
        ])
        for k in range(5):
            owner = f"{iid}/assign:{k}"
            src_id = f"{owner}/expr/src"
            tgt_id = f"{owner}/expr/tgt"
            c0, c1 = f"{src_id}/0", f"{src_id}/1"
            exprs.extend([
                Expression(id=src_id, kind="BINARY_OPERATOR", op="BinaryAnd", width=8,
                           owner_id=owner, role="source", text="a & b", dependencies=(ep_a, ep_b)),
                Expression(id=c0, kind="ENDPOINT_REFERENCE", endpoint_id=ep_a, width=8, owner_id=owner, text="a"),
                Expression(id=c1, kind="ENDPOINT_REFERENCE", endpoint_id=ep_b, width=8, owner_id=owner, text="b"),
                Expression(id=tgt_id, kind="ENDPOINT_REFERENCE", endpoint_id=ep_y, width=8,
                           owner_id=owner, role="target", text="y", dependencies=(ep_y,)),
            ])
            ops.extend([
                ExpressionOperand(id=f"{src_id}/op:0", expression_id=src_id, ordinal=0, operand_id=c0),
                ExpressionOperand(id=f"{src_id}/op:1", expression_id=src_id, ordinal=1, operand_id=c1),
            ])
    key = (lambda x: x.id)
    insts.sort(key=key, reverse=reverse_sort)
    eps.sort(key=key, reverse=reverse_sort)
    exprs.sort(key=key, reverse=reverse_sort)
    ops.sort(key=key, reverse=reverse_sort)
    return DesignModel(
        project=Project(name="synth", top="top", root_dir="/tmp", manifest_sha256="0" * 64, config={}),
        compilation=Compilation(snapshot_id=f"snap-synth-{n_insts}-{int(reverse_sort)}",
                                status=SnapshotStatus.OK, tool_version="0", frontends={"slang": "test"},
                                input_hash="0" * 64, created_at="2026-01-01T00:00:00+00:00"),
        definitions=defs,
        instances=tuple(insts),
        endpoints=tuple(eps),
        expressions=tuple(exprs),
        expression_operands=tuple(ops),
    )


def test_lazy_per_instance_indexing_only_touches_requested_instance_and_is_fast():
    prune_index(set())
    clear_cache()
    m = _synthetic_multi_instance_model(600)

    t0 = time.perf_counter()
    g = build_logic_graph(m, "top.u_0300")
    elapsed_ms = (time.perf_counter() - t0) * 1000

    ix = _index(m)
    assert list(ix._scopes) == ["inst:top.u_0300"]
    assert ix._proc_edge_details is None                  # combinational-only: edges never scanned
    assert len(ix._ep_cache) == 3                         # only the 3 endpoints of u_0300
    assert len([n for n in g.nodes if n.op == Op.AND]) == 5
    assert len(drivers_of(m, "top.u_0300")) == 5
    assert elapsed_ms < 250.0, f"lazy single-instance build too slow: {elapsed_ms:.1f} ms"

    # Second instance adds only its own scope lazily
    g2 = build_logic_graph(m, "top.u_0042")
    assert set(ix._scopes) == {"inst:top.u_0300", "inst:top.u_0042"}
    assert len([n for n in g2.nodes if n.op == Op.AND]) == 5

    # Unsorted synthetic model still falls back cleanly and produces identical results
    m_unsorted = _synthetic_multi_instance_model(20, reverse_sort=True)
    g_u = build_logic_graph(m_unsorted, "top.u_0007")
    assert len([n for n in g_u.nodes if n.op == Op.AND]) == 5

    # Prune drops evicted snapshot indexes
    prune_index(set())
    _, info = logic_graph(m, "top.u_0300")
    assert info["cached"] is False
    clear_cache()


# ------------------------------------------------------------------ 3. SV casez / casex / case inside / eq-reset
SV_CASE_CONSTRUCTS = """\
module sv_cases(
  input  logic       clk, rst_n,
  input  logic [3:0] sel,
  input  logic [7:0] a, b, c,
  output logic [7:0] y_casez, y_casex, y_inside, y_range, q_casez
);
  always_comb begin
    y_casez = 8'h00;
    casez (sel)
      4'b1???: y_casez = a;
      4'b01??: y_casez = b;
      default: y_casez = c;
    endcase
  end

  always_comb begin
    y_casex = 8'h00;
    casex (sel)
      4'b1xxx: y_casex = a;
      4'b01xx: y_casex = b;
      default: y_casex = c;
    endcase
  end

  always_comb begin
    y_inside = 8'h00;
    case (sel) inside
      4'b1???: y_inside = a;
      4'd0:    y_inside = b;
      default: y_inside = c;
    endcase
  end

  always_comb begin
    y_range = 8'h00;
    case (sel) inside
      [4'd1:4'd3]: y_range = a;
      default:     y_range = c;
    endcase
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (rst_n == 1'b0) begin
      q_casez <= 8'h00;
    end else begin
      casez (sel)
        4'b1???: q_casez <= a;
        default: q_casez <= b;
      endcase
    end
  end
endmodule
"""


def test_sv_casez_casex_inside_and_equality_async_reset(tmp_path):
    st, m = compile_one(tmp_path, "sv_cases", SV_CASE_CONSTRUCTS)
    try:
        g = build_logic_graph(m, "sv_cases")

        for out_name, ck in (("y_casez", "casez"), ("y_casex", "casex"), ("y_inside", "inside")):
            _, (mux,) = driven(g, out_name)
            assert mux.op == Op.MUX, (out_name, mux)
            cmp_ = src(g, mux, "sel")
            assert cmp_.op == Op.WEQ and cmp_.params.get("case_kind") == ck
            assert src(g, mux, "true").label == "a"
            nxt = src(g, mux, "false")
            assert nxt.op == Op.MUX and src(g, nxt, "sel").op == Op.WEQ
            assert src(g, nxt, "true").label == "b" and src(g, nxt, "false").label == "c"

        # case inside with [lo:hi] value range stays an explicit PROCESS node
        _, (rng,) = driven(g, "y_range")
        assert rng.op == Op.PROCESS and "range" in (rng.reason or "").lower()

        # Clocked block with `if (rst_n == 1'b0)` + `casez` produces DFF + WEQ MUX
        _, (dff,) = driven(g, "q_casez")
        assert dff.op == Op.DFF
        assert dff.params == {"edge": "posedge", "rst_kind": "async", "rst_active": "low", "rst_value": "8'd0"}
        d_mux = src(g, dff, "d")
        assert d_mux.op == Op.MUX and src(g, d_mux, "sel").op == Op.WEQ
    finally:
        st.close()


# ------------------------------------------------------------------ 4. Streaming .fecache gzip round-trip
def test_streaming_fecache_roundtrip_and_invalidation(tmp_path):
    src_dir = tmp_path / "rtl"
    src_dir.mkdir()
    sv = src_dir / "top.sv"
    sv.write_text("module top(input logic a, output logic y); assign y = ~a; endmodule\n", encoding="utf-8")

    fe = SlangFrontend()
    req = CompileRequest(root_dir=str(tmp_path), top="top",
                         sources=[SourceSpec(path=str(sv), language=Language.SYSTEMVERILOG)])
    started_ns = time.time_ns() + 1_000_000_000  # strictly after file mtime so stat fast-path is recorded
    exp = fe.export_model(fe.elaborate(fe.compile(req)))
    assert exp.succeeded

    cache_dir = tmp_path / "fecache"
    cache_put(cache_dir, "k_stream", exp, (str(src_dir),), started_ns)
    gz_path = cache_dir / "k_stream.json.gz"
    assert gz_path.is_file()
    assert not (cache_dir / "k_stream.tmp").exists()

    # Valid gzip JSON with exact expected top-level keys
    with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
        raw = json.load(fh)
    assert set(raw) == {"files", "dirs", "export"}

    got = cache_get(cache_dir, "k_stream")
    assert got is not None
    assert FrontendExport.model_validate(got) == exp

    # Editing the source invalidates the cache entry
    sv.write_text("module top(input logic a, output logic y); assign y = a; endmodule\n", encoding="utf-8")
    assert cache_get(cache_dir, "k_stream") is None


# ------------------------------------------------------------------ 5. CLI edit parity commands
def _make_edit_project(tmp_path: Path):
    root = tmp_path / "proj"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "sub.sv").write_text(
        "module sub #(parameter int W = 8) (\n"
        "  input  logic [W-1:0] d,\n"
        "  output logic [W-1:0] q\n"
        ");\n"
        "  assign q = d;\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (root / "rtl" / "top.sv").write_text(
        "module top (\n"
        "  input  logic [7:0] a,\n"
        "  output logic [7:0] y\n"
        ");\n"
        "  sub #(.W(8)) u_sub (\n"
        "    .d(a),\n"
        "    .q(y)\n"
        "  );\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (root / "project.yaml").write_text(
        "schema_version: '1.0'\n"
        "project: {name: demo, top: top}\n"
        "sources:\n"
        "  - language: systemverilog\n"
        "    files:\n"
        "      - rtl/sub.sv\n"
        "      - rtl/top.sv\n",
        encoding="utf-8",
    )
    # Use the real timer IP catalog fixture (clk and rst_n have no tie defaults -> test --leave-open)
    cat = Path(__file__).parents[1] / "ip_catalog" / "timer"
    db = tmp_path / "demo.db"
    r = _run_cli("compile", root / "project.yaml", "--db", db)
    assert r.exit_code == 0, r.output
    return root, db, cat


def test_cli_edit_create_module_clone_set_top_wrap_top_and_add_ip_leave_open(tmp_path):
    root, db, cat = _make_edit_project(tmp_path)
    pf = root / "project.yaml"

    # 1) create-module (with ports, body, and instantiation in top)
    r_cm = _run_cli(
        "edit", "create-module",
        "--module", "inv8",
        "--port", "x:input:8",
        "--port", "z:output:8",
        "--body", "assign z = ~x;",
        "--parent", "top",
        "--name", "u_inv",
        "--db", db, "--project", pf, "--out", tmp_path / "chg_cm", "--json",
    )
    assert r_cm.exit_code == 0, r_cm.output
    cm_plan = json.loads(r_cm.stdout)
    assert cm_plan["status"] == "VALIDATED"
    assert "rtl/inv8.sv" in cm_plan["files_affected"]

    # 2) clone-instance (inheriting parameters and inputs)
    r_cl = _run_cli(
        "edit", "clone-instance",
        "--instance", "top.u_sub",
        "--name", "u_sub2",
        "--inherit-inputs",
        "--db", db, "--project", pf, "--out", tmp_path / "chg_cl", "--json",
    )
    assert r_cl.exit_code == 0, r_cl.output
    cl_plan = json.loads(r_cl.stdout)
    assert cl_plan["status"] == "VALIDATED"
    assert cl_plan["report"]["instances_cloned"][0]["instance"] == "top.u_sub2"

    # 3) wrap-top
    r_wt = _run_cli(
        "edit", "wrap-top",
        "--module", "chip_wrap",
        "--name", "u_dut",
        "--db", db, "--project", pf, "--out", tmp_path / "chg_wt", "--json",
    )
    assert r_wt.exit_code == 0, r_wt.output
    wt_plan = json.loads(r_wt.stdout)
    assert wt_plan["status"] == "VALIDATED"
    assert "rtl/chip_wrap.sv" in wt_plan["files_affected"]

    # 4) set-top
    r_st = _run_cli(
        "edit", "set-top",
        "--top", "sub",
        "--db", db, "--project", pf, "--out", tmp_path / "chg_st", "--json",
    )
    assert r_st.exit_code == 0, r_st.output
    st_plan = json.loads(r_st.stdout)
    assert st_plan["status"] == "VALIDATED"

    # 5) add-ip: refused without --leave-open when required inputs are omitted, VALIDATED with --leave-open
    r_refused = _run_cli(
        "edit", "add-ip",
        "--ip", "timer",
        "--parent", "top",
        "--name", "u_timer",
        "--catalog", cat,
        "--db", db, "--project", pf, "--out", tmp_path / "chg_ip_no", "--json",
    )
    assert r_refused.exit_code == 2, r_refused.output

    r_open = _run_cli(
        "edit", "add-ip",
        "--ip", "timer",
        "--parent", "top",
        "--name", "u_timer",
        "--leave-open",
        "--catalog", cat,
        "--db", db, "--project", pf, "--out", tmp_path / "chg_ip_open", "--json",
    )
    assert r_open.exit_code == 0, r_open.output
    ip_plan = json.loads(r_open.stdout)
    assert ip_plan["status"] == "VALIDATED"
