"""Interface compatibility: which groups are linked, and do they fit together?

A *link* exists between two groups when member endpoints of one reach member endpoints of the
other through (resolved, i.e. pass-through) wiring. It is derived from the endpoint graph on
demand; nothing is stored beyond the findings of the IF* checks.

Rows follow the spec's report shape (check, left, right, status).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from socrtl.model.connectivity.graph import Graph
from socrtl.model.schema import DesignModel, InterfaceGroup, PortDirection

from .protocols import PROTOCOLS

PASS, WARNING, ERROR = "PASS", "WARNING", "ERROR"
_RANK = {PASS: 0, WARNING: 1, ERROR: 2}


@dataclass(frozen=True)
class Row:
    check: str
    left: str
    right: str
    status: str
    detail: str = ""


@dataclass
class InterfaceLink:
    a: InterfaceGroup  # the initiating side when roles are known (master)
    b: InterfaceGroup
    connected: dict[str, str] = field(default_factory=dict)  # member -> member (same-name links)
    mismatched: list[tuple[str, str]] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)

    @property
    def status(self) -> str:
        return max((r.status for r in self.rows), key=_RANK.__getitem__, default=PASS)


def find_links(model: DesignModel, groups: tuple[InterfaceGroup, ...] | None = None
               ) -> list[InterfaceLink]:
    groups = groups if groups is not None else model.interface_groups
    ep_by_id = {e.id: e for e in model.endpoints}
    graph = Graph(ep_by_id, list(model.edges))
    owner: dict[str, tuple[InterfaceGroup, str]] = {}
    for g in groups:
        if g.kind == "bus" and g.protocol in PROTOCOLS and PROTOCOLS[g.protocol].check_links:
            for m in g.members:
                owner[m.endpoint_id] = (g, m.name)
    pairs: dict[tuple[str, str], InterfaceLink] = {}
    for eid, (ga, ma) in owner.items():
        ep = ep_by_id[eid]
        if ep.direction != PortDirection.OUTPUT or ep.width is None:
            continue
        for r in graph.downstream(eid, 0, ep.width):
            hit = owner.get(r.endpoint_id)
            if hit is None or hit[0].id == ga.id:
                continue
            gb, mb = hit
            key = tuple(sorted((ga.id, gb.id)))
            link = pairs.setdefault(key, InterfaceLink(a=ga, b=gb))  # type: ignore[arg-type]
            if ma == mb:
                link.connected[ma] = mb
            else:
                link.mismatched.append((ma, mb))
    out = []
    for link in pairs.values():
        _orient(link)
        _analyze(link)
        out.append(link)
    return sorted(out, key=lambda l: (l.a.id, l.b.id))


def _orient(link: InterfaceLink) -> None:
    if link.b.role == "master" and link.a.role != "master":
        link.a, link.b = link.b, link.a


def _analyze(link: InterfaceLink) -> None:
    a, b = link.a, link.b
    rows = link.rows
    proto = PROTOCOLS.get(a.protocol)
    # protocol
    rows.append(Row("Protocol", a.protocol, b.protocol, PASS if a.protocol == b.protocol else ERROR,
                    "" if a.protocol == b.protocol else "different protocols cannot be connected"))
    # roles
    ok_roles = {("master", "slave"), ("slave", "master")}
    if a.role is None or b.role is None:
        st, why = WARNING, "role could not be determined for one side"
    elif (a.role, b.role) in ok_roles:
        st, why = PASS, ""
    else:
        st, why = ERROR, f"{a.role} connected to {b.role}"
    rows.append(Row("Roles", f"{a.role or '?'} -> {b.role or '?'}", "", st, why))
    if a.protocol != b.protocol or proto is None:
        return
    # widths
    for p in ("ADDR_WIDTH", "DATA_WIDTH"):
        va, vb = a.parameters.get(p), b.parameters.get(p)
        if va is None and vb is None:
            continue
        rows.append(Row(p, str(va), str(vb), PASS if va == vb else ERROR))
    va, vb = a.parameters.get("ID_WIDTH"), b.parameters.get("ID_WIDTH")
    if va is not None or vb is not None:
        if va == vb:
            st = PASS
        elif (va or 0) > (vb or 0):  # initiator IDs do not fit the target
            st = ERROR
        else:
            st = WARNING
        rows.append(Row("ID_WIDTH", str(va), str(vb), st,
                        "" if va == vb else "initiator ID is wider than the target ID" if st == ERROR
                        else "target ID is wider than the initiator ID"))
    va, vb = a.parameters.get("USER_WIDTH"), b.parameters.get("USER_WIDTH")
    if va and vb:  # one-sided USER signals are reported once, as an optional-member row below
        rows.append(Row("USER_WIDTH", str(va), str(vb), PASS if va == vb else WARNING))
    # members
    pa, pb = {m.name for m in a.members}, {m.name for m in b.members}
    req_missing = sorted(r for r in proto.required if (r not in pa or r not in pb))
    rows.append(Row("Required members", f"{len(proto.required) - len([r for r in proto.required if r not in pa])}/{len(proto.required)}",
                    f"{len(proto.required) - len([r for r in proto.required if r not in pb])}/{len(proto.required)}",
                    ERROR if req_missing else PASS,
                    f"missing: {', '.join(req_missing)}" if req_missing else ""))
    unconnected = sorted(r for r in proto.required if r in pa and r in pb and r not in link.connected)
    if unconnected:
        rows.append(Row("Required members connected", "", "", ERROR,
                        f"present on both sides but not connected: {', '.join(unconnected)}"))
    only = sorted((pa ^ pb) - set(proto.required))
    for m in only:
        side = "left" if m in pa else "right"
        rows.append(Row(f"Optional member {m.upper()}", "present" if m in pa else "absent",
                        "present" if m in pb else "absent", WARNING, f"only on the {side} side"))
