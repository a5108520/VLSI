"""Equivalence check of the changed modules (Yosys as WebAssembly; VHDL through GHDL's synthesizer).

Each test changes the RTL in a known way and checks the verdict: a refactor is EQUIVALENT, a real change is never
EQUIVALENT, a port change is INTERFACE CHANGED, and what cannot be compared is NOT CHECKED with a reason."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

pytest.importorskip("yowasp_yosys")
from socrtl.services import equiv_service as EQ  # noqa: E402

warnings.filterwarnings("ignore", category=DeprecationWarning)
CONNECT = {"operation": "connect", "source": "soc_top.scan_mode", "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
           "strategy": "PROMOTE_THROUGH_PORTS"}


def edit(f: Path, old: str, new: str) -> None:
    data = f.read_bytes()
    assert old.encode() in data, old
    f.write_bytes(data.replace(old.encode(), new.encode(), 1))


def setup(design, tmp_path, name="soc_v1", keep=True):
    root = design(name)
    if keep:
        pf = root / "project.yaml"
        pf.write_text(pf.read_text() + "review:\n  keep_sources: true\n")
    db = tmp_path / f"{name}.db"
    build(root, db)
    return root, db


def build(root, db):
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))


def run(root, db, **kw):
    return EQ.check(load_project(root / "project.yaml"), db, kw.pop("changes", None), **kw)


def by_module(r):
    return {m["module"]: m for m in r["modules"]}


def test_a_refactor_is_equivalent_and_a_real_change_is_not(design, tmp_path):
    root, db = setup(design, tmp_path)
    cpu = root / "rtl" / "cpu.sv"
    assert run(root, db)["modules"] == []                                          # nothing changed yet
    edit(cpu, "m_awaddr  <= m_awaddr + 1'b1;", "m_awaddr  <= 40'd1 + m_awaddr;")
    edit(cpu, "m_awvalid <= m_awready | irq_i[0];", "m_awvalid <= irq_i[0] | m_awready;")
    with pytest.raises(EQ.EquivError, match="Build & Check first"):                 # compares what was built
        run(root, db)
    build(root, db)
    r = run(root, db)
    (m,) = r["modules"]
    assert m["module"] == "cpu" and m["verdict"] == EQ.EQUIVALENT and m["params"] == {"ADDR_W": "40", "DATA_W": "128"}
    assert r["summary"]["unchanged"] == 8
    folder = Path(r["folder"])
    assert folder.name.startswith("equiv_design_") and (folder / "equiv.yaml").is_file()
    assert "EQUIVALENT" in (folder / "README.txt").read_text() and (folder / "logs" / "cpu.ys").is_file()

    edit(cpu, "cfg_o     <= cfg_o + 1'b1;", "cfg_o     <= cfg_o + 2'd2;")
    build(root, db)
    m = by_module(run(root, db))["cpu"]
    assert m["verdict"] == EQ.NOT_PROVEN and any(d.startswith("cfg_o") for d in m["differences"]), m


def test_ports_changed_by_a_connect_are_reported_and_never_equivalent(design, tmp_path):
    root, db = setup(design, tmp_path)
    c = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    c.post("/api/recompile", json={})
    r = c.post("/api/equiv", json={}).json()
    mods = by_module(r)
    assert "gpu_top" not in mods                                                    # it had the port already
    for name in ("cluster_top", "accel_top"):                                       # new ports on the way to it
        assert mods[name]["verdict"] == EQ.INTERFACE_CHANGED and any("scan_mode" in d for d in mods[name]["differences"])
    assert mods["soc_top"]["verdict"] == EQ.NOT_PROVEN                              # it now drives a new port
    assert "sub-instance u_cluster (cluster_top) has other ports now" in mods["soc_top"]["reason"]
    assert all(m["verdict"] != EQ.EQUIVALENT for m in r["modules"])
    # a scope: only under it
    sub = c.post("/api/equiv", json={"scope": "soc_top.u_cluster.u_accel"}).json()
    assert {m["module"] for m in sub["modules"]} == {"accel_top"} and sub["folder"].split("/")[-1].startswith("equiv_u_accel_")
    assert c.post("/api/equiv", json={"scope": "soc_top.nope"}).status_code == 422
    # in the review report too
    rv = c.post("/api/review", json={"equiv": True}).json()
    assert rv["equivalence"]["summary"]["INTERFACE CHANGED"] == 2
    assert "Equivalence of the changed modules" in Path(rv["html"]).read_text()
    assert "equivalence check of soc_top" in (root / "logs" / "socbuilder.log").read_text()


def test_without_an_earlier_copy_the_module_is_not_checked(design, tmp_path):
    root, db = setup(design, tmp_path, keep=False)
    edit(root / "rtl" / "ddr.sv", "module ddr", "// reviewed\nmodule ddr")
    build(root, db)
    m = by_module(run(root, db))["ddr"]
    assert m["verdict"] == EQ.NOT_CHECKED and "no earlier copy" in m["reason"]


def test_vhdl_through_ghdl_synthesis_and_an_sv_parent_with_vhdl_black_boxes(design, tmp_path):
    root, db = setup(design, tmp_path, "showcase_soc")
    rtl = root / "rtl"
    edit(rtl / "mux4.vhd", """    case sel is
      when "00"   => y <= in0;
      when "01"   => y <= in1;
      when "10"   => y <= in2;
      when others => y <= in3;
    end case;""", """    if sel = "00" then y <= in0;
    elsif sel = "01" then y <= in1;
    elsif sel = "10" then y <= in2;
    else y <= in3;
    end if;""")
    edit(rtl / "msoc_top.sv", """        .in0(lane_bus[7:0]),   .in1(lane_bus[15:8]),
        .in2(lane_bus[23:16]), .in3(lane_bus[31:24]),""", """        .in3(lane_bus[31:24]), .in2(lane_bus[23:16]),
        .in1(lane_bus[15:8]),  .in0(lane_bus[7:0]),""")
    build(root, db)
    mods = by_module(run(root, db))
    assert mods["mux4"]["verdict"] == EQ.EQUIVALENT and mods["mux4"]["language"] == "VHDL"
    assert mods["msoc_top"]["verdict"] == EQ.EQUIVALENT
    assert {"mux4", "fifo_sync", "uart_tx"} <= set(mods["msoc_top"]["black_boxes"])
    edit(rtl / "mux4.vhd", 'elsif sel = "10" then y <= in2;', 'elsif sel = "10" then y <= in3;')
    build(root, db)
    r = run(root, db)                    # default: compared with the previous build - only what the last change did
    mods = by_module(r)
    assert r["compared"]["from"]["what"] == "previous build"
    assert mods["mux4"]["verdict"] == EQ.NOT_PROVEN and mods["mux4"]["differences"][0].startswith("y")
    assert "msoc_top" not in mods                                                   # unchanged since the previous build
    mods = by_module(run(root, db, since="baseline"))   # everything since the first build
    assert mods["mux4"]["verdict"] == EQ.NOT_PROVEN
    assert mods["msoc_top"]["verdict"] == EQ.EQUIVALENT                             # the change is in mux4 (a black box here)


def test_cli_equiv_exit_codes(design, tmp_path):
    from socrtl.apps.cli.main import app

    root, db = setup(design, tmp_path)
    args = ["equiv", "--db", str(db), "--project", str(root / "project.yaml")]
    ok = CliRunner().invoke(app, args)
    assert ok.exit_code == 0, ok.output                                            # nothing changed
    edit(root / "rtl" / "cpu.sv", "cfg_o     <= cfg_o + 1'b1;", "cfg_o     <= cfg_o + 2'd2;")
    build(root, db)
    bad = CliRunner().invoke(app, args)
    assert bad.exit_code == 1 and "NOT PROVEN" in bad.output and "cpu: cfg_o" in bad.output, bad.output


def test_stub_widths_follow_the_instance_parameters():
    class P:
        def __init__(self, name, direction, width, index):
            self.name, self.width, self.index = name, width, index
            self.direction = type("D", (), {"value": direction})()

    class I:
        def __init__(self, path, params):
            self.path, self.parameter_values = path, params

    class E:
        def __init__(self, w):
            self.width, self.modport, self.unpacked = w, None, None

    gx = type("GX", (), {})()
    d = type("Def", (), {"id": "d"})()
    gx.ports = {"d": [P("clk", "input", 1, 0), P("a", "input", 4, 1)]}
    gx.inst = {"t.u_a": I("t.u_a", {"W": "4"}), "t.u_b": I("t.u_b", {"W": "8"})}
    gx.eps = {"t.u_a.clk": E(1), "t.u_a.a": E(4), "t.u_b.clk": E(1), "t.u_b.a": E(8)}
    text, why = EQ.stub_for("pchild", gx, ["t.u_a", "t.u_b"], d)
    assert why == "" and "(* blackbox *) module pchild(clk, a);" in text and "parameter W = 0;" in text
    assert "W_a = ((W == 4)) ? 4 : ((W == 8)) ? 8 : 4;" in text and "W_clk = 1;" in text
    gx.inst["t.u_b"].parameter_values = {"W": "WIDE"}
    assert EQ.stub_for("pchild", gx, ["t.u_a", "t.u_b"], d)[0] is None                 # not a number: refused
