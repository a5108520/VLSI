"""Phase C: query service, resolved layer, tracing, grouping."""

from __future__ import annotations

import pytest

from socrtl.model.connectivity.graph import (
    Graph,
    build_resolved_edges,
    compose_mapping,
    map_down,
    map_up,
)
from socrtl.model.schema import EdgeKind, EdgeLayer, MappingKind, Severity
from socrtl.model.schema.entities import ConnectivityEdge, Endpoint
from socrtl.model.schema.enums import EndpointKind
from socrtl.services.query_service import QueryError, QueryService, group_key, group_paths

SOC, GPU = "soc_top", "soc_top.u_cluster.u_accel.u_gpu"
GPC0 = f"{GPU}.g_gpc[0].u_gpc"


@pytest.fixture
def q(compile_design):
    return QueryService(compile_design("soc_v1")[1].model)


# ----------------------------------------------------------- hierarchy & lookup
def test_top_definition_instance_children(q):
    assert [t.path for t in q.get_top()] == [SOC]
    assert q.get_definition("gpu_top").name == "gpu_top"
    info = q.get_instance(GPU)
    assert info.definition.name == "gpu_top" and info.children == 4
    assert info.parameters["GPC_NUM"] == "4"
    assert [c.name for c in q.list_children(f"{SOC}.u_cluster")] == ["u_accel"]
    assert len(q.list_children(GPU)) == 4


def test_unknown_objects_suggest_close_matches(q):
    with pytest.raises(QueryError, match="Did you mean.*u_gpu"):
        q.get_instance(f"{SOC}.u_cluster.u_accel.u_gpux")
    with pytest.raises(QueryError, match="unknown endpoint"):
        q.get_endpoint(f"{GPU}.scan_mod")
    with pytest.raises(QueryError, match="unknown definition"):
        q.get_definition("nope")


def test_hierarchy_groups_replicated_instances(q):
    rows = q.hierarchy(depth=6)
    gpc = [r for r in rows if r["definition"] == "gpc_top"]
    assert len(gpc) == 1 and gpc[0]["group_size"] == 4 and gpc[0]["name"] == "g_gpc[0:3].u_gpc"
    flat = q.hierarchy(depth=6, group_replicated=False)
    assert len([r for r in flat if r["definition"] == "gpc_top"]) == 4
    assert max(r["depth"] for r in q.hierarchy(depth=2)) == 2
    assert [r["path"] for r in q.hierarchy(depth=1, root=f"{SOC}.u_cluster")] == [
        f"{SOC}.u_cluster", f"{SOC}.u_cluster.u_accel"]


def test_list_ports_shows_connection_state(q):
    ports = {p.name: p for p in q.list_ports(GPU)}
    assert ports["scan_mode"].connected is False and ports["scan_mode"].drivers == 0
    assert ports["scan_mode"].loads == 8
    assert ports["dft_in"].connected and ports["dft_in"].expression == "scan_enable"
    assert ports["cfg_i"].expression == "cfg_i[7:0]" and ports["cfg_i"].width == 8
    assert ports["tie_lo"].expression == "1'b0"
    names = [p.name for p in q.list_ports(GPU)]
    assert names[:4] == ["clk", "rst_n", "dft_in", "scan_mode"]  # declaration order


def test_port_binding_and_find_signal(q):
    b = q.get_port_binding(f"{SOC}.u_cluster.u_accel", "scan_enable")
    assert b.expression_text == "test_mode" and not b.unconnected and len(b.edges) == 1
    assert q.get_port_binding(GPU, "scan_mode").unconnected
    with pytest.raises(QueryError, match="port of"):
        q.get_port_binding(GPU, "nope")
    assert [e.path for e in q.find_signal(GPU, "bus")] == [f"{GPU}.bus"]
    assert q.find_signal(GPU, "no_such_signal") == []
    assert [e.name for e in q.find_signal(f"{GPU}.g_gpc[1].u_gpc", "acc")] == ["acc"]


# -------------------------------------------------------------- drivers / loads
def test_direct_drivers_and_loads(q):
    d = q.find_drivers(f"{GPC0}.scan_en")
    assert [(h.path, h.mapping) for h in d] == [(f"{GPU}.dft_in", "DIRECT")]
    loads = q.find_loads(f"{SOC}.dft_en")
    assert [h.path for h in loads] == [f"{SOC}.u_cluster.test_mode"]
    assert q.find_drivers(f"{SOC}.dft_en") == []  # primary input


def test_resolved_drivers_skip_pass_through_but_name_every_hop(q):
    (h,) = q.find_drivers(f"{GPC0}.scan_en", resolved=True)
    assert h.path == f"{SOC}.dft_en" and h.hops == 4 and h.layer == "RESOLVED"
    assert h.via == (f"{GPU}.dft_in", f"{SOC}.u_cluster.u_accel.scan_enable",
                     f"{SOC}.u_cluster.test_mode")


def test_resolved_loads_are_final_consumers(q):
    loads = {h.path for h in q.find_loads(f"{SOC}.dft_en", resolved=True)}
    assert f"{GPU}.dft_in" in loads
    assert {f"{GPU}.g_gpc[{i}].u_gpc.scan_en" for i in range(4)} <= loads
    assert f"{SOC}.u_cluster.test_mode" not in loads  # pure pass-through is hidden


def test_bit_level_queries_narrow_the_range(q):
    # gpu.bus[16+:8] drives only g_gpc[2].data_i
    loads = q.find_loads(f"{GPU}.bus", bits=(16, 8))
    assert f"{GPU}.g_gpc[2].u_gpc.data_i" in {h.path for h in loads}
    assert f"{GPU}.g_gpc[0].u_gpc.data_i" not in {h.path for h in loads}
    lo = {h.path for h in q.find_loads(f"{GPU}.bus", bits=(0, 8))}
    assert f"{GPU}.g_gpc[0].u_gpc.data_i" in lo and f"{GPU}.g_gpc[2].u_gpc.data_i" not in lo
    with pytest.raises(QueryError, match="outside"):
        q.find_loads(f"{GPU}.bus", bits=(30, 8))


def test_drivers_of_a_concat_port_resolve_per_range(q):
    # g_gpc[0].hdr_i[15:12] <- hdr, [11:0] <- payload
    hi = q.find_drivers(f"{GPC0}.hdr_i", bits=(12, 4))
    assert [h.path for h in hi] == [f"{GPU}.hdr"]
    lo = q.find_drivers(f"{GPC0}.hdr_i", bits=(0, 12))
    assert [h.path for h in lo] == [f"{GPU}.payload"]


def test_constant_drivers_are_found(q):
    (h,) = q.find_drivers(f"{GPU}.tie_lo")
    assert h.kind == "CONSTANT_DRIVE" and "const:" in h.path
    # and resolved: the constant is the ultimate driver
    (r,) = q.find_drivers(f"{GPU}.tie_lo", resolved=True)
    assert r.hops == 1


# ------------------------------------------------------------------- tracing
def test_trace_hierarchical_preserves_every_hop(q):
    t = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_depth=4)
    assert t.mode == "hierarchical" and t.root == f"{SOC}.dft_en"
    depth = {n.path: n.depth for n in t.nodes}
    assert depth[f"{SOC}.u_cluster.test_mode"] == 1
    assert depth[f"{SOC}.u_cluster.u_accel.scan_enable"] == 2
    assert depth[f"{GPU}.dft_in"] == 3
    assert depth[f"{GPC0}.scan_en"] == 4
    assert all(e.hops == 1 for e in t.edges)


def test_trace_collapsed_hides_pass_through_and_counts_hops(q):
    t = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", collapse_passthrough=True,
                             max_depth=2)
    assert t.mode == "collapsed"
    paths = {n.path for n in t.nodes}
    assert f"{SOC}.u_cluster.test_mode" not in paths and f"{GPU}.dft_in" in paths
    e = next(e for e in t.edges if e.target == f"{GPU}.dft_in")
    assert e.hops == 3 and e.via == (f"{SOC}.u_cluster.test_mode",
                                     f"{SOC}.u_cluster.u_accel.scan_enable")
    assert next(n for n in t.nodes if n.path == f"{GPU}.dft_in").depth == 1


def test_trace_resolved_is_driver_to_final_loads(q):
    t = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", preserve_hierarchy=False)
    assert t.mode == "resolved" and all(e.layer == "RESOLVED" for e in t.edges)
    assert {e.hops for e in t.edges} == {3, 4}
    assert {n.path for n in t.nodes} >= {f"{GPC0}.scan_en", f"{GPU}.dft_in", f"{SOC}.dft_en"}


def test_trace_is_bounded_by_max_nodes_and_says_so(q):
    t = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_nodes=5)
    assert len(t.nodes) == 5 and t.truncated
    assert all(e.source in {n.path for n in t.nodes} and e.target in {n.path for n in t.nodes}
               for e in t.edges)
    full = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_depth=30, max_nodes=10_000)
    assert not full.truncated and len(full.nodes) > 5


def test_trace_is_bounded_by_depth(q):
    t = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_depth=1)
    assert {n.path for n in t.nodes} == {f"{SOC}.dft_en", f"{SOC}.u_cluster.test_mode"}
    assert t.truncated
    with pytest.raises(QueryError):
        q.trace_connectivity(f"{SOC}.dft_en", max_nodes=0)
    with pytest.raises(QueryError, match="direction"):
        q.trace_connectivity(f"{SOC}.dft_en", direction="sideways")


def test_default_max_nodes_is_500(q):
    import inspect

    assert inspect.signature(q.trace_connectivity).parameters["max_nodes"].default == 500


def test_trace_drivers_walks_upstream_to_the_primary_input(q):
    t = q.trace_connectivity(f"{GPC0}.scan_en", direction="drivers", max_depth=10)
    assert [n.path for n in sorted(t.nodes, key=lambda n: n.depth)][:5] == [
        f"{GPC0}.scan_en", f"{GPU}.dft_in", f"{SOC}.u_cluster.u_accel.scan_enable",
        f"{SOC}.u_cluster.test_mode", f"{SOC}.dft_en"]


def test_trace_both_directions_and_groups_replicas(q):
    t = q.trace_connectivity(f"{GPU}.dft_in", direction="both", max_depth=3)
    dirs = {n.direction for n in t.nodes}
    assert {"root", "loads", "drivers"} <= dirs
    labels = {g.label for g in t.groups}
    assert f"{GPU}.g_gpc[0:3].u_gpc.scan_en" in labels
    g = next(g for g in t.groups if g.label.endswith("u_gpc.scan_en"))
    assert g.count == 4
    assert q.trace_connectivity(f"{GPU}.dft_in", group_replicated=False).groups == ()


def test_trace_bits_narrow_and_unknown_edges_are_flagged(q):
    t = q.trace_connectivity(f"{GPU}.bus", direction="loads", bits=(16, 8), max_depth=1)
    targets = {e.target for e in t.edges}
    assert f"{GPU}.g_gpc[2].u_gpc.data_i" in targets and f"{GPU}.g_gpc[0].u_gpc.data_i" not in targets
    t2 = q.trace_connectivity(f"{GPU}.dft_in", direction="loads", max_depth=1)
    assert any("no bit mapping" in n for n in t2.notes)


def test_connection_path_between_distant_endpoints(q):
    p = q.get_connection_path(f"{SOC}.dft_en", f"{GPC0}.scan_en")
    assert [e.target for e in p.edges] == [
        f"{SOC}.u_cluster.test_mode", f"{SOC}.u_cluster.u_accel.scan_enable",
        f"{GPU}.dft_in", f"{GPC0}.scan_en"]
    none = q.get_connection_path(f"{GPC0}.scan_en", f"{SOC}.dft_en")
    assert none.edges == () and "no connection" in none.notes[0]


def test_unconnected_scan_mode_has_no_path_from_soc_scan_mode(q):
    p = q.get_connection_path(f"{SOC}.scan_mode", f"{GPU}.scan_mode")
    assert p.edges == () and p.notes
    assert q.find_loads(f"{SOC}.scan_mode") == []  # the SoC port is unused


# -------------------------------------------------------------------- misc
def test_find_references_for_endpoint_instance_and_definition(q):
    r = q.find_references(f"{GPU}.dft_in")
    assert r["edges_in"] and r["edges_out"] and r["port_connections"]
    ri = q.find_references(GPU)
    assert len(ri["children"]) == 4 and ri["port_connections"]
    assert q.find_references("gpu_top")["instances"] == [f"inst:{GPU}"]
    with pytest.raises(QueryError):
        q.find_references("no.such.thing")


def test_get_source_returns_exact_rtl(q):
    s = q.get_source(f"{GPU}.m_awaddr")
    assert s.text == "m_awaddr" and s.rel_path == "rtl/gpu_top.sv" and not s.stale
    s = q.get_source(GPU)
    assert s.rel_path == "rtl/accel_top.sv" and s.text.startswith("u_gpu")
    assert q.get_source("gpu_top").text.startswith("module gpu_top")


def test_diagnostics_filtering(q):
    assert q.get_diagnostics(Severity.ERROR) == []
    warn = q.get_diagnostics(Severity.WARNING)
    assert len(warn) == 2 and all(d.severity == Severity.WARNING for d in warn)
    assert len(q.get_diagnostics()) >= 2


def test_from_store_errors_on_empty_database(store):
    with pytest.raises(QueryError, match="no snapshots"):
        QueryService.from_store(store)


# ----------------------------------------------------- stored resolved layer
def test_resolved_layer_is_persisted_and_references_hierarchical_edges(compile_design, store, monkeypatch):
    from socrtl.tests.legacy_store import rows_writer

    monkeypatch.setattr(store, "_save_packed", rows_writer(store))  # SQL rows: snapshots of older versions
    _, out = compile_design("soc_v1")
    m = out.model
    assert m.resolved_edges and all(e.layer == EdgeLayer.RESOLVED for e in m.resolved_edges)
    assert all(e.layer == EdgeLayer.HIERARCHICAL for e in m.edges)
    ids_ = {e.id for e in m.edges}
    assert all(h in ids_ for e in m.resolved_edges for h in e.path_edges)
    n = store.connection.execute(
        "SELECT COUNT(*) FROM connectivity_edges WHERE snapshot_id=? AND layer='RESOLVED'",
        (m.snapshot_id,)).fetchone()[0]
    assert n == len(m.resolved_edges)
    assert store.load(m.snapshot_id) == m


def test_hierarchy_is_not_flattened_by_the_resolved_layer(compile_design):
    m = compile_design("soc_v1")[1].model
    chain = [e for e in m.edges if e.target_id in (
        f"ep:{SOC}.u_cluster.test_mode", f"ep:{SOC}.u_cluster.u_accel.scan_enable",
        f"ep:{GPU}.dft_in", f"ep:{GPC0}.scan_en")]
    assert len(chain) == 4 and all(e.kind == EdgeKind.PORT_BINDING for e in chain)


# ------------------------------------------------------------------ grouping
def test_group_paths_labels_ranges():
    paths = [f"top.g[{i}].u.x" for i in range(64)] + ["top.other.y", "top.solo[0].z"]
    (g,) = group_paths(paths)
    assert g.label == "top.g[0:63].u.x" and g.count == 64 and g.key == "top.g[*].u.x"
    assert group_key("a.b[3].c[10]") == "a.b[*].c[*]"


def test_group_paths_two_dimensional_and_natural_order():
    paths = [f"t.a[{i}].b[{j}]" for i in range(2) for j in range(3)]
    (g,) = group_paths(paths)
    assert g.label == "t.a[0:1].b[0:2]" and g.members[0] == "t.a[0].b[0]" and g.members[-1] == "t.a[1].b[2]"
    assert group_paths(["t.a[0].b", "t.c[0].b"]) == ()  # different keys, size 1 each


# --------------------------------------------------------- graph propagation
def edge(src, dst, slo, dlo, w, mapping=MappingKind.DIRECT, tw=None, kind=EdgeKind.PORT_BINDING):
    return ConnectivityEdge(id=f"e:{src}>{dst}:{slo}:{dlo}", kind=kind, source_id=src, source_lsb=slo,
                            target_id=dst, target_lsb=dlo, width=w, target_width=tw, mapping=mapping)


def ep(path, width=8):
    return Endpoint(id=f"ep:{path}", instance_id="inst:x", kind=EndpointKind.NET, name=path,
                    path=path, width=width, msb=width - 1, lsb=0)


def test_map_down_and_up_basic_and_clipped():
    e = edge("a", "b", 8, 0, 8)  # a[15:8] -> b[7:0]
    assert map_down(e, 0, 16) == [(0, 8, 8)]
    assert map_down(e, 10, 2) == [(2, 2, 0)]
    assert map_down(e, 0, 8) == []
    assert map_up(e, 0, 8) == [(8, 8, 0)]
    assert map_up(e, 3, 2) == [(11, 2, 0)]


def test_map_replication_both_ways():
    e = edge("a", "t", 0, 0, 2, MappingKind.REPLICATED, tw=8)  # {4{a[1:0]}}
    assert sorted(map_down(e, 0, 2)) == [(0, 2, 0), (2, 2, 0), (4, 2, 0), (6, 2, 0)]
    assert map_up(e, 4, 2) == [(0, 2, 0)]
    assert map_up(e, 1, 4) == [(1, 1, 0), (0, 2, 1), (0, 1, 3)]


def test_map_extension_only_maps_the_low_bits_up():
    e = edge("a", "t", 0, 0, 4, MappingKind.ZERO_EXTENDED, tw=8)
    assert map_up(e, 0, 8) == [(0, 4, 0)]
    assert map_up(e, 6, 2) == []


def test_downstream_splits_ranges_and_stops_at_loads():
    eps = {e.id: e for e in (ep("a", 16), ep("b"), ep("c"), ep("d"))}
    edges = [edge("ep:a", "ep:b", 8, 0, 8), edge("ep:b", "ep:c", 0, 0, 8),
             edge("ep:c", "ep:d", 0, 0, 8, kind=EdgeKind.PROCEDURAL_ASSIGNMENT)]
    g = Graph(eps, edges)
    r = g.downstream("ep:a", 8, 8)
    # b -> c is wiring; c is consumed by logic -> c is the only load
    assert [(x.endpoint_id, x.lo, x.width) for x in r] == [("ep:c", 0, 8)]
    assert r[0].hops == ("e:ep:a>ep:b:8:0", "e:ep:b>ep:c:0:0")
    assert g.downstream("ep:a", 0, 8) == []  # bits 0..7 are not connected
    assert g.is_passthrough("ep:b") and not g.is_passthrough("ep:c")


def test_upstream_attributes_uncovered_bits_to_the_endpoint_itself():
    eps = {e.id: e for e in (ep("x"), ep("t", 16))}
    g = Graph(eps, [edge("ep:x", "ep:t", 0, 0, 8)])
    r = g.upstream("ep:t", 0, 16)
    assert [(x.endpoint_id, x.lo, x.width, x.origin_lo) for x in r] == [("ep:x", 0, 8, 0)]


def test_cycles_terminate():
    eps = {e.id: e for e in (ep("a"), ep("b"))}
    g = Graph(eps, [edge("ep:a", "ep:b", 0, 0, 8, kind=EdgeKind.CONTINUOUS_ASSIGNMENT),
                    edge("ep:b", "ep:a", 0, 0, 8, kind=EdgeKind.CONTINUOUS_ASSIGNMENT)])
    assert isinstance(g.downstream("ep:a", 0, 8), list)
    assert isinstance(g.upstream("ep:a", 0, 8), list)
    assert build_resolved_edges(eps, [e for e in g.edges]) == []  # no driver in a pure loop


def test_unknown_and_procedural_edges_are_not_transparent():
    eps = {e.id: e for e in (ep("a"), ep("b"))}
    g = Graph(eps, [edge("ep:a", "ep:b", 0, 0, 8, MappingKind.UNKNOWN)])
    assert not g.t_out and g.is_load("ep:a")


def test_compose_mapping():
    D, T, C = MappingKind.DIRECT, MappingKind.TRUNCATED, MappingKind.CONCATENATED
    assert compose_mapping((D, D)) == (D, None)
    assert compose_mapping((D, T)) == (T, None)
    assert compose_mapping((T, C)) == (T, "TRUNCATED+CONCATENATED")


def test_a_truncated_trace_says_where_it_stopped_and_continuing_there_reaches_the_rest(q):
    """The GUI marks these pins with "+": tracing on from them (to the end) gives what the limit left out."""
    t = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_depth=1)
    assert [(f.path, f.direction) for f in t.frontier] == [(f"{SOC}.u_cluster.test_mode", "loads")]
    full = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_depth=30, max_nodes=10_000)
    assert full.frontier == ()
    on = q.trace_connectivity(t.frontier[0].path, direction="loads", max_depth=64, max_nodes=2000)
    assert {n.path for n in t.nodes} | {n.path for n in on.nodes} == {n.path for n in full.nodes}
    cut = q.trace_connectivity(f"{SOC}.dft_en", direction="loads", max_nodes=5)
    assert cut.frontier and all(f.direction == "loads" and f.path in {n.path for n in cut.nodes} for f in cut.frontier)
