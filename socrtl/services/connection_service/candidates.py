"""Rank possible sources for an instance input port.

ADVISORY ONLY. Nothing here connects anything: the result is a sorted list with the *reasons*
for every score so an engineer can judge it. A name match is evidence, never a decision: the
chosen candidate becomes an ordinary ``connect`` operation that goes through the full
preconditions, validation and review pipeline.

Evidence used (each recorded as a reason): name equality / similarity, signal class (clock,
reset, DFT ...), logical-interface member agreement (same protocol, same member, opposite
roles), width agreement, scope (same module vs. needs PROMOTE_THROUGH_PORTS and how many module
boundaries), and whether the candidate is actually driven. Candidates that cannot legally feed
the port (narrower than the port, aggregates, generate-scoped, inside the destination itself)
are left out and counted in ``excluded``.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from socrtl.model.schema import DesignModel, EndpointKind, PortDirection
from socrtl.services.query_service.portgroups import port_group


@dataclass
class Candidate:
    path: str
    name: str
    instance_path: str
    kind: str
    width: int
    direction: str | None
    score: int
    reasons: list[str]
    strategy: str  # SAME_SCOPE | PROMOTE_THROUGH_PORTS
    boundaries: int  # module boundaries a promotion would cross (0 for same scope)
    width_status: str  # match | wider
    suggested_bits: str | None
    driven: bool
    usable: bool
    problem: str | None
    request: dict  # the semantic `connect` operation this candidate would become


@dataclass
class CandidateList:
    destination: str
    destination_width: int | None
    currently_connected: str | None
    candidates: list[Candidate] = field(default_factory=list)
    considered: int = 0
    excluded: dict[str, int] = field(default_factory=dict)
    note: str = ("Advisory ranking only: choosing a candidate creates a plan that is validated "
                 "before anything can be applied.")


def _tokens(name: str) -> set[str]:
    return {t for t in re.split(r"[_\W]+", name.lower()) if t}


def _chain(by_id, inst):
    out = []
    while inst is not None:
        out.append(inst)
        inst = by_id.get(inst.parent_id) if inst.parent_id else None
    return out[::-1]


def rank_candidates(model: DesignModel, destination: str, limit: int = 20, include_promotion: bool = True,
                    min_score: int | None = None, q: str | None = None) -> CandidateList:
    """``q`` (type-ahead): only signals whose path contains it, and the ones that cannot feed the port
    are listed too (flagged ``usable=False`` with the reason) so a search never silently hides a name."""
    eps = {e.path: e for e in model.endpoints}
    insts = {i.id: i for i in model.instances}
    dest = eps.get(destination)
    if dest is None:
        raise KeyError(destination)
    if dest.kind != EndpointKind.PORT or dest.direction != PortDirection.INPUT:
        raise ValueError(f"{destination} is not an instance input port: candidates are only ranked for inputs")
    D = insts[dest.instance_id]
    if D.parent_id is None:
        raise ValueError(f"{destination} belongs to the top module: its ports are the design boundary")
    P = insts[D.parent_id]
    summary = {s.endpoint_id: s for s in model.endpoint_summaries}
    expr = {x.id: x for x in model.expressions}
    conn = next((c for c in model.port_connections if c.id == f"{D.id}/conn:{dest.name}"), None)
    current = expr[conn.expression_id].text if conn and conn.expression_id and conn.expression_id in expr else None

    # logical-interface membership, for "same member" evidence
    member_of: dict[str, tuple] = {}
    for g in model.interface_groups:
        for m in g.members:
            member_of[m.endpoint_id] = (g, m)
    dgm = member_of.get(dest.id)

    out = CandidateList(destination=destination, destination_width=dest.width, currently_connected=current)
    ex: dict[str, int] = {}

    def skip(why: str) -> None:
        ex[why] = ex.get(why, 0) + 1

    dchain = _chain(insts, P)
    dtok = _tokens(dest.name)
    dgroup = port_group(dest.name, "input")
    for ep in model.endpoints:
        if ep.kind not in (EndpointKind.NET, EndpointKind.VARIABLE, EndpointKind.PORT) or ep.id == dest.id:
            continue
        if q and q.lower() not in ep.path.lower():
            continue
        out.considered += 1
        problem: str | None = None
        if ep.width is None or ep.unpacked or "." in ep.name or "[" in ep.name:
            skip("aggregate or generate-scoped")
            if not q:
                continue
            problem = "aggregate or generate-scoped: not supported as a source"
        owner = insts[ep.instance_id]
        if owner.path == D.path or owner.path.startswith(D.path + "."):
            skip("inside the destination instance")
            if not q:
                continue
            problem = "inside the destination instance (would be a loop)"
        if problem is None and dest.width is not None and ep.width is not None and ep.width < dest.width:
            skip("narrower than the port")
            if not q:
                continue
            problem = f"{ep.width} bit(s) is narrower than the port ({dest.width})"
        same = owner.id == P.id
        if problem is not None:  # only reachable while searching: shown, flagged, never offered as usable
            out.candidates.append(Candidate(
                path=ep.path, name=ep.name, instance_path=owner.path, kind=ep.kind.value, width=ep.width or 0,
                direction=ep.direction.value if ep.direction else None, score=-100, reasons=[problem],
                strategy="SAME_SCOPE" if same else "PROMOTE_THROUGH_PORTS", boundaries=0, width_status="n/a",
                suggested_bits=None, driven=False, usable=False, problem=problem,
                request={"operation": "connect", "source": ep.path, "destination": destination, "bits": None,
                         "strategy": "SAME_SCOPE" if same else "PROMOTE_THROUGH_PORTS"}))
            continue
        boundaries = 0
        if not same:
            if not include_promotion:
                skip("other scope (promotion not requested)")
                continue
            if "[" in owner.path or "[" in D.path:
                skip("inside a generate/array scope")
                continue
            cs = _chain(insts, owner)
            k = 0
            while k < min(len(cs), len(dchain)) and cs[k].id == dchain[k].id:
                k += 1
            if k == 0:
                skip("different design tree")
                continue
            boundaries = len(cs[k:]) + len(dchain[k:])
        s = summary.get(ep.id)
        driven = bool((s and s.in_edges > 0) or (ep.kind == EndpointKind.PORT and ep.direction == PortDirection.INPUT))
        reasons: list[str] = []
        score = 0
        # ---- name evidence
        if ep.name == dest.name:
            score += 40
            reasons.append(f"same name '{ep.name}'")
        else:
            ctok = _tokens(ep.name)
            if dtok and (dtok <= ctok or ctok <= dtok):
                score += 20
                reasons.append(f"name shares its words with '{dest.name}'")
            r = difflib.SequenceMatcher(None, ep.name.lower(), dest.name.lower()).ratio()
            if r >= 0.6:
                score += int(r * 15)
                reasons.append(f"similar name ({int(r * 100)}%)")
        # ---- signal class
        if dgroup != "Other" and port_group(ep.name, ep.direction.value if ep.direction else "net") == dgroup:
            score += 10
            reasons.append(f"same signal class ({dgroup})")
        # ---- logical interface
        cgm = member_of.get(ep.id)
        if dgm and cgm and dgm[0].kind == "bus" and cgm[0].kind == "bus" \
                and dgm[0].protocol == cgm[0].protocol and dgm[1].name == cgm[1].name \
                and dgm[0].id != cgm[0].id:
            opposite = (dgm[0].role, cgm[0].role) in (("slave", "master"), ("master", "slave"))
            score += 25 if opposite else 10
            reasons.append(f"{cgm[0].protocol} member '{cgm[1].name}' of {cgm[0].name}"
                           + (" (master->slave)" if opposite else " (roles not opposite)"))
        # ---- width
        if dest.width is not None and ep.width == dest.width:
            score += 20
            reasons.append(f"width {ep.width} matches")
            wstat, bits = "match", None
        else:
            score += 3
            wstat = "wider"
            bits = f"{(dest.width or 1) - 1}:0" if (dest.width or 1) > 1 else "0"
            reasons.append(f"wider ({ep.width} bit(s) vs {dest.width}): select bits, suggested [{bits}]")
        # ---- scope
        if same:
            score += 15
            reasons.append(f"visible in {P.path} (no new ports)")
        else:
            score -= 3 * boundaries
            reasons.append(f"in {owner.path}: needs PROMOTE_THROUGH_PORTS across {boundaries} module boundar"
                           f"{'y' if boundaries == 1 else 'ies'}")
        # ---- driven
        if driven:
            score += 8
        else:
            score -= 25
            reasons.append("has no driver")
        req = {"operation": "connect", "source": ep.path if not same else ep.name, "destination": destination,
               "bits": bits, "strategy": "SAME_SCOPE" if same else "PROMOTE_THROUGH_PORTS"}
        if min_score is not None and score < min_score:
            skip("below the minimum score")
            continue
        out.candidates.append(Candidate(
            path=ep.path, name=ep.name, instance_path=owner.path, kind=ep.kind.value,
            width=ep.width, direction=ep.direction.value if ep.direction else None, score=score,
            reasons=reasons, strategy=req["strategy"], boundaries=boundaries, width_status=wstat,
            suggested_bits=bits, driven=driven, usable=True, problem=None, request=req))
    out.candidates.sort(key=lambda c: (not c.usable, -c.score, c.boundaries, c.path))
    out.candidates = out.candidates[:limit]
    out.excluded = dict(sorted(ex.items()))
    return out
