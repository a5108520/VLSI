"""Virtual system -> real .sv wrapper modules: one module per virtual level, connections from the real design;
the change set (create_file + add_sources) is validated by a recompile."""

from __future__ import annotations

import re
import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.iostudio import vsystem as V
from socrtl.iostudio import vwrap as W
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

GPC = [f"soc_top.u_cluster.u_accel.u_gpu.g_gpc[{i}].u_gpc" for i in range(4)]


def spec(**over):
    s = {"name": "sys1", "root": {"name": "SYS", "kind": "ordinary", "children": [
        {"name": "LEFT", "kind": "ordinary", "members": [GPC[0]]},
        {"name": "RIGHT", "kind": "ordinary", "members": [GPC[1]]}]}}
    s.update(over)
    return s


@pytest.fixture
def soc(compile_design):
    root, out = compile_design("soc_v1")
    return root, out.model


def test_one_module_per_level_with_members_and_children(soc):
    _, m = soc
    r = W.generate(m, spec())
    assert r["root"] == "sys1_SYS" and r["directory"] == "rtl/vsys_sys1"
    mods = {f["level"]: f for f in r["files"]}
    assert set(mods) == {"SYS", "LEFT", "RIGHT"}
    assert [f["level"] for f in r["files"]][-1] == "SYS"                         # children before the root
    assert re.search(r"gpc_top\s+\S+\s*\(", mods["LEFT"]["text"]) and "gpc_top" in mods["RIGHT"]["text"]
    assert "sys1_LEFT" in mods["SYS"]["text"] and "sys1_RIGHT" in mods["SYS"]["text"]
    assert "gpc_top" not in mods["SYS"]["text"]                                  # the root only instantiates levels
    ops = W.operations(r)
    assert [o["operation"] for o in ops] == ["create_file"] * 3 + ["add_sources"]


def test_a_member_containing_another_is_refused_and_names_clash(soc):
    _, m = soc
    bad = spec()
    bad["root"]["children"][1]["members"] = ["soc_top.u_cluster.u_accel"]
    with pytest.raises(W.WrapError, match="contains"):
        W.generate(m, bad)
    assert W.generate(m, spec(), prefix="gpc_")["root"] == "gpc_SYS"            # no clash: gpc_SYS / gpc_LEFT / gpc_RIGHT are new
    clash = {**spec(), "root": {**spec()["root"], "name": "top"}}                # gpc_ + top = gpc_top, a module of the design
    with pytest.raises(W.WrapError, match="already exists"):
        W.generate(m, clash, prefix="gpc_")


def test_rest_wrappers_compile_in_the_validated_change_set(soc, tmp_path):
    root, _ = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    c = TestClient(create_app(db, project=pf, changes_dir=tmp_path / "chg"))
    pre = c.post("/api/io/vsys/sys1/wrappers", json={"spec": spec()})
    assert pre.status_code == 200 and pre.json()["plan"] is None and len(pre.json()["files"]) == 3
    assert not (root / "rtl" / "vsys_sys1").exists()                              # nothing written without a plan
    assert c.post("/api/io/vsys/sys1/wrappers", json={"spec": {"name": "x"}}).status_code == 422
    r = c.post("/api/io/vsys/sys1/wrappers", json={"spec": spec(), "plan": True})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["status"] == "VALIDATED", (plan["status"], plan.get("validation"), [p for p in plan["preconditions"] if not p["ok"]])
    # the wrappers are an OUTPUT: out/out_<system>_rtl_<time>/rtl/ (+ rtl.f); rtl/ is untouched until the apply
    run = root / "out" / r.json()["run"]
    assert r.json()["run"].startswith("out_sys1_rtl_") and (run / "run.yaml").is_file()
    assert (run / "rtl" / "sys1_SYS.sv").is_file() and "sys1_SYS.sv" in (run / "rtl" / "rtl.f").read_text()
    assert not (root / "rtl" / "vsys_sys1").exists()
    assert (root / "out" / run.name / "changes").is_dir() and r.json()["changes"].startswith((run / "changes").as_posix())   # the change set too
    # one session = one out_* folder: an IO handoff written with this run goes to <run>/io/, not to io/
    assert c.post("/api/io/generate", json={"instances": GPC[:1]}).status_code == 200      # a module state to hand off
    hr = c.post("/api/io/handoff", json={"module": "gpc_top", "format": "csv", "run": run.name})
    assert hr.status_code == 200, hr.text
    h = hr.json()
    assert h["path"].startswith(run.as_posix()) and (run / "io").is_dir() and not (root / "io" / "gpc_top_top_handoff.csv").exists()
    assert c.post("/api/edit/apply", json={"plan_id": plan["plan_id"], "confirm": True}).status_code == 200
    assert (root / "rtl" / "vsys_sys1" / "sys1_SYS.sv").is_file()
    assert "sys1_SYS.sv" in (root / "project.yaml").read_text()

def test_cli_wrappers_go_into_the_run_folder_and_the_change_set_is_in_history(soc, tmp_path):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli
    root, _ = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    c = TestClient(create_app(db, project=pf, changes_dir=tmp_path / "chg"))
    assert c.post("/api/io/vsys", json={"spec": spec()}).status_code == 200
    args = ["--db", str(db), "--project", str(pf)]
    r = CliRunner().invoke(cli, ["io", "vsys", "sys1", "--wrappers", *args])
    assert r.exit_code == 0, r.output
    runs = list((root / "out").glob("out_sys1_rtl_*"))
    assert len(runs) == 1
    assert (runs[0] / "rtl" / "sys1_SYS.sv").is_file() and (runs[0] / "rtl" / "rtl.f").is_file()
    assert list((runs[0] / "changes").rglob("change-plan.json"))                 # the change set, inside the run
    assert list((tmp_path / "changes").glob("*/change-plan.json"))              # and where History / revert look
    assert not (root / "rtl" / "vsys_sys1").exists()                            # the project changes only on apply

def _extras_spec():
    s = spec()
    s["root"]["ips"] = [{"ip": "uart", "name": "u_uart", "connect": "later"}]
    s["root"]["children"][0]["clones"] = [{"of": GPC[0], "name": "gpc_copy", "connect": "now", "connections": {"clk": "clk_x"}}]
    s["root"]["children"][1]["opts"] = {GPC[1]: {"connect": "later", "params": "default"}}
    return s


def test_ip_clone_and_connect_modes_in_the_generator(soc):
    from pathlib import Path

    from socrtl.services.ip_service import IPCatalog
    _, m = soc
    cat = IPCatalog.scan([Path(__file__).parents[1] / "ip_catalog" / "uart"])
    r = W.generate(m, _extras_spec(), catalog=cat)
    mods = {f["level"]: f["text"] for f in r["files"]}
    assert "uart_top" in mods["SYS"] and "u_uart" in mods["SYS"]                      # the catalog IP, its module name from the manifest
    assert ".clk(clk_x)" in mods["LEFT"] and "gpc_copy" in mods["LEFT"]                # clone, connected now
    assert re.search(r"input\s+logic\s+clk_x", mods["LEFT"]) and re.search(r"input\s+logic\s+clk_x", mods["SYS"])   # nobody drives it: a port of the level and the new top
    assert r["ip_files"] and r["ip_files"][0]["path"].startswith("ip/uart/")        # the IP files travel with the wrappers
    assert any("connect later" in w for w in r["warnings"])                          # the real member left open is reported
    ops = W.operations(r)
    assert ops[-1]["operation"] == "add_sources" and ops[0]["file"].startswith("ip/uart/")   # IP files first: compile order
    with pytest.raises(W.WrapError, match="no IP catalog"):
        W.generate(m, _extras_spec())
    bad = _extras_spec()
    bad["root"]["ips"][0]["ip"] = "nope"
    with pytest.raises(W.WrapError, match="unknown IP"):
        W.generate(m, bad, catalog=cat)


def test_rest_ip_and_clone_wrappers_validate_by_recompile(soc, tmp_path):
    from pathlib import Path
    root, _ = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    c = TestClient(create_app(db, project=pf, changes_dir=tmp_path / "chg", ip_catalogs=[Path(__file__).parents[1] / "ip_catalog" / "uart"]))
    r = c.post("/api/io/vsys/sys1/wrappers", json={"spec": _extras_spec(), "plan": True})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["status"] == "VALIDATED", (plan["status"], plan.get("validation"), [p for p in plan["preconditions"] if not p["ok"]])
    assert c.post("/api/io/vsys/check", json={"spec": _extras_spec()}).status_code == 200


def test_new_project_is_self_contained_and_never_overwrites(soc, tmp_path):
    from socrtl.iostudio import vproject as P
    from socrtl.services.export_service import load_context
    root, m = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    model, graph = load_context(db, None, pf)
    res = W.generate(model, spec())
    new = tmp_path / "newproj"
    out = P.write_project(model, graph, spec(), res, new)
    assert out["validation"]["status"] == "ok", out["validation"]
    assert (new / "project.yaml").is_file() and (new / "filelists" / "new.f").is_file() and (new / "rtl" / "sys1_SYS.sv").is_file()
    assert out["top"] == "sys1_SYS" and out["design_files"] and out["materialization"] == "COPY"     # real modules travel along, at their original relative paths
    assert "sys1_SYS" in (new / "project.yaml").read_text()
    before = (root / "project.yaml").read_bytes()
    with pytest.raises(W.WrapError, match="never overwrites"):
        P.write_project(model, graph, spec(), res, new)
    with pytest.raises(W.WrapError, match="current project"):
        P.write_project(model, graph, spec(), res, root)
    assert (root / "project.yaml").read_bytes() == before
    c = TestClient(create_app(db, project=pf, changes_dir=tmp_path / "chg"))
    r = c.post("/api/io/vsys/sys1/project", json={"spec": spec(), "folder": str(tmp_path / "viaapi")})
    assert r.status_code == 200 and r.json()["validation"]["status"] == "ok", r.text
    assert c.post("/api/io/vsys/sys1/project", json={"spec": spec(), "folder": str(new)}).status_code == 422


def _auto_spec():
    s = spec()
    s["root"]["ips"] = [{"ip": "uart", "name": "u_uart"}]
    s["root"]["children"][0]["clones"] = [{"of": GPC[0], "name": "gpc_a"}, {"of": GPC[1], "name": "gpc_b"}]
    return s


def _uart_cat():
    from pathlib import Path

    from socrtl.services.ip_service import IPCatalog
    return IPCatalog.scan([Path(__file__).parents[1] / "ip_catalog" / "uart"])


def test_autoconnect_proposes_domains_and_routes_them_to_the_new_top(soc):
    from socrtl.iostudio import vconnect as C
    _, m = soc
    cat = _uart_cat()
    r = C.propose(m, _auto_spec(), cat)
    clk = next(d for d in r["decisions"] if d["kind"] == "domain" and d["net"] == "clk")
    assert {x["member"] for x in clk["members"]} == {"u_uart", "gpc_a", "gpc_b"} and clk["confidence"] >= 0.8
    assert r["summary"]["unresolved_outputs"] > 0 and r["summary"]["decisions"] == len(r["decisions"])
    assert all(d["net"] is None for d in r["decisions"] if d["status"] == "ambiguous")
    new = C.accept(m, _auto_spec(), r["decisions"])                       # the high-confidence ones only
    assert any(x["connections"].get("clk") == "clk" for n, _ in V._walk(new["root"], []) for x in n["clones"])
    assert not any(x["connections"].get("data_i") for n, _ in V._walk(new["root"], []) for x in n["clones"])   # review-level ones stay open
    txt = {f["level"]: f["text"] for f in W.generate(m, new, catalog=cat)["files"]}
    assert re.search(r"input\s+logic\s+clk\b", txt["SYS"]) and re.search(r"input\s+logic\s+clk\b", txt["LEFT"]) and ".clk(clk)" in txt["LEFT"]
    assert C.accept(m, _auto_spec(), r["decisions"], ids=[])["root"]["ips"][0]["connect"] == "later"          # accept none = unchanged


def test_rest_autoconnect_then_wrappers_validate(soc, tmp_path):
    from pathlib import Path
    root, _ = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    c = TestClient(create_app(db, project=pf, changes_dir=tmp_path / "chg", ip_catalogs=[Path(__file__).parents[1] / "ip_catalog" / "uart"]))
    a = c.post("/api/io/vsys/sys1/autoconnect", json={"spec": _auto_spec(), "min_confidence": 0.8})
    assert a.status_code == 200, a.text
    assert a.json()["spec"]["root"]["ips"][0]["connect"] == "now" and a.json()["summary"]["high_confidence"] >= 1
    r = c.post("/api/io/vsys/sys1/wrappers", json={"spec": a.json()["spec"], "plan": True})
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert plan["status"] == "VALIDATED", (plan["status"], plan.get("validation"), [p for p in plan["preconditions"] if not p["ok"]])


def test_new_project_inherit_everything_vs_scratch(soc, tmp_path):
    from socrtl.iostudio import vproject as P
    from socrtl.services.export_service import load_context
    root, _ = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    model, graph = load_context(db, None, pf)
    res = W.generate(model, spec())
    scratch = P.write_project(model, graph, spec(), res, tmp_path / "scratch")
    inh = P.write_project(model, graph, spec(), res, tmp_path / "inherit", inherit=True)
    assert inh["validation"]["status"] == "ok", inh["validation"]
    n_design = len([s for s in graph.sources if s.role != "header"])
    assert len(inh["design_files"]) == n_design      # the whole current design, original layout
    assert len(inh["files"]) > len(scratch["files"])                                 # scratch: only what the draft uses
    assert inh["top"] == scratch["top"] == "sys1_SYS"


def _mk_ip(cat, name, files, ip_extra="", library="work"):
    """A catalog IP `name` (module <name>_top, ports clk / q) with the given {relative path: text} files."""
    d = cat / name / "1.0.0"
    for rel, txt in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(txt, encoding="utf-8")
    fl = [r for r in files if r.endswith((".sv", ".v", ".vhd", ".vhdl"))]
    (d / "ip.yaml").write_text(
        f'schema_version: "1.0"\nip: {{name: {name}, version: 1.0.0, library: {library}}}\nmodule: {name}_top\nfiles: {fl}\n'
        "ports:\n  - {name: clk, direction: input}\n  - {name: q, direction: output}\n" + ip_extra, encoding="utf-8")


def _ip_spec(*names):
    s = spec()
    s["root"]["ips"] = [{"ip": n, "name": f"u_{n}"} for n in names]
    return s


def test_ip_include_dirs_and_defines_reach_the_new_project(soc, tmp_path):
    from socrtl.iostudio import vproject as P
    from socrtl.services.export_service import load_context
    from socrtl.services.ip_service import IPCatalog
    root, _ = soc
    cat = tmp_path / "cat"
    # without the include dir the header is not found; without the define the #else branch uses an undefined macro
    _mk_ip(cat, "myip", {
        "rtl/myip_top.sv": '`include "myip_defs.svh"\nmodule myip_top (input logic clk, output logic q);\n`ifdef MYIP_FAST\n'
                           "  assign q = clk & `MYIP_VAL;\n`else\n  assign q = `MYIP_NOT_DEFINED;\n`endif\nendmodule\n",
        "inc/myip_defs.svh": "`define MYIP_VAL 1'b1\n"},
        ip_extra="include_dirs: [inc]\ndefines: {MYIP_FAST: '1'}\n")
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    model, graph = load_context(db, None, pf)
    res = W.generate(model, _ip_spec("myip"), catalog=IPCatalog.scan([cat]))
    assert res["ip_build"] == {"include_dirs": ["ip/myip/1.0.0/inc"], "defines": {"MYIP_FAST": "1"}}
    assert any(f["path"] == "ip/myip/1.0.0/inc/myip_defs.svh" and not f["source"] for f in res["ip_files"])   # the header travels, unlisted
    new = tmp_path / "np"
    out = P.write_project(model, graph, _ip_spec("myip"), res, new)
    assert out["validation"]["status"] == "ok", out["validation"]
    assert out["include_dirs"] == ["ip/myip/1.0.0/inc"] and out["defines"] == {"MYIP_FAST": "1"}
    assert (new / "ip/myip/1.0.0/inc/myip_defs.svh").is_file()
    assert "+incdir+../ip/myip/1.0.0/inc" in (new / "filelists" / "new.f").read_text() and "+define+MYIP_FAST=1" in (new / "filelists" / "new.f").read_text()
    # the run folder's rtl.f carries them too
    run = W.write_run(res, tmp_path / "run")
    rtlf = (tmp_path / "run" / "rtl.f").read_text()
    assert run and "+incdir+ip/myip/1.0.0/inc" in rtlf and "+define+MYIP_FAST=1" in rtlf


def test_two_ips_with_the_same_define_and_another_value_are_refused(soc, tmp_path):
    from socrtl.services.ip_service import IPCatalog
    _, m = soc
    cat = tmp_path / "cat"
    for n, v in (("ipa", "1"), ("ipb", "2")):
        _mk_ip(cat, n, {f"rtl/{n}_top.sv": f"module {n}_top (input logic clk, output logic q);\n assign q = clk;\nendmodule\n"},
               ip_extra=f"defines: {{SHARED_MODE: '{v}'}}\n")
    with pytest.raises(W.WrapError, match="SHARED_MODE.*conflicts"):
        W.generate(m, _ip_spec("ipa", "ipb"), catalog=IPCatalog.scan([cat]))


def test_a_vhdl_ip_file_is_listed_as_vhdl_in_its_library(soc, tmp_path):
    from pydantic import TypeAdapter

    from socrtl.services.ip_service import IPCatalog
    from socrtl.services.transformation_service.models import Operation
    _, m = soc
    cat = tmp_path / "cat"
    _mk_ip(cat, "vip", {"rtl/vip.vhd": "entity vip_top is port (clk : in bit; q : out bit); end entity;\n"
                                      "architecture a of vip_top is begin q <= clk; end architecture;\n"}, library="vlib")
    r = W.generate(m, _ip_spec("vip"), catalog=IPCatalog.scan([cat]))
    f = r["ip_files"][0]
    assert f["source"] and f["language"] == "vhdl" and f["library"] == "vlib"
    op = next(o for o in W.operations(r) if o["operation"] == "add_sources")
    assert op["languages"] == {f["path"]: "vhdl"} and op["libraries"] == {f["path"]: "vlib"}
    assert op["language"] == "systemverilog"                                    # the wrappers stay SystemVerilog in work
    TypeAdapter(Operation).validate_python(op)
