"""Build logical-interface groups on top of the endpoint graph.

Metadata sources, strongest first. A port claimed by a stronger source is never re-claimed:

  1. SV_INTERFACE   - SystemVerilog interface ports (members are the interface instance's signals)
  2. IP_MANIFEST    - declarations from an IP manifest (Phase J), keyed by definition
  3. USER_DEFINED   - `interfaces:` in project.yaml, keyed by definition
  4. INFERRED       - naming rules (protocol member names with a `<prefix>_` convention)

Groups only reference endpoints. Nothing here adds connectivity.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from socrtl.model.schema import (
    DesignModel,
    EdgeKind,
    EndpointKind,
    InterfaceGroup,
    InterfaceMember,
    PortDirection,
)

from .protocols import (
    INFERENCE_ORDER,
    PROTOCOLS,
    Protocol,
    classify_axi,
    role_for,
    width_parameters,
)

_CLK = re.compile(r"(^|_)(clk|clock|pclk|aclk|hclk)(_|$|\d)", re.I)
_RST = re.compile(r"(^|_)(rst|reset|presetn|aresetn|hresetn)(_|$|n$|\d)|resetn$|rstn$", re.I)
_LOW = re.compile(r"(_n|_b|n_|resetn|rstn|presetn|aresetn|hresetn|_l)(_|$)|n$", re.I)
_IRQ = re.compile(r"(^|_)(irq|intr|interrupt)(_|$|\d)", re.I)
_DFT = re.compile(r"(^|_)(scan|dft|test_mode|testmode|jtag|tck|tms|tdi|tdo|bist|mbist)(_|$|\d)", re.I)
_ROLE_WORDS = {"master": "master", "mst": "master", "manager": "master", "source": "master",
               "slave": "slave", "slv": "slave", "subordinate": "slave", "sink": "slave"}

SOURCES = ("SV_INTERFACE", "IP_MANIFEST", "USER_DEFINED", "INFERRED")

_SORTED_MEMBERS: dict[str, tuple[str, ...]] = {
    name: tuple(sorted((x.name for x in proto.members), key=len, reverse=True))
    for name, proto in PROTOCOLS.items()
}


def _lower_matches(port: str, protocol: Protocol) -> tuple[str, str] | None:
    """(prefix, member) if `port` is `<prefix><member>` with prefix '' or ending in '_'."""
    low = port.lower()
    members = _SORTED_MEMBERS.get(protocol.name)
    if members is None:
        members = tuple(sorted((x.name for x in protocol.members), key=len, reverse=True))
        _SORTED_MEMBERS[protocol.name] = members
    for m in members:
        if low.endswith(m):
            prefix = port[: len(port) - len(m)]
            if prefix == "" or prefix.endswith("_"):
                return prefix, m
    return None


class _Ctx:
    def __init__(self, model: DesignModel) -> None:
        self.model = model
        self.ep = {e.path: e for e in model.endpoints}
        self.ports_by_def: dict[str, list] = defaultdict(list)
        for p in sorted(model.ports, key=lambda p: p.index):
            self.ports_by_def[p.definition_id].append(p)
        self.bindings: dict[str, str] = {}  # port endpoint id -> interface instance endpoint id
        for e in model.edges:
            if e.kind in (EdgeKind.INTERFACE_BINDING, EdgeKind.MODPORT_BINDING):
                self.bindings[e.target_id] = e.source_id
        self.members_of_instance: dict[str, list] = defaultdict(list)
        for e in model.endpoints:
            if e.kind == EndpointKind.INTERFACE_MEMBER:
                self.members_of_instance[e.instance_id].append(e)
        self.inst_by_path = {i.path: i for i in model.instances}
        self.ep_by_id = {e.id: e for e in model.endpoints}


def _member(ctx: _Ctx, inst_path: str, member: str, port: str, required: bool) -> InterfaceMember | None:
    ep = ctx.ep.get(f"{inst_path}.{port}")
    if ep is None:
        return None
    return InterfaceMember(name=member, endpoint_id=ep.id, port_name=port, direction=ep.direction,
                           required=required)


def _make(ctx: _Ctx, inst, name: str, kind: str, protocol: str, role: str | None, source: str,
          members: list[InterfaceMember], prefix: str | None = None, polarity: str | None = None,
          proto: Protocol | None = None) -> InterfaceGroup:
    widths = {m.name: ctx.ep_by_id[m.endpoint_id].width for m in members}
    params: dict[str, int] = {}
    missing: tuple[str, ...] = ()
    if proto is not None:
        present = {m.name for m in members}
        missing = tuple(r for r in proto.required if r not in present)
        params = width_parameters(proto, widths)
    return InterfaceGroup(
        id=f"if:{inst.path}/{name}", instance_id=inst.id, name=name, kind=kind, protocol=protocol,
        role=role, source=source, prefix=prefix, polarity=polarity,
        members=tuple(sorted(members, key=lambda m: m.name)), missing_required=missing,
        parameters=params)


def build_interface_groups(model: DesignModel, user_decls: list[dict[str, Any]] | tuple = (),
                           manifest_decls: list[dict[str, Any]] | tuple = ()
                           ) -> tuple[tuple[InterfaceGroup, ...], list[str]]:
    """Returns (groups, notes). Notes describe declarations that could not be applied; they are
    reported, never silently dropped."""
    ctx = _Ctx(model)
    ep_by_id = ctx.ep_by_id
    notes: list[str] = []
    out: list[InterfaceGroup] = []
    decls_by_def: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for src, decls in (("IP_MANIFEST", manifest_decls), ("USER_DEFINED", user_decls)):
        for d in decls:
            decls_by_def[d["definition"]].append((src, d))
    infer_cache: dict[tuple[str, frozenset[str]], tuple[list, list]] = {}

    for inst in sorted(model.instances, key=lambda i: i.path):
        ports = ctx.ports_by_def.get(inst.definition_id, [])
        if not ports:
            continue
        pname = {p.name: p for p in ports}
        claimed: set[str] = set()
        names: set[str] = set()

        def unique(n: str) -> str:
            base, k = n or "if", 1
            while n in names:
                k += 1
                n = f"{base}_{k}"
            names.add(n)
            return n

        # ---- 1. SystemVerilog interface ports
        for p in ports:
            if p.direction != PortDirection.INTERFACE:
                continue
            ep = ctx.ep.get(f"{inst.path}.{p.name}")
            iface_ep = ep_by_id.get(ctx.bindings.get(ep.id, "")) if ep else None
            members: list[InterfaceMember] = []
            if iface_ep is not None:
                iinst = ctx.inst_by_path.get(iface_ep.path)
                for me in sorted(ctx.members_of_instance.get(iinst.id, []) if iinst else [],
                                 key=lambda e: e.name):
                    members.append(InterfaceMember(name=me.name, endpoint_id=me.id, port_name=me.name,
                                                   direction=me.direction))
            role = _ROLE_WORDS.get((ep.modport or "").lower()) if ep else None
            out.append(_make(ctx, inst, unique(p.name), "bus", "custom", role, "SV_INTERFACE", members))
            claimed.add(p.name)

        # ---- 2/3. declarations (manifest, then user)
        for src, d in sorted(decls_by_def.get(inst.definition_name, []), key=lambda x: SOURCES.index(x[0])):
            g = _apply_decl(ctx, inst, d, src, pname, claimed, notes, unique)
            if g is not None:
                out.append(g)

        # ---- 4. naming-rule inference
        out.extend(_infer(ctx, inst, ports, claimed, unique, infer_cache))

    return tuple(sorted(out, key=lambda g: g.id)), notes


def _apply_decl(ctx: _Ctx, inst, d: dict[str, Any], source: str, pname: dict, claimed: set[str],
                notes: list[str], unique) -> InterfaceGroup | None:
    kind = d.get("kind", "bus")
    name = d["name"]
    proto_name = d.get("protocol")
    proto = PROTOCOLS.get(proto_name) if proto_name else None
    ports: dict[str, str] = {}
    if d.get("ports"):
        ports = dict(d["ports"])
    elif d.get("prefix") is not None and proto is not None:
        for pn in pname:
            if pn in claimed:
                continue
            m = _lower_matches(pn, proto)
            if m and m[0] == d["prefix"]:
                ports[m[1]] = pn
    else:
        notes.append(f"{source} interface '{name}' of {d['definition']}: needs `ports` or `prefix`+`protocol`")
        return None
    bad = [p for p in ports.values() if p not in pname]
    if bad:
        notes.append(f"{source} interface '{name}' of {d['definition']}: unknown port(s) {', '.join(bad)}")
        return None
    taken = [p for p in ports.values() if p in claimed]
    if taken:
        notes.append(f"{source} interface '{name}' of {d['definition']}: port(s) {', '.join(taken)} "
                     f"already belong to a higher-priority interface")
        return None
    members = []
    for member, port in ports.items():
        req = bool(proto and member in proto.required)
        mm = _member(ctx, inst.path, member, port, req)
        if mm:
            members.append(mm)
        claimed.add(port)
    directions = {m.name: m.direction.value for m in members if m.direction}
    role = d.get("role") or (role_for(proto, directions) if proto else None)
    protocol = proto_name or {"clock": "clock", "reset": "reset", "interrupt": "interrupt",
                              "dft": "DFT"}.get(kind, "custom")
    return _make(ctx, inst, unique(name), kind, protocol, role, source, members,
                 prefix=d.get("prefix"), polarity=d.get("polarity"), proto=proto)


def _infer_template(
    ports: list, initial_claimed: frozenset[str]
) -> tuple[
    list[tuple[str, str, str, Protocol, tuple[tuple[str, str, bool], ...]]],
    list[tuple[str, str, str, str, str | None]],
]:
    claimed = set(initial_claimed)
    free = [p for p in ports if p.name not in claimed and p.direction != PortDirection.INTERFACE]

    # bus protocols
    bus_specs: list[tuple[str, str, str, Protocol, tuple[tuple[str, str, bool], ...]]] = []
    for key in ("AXI4", "AHB", "APB", "CHI"):
        proto = PROTOCOLS[key]
        by_prefix: dict[str, dict[str, str]] = defaultdict(dict)
        for p in free:
            if p.name in claimed:
                continue
            m = _lower_matches(p.name, proto)
            if m:
                by_prefix[m[0]].setdefault(m[1], p.name)
        for prefix, found in sorted(by_prefix.items()):
            req_found = [r for r in proto.required if r in found]
            if (len(req_found) < 4 or
                    len(req_found) / max(1, len(proto.required)) < proto.min_required_fraction):
                continue
            pr = classify_axi(set(found)) if key == "AXI4" else key
            actual = PROTOCOLS[pr]
            req_set = set(actual.required)
            member_specs = tuple((member, port, member in req_set) for member, port in found.items())
            for _, port, _ in member_specs:
                claimed.add(port)
            name = prefix.rstrip("_") or pr.lower().replace("-", "_")
            bus_specs.append((name, pr, prefix, actual, member_specs))

    # single-signal groups (endpoint existence and width == 1 checked per instance)
    single_specs: list[tuple[str, str, str, str, str | None]] = []
    for p in free:
        if p.name in claimed:
            continue
        d = p.direction.value
        kind = None
        if _DFT.search(p.name):
            kind, proto_name, role, pol = "dft", "DFT", ("sink" if d == "input" else "source"), None
        elif _CLK.search(p.name):
            kind, proto_name, role, pol = "clock", "clock", ("sink" if d == "input" else "source"), None
        elif _RST.search(p.name):
            kind, proto_name, role = "reset", "reset", ("sink" if d == "input" else "source")
            pol = "active_low" if _LOW.search(p.name) else "active_high"
        elif _IRQ.search(p.name):
            kind, proto_name, role, pol = "interrupt", "interrupt", ("sink" if d == "input" else "source"), None
        if kind:
            single_specs.append((p.name, kind, proto_name, role, pol))

    return bus_specs, single_specs


def _infer(ctx: _Ctx, inst, ports: list, claimed: set[str], unique,
           infer_cache: dict[tuple[str, frozenset[str]], tuple[list, list]] | None = None
           ) -> list[InterfaceGroup]:
    cache_key = (inst.definition_id, frozenset(claimed))
    if infer_cache is not None:
        cached = infer_cache.get(cache_key)
        if cached is None:
            cached = _infer_template(ports, cache_key[1])
            infer_cache[cache_key] = cached
        bus_specs, single_specs = cached
    else:
        bus_specs, single_specs = _infer_template(ports, cache_key[1])

    out: list[InterfaceGroup] = []
    for name, pr, prefix, actual, member_specs in bus_specs:
        members = []
        for member, port, req in member_specs:
            mm = _member(ctx, inst.path, member, port, req)
            if mm:
                members.append(mm)
            claimed.add(port)
        directions = {m.name: m.direction.value for m in members if m.direction}
        out.append(_make(ctx, inst, unique(name), "bus", pr, role_for(actual, directions),
                         "INFERRED", members, prefix=prefix, proto=actual))

    for pname, kind, proto_name, role, pol in single_specs:
        ep = ctx.ep.get(f"{inst.path}.{pname}")
        if ep is None or ep.width != 1:
            continue
        mem = InterfaceMember(name=pname, endpoint_id=ep.id, port_name=pname, direction=ep.direction)
        out.append(_make(ctx, inst, unique(pname), kind, proto_name, role, "INFERRED", [mem], polarity=pol))
        claimed.add(pname)
    return out
