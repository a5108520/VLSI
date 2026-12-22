"""Phase B: expression trees are persisted; concat/replication/extension map exactly."""

from __future__ import annotations

from pathlib import Path

import pytest

from socrtl.frontends.base import RawExpr
from socrtl.model.connectivity.builder import (
    Const,
    EndpointSet,
    Piece,
    Slice,
    Unresolved,
    _EdgeSink,
    pieces,
)
from socrtl.model.schema import EdgeKind, ids
from socrtl.model.schema.entities import Endpoint
from socrtl.model.schema.enums import EndpointKind, ExprKind, MappingKind

K = ExprKind
GPU = "soc_top.u_cluster.u_accel.u_gpu"


def find(m, src, dst, kind=None):
    return [e for e in m.edges if e.source_id.removeprefix("ep:") == src
            and e.target_id.removeprefix("ep:") == dst and (kind is None or e.kind == kind)]


def one(m, src, dst, kind=None):
    hits = find(m, src, dst, kind)
    assert len(hits) == 1, f"{src} -> {dst}: {len(hits)}"
    return hits[0]


def summary(m, path):
    return next(s for s in m.endpoint_summaries if s.endpoint_id == f"ep:{path}")


@pytest.fixture
def soc(compile_design):
    return compile_design("soc_v1")[1].model


@pytest.fixture
def cases(compile_design):
    return compile_design("connectivity_cases")[1].model


# ------------------------------------------------------ concat / replication
def test_concatenation_maps_each_piece_to_its_exact_position(soc):
    g = f"{GPU}.g_gpc[2].u_gpc.hdr_i"  # .hdr_i({hdr[3:0], payload[11:0]})
    hi = one(soc, f"{GPU}.hdr", g)
    lo = one(soc, f"{GPU}.payload", g)
    assert (hi.source_lsb, hi.target_lsb, hi.width, hi.mapping) == (0, 12, 4, MappingKind.CONCATENATED)
    assert (lo.source_lsb, lo.target_lsb, lo.width, lo.mapping) == (0, 0, 12, MappingKind.CONCATENATED)
    s = summary(soc, g)
    assert s.driven_ranges == ((0, 16),) and s.fully_driven is True


def test_replication_is_one_edge_with_target_width(soc):
    e = one(soc, f"{GPU}.enable", f"{GPU}.g_gpc[1].u_gpc.mask_i")  # .mask_i({8{enable}})
    assert e.mapping == MappingKind.REPLICATED
    assert (e.source_lsb, e.target_lsb, e.width, e.target_width) == (0, 0, 1, 8)
    assert summary(soc, f"{GPU}.g_gpc[1].u_gpc.mask_i").fully_driven is True


def test_constants_inside_concatenations_become_constant_pieces(soc):
    # payload = {4'd0, cfg_i}: cfg_i fills [0,8), the 4-bit zero constant fills [8,12)
    c = one(soc, f"{GPU}.cfg_i", f"{GPU}.payload")
    assert (c.source_lsb, c.target_lsb, c.width) == (0, 0, 8)
    const_edges = [e for e in soc.edges if e.target_id == f"ep:{GPU}.payload"
                   and e.kind == EdgeKind.CONSTANT_DRIVE]
    assert len(const_edges) == 1
    ce = const_edges[0]
    assert (ce.target_lsb, ce.width) == (8, 4)
    ep = next(x for x in soc.endpoints if x.id == ce.source_id)
    assert ep.kind == EndpointKind.CONSTANT and ep.constant_value in ("4'b0", "4'd0", "4'h0")
    assert summary(soc, f"{GPU}.payload").fully_driven is True


def test_slice_inside_concat_and_scalar_piece(soc):
    # status = {st[31:1], accel_orphan}
    base = "soc_top.u_cluster.u_accel"
    hi = one(soc, f"{base}.st", f"{base}.status")
    assert (hi.source_lsb, hi.target_lsb, hi.width) == (1, 1, 31)
    lo = one(soc, f"{base}.accel_orphan", f"{base}.status")
    assert (lo.source_lsb, lo.target_lsb, lo.width) == (0, 0, 1)
    assert summary(soc, f"{base}.status").fully_driven is True


def test_concat_status_o_keeps_operator_dependencies(soc):
    # status_o = gpu_status ^ {24'd0, cfg_bus[7:0]}  -> an operator: dependencies, UNKNOWN
    deps = {e.source_id.removeprefix("ep:") for e in soc.edges
            if e.target_id == "ep:soc_top.status_o"}
    assert deps == {"soc_top.gpu_status", "soc_top.cfg_bus"}
    assert all(e.mapping == MappingKind.UNKNOWN for e in soc.edges
               if e.target_id == "ep:soc_top.status_o")


def test_unknown_edges_shrink_but_never_disappear(soc):
    unk = sum(e.mapping == MappingKind.UNKNOWN for e in soc.edges)
    assert 0 < unk < 70  # was 82 before Phase B; remaining ones are operators / ternaries


# ------------------------------------------------- extension and truncation
def test_multi_piece_extension_zero_fills_the_rest(cases):
    # z12 = {a4, 2'b01}: 6 bits into 12 -> constant piece [0,2), a4 [2,6), zero extension [6,12)
    p0 = [e for e in cases.edges if e.target_id == "ep:top.z12"]
    by = {(e.target_lsb, e.width, e.mapping) for e in p0}
    assert (0, 2, MappingKind.CONCATENATED) in by
    assert (2, 4, MappingKind.CONCATENATED) in by
    assert (6, 6, MappingKind.ZERO_EXTENDED) in by
    assert summary(cases, "top.z12").fully_driven is True


def test_replicated_slice_and_nested_pieces(cases):
    rep = one(cases, "top.a4", "top.rep8")
    assert (rep.source_lsb, rep.width, rep.target_width, rep.mapping) == (0, 2, 8, MappingKind.REPLICATED)
    nested = {(e.target_lsb, e.target_width or e.width, e.mapping)
              for e in cases.edges if e.target_id == "ep:top.nested"}
    assert nested == {(0, 2, MappingKind.CONCATENATED), (2, 2, MappingKind.CONCATENATED),
                      (4, 4, MappingKind.CONCATENATED), (8, 2, MappingKind.REPLICATED)}
    assert summary(cases, "top.nested").fully_driven is True


def test_concat_truncated_to_target_keeps_only_the_low_piece(cases):
    e = [x for x in cases.edges if x.target_id == "ep:top.trunc4"]
    assert len(e) == 1 and (e[0].target_lsb, e[0].width) == (0, 4)
    assert summary(cases, "top.trunc4").fully_driven is True


def test_extension_edges_extend_driven_coverage(compile_design):
    m = compile_design("connectivity_cases")[1].model
    # the Phase-A single-slice SIGN_EXTENDED edge now drives all 8 bits of the target
    s = summary(m, "top.u_sign.wide_o")
    assert s.driven_ranges == ((0, 8),) and s.fully_driven is True


# ------------------------------------------------------- expression storage
def test_expression_tree_is_persisted_with_operands_and_dependencies(soc):
    root = next(x for x in soc.expressions
                if x.id == f"inst:{GPU}.g_gpc[0].u_gpc/conn:hdr_i/expr")
    assert root.kind == "CONCATENATION" and root.role == "connection" and root.width == 16
    assert root.text == "{hdr[3:0], payload[11:0]}"
    assert root.owner_id == f"inst:{GPU}.g_gpc[0].u_gpc/conn:hdr_i"
    kids = sorted((o for o in soc.expression_operands if o.expression_id == root.id),
                  key=lambda o: o.ordinal)
    assert [o.ordinal for o in kids] == [0, 1]
    nodes = {x.id: x for x in soc.expressions}
    first, second = nodes[kids[0].operand_id], nodes[kids[1].operand_id]
    assert (first.kind, first.text, first.index_lo, first.sel_width) == ("PART_SELECT", "hdr[3:0]", 0, 4)
    assert (second.kind, second.text, second.index_lo, second.sel_width) == (
        "PART_SELECT", "payload[11:0]", 0, 12)
    assert set(root.dependencies) == {f"ep:{GPU}.hdr", f"ep:{GPU}.payload"}
    ref = nodes[f"{first.id}/0"]
    assert ref.kind == "ENDPOINT_REFERENCE" and ref.endpoint_id == f"ep:{GPU}.hdr"
    assert nodes[f"inst:{GPU}.g_gpc[0].u_gpc/conn:mask_i/expr"].kind == "REPLICATION"
    assert nodes[f"inst:{GPU}.g_gpc[0].u_gpc/conn:mask_i/expr"].count == 8


def test_assignment_expressions_have_source_and_target_roots(soc):
    src = next(x for x in soc.expressions if x.id == f"inst:{GPU}/assign:1/expr/src")  # payload
    tgt = next(x for x in soc.expressions if x.id == f"inst:{GPU}/assign:1/expr/tgt")
    assert src.role == "source" and tgt.role == "target" and src.owner_id == tgt.owner_id
    assert tgt.kind == "ENDPOINT_REFERENCE" and tgt.endpoint_id == f"ep:{GPU}.payload"
    edges = [e for e in soc.edges if e.binding_id == src.owner_id]
    assert edges and all(e.kind == EdgeKind.CONTINUOUS_ASSIGNMENT or e.kind == EdgeKind.CONSTANT_DRIVE
                         for e in edges)


def test_tree_integrity(soc):
    nodes = {x.id: x for x in soc.expressions}
    children = {o.operand_id for o in soc.expression_operands}
    assert all(o.expression_id in nodes and o.operand_id in nodes for o in soc.expression_operands)
    parents: dict[str, int] = {}
    for o in soc.expression_operands:
        parents[o.operand_id] = parents.get(o.operand_id, 0) + 1
    assert all(n == 1 for n in parents.values())  # a tree, not a DAG
    roots = [x for x in soc.expressions if x.id not in children]
    assert roots and all(r.role in ("connection", "source", "target", "condition") for r in roots)
    assert all(x.role is None for x in soc.expressions if x.id in children)
    for x in soc.expressions:  # ordinals are contiguous per parent
        kids = sorted(o.ordinal for o in soc.expression_operands if o.expression_id == x.id)
        assert kids == list(range(len(kids)))
    eps = {e.id for e in soc.endpoints}
    assert all(d in eps for x in soc.expressions for d in x.dependencies)


def test_expression_regions_slice_back_to_their_text(soc):
    regions = {r.id: r for r in soc.regions}
    files = {f.id: f for f in soc.files}
    checked = 0
    for x in soc.expressions:
        if x.region_id is None or x.text is None or x.role == "connection":
            continue  # connection roots carry the *connection-level* text, not the node range
        r = regions[x.region_id]
        data = Path(files[r.file_id].path).read_bytes()[r.start_byte:r.end_byte].decode()
        assert data.strip() == x.text, (x.id, data, x.text)
        checked += 1
    assert checked > 100


def test_expression_ids_are_stable_across_recompiles(compile_design):
    a = compile_design("soc_v1")[1].model
    b = compile_design("soc_v1")[1].model
    assert [x.id for x in a.expressions] == [x.id for x in b.expressions]
    assert a.snapshot_id == b.snapshot_id


def test_expression_table_is_queryable(compile_design, store, monkeypatch):
    from socrtl.tests.legacy_store import rows_writer

    monkeypatch.setattr(store, "_save_packed", rows_writer(store))  # SQL rows: snapshots of older versions
    _, out = compile_design("soc_v1")
    c = store.connection
    n = c.execute("SELECT COUNT(*) FROM expressions WHERE snapshot_id=? AND kind='REPLICATION'",
                  (out.model.snapshot_id,)).fetchone()[0]
    assert n >= 4
    kids = c.execute("SELECT COUNT(*) FROM expression_operands WHERE snapshot_id=?",
                     (out.model.snapshot_id,)).fetchone()[0]
    assert kids == len(out.model.expression_operands) > 0


# ------------------------------------------------ builder rules, no compiler
def mk_ep(path, width=8):
    return Endpoint(id=ids.endpoint_id(path), instance_id="inst:x", kind=EndpointKind.NET,
                    name=path, path=path, width=width, msb=width - 1, lsb=0)


def eps_of(*endpoints):
    s = EndpointSet()
    for e in endpoints:
        s.endpoints[e.id] = e
    return s


def ref(path, width):
    return RawExpr(kind=K.ENDPOINT_REFERENCE, endpoint=path, width=width)


def const(v, w):
    return RawExpr(kind=K.CONSTANT, const=v, width=w)


def test_pieces_orders_operands_msb_first():
    e = RawExpr(kind=K.CONCATENATION, width=12, operands=[ref("a", 4), ref("b", 8)])
    ps = pieces(e, eps_of(mk_ep("a", 4), mk_ep("b", 8)))
    assert [(p.offset, p.width, p.what) for p in ps] == [
        (0, 8, Slice("ep:b", 0, 8)), (8, 4, Slice("ep:a", 0, 4))]


def test_pieces_nested_concat_and_replication():
    inner = RawExpr(kind=K.CONCATENATION, width=3, operands=[ref("a", 1), const("2'b01", 2)])
    e = RawExpr(kind=K.REPLICATION, width=6, count=2, operands=[inner])
    ps = pieces(e, eps_of(mk_ep("a", 1)))
    # inner has 2 pieces, so replication expands: 2 * 2 pieces at offsets 0,2,3,5
    assert sorted((p.offset, p.width) for p in ps) == [(0, 2), (2, 1), (3, 2), (5, 1)]


def test_pieces_single_slice_replication_stays_one_piece():
    e = RawExpr(kind=K.REPLICATION, width=8, count=8, operands=[
        RawExpr(kind=K.CONCATENATION, width=1, operands=[ref("a", 1)])])
    ps = pieces(e, eps_of(mk_ep("a", 1)))
    assert ps == [Piece(0, 8, Slice("ep:a", 0, 1), 8, True)]


def test_pieces_with_unknown_operand_width_degrade_to_dependencies():
    e = RawExpr(kind=K.CONCATENATION, width=8, operands=[ref("a", 4), RawExpr(kind=K.UNKNOWN, width=4)])
    ps = pieces(e, eps_of(mk_ep("a", 4)))
    assert ps is not None and all(isinstance(p.what, Slice | Unresolved | Const) for p in ps)


def test_sign_extension_of_a_multi_piece_value_replicates_the_msb():
    eps = eps_of(mk_ep("a", 2), mk_ep("b", 2), mk_ep("t", 8))
    sink = _EdgeSink(eps, {"x": __import__("socrtl.model.schema.entities", fromlist=["Instance"]).Instance(
        id="inst:x", path="x", name="x", parent_id=None, definition_id="d", definition_name="d")})
    e = RawExpr(kind=K.CONCATENATION, width=4, signed=True, operands=[ref("a", 2), ref("b", 2)])
    # drive the signed-extension branch directly (a concatenation is never signed in SV, but the
    # branch must still be exact for any signed multi-piece value)
    ps = pieces(e, eps)
    sink._extension(EdgeKind.CONTINUOUS_ASSIGNMENT, ps, True, 4, Slice("ep:t", 0, 8), "x", "v", None, None)
    (edge,) = sink.edges.values()
    assert edge.mapping == MappingKind.SIGN_EXTENDED
    assert (edge.source_id, edge.source_lsb, edge.width, edge.target_lsb, edge.target_width) == (
        "ep:a", 1, 1, 4, 4)
