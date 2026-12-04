"""Phase E (backend): schematic scope graph, port grouping and the REST API."""

from __future__ import annotations

import warnings

import pytest

from socrtl.services.query_service.portgroups import GROUPS, port_group
from socrtl.services.query_service.schematic import BOUNDARY, CONST, LOGIC, scope_graph

warnings.filterwarnings("ignore", category=DeprecationWarning)

SOC, GPU = "soc_top", "soc_top.u_cluster.u_accel.u_gpu"


@pytest.fixture
def soc(compile_design):
    return compile_design("soc_v1")[1]


def edge(g, a, b):
    hits = [e for e in g.edges if e.source == a and e.target == b]
    assert len(hits) == 1, f"{a} -> {b}: {len(hits)}"
    return hits[0]


# ---------------------------------------------------------------- port groups
@pytest.mark.parametrize("name, direction, group", [
    ("clk", "input", "Clock/Reset"), ("clk_gpu", "input", "Clock/Reset"),
    ("rst_n", "input", "Clock/Reset"), ("rst_sys_n", "input", "Clock/Reset"),
    ("presetn", "input", "Clock/Reset"), ("irq", "output", "Interrupts"),
    ("irq_gpu", "input", "Interrupts"), ("dft_en", "input", "DFT"), ("scan_mode", "input", "DFT"),
    ("scan_enable", "input", "DFT"), ("m_awaddr", "output", "Interfaces"),
    ("s0_wdata", "input", "Interfaces"), ("axi_arvalid", "output", "Interfaces"),
    ("paddr", "input", "Interfaces"), ("b", "interface", "Interfaces"),
    ("cfg_i", "input", "Other"), ("status", "output", "Other"), ("bypass", "input", "Other"),
])
def test_port_group_classification(name, direction, group):
    assert port_group(name, direction) == group


def test_groups_are_the_five_spec_groups():
    assert GROUPS == ("Clock/Reset", "Interfaces", "Interrupts", "DFT", "Other")


# ------------------------------------------------------------- scope graph
def test_top_scope_nodes_and_ports_are_grouped(soc):
    g = scope_graph(soc.model, SOC)
    ids = {n.id for n in g.nodes}
    assert ids == {f"{SOC}.u_cpu", f"{SOC}.u_cluster", f"{SOC}.u_noc", f"{SOC}.u_smmu",
                   f"{SOC}.u_ddr", BOUNDARY, LOGIC, CONST}
    noc = next(n for n in g.nodes if n.id == f"{SOC}.u_noc")
    groups = {p.group: p.count for p in noc.port_groups}
    assert groups == {"Clock/Reset": 2, "Interfaces": 12}  # 14 ports shown as 2 groups
    assert sum(p.count for p in noc.port_groups) == 14
    assert not any(len(n.port_groups) > 5 for n in g.nodes)
    cluster = next(n for n in g.nodes if n.id == f"{SOC}.u_cluster")
    assert {p.group for p in cluster.port_groups} == {"Clock/Reset", "Interfaces", "Interrupts",
                                                       "DFT", "Other"}
    assert cluster.definition == "cluster_top" and cluster.children == 1


def test_top_scope_connections_match_the_rtl(soc):
    g = scope_graph(soc.model, SOC)
    e = edge(g, f"{SOC}.u_cpu", f"{SOC}.u_noc")  # awaddr, awvalid, wdata
    assert e.signal_count == 3 and e.label == "3 signals" and e.kind == "wire"
    assert {s.name.rsplit(".", 1)[-1] for s in e.signals} == {"cpu_awaddr", "cpu_awvalid", "cpu_wdata"}
    bus = edge(g, f"{SOC}.u_cpu", f"{SOC}.u_cluster")
    assert bus.label == "cfg_bus" and bus.width == 24 and bus.signal_count == 1
    irq = edge(g, f"{SOC}.u_cluster", f"{SOC}.u_cpu")
    assert irq.label == "irq_gpu" and irq.width == 1
    assert edge(g, f"{SOC}.u_smmu", f"{SOC}.u_cpu").label == "irq_smmu"
    back = edge(g, f"{SOC}.u_noc", f"{SOC}.u_ddr")
    assert back.signal_count == 3
    assert edge(g, f"{SOC}.u_ddr", f"{SOC}.u_noc").label == "ddr_awready"


def test_constants_and_glue_logic_are_explicit_nodes(soc):
    g = scope_graph(soc.model, SOC)
    c = edge(g, CONST, f"{SOC}.u_smmu")
    assert c.kind == "const" and c.label == "1'b1"
    lg = edge(g, LOGIC, BOUNDARY)  # status_o = gpu_status ^ {...}
    assert lg.kind == "logic" and lg.label == "status_o" and lg.width == 32
    assert edge(g, f"{SOC}.u_cluster", LOGIC).label == "gpu_status"


def test_no_inner_child_logic_leaks_into_the_parent_scope(soc):
    g = scope_graph(soc.model, SOC)
    # u_cpu's internal always_ff must not make the CPU feed "glue logic" with a dozen signals
    e = edge(g, f"{SOC}.u_cpu", LOGIC)
    assert e.signal_count == 1 and e.label == "cfg_bus"


def test_boundary_ports_feed_children(soc):
    g = scope_graph(soc.model, SOC)
    assert edge(g, BOUNDARY, f"{SOC}.u_cluster").signal_count == 3  # clk_gpu, rst_gpu_n, dft_en
    assert edge(g, BOUNDARY, f"{SOC}.u_smmu").signal_count == 2


def test_findings_are_overlaid_on_nodes_and_connections(soc):
    g = scope_graph(soc.model, SOC)
    cl = next(n for n in g.nodes if n.id == f"{SOC}.u_cluster")
    assert cl.issues == {"error": 3, "note": 1}
    assert next(n for n in g.nodes if n.id == f"{SOC}.u_smmu").issues == {"note": 1}
    assert next(n for n in g.nodes if n.id == f"{SOC}.u_noc").issues == {}
    assert edge(g, CONST, f"{SOC}.u_smmu").issue == "note"
    gg = scope_graph(soc.model, GPU)
    assert edge(gg, BOUNDARY, f"{GPU}.g_gpc[0].u_gpc").issue == "error"  # scan_mode finding
    assert next(n for n in gg.nodes if n.id == BOUNDARY).issues == {"error": 1, "note": 1}


def test_replicated_instances_fold_into_one_node(soc):
    g = scope_graph(soc.model, GPU)
    gpcs = [n for n in g.nodes if n.kind == "instance"]
    assert len(gpcs) == 1 and gpcs[0].group_size == 4 and gpcs[0].group_label == "g_gpc[0:3].u_gpc"
    assert len(gpcs[0].members) == 4
    flat = scope_graph(soc.model, GPU, group_replicated=False)
    assert len([n for n in flat.nodes if n.kind == "instance"]) == 4
    # folded edges are deduplicated, not multiplied by four
    done = [s for s in edge(g, f"{GPU}.g_gpc[0].u_gpc", LOGIC).signals]
    assert {s.name.rsplit(".", 1)[-1] for s in done} == {"gpc_done"}


def test_graph_is_bounded_and_says_so(soc):
    g = scope_graph(soc.model, SOC, max_nodes=3)
    assert len(g.nodes) == 3 and g.truncated and g.max_nodes == 3 and g.notes
    ids = {n.id for n in g.nodes}
    assert all(e.source in ids and e.target in ids for e in g.edges)
    assert not scope_graph(soc.model, SOC).truncated
    import inspect

    assert inspect.signature(scope_graph).parameters["max_nodes"].default == 500


def test_graph_invariants_for_every_instance(soc):
    for inst in soc.model.instances:
        g = scope_graph(soc.model, inst.path)
        ids = {n.id for n in g.nodes}
        assert BOUNDARY in ids
        assert all(e.source in ids and e.target in ids and e.source != e.target for e in g.edges)
        assert len({e.id for e in g.edges}) == len(g.edges)
        assert all(e.signal_count == len({s.name for s in e.signals}) for e in g.edges)
        assert all(e.signal_count >= 1 for e in g.edges)


def test_leaf_scope_and_unknown_scope(soc):
    leaf = scope_graph(soc.model, f"{SOC}.u_ddr")
    assert [n.kind for n in leaf.nodes if n.kind == "instance"] == []
    with pytest.raises(KeyError):
        scope_graph(soc.model, "soc_top.nope")


# ------------------------------------------------------------------- the API
@pytest.fixture
def client(soc, store):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app

    return TestClient(create_app(store.path))


def get(client, url, **params):
    return client.get(url, params=params)


def test_health_summary_snapshots(client, soc):
    assert get(client, "/api/health").json()["ok"] is True
    s = get(client, "/api/summary").json()
    assert s["project"] == "soc_v1" and s["top"] == "soc_top" and s["compile_pass"] is True
    assert s["issues"] == {"error": 3, "warning": 0, "note": 2}
    assert s["snapshot_id"] == soc.model.snapshot_id
    assert [x["snapshot_id"] for x in get(client, "/api/snapshots").json()] == [soc.model.snapshot_id]


def test_hierarchy_and_children(client):
    rows = get(client, "/api/hierarchy", depth=5).json()
    gpc = [r for r in rows if r["definition"] == "gpc_top"]
    assert len(gpc) == 1 and gpc[0]["group_size"] == 4
    assert len(get(client, "/api/hierarchy", depth=1, group="false").json()) == 6
    kids = get(client, "/api/children", path=GPU).json()
    assert [k["name"] for k in kids] == ["u_gpc"] * 4 and kids[0]["definition"] == "gpc_top"


def test_instance_detail_groups_ports_and_carries_source_and_issues(client):
    d = get(client, "/api/instance", path=GPU).json()
    assert d["definition"] == "gpu_top" and d["port_count"] == 11 and d["children"] == 4
    assert d["parameters"]["GPC_NUM"] == "4" and d["issues"] == {"error": 1, "note": 1}
    groups = {g["group"]: [p["name"] for p in g["ports"]] for g in d["port_groups"]}
    assert groups["DFT"] == ["dft_in", "scan_mode"] and groups["Interrupts"] == ["irq"]
    assert [g["group"] for g in d["port_groups"]] == [g for g in GROUPS if g in groups]  # fixed order
    assert d["source"]["rel_path"] == "rtl/accel_top.sv" and d["source"]["text"].startswith("u_gpu")
    sm = next(p for g in d["port_groups"] for p in g["ports"] if p["name"] == "scan_mode")
    assert sm["connected"] is False


def test_graph_endpoint_and_caps(client):
    g = get(client, "/api/graph", scope=SOC).json()
    assert {n["kind"] for n in g["nodes"]} == {"instance", "boundary", "logic", "const"}
    assert g["truncated"] is False
    small = get(client, "/api/graph", scope=SOC, max_nodes=2).json()
    assert len(small["nodes"]) == 2 and small["truncated"] is True
    assert get(client, "/api/graph", scope=SOC, max_nodes=0).status_code == 422
    assert get(client, "/api/graph", scope=SOC, max_nodes=999999).status_code == 422
    assert get(client, "/api/graph", scope="soc_top.zzz").status_code == 404


def test_trace_endpoint(client):
    t = get(client, "/api/trace", endpoint=f"{SOC}.dft_en", direction="loads", collapse="true",
            depth=2).json()
    assert t["mode"] == "collapsed" and any(e["hops"] == 3 for e in t["edges"])
    r = get(client, "/api/trace", endpoint=f"{SOC}.dft_en", direction="loads", resolved="true").json()
    assert r["mode"] == "resolved"
    b = get(client, "/api/trace", endpoint=f"{GPU}.bus", direction="loads", bits="23:16", depth=1).json()
    assert any(e["target"].endswith("g_gpc[2].u_gpc.data_i") for e in b["edges"])
    assert get(client, "/api/trace", endpoint=f"{SOC}.dft_en", bits="x").status_code == 422
    assert get(client, "/api/trace", endpoint=f"{SOC}.dft_en", direction="up").status_code == 404


def test_drivers_loads_path_endpoint_references(client):
    d = get(client, "/api/drivers", endpoint=f"{GPU}.g_gpc[0].u_gpc.scan_en", resolved="true").json()
    assert d[0]["path"] == f"{SOC}.dft_en" and d[0]["hops"] == 4
    assert get(client, "/api/loads", endpoint=f"{SOC}.dft_en").json()[0]["path"].endswith("test_mode")
    p = get(client, "/api/path", src=f"{SOC}.dft_en", dst=f"{GPU}.g_gpc[0].u_gpc.scan_en").json()
    assert len(p["edges"]) == 4
    e = get(client, "/api/endpoint", path=f"{GPU}.scan_mode").json()
    assert e["summary"]["in_edges"] == 0 and e["endpoint"]["kind"] == "PORT"
    assert get(client, "/api/references", object=f"{GPU}.dft_in").json()["edges_in"]


def test_source_endpoint_resolves_every_kind_of_object(client, soc):
    s = get(client, "/api/source", object=f"{GPU}.m_awaddr").json()
    assert s["text"] == "m_awaddr" and s["rel_path"] == "rtl/gpu_top.sv" and s["stale"] is False
    f = soc.model.check_findings[0]
    sf = get(client, "/api/source", object=f.id).json()
    assert (sf["start_line"], sf["rel_path"]) == (f.line, f.file)
    conn = get(client, "/api/source", object=f"inst:{GPU}/conn:scan_mode").json()
    assert conn["text"].replace(" ", "") == ".scan_mode()"  # the unconnected `.p()` item itself
    assert get(client, "/api/source", object="gpu_top").json()["text"].startswith("module gpu_top")
    assert get(client, "/api/source", object="nope").status_code == 404


def test_file_endpoint_only_serves_compiled_files(client):
    ok = get(client, "/api/file", rel_path="rtl/gpu_top.sv").json()
    assert ok["text"].startswith("module gpu_top") and ok["stale"] is False and ok["writable"] is True
    for bad in ("../../etc/passwd", "/etc/passwd", "rtl/../project.yaml", "project.yaml", "nope.sv"):
        assert get(client, "/api/file", rel_path=bad).status_code == 404


def test_file_endpoint_flags_a_stale_file(client, soc):
    from pathlib import Path

    f = next(x for x in soc.model.files if x.rel_path == "rtl/ddr.sv")
    Path(f.path).write_text(Path(f.path).read_text() + "\n// edited after compile\n")
    assert get(client, "/api/file", rel_path="rtl/ddr.sv").json()["stale"] is True


def test_findings_endpoint_filters(client):
    all_ = get(client, "/api/findings").json()
    assert len(all_) == 5 and all_[0]["severity"] == "error"  # severity-first order
    assert len(get(client, "/api/findings", severity="error").json()) == 3
    assert [f["check_id"] for f in get(client, "/api/findings", check="CONN003").json()] == ["CONN003"]
    assert len(get(client, "/api/findings", instance=f"{SOC}.u_smmu").json()) == 1
    assert get(client, "/api/findings", severity="loud").status_code == 422


def test_unknown_objects_are_404_with_suggestions(client):
    r = get(client, "/api/instance", path=f"{SOC}.u_clustr")
    assert r.status_code == 404 and "u_cluster" in r.json()["detail"]
    assert get(client, "/api/endpoint", path="nope").status_code == 404


def test_snapshot_parameter_selects_a_snapshot(client):
    assert get(client, "/api/summary", snapshot="snap-0000").status_code == 404


def test_openapi_describes_every_endpoint(client):
    o = client.get("/openapi.json").json()
    assert o["info"]["title"] == "SoC Builder API"
    paths = set(o["paths"])
    assert {"/api/summary", "/api/hierarchy", "/api/instance", "/api/graph", "/api/trace",
            "/api/source", "/api/file", "/api/findings", "/api/drivers", "/api/loads",
            "/api/path", "/api/endpoint", "/api/references"} <= paths
    g = o["paths"]["/api/graph"]["get"]["parameters"]
    mn = next(p for p in g if p["name"] == "max_nodes")
    assert mn["schema"]["default"] == 500 and mn["schema"]["maximum"] == 5000


def test_missing_database_is_503(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app

    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    c = TestClient(create_app(tmp_path / "none.db"))
    r = c.get("/api/summary")
    assert r.status_code == 503 and "compile" in r.json()["detail"]


def test_gui_bundle_is_served_by_the_api(client):
    """The built GUI ships inside the package, so `serve` needs no Node at runtime."""
    from socrtl.apps.api.app import STATIC_DIR

    assert (STATIC_DIR / "index.html").is_file(), "run gui/build.sh to build the GUI"
    r = client.get("/")
    assert r.status_code == 200 and "SoC Builder" in r.text and "assets/" in r.text
    js = [p.name for p in (STATIC_DIR / "assets").glob("index-*.js")]
    assert js and client.get(f"/assets/{js[0]}").status_code == 200
    assert (STATIC_DIR / "assets").glob("editor.worker-*.js")  # Monaco is bundled, not CDN-loaded
    assert "cdn" not in r.text.lower() and "unpkg" not in r.text.lower()


# ------------------------------------------------------------- detail (pin) view
def test_detail_view_lists_every_port_with_its_binding(soc):
    g = scope_graph(soc.model, "soc_top.u_cluster.u_accel", detail=True)
    gpu = next(n for n in g.nodes if n.id == "soc_top.u_cluster.u_accel.u_gpu")
    names = [p.name for p in gpu.pins]
    assert len(names) == 11 and names.index("clk") < names.index("scan_mode")  # declaration order, none grouped away
    pin = {p.name: p for p in gpu.pins}
    assert pin["scan_mode"].connected is False and pin["scan_mode"].expression is None
    assert pin["scan_mode"].issue == "error"  # the CONN001 finding sits on the pin
    assert pin["dft_in"].expression == "scan_enable" and pin["dft_in"].direction == "input"
    assert pin["m_awaddr"].width == 40 and pin["m_awaddr"].msb == 39 and pin["m_awaddr"].lsb == 0
    boundary = next(n for n in g.nodes if n.kind == "boundary")
    assert {"clk", "rst_n"} <= {p.name for p in boundary.pins}
    # the grouped view does not carry pins (payload stays small)
    plain = scope_graph(soc.model, "soc_top.u_cluster.u_accel")
    assert all(not n.pins for n in plain.nodes)


def test_detail_view_shows_exact_bit_ranges_and_unbundled_wires(soc):
    g = scope_graph(soc.model, "soc_top.u_cluster", detail=True)
    sigs = [s for e in g.edges for s in e.signals]
    cfg = [s for s in sigs if s.load.endswith("u_accel.cfg_i")]
    assert len(cfg) == 1 and cfg[0].driver.endswith("u_cluster.cfg_bus")
    assert cfg[0].driver_range == "[15:0]" and cfg[0].load_range == "[15:0]"  # 24 bits in, the low 16 used: truncation visible
    assert cfg[0].width == 24
    scalar = next(s for s in sigs if s.load.endswith("u_accel.clk"))
    assert scalar.driver_range is None and scalar.load_range is None  # 1-bit: no range noise
    # every wire is its own signal: more rows than bundled edges
    assert len(sigs) > len(scope_graph(soc.model, "soc_top.u_cluster").edges)


def test_detail_view_never_collapses_logical_interfaces(compile_design):
    m = compile_design("axi_soc")[1].model
    grouped = scope_graph(m, "axi_soc")
    assert any(e.kind == "interface" for e in grouped.edges)
    detail = scope_graph(m, "axi_soc", detail=True)
    assert not any(e.kind == "interface" for e in detail.edges)
    assert sum(len(e.signals) for e in detail.edges) >= 29  # all AXI signals, individually


def test_graph_endpoint_detail_flag(client):
    r = client.get("/api/graph", params={"scope": "soc_top.u_cluster.u_accel", "detail": "true"}).json()
    gpu = next(n for n in r["nodes"] if n["id"].endswith("u_gpu"))
    assert gpu["pins"] and {"name", "path", "direction", "width", "connected", "expression"} <= gpu["pins"][0].keys()
    assert not client.get("/api/graph", params={"scope": "soc_top"}).json()["nodes"][0]["pins"]
