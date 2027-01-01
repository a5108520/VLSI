"""Bus interfaces found in the blocks' pins (RTL, typed or IO Studio) and their wiring; and the outer blocks around a spec.

A found bus merges single wires into one interface connection only when every shared signal is wired exactly that way."""

from __future__ import annotations

import re
from typing import Any

from socrtl.services import spec_interfaces as SI
from socrtl.services.spec_drawing import drawing

_SIDES = {"input": "drives this block", "output": "driven by this block"}


def _match(pins: dict[str, tuple[str, int]]) -> list[dict[str, Any]]:
    """Interfaces in {pin: (direction, width)}: a common prefix whose signals and directions fit one protocol."""
    found: list[dict[str, Any]] = []
    prefixes = {m[1] for p in pins if (m := re.fullmatch(r"(.*?_)[a-z]+", p, re.I))}
    taken = {p.rstrip("_") for p in prefixes}
    claimed: set[str] = set()
    queue = ["", *sorted(prefixes)]   # "": bare names (paddr, awaddr), possibly several buses
    while queue:
        prefix = queue.pop(0)
        rest = {p[len(prefix):].lower(): p for p in pins if p.startswith(prefix) and p not in claimed}
        best: tuple[float, str, str, dict[str, list[Any]]] | None = None
        for protocol, sigs in SI.PROTOCOLS.items():
            for role in SI.ROLES:
                members = {n: [rest[n], pins[rest[n]][1]] for n, _w, flow in sigs if n in rest
                           and pins[rest[n]][0] == ("output" if (flow == "m2s") == (role == "master") else "input")}
                valid = [n for n in members if n.endswith(("valid", "psel", "htrans"))]
                if len(members) < 4 or not valid:
                    continue
                score = len(members) - 0.01 * len(sigs)   # most signals, then the smallest protocol that has them
                if best is None or score > best[0]:
                    best = (score, protocol, role, members)
        if best:
            _score, protocol, role, members = best
            name = prefix.rstrip("_")
            if not prefix:
                name = protocol.lower().replace("-", "_")
                while name in taken:
                    name += "_bare"
            taken.add(name)
            row: dict[str, Any] = {"name": name, "protocol": protocol, "role": role, "members": members}
            for key, names in (("addr", ("awaddr", "paddr", "haddr")), ("data", ("wdata", "tdata", "pwdata", "hwdata")), ("id", ("awid", "tid"))):
                width = next((members[n][1] for n in names if n in members), None)
                if width:
                    row[key] = width
            found.append(row)
            if not prefix:   # look again in the bare names that are left
                claimed |= {pin for pin, _w in members.values()}
                queue.insert(0, "")
    return found


def _pins(block: dict[str, Any]) -> dict[str, tuple[str, int]]:
    out = {}
    for p in block.get("pins") or []:
        width = str(p.get("width") or 1)
        out[str(p.get("name"))] = (str(p.get("direction")), int(width) if width.isdigit() else 1)
    return out


def find_interfaces(data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """``interfaces``: block interfaces not listed yet; ``connections``: bus connections that can replace single wires."""
    blocks = {str(b.get("name")): b for b in data.get("blocks") or []}
    buses: dict[str, dict[str, Any]] = {}
    new = []
    for name, block in blocks.items():
        have = {str(r.get("name")) for r in block.get("bus") or []} | {
            str(r.get("name")) for r in data.get("interfaces") or [] if r.get("block") == name}
        used = {pin for r in block.get("bus") or [] for pin, _w in (r.get("members") or {}).values()}
        for row in block.get("bus") or []:
            if "members" in row:
                buses[f"{name}.{row['name']}"] = row
        for row in _match({p: v for p, v in _pins(block).items() if p not in used}):
            if row["name"] not in have:
                new.append({"block": name, "row": row})
                buses[f"{name}.{row['name']}"] = row
    wires = {(str(c.get("from")), str(c.get("to"))) for c in data.get("connections") or []}
    merged = []
    for a, x in buses.items():
        for b, y in buses.items():
            if x["role"] != "master" or y["role"] != "slave" or x["protocol"] != y["protocol"]:
                continue
            flows = {n: f for n, _w, f in SI.PROTOCOLS[x["protocol"]]}
            pairs = []
            for member in x["members"].keys() & y["members"].keys():
                left = f"{a.split('.')[0]}.{x['members'][member][0]}"
                right = f"{b.split('.')[0]}.{y['members'][member][0]}"
                same = x["members"][member][1] == y["members"][member][1]
                pairs.append(((left, right) if flows[member] == "m2s" else (right, left)) if same else ("", ""))
            if pairs and all(p in wires for p in pairs):
                merged.append({"from": a, "to": b, "protocol": x["protocol"], "replaces": [list(p) for p in sorted(pairs)]})
    return {"interfaces": new, "connections": merged}


def context_diagram(data: dict[str, Any]) -> str:
    """The described block among the outer blocks; '' when none are listed."""
    outer = [str(o.get("name")) for o in data.get("outer") or [] if o.get("name")]
    if not outer:
        return ""
    quote = lambda s: str(s).replace('"', "'").replace("\n", " ")   # noqa: E731
    ids = {name: f"o{n}" for n, name in enumerate(outer)}
    lines = [f'shape top box blue "{quote(data.get("module"))}"']
    lines += [f'shape {ids[n]} rounded gray "{quote(n)}"' for n in outer]
    wires: dict[tuple[str, str], list[str]] = {}
    for link in data.get("outer_links") or []:
        other = ids.get(str(link.get("outer")))
        if not other:
            continue
        text = " ".join(x for x in (str(link.get("port") or ""), str(link.get("label") or "")) if x)
        way = str(link.get("direction") or "in")
        ends = [(other, "top")] if way == "in" else [("top", other)] if way == "out" else [(other, "top"), ("top", other)]
        for end in ends:
            wires.setdefault(end, []).append(text)
    for (a, b), texts in wires.items():
        label = ", ".join(t for t in texts[:3] if t) + (f" +{len(texts) - 3}" if len(texts) > 3 else "")
        lines.append(f'wire {a} {b} arrow "{quote(label)}"')
    return "<h3>System context</h3>" + drawing("\n".join(lines))