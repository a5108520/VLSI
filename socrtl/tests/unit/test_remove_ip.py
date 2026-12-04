"""Phase L: remove_ip - dependency analysis (REQUIRES_REVIEW / SAFE_TO_REMOVE / KEEP) and safe removal."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.ip_service import IPCatalog
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import RemoveIP, TransformationEngine
from socrtl.services.validation_service import apply_change_set, replay, validate_plan

from .test_add_ip import APB, CATALOG, PROJECT, make
from .test_add_ip import uart as _uart
from .test_edit_planner import build, reasons, result

warnings.filterwarnings("ignore", category=DeprecationWarning)
runner = CliRunner()


# the IP's outputs go to internal wires (a design whose outputs only the IP drives is a REQUIRES_REVIEW case)
TOP = """module top (
    input logic clk,
    input logic rst_n,
    input logic rx_pin,
    input logic reg_sel, reg_en, reg_wr,
    input logic [11:0] reg_addr,
    input logic [31:0] reg_wdata
);
    logic tx_w, ready_w, irq_w;
    logic [31:0] rdata_w;
endmodule
"""
UART = {"clk": "clk", "rst_n": "rst_n", "rx": "rx_pin", "tx": "tx_w", "irq": "irq_w", **APB,
        "s_apb_prdata": "rdata_w", "s_apb_pready": "ready_w"}


def uart(**kw):
    return _uart(connections=dict(UART), **kw)


def eng(model, root, proj=None, cat=None):
    return TransformationEngine(model, root, proj, cat)


def validated(p, model, proj):
    p.validation = validate_plan(p, model, proj)
    assert p.validation.passed, (p.validation.semantic_failures, p.validation.unexpected_changes,
                                 p.validation.new_errors, [(s.name, s.detail) for s in p.validation.stages if s.status != "PASS"])
    p.status = "VALIDATED"
    return p


def add_then_remove(tmp_path, store):
    """add_ip(uart) applied to a real tree and recompiled -> (root, project, model, catalog)."""
    root = make(tmp_path, top=TOP)
    cat = IPCatalog.scan([CATALOG / "uart"])
    proj = load_project(root / "project.yaml")
    m0 = CompilationManager(store).compile_project(proj).model
    p = validated(eng(m0, root, proj, cat).plan([uart(parameters={"DATA_WIDTH": 8})]), m0, proj)
    apply_change_set(p, root)
    proj2 = load_project(root / "project.yaml")
    m1 = CompilationManager(store).compile_project(proj2).model
    assert m1.compilation.status.value == "ok"
    return root, proj2, m1, cat


# -------------------------------------------------------------------- round trip
def test_remove_undoes_add_ip_exactly_and_never_deletes_files(tmp_path, store):
    root, proj, m, cat = add_then_remove(tmp_path, store)
    p = eng(m, root, proj, cat).plan([RemoveIP(instance="top.u_uart", remove_sources=True)])
    assert p.status == "PLANNED", reasons(p)
    assert result(root, p, "rtl/top.sv") == TOP
    assert result(root, p, "project.yaml") == PROJECT  # sources group AND the `ip:` block are gone again
    assert p.creates == [] and p.files_affected == ["project.yaml", "rtl/top.sv"]
    validated(p, m, proj)
    assert p.validation.delta["instances"]["removed"] == 1
    assert replay(p, m, root, proj, cat) == []
    apply_change_set(p, root)
    assert (root / "rtl/top.sv").read_text().replace("\r\n", "\n") == TOP
    assert (root / "ip/uart/1.0.0/rtl/uart_top.sv").is_file()  # left on disk: only unlisted
    out = CompilationManager(store).compile_project(load_project(root / "project.yaml")).model
    assert out.compilation.status.value == "ok" and out.snapshot_id == p.validation.result_snapshot
    assert not [x for x in out.instances if x.path.startswith("top.u_uart")]


def test_the_report_classifies_everything_it_touches(tmp_path, store):
    root, proj, m, cat = add_then_remove(tmp_path, store)
    p = eng(m, root, proj, cat).plan([RemoveIP(instance="top.u_uart", remove_sources=True)])
    got = {(c["object"], c["classification"]) for c in p.report["dependencies"][0]["classification"]}
    assert ("uart_top", "SAFE_TO_REMOVE") in got and ("ip/uart/1.0.0/rtl/uart_top.sv", "SAFE_TO_REMOVE") in got
    assert ("top.clk", "KEEP") in got  # a port of its module: never removed
    assert not [c for c in p.report["dependencies"][0]["classification"] if c["classification"] == "REQUIRES_REVIEW"]
    assert "remove top.u_uart" in p.report["summary"][0] and "unlist ip/uart/1.0.0/rtl/uart_top.sv" in p.report["summary"][0]


def test_by_default_only_the_instance_is_removed(tmp_path, store):
    root, proj, m, cat = add_then_remove(tmp_path, store)
    p = eng(m, root, proj, cat).plan([RemoveIP(instance="top.u_uart")])
    assert p.status == "PLANNED" and p.files_affected == ["rtl/top.sv"]
    validated(p, m, proj)


# --------------------------------------------------------------------- dependents
def test_dependents_require_review_and_are_listed(compile_design):
    root, out = compile_design("soc_v1")
    m = out.model
    p = eng(m, root).plan([RemoveIP(instance="soc_top.u_smmu")])
    assert p.rejected and p.edits == []
    assert "REQUIRES_REVIEW" in reasons(p) and "soc_top.irq_smmu" in reasons(p) and "soc_top.u_cpu.irq_i" in reasons(p)
    q = eng(m, root).plan([RemoveIP(instance="soc_top.u_cluster.u_accel.u_gpu")])
    assert q.rejected and "output port of its module" in reasons(q)


def test_a_hierarchical_reference_into_the_subtree_blocks_removal(tmp_path, store):
    files = {"leaf.sv": "module leaf (input logic a);\n    logic seen;\n    assign seen = a;\nendmodule\n",
             "top.sv": "module top (input logic x, output logic y);\n    leaf u (.a(x));\n    assign y = u.seen;\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    p = eng(m, root).plan([RemoveIP(instance="top.u")])
    assert p.rejected and "REQUIRES_REVIEW" in reasons(p)


# ----------------------------------------------------------- analysis of safe cases
LEAF = "module leaf (input logic a, output logic q);\n    assign q = a;\nendmodule\n"


def test_unused_nets_are_reported_safe_and_shared_nets_are_kept(tmp_path, store):
    files = {"leaf.sv": LEAF,
             "top.sv": "module top (input logic x, output logic y);\n    logic only_for_u, shared, open_q;\n"
                       "    assign only_for_u = x;\n    assign shared = x;\n    assign y = shared;\n"
                       "    leaf u (.a(only_for_u), .q(open_q));\n    leaf v (.a(shared), .q());\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    p = eng(m, root).plan([RemoveIP(instance="top.u")])
    assert p.status == "PLANNED", reasons(p)
    got = {c["object"]: c["classification"] for c in p.report["dependencies"][0]["classification"]}
    assert got["top.only_for_u"] == "SAFE_TO_REMOVE"  # it only fed the removed instance
    assert got["top.open_q"] == "SAFE_TO_REMOVE" and got["leaf"] == "KEEP"  # v still instantiates leaf
    q = eng(m, root).plan([RemoveIP(instance="top.v")])  # `shared` also feeds y and nothing else needs v
    gq = {c["object"]: c["classification"] for c in q.report["dependencies"][0]["classification"]}
    assert gq["top.shared"] == "KEEP"
    assert result(root, p, "top.sv").count("leaf u") == 0 and "leaf v" in result(root, p, "top.sv")
    validated(p, m, load_project(root / "project.yaml"))


def test_remove_sources_refuses_when_the_module_is_still_needed(tmp_path, store):
    files = {"leaf.sv": LEAF,
             "top.sv": "module top (input logic x);\n    leaf u (.a(x), .q());\n    leaf v (.a(x), .q());\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    proj = load_project(root / "project.yaml")
    p = eng(m, root, proj).plan([RemoveIP(instance="top.u", remove_sources=True)])
    assert p.rejected and "no source file becomes unused" in reasons(p)
    assert eng(m, root, proj).plan([RemoveIP(instance="top.u")]).status == "PLANNED"


def test_a_file_that_also_defines_a_needed_module_is_kept(tmp_path, store):
    files = {"both.sv": LEAF + "module other (input logic a); endmodule\n",
             "top.sv": "module top (input logic x);\n    leaf u (.a(x), .q());\n    other o (.a(x));\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    proj = load_project(root / "project.yaml")
    p = eng(m, root, proj).plan([RemoveIP(instance="top.u", remove_sources=True)])
    assert p.rejected and "no source file becomes unused" in reasons(p)


def test_a_subtree_is_removed_with_its_modules(tmp_path, store):
    files = {"leaf.sv": LEAF,
             "mid.sv": "module mid (input logic a);\n    leaf l (.a(a), .q());\nendmodule\n",
             "top.sv": "module top (input logic x);\n    mid m (.a(x));\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    proj = load_project(root / "project.yaml")
    p = eng(m, root, proj).plan([RemoveIP(instance="top.m", remove_sources=True)])
    assert p.status == "PLANNED", reasons(p)
    assert "unlist leaf.sv, mid.sv" in p.report["summary"][0]
    assert "    mid m" not in result(root, p, "top.sv")
    validated(p, m, proj)


def test_an_instance_sharing_its_line_is_cut_out_exactly(tmp_path, store):
    files = {"leaf.sv": LEAF, "top.sv": "module top (input logic x);\n    logic z; leaf u (.a(x), .q()); logic w;\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    p = eng(m, root).plan([RemoveIP(instance="top.u")])
    assert p.status == "PLANNED"
    assert result(root, p, "top.sv") == "module top (input logic x);\n    logic z; logic w;\nendmodule\n"


# --------------------------------------------------------------------- refusals
def test_refusals(tmp_path, store):
    files = {"leaf.sv": LEAF,
             "top.sv": "module top (input logic x);\n    leaf a (.a(x), .q()), b (.a(x), .q());\n"
                       "    for (genvar i = 0; i < 1; i++) begin : g\n        leaf c (.a(x), .q());\n    end\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    assert "unknown instance" in reasons(eng(m, root).plan([RemoveIP(instance="top.zz")]))
    assert "cannot be removed" in reasons(eng(m, root).plan([RemoveIP(instance="top")]))
    assert "several instances" in reasons(eng(m, root).plan([RemoveIP(instance="top.a")]))
    assert "generate" in reasons(eng(m, root).plan([RemoveIP(instance="top.g[0].c")]))


def test_a_parent_with_several_instances_is_ambiguous(tmp_path, store):
    files = {"leaf.sv": LEAF, "mid.sv": "module mid (input logic a);\n    leaf l (.a(a), .q());\nendmodule\n",
             "top.sv": "module top (input logic x);\n    mid m1 (.a(x));\n    mid m2 (.a(x));\nendmodule\n"}
    root, m = build(tmp_path, store, files, "top")
    p = eng(m, root).plan([RemoveIP(instance="top.m1.l")])
    assert p.rejected and "has one instance" in reasons(p) or "instantiated 2 times" in reasons(p)


def test_remove_sources_needs_the_project_and_a_fresh_manifest(tmp_path, store):
    root, proj, m, cat = add_then_remove(tmp_path, store)
    assert "needs the project" in reasons(eng(m, root).plan([RemoveIP(instance="top.u_uart", remove_sources=True)]))
    (root / "project.yaml").write_bytes((root / "project.yaml").read_bytes() + b"# touched\n")
    assert "changed after the last compile" in reasons(
        eng(m, root, proj, cat).plan([RemoveIP(instance="top.u_uart", remove_sources=True)]))


# ----------------------------------------------------------------------------- CLI
def test_cli_remove_ip_prints_the_analysis(tmp_path, store):
    root, proj, m, cat = add_then_remove(tmp_path, store)
    db = tmp_path / "d.db"
    assert runner.invoke(cli, ["compile", str(root / "project.yaml"), "--db", str(db)]).exit_code == 0
    r = runner.invoke(cli, ["edit", "remove-ip", "--instance", "top.u_uart", "--remove-sources", "--db", str(db),
                            "--project", str(root / "project.yaml"), "--out", str(tmp_path / "cs")])
    assert r.exit_code == 0, r.output
    assert "dependency analysis of top.u_uart" in r.stdout and "SAFE_TO_REMOVE" in r.stdout and "PASS" in r.stdout
    bad = runner.invoke(cli, ["edit", "remove-ip", "--instance", "top.nope", "--db", str(db),
                              "--project", str(root / "project.yaml"), "--out", str(tmp_path / "c2")])
    assert bad.exit_code == 2 and "unknown instance" in bad.stdout
