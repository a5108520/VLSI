"""project new / init, and growing the IP catalog: ip new / import / add / register-catalog."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.ip_service import IPCatalog, IPError, import_ip, load_manifest, scaffold_ip, verify_manifest
from socrtl.services.project_service import ProjectError, init_project, load_project, new_project
from socrtl.services.transformation_service import AddIP, TransformationEngine
from socrtl.services.validation_service import validate_plan

warnings.filterwarnings("ignore", category=DeprecationWarning)
CATALOG = Path(__file__).parents[1] / "ip_catalog"
UART_RTL = CATALOG / "uart" / "1.0.0" / "rtl" / "uart_top.sv"
runner = CliRunner()


def run(*args, ok=0):
    r = runner.invoke(cli, [str(a) for a in args])
    assert r.exit_code == ok, f"{args} -> {r.exit_code}\n{r.output}"
    return r.stdout


# ----------------------------------------------------------------------------------- projects
def test_project_new_has_the_documented_layout_and_compiles(tmp_path, store):
    p = new_project(tmp_path / "soc", "soc", "soc_top")
    root = p.parent
    for rel in ("project.yaml", "filelists/rtl.f", "rtl/soc_top.sv", "catalog/.gitkeep", "ip/.gitkeep", "README.md"):
        assert (root / rel).is_file(), rel
    proj = load_project(p)
    assert proj.top == "soc_top" and [c.name for c in proj.ip_catalogs] == ["catalog"]
    assert [s.path.name for s in proj.sources] == ["soc_top.sv"]
    assert CompilationManager(store).compile_project(proj).model.compilation.status.value == "ok"
    with pytest.raises(ProjectError, match="not empty"):
        new_project(root, "x", "top")
    with pytest.raises(ProjectError, match="not a valid module name"):
        new_project(tmp_path / "bad", "x", "1bad")


def test_project_new_without_the_example_leaves_an_empty_filelist(tmp_path):
    p = new_project(tmp_path / "e", "e", "top", example=False)
    assert not list((p.parent / "rtl").iterdir())
    with pytest.raises(ProjectError, match="no source files"):  # fill filelists/rtl.f first
        load_project(p)
    r = runner.invoke(cli, ["compile", str(p), "--db", str(tmp_path / "d.db")])
    assert r.exit_code == 2 and "no source files" in r.output and "Traceback" not in r.output


def test_project_init_wraps_an_existing_simulator_filelist(tmp_path, store):
    (tmp_path / "rtl").mkdir()
    (tmp_path / "rtl" / "t.sv").write_text("module t; endmodule\n")
    (tmp_path / "sim.f").write_text("-sv\n+define+X\n-timescale 1ns/1ps\nrtl/t.sv\n")
    p = init_project(tmp_path, "w", "t", tmp_path / "sim.f")
    assert "filelist: sim.f" in p.read_text()
    proj = load_project(p)
    assert proj.defines == {"X": None} and len(proj.notes) == 2
    assert CompilationManager(store).compile_project(proj).model.compilation.status.value == "ok"
    with pytest.raises(ProjectError, match="already exists"):
        init_project(tmp_path, "w", "t", tmp_path / "sim.f")
    with pytest.raises(ProjectError, match="filelist not found"):
        init_project(tmp_path / "x", "w", "t", tmp_path / "nope.f")


def test_cli_project_commands(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run("project", "new", "demo", "--top", "soc_top")
    assert "created demo" in out and (tmp_path / "demo" / "project.yaml").is_file()
    run("project", "new", "demo", ok=2)  # not empty
    monkeypatch.chdir(tmp_path / "demo")
    assert "OK:" in run("compile", "project.yaml")
    (tmp_path / "l.f").write_text("demo/rtl/soc_top.sv\n")
    monkeypatch.chdir(tmp_path)
    assert "created" in run("project", "init", "l.f", "--top", "soc_top", "--dir", tmp_path / "w")
    assert (tmp_path / "w" / "project.yaml").is_file()
    # init creates the directory if needed and only writes project.yaml


# ------------------------------------------------------------------------------------------ IP
def test_scaffolded_ip_is_valid_and_verifies(tmp_path):
    d = scaffold_ip(tmp_path / "blk", "blk", "blk_top", "0.3.0", vendor="me")
    lm = load_manifest(d)
    assert lm.manifest.key == "blk@0.3.0" and lm.manifest.ip.vendor == "me"
    assert verify_manifest(lm) == []
    with pytest.raises(IPError, match="not empty"):
        scaffold_ip(d, "blk", "blk_top")
    with pytest.raises(IPError, match="not a valid IP name"):
        scaffold_ip(tmp_path / "x", "1bad", "m")
    with pytest.raises(IPError, match="not a version"):
        scaffold_ip(tmp_path / "y", "ok", "m", "v1")


def test_import_infers_a_manifest_that_verifies(tmp_path):
    lm, issues = import_ip([UART_RTL], "uart_top", "myuart", "0.1.0", tmp_path / "out")
    m = lm.manifest
    assert not [i for i in issues if i.severity == "error"]
    assert [p.name for p in m.parameters] == ["DATA_WIDTH"] and m.parameters[0].default == 8
    port = {p.name: p for p in m.ports}
    assert port["clk"].role == "clock" and port["rst_n"].role == "reset" and port["scan_mode"].role == "dft"
    assert port["irq"].role == "interrupt" and port["s_apb_paddr"].width == 12
    assert [(i.name, i.protocol, i.role, i.prefix) for i in m.interfaces] == [("s_apb", "APB", "slave", "s_apb_")]
    req = {r.port: r for r in m.required_connections}
    assert req["clk"].kind == "clock" and not req["clk"].optional
    assert req["rst_n"].kind == "reset" and req["rst_n"].polarity == "active_low"
    assert req["scan_mode"].optional and req["scan_mode"].tie == "1'b0"       # DFT inputs: optional + safe tie
    assert req["irq"].optional and "tx" not in req                            # outputs: only interrupts listed
    assert req["rx"].kind == "signal" and not req["rx"].optional              # plain inputs must be connected
    assert (tmp_path / "out" / "rtl" / "uart_top.sv").read_bytes() == UART_RTL.read_bytes()
    assert (tmp_path / "out" / "ip.yaml").read_text().startswith("# Generated by `socbuilder ip import`")


def test_import_refusals(tmp_path):
    with pytest.raises(IPError, match="not found"):
        import_ip([tmp_path / "nope.sv"], "m", "x", "1.0.0", tmp_path / "o1")
    with pytest.raises(IPError, match="does not compile as module .no_such_module."):
        import_ip([UART_RTL], "no_such_module", "x", "1.0.0", tmp_path / "o2")
    bad = tmp_path / "bad.sv"
    bad.write_text("module m (input logic a;\nendmodule\n")
    with pytest.raises(IPError, match="does not compile"):
        import_ip([bad], "m", "x", "1.0.0", tmp_path / "o3")
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "x").write_text("")
    with pytest.raises(IPError, match="not empty"):
        import_ip([UART_RTL], "uart_top", "x", "1.0.0", tmp_path / "full")
    assert not (tmp_path / "o2").exists() and not (tmp_path / "o3").exists()  # nothing left behind on failure
    a, b = tmp_path / "a" / "same.sv", tmp_path / "b" / "same.sv"
    for f in (a, b):
        f.parent.mkdir()
        f.write_text("module same; endmodule\n")
    with pytest.raises(IPError, match="two RTL files are called same.sv"):
        import_ip([a, b], "same", "x", "1.0.0", tmp_path / "o4")


def test_a_user_made_ip_goes_all_the_way_into_a_design(tmp_path, store):
    """import -> catalog -> project registers the catalog -> add_ip -> validated: no hand-written manifest."""
    cat = tmp_path / "catalog"
    out = run("ip", "import", UART_RTL, "--module", "uart_top", "--name", "myuart", "--version", "0.1.0", "--catalog", cat)
    assert "created myuart@0.1.0" in out and "1 interface(s) [APB]" in out and "REVIEW" in out
    assert IPCatalog.scan([cat]).get("myuart").manifest.ip.version == "0.1.0"

    root = new_project(tmp_path / "soc", "soc", "soc_top", example=False).parent
    (root / "rtl" / "soc_top.sv").write_text(
        "module soc_top (input logic clk, input logic rst_n, input logic rx_pin, output logic tx_pin,\n"
        "  input logic ps, input logic pe, input logic pw, input logic [11:0] pa, input logic [31:0] pd,\n"
        "  output logic [31:0] pr, output logic prdy, output logic irq);\nendmodule\n")
    (root / "filelists" / "rtl.f").write_text("rtl/soc_top.sv\n")
    # register the user's catalog with the project (comments / layout of project.yaml survive)
    before = (root / "project.yaml").read_text()
    out = run("ip", "register-catalog", cat, "--project", root / "project.yaml")
    assert "added catalog" in out
    doc = yaml.safe_load((root / "project.yaml").read_text())
    assert doc["ip"]["catalogs"][0] == "catalog" and len(doc["ip"]["catalogs"]) == 2
    assert "already a catalog" in run("ip", "register-catalog", cat, "--project", root / "project.yaml")
    assert before.splitlines()[0] in (root / "project.yaml").read_text()

    proj = load_project(root / "project.yaml")
    model = CompilationManager(store).compile_project(proj).model
    assert model.compilation.status.value == "ok"
    ops = [AddIP(ip="myuart", version="0.1.0", parent="soc_top", instance_name="u_uart",
                 connections={"clk": "clk", "rst_n": "rst_n", "rx": "rx_pin", "tx": "tx_pin", "irq": "irq",
                              "s_apb_psel": "ps", "s_apb_penable": "pe", "s_apb_pwrite": "pw", "s_apb_paddr": "pa",
                              "s_apb_pwdata": "pd", "s_apb_prdata": "pr", "s_apb_pready": "prdy"})]
    plan = TransformationEngine(model, root, proj).plan(ops)
    assert plan.status == "PLANNED", [c.detail for c in plan.failures()]
    v = validate_plan(plan, model, proj)
    assert v.passed, (v.semantic_failures, v.unexpected_changes, v.new_errors)


def test_ip_add_verifies_then_copies_and_refuses_duplicates(tmp_path):
    ip = scaffold_ip(tmp_path / "work" / "blk", "blk", "blk_top", "1.0.0")
    cat = tmp_path / "cat"
    out = run("ip", "add", ip, "--catalog", cat)
    assert "added to the catalog" in out and (cat / "blk" / "1.0.0" / "ip.yaml").is_file()
    assert (cat / "blk" / "1.0.0" / "rtl" / "blk_top.sv").is_file()
    again = runner.invoke(cli, ["ip", "add", str(ip), "--catalog", str(cat)])
    assert again.exit_code == 1 and "already in" in again.output
    # an IP whose manifest lies about its RTL is not added
    bad = tmp_path / "bad"
    scaffold_ip(bad, "lie", "lie_top")
    doc = yaml.safe_load((bad / "ip.yaml").read_text())
    next(p for p in doc["ports"] if p["name"] == "done")["direction"] = "input"  # the RTL says output
    (bad / "ip.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    r = runner.invoke(cli, ["ip", "add", str(bad), "--catalog", str(cat)])
    assert r.exit_code == 1 and "IPV003" in r.output and not (cat / "lie").exists()


def test_ip_add_uses_the_projects_first_catalog_by_default(tmp_path, monkeypatch):
    p = new_project(tmp_path / "soc", "soc", "soc_top")
    monkeypatch.chdir(p.parent)
    monkeypatch.delenv("SOCBUILDER_IP_PATH", raising=False)
    ip = scaffold_ip(tmp_path / "w" / "blk", "blk", "blk_top")
    run("ip", "add", ip)
    assert (p.parent / "catalog" / "blk" / "1.0.0" / "ip.yaml").is_file()
    assert "blk" in run("ip", "list")


def test_register_catalog_errors(tmp_path, monkeypatch):
    p = new_project(tmp_path / "soc", "soc", "soc_top")
    monkeypatch.chdir(p.parent)
    assert runner.invoke(cli, ["ip", "register-catalog", "nope"]).exit_code == 2
    (tmp_path / "x").mkdir()
    assert runner.invoke(cli, ["ip", "register-catalog", str(tmp_path / "x"), "--project", "missing.yaml"]).exit_code == 2
    again = run("ip", "register-catalog", "catalog")
    assert "already a catalog" in again


# ----------------------------------------------------------------------------------- New IP wizard (GUI / REST)
def test_new_ip_wizard_previews_edits_and_creates_an_ip_from_a_design_module(tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    from socrtl.model.persistence import SnapshotStore
    root = tmp_path / "proj"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "leaf.sv").write_text("module leaf (input logic clk, input logic [3:0] d, output logic [3:0] q);\n"
                                          "  always_ff @(posedge clk) q <= d;\nendmodule\n")
    (root / "rtl" / "blk.sv").write_text("module blk #(parameter int W = 4) (input logic clk, input logic rst_n,\n"
                                         "  input logic [3:0] din, output logic [3:0] dout);\n"
                                         "  leaf u_leaf (.clk(clk), .d(din), .q(dout));\nendmodule\n")
    (root / "rtl" / "top.sv").write_text("module top (input logic clk, input logic rst_n, input logic [3:0] a, output logic [3:0] y);\n"
                                         "  blk u_blk (.clk(clk), .rst_n(rst_n), .din(a), .dout(y));\nendmodule\n")
    (root / "project.yaml").write_text("schema_version: '1.0'\nproject: {name: p, top: top}\n"
                                       "sources:\n  - language: systemverilog\n    files: [rtl/leaf.sv, rtl/blk.sv, rtl/top.sv]\n")
    db = tmp_path / "w" / "d.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))

    ctx = c.get("/api/ip/new/context").json()
    assert ctx["catalogs"] == [] and ctx["default_catalog"] == "catalog" and {"top", "blk", "leaf"} <= set(ctx["modules"])
    files = c.get("/api/ip/new/module-files", params={"module": "blk"}).json()["files"]
    assert files == ["rtl/blk.sv", "rtl/leaf.sv"]                          # the module first, then what it instantiates
    assert c.get("/api/ip/new/module-files", params={"module": "nope"}).status_code == 404

    body = {"files": files, "module": "blk", "name": "blk", "version": "1.0.0", "description": "a block"}
    pv = c.post("/api/ip/new/preview", json=body).json()
    assert pv["ok"] and pv["key"] == "blk@1.0.0" and pv["ports"] == 4 and pv["parameters"] == 1
    assert "role: clock" in pv["text"] and not (root / "catalog").exists()                   # nothing written
    # an edited manifest is verified against the RTL: a port the RTL does not have is an error (shown, not written)
    bad = pv["text"].replace("name: dout", "name: dout_x")
    assert not c.post("/api/ip/new/preview", json={**body, "manifest_text": bad}).json()["ok"]
    r = c.post("/api/ip/new", json={**body, "manifest_text": bad})
    assert r.status_code == 422 and "does not verify" in r.json()["detail"] and not (root / "catalog").exists()
    # the edited version decides where it goes
    good = pv["text"].replace("version: 1.0.0", "version: 1.1.0")
    made = c.post("/api/ip/new", json={**body, "manifest_text": good}).json()
    assert made["dest"] == "catalog/blk/1.1.0" and made["registered"] is False
    assert (root / "catalog/blk/1.1.0/rtl/leaf.sv").is_file() and (root / "catalog/blk/1.1.0/ip.yaml").is_file()
    assert c.post("/api/ip/new", json={**body, "manifest_text": good}).status_code == 422       # already there
    assert c.post("/api/ip/new/preview", json={**body, "module": "nosuch"}).status_code == 422  # explained
    # an empty template (the `ip new` scaffold), into another catalog folder
    tpl = c.post("/api/ip/new/preview", json={"module": "fresh_top", "name": "fresh"}).json()
    assert tpl["ok"] and tpl["files"] == ["rtl/fresh_top.sv"]
    assert c.post("/api/ip/new", json={"module": "fresh_top", "name": "fresh", "catalog": "cat2"}).json()["dest"] == "cat2/fresh/1.0.0"
    # RTL typed in the wizard (no files): the manifest is inferred from it, like from any RTL file
    rtl = "module typed_top (input logic clk, input logic rst_n, input logic [7:0] din, output logic [7:0] dout);\n  always_ff @(posedge clk) dout <= din;\nendmodule\n"
    tb = {"module": "typed_top", "name": "typed", "rtl_text": rtl}
    tp = c.post("/api/ip/new/preview", json=tb).json()
    assert tp["ok"] and tp["ports"] == 4 and tp["files"] == ["rtl/typed_top.sv"] and "role: clock" in tp["text"]
    assert c.post("/api/ip/new", json={**tb, "catalog": "cat3"}).json()["dest"] == "cat3/typed/1.0.0"
    assert "dout <= din" in (root / "cat3/typed/1.0.0/rtl/typed_top.sv").read_text()
    assert c.post("/api/ip/new/preview", json={**tb, "module": "bad name"}).status_code == 422
