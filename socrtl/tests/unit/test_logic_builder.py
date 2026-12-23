"""Operator-level logic graph (logic_service): built from the stored expressions / process trees of a real compile."""

from __future__ import annotations

import warnings

import pytest

from socrtl.services.logic_service.builder import build_logic_graph, drivers_of
from socrtl.services.logic_service.ir import Op

from .test_process_trees import GLUE, compile_one

warnings.filterwarnings("ignore", category=DeprecationWarning)

OPS = """\
module ops(input logic signed [7:0] a, b, input logic [7:0] u, v, input logic c, d, input logic [3:0] n,
           output logic [7:0] o_and, o_xnor, o_add, o_shl, o_ashr,
           output logic o_eq, o_ne, o_lt, o_slt, o_land, o_lor, o_lnot, o_ror, o_rnand, o_rxor,
           output logic [15:0] o_cat, o_rep, output logic [3:0] o_part, output logic o_bit, output logic o_dyn);
  assign o_and = u & v;   assign o_xnor = u ~^ v;  assign o_add = u + v;  assign o_shl = u << n;  assign o_ashr = a >>> n;
  assign o_eq = u == v;   assign o_ne = u != v;    assign o_lt = u < v;    assign o_slt = a < b;
  assign o_land = c && d; assign o_lor = c || d;   assign o_lnot = !c;
  assign o_ror = |u;      assign o_rnand = ~&u;    assign o_rxor = ^u;
  assign o_cat = {u, v};  assign o_rep = {2{u}};   assign o_part = u[5:2];    assign o_bit = u[3];
  assign o_dyn = u[n[2:0]];
endmodule
"""

REGS = """\
module regs(input logic clk, rst, en, input logic [7:0] d, output logic [7:0] q_en, q_sync, q_blk, q_comb);
  always_ff @(posedge clk) if (en) q_en <= d;
  always_ff @(posedge clk) begin
    if (rst) q_sync <= 8'h0;
    else if (en) q_sync <= d;
  end
  always_ff @(posedge clk) begin
    q_blk = d;
  end
  always_comb begin
    q_comb = 8'h0;
    if (en) q_comb = d;
  end
endmodule
"""

SHARED = """\
module sh(input logic [7:0] a, b, output logic [7:0] x, y, output logic z);
  assign x = a & b;
  assign y = a & b;       // looks the same, is a different expression: it must stay a second node
  assign z = |x;
endmodule
"""

MANY = "module many(input logic [7:0] a, b, output logic [7:0] " + ", ".join(f"o{i}" for i in range(8)) + ");\n" + \
       "".join(f"  assign o{i} = a & b;\n" for i in range(8)) + "endmodule\n"


@pytest.fixture
def glue(tmp_path):
    st, m = compile_one(tmp_path, "glue", GLUE)
    yield m
    st.close()


def graph_of(tmp_path, name, text, **kw):
    st, m = compile_one(tmp_path, name, text)
    try:
        return m, build_logic_graph(m, name, **kw)
    finally:
        st.close()


def src(g, node, pin):
    by = g.by_id()
    return by[next(p.src for p in node.pins if p.name == pin)]


def driven(g, label):
    by = g.by_id()
    n = next(x for x in g.nodes if x.op == Op.SIGNAL and x.label == label)
    return n, [by[p.src] for p in n.pins if p.name.startswith("d") and p.src]


def test_the_example_is_two_independent_paths_with_the_right_pins(glue):
    g = build_logic_graph(glue, "glue")
    assert not g.partial and not g.notes
    done, (dff,) = driven(g, "done_o")
    assert dff.op == Op.DFF
    assert dff.params == {"edge": "posedge", "rst_kind": "async", "rst_active": "low", "rst_value": "1'b0"}
    assert (src(g, dff, "clk").label, src(g, dff, "rst").label) == ("clk", "rst_n") and not any(p.name == "en" for p in dff.pins)
    eq = src(g, dff, "d")
    assert eq.op == Op.EQ and src(g, eq, "a").label == "selected_data" and src(g, eq, "b").label == "8'hA5"
    _, (mux,) = driven(g, "selected_data")
    assert mux.op == Op.MUX and mux.width == 8
    assert src(g, mux, "sel").label == "en_i"                                   # select
    assert src(g, mux, "true").op == Op.AND and src(g, mux, "false").label == "8'h00"
    and_ = src(g, mux, "true")
    assert {src(g, and_, "a").label, src(g, and_, "b").label} == {"data_i", "mask_i"}
    _, (red,) = driven(g, "hdr_nonzero")                                       # path 2 is there without any trace
    assert red.op == Op.ROR and src(g, red, "a").label == "hdr_i" and src(g, red, "a").width == 16


def test_operators_are_mapped_by_name_with_their_widths(tmp_path):
    _, g = graph_of(tmp_path, "ops", OPS)
    expect = {"o_and": Op.AND, "o_xnor": Op.XNOR, "o_add": Op.ADD, "o_shl": Op.SHL, "o_ashr": Op.ASHR, "o_eq": Op.EQ,
              "o_ne": Op.NE, "o_lt": Op.LT, "o_slt": Op.LT, "o_land": Op.LAND, "o_lor": Op.LOR, "o_lnot": Op.LNOT,
              "o_ror": Op.ROR, "o_rnand": Op.RNAND, "o_rxor": Op.RXOR, "o_cat": Op.CONCAT, "o_rep": Op.REPLICATE,
              "o_part": Op.PART_SELECT, "o_bit": Op.BIT_SELECT}
    for name, op in expect.items():
        _, (n,) = driven(g, name)
        assert n.op == op, (name, n.op)
    assert driven(g, "o_and")[1][0].width == 8 and driven(g, "o_eq")[1][0].width == 1
    assert driven(g, "o_cat")[1][0].width == 16 and driven(g, "o_part")[1][0].params == {"index_lo": "2", "sel_width": "4"}
    assert driven(g, "o_rep")[1][0].params == {"count": "2"}


def test_logical_and_bitwise_and_reductions_are_not_confused(tmp_path):
    _, g = graph_of(tmp_path, "ops", OPS)
    assert driven(g, "o_land")[1][0].op == Op.LAND != driven(g, "o_and")[1][0].op
    red = driven(g, "o_ror")[1][0]
    assert red.op == Op.ROR and len(red.pins) == 1 and red.width == 1          # one operand: a reduction, not a binary OR


def test_signed_comparison_is_told_from_unsigned(tmp_path):
    _, g = graph_of(tmp_path, "ops", OPS)
    assert driven(g, "o_slt")[1][0].signed is True and driven(g, "o_lt")[1][0].signed is False


def test_a_dynamic_select_is_explicit_and_never_drawn_as_a_normal_select(tmp_path):
    _, g = graph_of(tmp_path, "ops", OPS)
    n = driven(g, "o_dyn")[1][0]
    assert n.op == Op.DYN_SELECT and n.reason is None                       # not guessed, not opaque: the index is a real input now
    by = {x.id: x for x in g.nodes}
    pins = {p.name: by[p.src] for p in n.pins}
    assert set(pins) == {"a", "idx"} and pins["a"].label == "u" and pins["idx"].op == Op.PART_SELECT and pins["idx"].pins[0].src and by[pins["idx"].pins[0].src].label == "n"


def test_every_operator_keeps_its_rtl_provenance(tmp_path):
    m, g = graph_of(tmp_path, "ops", OPS)
    ex = {x.id for x in m.expressions}
    for n in g.nodes:
        if n.op in (Op.SIGNAL,):
            assert n.endpoint_id
        elif n.op == Op.DFF or n.op == Op.PROCESS:
            continue
        else:
            assert n.expression_ids and set(n.expression_ids) <= ex, n
            assert n.expr_text, n


def test_similar_expressions_are_not_merged_but_a_shared_net_is(tmp_path):
    _, g = graph_of(tmp_path, "sh", SHARED)
    ands = [n for n in g.nodes if n.op == Op.AND]
    assert len(ands) == 2                                                       # `a & b` twice = two expressions
    _, (ror,) = driven(g, "z")
    assert src(g, ror, "a").label == "x"                                        # |x reads the net x, the signal node is shared
    assert len([n for n in g.nodes if n.op == Op.SIGNAL and n.label == "x"]) == 1


def test_enable_and_synchronous_reset_registers(tmp_path):
    _, g = graph_of(tmp_path, "regs", REGS)
    _, (en,) = driven(g, "q_en")
    assert en.op == Op.DFF and src(g, en, "en").label == "en" and src(g, en, "d").label == "d"
    assert not any(p.name == "rst" for p in en.pins)                            # no reset: none invented
    _, (sy,) = driven(g, "q_sync")
    assert sy.op == Op.DFF and not any(p.name in ("rst", "en") for p in sy.pins)
    top = src(g, sy, "d")                                                       # sync reset = the MUX in front of the flop
    assert top.op == Op.MUX and src(g, top, "sel").label == "rst" and src(g, top, "true").label == "8'h0"
    hold = src(g, top, "false")
    assert hold.op == Op.MUX and src(g, hold, "sel").label == "en" and src(g, hold, "false").label == "q_sync"   # holds: feeds back


def test_what_is_not_a_plain_register_stays_one_explicit_process(tmp_path):
    _, g = graph_of(tmp_path, "regs", REGS)
    _, (blk,) = driven(g, "q_blk")
    assert blk.op == Op.PROCESS and "blocking" in blk.reason
    assert src(g, blk, "in0").label == "d"                                      # its inputs stay connected
    _, (comb,) = driven(g, "q_comb")                                            # always_comb with a default: plain logic now
    assert comb.op == Op.MUX and src(g, comb, "sel").label == "en" and src(g, comb, "true").label == "d"
    assert src(g, comb, "false").label == "8'h0"


COMB = """\
module comb(input logic [1:0] sel, input logic [7:0] a, b, output logic [7:0] y, z, w, lat);
  always_comb begin
    y = 8'h0;
    case (sel)
      2'd0: y = a;
      2'd1, 2'd2: y = b;
      default: y = 8'hFF;
    endcase
  end
  always_comb begin
    z = a;
    z = z + b;
  end
  always_comb begin
    w = a;
    w += b;
  end
  always_comb begin
    if (sel[0]) lat = a;
  end
endmodule
"""


def test_always_comb_case_is_decomposed_first_match_wins(tmp_path):
    _, g = graph_of(tmp_path, "comb", COMB)
    _, (top,) = driven(g, "y")
    assert top.op == Op.MUX and src(g, top, "sel").op == Op.CEQ and src(g, top, "true").label == "a"
    nxt = src(g, top, "false")                                                  # item 0 is tested first
    assert nxt.op == Op.MUX and src(g, nxt, "sel").op == Op.LOR and src(g, nxt, "true").label == "b"
    assert len([p for p in src(g, nxt, "sel").pins]) == 2                       # 2'd1, 2'd2 : two labels, one item
    assert src(g, nxt, "false").label == "8'hFF"


def test_always_comb_that_cannot_be_decomposed_exactly_stays_one_process(tmp_path):
    _, g = graph_of(tmp_path, "comb", COMB)
    for name, why in (("z", "also assigns"), ("w", "compound"), ("lat", "latch")):
        _, (n,) = driven(g, name)
        assert n.op == Op.PROCESS and why in n.reason, (name, n.op, n.reason)


def test_the_limit_makes_a_deterministic_boundary_and_expanding_completes_the_graph(tmp_path):
    st, m = compile_one(tmp_path, "many", MANY)
    try:
        full = build_logic_graph(m, "many", max_ops=1000)
        first = build_logic_graph(m, "many", max_ops=3)
        assert not full.partial and first.partial and first.boundaries
        assert any(n.op == Op.EXPAND for n in first.nodes) and "limit" in first.boundaries[0].reason
        assert len([n for n in first.nodes if n.op == Op.AND]) == 3
        shown, graphs, pending = [], [first], first.boundaries[0].pending
        while pending:
            shown = [d for d in drivers_of(m, "many") if d not in pending]
            nxt = build_logic_graph(m, "many", max_ops=3, only=pending)
            graphs.append(nxt)
            pending = nxt.boundaries[0].pending if nxt.boundaries else ()
        ids = {n.id for g in graphs for n in g.nodes if n.op != Op.EXPAND}
        assert ids == {n.id for n in full.nodes}                                # nothing omitted, ids stable across requests
        assert build_logic_graph(m, "many", max_ops=3) == first                 # deterministic
    finally:
        st.close()


def test_unknown_instance_is_a_keyerror(glue):
    with pytest.raises(KeyError):
        build_logic_graph(glue, "nope")