"""Builder rules on hand-made RawExpr trees (no compiler): pins resolution policy."""

from __future__ import annotations

import pytest

from socrtl.frontends.base import RawExpr
from socrtl.model.connectivity.builder import (
    Const,
    EndpointSet,
    Slice,
    Unresolved,
    _mapping,
    resolve,
    summarize,
)
from socrtl.model.schema import ids
from socrtl.model.schema.entities import ConnectivityEdge, Endpoint
from socrtl.model.schema.enums import EdgeKind, EndpointKind, ExprKind, MappingKind

K = ExprKind


def mk_ep(path, width=8, msb=None, lsb=0, descending=True, unpacked=False):
    msb = (width - 1) if msb is None and width else msb
    return Endpoint(id=ids.endpoint_id(path), instance_id="inst:x", kind=EndpointKind.NET,
                    name=path, path=path, width=width, msb=msb, lsb=lsb,
                    descending=descending, unpacked=unpacked)


def eps(*endpoints):
    s = EndpointSet()
    for e in endpoints:
        s.endpoints[e.id] = e
    return s


def ref(path, width=8):
    return RawExpr(kind=K.ENDPOINT_REFERENCE, endpoint=path, width=width)


def sel(kind, path, lo, w, width=8):
    return RawExpr(kind=kind, width=w, index_lo=lo, sel_width=w, operands=[ref(path, width)])


# --------------------------------------------------------------- resolve
def test_whole_reference_and_selects_resolve_to_exact_slices():
    s = eps(mk_ep("a", 16))
    assert resolve(ref("a", 16), s) == Slice("ep:a", 0, 16)
    assert resolve(sel(K.PART_SELECT, "a", 8, 8, 16), s) == Slice("ep:a", 8, 8)
    assert resolve(sel(K.INDEXED_PART_SELECT, "a", 4, 4, 16), s) == Slice("ep:a", 4, 4)
    assert resolve(sel(K.BIT_SELECT, "a", 15, 1, 16), s) == Slice("ep:a", 15, 1)


def test_declared_lsb_offset_is_translated():
    # logic [23:8] v;  v[15:8] -> offsets 0..7
    s = eps(mk_ep("v", 16, msb=23, lsb=8))
    assert resolve(sel(K.PART_SELECT, "v", 8, 8, 16), s) == Slice("ep:v", 0, 8)
    assert resolve(sel(K.PART_SELECT, "v", 16, 8, 16), s) == Slice("ep:v", 8, 8)


@pytest.mark.parametrize("expr, endpoint, why", [
    (RawExpr(kind=K.PART_SELECT, index_lo=None, sel_width=None, operands=[ref("a")]),
     mk_ep("a"), "non-constant"),
    (sel(K.PART_SELECT, "a", 0, 4), mk_ep("a", descending=False), "ascending"),
    (sel(K.PART_SELECT, "a", 0, 4), mk_ep("a", unpacked=True), "aggregate"),
    (sel(K.PART_SELECT, "a", 6, 4), mk_ep("a", 8), "outside"),
    (sel(K.PART_SELECT, "a", -1, 4), mk_ep("a", 8), "outside"),
])
def test_unresolvable_selects_become_unresolved_not_guesses(expr, endpoint, why):
    r = resolve(expr, eps(endpoint))
    assert isinstance(r, Unresolved) and why in r.reason and r.deps == ("ep:a",)


def test_constants_and_block_locals():
    s = eps(mk_ep("a"))
    assert resolve(RawExpr(kind=K.CONSTANT, const="4'hF", width=4), s) == Const("4'hF", 4)
    r = resolve(ref("not_an_endpoint"), s)
    assert isinstance(r, Unresolved) and r.deps == () and "block-local" in r.reason


def test_implicit_casts_are_transparent_explicit_casts_are_not():
    s = eps(mk_ep("a", 4))
    implicit = RawExpr(kind=K.CAST, implicit=True, width=8, operands=[ref("a", 4)])
    assert resolve(implicit, s) == Slice("ep:a", 0, 4)
    explicit = RawExpr(kind=K.CAST, implicit=False, width=8, operands=[ref("a", 4)])
    r = resolve(explicit, s)
    assert isinstance(r, Unresolved) and r.deps == ("ep:a",)  # handled by the caller via CAST mapping


@pytest.mark.parametrize("kind", [K.CONCATENATION, K.REPLICATION, K.BINARY_OPERATOR,
                                  K.UNARY_OPERATOR, K.TERNARY_OPERATOR])
def test_compound_expressions_keep_all_dependencies(kind):
    e = RawExpr(kind=kind, width=8, operands=[ref("a"), RawExpr(kind=K.CONSTANT, const="1", width=1),
                                              sel(K.PART_SELECT, "b", 0, 4)])
    r = resolve(e, eps(mk_ep("a"), mk_ep("b")))
    assert isinstance(r, Unresolved) and set(r.deps) == {"ep:a", "ep:b"}


# --------------------------------------------------------------- mapping
@pytest.mark.parametrize("src, dst, signed, expected", [
    (8, 8, False, (MappingKind.DIRECT, 8)),
    (24, 16, False, (MappingKind.TRUNCATED, 16)),
    (4, 8, False, (MappingKind.ZERO_EXTENDED, 4)),
    (4, 8, True, (MappingKind.SIGN_EXTENDED, 4)),
    (1, 1, True, (MappingKind.DIRECT, 1)),
])
def test_mapping_kind_from_widths_and_signedness(src, dst, signed, expected):
    assert _mapping(src, dst, signed) == expected


# ------------------------------------------------------------- summaries
def edge(src, dst, slo=0, dlo=0, w=8, mapping=MappingKind.DIRECT, kind=EdgeKind.PORT_BINDING):
    return ConnectivityEdge(id=f"e:{src}:{dst}:{slo}:{dlo}", kind=kind, source_id=src,
                            source_lsb=slo if mapping != MappingKind.UNKNOWN else None,
                            target_id=dst, target_lsb=dlo if mapping != MappingKind.UNKNOWN else None,
                            width=w if mapping != MappingKind.UNKNOWN else None, mapping=mapping)


def summ(endpoints, edges):
    return {s.endpoint_id: s for s in summarize({e.id: e for e in endpoints}, edges)}


def test_partial_drive_is_not_fully_driven():
    t = mk_ep("t", 16)
    s = summ([mk_ep("a"), t], [edge("ep:a", "ep:t", 0, 0, 8)])["ep:t"]
    assert s.driven_ranges == ((0, 8),) and s.fully_driven is False


def test_two_halves_merge_into_full_drive():
    t = mk_ep("t", 16)
    s = summ([mk_ep("a"), mk_ep("b"), t],
             [edge("ep:a", "ep:t", 0, 0, 8), edge("ep:b", "ep:t", 0, 8, 8)])["ep:t"]
    assert s.driven_ranges == ((0, 16),) and s.fully_driven is True


def test_overlapping_ranges_merge_without_double_counting():
    t = mk_ep("t", 8)
    s = summ([mk_ep("a"), mk_ep("b"), t],
             [edge("ep:a", "ep:t", 0, 0, 6), edge("ep:b", "ep:t", 0, 4, 4)])["ep:t"]
    assert s.driven_ranges == ((0, 8),) and s.fully_driven is True and s.in_edges == 2


def test_unknown_edges_make_drive_undecidable_not_false():
    t = mk_ep("t", 8)
    s = summ([mk_ep("a"), t], [edge("ep:a", "ep:t", mapping=MappingKind.UNKNOWN)])["ep:t"]
    assert s.has_unknown_in and s.fully_driven is None and s.driven_ranges == ()


def test_constant_drive_flag_and_bidirectional_counts_both_ends():
    t, c = mk_ep("t", 1), mk_ep("c", 1)
    s = summ([c, t], [edge("ep:c", "ep:t", 0, 0, 1, kind=EdgeKind.CONSTANT_DRIVE)])
    assert s["ep:t"].has_const_in and s["ep:c"].out_edges == 1
    a, b = mk_ep("a", 1), mk_ep("b", 1)
    s = summ([a, b], [edge("ep:a", "ep:b", 0, 0, 1, kind=EdgeKind.BIDIRECTIONAL)])
    assert s["ep:a"].in_edges == s["ep:b"].in_edges == 1
    assert s["ep:a"].out_edges == s["ep:b"].out_edges == 1
    assert s["ep:a"].fully_driven is True and s["ep:b"].fully_driven is True
