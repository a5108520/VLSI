"""Phase F: logical interfaces on top of the endpoint graph."""

from __future__ import annotations

import json
import warnings

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app
from socrtl.model.schema import Severity
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.interface_service import (
    ERROR,
    PASS,
    PROTOCOLS,
    WARNING,
    build_interface_groups,
    find_links,
)
from socrtl.services.interface_service.inference import _lower_matches
from socrtl.services.interface_service.protocols import (
    AXI4_ONLY,
    classify_axi,
    role_for,
    width_parameters,
)
from socrtl.services.project_service import load_project
from socrtl.services.query_service.schematic import scope_graph

warnings.filterwarnings("ignore", category=DeprecationWarning)
runner = CliRunner()
TOP = "axi_soc"


def group(m, inst, name):
    hits = [g for g in m.interface_groups if g.id == f"if:{inst}/{name}"]
    assert len(hits) == 1, f"if:{inst}/{name}: {len(hits)}"
    return hits[0]


def row(link, check):
    hits = [r for r in link.rows if r.check == check]
    assert len(hits) == 1, f"{check}: {[r.check for r in link.rows]}"
    return hits[0]


@pytest.fixture
def axi(compile_design):
    return compile_design("axi_soc")[1].model


def compile_variant(design, store, name="axi_soc", edits=(), yaml_extra=""):
    """Copy a corpus design, apply (file, old, new) text edits, optionally extend project.yaml."""
    root = design(name)
    for rel, old, new in edits:
        p = root / rel
        txt = p.read_text()
        assert old in txt, (rel, old)
        p.write_text(txt.replace(old, new))
    if yaml_extra:
        (root / "project.yaml").write_text((root / "project.yaml").read_text() + yaml_extra)
    return CompilationManager(store).compile_project(load_project(root / "project.yaml")).model


def compile_text(tmp_path, store, sv: str, top: str = "top"):
    (tmp_path / "t.sv").write_text(sv)
    (tmp_path / "project.yaml").write_text(
        f'schema_version: "1.0"\nproject: {{name: t, top: {top}}}\n'
        'sources: [{language: systemverilog, files: [t.sv]}]\n')
    return CompilationManager(store).compile_project(load_project(tmp_path / "project.yaml")).model


# ------------------------------------------------------------ protocol tables
def test_protocol_tables():
    axi = PROTOCOLS["AXI4"]
    assert len(axi.required) == 16 and "awaddr" in axi.required and "awid" not in axi.required
    assert axi.member("awvalid").flow == "m2s" and axi.member("awready").flow == "s2m"
    assert axi.member("bready").flow == "m2s" and axi.member("rvalid").flow == "s2m"
    lite = PROTOCOLS["AXI4-Lite"]
    assert not ({m.name for m in lite.members} & AXI4_ONLY)
    assert {"APB", "AHB", "CHI", "AXI4", "AXI4-Lite"} == set(PROTOCOLS)
    assert PROTOCOLS["CHI"].check_links is False


def test_classify_role_and_widths():
    assert classify_axi({"awaddr", "awvalid"}) == "AXI4-Lite"
    assert classify_axi({"awaddr", "awlen"}) == "AXI4"
    assert role_for(PROTOCOLS["AXI4"], {"awvalid": "output", "arvalid": "output"}) == "master"
    assert role_for(PROTOCOLS["AXI4"], {"awvalid": "input"}) == "slave"
    assert role_for(PROTOCOLS["AXI4"], {"awvalid": "output", "arvalid": "input"}) is None
    p = width_parameters(PROTOCOLS["AXI4"], {"awaddr": 48, "wdata": 128, "awid": None})
    assert p == {"ADDR_WIDTH": 48, "DATA_WIDTH": 128, "ID_WIDTH": 0, "USER_WIDTH": 0}
    assert width_parameters(PROTOCOLS["APB"], {"paddr": 12, "pwdata": 32}) == {"ADDR_WIDTH": 12, "DATA_WIDTH": 32}


def test_naming_requires_a_separator_prefix():
    axi = PROTOCOLS["AXI4"]
    assert _lower_matches("m_awaddr", axi) == ("m_", "awaddr")
    assert _lower_matches("awaddr", axi) == ("", "awaddr")
    assert _lower_matches("s00_axi_wdata", axi) == ("s00_axi_", "wdata")
    assert _lower_matches("hwdata", axi) is None  # AHB's hwdata must not look like AXI's wdata
    assert _lower_matches("AXI_M_AWADDR", axi) == ("AXI_M_", "awaddr")  # case-insensitive, prefix kept


# ------------------------------------------------------------------ inference
def test_axi_soc_groups(axi):
    m = group(axi, "axi_soc.u_gpu", "axi_m")
    assert (m.protocol, m.role, m.source, m.kind, m.prefix) == ("AXI4", "master", "INFERRED", "bus", "axi_m_")
    assert len(m.members) == 30 and m.missing_required == ()
    assert m.parameters == {"ADDR_WIDTH": 48, "DATA_WIDTH": 128, "ID_WIDTH": 8, "USER_WIDTH": 4}
    s = group(axi, "axi_soc.u_noc", "gpu_s")
    assert (s.protocol, s.role) == ("AXI4", "slave") and len(s.members) == 29
    assert s.parameters["ID_WIDTH"] == 6 and s.parameters["USER_WIDTH"] == 0
    apb = group(axi, "axi_soc.u_apbm", "apb")
    assert (apb.protocol, apb.role, len(apb.members)) == ("APB", "master", 7)
    assert group(axi, "axi_soc.u_apbs", "apb").role == "slave"


def test_members_reference_endpoints_not_copies(axi):
    ep = {e.id: e for e in axi.endpoints}
    for g in axi.interface_groups:
        for mem in g.members:
            assert mem.endpoint_id in ep and ep[mem.endpoint_id].name == mem.port_name
            assert ep[mem.endpoint_id].instance_id == g.instance_id


def test_single_signal_groups(axi):
    assert (group(axi, "axi_soc.u_gpu", "clk").kind, group(axi, "axi_soc.u_gpu", "clk").role) == ("clock", "sink")
    rst = group(axi, "axi_soc.u_gpu", "rst_n")
    assert (rst.kind, rst.polarity) == ("reset", "active_low")
    irq = group(axi, "axi_soc.u_gpu", "irq")
    assert (irq.kind, irq.role, irq.protocol) == ("interrupt", "source", "interrupt")
    assert group(axi, "axi_soc.u_gpu", "scan_mode").kind == "dft"
    assert group(axi, "axi_soc", "gpu_irq").role == "source"


def test_every_port_is_in_at_most_one_group(axi):
    seen: dict[str, str] = {}
    for g in axi.interface_groups:
        for mem in g.members:
            assert mem.endpoint_id not in seen, (mem.endpoint_id, g.id, seen[mem.endpoint_id])
            seen[mem.endpoint_id] = g.id


def test_partial_axi_like_ports_are_not_claimed_as_an_interface(compile_design):
    m = compile_design("soc_v1")[1].model  # cpu has only m_awaddr/m_awvalid/m_awready/m_wdata
    assert not [g for g in m.interface_groups if g.kind == "bus"]
    assert {g.kind for g in m.interface_groups} == {"clock", "reset", "interrupt", "dft"}
    assert group(m, "soc_top", "dft_en").kind == "dft"


def test_incomplete_but_mostly_complete_interface_is_flagged(tmp_path, store):
    ports = ("awaddr awvalid awready wdata wvalid wready bvalid bready araddr arvalid arready "
             "rdata rvalid rready").split()  # 14/16 required: bresp and rresp missing
    outs = {"awaddr", "awvalid", "wdata", "wvalid", "bready", "araddr", "arvalid", "rready"}
    decl = ",\n".join(f"    {'output' if p in outs else 'input'} logic m_{p}" for p in ports)
    m = compile_text(tmp_path, store, f"module top (\n{decl}\n);\nendmodule\n")
    g = group(m, "top", "m")
    assert (g.protocol, g.role) == ("AXI4-Lite", "master")
    assert set(g.missing_required) == {"bresp", "rresp"}
    f = [x for x in m.check_findings if x.check_id == "IF007"]
    assert len(f) == 1 and f[0].severity == Severity.WARNING
    assert set(f[0].evidence["missing"]) == {"bresp", "rresp"}


def test_ahb_and_chi_are_recognised(tmp_path, store):
    ahb = ["input logic h_clk", "output logic [31:0] ahb_haddr", "output logic [1:0] ahb_htrans",
           "output logic ahb_hwrite", "output logic [31:0] ahb_hwdata", "input logic [31:0] ahb_hrdata",
           "input logic ahb_hresp", "input logic ahb_hready"]
    chi = ["output logic txreqflitv", "output logic [7:0] txreqflit", "input logic txreqlcrdv",
           "input logic rxrspflitv", "input logic [7:0] rxrspflit", "output logic rxrsplcrdv",
           "output logic txdatflitv", "output logic [7:0] txdatflit", "input logic txdatlcrdv",
           "input logic rxdatflitv", "input logic [7:0] rxdatflit", "output logic rxdatlcrdv"]
    m = compile_text(tmp_path, store, "module top (\n" + ",\n".join(f"    {p}" for p in ahb + chi) + "\n);\nendmodule\n")
    a = group(m, "top", "ahb")
    assert (a.protocol, a.role, a.parameters) == ("AHB", "master", {"ADDR_WIDTH": 32, "DATA_WIDTH": 32})
    chi_g = [g for g in m.interface_groups if g.protocol == "CHI"]
    assert len(chi_g) == 1 and chi_g[0].role == "master" and len(chi_g[0].members) == 12


# ------------------------------------------------------ metadata source priority
def test_sv_interface_ports_are_groups_with_interface_members(compile_design):
    m = compile_design("interface_package")[1].model
    g = group(m, "top.u_c", "b")
    assert (g.source, g.protocol, g.role) == ("SV_INTERFACE", "custom", "slave")  # modport 'sink'
    assert [x.name for x in g.members] == ["valid"]
    assert g.members[0].endpoint_id == "ep:top.bi.valid"


def test_user_declaration_beats_inference_and_is_not_duplicated(design, store):
    m = compile_variant(design, store, yaml_extra="""
interfaces:
  - {definition: noc_ip, name: gpu_slave, protocol: AXI4, role: slave, prefix: gpu_s_}
  - {definition: gpu_ip, name: main_rst, kind: reset, ports: {rst: rst_n}, polarity: active_high}
""")
    g = group(m, "axi_soc.u_noc", "gpu_slave")
    assert g.source == "USER_DEFINED" and len(g.members) == 29 and g.prefix == "gpu_s_"
    assert not [x for x in m.interface_groups if x.id == "if:axi_soc.u_noc/gpu_s"]  # inferred twin absent
    rst = group(m, "axi_soc.u_gpu", "main_rst")
    assert rst.source == "USER_DEFINED" and rst.polarity == "active_high"  # user overrides the guess
    assert not [x for x in m.interface_groups if x.id == "if:axi_soc.u_gpu/rst_n"]


def test_source_priority_order_is_the_spec_order():
    from socrtl.services.interface_service import SOURCES

    assert SOURCES == ("SV_INTERFACE", "IP_MANIFEST", "USER_DEFINED", "INFERRED")


def test_priority_manifest_over_user_over_inferred(axi):
    manifest = [{"definition": "gpu_ip", "name": "mg", "kind": "reset", "ports": {"r": "rst_n"}}]
    user = [{"definition": "gpu_ip", "name": "ug", "kind": "reset", "ports": {"r": "rst_n"}},
            {"definition": "gpu_ip", "name": "clk_u", "kind": "clock", "ports": {"c": "clk"}}]
    groups, notes = build_interface_groups(axi, user, manifest)
    names = {g.id.split("/")[-1]: g.source for g in groups if g.id.startswith("if:axi_soc.u_gpu/")}
    assert names["mg"] == "IP_MANIFEST" and "ug" not in names  # user decl lost the contested port
    assert names["clk_u"] == "USER_DEFINED" and "rst_n" not in names and "clk" not in names
    assert any("ug" in n and "already belong to a higher-priority interface" in n for n in notes)


def test_bad_declarations_are_reported_not_dropped_silently(design, store):
    m = compile_variant(design, store, yaml_extra="""
interfaces:
  - {definition: gpu_ip, name: ghost, kind: dft, ports: {x: no_such_port}}
  - {definition: gpu_ip, name: vague}
""")
    msgs = [d.message for d in m.diagnostics if d.code == "interface-declaration"]
    assert any("unknown port(s) no_such_port" in x for x in msgs)
    assert any("needs `ports` or `prefix`+`protocol`" in x for x in msgs)
    assert not [g for g in m.interface_groups if g.name in ("ghost", "vague")]
    assert group(m, "axi_soc.u_gpu", "scan_mode")  # inference still ran for the rest


def test_declarations_change_the_snapshot_id(design, store):
    a = compile_variant(design, store)
    b = compile_variant(design, store, yaml_extra="interfaces:\n  - {definition: gpu_ip, name: x, kind: dft, ports: {s: scan_mode}}\n")
    assert a.snapshot_id != b.snapshot_id


@pytest.mark.parametrize("bad", [
    {"definition": "d"}, {"definition": "d", "name": "n", "role": "boss"},
    {"definition": "d", "name": "n", "kind": "weird"}, {"definition": "d", "name": "n", "x": 1},
])
def test_manifest_schema_rejects_bad_interface_declarations(bad):
    from socrtl.services.project_service import validate_manifest

    doc = {"schema_version": "1.0", "project": {"name": "p", "top": "t"},
           "sources": [{"language": "systemverilog", "files": ["a.sv"]}], "interfaces": [bad]}
    assert validate_manifest(doc)


# ------------------------------------------------------------ link analysis
def test_axi_link_report_matches_the_spec_example(axi):
    (apb, axi_link) = find_links(axi)
    assert (axi_link.a.id, axi_link.b.id) == ("if:axi_soc.u_gpu/axi_m", "if:axi_soc.u_noc/gpu_s")
    assert row(axi_link, "Protocol").status == PASS
    assert row(axi_link, "Roles").status == PASS
    assert (row(axi_link, "ADDR_WIDTH").left, row(axi_link, "ADDR_WIDTH").status) == ("48", PASS)
    assert (row(axi_link, "DATA_WIDTH").left, row(axi_link, "DATA_WIDTH").status) == ("128", PASS)
    idw = row(axi_link, "ID_WIDTH")
    assert (idw.left, idw.right, idw.status) == ("8", "6", ERROR)
    opt = row(axi_link, "Optional member AWUSER")
    assert (opt.left, opt.right, opt.status) == ("present", "absent", WARNING)
    assert row(axi_link, "Required members").status == PASS
    assert axi_link.status == ERROR
    assert len(axi_link.connected) == 29 and not axi_link.mismatched
    assert apb.status == PASS and [r.status for r in apb.rows] == [PASS] * 5


def test_link_findings(axi):
    f = {(x.check_id, x.severity.value): x for x in axi.check_findings if x.check_id.startswith("IF")}
    assert set(f) == {("IF004", "error"), ("IF005", "warning")}
    e = f[("IF004", "error")]
    assert e.category == "interface" and e.instance_path == "axi_soc.u_gpu"
    assert e.evidence["left"] == "8" and e.evidence["right"] == "6"
    assert e.evidence["table"][0][0] == "Protocol"
    assert "ID_WIDTH 8 vs 6" in e.message and "initiator ID is wider" in e.message


def test_id_widening_is_only_a_warning(design, store):
    m = compile_variant(design, store, edits=[("rtl/axi_soc.sv", "gpu_ip u_gpu (", "gpu_ip #(.ID_W(4)) u_gpu (")])
    (_, link) = find_links(m)
    r = row(link, "ID_WIDTH")
    assert (r.left, r.right, r.status) == ("4", "6", WARNING)


def test_address_width_mismatch(design, store):
    m = compile_variant(design, store, edits=[("rtl/axi_soc.sv", "noc_ip u_noc (", "noc_ip #(.ADDR_W(40)) u_noc (")])
    (_, link) = find_links(m)
    assert (row(link, "ADDR_WIDTH").left, row(link, "ADDR_WIDTH").right, row(link, "ADDR_WIDTH").status) == ("48", "40", ERROR)
    assert any(x.check_id == "IF003" and x.severity == Severity.ERROR for x in m.check_findings)


def test_role_conflict_and_protocol_mismatch(design, store):
    conflict = compile_variant(design, store, yaml_extra=(
        "interfaces:\n  - {definition: noc_ip, name: gpu_s, protocol: AXI4, role: master, prefix: gpu_s_}\n"))
    (_, link) = find_links(conflict)
    assert row(link, "Roles").status == ERROR and "master connected to master" in row(link, "Roles").detail
    assert any(x.check_id == "IF002" for x in conflict.check_findings)
    # a user declaration forcing AXI4-Lite on one side is a protocol mismatch (and stops there)
    lite = compile_variant(design, store, yaml_extra=(
        "interfaces:\n  - {definition: noc_ip, name: gpu_s, protocol: AXI4-Lite, prefix: gpu_s_}\n"))
    lk = [l for l in find_links(lite) if l.a.protocol != "APB"]
    assert lk and row(lk[0], "Protocol").status == ERROR
    assert [r.check for r in lk[0].rows] == ["Protocol", "Roles"]  # no parameter comparison across protocols
    assert any(x.check_id == "IF001" for x in lite.check_findings)


def test_required_member_not_connected(design, store):
    m = compile_variant(design, store, edits=[("rtl/axi_soc.sv", ".axi_m_arvalid(arvalid)", ".axi_m_arvalid()")])
    link = next(l for l in find_links(m) if l.a.protocol == "AXI4")
    r = row(link, "Required members connected")
    assert r.status == ERROR and "arvalid" in r.detail
    f = [x for x in m.check_findings if x.check_id == "IF006"]
    assert len(f) == 1 and f[0].severity == Severity.ERROR


def test_interface_findings_have_stable_fingerprints(design, store):
    a = compile_variant(design, store)
    b = compile_variant(design, store, edits=[("rtl/axi_soc.sv", "module axi_soc (", "// shifted\n\n\nmodule axi_soc (")])
    fp = lambda m: sorted(x.fingerprint for x in m.check_findings if x.check_id.startswith("IF"))  # noqa: E731
    assert fp(a) == fp(b) and fp(a)


# --------------------------------------------------------------- schematic
def test_connected_interfaces_are_one_edge_in_the_schematic(axi):
    g = scope_graph(axi, TOP)
    ie = [e for e in g.edges if e.kind == "interface"]
    assert {(e.source.split(".")[-1], e.target.split(".")[-1], e.label, e.signal_count, e.bidirectional)
            for e in ie} == {("u_gpu", "u_noc", "AXI4", 29, True), ("u_apbm", "u_apbs", "APB", 7, True)}
    axi_e = next(e for e in ie if e.label == "AXI4")
    assert axi_e.issue == "error"  # carries the worst IF finding
    assert axi_e.interfaces == ("if:axi_soc.u_gpu/axi_m", "if:axi_soc.u_noc/gpu_s")
    assert len(axi_e.signals) == 29  # expandable to every member signal
    # no leftover per-signal wires between the same pair of nodes
    plain = [e for e in g.edges if e.kind != "interface" and {e.source, e.target}
             == {"axi_soc.u_gpu", "axi_soc.u_noc"}]
    assert plain == []


def test_nodes_list_interfaces_instead_of_raw_ports(axi):
    g = scope_graph(axi, TOP)
    gpu = next(n for n in g.nodes if n.id == "axi_soc.u_gpu")
    ifs = next(p for p in gpu.port_groups if p.group == "Interfaces")
    assert ifs.count == 1 and len(ifs.interfaces) == 1 and "axi_m" in ifs.interfaces[0]
    assert "AXI4 master" in ifs.interfaces[0].replace("·", "").replace("  ", " ")
    assert sum(p.count for p in gpu.port_groups) == 5  # clk+rst, 1 interface, irq, scan_mode


def test_small_groups_are_not_turned_into_interface_edges(compile_design):
    m = compile_design("soc_v1")[1].model  # no bus interfaces: nothing collapses
    assert not [e for e in scope_graph(m, "soc_top").edges if e.kind == "interface"]


# --------------------------------------------------------------------- CLI
@pytest.fixture
def db(design, tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    path = tmp_path / "axi.db"
    r = runner.invoke(app, ["compile", str(design("axi_soc") / "project.yaml"), "--db", str(path)])
    assert r.exit_code == 0, r.output
    return path


def run(db, *args):
    return runner.invoke(app, [*[str(a) for a in args], "--db", str(db)])


def test_cli_interfaces_listing_and_filters(db):
    r = run(db, "interfaces")
    assert r.exit_code == 0 and "18 interface(s)" in r.stdout
    assert "axi_soc.u_gpu/axi_m" in r.stdout and "ID_WIDTH=8" in r.stdout
    r = run(db, "interfaces", "--protocol", "AXI4")
    assert "2 interface(s)" in r.stdout
    r = run(db, "interfaces", "--instance", "axi_soc.u_noc", "--protocol", "axi4")
    assert "1 interface(s)" in r.stdout and "gpu_s" in r.stdout
    assert "1 interface(s)" in run(db, "interfaces", "--instance", "axi_soc.u_gpu", "--protocol", "interrupt").stdout
    assert "0 interface(s)" in run(db, "interfaces", "--source", "USER_DEFINED").stdout


def test_cli_links_prints_the_compatibility_table(db):
    r = run(db, "interfaces", "--links")
    assert "axi_soc.u_gpu/axi_m  ->  axi_soc.u_noc/gpu_s   [ERROR]" in r.stdout
    assert "ID_WIDTH" in r.stdout and "ERROR  initiator ID is wider than the target ID" in r.stdout
    assert "Optional member AWUSER" in r.stdout and "[PASS]" in r.stdout
    js = json.loads(run(db, "interfaces", "--links", "--json").stdout)
    assert {l["status"] for l in js} == {"PASS", "ERROR"}
    assert run(db, "check", "--category", "interface", "--no-fail").stdout.count("IF0") >= 2


def test_cli_interfaces_json(db):
    js = json.loads(run(db, "interfaces", "--json").stdout)
    assert len(js) == 18 and {g["source"] for g in js} == {"INFERRED"}


def test_api_interfaces_and_links(db):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app

    c = TestClient(create_app(db))
    ifs = c.get("/api/interfaces", params={"instance": "axi_soc.u_gpu"}).json()
    assert {g["name"] for g in ifs} == {"axi_m", "clk", "rst_n", "irq", "scan_mode"}
    assert next(g for g in ifs if g["name"] == "axi_m")["instance_path"] == "axi_soc.u_gpu"
    assert [g["name"] for g in c.get("/api/interfaces", params={"protocol": "apb"}).json()] == ["apb", "apb"]
    links = c.get("/api/interface_links").json()
    axi_l = next(l for l in links if l["protocol"] == "AXI4")
    assert axi_l["status"] == "ERROR" and axi_l["connected_members"] == 29
    rows = {r["check"]: r for r in axi_l["rows"]}
    assert rows["ID_WIDTH"]["left"] == "8" and rows["ID_WIDTH"]["status"] == "ERROR"
    assert rows["Optional member AWUSER"]["status"] == "WARNING"
    assert rows["Protocol"]["status"] == "PASS"
    paths = c.get("/openapi.json").json()["paths"]
    assert "/api/interfaces" in paths and "/api/interface_links" in paths
