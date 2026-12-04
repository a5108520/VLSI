"""Phase M: replace_ip / change_ip_version - interface migration analysis and the migration plan."""

from __future__ import annotations

import warnings

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.ip_service import IPCatalog
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import ChangeIPVersion, ReplaceIP, TransformationEngine
from socrtl.services.validation_service import apply_change_set, replay, validate_plan

from .test_add_ip import APB, CATALOG, PROJECT, make, uart
from .test_edit_planner import reasons, result

warnings.filterwarnings("ignore", category=DeprecationWarning)
runner = CliRunner()

TOP = """\
module top (
    input logic clk,
    input logic rst_n,
    input logic rx_pin,
    input logic reg_sel, reg_en, reg_wr,
    input logic [11:0] reg_addr,
    input logic [31:0] reg_wdata,
    output logic tx_pin
);
    logic tx_w, ready_w, irq_w;
    logic [31:0] rdata_w;
    assign tx_pin = tx_w;
endmodule
"""
CONNS = {"clk": "clk", "rst_n": "rst_n", "rx": "rx_pin", "tx": "tx_w", "irq": "irq_w", **APB,
         "s_apb_prdata": "rdata_w", "s_apb_pready": "ready_w"}


def validated(p, model, proj):
    p.validation = validate_plan(p, model, proj)
    assert p.validation.passed, (p.validation.semantic_failures, p.validation.unexpected_changes, p.validation.new_errors,
                                 [(s.name, s.detail) for s in p.validation.stages if s.status != "PASS"])
    p.status = "VALIDATED"
    return p


@pytest.fixture
def env(tmp_path, store):
    """top with uart@1.0.0 added, applied and recompiled -> (root, project, model, catalog)."""
    root = make(tmp_path, top=TOP)
    cat = IPCatalog.scan([CATALOG / "uart", CATALOG / "timer"])
    proj = load_project(root / "project.yaml")
    m0 = CompilationManager(store).compile_project(proj).model
    add = TransformationEngine(m0, root, proj, cat).plan([uart(version="1.0.0", connections=dict(CONNS),
                                                                parameters={"DATA_WIDTH": 8})])
    validated(add, m0, proj)
    apply_change_set(add, root)
    proj2 = load_project(root / "project.yaml")
    m1 = CompilationManager(store).compile_project(proj2).model
    assert m1.compilation.status.value == "ok"
    return root, proj2, m1, cat


def eng(env):
    root, proj, m, cat = env
    return TransformationEngine(m, root, proj, cat)


# ------------------------------------------------------------------- version change
def test_minor_upgrade_swaps_sources_and_keeps_every_connection(env, store):
    root, proj, m, cat = env
    p = eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="1.1.0")])
    assert p.status == "PLANNED", reasons(p)
    top = result(root, p, "rtl/top.sv")
    assert "uart_top #(.DATA_WIDTH(8)) u_uart (" in top and ".rts()" in top and ".tx(tx_w)" in top
    yml = result(root, p, "project.yaml")
    assert "ip/uart/1.1.0/rtl/uart_top.sv" in yml and "ip/uart/1.0.0/rtl/uart_top.sv" not in yml
    assert yml.count("ip/uart/1.1.0/ip.yaml") == 1 and "1.0.0/ip.yaml" not in yml
    assert [c.file for c in p.creates] == ["ip/uart/1.1.0/ip.yaml", "ip/uart/1.1.0/rtl/uart_top.sv"]
    mig = p.report["migration"][0]
    assert mig["from"] == "uart@1.0.0" and mig["to"] == "uart@1.1.0" and mig["sources_unlisted"] == ["ip/uart/1.0.0/rtl/uart_top.sv"]
    assert mig["dropped_ports"] == [] and mig["parameters"] == {"DATA_WIDTH": "8"}
    assert {"name": "apb", "old": "APB/slave", "status": "same", "new": "APB/slave", "linked": False} in mig["interfaces"]
    validated(p, m, proj)
    assert p.validation.delta["instances"] == {"added": 0, "removed": 0}
    assert replay(p, m, root, proj, cat) == []
    apply_change_set(p, root)
    assert (root / "ip/uart/1.0.0/rtl/uart_top.sv").is_file()  # old files stay on disk, only unlisted
    out = CompilationManager(store).compile_project(load_project(root / "project.yaml")).model
    assert out.compilation.status.value == "ok" and out.snapshot_id == p.validation.result_snapshot
    g = next(x for x in out.interface_groups if x.instance_id.endswith("top.u_uart") and x.name == "apb")
    assert g.source == "IP_MANIFEST"


def test_major_upgrade_applies_the_manifest_migration(env):
    root, proj, m, cat = env
    p = eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="2.0.0")])
    assert p.status == "PLANNED", reasons(p)
    top = result(root, p, "rtl/top.sv")
    assert ".rxd(rx_pin)" in top and ".txd(tx_w)" in top and ".clk_en(1'b1)" in top and ".rx(" not in top
    mig = p.report["migration"][0]
    assert mig["port_renames"] == {"rx": "rxd", "tx": "txd"} and mig["new_ports_tied"] == {"clk_en": "1'b1", "scan_mode": "1'b0"} \
        or mig["new_ports_tied"]["clk_en"] == "1'b1"
    assert "carry .rx(rx_pin) -> .rxd" in mig["steps"] and "tie new input .clk_en(1'b1) (manifest default)" in mig["steps"]
    validated(p, m, proj)


def test_same_version_and_unknown_things_are_refused(env):
    assert "nothing to change" in reasons(eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="1.0.0")]))
    assert "no version matching" in reasons(eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="7.x")]))
    assert "unknown instance" in reasons(eng(env).plan([ChangeIPVersion(instance="top.zz", version="1.1.0")]))
    assert "cannot be replaced" in reasons(eng(env).plan([ChangeIPVersion(instance="top", version="1.1.0")]))
    p = eng(env).plan([ReplaceIP(instance="top.u_uart", ip="nope", version=None)])
    assert p.rejected and "unknown IP 'nope'" in reasons(p)


def test_parameters_are_carried_checked_and_overridable(env):
    root, *_ = env
    p = eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="1.1.0", parameters={"DATA_WIDTH": 9})])
    assert p.status == "PLANNED" and "#(.DATA_WIDTH(9))" in result(root, p, "rtl/top.sv")
    bad = eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="1.1.0", parameters={"DATA_WIDTH": 40})])
    assert bad.rejected and "outside the allowed range" in reasons(bad)
    unk = eng(env).plan([ChangeIPVersion(instance="top.u_uart", version="1.1.0", parameters={"NOPE": 1})])
    assert unk.rejected and "unknown parameter" in reasons(unk)


# ----------------------------------------------------------- a different IP
def test_replacing_by_a_different_ip_needs_explicit_decisions(env):
    root, proj, m, cat = env
    p = eng(env).plan([ReplaceIP(instance="top.u_uart", ip="timer")])
    assert p.rejected and "parameter override 'DATA_WIDTH'" in reasons(p) and "no counterpart in timer@1.0.0" in reasons(p)
    q = eng(env).plan([ReplaceIP(instance="top.u_uart", ip="timer", drop_parameters=["DATA_WIDTH"])])
    assert q.rejected and "REQUIRES_REVIEW: port" in reasons(q) and "no counterpart in timer@1.0.0" in reasons(q)
    drop = ["rx", "tx", "scan_mode", *APB.keys()]
    ok = eng(env).plan([ReplaceIP(instance="top.u_uart", ip="timer", drop_ports=drop, drop_parameters=["DATA_WIDTH"],
                                  parameters={"WIDTH": 16})])
    # tx feeds `tx_pin` through `tx_w`: dropping it would leave an output undriven
    assert ok.rejected and "still feeds" in reasons(ok)


def test_replace_with_timer_when_nothing_depends_on_the_dropped_outputs(tmp_path, store):
    top = TOP.replace("    assign tx_pin = tx_w;\n", "")
    root = make(tmp_path, top=top)
    cat = IPCatalog.scan([CATALOG / "uart", CATALOG / "timer"])
    proj = load_project(root / "project.yaml")
    m0 = CompilationManager(store).compile_project(proj).model
    add = TransformationEngine(m0, root, proj, cat).plan([uart(version="1.0.0", connections=dict(CONNS))])
    validated(add, m0, proj)
    apply_change_set(add, root)
    proj = load_project(root / "project.yaml")
    m = CompilationManager(store).compile_project(proj).model
    e = TransformationEngine(m, root, proj, cat)
    p = e.plan([ReplaceIP(instance="top.u_uart", ip="timer", drop_ports=["rx", "tx", "scan_mode", *APB.keys()],
                          parameters={"WIDTH": 16}, connections={})])
    # irq is carried (same name/direction); `enable` has a manifest tie; clk/rst_n are carried
    assert p.status == "PLANNED", reasons(p)
    top_txt = result(root, p, "rtl/top.sv")
    assert "timer_top #(.WIDTH(16)) u_uart (" in top_txt and ".enable(1'b1)" in top_txt and ".irq(irq_w)" in top_txt
    mig = p.report["migration"][0]
    assert sorted(mig["dropped_ports"]) == sorted(["rx", "tx", "scan_mode", *APB])
    assert p.creates and p.creates[0].file.startswith("ip/timer/1.0.0/")
    assert result(root, p, "project.yaml").count("ip/uart/1.0.0") == 2  # different module: old sources are KEPT (still listed)
    validated(p, m, proj)
    assert p.validation.delta["instances"]["removed"] == 0


def test_changed_widths_need_review(env, tmp_path):
    """1.2.0 widens s_apb_paddr (manifest and RTL agree): the connection `reg_addr` [11:0] must not be carried silently."""
    import shutil
    cat_dir = tmp_path / "cat"
    shutil.copytree(CATALOG / "uart", cat_dir)
    new = cat_dir / "1.2.0"
    shutil.copytree(cat_dir / "1.0.0", new)
    (new / "ip.yaml").write_text((new / "ip.yaml").read_text().replace("version: 1.0.0", "version: 1.2.0")
                                 .replace("name: s_apb_paddr, direction: input, width: 12", "name: s_apb_paddr, direction: input, width: 16"))
    (new / "rtl" / "uart_top.sv").write_text((new / "rtl" / "uart_top.sv").read_text().replace("[11:0]", "[15:0]"))
    from socrtl.services.ip_service import load_manifest, verify_manifest
    assert verify_manifest(load_manifest(new)) == []  # the new IP itself is consistent
    root, proj, m, _ = env
    p = TransformationEngine(m, root, proj, IPCatalog.scan([cat_dir])).plan([ChangeIPVersion(instance="top.u_uart", version="1.2.0")])
    assert p.rejected and "s_apb_paddr is 12 bit(s) but uart@1.2.0.s_apb_paddr is 16" in reasons(p) and "reconnect it explicitly" in reasons(p)
    assert p.edits == [] and p.creates == []


def test_a_same_module_swap_is_ambiguous_when_another_instance_uses_the_module(env, store):
    root, proj, m, cat = env
    second = {k: v for k, v in CONNS.items() if k not in ("tx", "irq", "s_apb_prdata", "s_apb_pready")}
    add = TransformationEngine(m, root, proj, cat).plan([uart(instance_name="u_uart2", version="1.0.0", connections=second)])
    assert add.status == "PLANNED", reasons(add)
    validated(add, m, proj)
    apply_change_set(add, root)
    proj2 = load_project(root / "project.yaml")
    m2 = CompilationManager(store).compile_project(proj2).model
    p = TransformationEngine(m2, root, proj2, cat).plan([ChangeIPVersion(instance="top.u_uart", version="1.1.0")])
    assert p.rejected and "used by 1 other instance(s)" in reasons(p) and p.edits == []


def test_ordered_connections_cannot_be_migrated(env, store):
    root, proj, m, cat = env
    f = root / "rtl" / "top.sv"
    txt = f.read_bytes().decode()
    start = txt.index("uart_top")
    f.write_bytes((txt[:start] + "uart_top #(.DATA_WIDTH(8)) u_uart (clk, rst_n, rx_pin);\nendmodule\n").encode())
    proj2 = load_project(root / "project.yaml")
    m2 = CompilationManager(store).compile_project(proj2).model
    assert m2.compilation.status.value == "ok"
    p = TransformationEngine(m2, root, proj2, cat).plan([ChangeIPVersion(instance="top.u_uart", version="1.1.0")])
    assert p.rejected and "ordered connections" in reasons(p)


# ------------------------------------------------------------------------- CLI
def test_cli_change_ip_version_and_replace_ip(env, tmp_path):
    root, proj, m, cat = env
    db = tmp_path / "d.db"
    assert runner.invoke(cli, ["compile", str(root / "project.yaml"), "--db", str(db)]).exit_code == 0
    common = ["--db", str(db), "--project", str(root / "project.yaml"), "--catalog", str(CATALOG / "uart"),
              "--catalog", str(CATALOG / "timer")]
    r = runner.invoke(cli, ["edit", "change-ip-version", "--instance", "top.u_uart", "--to-version", "2.0.0",
                            "--out", str(tmp_path / "cs"), *common])
    assert r.exit_code == 0, r.output
    for needle in ("migration uart@1.0.0 -> uart@2.0.0", "carry .rx(rx_pin) -> .rxd", "tie new input .clk_en(1'b1)", "PASS"):
        assert needle in r.stdout, needle
    bad = runner.invoke(cli, ["edit", "replace-ip", "--instance", "top.u_uart", "--ip", "timer",
                              "--out", str(tmp_path / "c2"), *common])
    assert bad.exit_code == 2 and "no counterpart in timer@1.0.0" in bad.stdout
    assert PROJECT  # shared fixtures stay importable
