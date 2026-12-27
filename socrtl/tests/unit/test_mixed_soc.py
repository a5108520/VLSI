"""A mixed SystemVerilog + VHDL SoC: SV top with VHDL blocks and an SV generate array; a VHDL-led twin with an SV module."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.frontends.ghdl import GhdlFrontend
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
pytestmark = pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")


def build(design, tmp_path, name="mixed_soc", edit=None):
    root = design(name)
    if edit:
        edit(root)
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir(exist_ok=True)
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db, out.model


def client(root, db, tmp_path):
    return TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


# ------------------------------------------------------------------------------------ SV top, VHDL blocks
def test_model_has_both_languages(design, tmp_path):
    _, _, m = build(design, tmp_path)
    assert {d.name: (d.kind.value, d.language.value) for d in m.definitions} == {
        "msoc_top": ("SV_MODULE", "systemverilog"), "cfg_regs": ("SV_MODULE", "systemverilog"),
        "crc_lane": ("SV_MODULE", "systemverilog"),
        "uart_tx": ("VHDL_ENTITY", "vhdl"), "fifo_sync": ("VHDL_ENTITY", "vhdl"), "mux4": ("VHDL_ENTITY", "vhdl")}
    assert sorted(i.path for i in m.instances) == sorted(
        ["msoc_top", "msoc_top.u_cfg", "msoc_top.u_mux", "msoc_top.u_fifo", "msoc_top.u_uart"]
        + [f"msoc_top.g_lane[{i}].u_lane" for i in range(4)])
    w = {e.path: e.width for e in m.endpoints}
    assert w["msoc_top.u_fifo.din"] == 8 and w["msoc_top.u_uart.data"] == 8     # DATA_W comes from the VHDL package
    assert w["msoc_top.u_mux.in3"] == 8 and w["msoc_top.lane_bus"] == 32
    vh = next(d for d in m.definitions if d.name == "uart_tx")
    reg = next(r for r in m.regions if r.id == vh.region_id)
    assert next(f for f in m.files if f.id == reg.file_id).rel_path == "rtl/uart_tx.vhd"   # the entity points at the VHDL
    # the VHDL insides are elaborated under the SV instance (GHDL, with the instance's generics)
    kinds = {e.path: e.kind.value for e in m.endpoints}
    assert kinds["msoc_top.u_fifo.r"] == "NET" and kinds["msoc_top.u_fifo.v"] == "NET"
    assert not any(d.code == "mixed-vhdl-not-elaborated" for d in m.diagnostics)


def test_trace_runs_into_the_vhdl_insides(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    t = c.get("/api/trace", params={"endpoint": "msoc_top.u_fifo.din", "direction": "loads", "depth": 4}).json()
    edges = {(e["source"], e["target"]) for e in t["edges"]}
    assert ("msoc_top.u_fifo.din", "msoc_top.u_fifo.r") in edges                     # r <= din in the VHDL process
    assert ("msoc_top.u_fifo.r", "msoc_top.u_fifo.dout") in edges                    # dout <= r
    d = c.get("/api/trace", params={"endpoint": "msoc_top.fifo_q", "direction": "drivers", "depth": 4}).json()
    assert "msoc_top.u_fifo.r" in {e["source"] for e in d["edges"]}                  # SV net driven from inside the VHDL


def test_findings_cross_the_language_boundary(design, tmp_path):
    _, _, m = build(design, tmp_path)
    by = {}
    for f in m.check_findings:
        by.setdefault(f.check_id, []).append(f)
    assert [f.instance_path for f in by["CONN001"]] == ["msoc_top.u_fifo"]            # rd_en of the VHDL fifo is open
    assert "rd_en" in by["CONN001"][0].message
    assert [f.endpoint_path for f in by["CONN003"]] == ["msoc_top.spare_flag"]        # an SV net nobody drives
    assert [f.instance_path for f in by["CONN005"]] == ["msoc_top.u_fifo"]            # 4 bits into the VHDL din[7:0]
    assert not by.get("CONN010")                                                      # the VHDL is elaborated, not a black box
    assert {f.endpoint_path for f in by["CONN002"]} >= {"msoc_top.u_fifo.empty", "msoc_top.u_fifo.full"}   # driven inside the VHDL
    assert not by.get("CONN004")                                                      # VHDL outputs are not multi-driven


def test_connectivity_runs_from_sv_through_vhdl_ports(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    t = c.get("/api/trace", params={"endpoint": "msoc_top.lane_sel", "direction": "loads", "depth": 6}).json()
    edges = {(e["source"], e["target"]) for e in t["edges"]}
    assert ("msoc_top.lane_sel", "msoc_top.u_cfg.sel_i") in edges
    assert any(tg == "msoc_top.u_mux.sel" for _, tg in edges)                          # SV register -> VHDL mux select
    d = c.get("/api/trace", params={"endpoint": "msoc_top.u_uart.data", "direction": "drivers", "depth": 4}).json()
    assert ("msoc_top.fifo_q", "msoc_top.u_uart.data") in {(e["source"], e["target"]) for e in d["edges"]}
    p = c.get("/api/trace", params={"endpoint": "msoc_top.pld", "direction": "loads", "depth": 3}).json()
    assert {f"msoc_top.g_lane[{i}].u_lane.d" for i in range(4)} <= {e["target"] for e in p["edges"]}


# ------------------------------------------------------------------------------------ editing across languages
def test_an_sv_edit_can_connect_a_port_of_a_vhdl_block(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "connect", "source": "cfg_en",
                                                       "destination": "msoc_top.u_fifo.rd_en"}]}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert p["files_affected"] == ["rtl/msoc_top.sv"]                                  # only the SV text changes
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"                           # GHDL + Slang again
    ids = [f["check_id"] for f in c.get("/api/findings").json()]
    assert "CONN001" not in ids and "CONN005" in ids


def test_the_sv_generate_array_is_one_template_even_next_to_vhdl(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    ports = [f"msoc_top.g_lane[{i}].u_lane.d" for i in range(4)]
    part = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "ports": ports[:3]}]}).json()
    assert part["status"] == "REJECTED" and "3 of 4 selected" in reasons(part)
    one = c.post("/api/edit/plan", json={"operations": [{"operation": "disconnect", "port": ports[0]}]}).json()
    assert "AMBIGUOUS_LOCATION" in reasons(one)


def test_vhdl_semantic_edits_and_text_edits_are_validated(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "add_port", "module": "uart_tx", "name": "x",
                                                       "direction": "input"}]}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))     # the SV instance u_uart stays legal
    assert "x : in std_logic := '0'" in "".join(e["replacement"] for e in p["edits"])
    sp = c.post("/api/edit/plan", json={"operations": [{"operation": "set_parameter", "instance": "msoc_top.u_uart",
                                                        "name": "DIV", "value": "8"}]}).json()
    assert sp["status"] == "REJECTED" and "VHDL entity" in reasons(sp)      # not a VHDL operation: refused, with the list
    text = c.get("/api/file", params={"rel_path": "rtl/mux4.vhd"}).json()["text"]
    ok = c.post("/api/edit/plan", json={"operations": [{"operation": "edit_file", "file": "rtl/mux4.vhd",
                                                        "new_text": text.replace("when others => y <= in3;", "when others => y <= in0;")}]}).json()
    assert ok["status"] == "VALIDATED", ok.get("validation")
    bad = c.post("/api/edit/plan", json={"operations": [{"operation": "edit_file", "file": "rtl/mux4.vhd",
                                                         "new_text": text.replace("y <= in1;", "y <= in9;")}]}).json()
    assert bad["status"] == "FAILED"


def test_changing_a_vhdl_port_breaks_the_sv_instance_and_the_compile_says_so(design, tmp_path):
    def edit(root):
        f = root / "rtl/uart_tx.vhd"
        f.write_text(f.read_text().replace("busy  : out std_logic", "busy_o : out std_logic").replace("busy <= act;", "busy_o <= act;"))

    _, _, m = build(design, tmp_path, edit=edit)
    assert m.compilation.status.value == "failed"
    assert any("busy" in d.message for d in m.diagnostics if d.severity.value == "error")


# ------------------------------------------------------------------------------------ export
def test_export_of_vhdl_blocks_keeps_package_order_and_validates(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    f = c.post("/api/filelist", json={"selection": ["msoc_top.u_uart"]}).json()
    paths = [r["path"] for r in f["rows"]]
    assert paths.index("rtl/soc_types.vhd") < paths.index("rtl/uart_tx.vhd")
    out = tmp_path / "pub"
    run = c.post("/api/export/run", json={"mode": "FULL", "output_directory": str(out)}).json()
    assert run["plan"]["status"] == "COMPLETE", (run["plan"]["blockers"], run["validation"])
    assert run["validation"]["passed"] and (out / "rtl/mux4.vhd").is_file() and (out / "rtl/msoc_top.sv").is_file()


# ------------------------------------------------------------------------------------ VHDL top, SV module
def test_vhdl_led_twin_elaborates_the_sv_module_under_the_vhdl_instance(design, tmp_path):
    _, _, m = build(design, tmp_path, name="mixed_vhdl_led")
    assert m.compilation.status.value == "ok"
    assert sorted(i.path for i in m.instances) == ["vsoc", "vsoc.g_ch[0].u_tx", "vsoc.g_ch[1].u_tx", "vsoc.u_crc"]
    d = {x.name: (x.kind.value, x.language.value) for x in m.definitions}
    assert d["crc_lane"] == ("SV_MODULE", "systemverilog") and d["uart_tx"] == ("VHDL_ENTITY", "vhdl")
    ports = {e.path for e in m.endpoints if e.path.startswith("vsoc.u_crc.")}
    assert ports == {"vsoc.u_crc.clk", "vsoc.u_crc.d", "vsoc.u_crc.q"}
    ids = [f.check_id for f in m.check_findings]
    assert "CONN010" not in ids and "CONN003" not in ids                # crc_o is driven by the SV always_ff
    assert not any(x.code in ("ghdl-unbound", "mixed-sv-not-elaborated") for x in m.diagnostics)
    eps = {e.id: e.path for e in m.endpoints}
    inside = {(eps.get(e.source_id), eps.get(e.target_id)) for e in m.edges if e.kind.value == "PROCEDURAL_ASSIGNMENT"}
    assert ("vsoc.u_crc.d", "vsoc.u_crc.q") in inside                   # the SV process, re-rooted at the VHDL instance
    top = next(i for i in m.instances if i.path == "vsoc")
    assert top.parameter_values["channels"] == "2"


# ------------------------------------------------------------------------------------ logic view & process_trees
def test_logic_graph_and_process_trees_across_mixed_languages(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    for inst_path in ("msoc_top.u_cfg", "msoc_top.g_lane[0].u_lane"):
        r = c.get("/api/logic", params={"instance": inst_path})
        assert r.status_code == 200, r.text
        nodes = r.json()["graph"]["nodes"]
        assert nodes, f"expected logic nodes for {inst_path}"
        assert any(n["op"] == "DFF" for n in nodes), (inst_path, [n["op"] for n in nodes])
    r_vhdl = c.get("/api/logic", params={"instance": "msoc_top.u_fifo"})
    assert r_vhdl.status_code == 200, r_vhdl.text
    fifo_nodes = r_vhdl.json()["graph"]["nodes"]
    assert any(n["op"] == "DFF" for n in fifo_nodes), [n["op"] for n in fifo_nodes]
    assert not any(n["op"] in ("PROCESS", "UNKNOWN") for n in fifo_nodes), fifo_nodes
    r_mux = c.get("/api/logic", params={"instance": "msoc_top.u_mux"})
    assert r_mux.status_code == 200, r_mux.text
    mux_nodes = r_mux.json()["graph"]["nodes"]
    assert any(n["op"] == "MUX" for n in mux_nodes), [n["op"] for n in mux_nodes]
    assert not any(n["op"] in ("PROCESS", "UNKNOWN") for n in mux_nodes), mux_nodes

    sub = tmp_path / "vhdl_led"
    sub.mkdir()
    root2, db2, m2 = build(design, sub, name="mixed_vhdl_led")
    u_crc = next(i for i in m2.instances if i.path == "vsoc.u_crc")
    crc_trees = [t for t in m2.process_trees if t.instance_id == u_crc.id]
    assert crc_trees, "re-rooted SV child under VHDL top should preserve process_trees"
    crc_expr_ids = {e.id for e in m2.expressions if e.id.startswith(f"{u_crc.id}/")}
    def _check_refs(node):
        if isinstance(node, dict):
            for k in ("cond_expression_id", "expression_id", "iff_expression_id"):
                if node.get(k) is not None:
                    assert node[k] in crc_expr_ids, node
            if node.get("assignment_id") is not None:
                assert node["assignment_id"].startswith(f"{u_crc.id}/proc:"), node
            for v in node.values():
                _check_refs(v)
        elif isinstance(node, (list, tuple)):
            for item in node:
                _check_refs(item)
    _check_refs([t.model_dump() for t in crc_trees])
    c2 = client(root2, db2, sub)
    r_crc = c2.get("/api/logic", params={"instance": "vsoc.u_crc"})
    assert r_crc.status_code == 200, r_crc.text
    crc_nodes = r_crc.json()["graph"]["nodes"]
    assert any(n["op"] == "DFF" for n in crc_nodes), [n["op"] for n in crc_nodes]
    assert not any(n["op"] == "UNKNOWN" for n in crc_nodes), crc_nodes
