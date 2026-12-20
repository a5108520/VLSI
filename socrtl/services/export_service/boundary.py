"""External boundary of a selected set of sibling instances, and the generated wrapper around them.

The boundary is DERIVED from the semantic connectivity cut, never invented:

  INTERNAL   a net only the selected instances use           -> a wire inside the wrapper
  INBOUND    a net that comes from outside / is a parent input -> an input port of the wrapper
  OUTBOUND   a net a selected output drives that others use    -> an output port of the wrapper

External inputs are never tied automatically: the engineer decides per net (EXPOSE_AS_PORT is the default,
EXPLICIT_TIE needs a constant, EXCLUDE leaves the pins open). A binding that is an expression (`{a, b}`, `a & b`,
`{4{en}}`) is kept VERBATIM inside the wrapper: every signal of the parent it names becomes a boundary net of its own (a port
with the same name, or an internal wire), so the text stays valid. Such expressions cannot be renamed or tied per net (blocker).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from socrtl.model.schema import DesignModel, EndpointKind, Instance, PortDirection
from socrtl.services.query_service.portgroups import port_group

from .models import BoundaryAction, BoundaryItem, GeneratedSource

_NAME = re.compile(r"^\s*([A-Za-z_][\w$]*)\s*(\[[^\]]*\])?\s*$")
_CONST = re.compile(r"^\s*(\d+)?'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+\s*$|^\s*'[01xXzZ]\s*$|^\s*\d+\s*$")


@dataclass
class Boundary:
    items: list[BoundaryItem]
    blockers: list[str]
    warnings: list[str]
    instances: list[Instance]
    parent: Instance | None


def _kind(name: str, direction: str) -> str:
    g = port_group(name, direction)
    return {"Clock/Reset": "reset" if re.search(r"rst|reset", name.lower()) else "clock", "DFT": "dft",
            "Interrupts": "interrupt", "Interfaces": "interface"}.get(g, "signal")


def extract_boundary(model: DesignModel, roots: list[Instance],
                     actions: dict[str, dict[str, str]] | None = None) -> Boundary:
    actions = actions or {}
    blockers: list[str] = []
    warnings: list[str] = []
    insts = {i.id: i for i in model.instances}
    parents = {i.parent_id for i in roots}
    if len(parents) != 1 or None in parents:
        blockers.append("the selected instances must all be children of the same module to be wrapped "
                        f"(found parents: {sorted(str(insts[p].path) if p else 'none' for p in parents)})")
        return Boundary([], blockers, warnings, roots, None)
    P = insts[next(iter(parents))]  # type: ignore[arg-type]
    ep_by_path = {e.path: e for e in model.endpoints}
    expr = {x.id: x.text for x in model.expressions}
    conns = {c.id: c for c in model.port_connections}
    sel_ids = {r.id for r in roots}

    # every other instance of the parent: which nets (by name) do their bindings mention?
    other_users: dict[str, list[str]] = {}
    for i in model.instances:
        if i.parent_id == P.id and i.id not in sel_ids:
            for c in model.port_connections:
                if c.instance_id == i.id and c.expression_id:
                    for name in re.findall(r"[A-Za-z_][\w$]*", expr[c.expression_id]):
                        other_users.setdefault(name, []).append(f"{i.path}.{c.port_name}")
    # logic inside the parent (assignments / procedures) that touches a net
    logic_users: dict[str, list[str]] = {}
    for e in model.edges:
        if e.binding_id and not ("/conn:" in e.binding_id) and e.binding_id.split("/")[0] == P.id:
            for end in (e.source_id, e.target_id):
                ep = next((x for x in model.endpoints if x.id == end), None)
                if ep is not None and ep.instance_id == P.id and ep.kind != EndpointKind.CONSTANT:
                    logic_users.setdefault(ep.name, []).append(f"logic in {P.path}")

    nets: dict[str, dict] = {}
    pin_bind: dict[str, str] = {}
    expr_bound: set[str] = set()  # nets named inside an expression binding: kept verbatim, so never renamed / tied
    for r in roots:
        for ep in sorted((e for e in model.endpoints if e.instance_id == r.id and e.kind == EndpointKind.PORT), key=lambda e: e.path):
            c = conns.get(f"{r.id}/conn:{ep.name}")
            text = expr.get(c.expression_id) if c and c.expression_id else None
            if text is None:
                continue
            if ep.direction in (PortDirection.INTERFACE,):
                blockers.append(f"{ep.path} is an interface port: interface boundaries are NOT IMPLEMENTED")
                continue
            if _CONST.match(text):
                continue  # a constant tie is part of the original instantiation: it stays
            m = _NAME.match(text)
            if m:
                names = [m.group(1)]
            else:
                # an expression: the parent's signals it names (the compiler resolved them: each must be an endpoint of P)
                names = list(dict.fromkeys(n for n in re.findall(r"[A-Za-z_][\w$]*", text) if f"{P.path}.{n}" in ep_by_path))
                if not names:
                    blockers.append(f"{ep.path} is bound to '{text}', which names no signal of {P.path}")
                    continue
                expr_bound.update(names)
            for name in names:
                net = ep_by_path.get(f"{P.path}.{name}")
                if net is None:
                    blockers.append(f"{ep.path} is bound to '{name}', which is not a signal of {P.path}")
                    continue
                d = nets.setdefault(name, {"pins": [], "dirs": set(), "width": net.width or 1, "is_port": net.kind == EndpointKind.PORT,
                                           "port_dir": net.direction})
                d["pins"].append(ep.path)
                d["dirs"].add(ep.direction.value if ep.direction else "inout")
            pin_bind[ep.path] = text

    items: list[BoundaryItem] = []
    for name in sorted(nets):
        d = nets[name]
        users = sorted({*other_users.get(name, []), *logic_users.get(name, [])})
        outs = "output" in d["dirs"]
        if "inout" in d["dirs"]:
            direction = "BIDIRECTIONAL"
        elif d["is_port"]:
            direction = "INBOUND" if d["port_dir"] == PortDirection.INPUT else "OUTBOUND"
            users = sorted({*users, f"port {name} of {P.path}"})
        elif not users:
            direction = "INTERNAL" if outs else "INBOUND"
            if not outs:
                warnings.append(f"net '{name}' feeds the selected inputs but nothing drives it in {P.path}: exposed as an input")
        else:
            direction = "OUTBOUND" if outs else "INBOUND"
        a = actions.get(name, {})
        if direction == "INTERNAL" and a.get("expose"):
            direction = "OUTBOUND"      # a net only the group uses, promoted to an output port of the new module
        action = BoundaryAction(a["action"]) if a.get("action") else BoundaryAction.EXPOSE_AS_PORT
        item = BoundaryItem(net=name, direction=direction, width=d["width"], pins=sorted(d["pins"]), external_users=users,
                            port_name=a.get("port") or (None if direction == "INTERNAL" else name), action=action,
                            tie_value=a.get("tie"), kind=_kind(name, "input" if direction == "INBOUND" else "output"))
        if direction == "INTERNAL" and action != BoundaryAction.EXPOSE_AS_PORT:
            blockers.append(f"net '{name}' is internal: there is nothing to {action.value.lower()}")
        if name in expr_bound and (action != BoundaryAction.EXPOSE_AS_PORT or (item.port_name not in (None, name))):
            blockers.append(f"net '{name}' is used inside an expression binding: it can only be exposed under its own name")
        if action in (BoundaryAction.KEEP_INTERFACE, BoundaryAction.BLACKBOX_BOUNDARY):
            blockers.append(f"boundary action {action.value} for '{name}' is NOT IMPLEMENTED")
        if action == BoundaryAction.EXPLICIT_TIE:
            if direction != "INBOUND":
                blockers.append(f"EXPLICIT_TIE applies to inbound nets only ('{name}' is {direction})")
            elif not item.tie_value or not _CONST.match(item.tie_value):
                blockers.append(f"EXPLICIT_TIE of '{name}' needs a constant (e.g. 1'b0), got {item.tie_value!r}")
        items.append(item)
    # two different nets must not claim one port name
    ports = [i.port_name for i in items if i.port_name and i.action == BoundaryAction.EXPOSE_AS_PORT and i.direction != "INTERNAL"]
    for dup in sorted({p for p in ports if ports.count(p) > 1}):
        blockers.append(f"two boundary nets map to the port name '{dup}'")
    return Boundary(items, blockers, warnings, roots, P)


def wrapper_name_for(roots: list[Instance]) -> str:
    return "_".join(r.name.split("[")[0] for r in sorted(roots, key=lambda r: r.path)) + "_export_top"


def build_wrapper(model: DesignModel, boundary: Boundary, name: str, rel_path: str) -> tuple[GeneratedSource | None, list[str]]:
    """The wrapper module text, or (None, blockers)."""
    if boundary.blockers or boundary.parent is None:
        return None, list(boundary.blockers)
    conns = {c.id: c for c in model.port_connections}
    expr = {x.id: x.text for x in model.expressions}
    syntax = {s.instance_id: s for s in model.instance_syntax}
    by_net = {b.net: b for b in boundary.items}
    ports: list[str] = []
    wires: list[str] = []
    ties: dict[str, str] = {}
    exclude: set[str] = set()
    for b in boundary.items:
        rng = f"[{b.width - 1}:0] " if b.width > 1 else ""
        if b.direction == "INTERNAL":
            wires.append(f"    logic {rng}{b.net};")
        elif b.action == BoundaryAction.EXPOSE_AS_PORT:
            d = "output" if b.direction == "OUTBOUND" else "input" if b.direction == "INBOUND" else "inout"
            ports.append(f"    {d} logic {rng}{b.port_name or b.net}")
        elif b.action == BoundaryAction.EXPLICIT_TIE:
            ties[b.net] = b.tie_value or ""
        elif b.action == BoundaryAction.EXCLUDE:
            exclude.add(b.net)
    body: list[str] = []
    problems: list[str] = []
    for r in sorted(boundary.instances, key=lambda r: r.path):
        sx = syntax.get(r.id)
        overridden = [p.name for p in (sx.param_items if sx else ()) if p.name]
        params = ", ".join(f".{n}({r.parameter_values[n]})" for n in overridden if n in r.parameter_values)
        head = f"{r.definition_name}{' #(' + params + ')' if params else ''} {r.name.split('[')[0]}"
        pins = []
        for ep in sorted((e for e in model.endpoints if e.instance_id == r.id and e.kind == EndpointKind.PORT), key=lambda e: e.path):
            c = conns.get(f"{r.id}/conn:{ep.name}")
            text = expr.get(c.expression_id) if c and c.expression_id else None
            if text is None:
                pins.append(f"        .{ep.name}()")
                continue
            m = _NAME.match(text)
            net = m.group(1) if m and not _CONST.match(text) else None
            if net in exclude:
                text = ""
            elif net in ties:
                if m and m.group(2):
                    problems.append(f"{ep.path}: EXPLICIT_TIE of a bit-select ('{text}') is not supported")
                text = ties[net]
            elif net and net in by_net and by_net[net].port_name not in (None, net) and by_net[net].direction != "INTERNAL":
                text = text.replace(net, by_net[net].port_name, 1)  # renamed port
            pins.append(f"        .{ep.name}({text})")
        body.append(f"    {head} (\n" + ",\n".join(pins) + "\n    );")
    if problems:
        return None, problems
    lines = [f"// Generated by SoC Builder: wrapper around {', '.join(r.path for r in sorted(boundary.instances, key=lambda r: r.path))}",
             "// The boundary was derived from the connectivity cut and reviewed; nothing was tied automatically."]
    head = f"module {name}" + (" (\n" + ",\n".join(ports) + "\n);" if ports else ";")
    text = "\n".join([*lines, head, *wires, "", *body, "endmodule", ""])
    h = hashlib.sha256(text.encode()).hexdigest()
    return GeneratedSource(generated_id=f"gen:{name}", kind="SUBSYSTEM_WRAPPER", module=name, rel_path=rel_path,
                           content=text, content_hash=h, semantic_object_ids=[r.id for r in boundary.instances]), []


def summarize(items: list[BoundaryItem]) -> dict[str, int]:
    out: dict[str, int] = {}
    for b in items:
        if b.direction != "INTERNAL":
            key = f"{b.kind}_{'in' if b.direction == 'INBOUND' else 'out'}"
            out[key] = out.get(key, 0) + 1
    return out
