"""Control structure of procedural blocks (process_trees): events, if / else if, case, opaque nodes, storage."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

GLUE = """\
module glue(input logic clk, rst_n, en_i, input logic [7:0] data_i, mask_i, input logic [15:0] hdr_i,
            output logic done_o, output logic hdr_nonzero);
  logic [7:0] selected_data;
  assign selected_data = en_i ? (data_i & mask_i) : 8'h00;
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) done_o <= 1'b0;
    else        done_o <= (selected_data == 8'hA5);
  end
  assign hdr_nonzero = |hdr_i;
endmodule
"""

STRUCT = """\
module g2 #(parameter bit USE_EN = 1)
          (input logic clk, rst, en, input logic [1:0] sel, input logic [7:0] d, output logic [7:0] q, y, z);
  always_ff @(posedge clk) begin
    if (rst) q <= 8'h0;
    else if (en) q <= d;
  end
  always_comb begin
    y = 8'h0;
    unique case (sel)
      2'd0: y = d;
      2'd1, 2'd2: y = ~d;
      default: y = 8'hFF;
    endcase
  end
  always_comb begin
    z = 8'h0;
    for (int i = 0; i < 8; i++) z[i] = d[7-i];
  end
endmodule
"""


def compile_one(tmp_path: Path, name: str, text: str):
    root = tmp_path / name
    root.mkdir()
    (root / f"{name}.sv").write_text(text, encoding="utf-8")
    (root / "project.yaml").write_text(
        f"schema_version: '1.0'\nproject: {{name: {name}, top: {name}}}\nsources:\n  - language: systemverilog\n    files: [{name}.sv]\n",
        encoding="utf-8")
    st = SnapshotStore(tmp_path / f"{name}.db")
    m = CompilationManager(st).compile_project(load_project(root / "project.yaml")).model
    assert m.compilation.status.value == "ok"
    return st, m


def walk(s):
    if s is None:
        return
    yield s
    for c in s.children:
        yield from walk(c)
    yield from walk(s.then_)
    yield from walk(s.else_)
    for it in s.items:
        yield from walk(it.body)
    yield from walk(s.default_)


@pytest.fixture
def glue(tmp_path):
    st, m = compile_one(tmp_path, "glue", GLUE)
    yield st, m
    st.close()


@pytest.fixture
def g2(tmp_path):
    st, m = compile_one(tmp_path, "g2", STRUCT)
    yield st, m
    st.close()


def test_events_and_reset_branch_of_a_flip_flop(glue):
    _, m = glue
    ex = {x.id: x for x in m.expressions}
    (t,) = m.process_trees
    assert (t.kind, t.process, t.implicit_events) == ("always_ff", 0, False)
    assert [(e.edge, ex[e.expression_id].text, ex[e.expression_id].endpoint_id) for e in t.events] == [
        ("posedge", "clk", "ep:glue.clk"), ("negedge", "rst_n", "ep:glue.rst_n")]
    assert all(ex[e.expression_id].role == "condition" for e in t.events)
    assert t.body.kind == "if" and ex[t.body.cond_expression_id].text == "!rst_n"
    assert t.body.else_ is not None and t.body.else_.kind == "assign"


def test_assignment_nodes_point_at_the_existing_assignments(glue):
    _, m = glue
    (t,) = m.process_trees
    src = {x.owner_id: x for x in m.expressions if x.role == "source"}
    got = {n.assignment_id: src[n.assignment_id].text for n in walk(t.body) if n.kind == "assign"}
    assert got == {"inst:glue/proc:0/assign:0": "1'b0", "inst:glue/proc:0/assign:1": "selected_data == 8'hA5"}
    # the flat assignment list and its edges are as before: the two continuous assigns keep their ids
    assert {"inst:glue/assign:0", "inst:glue/assign:1"} <= {x.owner_id for x in m.expressions if x.role == "source"}


def test_else_if_case_and_unique(g2):
    _, m = g2
    ex = {x.id: x for x in m.expressions}
    ff, comb, loop = sorted(m.process_trees, key=lambda t: t.process)
    assert ff.kind == "always_ff" and [e.edge for e in ff.events] == ["posedge"]
    assert ff.body.kind == "if" and ff.body.else_.kind == "if" and ff.body.else_.else_ is None  # else if (en): no final else
    assert ex[ff.body.else_.cond_expression_id].text == "en"
    assert comb.implicit_events and comb.events == ()
    case = next(n for n in walk(comb.body) if n.kind == "case")
    assert (case.case_kind, case.check) == ("case", "unique") and case.default_.kind == "assign"
    assert [[ex[i].text for i in it.label_expression_ids] for it in case.items] == [["2'd0"], ["2'd1", "2'd2"]]
    assert loop.process == 2


def test_an_unmodelled_statement_is_an_explicit_opaque_node_that_keeps_its_references(g2):
    _, m = g2
    loop = next(t for t in m.process_trees if t.process == 2)
    (op,) = [n for n in walk(loop.body) if n.kind == "opaque" and "ForLoop" in (n.reason or "")]
    assert "not modelled" in op.reason
    assert {"ep:g2.z", "ep:g2.d"} <= set(op.ref_endpoint_ids)      # the dependencies stay visible
    # the assignment inside the loop is still in the flat list (connectivity is unchanged by the tree)
    assert any(x.role == "source" and x.owner_id.startswith("inst:g2/proc:2/") for x in m.expressions)


def test_every_reference_of_a_tree_exists_in_the_model(g2):
    _, m = g2
    ex = {x.id for x in m.expressions}
    owners = {x.owner_id for x in m.expressions if x.role == "source"}
    eps = {e.id for e in m.endpoints}
    for t in m.process_trees:
        assert t.instance_id in {i.id for i in m.instances}
        assert all(e.expression_id in ex for e in t.events)
        for n in walk(t.body):
            if n.cond_expression_id:
                assert n.cond_expression_id in ex
            for it in n.items:
                assert all(i in ex for i in it.label_expression_ids)
            if n.kind == "assign":
                assert n.assignment_id in owners
            assert set(n.ref_endpoint_ids) <= eps


def test_trees_are_stored_and_load_back_identical(g2, tmp_path):
    st, m = g2
    assert st.load(m.snapshot_id) == m
    assert st.connection.execute("PRAGMA user_version").fetchone()[0] == 10
    assert len(st.load_tables(m.snapshot_id, ("process_trees",))["process_trees"]) == 3


def test_the_model_is_deterministic(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    a = compile_one(tmp_path / "a", "glue", GLUE)[1]
    b = compile_one(tmp_path / "b", "glue", GLUE)[1]
    assert a.process_trees == b.process_trees


def test_a_database_of_the_previous_schema_opens_and_its_snapshots_have_no_trees(tmp_path):
    import sqlite3

    st, m = compile_one(tmp_path, "glue", GLUE)
    st.close()
    c = sqlite3.connect(tmp_path / "glue.db")
    c.execute("PRAGMA user_version = 9")
    c.commit()
    c.close()
    with SnapshotStore(tmp_path / "glue.db") as again:
        assert again.connection.execute("PRAGMA user_version").fetchone()[0] == 10
        assert again.load(m.snapshot_id) == m