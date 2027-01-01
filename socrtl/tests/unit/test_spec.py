"""Spec Studio: spec new and spec export."""

from __future__ import annotations

import pytest
import yaml
from fastapi.testclient import TestClient

from socrtl.apps.api.spec_editor import create_app
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.logic_service.builder import build_logic_graph
from pathlib import Path
import shutil
from socrtl.services.project_service import load_project
from socrtl.services.spec_draft import draft_diagram, draft_problems
from socrtl.services.spec_interfaces import rtl_buses
from socrtl.services.spec_service import rtl_pins
from socrtl.services.spec_shells import build_shells, write_shells
from socrtl.services.spec_diagram import diagrams
from socrtl.services.spec_export import design_dossier, export_spec, markdown
from socrtl.services.spec_service import SpecError, check_spec, new_spec, refresh_spec

from .test_export import soc  # noqa: F401  (fixture: a compiled design)


def test_new_spec_takes_ports_and_refuses_an_existing_one(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    folder = new_spec(m, tmp_path, "top")
    data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8"))
    top = next(i for i in m.instances if i.path == m.project.top)
    ports = {e.name for e in m.endpoints if e.instance_id == top.id and str(getattr(e.kind, "value", e.kind)).lower() == "port"}
    assert {p["name"] for p in data["ports"]} == ports
    assert "### State machine" in (folder / "sections" / "design.md").read_text(encoding="utf-8")
    with pytest.raises(SpecError):
        new_spec(m, tmp_path, "top")


def test_export_shows_written_text_and_never_overwrites(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    folder = new_spec(m, tmp_path, "top")
    (folder / "sections" / "design.md").write_text("# Design description\n\nRound-robin <arbiter>.\n",
                                                     encoding="utf-8")
    out = export_spec(m, tmp_path, "top")
    h = out.read_text(encoding="utf-8")
    assert out.parent.name == "spec" and "Round-robin &lt;arbiter&gt;." in h and 'id="sec-design"' in h
    assert "<!--" not in h.split("<body>", 1)[1]
    with pytest.raises(SpecError):
        export_spec(m, tmp_path, "top", out)


def test_check_and_refresh_keep_descriptions_and_delete_nothing(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    f = new_spec(m, tmp_path, "top") / "spec.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    first = data["ports"][0]
    first.update(width="99", description="mine")
    data["ports"].append({"name": "gone", "state": "real"})
    data["ports"].append({"name": "later", "state": "planned"})
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    problems = check_spec(m, tmp_path, "top")
    assert any(f"port {first['name']}: width: 99" in p for p in problems)
    assert "port gone: in the spec, not in the RTL" in problems and not any("later" in p for p in problems)
    assert any(p.startswith("section design:") for p in problems)
    refresh_spec(m, tmp_path, "top")
    ports = {p["name"]: p for p in yaml.safe_load(f.read_text(encoding="utf-8"))["ports"]}
    assert ports[first["name"]]["description"] == "mine" and ports[first["name"]]["width"] != "99"
    assert ports["gone"]["missing"] and ports["later"]["state"] == "planned"


def test_markdown_table_and_code():
    h = markdown("| A | B |\n|---|---|\n| 1 | `x` |\n\n```\n<raw>\n```\n")
    assert "<th>A</th>" in h and "<td><code>x</code></td>" in h and "&lt;raw&gt;" in h


def test_draft_spec_needs_no_design(tmp_path):
    folder = new_spec(None, tmp_path, "dma", blocks_planned=["regs", "arbiter"])
    f = folder / "spec.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    assert data["draft"] and [b["state"] for b in data["blocks"]] == ["planned", "planned"]
    assert "block arbiter: not connected" in check_spec(None, tmp_path, "dma")
    data["ports"] = [{"name": "req_i", "direction": "input", "width": "2", "state": "planned"}]
    data["connections"] = [{"from": "req_i", "to": "arbiter", "signals": 2}, {"from": "regs", "to": "arbiter"},
                           {"from": "arbiter", "to": "nothing"}]
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    problems = check_spec(None, tmp_path, "dma")
    assert "connection arbiter -> nothing: no port or block named nothing" in problems
    assert not any("not connected" in p for p in problems)
    h = export_spec(None, tmp_path, "dma").read_text(encoding="utf-8")
    assert "<svg" in h and "arbiter" in h and "none (draft, no RTL)" in h


def test_shells_of_a_draft_compile_and_match_the_spec(tmp_path):
    f = new_spec(None, tmp_path, "dma", blocks_planned=["regs", "arbiter"]) / "spec.yaml"
    data = yaml.safe_load(f.read_text(encoding="utf-8"))
    data["ports"] = [{"name": "clk", "direction": "input", "width": "1", "state": "planned"},
                     {"name": "req_i", "direction": "input", "width": "2", "state": "planned"},
                     {"name": "gnt_o", "direction": "output", "width": "2", "state": "planned"}]
    data["connections"] = [{"from": "clk", "to": "regs"}, {"from": "clk", "to": "arbiter"}, {"from": "req_i", "to": "arbiter"},
                           {"from": "regs", "to": "arbiter", "signals": 4}, {"from": "arbiter", "to": "gnt_o"}]
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    out = write_shells(tmp_path, "dma")
    assert out.name == "rtl" and out.parent.parent == tmp_path / "out" and not (f.parent / "rtl").exists()
    assert write_shells(tmp_path, "dma") != out
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: dma, top: dma}\nsources:\n'
        f"  - {{language: systemverilog, filelist: {(out / 'dma.f').relative_to(tmp_path).as_posix()}}}\n", encoding="utf-8")
    m = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    assert m.error_count == 0, (str(out), [d.message for d in m.diagnostics])
    data["instance"] = "dma"
    f.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert not [p for p in check_spec(m, tmp_path, "dma") if p.startswith(("port ", "block ")) and "planned, now in" not in p]


def test_logic_diagrams_draw_registers_and_muxes(tmp_path):
    (tmp_path / "t.sv").write_text(
        "module t(input logic clk, rst_n, en, sel, input logic [3:0] a, b, output logic [3:0] q, y);\n"
        "  assign y = sel ? a : b;\n"
        "  always_ff @(posedge clk or negedge rst_n)\n"
        "    if (!rst_n) q <= '0; else if (en) q <= a & b;\n"
        "endmodule\n", encoding="utf-8")
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: t, top: t}\nsources:\n'
        "  - {language: systemverilog, files: [t.sv]}\n", encoding="utf-8")
    m = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    h = diagrams(m, "t")
    assert h.count('marker id="la"') == 1 and ">q</text>" in h and ">y</text>" in h and h.count(">a</text>") == 1 and ">DFF<" in h and ">MUX<" in h and "rst !rst_n" in h


def test_dossier_mode_adds_the_design_chapters(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    new_spec(m, tmp_path, "top")
    h = export_spec(m, tmp_path, "top", tmp_path / "d.html", dossier={"filelist": "a.sv"}).read_text(encoding="utf-8")
    assert all(f'id="sec-{x}"' in h for x in ("stats", "chk", "chg", "hier", "fl")) and "a.sv" in h
    assert 'id="sec-hier"' not in export_spec(m, tmp_path, "top", tmp_path / "s.html").read_text(encoding="utf-8")


def test_figures_are_drawn_and_old_sections_are_still_shown(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    folder = new_spec(m, tmp_path, "top") / "sections"
    (folder / "design.md").write_text("```fsm\nIDLE -> RUN : go\nRUN -> IDLE\n```\n\n```timing\nclk : clock 3\n"
                                      "d : x A .\n```\n\n```fsm\nbroken line\n```\n", encoding="utf-8")
    (folder / "operation.md").write_text("# Operation\n\nKept from the former section.\n", encoding="utf-8")
    h = export_spec(m, tmp_path, "top").read_text(encoding="utf-8")
    assert 'aria-label="state machine"' in h and 'aria-label="timing diagram"' in h
    assert "fsm figure not drawn" in h and "broken line" in h and "Kept from the former section." in h


def test_editor_edits_adds_and_removes_sections_without_a_design(tmp_path):
    f = new_spec(None, tmp_path, "dma", blocks_planned=["regs"])
    c = TestClient(create_app(tmp_path, "dma"))
    assert c.post("/api/section/add", json={"id": "security", "title": "Security"}).status_code == 200
    one = c.get("/api/file?id=security").json()
    body = {"id": "security", "text": "Locked registers.\n", "version": one["version"]}
    assert c.post("/api/file", json=body).status_code == 200
    assert c.post("/api/file", json=body).status_code == 422                      # stale
    assert "Locked registers." in c.get("/preview").text
    assert c.post("/api/section/remove", json={"id": "security"}).status_code == 200
    assert "Locked registers." not in c.get("/preview").text
    assert (f / "sections" / "security.md").is_file()
    yml = c.get("/api/file?id=spec.yaml").json()
    assert c.post("/api/file", json={"id": "spec.yaml", "text": "a: [", "version": yml["version"]}).status_code == 422
    assert c.get("/api/file?id=../x").status_code == 422
    assert c.get("/", headers={"host": "evil.example"}).status_code == 400


def test_design_dossier_uses_the_written_spec_and_writes_nothing_without_one(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    model = m.model_copy(update={"project": m.project.model_copy(update={"root_dir": str(tmp_path)})})
    assert 'id="sec-stats"' in design_dossier(model, None) and not (tmp_path / "spec").exists()
    (new_spec(model, tmp_path, "top") / "sections" / "overview.md").write_text("My overview.\n", encoding="utf-8")
    assert "My overview." in design_dossier(model, None)
    assert design_dossier(model, "no.such.scope") is None


def test_reset_value_is_on_the_flip_flop_and_a_leaf_block_is_not_empty(tmp_path):
    (tmp_path / "r.sv").write_text(
        "module r(input logic clk, rst_n, input logic [2:0] d, output logic [2:0] o);\n  logic [2:0] q;\n"
        "  always_ff @(posedge clk or negedge rst_n)\n    if (!rst_n) q <= 3'b0; else q <= d;\n"
        "  assign o = q;\nendmodule\n", encoding="utf-8")
    (tmp_path / "project.yaml").write_text('schema_version: "1.0"\nproject: {name: r, top: r}\nsources:\n'
                                           "  - {language: systemverilog, files: [r.sv]}\n", encoding="utf-8")
    m = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    g = build_logic_graph(m, "r")
    assert not [n for n in g.nodes if n.op.value == "CONST"]
    assert next(n for n in g.nodes if n.op.value == "DFF").params["rst_value"] == "3'b0"
    new_spec(m, tmp_path, "r")
    h = export_spec(m, tmp_path, "r", tmp_path / "r.html").read_text(encoding="utf-8")
    assert "Registers: q" in h and "No sub-blocks at this level" not in h


def test_draft_connections_may_name_block_pins():
    data = {"module": "top", "ports": [{"name": "clk", "direction": "input", "width": "1"}],
            "blocks": [{"name": "gpc"}, {"name": "cmn"}],
            "connections": [{"from": "clk", "to": "gpc.clk_i"}, {"from": "gpc.req_o", "to": "cmn.req_i", "signals": 4}]}
    assert not draft_problems(data)
    files = build_shells(data)
    assert ".clk_i(clk)" in files["top.sv"] and ".req_i(gpc_req_o)" in files["top.sv"]
    assert "output logic [3:0] req_o" in files["gpc.sv"]


def test_draft_blocks_from_existing_rtl_get_no_shell():
    pins = [{"name": "clk", "direction": "input", "width": "1"}, {"name": "q", "direction": "output", "width": "4"}]
    data = {"module": "top", "ports": [{"name": "clk", "direction": "input", "width": "1"}],
            "blocks": [{"name": n, "module": "ip_core", "source": "rtl", "pins": pins} for n in ("u0", "u1")]
            + [{"name": "sink"}],
            "connections": [{"from": "clk", "to": "u0"}, {"from": "clk", "to": "u1.clk"}, {"from": "u0.q", "to": "sink.d"}]}
    assert not draft_problems(data)
    files = build_shells(data)
    assert "ip_core.sv" not in files and "ip_core u1 (" in files["top.sv"] and "[3:0] d" in files["sink.sv"]
    data["connections"].append({"from": "clk", "to": "u0.nope"})
    assert "has no pin nope" in draft_problems(data)[0]
    with pytest.raises(SpecError):
        build_shells(data)


def test_draft_interfaces_expand_into_checked_wired_shells(tmp_path):
    data = {"module": "top", "ports": [], "blocks": [{"name": "gpc"}, {"name": "msys"}],
            "interfaces": [{"block": "gpc", "name": "m_axi", "protocol": "AXI3", "role": "master", "addr": 40, "data": 128},
                           {"block": "msys", "name": "s_axi", "protocol": "AXI3", "role": "slave", "addr": 40, "data": 128},
                           {"name": "s_apb", "protocol": "APB", "role": "slave"},
                           {"block": "gpc", "name": "cfg", "protocol": "APB", "role": "slave"}],
            "connections": [{"from": "gpc.m_axi", "to": "msys.s_axi"}, {"from": "s_apb", "to": "gpc.cfg"}]}
    assert not draft_problems(data)
    for name, text in build_shells(data).items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert "[3:0] m_axi_wid" in (tmp_path / "gpc.sv").read_text() and "[3:0] m_axi_awlen" in (tmp_path / "gpc.sv").read_text()
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: t, top: top}\nsources:\n'
        "  - {language: systemverilog, files: [gpc.sv, msys.sv, top.sv]}\n", encoding="utf-8")
    m = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    assert m.error_count == 0, [d.message for d in m.diagnostics]
    data["interfaces"][1]["data"] = 64
    assert "data width differ" in draft_problems(data)[0]


def test_draft_diagram_names_the_connections():
    data = {"module": "top", "ports": [{"name": "clk", "direction": "input"}], "blocks": [{"name": "gpc"}, {"name": "msys"}],
            "interfaces": [{"block": "gpc", "name": "m_axi", "protocol": "AXI4", "role": "master"},
                           {"block": "msys", "name": "s_axi", "protocol": "AXI4", "role": "slave"}],
            "connections": [{"from": "clk", "to": "gpc.clk_i"}, {"from": "gpc.m_axi", "to": "msys.s_axi"}]}
    svg = draft_diagram(data)
    assert ">clk \u2192 clk_i</text>" in svg and ">AXI4: m_axi \u2192 s_axi</text>" in svg


def test_draft_interface_sidebands_are_generated_and_checked():
    row = {"protocol": "AXI4", "sideband": "awuser:8, ruser:4:s2m"}
    data = {"module": "top", "blocks": [{"name": "gpc"}, {"name": "msys"}],
            "interfaces": [{**row, "block": "gpc", "name": "m_axi", "role": "master"},
                           {**row, "block": "msys", "name": "s_axi", "role": "slave"}],
            "connections": [{"from": "gpc.m_axi", "to": "msys.s_axi"}]}
    assert not draft_problems(data)
    gpc = build_shells(data)["gpc.sv"]
    assert "output logic [7:0] m_axi_awuser" in gpc and "input  logic [3:0] m_axi_ruser" in gpc
    data["interfaces"][1]["sideband"] = "awuser:8"
    assert "sideband signals differ" in draft_problems(data)[0]
    data["interfaces"][1]["sideband"] = "awaddr:8"
    assert "sideband is a list" in draft_problems(data)[0]


def test_draft_connects_the_detected_interface_of_an_rtl_block(tmp_path):
    (tmp_path / "uart.sv").write_text(
        "module uart(input logic s_apb_psel, s_apb_penable, s_apb_pwrite, input logic [31:0] s_apb_paddr, s_apb_pwdata,\n"
        "            output logic [31:0] s_apb_prdata, output logic s_apb_pready);\n"
        "  assign s_apb_prdata = '0; assign s_apb_pready = 1'b1;\nendmodule\n", encoding="utf-8")
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: u, top: uart}\nsources:\n  - {language: systemverilog, files: [uart.sv]}\n',
        encoding="utf-8")
    m = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    bus = rtl_buses(m, "uart")
    assert [(b["protocol"], b["role"]) for b in bus] == [("APB", "slave")]
    pins = rtl_pins(m, "uart")
    data = {"module": "top", "blocks": [{"name": "cpu"}, {"name": "u_uart", "module": "uart", "source": "rtl", "pins": pins, "bus": bus}],
            "interfaces": [{"block": "cpu", "name": "m_apb", "protocol": "APB", "role": "master"}],
            "connections": [{"from": "cpu.m_apb", "to": f"u_uart.{bus[0]['name']}"}]}
    assert not draft_problems(data)
    for name, text in build_shells(data).items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert ".s_apb_paddr(cpu_m_apb_paddr)" in (tmp_path / "top.sv").read_text()
    (tmp_path / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: t, top: top}\nsources:\n  - {language: systemverilog, files: [uart.sv, cpu.sv, top.sv]}\n',
        encoding="utf-8")
    out = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    assert out.error_count == 0, [d.message for d in out.diagnostics]


def test_import_from_design_makes_an_editable_draft(tmp_path):
    from socrtl.services.spec_draft import is_draft
    from socrtl.services.spec_import import import_spec

    soc = Path(__file__).parents[1] / "regression_designs" / "soc_v1"
    m = CompilationManager(None).compile_project(load_project(soc / "project.yaml"), persist=False).model
    folder, notes = import_spec(m, tmp_path, "soc_copy")
    data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8"))
    assert is_draft(tmp_path, "soc_copy") and data["imported_from"] == "soc_top (soc_top)"
    assert {b["name"] for b in data["blocks"]} == {"u_cluster", "u_cpu", "u_ddr", "u_noc", "u_smmu"}
    wires = {(c["from"], c["to"]) for c in data["connections"]}
    assert ("u_cpu.m_wdata", "u_noc.s0_wdata") in wires and ("u_cluster.irq", "u_cpu.irq_i") in wires
    assert any("u_smmu.bypass" in n for n in notes) and any("glue logic" in n for n in notes)
    assert not [p for p in draft_problems(data) if "no port or block" in p or "has no pin" in p]
    with pytest.raises(SpecError):
        import_spec(m, tmp_path, "soc_copy")


def test_block_diagram_has_a_legend_for_the_colours_it_uses():
    svg = draft_diagram({"module": "m", "ports": [], "connections": [], "blocks": [
        {"name": "u_fifo", "module": "fifo"}, {"name": "u_x", "module": "x", "color": "red"}]})
    legend = svg.split('aria-label="colour legend"')[1]
    assert "memory / buffer" in legend and "set by hand: u_x" in legend and "bus / interface" not in legend


def test_registers_are_suggested_from_the_address_decode():
    from socrtl.services.spec_registers import module_registers

    rows = module_registers("""module r(input logic clk, input logic [7:0] paddr, input logic [31:0] pwdata, output logic [31:0] prdata);
      localparam logic [7:0] A_CTRL = 8'h00;
      logic [31:0] ctrl_q; logic [3:0] status_q; logic other_q;
      always_ff @(posedge clk) begin
        other_q <= 1'b1;
        case (paddr)
          A_CTRL: ctrl_q <= pwdata;
          default: ;
        endcase
      end
      always_comb case (paddr)
        A_CTRL: prdata = ctrl_q;
        8'h04: prdata = {28'd0, status_q};
        default: prdata = '0;
      endcase
    endmodule""")
    assert [(r["offset"], r["name"], r["access"], r["bits"]) for r in rows] == [
        ("8'h00", "ctrl_q", "RW", "31:0"), ("8'h04", "status_q", "RO", "3:0")]


def test_an_ip_block_brings_its_ports_interfaces_and_spec(tmp_path):
    from socrtl.services.ip_service.catalog import IPCatalog
    from socrtl.services.spec_ip import ip_block, ip_spec_notes

    good = Path(__file__).parents[1] / "ip_catalog" / "uart" / "1.0.0"
    shutil.copytree(good, tmp_path / "cat")
    loaded = IPCatalog.scan([tmp_path / "cat"]).get("uart")
    sections = Path(loaded.root) / "spec" / "sections"
    sections.mkdir(parents=True)
    (sections.parent / "spec.yaml").write_text("module: uart_top\n", encoding="utf-8")
    (sections / "overview.md").write_text("# Overview\n\nSends bytes.\n\n## Frames\n\n8N1.\n", encoding="utf-8")
    block = ip_block(loaded)
    assert block["module"] == "uart_top" and block["source"] == "rtl"
    assert [(b["protocol"], b["role"]) for b in block["bus"]] == [("APB", "slave")]
    notes = ip_spec_notes(block)
    assert "### Overview" in notes and "Sends bytes." in notes and "### Frames" in notes


def test_typed_pins_of_a_planned_block_are_in_its_shell():
    files = build_shells({"module": "top", "ports": [], "connections": [], "blocks": [
        {"name": "u_a", "module": "a", "pins": [{"name": "req", "direction": "input", "width": "4"}]}]})
    assert "req" in files["a.sv"] and "[3:0]" in files["a.sv"]


def test_stream_interfaces_connect_with_custom_prefixes():
    data = {"module": "top", "ports": [], "blocks": [{"name": "a", "module": "a"}, {"name": "b", "module": "b"}],
            "interfaces": [{"block": "a", "name": "out", "protocol": "AXI4-Stream", "role": "master", "data": "64", "prefix": "M_AXIS_"},
                           {"block": "b", "name": "in", "protocol": "AXI4-Stream", "role": "slave", "data": "64"}],
            "connections": [{"from": "a.out", "to": "b.in"}]}
    assert draft_problems(data) == []
    files = build_shells(data)
    assert "M_AXIS_tdata" in files["a.sv"] and "in_tdata" in files["b.sv"] and "M_AXIS_tready" in files["a.sv"]


def test_a_spec_elsewhere_is_shown_and_copied_without_being_changed(tmp_path):
    from socrtl.services.spec_external import copy_in, render_external

    other = tmp_path / "other" / "spec" / "dma"
    (other / "sections").mkdir(parents=True)
    (other / "spec.yaml").write_text("module: dma\ndraft: true\ninstance: null\nports: []\nblocks: []\nconnections: []\n", encoding="utf-8")
    (other / "sections" / "overview.md").write_text("# Overview\n\nMoves data.\n", encoding="utf-8")
    before = sorted((p.name, p.stat().st_mtime_ns) for p in other.rglob("*"))
    assert "Moves data." in render_external(str(other / "spec.yaml"))
    target = copy_in(str(other), tmp_path / "mine", "dma2")
    assert (target / "sections" / "overview.md").is_file()
    assert sorted((p.name, p.stat().st_mtime_ns) for p in other.rglob("*")) == before
    with pytest.raises(SpecError):
        copy_in(str(other), tmp_path / "mine", "dma2")


def test_drawing_figure_draws_shapes_gates_and_wires():
    from socrtl.services.spec_figures import figure

    kinds = ["box", "rounded", "ellipse", "diamond", "triangle", "parallelogram", "hexagon", "cylinder", "arrow", "text",
             "and", "nand", "or", "nor", "xor", "xnor", "not", "buffer", "mux", "demux", "dff", "latch"]
    source = "\n".join(f'shape s{i} {k} blue "{k}"' for i, k in enumerate(kinds)) + '\nwire s0 s1 bus pin 2 "data"\nwire s1 s0 arrow'
    svg = figure("drawing", source)
    assert 'aria-label="drawing"' in svg and "data</text>" in svg and "not drawn" not in svg
    assert "not drawn" in figure("drawing", "wire a b")


def test_timing_shows_clock_frequency_and_colours():
    from socrtl.services.spec_figures import figure

    svg = figure("timing", "clk : clock 4 100 MHz 2@green\nreq [red] : 0 1@yellow . x\nold : 0 1")
    assert "clk (100 MHz)" in svg and "#c62828" in svg and "#fff3b0" in svg and "#dcefd9" in svg and "not drawn" not in svg
    assert "unknown colour" in figure("timing", "a [pink] : 0 1")


def test_vhdl_registers_and_workflow_layout():
    from socrtl.services.spec_figures import figure
    from socrtl.services.spec_registers import vhdl_registers

    rows = vhdl_registers("""architecture rtl of r is
      constant A_CTRL : std_logic_vector(7 downto 0) := x"00";
      signal ctrl_q : std_logic_vector(31 downto 0); signal status_q : std_logic;
    begin
      process(clk) begin
        ctrl_q <= (others => '0');
        case paddr is
          when A_CTRL => ctrl_q <= pwdata;
          when others => null;
        end case;
      end process;
      process(all) begin
        case paddr is
          when x"04" => prdata <= status_q;
          when others => prdata <= (others => '0');
        end case;
      end process;
    end architecture;""")
    assert [(r["offset"], r["name"], r["access"], r["bits"]) for r in rows] == [
        ('x"00"', "ctrl_q", "RW", "31:0"), ('x"04"', "status_q", "RO", "0")]
    svg = figure("drawing", 'direction down\\nshape a terminator green "Start"\\nshape b diamond blue "OK?"\\nwire a b\\nwire b a arrow "no"'.replace("\\n", chr(10)))
    assert 'aria-label="drawing"' in svg and "not drawn" not in svg


def test_vhdl_shells_compile_with_ghdl(tmp_path):
    from socrtl.services.spec_shells_vhdl import to_vhdl

    files = to_vhdl(build_shells({"module": "top", "blocks": [{"name": "u_a", "module": "a"}, {"name": "u_b", "module": "b"}],
                                  "ports": [{"name": "clk", "direction": "input"}, {"name": "din", "direction": "input", "width": "8"},
                                            {"name": "dout", "direction": "output", "width": "8"}],
                                  "connections": [{"from": "clk", "to": "u_a.clk"}, {"from": "din", "to": "u_a.d"},
                                                  {"from": "u_a.q", "to": "u_b.d", "signals": 8}, {"from": "u_b.q", "to": "dout"}]}))
    order = files.pop("top.f").split()
    assert order == ["a.vhd", "b.vhd", "top.vhd"]
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "project.yaml").write_text('schema_version: "1.0"\nproject:\n  name: v\n  top: top\nsources:\n  - language: vhdl\n'
                                           f"    files: [{', '.join(order)}]\n", encoding="utf-8")
    model = CompilationManager(None).compile_project(load_project(tmp_path / "project.yaml"), persist=False).model
    assert model.compilation.status.value == "ok", [d.message for d in model.diagnostics]
    assert {i.path.split(".")[-1] for i in model.instances} == {"top", "u_a", "u_b"}
    with pytest.raises(SpecError):
        to_vhdl(build_shells({"module": "top", "ports": [{"name": "signal", "direction": "input"}], "blocks": [], "connections": []}))


def test_interfaces_are_found_from_pins_and_wiring_and_outer_blocks_drawn():
    from socrtl.services import spec_interfaces as SI
    from socrtl.services.spec_context import context_diagram, find_interfaces

    def block(name, prefix, role):
        pins = [{"name": f"{prefix}_{n}", "width": "1", "direction": "output" if (f == "m2s") == (role == "master") else "input"}
                for n, _w, f in SI.PROTOCOLS["APB"]]
        return {"name": name, "pins": pins}

    a, b = block("cpu", "m_apb", "master"), block("uart", "s_apb", "slave")
    wires = []
    for n, _w, f in SI.PROTOCOLS["APB"]:
        ends = (f"cpu.m_apb_{n}", f"uart.s_apb_{n}")
        wires.append(dict(zip(("from", "to"), ends if f == "m2s" else ends[::-1])))
    got = find_interfaces({"blocks": [a, b], "connections": wires})
    assert [(x["block"], x["row"]["protocol"], x["row"]["role"]) for x in got["interfaces"]] == [("cpu", "APB", "master"), ("uart", "APB", "slave")]
    assert [(x["from"], x["to"], len(x["replaces"])) for x in got["connections"]] == [("cpu.m_apb", "uart.s_apb", 10)]
    assert find_interfaces({"blocks": [a, b], "connections": wires[:-1]})["connections"] == []   # one wire missing: kept single
    svg = context_diagram({"module": "top", "outer": [{"name": "Host"}], "outer_links": [{"outer": "Host", "port": "s_apb", "direction": "both"}]})
    assert "System context" in svg and "Host" in svg and "s_apb" in svg and "not drawn" not in svg
    assert context_diagram({"module": "top"}) == ""


def test_bom_in_spec_yaml_and_stream_address_width_is_ignored(tmp_path):
    from socrtl.services.spec_export import render_spec

    (tmp_path / "spec" / "b").mkdir(parents=True)
    (tmp_path / "spec" / "b" / "spec.yaml").write_text("module: b\ndraft: true\ninstance: null\n", encoding="utf-8-sig")
    assert "<html" in render_spec(None, tmp_path, "b")
    data = {"module": "t", "ports": [], "blocks": [{"name": n, "module": n} for n in "ab"],
            "interfaces": [{"block": "a", "name": "o", "protocol": "AXI4-Stream", "role": "master", "addr": "40"},
                           {"block": "b", "name": "i", "protocol": "AXI4-Stream", "role": "slave"}],
            "connections": [{"from": "a.o", "to": "b.i"}]}
    assert draft_problems(data) == []


def test_interfaces_with_bare_signal_names_are_found():
    from socrtl.services import spec_interfaces as SI
    from socrtl.services.spec_context import find_interfaces

    pins = [{"name": n, "direction": "input" if f == "m2s" else "output", "width": 1} for n, _w, f in SI.PROTOCOLS["APB"]]
    got = find_interfaces({"blocks": [{"name": "uart", "pins": pins}]})
    assert [(x["row"]["name"], x["row"]["protocol"], x["row"]["role"]) for x in got["interfaces"]] == [("apb", "APB", "slave")]


def test_section_list_with_blank_and_comment_lines_is_replaced_whole(tmp_path):
    import yaml

    from socrtl.services.spec_service import add_section

    spec = tmp_path / "spec" / "ip" / "spec.yaml"
    spec.parent.mkdir(parents=True)
    spec.write_text("module: ip\nsections:\n- id: overview\n  type: text\n\n# kept by hand\n- id: notes\n  type: text\nstatus: draft\n")
    add_section(tmp_path, "ip", "extra", "Extra")
    data = yaml.safe_load(spec.read_text())
    assert [s["id"] for s in data["sections"]] == ["overview", "notes", "extra"] and data["status"] == "draft"


def test_two_buses_with_bare_names_on_one_block_are_both_found():
    from socrtl.services import spec_interfaces as SI
    from socrtl.services.spec_context import find_interfaces

    pins = [{"name": n, "direction": "input" if f == "m2s" else "output", "width": 1}
            for p in ("APB", "AXI4-Stream") for n, _w, f in SI.PROTOCOLS[p]]
    got = find_interfaces({"blocks": [{"name": "uart", "pins": pins}]})
    assert sorted(x["row"]["protocol"] for x in got["interfaces"]) == ["APB", "AXI4-Stream"]
