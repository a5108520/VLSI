"""Phase N: set_parameter - one instance's override, with the resulting hierarchy/connectivity delta."""

from __future__ import annotations

import warnings

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import SetParameter, TransformationEngine
from socrtl.services.validation_service import apply_change_set, replay, validate_plan

from .test_edit_planner import build, reasons, result

warnings.filterwarnings("ignore", category=DeprecationWarning)
runner = CliRunner()

LEAF = """\
module leaf #(
    parameter int W = 8,
    parameter int D = 2,
    localparam int HALF = W / 2
) (
    input  logic [W-1:0] x,
    output logic         y
);
    assign y = ^x;
endmodule
"""
FAN = """\
module fan #(
    parameter int N = 2
) (
    input logic a,
    output logic [N-1:0] q
);
    for (genvar i = 0; i < N; i++) begin : g
        assign q[i] = a;
    end
endmodule
"""
TOP = """\
module top (input logic [7:0] bus, input logic [15:0] wide, input logic s, output logic [3:0] fq, output logic o);
    logic ya, yb, yc, yd, ye;
    leaf #(.W(8)) a (.x(bus), .y(ya));
    leaf #(.W(4), .D(2)) b (.x(bus[3:0]), .y(yb));
    leaf c (.x(bus), .y(yc));
    leaf #() d (.x(bus), .y(yd));
    leaf
        #(
            .W(8)
        )
        e (
            .x(bus),
            .y(ye)
        );
    fan #(.N(4)) f (.a(s), .q(fq));
    assign o = ya ^ yb ^ yc ^ yd ^ ye;
endmodule
"""
FILES = {"leaf.sv": LEAF, "fan.sv": FAN, "top.sv": TOP}


@pytest.fixture
def env(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "top")
    return root, m, load_project(root / "project.yaml")


def plan(env, *ops):
    root, m, proj = env
    return TransformationEngine(m, root, proj).plan(list(ops))


def sp(instance, name, value):
    return SetParameter(instance=instance, name=name, value=value)


# ---------------------------------------------------------------------------- layouts
@pytest.mark.parametrize("inst, name, value, needle", [
    ("top.f", "N", 6, "fan #(.N(6)) f"),                                  # replace the value text
    ("top.b", "D", 5, "leaf #(.W(4), .D(5)) b"),                          # replace the second override
    ("top.d", "W", 4, "leaf #(.W(4)) d"),                                 # `#()` -> filled
    ("top.e", "W", 12, "            .W(12)\n        )\n        e ("),           # the author's layout stays
])
def test_existing_overrides_and_empty_lists(env, inst, name, value, needle):
    p = plan(env, sp(inst, name, value))
    assert p.status == "PLANNED", reasons(p)
    assert needle in result(env[0], p, "top.sv")
    assert p.files_affected == ["top.sv"]


def test_a_new_override_is_appended_or_created(env):
    p = plan(env, sp("top.a", "D", 7))
    assert "leaf #(.W(8), .D(7)) a (" in result(env[0], p, "top.sv")
    q = plan(env, sp("top.c", "W", 4))
    assert "    leaf #(.W(4)) c (.x(bus), .y(yc));" in result(env[0], q, "top.sv")
    # multi-line list: the new item goes on its own line in the author's layout
    r = plan(env, sp("top.e", "D", 3))
    out = result(env[0], r, "top.sv")
    assert "            .W(8),\n            .D(3)\n        )" in out


def test_only_the_named_instance_changes(env):
    p = plan(env, sp("top.a", "W", 16))
    assert p.status == "PLANNED"
    before = env[0].joinpath("top.sv").read_bytes().decode().replace("\r\n", "\n").splitlines()
    after = result(env[0], p, "top.sv").replace("\r\n", "\n").splitlines()
    assert len(before) == len(after)
    assert [i for i, (x, y) in enumerate(zip(before, after, strict=True)) if x != y] == [2]  # exactly one line differs


def test_setting_the_value_it_already_has_is_refused(env):
    p = plan(env, sp("top.a", "W", 8))
    assert p.rejected and "already 8" in reasons(p)
    assert plan(env, sp("top.a", "W", " 8 ")).rejected


# ---------------------------------------------------------------------- refusals
@pytest.mark.parametrize("op, needle", [
    (sp("top.zz", "W", 1), "unknown instance"),
    (sp("top", "W", 1), "no instantiation"),
    (sp("top.a", "HALF", 1), "localparam"),
    (sp("top.a", "NOPE", 1), "has no parameter 'NOPE'"),
    (sp("top.a", "W", ""), "empty"),
    (sp("top.a", "W", "8; evil"), "constant expression"),
    (sp("top.a", "W", "8 // c"), "constant expression"),
    (sp("top.a", "W", "(8"), "constant expression"),
])
def test_refusals(env, op, needle):
    p = plan(env, op)
    assert p.rejected and needle in reasons(p), reasons(p)
    assert p.edits == [] and p.patch == ""


def test_shared_statements_are_ambiguous(tmp_path, store):
    files = {"leaf.sv": LEAF, "top.sv": "module top (input logic [7:0] x);\n    for (genvar i = 0; i < 2; i++) begin : g\n"
                                         "        leaf #(.W(8)) u (.x(x), .y());\n    end\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    p = TransformationEngine(m, root).plan([sp("top.g[0].u", "W", 4)])
    assert p.rejected and ("ambiguous" in reasons(p).lower() or "cannot be edited" in reasons(p))


def test_several_instances_in_one_statement_are_refused(tmp_path, store):
    files = {"leaf.sv": LEAF, "top.sv": "module top (input logic [7:0] x);\n    leaf #(.W(8)) u (.x(x), .y()), v (.x(x), .y());\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    p = TransformationEngine(m, root).plan([sp("top.u", "W", 4)])
    assert p.rejected and "several instances" in reasons(p)


# ------------------------------------------------------------------- the delta
def test_a_generate_count_change_reports_the_hierarchy_delta(env):
    p = plan(env, sp("top.f", "N", 3))
    assert p.status == "PLANNED"
    # N=3 -> q is 3 bits but `fq` is 4: the parent's connection now mismatches -> validation says so
    v = validate_plan(p, env[1], env[2])
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    assert any("CONN005" in x for x in v.delta["findings_added"]), v.delta["findings_added"]
    assert any(c["endpoint"] == "top.f.q" and c["after"]["width"] == 3 and c["before"]["width"] == 4
               for c in v.delta["endpoint_changes"])


def test_the_delta_lists_added_instances_and_changed_endpoints(tmp_path, store):
    inner = "module inner (input logic a, output logic y); assign y = a; endmodule\n"
    wrap = ("module wrap #(parameter int N = 1) (input logic a, output logic y);\n"
            "    logic [N-1:0] t;\n    for (genvar i = 0; i < N; i++) begin : g\n        inner u (.a(a), .y(t[i]));\n    end\n"
            "    assign y = &t;\nendmodule\n")
    top = "module top (input logic a, output logic y);\n    wrap #(.N(1)) w (.a(a), .y(y));\nendmodule\n"
    root, m = build(tmp_path, store, {"inner.sv": inner, "wrap.sv": wrap, "top.sv": top}, "top")
    proj = load_project(root / "project.yaml")
    p = TransformationEngine(m, root, proj).plan([sp("top.w", "N", 3)])
    assert p.status == "PLANNED", reasons(p)
    v = validate_plan(p, m, proj)
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    h = v.delta["hierarchy"]
    assert h["instances_added"] == ["top.w.g[1].u", "top.w.g[2].u"] and h["instances_removed"] == []
    assert v.delta["connectivity"]["edges_added"] > 0
    assert any(c["endpoint"] == "top.w.t" for c in v.delta["endpoint_changes"])  # [0:0] -> [2:0]
    p.validation, p.status = v, "VALIDATED"
    assert replay(p, m, root, proj) == []
    apply_change_set(p, root)
    assert ".N(3)" in (root / "top.sv").read_text()


# ------------------------------------------------------------ manifest constraints
def test_a_registered_ip_manifest_constrains_the_value(tmp_path, store):
    from .test_add_ip import APB, CATALOG
    root = tmp_path / "p"
    (root / "ip").mkdir(parents=True)
    import shutil
    shutil.copytree(CATALOG / "uart/1.0.0", root / "ip/uart")
    (root / "top.sv").write_text(
        "module top (input logic clk, input logic rst_n, input logic rx, output logic tx, input logic s0, input logic s1,\n"
        "  input logic s2, input logic [11:0] a, input logic [31:0] d, output logic [31:0] r, output logic rd, output logic irq);\n"
        "  uart_top u (.clk(clk), .rst_n(rst_n), .rx(rx), .tx(tx), .s_apb_psel(s0), .s_apb_penable(s1), .s_apb_pwrite(s2),\n"
        "    .s_apb_paddr(a), .s_apb_pwdata(d), .s_apb_prdata(r), .s_apb_pready(rd), .scan_mode(1'b0), .irq(irq));\nendmodule\n")
    (root / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: p, top: top}\nsources:\n  - language: systemverilog\n    files:\n'
        "      - ip/uart/rtl/uart_top.sv\n      - top.sv\nip:\n  manifests:\n    - ip/uart/ip.yaml\n")
    proj = load_project(root / "project.yaml")
    from socrtl.services.compilation_service import CompilationManager
    m = CompilationManager(store).compile_project(proj).model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics]
    eng = TransformationEngine(m, root, proj)
    bad = eng.plan([sp("top.u", "DATA_WIDTH", 3)])
    assert bad.rejected and "allows DATA_WIDTH in [5, 9]" in reasons(bad)
    good = eng.plan([sp("top.u", "DATA_WIDTH", 9)])
    assert good.status == "PLANNED" and "uart_top #(.DATA_WIDTH(9)) u" in result(root, good, "top.sv")
    v = validate_plan(good, m, proj)
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)
    assert APB  # the shared constant is importable (keeps the helper module honest)


# ----------------------------------------------------------------------------- CLI
def test_cli_set_parameter(tmp_path, store):
    root, m = build(tmp_path, store, FILES, "top")
    db = tmp_path / "d.db"
    assert runner.invoke(cli, ["compile", str(root / "project.yaml"), "--db", str(db)]).exit_code == 0
    r = runner.invoke(cli, ["edit", "set-parameter", "--instance", "top.b", "--name", "D", "--value", "9",
                            "--db", str(db), "--project", str(root / "project.yaml"), "--out", str(tmp_path / "cs")])
    assert r.exit_code == 0, r.output
    assert "leaf #(.W(4), .D(9)) b" in r.stdout and "PASS" in r.stdout and "hierarchy:" in r.stdout
    bad = runner.invoke(cli, ["edit", "set-parameter", "--instance", "top.b", "--name", "HALF", "--value", "9",
                              "--db", str(db), "--project", str(root / "project.yaml"), "--out", str(tmp_path / "c2")])
    assert bad.exit_code == 2 and "localparam" in bad.stdout
