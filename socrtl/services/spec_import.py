"""Import from design: the ports, sub-blocks and pin-to-pin wiring of one instance as an editable draft spec.

Only what a draft can say is copied. Glue logic and constants are reported, never guessed; bit slices are not recorded.
"""

from __future__ import annotations

from typing import Any

from socrtl.services.query_service.schematic import scope_graph
from socrtl.services.spec_draft import draft_data
from socrtl.services.spec_interfaces import rtl_buses
from socrtl.services.spec_service import _facts, load_template, new_spec, rtl_params


def import_spec(model: Any, root: Any, ip: str, instance: str | None = None) -> tuple[Any, list[str]]:
    """Create the draft ``spec/<ip>/`` from ``instance`` (default: the top). An existing spec is refused."""
    data, notes = import_draft(model, ip, instance or model.project.top, load_template(root)[0])
    return new_spec(None, root, ip, draft=data), notes


def import_draft(model: Any, ip: str, instance: str, version: int) -> tuple[dict[str, Any], list[str]]:
    """(draft data of ``instance``, notes about what was not copied)."""
    module, subs, ports = _facts(model, instance)
    data = draft_data(ip, [], version)
    data["imported_from"] = f"{instance} ({module})"
    data["ports"] = ports
    names: dict[str, str] = {}              # instance path -> block name (no dots: block.pin must stay readable)
    widths = {p["name"]: int(p["width"]) for p in ports}
    for sub in subs:
        name = sub["name"].replace(".", "_")
        while name in names.values() or name in {p["name"] for p in ports}:
            name += "_b"
        names[sub["rtl"]] = name
        pins = [{k: p[k] for k in ("name", "direction", "width")} for p in _facts(model, sub["rtl"])[2]]
        widths.update({f"{name}.{p['name']}": int(p["width"]) for p in pins})
        data["blocks"].append({"name": name, "module": sub["module"], "copies": 1, "state": "real", "review": "ok",
                               "source": "rtl", "pins": pins, "bus": rtl_buses(model, sub["module"], sub["rtl"]),
                               "params": rtl_params(model, sub["module"])})

    def end(path: str) -> str | None:
        owner, _, pin = path.rpartition(".")
        if owner == instance:
            return pin if pin in widths else None
        return f"{names[owner]}.{pin}" if owner in names else None

    def short(path: str) -> str:
        return path[len(instance) + 1:] if path.startswith(instance + ".") else path

    found: dict[tuple[str, str], int] = {}
    logic: set[str] = set()
    tied: set[str] = set()
    graph = scope_graph(model, instance, (), 1_000_000, False, False)
    for edge in graph.edges:
        for s in edge.signals:
            a, b = end(s.driver), end(s.load)
            if a and b:
                found[(a, b)] = min(widths[a], widths[b])
            elif s.driver.startswith("const:") and b:
                tied.add(f"{short(s.load)} = {s.name}")
            else:
                logic.update(short(x) for x, e in ((s.driver, a), (s.load, b)) if e)
    data["connections"] = [{"from": a, "to": b, "signals": n} for (a, b), n in sorted(found.items())]
    notes = [f"Imported {len(data['ports'])} ports, {len(data['blocks'])} blocks and {len(data['connections'])} "
             f"connections from {instance}. Bit slices are not recorded."]
    if logic:
        notes.append(f"Through glue logic, not copied: {', '.join(sorted(logic))}")
    if tied:
        notes.append(f"Tied to a constant, not copied: {', '.join(sorted(tied))}")
    return data, notes