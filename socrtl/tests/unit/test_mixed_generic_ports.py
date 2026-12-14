"""SystemVerilog instances of VHDL entities whose port ranges follow generics, and VHDL ports that are lane arrays.

Regressions for two DXS-48-1536-MC failures:

* ``img_round_robin_index_arch1``: ``width`` has no default and two port ranges call package functions
  (``dpg_max(1, dpg_log2c(width))-1 downto 0``). No SV declaration was made for it, because the widths could not be
  computed with default generics, so the SV instance had no definition. The declaration now carries the ranges as SV
  expressions (the functions become SV constant functions) and each instance gets its own widths.
* ``rgx_usc3_itr_alu``: ports of type ``array (natural range <>) of std_logic_vector(5 downto 0)``. They were declared
  as ``logic [3:0]`` (the lane count as the bit width), so connecting unpacked slices gave BadAssignment. They are now
  unpacked arrays of packed elements: ``logic [5:0] x_lsbs [lanes-1:0]``.
"""

from __future__ import annotations

import warnings

import pytest

from socrtl.frontends.ghdl import GhdlFrontend
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
pytestmark = pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")

RR = "img_round_robin_index_arch1"


def build(root, db):
    with SnapshotStore(db) as st:
        return CompilationManager(st).compile_project(load_project(root / "project.yaml"))


def ports(m, inst):
    return {e.name: (e.direction.value if e.direction is not None else None, e.width)
            for e in m.endpoints if e.kind.value == "PORT" and e.path.startswith(inst + ".") and e.path.count(".") == inst.count(".") + 1}


def test_vhdl_entity_with_generic_port_ranges_binds_per_instance(design, tmp_path):
    root = design("mixed_generic_ports")
    m = build(root, tmp_path / "d.db").model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics if d.severity.value == "error"]
    defs = {d.id: d for d in m.definitions}
    by_path = {i.path: defs[i.definition_id] for i in m.instances}
    # the exact entity, not the trailing-underscore SV module and not an inferred black box
    for p in ("rr_top.i_img_round_robin_index_arch1_curr_req", "rr_top.i_rr_b"):
        assert (by_path[p].name, by_path[p].kind.value, by_path[p].language.value) == (RR, "VHDL_ENTITY", "vhdl")
    assert by_path["rr_top.i_any"].name == RR + "_" and by_path["rr_top.i_any"].language.value == "systemverilog"
    # two width overrides in one build: each instance has its own port widths (NUM_REQS=5 -> 3-bit index, 16 -> 4)
    assert ports(m, "rr_top.i_img_round_robin_index_arch1_curr_req") == {
        "valids": ("input", 5), "previous_index": ("input", 3), "next_index": ("output", 3)}
    assert ports(m, "rr_top.i_rr_b") == {"valids": ("input", 16), "previous_index": ("input", 4), "next_index": ("output", 4)}
    codes = {d.code for d in m.diagnostics}
    # slang sized the ports per instance too (no width conversions at the connections), GHDL elaborated the insides
    assert not codes & {"UnknownModule", "port-width-trunc", "port-width-expand", "ghdl-range", "mixed-port-width",
                        "mixed-vhdl-not-elaborated", "blackbox-not-needed"}
    kinds = {e.path: e.kind.value for e in m.endpoints}
    assert kinds["rr_top.i_rr_b.pick"] == "NET"


def test_a_reused_vhdl_stage_binds_the_same(design, tmp_path):
    root = design("mixed_generic_ports")
    db = tmp_path / "d.db"
    clean = build(root, db)
    top = root / "rtl" / "rr_top.sv"
    top.write_text(top.read_text() + "// edited: the SV side compiles again, the VHDL stage is reused\n")
    again = build(root, db)
    assert any(n.startswith("VHDL (GHDL)") and n.endswith("(reused)") for n, _ in again.timings), again.timings
    assert any(n.startswith("SystemVerilog") and not n.endswith("(reused)") for n, _ in again.timings)
    for m in (clean.model, again.model):
        assert ports(m, "rr_top.i_img_round_robin_index_arch1_curr_req") == {
            "valids": ("input", 5), "previous_index": ("input", 3), "next_index": ("output", 3)}
        assert ports(m, "rr_top.i_rr_b") == {"valids": ("input", 16), "previous_index": ("input", 4), "next_index": ("output", 4)}
        assert not any(d.code == "UnknownModule" for d in m.diagnostics)


def test_vhdl_lane_arrays_are_unpacked_on_the_sv_side(design, tmp_path):
    m = build(design("mixed_lane_arrays"), tmp_path / "d.db").model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics if d.severity.value == "error"]
    assert not any(d.code == "BadAssignment" for d in m.diagnostics)
    for a in (0, 1):
        p = ports(m, f"alu_top.g_alu[{a}].u_alu")
        assert p == {"x_lsbs": ("input", 24), "y_lsbs": ("input", 24), "z": ("output", 128)}   # 4 lanes x 6 / 32 bits
    # rgx_tag2: a named constrained lane type (lod_U4p8_x4) and two-level arrays ([2][4] of 32 bits) were 1-bit ports
    assert ports(m, "alu_top.u_mix") == {"lod": ("output", 48), "nest": ("input", 256), "grid": ("input", 256),
                                         "first": ("output", 32)}


def test_the_sv_declaration_of_the_entities():
    from pathlib import Path

    from socrtl.frontends.base import CompileRequest, SourceSpec
    from socrtl.frontends.ghdl import blackbox_stubs
    from socrtl.model.schema import Language
    from socrtl.workers.compile_worker.runner import run_frontend

    corpus = Path(__file__).resolve().parents[1] / "language_corpus"

    def stubs(name, files):
        root = corpus / name
        req = CompileRequest(root_dir=root.as_posix(), top="none", options={"mixed": True}, sources=tuple(
            SourceSpec(path=(root / f).as_posix(), language=Language.VHDL, library="work") for f in files))
        return {s["name"]: s for s in blackbox_stubs(run_frontend("ghdl", req))}

    rr = stubs("mixed_generic_ports", ["rtl/dpg_pkg.vhd", "rtl/img_round_robin_index_arch1.vhd"])[RR]
    t = rr["text"]
    assert t.startswith(f"module {RR} #(parameter width, parameter hold_previous = 1'b1) (")
    assert "input logic [(width - 1):0] valids" in t
    assert "function automatic integer vhdl_dpg_log2c_" in t and "function automatic integer vhdl_dpg_max_" in t
    assert "output logic [(vhdl_dpg_max_" in t and rr["notes"] == []
    lanes = stubs("mixed_lane_arrays", ["rtl/lane_pkg.vhd", "rtl/lane_alu.vhd", "rtl/lane_mix.vhd"])
    lane = lanes["lane_alu"]["text"]
    assert "input logic [5:0] x_lsbs [(lanes - 1):0]" in lane and "output logic [31:0] z [(lanes - 1):0]" in lane
    mix = lanes["lane_mix"]
    assert "output logic [11:0] lod [0:3]" in mix["text"] and mix["notes"] == []
    assert "input logic [31:0] nest [0:1] [0:3]" in mix["text"] and "input logic [31:0] grid [0:1] [0:3]" in mix["text"]


def test_vhdl_2008_function_generics_and_package_instances_do_not_crash_the_worker(design, tmp_path):
    """2026.12.21 died in libghdl (ADA.ASSERTIONS.ASSERTION_ERROR vhdl-nodes.adb:875) on DXS-48-1536-MC: it read a field
    that a node kind does not have (the body of a function reached through an instance, the default of a function
    generic). libghdl asserts and the worker process ends. Compiled in a worker, like the app does."""
    root = design("mixed_vhdl2008_funcs")
    with SnapshotStore(tmp_path / "d.db") as st:
        m = CompilationManager(st, isolation="subprocess").compile_project(load_project(root / "project.yaml")).model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics if d.severity.value == "error"]
    defs = {d.id: d.name for d in m.definitions}
    assert {i.path: defs[i.definition_id] for i in m.instances}["f08_top.u_reg"] == "scaled_reg"
    assert "fn_generic_box" in defs.values()
    # scale() of a package instance has no body to translate: the port falls back, says so, and the instance stays bound
    msgs = [d.message for d in m.diagnostics if d.code == "mixed-port-width"]
    assert any("'scaled_reg'" in x and "port 'd'" in x for x in msgs)


def test_a_null_vhdl_node_is_never_handed_to_libghdl():
    """2026.12.21 / .22 died on Linux with ADA.ASSERTIONS.ASSERTION_ERROR : vhdl-nodes.adb:875, the "node is not null"
    assertion of Get_Kind (on Windows pyGHDL turns it into a Python exception, so the compile went on). The walker never
    asks libghdl for the kind of a null node: it answers "Null_Iir" and leaves a note naming the caller."""
    from types import SimpleNamespace

    from socrtl.frontends.base import FrontendExport
    from socrtl.frontends.ghdl.adapter import _Walker
    from socrtl.frontends.ghdl.sv_decl import SvDeclaration, _Untranslatable

    class Nodes:
        Null_Iir = 0

        @staticmethod
        def Get_Kind(n):
            raise AssertionError("libghdl Get_Kind called on a null node")

    w = _Walker.__new__(_Walker)
    w.N, w.noted = Nodes, set()
    w.g = SimpleNamespace(utils=None)
    w.exp = FrontendExport.model_construct(diagnostics=[])
    assert w.kind(0) == "Null_Iir"
    assert [d.code for d in w.exp.diagnostics] == ["ghdl-null-node"]
    assert "test_a_null_vhdl_node_is_never_handed_to_libghdl" in w.exp.diagnostics[0].message
    with pytest.raises(_Untranslatable):
        SvDeclaration(w, 0, "x").expr(0, None)       # the SV translator refuses a missing expression without asking


def test_sv_instance_spells_vhdl_generic_and_port_names_in_another_case(design, tmp_path):
    """DXS-48-1536-MC: `rgx_twiddle_addvolume #(.ADDRESS_W(...))` against a VHDL generic `address_w` gave
    ParamHasNoValue (GHDL gives VHDL names in lower case, SV names are case-sensitive). The declaration is respelled as
    the SV instance writes the names, and the connections land on the VHDL ports."""
    m = build(design("mixed_name_case"), tmp_path / "d.db").model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics if d.severity.value == "error"]
    assert not {d.code for d in m.diagnostics} & {"ParamHasNoValue", "PortDoesNotExist", "undefined-param-override"}
    assert ports(m, "ctop.i_twiddle") == {"clk": ("input", 1), "addr": ("output", 10)}   # ADDRESS_W = 10 reached GHDL
    eps = {e.id: e.path for e in m.endpoints}
    edges = {(eps[e.source_id], eps[e.target_id]) for e in m.edges if e.kind.value == "PORT_BINDING"}
    assert {("ctop.clk", "ctop.i_twiddle.clk"), ("ctop.i_twiddle.addr", "ctop.a")} <= edges
