"""Phase A: endpoints + range-based connectivity edges, derived from the real compiler."""

from __future__ import annotations

from collections import deque

import pytest

from socrtl.model.schema import (
    DesignModel,
    EdgeKind,
    EdgeLayer,
    EndpointKind,
    MappingKind,
    PortDirection,
    Severity,
)

SOC = "soc_top"
GPU = "soc_top.u_cluster.u_accel.u_gpu"


def ep(m: DesignModel, path: str):
    hits = [e for e in m.endpoints if e.path == path]
    assert len(hits) == 1, f"endpoint {path}: {len(hits)} matches"
    return hits[0]


def edges(m: DesignModel, src: str | None = None, dst: str | None = None, kind: EdgeKind | None = None):
    sid = f"ep:{src}" if src else None
    did = f"ep:{dst}" if dst else None
    return [e for e in m.edges if (sid is None or e.source_id == sid)
            and (did is None or e.target_id == did) and (kind is None or e.kind == kind)]


def one(m, src, dst, kind=None):
    hits = edges(m, src, dst, kind)
    assert len(hits) == 1, f"{src} -> {dst}: {len(hits)} edges"
    return hits[0]


def summary(m, path):
    eid = f"ep:{path}"
    return next(s for s in m.endpoint_summaries if s.endpoint_id == eid)


@pytest.fixture
def soc(compile_design):
    return compile_design("soc_v1")[1].model


@pytest.fixture
def cases(compile_design):
    return compile_design("connectivity_cases")[1].model


# --------------------------------------------------------------- the SoC
def test_soc_compiles_with_expected_scale(soc):
    assert soc.error_count == 0
    paths = {i.path for i in soc.instances}
    assert {SOC, f"{SOC}.u_cpu", f"{SOC}.u_cluster", f"{SOC}.u_cluster.u_accel", GPU,
            f"{GPU}.g_gpc[0].u_gpc", f"{GPU}.g_gpc[3].u_gpc", f"{SOC}.u_noc",
            f"{SOC}.u_smmu", f"{SOC}.u_ddr"} <= paths
    assert max(p.count(".") for p in paths) >= 5  # at least 5 hierarchy transitions deep


def test_every_hierarchy_hop_of_the_dft_chain_is_preserved(soc):
    hops = [
        (f"{SOC}.dft_en", f"{SOC}.u_cluster.test_mode"),
        (f"{SOC}.u_cluster.test_mode", f"{SOC}.u_cluster.u_accel.scan_enable"),
        (f"{SOC}.u_cluster.u_accel.scan_enable", f"{GPU}.dft_in"),
        (f"{GPU}.dft_in", f"{GPU}.g_gpc[0].u_gpc.scan_en"),
    ]
    for src, dst in hops:
        e = one(soc, src, dst, EdgeKind.PORT_BINDING)
        assert (e.mapping, e.width, e.source_lsb, e.target_lsb) == (MappingKind.DIRECT, 1, 0, 0)
        assert e.layer == EdgeLayer.HIERARCHICAL and e.binding_id and e.region_id
    # hierarchy is NEVER flattened away: no edge skips a level
    assert edges(soc, f"{SOC}.dft_en", f"{GPU}.g_gpc[0].u_gpc.scan_en") == []
    assert edges(soc, f"{SOC}.dft_en", f"{GPU}.dft_in") == []


def test_dft_reaches_all_four_gpcs_by_following_edges(soc):
    seen, q, reached = {f"ep:{SOC}.dft_en"}, deque([f"ep:{SOC}.dft_en"]), set()
    while q:
        cur = q.popleft()
        for e in soc.edges:
            if e.source_id == cur and e.mapping == MappingKind.DIRECT and e.target_id not in seen:
                seen.add(e.target_id)
                q.append(e.target_id)
                if e.target_id.endswith(".u_gpc.scan_en"):
                    reached.add(e.target_id)
    assert reached == {f"ep:{GPU}.g_gpc[{i}].u_gpc.scan_en" for i in range(4)}


def test_width_mismatch_is_derived_from_the_compiler_conversion(soc):
    e = one(soc, f"{SOC}.u_cluster.cfg_bus", f"{SOC}.u_cluster.u_accel.cfg_i")
    assert e.mapping == MappingKind.TRUNCATED and e.width == 16
    assert ep(soc, f"{SOC}.u_cluster.cfg_bus").width == 24
    assert ep(soc, f"{SOC}.u_cluster.u_accel.cfg_i").width == 16
    # the matching case right next to it stays DIRECT
    ok = one(soc, f"{SOC}.u_cluster.u_accel.cfg_i", f"{GPU}.cfg_i")
    assert ok.mapping == MappingKind.DIRECT and ok.width == 8  # cfg_i[7:0] of a 16-bit port


def test_bus_slices_are_single_ranged_edges_per_generate_copy(soc):
    for i in range(4):
        e = one(soc, f"{GPU}.bus", f"{GPU}.g_gpc[{i}].u_gpc.data_i")
        assert (e.source_lsb, e.target_lsb, e.width, e.mapping) == (8 * i, 0, 8, MappingKind.DIRECT)
        d = one(soc, f"{GPU}.g_gpc[{i}].u_gpc.done_o", f"{GPU}.gpc_done")
        assert (d.source_lsb, d.target_lsb, d.width) == (0, i, 1)


def test_wide_buses_are_one_row_not_one_per_bit(soc):
    e = one(soc, f"{SOC}.u_cluster.m_wdata", f"{SOC}.gpu_wdata")
    assert e.width == 128 and e.mapping == MappingKind.DIRECT
    assert len(soc.edges) < 400  # 175-ish edges, not thousands of bit rows
    assert max(x.width or 0 for x in soc.edges) == 128


def test_constants_are_constant_endpoints_with_constant_drive_edges(soc):
    tie = [e for e in edges(soc, dst=f"{GPU}.tie_lo")]
    assert len(tie) == 1 and tie[0].kind == EdgeKind.CONSTANT_DRIVE
    const = next(x for x in soc.endpoints if x.id == tie[0].source_id)
    assert const.kind == EndpointKind.CONSTANT and const.constant_value == "1'b0" and const.width == 1
    byp = edges(soc, dst=f"{SOC}.u_smmu.bypass")[0]
    assert next(x for x in soc.endpoints if x.id == byp.source_id).constant_value == "1'b1"


def test_unconnected_port_and_undriven_signal_are_visible_in_summaries(soc):
    sm = summary(soc, f"{GPU}.scan_mode")
    assert ep(soc, f"{GPU}.scan_mode").kind == EndpointKind.PORT
    assert sm.in_edges == 0 and sm.fully_driven is False and sm.out_edges >= 1  # feeds the GPCs
    assert edges(soc, dst=f"{GPU}.scan_mode") == []
    # the binding row exists (so a check can find it) but carries no expression
    c = next(c for c in soc.port_connections if c.id == f"inst:{GPU}/conn:scan_mode")
    assert c.expression_id is None and c.port_endpoint_id == f"ep:{GPU}.scan_mode"

    orphan = summary(soc, f"{SOC}.u_cluster.u_accel.accel_orphan")
    assert orphan.in_edges == 0 and orphan.fully_driven is False and orphan.out_edges == 1

    # a properly driven bus is fully driven, with its covered range recorded
    sd = summary(soc, f"{SOC}.u_cluster.u_accel.cfg_i")
    assert sd.fully_driven is True and sd.driven_ranges == ((0, 16),)


def test_unresolved_expressions_stay_explicit_never_guessed(soc):
    unk = [e for e in soc.edges if e.mapping == MappingKind.UNKNOWN]
    assert unk, "design has concat/replication/ternary that Phase A does not resolve"
    for e in unk:
        assert e.source_lsb is None and e.target_lsb is None and e.width is None and e.detail
    # an operator is not a wire: `dft_in | scan_mode` records both dependencies, UNKNOWN
    en = edges(soc, f"{GPU}.dft_in", f"{GPU}.g_gpc[0].u_gpc.en_i")
    assert en and all(e.mapping == MappingKind.UNKNOWN for e in en)
    # an endpoint driven only through UNKNOWN edges is "undecidable", not falsely undriven
    assert summary(soc, f"{GPU}.g_gpc[0].u_gpc.en_i").fully_driven is None


def test_ternary_and_concat_dependencies_are_recorded(soc):
    deps = {e.source_id for e in edges(soc, dst=f"{SOC}.u_noc.m_awaddr")}
    assert deps == {f"ep:{SOC}.u_noc.s0_awvalid", f"ep:{SOC}.u_noc.s0_awaddr",
                    f"ep:{SOC}.u_noc.s1_awaddr"}
    irq = {e.source_id for e in edges(soc, dst=f"{SOC}.u_cpu.irq_i")}
    assert irq == {f"ep:{SOC}.irq_smmu", f"ep:{SOC}.irq_gpu"}


def test_output_bindings_flow_child_to_parent(soc):
    e = one(soc, f"{SOC}.u_cluster.irq", f"{SOC}.irq_gpu")
    assert e.kind == EdgeKind.PORT_BINDING and e.mapping == MappingKind.DIRECT
    assert ep(soc, f"{SOC}.u_cluster.irq").direction == PortDirection.OUTPUT


def test_endpoint_identity_and_types(soc):
    p = ep(soc, f"{GPU}.m_awaddr")
    assert p.id == f"ep:{GPU}.m_awaddr" and p.kind == EndpointKind.PORT
    assert (p.width, p.msb, p.lsb, p.descending) == (40, 39, 0, True)
    assert p.port_id == "def:sv:work:gpu_top/port:m_awaddr"
    assert ep(soc, f"{GPU}.bus").kind == EndpointKind.VARIABLE
    assert ep(soc, f"{SOC}.cfg_bus").kind == EndpointKind.NET or \
        ep(soc, f"{SOC}.cfg_bus").kind == EndpointKind.VARIABLE
    # generate-scope objects keep their scope path
    assert ep(soc, f"{GPU}.g_gpc[2].u_gpc.acc").kind == EndpointKind.VARIABLE
    # data types are deduplicated
    texts = [t.text for t in soc.data_types]
    assert len(texts) == len({(t.text, t.width, t.signed) for t in soc.data_types})
    assert next(t for t in soc.data_types if t.id == p.data_type_id).width == 40


def test_instance_parameters_are_rows(soc):
    rows = {(r.instance_id, r.name): r.value for r in soc.instance_parameters}
    assert rows[(f"inst:{GPU}", "GPC_NUM")] == "4"
    assert rows[(f"inst:{GPU}", "ADDR_W")] == "40"
    assert rows[("inst:soc_top", "DATA_W")] == "128"


def test_binding_links_to_endpoint_and_every_edge_endpoint_exists(soc):
    ids_ = {e.id for e in soc.endpoints}
    assert all(e.source_id in ids_ and e.target_id in ids_ for e in soc.edges)
    assert all(s.endpoint_id in ids_ for s in soc.endpoint_summaries)
    assert {s.endpoint_id for s in soc.endpoint_summaries} == ids_
    linked = [c for c in soc.port_connections if c.port_endpoint_id]
    assert len(linked) == len(soc.port_connections)
    assert all(c.port_endpoint_id in ids_ for c in linked)


def test_edge_range_invariants_hold_for_every_design(compile_design):
    for name in ("soc_v1", "connectivity_cases", "param_generate", "interface_package",
                 "macros_includes", "first_usecase"):
        m = compile_design(name)[1].model
        width = {e.id: e.width for e in m.endpoints}
        for e in m.edges:
            if e.mapping == MappingKind.UNKNOWN:
                assert e.width is None and e.source_lsb is None and e.target_lsb is None, e
                continue
            if e.kind in (EdgeKind.INTERFACE_BINDING, EdgeKind.MODPORT_BINDING):
                continue
            assert e.width and e.width > 0, e
            assert e.source_lsb is not None and e.target_lsb is not None, e
            sw, tw = width[e.source_id], width[e.target_id]
            assert sw is None or e.source_lsb + e.width <= sw, (name, e)
            assert tw is None or e.target_lsb + (e.target_width or e.width) <= tw, (name, e)


def test_model_ids_are_stable_across_identical_recompiles(compile_design, store):
    a = compile_design("soc_v1")[1].model
    b = compile_design("soc_v1")[1].model  # new workspace copy, same content
    assert a.snapshot_id == b.snapshot_id
    assert [e.id for e in a.edges] == [e.id for e in b.edges]
    assert [e.id for e in a.endpoints] == [e.id for e in b.endpoints]


# ----------------------------------------------------------- edge cases
def test_explicit_cast_sign_extension_inout_alias(cases):
    cast = one(cases, "top.a4", "top.u_cast.d")
    assert cast.mapping == MappingKind.CAST and cast.width == 4
    sx = one(cases, "top.u_sign.s_in", "top.u_sign.wide_o", EdgeKind.CONTINUOUS_ASSIGNMENT)
    assert sx.mapping == MappingKind.SIGN_EXTENDED and sx.width == 4
    io = one(cases, "top.pad", "top.u_io.io")
    assert io.kind == EdgeKind.BIDIRECTIONAL
    assert summary(cases, "top.pad").in_edges == 1 and summary(cases, "top.u_io.io").in_edges == 1
    al = one(cases, "top.u_leg.ext", "top.u_leg.int_n")
    assert al.kind == EdgeKind.ALIAS
    assert ep(cases, "top.u_leg.int_n").kind == EndpointKind.NET


def test_unresolvable_selects_are_unknown_with_a_reason(cases):
    dyn = one(cases, "top.vec", "top.u_dyn.d")
    assert dyn.mapping == MappingKind.UNKNOWN and "non-constant" in dyn.detail
    asc = edges(cases, "top.vec", "top.asc")
    assert asc and all("ascending" in e.detail for e in asc)
    assert ep(cases, "top.asc").descending is False
    mem = one(cases, "top.mem", "top.from_mem")
    assert mem.mapping == MappingKind.UNKNOWN and ep(cases, "top.mem").unpacked


def test_block_local_variables_are_reported_not_silently_lost(cases):
    notes = [d for d in cases.diagnostics if d.stage.value == "normalize"]
    assert {d.code for d in notes} == {"conn-target-unresolved", "conn-source-unresolved"}
    assert all(d.severity == Severity.NOTE and d.region_id for d in notes)
    assert not any(e.path.endswith(".tmp") for e in cases.endpoints)


# ------------------------------------------------------------- interfaces
def test_interface_instance_member_and_modport_binding(compile_design):
    m = compile_design("interface_package")[1].model
    assert ep(m, "top.bi").kind == EndpointKind.INTERFACE_INSTANCE
    assert ep(m, "top.bi.valid").kind == EndpointKind.INTERFACE_MEMBER
    e = one(m, "top.bi", "top.u_c.b")
    assert e.kind == EdgeKind.MODPORT_BINDING and e.detail == "sink"
    assert ep(m, "top.u_c.b").direction == PortDirection.INTERFACE
    assert ep(m, "top.u_c.b").modport == "sink"


# ----------------------------------------------------- generate / arrays
def test_generate_and_array_instances_get_independent_endpoints(compile_design):
    m = compile_design("param_generate")[1].model
    for p in ("top.g_lane[0].lane_d", "top.g_lane[1].lane_d", "top.u_arr[0].d", "top.u_arr[1].d"):
        assert ep(m, p)
    assert one(m, "top.data", "top.g_lane[0].lane_d").width == 8
    assert one(m, "top.u_arr[0].d", "top.u_arr[0].r").mapping == MappingKind.DIRECT
    # `.*` bindings are real edges
    imp = one(m, "top.u_wrap.d", "top.u_wrap.u_imp.d")
    assert imp.mapping == MappingKind.DIRECT and imp.width == 4
    assert next(c for c in m.port_connections if c.id == "inst:top.u_wrap.u_imp/conn:d").implicit


def test_net_initializer_is_a_continuous_assignment(compile_design):
    m = compile_design("param_generate")[1].model
    e = one(m, "top.u_main.d", "top.u_main.en")  # `wire en = d[0];`
    assert e.kind == EdgeKind.CONTINUOUS_ASSIGNMENT
    assert (e.source_lsb, e.target_lsb, e.width) == (0, 0, 1)


def test_summary_is_consistent_with_edges(soc):
    from collections import Counter

    inc, out = Counter(e.target_id for e in soc.edges), Counter(e.source_id for e in soc.edges)
    for s in soc.endpoint_summaries:
        assert s.in_edges == inc[s.endpoint_id], s.endpoint_id
        assert s.out_edges == out[s.endpoint_id], s.endpoint_id
