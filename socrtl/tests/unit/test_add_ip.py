"""Phase K: add_ip (vendoring, project.yaml registration, instance insertion, manifest-driven connections)."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.ip_service import IPCatalog
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service import AddIP, AddSignal, TransformationEngine
from socrtl.services.validation_service import apply_change_set, replay, validate_plan, write_change_set
from socrtl.source.patch_engine import apply_patch

warnings.filterwarnings("ignore", category=DeprecationWarning)

CATALOG = Path(__file__).parents[1] / "ip_catalog"
runner = CliRunner()

TOP = """\
module top (
    input logic clk,
    input logic rst_n,
    input logic rx_pin,
    output logic tx_pin,
    input logic reg_sel, reg_en, reg_wr,
    input logic [11:0] reg_addr,
    input logic [31:0] reg_wdata,
    output logic [31:0] reg_rdata,
    output logic reg_ready,
    output logic irq_uart
);
    logic spare;
endmodule
"""
PROJECT = """\
schema_version: "1.0"
project:
  name: p
  top: top
sources:
  - language: systemverilog
    files:
      - rtl/top.sv   # the design
"""
APB = {"s_apb_psel": "reg_sel", "s_apb_penable": "reg_en", "s_apb_pwrite": "reg_wr", "s_apb_paddr": "reg_addr",
       "s_apb_pwdata": "reg_wdata", "s_apb_prdata": "reg_rdata", "s_apb_pready": "reg_ready"}
UART = {"clk": "clk", "rst_n": "rst_n", "rx": "rx_pin", "tx": "tx_pin", "irq": "irq_uart", **APB}


def make(tmp_path: Path, project: str = PROJECT, top: str = TOP):
    root = tmp_path / "proj"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "top.sv").write_bytes(top.encode())
    (root / "project.yaml").write_bytes(project.encode())
    return root


@pytest.fixture
def env(tmp_path, store):
    root = make(tmp_path)
    proj = load_project(root / "project.yaml")
    model = CompilationManager(store).compile_project(proj).model
    assert model.compilation.status.value == "ok"
    cat = IPCatalog.scan([CATALOG / "uart", CATALOG / "timer"])
    return root, proj, model, cat


def plan(env, *ops):
    root, proj, model, cat = env
    return TransformationEngine(model, root, proj, cat).plan(list(ops))


def uart(**kw):
    base = dict(ip="uart", version="1.0.0", parent="top", instance_name="u_uart", connections=dict(UART))
    base.update(kw)
    return AddIP(**base)


def reasons(p) -> str:
    return " | ".join(f"{c.id}: {c.detail}" for c in p.failures())


def result(root, p, rel):
    def read(r):
        return (root / r).read_bytes()
    return apply_patch(p.patch, read)[rel].decode()


# ------------------------------------------------------------------------ the plan
def test_plan_creates_files_edits_project_yaml_and_inserts_the_instance(env):
    root, *_ = env
    p = plan(env, uart(parameters={"DATA_WIDTH": 8}))
    assert p.status == "PLANNED", reasons(p)
    assert p.files_affected == ["ip/uart/1.0.0/ip.yaml", "ip/uart/1.0.0/rtl/uart_top.sv", "project.yaml", "rtl/top.sv"]
    assert [c.file for c in p.creates] == ["ip/uart/1.0.0/ip.yaml", "ip/uart/1.0.0/rtl/uart_top.sv"]
    assert p.original_hashes["ip/uart/1.0.0/ip.yaml"] == "absent" and p.original_hashes["rtl/top.sv"] != "absent"
    # the vendored RTL is byte-identical to the catalog's
    assert result(root, p, "ip/uart/1.0.0/rtl/uart_top.sv").encode() == (CATALOG / "uart/1.0.0/rtl/uart_top.sv").read_bytes()
    # project.yaml: only additions, the author's comment survives
    assert result(root, p, "project.yaml") == PROJECT + (
        "  - language: systemverilog\n    files:\n      - ip/uart/1.0.0/rtl/uart_top.sv\n\n"
        "ip:\n  manifests:\n    - ip/uart/1.0.0/ip.yaml\n")
    assert "- rtl/top.sv   # the design\n" in result(root, p, "project.yaml")
    top = result(root, p, "rtl/top.sv")
    assert top == TOP.replace("    logic spare;\nendmodule\n", """\
    logic spare;

    uart_top #(.DATA_WIDTH(8)) u_uart (
        .clk(clk),
        .rst_n(rst_n),
        .rx(rx_pin),
        .tx(tx_pin),
        .s_apb_psel(reg_sel),
        .s_apb_penable(reg_en),
        .s_apb_pwrite(reg_wr),
        .s_apb_paddr(reg_addr),
        .s_apb_pwdata(reg_wdata),
        .s_apb_prdata(reg_rdata),
        .s_apb_pready(reg_ready),
        .scan_mode(1'b0),
        .irq(irq_uart)
    );
endmodule
""")
    (ia,) = p.report["ips_added"]
    assert ia["tied_to_manifest_defaults"] == {"scan_mode": "1'b0"} and ia["unconnected_outputs"] == []
    assert ia["files_created"] == ["ip/uart/1.0.0/rtl/uart_top.sv", "ip/uart/1.0.0/ip.yaml"] and ia["destination"] == "ip/uart/1.0.0"
    assert "diff --git a/ip/uart/1.0.0/rtl/uart_top.sv" in p.patch and "new file mode 100644" in p.patch


def test_validate_apply_recompile_and_replay(env, tmp_path, store):
    root, proj, model, cat = env
    p = plan(env, uart(parameters={"DATA_WIDTH": 8}))
    p.validation = validate_plan(p, model, proj)
    assert p.validation.passed, (p.validation.semantic_failures, p.validation.unexpected_changes, p.validation.new_errors)
    p.status = "VALIDATED"
    assert p.validation.delta["instances"]["added"] == 1
    cs = write_change_set(p, tmp_path / "cs")
    assert replay(p, model, root, proj, cat) == []

    before = {f.name: f.read_bytes() for f in root.rglob("*") if f.is_file()}
    written = apply_change_set(p, root)
    assert written == p.files_affected
    assert (root / "ip/uart/1.0.0/rtl/uart_top.sv").is_file() and "rtl/top.sv" in written
    assert before["top.sv"] != (root / "rtl/top.sv").read_bytes()

    out = CompilationManager(store).compile_project(load_project(root / "project.yaml"))
    m = out.model
    assert m.compilation.status.value == "ok" and m.snapshot_id == p.validation.result_snapshot
    g = next(x for x in m.interface_groups if x.instance_id.endswith("top.u_uart") and x.name == "apb")
    assert g.source == "IP_MANIFEST" and g.protocol == "APB" and g.role == "slave"  # the manifest took effect
    assert not [f for f in m.check_findings if f.severity.value == "error"]
    # applying again is refused: the files it would create exist now
    with pytest.raises(Exception, match="now exists|changed since"):
        apply_change_set(p, root)
    assert cs.is_dir()


def test_a_second_instance_reuses_the_vendored_module_without_new_files(env, store):
    root, proj, model, cat = env
    p = plan(env, uart())
    p.validation = validate_plan(p, model, proj)
    p.status = "VALIDATED"
    apply_change_set(p, root)
    proj2 = load_project(root / "project.yaml")
    m2 = CompilationManager(store).compile_project(proj2).model
    two = TransformationEngine(m2, root, proj2, cat).plan([AddIP(
        ip="uart", version="1.0.0", parent="top", instance_name="u_uart2",
        connections={"clk": "clk", "rst_n": "rst_n", "rx": "spare", "s_apb_psel": "reg_sel", "s_apb_penable": "reg_en",
                     "s_apb_pwrite": "reg_wr", "s_apb_paddr": "reg_addr", "s_apb_pwdata": "reg_wdata"})])
    # `spare` is undriven and tx etc. are open: allowed; but the module must not be vendored twice
    assert two.status == "PLANNED", reasons(two)
    assert two.creates == [] and two.files_affected == ["rtl/top.sv"]
    assert "already in the design" in two.report["summary"][0]
    assert two.report["ips_added"][0]["unconnected_outputs"] == ["tx", "s_apb_prdata", "s_apb_pready", "irq"]


# ---------------------------------------------------------------- manifest-driven connections
def test_missing_inputs_are_listed_and_clocks_resets_are_never_tied(env):
    conns = {k: v for k, v in UART.items() if k not in ("clk", "rx", "s_apb_paddr")}
    p = plan(env, uart(connections=conns))
    assert p.rejected
    r = reasons(p)
    assert "input(s) without a connection" in r and "clk (clock)" in r and "rx (input)" in r and "s_apb_paddr" in r
    assert "scan_mode" not in r  # optional with a manifest tie: handled, not an error
    assert p.edits == [] and p.creates == [] and p.patch == ""


def test_leave_open_places_the_ip_with_nothing_connected(env):
    # the GUI places an IP first and connects it afterwards: nothing given -> inputs left open, the plan validates
    root, proj, model, cat = env
    p = plan(env, uart(connections={}, leave_open=True))
    assert p.status == "PLANNED", reasons(p)
    ia = p.report["ips_added"][0]
    assert {"clk", "rst_n", "rx"} <= set(ia["open_inputs"]) and "scan_mode" not in ia["open_inputs"]   # a manifest tie still applies
    assert "left open (connect next): clk" in " ".join(p.report["summary"])
    p.validation = validate_plan(p, model, proj)
    assert p.validation.passed, (p.validation.semantic_failures, p.validation.unexpected_changes, p.validation.new_errors)


def test_manifest_tie_values_apply_only_to_inputs_that_declare_them(env):
    p = plan(env, uart(version="2.0.0", connections={**UART, "rxd": "rx_pin", "txd": "tx_pin", "rx": "rx_pin", "tx": "tx_pin"}))
    assert p.rejected and "unknown port 'rx'" in reasons(p)  # 2.0.0 renamed rx/tx
    conns = {k: v for k, v in UART.items() if k not in ("rx", "tx")}
    ok = plan(env, uart(version="2.0.0", connections={**conns, "rxd": "rx_pin", "txd": "tx_pin"}))
    assert ok.status == "PLANNED", reasons(ok)
    assert ok.report["ips_added"][0]["tied_to_manifest_defaults"] == {"clk_en": "1'b1", "scan_mode": "1'b0"}
    assert ".clk_en(1'b1)" in result(env[0], ok, "rtl/top.sv")


def test_version_selection_and_open_outputs(env):
    conns = {k: v for k, v in UART.items()}
    p = plan(env, uart(version="1.x", connections=conns))
    assert p.status == "PLANNED" and p.report["ips_added"][0]["ip"] == "uart@1.1.0"
    assert p.report["ips_added"][0]["unconnected_outputs"] == ["rts"]
    assert ".rts()" in result(env[0], p, "rtl/top.sv")
    latest = plan(env, uart(version=None, connections=conns))
    assert latest.rejected  # 2.0.0 is the newest: its ports differ


def test_connection_errors_name_the_problem(env):
    cases = [
        ({"connections": {**UART, "nope": "clk"}}, "unknown port 'nope'"),
        ({"connections": {**UART, "rx": "does_not_exist"}}, "unknown source"),
        ({"connections": {**UART, "s_apb_paddr": "reg_wdata"}}, "32 bit(s) but uart.s_apb_paddr is 12"),
        ({"connections": {**UART, "tx": "rx_pin"}}, "can only drive a net, variable or output port"),
        ({"connections": {**UART, "tx": "1'b0"}}, "can only drive a net"),
        ({"connections": {**UART, "irq": "reg_ready"}}, "multiple drivers"),
        ({"connections": {**UART, "s_apb_prdata": "reg_rdata[7:0]"}}, "8 bit(s)"),
        ({"instance_name": "spare"}, "already exists"),
        ({"instance_name": "module"}, "reserved"),
        ({"parent": "top.nope"}, "unknown instance"),
        ({"ip": "uar"}, "Did you mean: uart"),
        ({"version": "9.x"}, "no version matching"),
        ({"parameters": {"DATA_WIDTH": 99}}, "outside the allowed range"),
        ({"parameters": {"DATA_WIDTH": "abc"}}, "is an int"),
        ({"parameters": {"WIDE": 1}}, "unknown parameter 'WIDE'"),
        ({"destination": "../outside"}, "relative path inside the project"),
    ]
    for kw, needle in cases:
        p = plan(env, uart(**kw))
        assert p.rejected and needle in reasons(p), (kw, reasons(p))
        assert p.edits == [] and p.creates == [] and p.patch == ""


def test_an_output_cannot_drive_a_net_that_something_else_drives(env):
    top = TOP.replace("    logic spare;", "    logic spare;\n    assign spare = rx_pin;")
    root = make(env[0].parent / "other", top=top)
    proj = load_project(root / "project.yaml")
    with SnapshotStore(":memory:") as st:
        m = CompilationManager(st).compile_project(proj).model
        p = TransformationEngine(m, root, proj, env[3]).plan([uart(connections={**UART, "irq": "spare"})])
    assert p.rejected and "already driven" in reasons(p)


# --------------------------------------------------------------------------- destination & modules
def test_a_clashing_module_or_file_is_refused(env, tmp_path, store):
    root, proj, model, cat = env
    (root / "ip" / "uart" / "1.0.0").mkdir(parents=True)
    (root / "ip/uart/1.0.0/ip.yaml").write_text("taken")
    p = plan(env, uart())
    assert p.rejected and "already exists" in reasons(p)
    # a different design module with the IP's module name
    top2 = TOP + "module uart_top(input logic x); endmodule\n"
    root2 = make(tmp_path / "two", top=top2)
    proj2 = load_project(root2 / "project.yaml")
    with SnapshotStore(":memory:") as st:
        m2 = CompilationManager(st).compile_project(proj2).model
        q = TransformationEngine(m2, root2, proj2, cat).plan([uart()])
    assert q.rejected and "module 'uart_top' already exists" in reasons(q)


def test_parent_must_be_a_single_instance_module(tmp_path, store):
    files = {"leaf.sv": "module leaf (input logic clk, input logic rst_n);\nendmodule\n",
             "top.sv": "module top (input logic clk, input logic rst_n);\n    leaf a (.clk(clk), .rst_n(rst_n));\n"
                       "    leaf b (.clk(clk), .rst_n(rst_n));\nendmodule\n"}
    root = tmp_path / "p"
    root.mkdir()
    for n, t in files.items():
        (root / n).write_text(t)
    (root / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: p, top: top}\nsources:\n  - language: systemverilog\n    files:\n      - leaf.sv\n      - top.sv\n')
    proj = load_project(root / "project.yaml")
    m = CompilationManager(store).compile_project(proj).model
    cat = IPCatalog.scan([CATALOG / "timer"])
    p = TransformationEngine(m, root, proj, cat).plan([AddIP(
        ip="timer", parent="top.a", instance_name="t", connections={"clk": "clk", "rst_n": "rst_n", "enable": "1'b1"})])
    assert p.rejected
    assert "module 'leaf'" in reasons(p) and "2 times" in reasons(p)


# ----------------------------------------------------------------------------- project.yaml layouts
@pytest.mark.parametrize("project, needle", [
    (PROJECT + "ip:\n  catalogs: [x]\n", None),                      # `ip` without manifests: add the key
    (PROJECT + "ip:\n  manifests:\n    - other/ip.yaml\n", None),     # existing manifests list: append
])
def test_existing_ip_sections_are_extended_in_place(tmp_path, store, project, needle):
    root = make(tmp_path, project.replace("catalogs: [x]", f"catalogs: [{CATALOG.as_posix()}/uart]") if "catalogs" in project else
                project.replace("other/ip.yaml", "ip/uart/1.0.0/ip.yaml") if False else project)
    # the extra manifest path must exist for the project to load
    (root / "other").mkdir(exist_ok=True)
    (root / "other" / "ip.yaml").write_text(yaml.safe_dump(yaml.safe_load((CATALOG / "timer/1.0.0/ip.yaml").read_text())
                                                          | {"files": ["t.sv"]}))
    (root / "other" / "t.sv").write_text((CATALOG / "timer/1.0.0/rtl/timer_top.sv").read_text())
    proj = load_project(root / "project.yaml")
    m = CompilationManager(store).compile_project(proj).model
    p = TransformationEngine(m, root, proj, IPCatalog.scan([CATALOG / "uart"])).plan([uart()])
    assert p.status == "PLANNED", reasons(p)
    new = result(root, p, "project.yaml")
    doc = yaml.safe_load(new)
    assert doc["ip"]["manifests"][-1] == "ip/uart/1.0.0/ip.yaml" and doc["sources"][-1]["files"] == ["ip/uart/1.0.0/rtl/uart_top.sv"]
    assert new.count("\nip:") == 1  # never a second `ip:` key
    p.validation = validate_plan(p, m, proj)
    assert p.validation.passed, (p.validation.semantic_failures, p.validation.unexpected_changes)


def test_flow_style_sources_and_a_stale_manifest_are_refused(env, tmp_path, store):
    root = make(tmp_path / "flow", project=PROJECT.replace("    files:\n      - rtl/top.sv   # the design\n", "    files: [rtl/top.sv]\n")
                .replace("sources:\n  - language: systemverilog\n    files: [rtl/top.sv]\n", "sources: [{language: systemverilog, files: [rtl/top.sv]}]\n"))
    proj = load_project(root / "project.yaml")
    with SnapshotStore(":memory:") as st:
        m = CompilationManager(st).compile_project(proj).model
        p = TransformationEngine(m, root, proj, env[3]).plan([uart()])
    assert p.rejected and "flow style" in reasons(p)
    r0, proj0, m0, cat0 = env  # project.yaml edited after the compile
    (r0 / "project.yaml").write_text(PROJECT + "# touched\n")
    q = TransformationEngine(m0, r0, proj0, cat0).plan([uart()])
    assert q.rejected and "changed after the last compile" in reasons(q)


def test_one_new_ip_per_plan_and_atomicity(env):
    p = plan(env, uart(), AddIP(ip="timer", parent="top", instance_name="t0",
                                connections={"clk": "clk", "rst_n": "rst_n"}))
    assert p.rejected and "cannot share one plan" in reasons(p)
    q = plan(env, AddSignal(module="top", name="ok_sig"), uart(instance_name="spare"))
    assert q.rejected and q.creates == [] and q.edits == []


def test_a_catalog_is_required(tmp_path, store):
    root = make(tmp_path)
    proj = load_project(root / "project.yaml")
    m = CompilationManager(store).compile_project(proj).model
    p = TransformationEngine(m, root, proj).plan([uart()])
    assert p.rejected and "no IP catalog" in reasons(p)
    q = TransformationEngine(m, root).plan([uart()])
    assert q.rejected and "needs the project" in reasons(q)


# ------------------------------------------------------------------------------------------ CLI
def test_cli_add_ip_end_to_end(tmp_path):
    root = make(tmp_path)
    db = tmp_path / "d.db"
    r = runner.invoke(cli, ["compile", str(root / "project.yaml"), "--db", str(db)])
    assert r.exit_code == 0, r.output
    args = ["edit", "add-ip", "--ip", "uart", "--parent", "top", "--name", "u_uart", "--ip-version", "1.0.0",
            "--param", "DATA_WIDTH=8", "--db", str(db), "--project", str(root / "project.yaml"),
            "--catalog", str(CATALOG / "uart"), "--out", str(tmp_path / "cs")]
    for k, v in UART.items():
        args += ["--connect", f"{k}={v}"]
    r = runner.invoke(cli, args)
    assert r.exit_code == 0, r.output
    for needle in ("IP uart@1.0.0 as top.u_uart", "file created : ip/uart/1.0.0/rtl/uart_top.sv",
                   "connection   : .scan_mode(1'b0)  (tied to the manifest default)", "PASS", "new file(s)"):
        assert needle in r.stdout, needle
    assert runner.invoke(cli, ["replay", str(tmp_path / "cs"), "--db", str(db), "--project", str(root / "project.yaml"),
                               "--catalog", str(CATALOG / "uart")]).exit_code == 0
    assert not (root / "ip").exists()  # nothing written until apply
    r = runner.invoke(cli, ["apply", str(tmp_path / "cs"), "--project-root", str(root), "--yes", "--db", str(db)])
    assert r.exit_code == 0 and (root / "ip/uart/1.0.0/ip.yaml").is_file()
    bad = runner.invoke(cli, ["edit", "add-ip", "--ip", "uart", "--parent", "top", "--name", "x", "--connect", "oops",
                              "--db", str(db), "--project", str(root / "project.yaml"), "--out", str(tmp_path / "c2")])
    assert bad.exit_code == 2 and "NAME=VALUE" in bad.output


def test_api_plans_add_ip_with_the_project_catalog(tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    root = make(tmp_path, PROJECT + f"ip:\n  catalogs: [{(CATALOG / 'uart').as_posix()}]\n")
    db = tmp_path / "w" / "d.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    body = {"operations": [{"operation": "add_ip", "ip": "uart", "version": "1.0.0", "parent": "top",
                            "instance_name": "u_uart", "connections": UART}]}
    plan_ = c.post("/api/edit/plan", json=body).json()
    assert plan_["status"] == "VALIDATED", plan_.get("preconditions")
    assert plan_["report"]["ips_added"][0]["instance"] == "top.u_uart" and len(plan_["creates"]) == 2
    assert not (root / "ip").exists()
    ok = c.post("/api/edit/apply", json={"plan_id": plan_["plan_id"], "confirm": True})
    assert ok.status_code == 200 and (root / "ip/uart/1.0.0/rtl/uart_top.sv").is_file()
    assert json.loads((db.parent / "changes" / plan_["plan_id"] / "change-plan.json").read_text())["creates"]
