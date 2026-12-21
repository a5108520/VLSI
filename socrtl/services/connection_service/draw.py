"""Turn "the user drew a wire from pin A to pin B" into SEMANTIC operations (never RTL).

Both pins live in ONE scope P (the module being viewed): either P's own ports (the boundary) or ports
of P's child instances. Roles are decided by direction: a child OUTPUT and a boundary INPUT drive; a
child INPUT and a boundary OUTPUT load. The answer is a list of operations for ``POST /api/edit/plan``
(so the usual preconditions, validation and review apply) plus a plain-language summary:

  child output  -> child input      reuse the net the output already drives, else create one
                                    (add_signal + connect the output + connect the input)
  boundary in   -> child input      connect the input to the boundary port
  child output  -> boundary output  connect the output to the boundary port
  anything      -> "new pin"        add_port (on the child's module / on P's module) and connect it

A load that is already connected becomes a ``reconnect`` (its old binding is named in the warnings).
Nothing here edits anything; widths that differ are reported (``needs_bits``) instead of guessed.
"""

from __future__ import annotations

import re
from typing import Any

from socrtl.model.schema import DesignModel, Endpoint, EndpointKind, Instance, PortDirection

NEW_PIN = "__new__"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_SIMPLE_NAME = re.compile(r"^\s*([A-Za-z_][\w$]*)\s*$")


def _taken(model: DesignModel, inst: Instance) -> set[str]:
    d = inst.definition_id
    names = {p.name for p in model.ports if p.definition_id == d}
    names |= {s.name.split(".")[0].split("[")[0] for s in model.signals if s.definition_id == d}
    names |= {p.name for p in model.parameters if p.definition_id == d}
    names |= {i.path.rsplit(".", 1)[-1].split("[")[0] for i in model.instances if i.parent_id == inst.id}
    return names


def _fresh(base: str, taken: set[str]) -> str:
    name, k = base, 1
    while name in taken:
        k += 1
        name = f"{base}_{k}"
    return name


def propose_draw(model: DesignModel, from_pin: str, to_pin: str, net_name: str | None = None,
                 bits: str | None = None, new_pin: dict[str, Any] | None = None,
                 scope: str | None = None) -> dict[str, Any]:
    eps = {e.path: e for e in model.endpoints}
    insts = {i.id: i for i in model.instances}
    by_path = {i.path: i for i in model.instances}
    defs = {d.id: d for d in model.definitions}
    exprs = {x.id: x.text for x in model.expressions}
    conns = {c.id: c for c in model.port_connections}

    def pin(path: str) -> tuple[Instance, Endpoint | None]:
        """(owning instance, endpoint) - endpoint None for the `new pin` placeholder."""
        if path.endswith("." + NEW_PIN):
            inst = by_path.get(path[: -len(NEW_PIN) - 1])
            if inst is None:
                raise ValueError(f"unknown instance for the new pin: {path}")
            return inst, None
        e = eps.get(path)
        if e is None or e.kind != EndpointKind.PORT:
            raise ValueError(f"'{path}' is not a port pin")
        return insts[e.instance_id], e

    ia, ea = pin(from_pin)
    ib, eb = pin(to_pin)
    if ea is None and eb is None:
        raise ValueError("a new pin can only be connected to an existing pin")
    ops: list[dict[str, Any]] = []
    summary: list[str] = []
    warnings: list[str] = []

    # ---- the scope both pins are drawn in (the module being viewed; inferred when not given)
    def infer_scope() -> Instance | None:
        if ia.id == ib.id:  # two pins of one instance: its boundary (top-level) or two child pins (then wrong)
            return ia if ia.parent_id is None else insts[ia.parent_id]
        if ia.parent_id is not None and ia.parent_id == ib.parent_id:
            return insts[ia.parent_id]
        if ib.parent_id == ia.id:
            return ia
        if ia.parent_id == ib.id:
            return ib
        return None

    if scope is not None:
        P = by_path.get(scope)
        if P is None:
            raise ValueError(f"unknown scope '{scope}'")
    else:
        P = infer_scope()
    if P is None or any(i.id != P.id and i.parent_id != P.id for i in (ia, ib)):
        raise ValueError(f"{from_pin} and {to_pin} are not in the same scope: to reach across the hierarchy use "
                         "`connect` with PROMOTE_THROUGH_PORTS (select the load port and press Connect)")
    pdef = defs[P.definition_id]

    def pin_role(inst: Instance, e: Endpoint) -> str:
        """driver | load for a pin drawn in scope P."""
        boundary = inst.id == P.id
        d = e.direction
        if d == PortDirection.INPUT:
            return "driver" if boundary else "load"
        if d == PortDirection.OUTPUT:
            return "load" if boundary else "driver"
        raise ValueError(f"{e.path} is {d.value if d else 'untyped'}: only input/output pins can be drawn")

    opposite = {"driver": "load", "load": "driver"}
    if ea is not None and eb is not None:
        ra, rb = pin_role(ia, ea), pin_role(ib, eb)
    elif ea is None:
        assert eb is not None
        rb = pin_role(ib, eb)
        ra = opposite[rb]
    else:
        ra = pin_role(ia, ea)
        rb = opposite[ra]
    if ra == rb:
        raise ValueError(f"both pins are {ra}s ({'outputs' if ra == 'driver' else 'inputs'}): "
                         "draw from an output to an input")
    (Di, De, dpath), (Li, Le, lpath) = ((ia, ea, from_pin), (ib, eb, to_pin)) if ra == "driver" else \
        ((ib, eb, to_pin), (ia, ea, from_pin))
    if Di.id == P.id and Li.id == P.id:
        raise ValueError("a pass-through from a boundary input to a boundary output needs an `assign`: not supported")
    if Di.id == Li.id and Di.id != P.id:
        raise ValueError("a pin cannot be wired to a pin of the same instance")

    np = new_pin or {}

    # ---- a new pin on the driver / load side: declare it first (the plan creates it atomically)
    def new_pin_op(inst: Instance, direction: str, width: int | None) -> str:
        nm = np.get("name") or f"{'out' if direction == 'output' else 'in'}_{(width or 1)}"
        if not _IDENT.match(nm):
            raise ValueError(f"'{nm}' is not a valid pin name")
        if nm in _taken(model, inst):
            raise ValueError(f"'{nm}' already exists in {defs[inst.definition_id].name}")
        w = int(np.get("width") or width or 1)
        ops.append({"operation": "add_port", "module": defs[inst.definition_id].name, "name": nm,
                    "direction": direction, "width": w})
        summary.append(f"add {direction} port '{nm}'{f' [{w - 1}:0]' if w > 1 else ''} to module "
                       f"{defs[inst.definition_id].name}")
        if len([i for i in model.instances if i.definition_id == inst.definition_id]) > 1:
            warnings.append(f"module {defs[inst.definition_id].name} has several instances: they all get the new "
                            f"port, unconnected")
        return nm

    dw = De.width if De else None
    lw = Le.width if Le else None
    width = dw or lw
    if De is None:  # new pin as the driver
        nm = new_pin_op(Di, "input" if Di.id == P.id else "output", lw)
        dpath = f"{Di.path}.{nm}"
        dw = int(np.get("width") or lw or 1)
    if Le is None:  # new pin as the load
        nm = new_pin_op(Li, "output" if Li.id == P.id else "input", dw)
        lpath = f"{Li.path}.{nm}"
        lw = int(np.get("width") or dw or 1)
    width = dw or lw

    needs_bits = False
    bits_side = "source"
    if dw is not None and lw is not None and dw != lw:
        if dw < lw:
            if Li.id != P.id:
                raise ValueError(f"the source is {dw} bit(s) but the destination is {lw}: a narrower source can only drive "
                                 "part of a boundary output port (draw to the output port of this module)")
            bits_side = "destination"   # a child output drives some bits of a wider boundary output port
            if not bits:
                needs_bits = True
                warnings.append(f"widths differ: {dpath.rsplit('.', 1)[-1]} is {dw} bit(s), "
                                f"{lpath.rsplit('.', 1)[-1]} is {lw}: choose which bits of the destination it drives "
                                "(the other bits stay as they are)")
        elif not bits:
            needs_bits = True
            warnings.append(f"widths differ: {dpath.rsplit('.', 1)[-1]} is {dw} bit(s), "
                            f"{lpath.rsplit('.', 1)[-1]} is {lw}: choose which bits of the source to use")

    def current(inst: Instance, e: Endpoint | None) -> str | None:
        if e is None or inst.id == P.id:
            return None
        c = conns.get(f"{inst.id}/conn:{e.name}")
        return exprs.get(c.expression_id) if c and c.expression_id else None

    old_load = current(Li, Le)
    old_drv = current(Di, De)
    load_op = "reconnect" if old_load else "connect"
    if old_load:
        warnings.append(f"{lpath} is bound to '{old_load}' today: that binding is replaced")

    def connect(source: str, dest: str, op: str = "connect", use_bits: str | None = None) -> None:
        d: dict[str, Any] = {"operation": op, "source": source, "destination": dest}
        if use_bits:
            d["bits"] = use_bits
        if op == "connect":
            d["strategy"] = "SAME_SCOPE"
        ops.append(d)

    # ---- the wire
    if Di.id == P.id:  # boundary input drives a child input
        src_name = De.name if De else dpath.rsplit(".", 1)[-1]
        connect(src_name, lpath, load_op, bits)
        summary.append(f"connect {lpath} to {P.path.rsplit('.', 1)[-1]}'s port {src_name}"
                       + (f"[{bits}]" if bits else ""))
    elif Li.id == P.id:  # a child output drives a boundary output port
        port_name = Le.name if Le else lpath.rsplit(".", 1)[-1]
        connect(port_name, dpath, "reconnect" if old_drv else "connect", bits if bits_side == "destination" else None)
        if old_drv:
            warnings.append(f"{dpath} is bound to '{old_drv}' today: that binding is replaced")
        summary.append(f"drive {P.path.rsplit('.', 1)[-1]}'s port {port_name}"
                       + (f"[{bits}]" if bits and bits_side == "destination" else "") + f" from {dpath}")
        if bits and bits_side == "source":
            warnings.append("bit selection applies to inputs; the output port is driven in full")
    else:  # child output -> child input
        simple = _SIMPLE_NAME.match(old_drv) if old_drv else None
        net_ep = eps.get(f"{P.path}.{simple.group(1)}") if simple else None
        if net_ep is not None and net_ep.kind in (EndpointKind.NET, EndpointKind.VARIABLE, EndpointKind.PORT):
            net = net_ep.name
            summary.append(f"reuse net '{net}', which {dpath} already drives")
        elif old_drv:
            raise ValueError(f"{dpath} is bound to '{old_drv}', which is not a plain net: connect through a net "
                             "(disconnect it first, or draw from a net)")
        else:
            net = net_name or _fresh(f"{Di.path.rsplit('.', 1)[-1]}_{dpath.rsplit('.', 1)[-1]}", _taken(model, P))
            if not _IDENT.match(net):
                raise ValueError(f"'{net}' is not a valid net name")
            if net in _taken(model, P):
                raise ValueError(f"'{net}' already exists in {pdef.name}")
            ops.append({"operation": "add_signal", "module": pdef.name, "name": net, "width": int(dw or 1)})
            connect(net, dpath)
            summary.append(f"create net '{net}' [{(dw or 1) - 1}:0] in {pdef.name}, driven by {dpath}"
                           if (dw or 1) > 1 else f"create net '{net}' in {pdef.name}, driven by {dpath}")
        connect(net, lpath, load_op, bits)
        summary.append(f"connect {lpath} to '{net}'" + (f"[{bits}]" if bits else ""))

    return {"operations": ops, "summary": summary, "warnings": warnings, "needs_bits": needs_bits,
            "driver": dpath, "load": lpath, "driver_width": dw, "load_width": lw, "scope": P.path,
            "bits_side": bits_side, "reconnects": bool(old_load)}
