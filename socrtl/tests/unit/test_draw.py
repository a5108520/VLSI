"""Drawing a wire between two pins -> semantic operations -> the usual plan / validation / apply."""

from __future__ import annotations

import warnings

import pytest
from pydantic import TypeAdapter

from socrtl.apps.api import create_app
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.connection_service import NEW_PIN, propose_draw, rank_candidates
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import Operation, TransformationEngine
from socrtl.services.validation_service import apply_change_set, validate_plan

from .test_edit_planner import build, reasons, result

warnings.filterwarnings("ignore", category=DeprecationWarning)

SRC = "module src (input logic clk, output logic [7:0] q, output logic [3:0] q4);\n    assign q = '0;\n    assign q4 = '0;\nendmodule\n"
DST = ("module dst (input logic clk, input logic [7:0] d, input logic [3:0] d4);\n    logic x;\n"
       "    assign x = (^d) ^ (^d4);\nendmodule\n")
TOP = """\
module top (input logic clk, input logic [7:0] a, output logic [7:0] o, output logic [7:0] o2);
    logic [7:0] n;
    src u_src  (.clk(clk), .q(), .q4());
    src u_src2 (.clk(clk), .q(n), .q4());
    dst u_dst  (.clk(clk), .d(), .d4());
    dst u_dst2 (.clk(clk), .d(a), .d4(4'd0));
    assign o = n;
endmodule
"""
FILES = {"src.sv": SRC, "dst.sv": DST, "top.sv": TOP}


@pytest.fixture
def env(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "top")
    return root, m, load_project(root / "project.yaml")


def ops_of(p):
    return [(o["operation"], o.get("source"), o["destination"] if "destination" in o else o.get("name")) for o in p["operations"]]


def run_plan(env, proposal):
    root, m, proj = env
    ops = TypeAdapter(list[Operation]).validate_python(proposal["operations"])
    p = TransformationEngine(m, root, proj).plan(ops)
    return p


# ---------------------------------------------------------------------- the cases
def test_output_to_input_creates_a_net_and_the_whole_thing_validates(env):
    root, m, proj = env
    pr = propose_draw(m, "top.u_src.q", "top.u_dst.d")
    assert [o["operation"] for o in pr["operations"]] == ["add_signal", "connect", "connect"]
    assert pr["operations"][0] == {"operation": "add_signal", "module": "top", "name": "u_src_q", "width": 8}
    assert pr["operations"][1]["destination"] == "top.u_src.q" and pr["operations"][2]["destination"] == "top.u_dst.d"
    assert any("create net 'u_src_q'" in x for x in pr["summary"]) and pr["needs_bits"] is False
    p = run_plan(env, pr)
    assert p.status == "PLANNED", reasons(p)
    out = result(root, p, "top.sv")
    assert "logic [7:0] u_src_q;" in out and "src u_src  (.clk(clk), .q(u_src_q)" in out
    assert "dst u_dst  (.clk(clk), .d(u_src_q)" in out
    v = validate_plan(p, m, proj)
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    p.validation, p.status = v, "VALIDATED"
    apply_change_set(p, root)
    again = CompilationManager.__init__  # noqa: F841  (recompile is covered by the acceptance test)


def test_an_output_that_already_drives_a_net_reuses_it(env):
    root, m, proj = env
    pr = propose_draw(m, "top.u_src2.q", "top.u_dst.d")
    assert [o["operation"] for o in pr["operations"]] == ["connect"] and pr["operations"][0]["source"] == "n"
    assert "reuse net 'n'" in pr["summary"][0]
    p = run_plan(env, pr)
    assert p.status == "PLANNED", reasons(p)
    assert validate_plan(p, m, proj).passed


def test_direction_does_not_depend_on_which_end_you_start_from(env):
    a = propose_draw(env[1], "top.u_src.q", "top.u_dst.d")
    b = propose_draw(env[1], "top.u_dst.d", "top.u_src.q")
    assert a["operations"] == b["operations"] and a["driver"] == b["driver"] == "top.u_src.q"


def test_boundary_input_to_child_input_and_child_output_to_boundary_output(env):
    root, m, proj = env
    pr = propose_draw(m, "top.a", "top.u_dst.d")
    assert pr["operations"] == [{"operation": "connect", "source": "a", "destination": "top.u_dst.d", "strategy": "SAME_SCOPE"}]
    out = propose_draw(m, "top.u_src.q", "top.o2")
    assert out["operations"] == [{"operation": "connect", "source": "o2", "destination": "top.u_src.q", "strategy": "SAME_SCOPE"}]
    p = run_plan(env, out)
    assert p.status == "PLANNED", reasons(p)
    assert ".q(o2)" in result(root, p, "top.sv")
    assert validate_plan(p, m, proj).passed


def test_a_bound_load_becomes_a_reconnect_and_says_what_it_replaces(env):
    pr = propose_draw(env[1], "top.u_src.q", "top.u_dst2.d")
    assert pr["reconnects"] and pr["operations"][-1]["operation"] == "reconnect"
    assert any("bound to 'a'" in w for w in pr["warnings"])
    p = run_plan(env, pr)
    assert p.status == "PLANNED", reasons(p)


def test_different_widths_need_a_bit_choice_and_a_narrow_source_is_refused(env):
    root, m, proj = env
    pr = propose_draw(m, "top.u_src.q", "top.u_dst.d4")
    assert pr["needs_bits"] and pr["driver_width"] == 8 and pr["load_width"] == 4
    chosen = propose_draw(m, "top.u_src.q", "top.u_dst.d4", bits="3:0")
    assert chosen["operations"][-1]["bits"] == "3:0" and chosen["needs_bits"] is False
    p = run_plan(env, chosen)
    assert p.status == "PLANNED", reasons(p)
    assert ".d4(u_src_q[3:0])" in result(root, p, "top.sv")
    assert validate_plan(p, m, proj).passed
    with pytest.raises(ValueError, match="narrower source"):
        propose_draw(m, "top.u_src.q4", "top.u_dst.d")


def test_a_narrow_child_output_can_drive_part_of_a_wider_boundary_output(env):
    root, m, proj = env
    pr = propose_draw(m, "top.u_src.q4", "top.o2")
    assert pr["needs_bits"] and pr["bits_side"] == "destination" and pr["driver_width"] == 4 and pr["load_width"] == 8
    chosen = propose_draw(m, "top.u_src.q4", "top.o2", bits="3:0")
    assert chosen["needs_bits"] is False and chosen["operations"][-1]["bits"] == "3:0"
    assert "o2[3:0]" in " ".join(chosen["summary"])
    p = run_plan(env, chosen)
    assert p.status == "PLANNED", reasons(p)
    assert ".q4(o2[3:0])" in result(root, p, "top.sv")
    assert validate_plan(p, m, proj).passed
    with pytest.raises(ValueError, match="narrower source"):          # child -> child stays refused
        propose_draw(m, "top.u_src.q4", "top.u_dst.d")

def test_bulk_connect_to_a_top_output_port_binds_the_child_output(env):
    root, m, proj = env
    ops = TypeAdapter(list[Operation]).validate_python(
        [{"operation": "bulk_connect", "source": "top.u_src.q4", "destinations": ["top.o2"], "bits": "3:0"}])
    p = TransformationEngine(m, root, proj).plan(ops)
    assert p.status == "PLANNED", reasons(p)
    assert ".q4(o2[3:0])" in result(root, p, "top.sv")
    assert validate_plan(p, m, proj).passed

def test_a_new_pin_on_the_load_side_declares_the_port_and_connects_it(env):
    root, m, proj = env
    pr = propose_draw(m, "top.u_src.q", f"top.u_dst.{NEW_PIN}", new_pin={"name": "extra"})
    kinds = [o["operation"] for o in pr["operations"]]
    assert kinds == ["add_port", "add_signal", "connect", "connect"]
    assert pr["operations"][0] == {"operation": "add_port", "module": "dst", "name": "extra", "direction": "input", "width": 8}
    assert any("several instances" in w for w in pr["warnings"])  # u_dst2 gets the port too, unconnected
    p = run_plan(env, pr)
    assert p.status == "PLANNED", reasons(p)
    v = validate_plan(p, m, proj)
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    assert any("top.u_dst2.extra" in x for x in v.delta["findings_added"])  # reported, not hidden


def test_a_new_port_on_the_scope_itself(env):
    root, m, proj = env
    out = propose_draw(m, "top.u_src.q", f"top.{NEW_PIN}", new_pin={"name": "dbg"})  # a new OUTPUT of top
    assert out["operations"][0] == {"operation": "add_port", "module": "top", "name": "dbg", "direction": "output", "width": 8}
    p = run_plan(env, out)
    assert p.status == "PLANNED", reasons(p)
    assert "output logic [7:0] dbg" in result(root, p, "top.sv") and ".q(dbg)" in result(root, p, "top.sv")
    inp = propose_draw(m, f"top.{NEW_PIN}", "top.u_dst.d", new_pin={"name": "din"})  # a new INPUT of top
    assert inp["operations"][0]["direction"] == "input"
    q = run_plan(env, inp)
    assert q.status == "PLANNED", reasons(q)


@pytest.mark.parametrize("a, b, needle", [
    ("top.u_src.q", "top.u_src2.q", "outputs"),
    ("top.u_dst.d", "top.u_dst2.d", "inputs"),
    ("top.a", "top.o", "pass-through"),
    ("top.u_src.q", "top.u_src.clk", "same instance"),
    ("top.u_src.q", f"top.u_dst.{NEW_PIN}x", "not a port pin"),
    ("top.u_src.q", "top.nope", "not a port"),
    ("top.u_src.q", f"top.zz.{NEW_PIN}", "unknown instance"),
    (f"top.u_src.{NEW_PIN}", f"top.u_dst.{NEW_PIN}", "existing pin"),
])
def test_impossible_wires_are_refused_with_a_reason(env, a, b, needle):
    with pytest.raises(ValueError, match=needle):
        propose_draw(env[1], a, b)


def test_the_viewed_scope_decides_what_a_boundary_pin_is(tmp_path, store):
    files = {"leaf.sv": "module leaf (input logic d, output logic q); assign q = d; endmodule\n",
             "mid.sv": "module mid (input logic d, output logic q);\n    leaf l (.d(), .q());\nendmodule\n",
             "top.sv": "module top (input logic x, output logic y);\n    mid m (.d(x), .q(y));\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    # drawn inside `mid`: mid's own ports are the boundary, `l` is a child
    pr = propose_draw(m, "top.m.d", "top.m.l.d", scope="top.m")
    assert pr["operations"] == [{"operation": "connect", "source": "d", "destination": "top.m.l.d", "strategy": "SAME_SCOPE"}]
    out = propose_draw(m, "top.m.l.q", "top.m.q", scope="top.m")
    assert out["operations"][0]["destination"] == "top.m.l.q" and out["operations"][0]["source"] == "q"
    # the same two pins viewed from `top` are child pins of `m`: both inputs/outputs of one instance
    with pytest.raises(ValueError, match="not in the same scope"):
        propose_draw(m, "top.m.d", "top.m.l.d", scope="top")
    with pytest.raises(ValueError, match="unknown scope"):
        propose_draw(m, "top.m.d", "top.m.l.d", scope="top.zz")


def test_pins_of_different_scopes_point_to_promotion(tmp_path, store):
    files = {"leaf.sv": "module leaf (input logic d, output logic q); assign q = d; endmodule\n",
             "mid.sv": "module mid (input logic d); leaf l (.d(d), .q()); endmodule\n",
             "top.sv": "module top (input logic x);\n    mid m (.d(x));\n    leaf l2 (.d(x), .q());\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    with pytest.raises(ValueError, match="PROMOTE_THROUGH_PORTS"):
        propose_draw(m, "top.m.l.q", "top.l2.d")


def test_name_collisions_and_bad_names(env):
    with pytest.raises(ValueError, match="already exists"):
        propose_draw(env[1], "top.u_src.q", "top.u_dst.d", net_name="n")
    with pytest.raises(ValueError, match="not a valid net name"):
        propose_draw(env[1], "top.u_src.q", "top.u_dst.d", net_name="1bad")
    with pytest.raises(ValueError, match="already exists"):
        propose_draw(env[1], "top.u_src.q", f"top.u_dst.{NEW_PIN}", new_pin={"name": "d"})
    ok = propose_draw(env[1], "top.u_src.q", "top.u_dst.d", net_name="my_wire")
    assert ok["operations"][0]["name"] == "my_wire"


def test_a_second_default_net_name_does_not_collide(tmp_path, store):
    top = TOP.replace("logic [7:0] n;", "logic [7:0] n;\n    logic [7:0] u_src_q;")
    root, m = build(tmp_path, store, {**FILES, "top.sv": top}, "top")
    pr = propose_draw(m, "top.u_src.q", "top.u_dst.d")
    assert pr["operations"][0]["name"] == "u_src_q_2"


# ------------------------------------------------------------------------------- search
def test_search_finds_by_substring_and_flags_what_cannot_be_used(env):
    root, m, proj = env
    res = rank_candidates(m, "top.u_dst.d", q="u_src")
    byp = {c.path: c for c in res.candidates}
    assert byp["top.u_src.q4"].usable is False and "narrower" in byp["top.u_src.q4"].problem  # shown, flagged
    assert byp["top.u_src.q"].usable is True and byp["top.u_src.q"].width == 8
    assert all(c.usable for c in res.candidates[:1])  # usable ones sort first
    assert [c.path for c in rank_candidates(m, "top.u_dst.d", q="nomatch").candidates] == []
    plain = rank_candidates(m, "top.u_dst.d")  # no search: unusable ones stay out
    assert all(c.usable for c in plain.candidates)


# ------------------------------------------------------------------------------- REST
def test_rest_propose_and_plan_flow(tmp_path, store):
    from fastapi.testclient import TestClient

    from socrtl.model.persistence import SnapshotStore
    root, m = build(tmp_path / "p", store, FILES, "top")
    db = tmp_path / "w" / "d.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    r = c.post("/api/connect/propose", json={"from_pin": "top.u_src.q", "to_pin": "top.u_dst.d"})
    assert r.status_code == 200, r.text
    prop = r.json()
    plan = c.post("/api/edit/plan", json={"operations": prop["operations"]}).json()
    assert plan["status"] == "VALIDATED", plan.get("preconditions")
    bad = c.post("/api/connect/propose", json={"from_pin": "top.u_src.q", "to_pin": "top.u_src2.q"})
    assert bad.status_code == 422 and "outputs" in bad.json()["detail"]
    q = c.get("/api/candidates", params={"port": "top.u_dst.d", "q": "u_src"}).json()
    assert {x["path"] for x in q["candidates"]} >= {"top.u_src.q", "top.u_src.q4"}
    assert "/api/connect/propose" in c.get("/openapi.json").json()["paths"]
