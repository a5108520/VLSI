"""A spec for a design that has no RTL yet: blocks, ports and connections are typed into spec.yaml as ``planned``."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import yaml

from socrtl.services import spec_diagram

HEADER = """\
# Draft specification (no RTL yet). Fill in the three lists, then export.
#   ports:       - {name: req_i, direction: input, width: "2", description: Channel requests, state: planned}
#   blocks:      - {name: arbiter, module: dma_arb, copies: 1, state: planned}
#   connections: - {from: req_i, to: arbiter, signals: 2}
#                  from / to: a port name (of this block) or a block name; signals: the bus width or number of signals
"""


def draft_data(ip: str, blocks: list[str], version: int) -> dict[str, Any]:
    return {"module": ip, "instance": None, "draft": True, "level": "ip", "template_version": version, "status": "draft",
            "ports": [], "blocks": [{"name": b, "module": b, "copies": 1, "state": "planned", "review": "ok"} for b in blocks],
            "connections": [], "history": []}


def dump(data: dict[str, Any]) -> str:
    return HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def draft_problems(data: dict[str, Any]) -> list[str]:
    """What is inconsistent in the typed lists."""
    ports = {str(p.get("name")) for p in data.get("ports") or []}
    blocks = {str(b.get("name")) for b in data.get("blocks") or []}
    out = [f"port and block share the name {n}" for n in sorted(ports & blocks)]
    used: set[str] = set()
    for c in data.get("connections") or []:
        for end in (str(c.get("from")), str(c.get("to"))):
            used.add(end)
            if end not in ports | blocks:
                out.append(f"connection {c.get('from')} -> {c.get('to')}: no port or block named {end}")
    out += [f"block {n}: not connected" for n in sorted(blocks - used)]
    out += [f"port {n}: not connected" for n in sorted(ports - used)]
    return out


def draft_diagram(data: dict[str, Any]) -> str:
    """The same drawing as for a compiled design, from the typed blocks and connections."""
    blocks = data.get("blocks") or []
    ports = {str(p.get("name")) for p in data.get("ports") or []}
    nodes = [NS(id=str(b.get("name")), kind="instance", label=str(b.get("name")), group_label=None,
                definition=str(b.get("module") or ""), group_size=int(b.get("copies") or 1)) for b in blocks]
    nodes.append(NS(id="<boundary>", kind="boundary", label="", group_label=None, definition=None, group_size=1))
    edges = []
    for c in data.get("connections") or []:
        a, b = (("<boundary>" if str(x) in ports else str(x)) for x in (c.get("from"), c.get("to")))
        found = re.match(r"\d+", str(c.get("signals") or 1))
        name = str(c.get("from") if a == "<boundary>" else c.get("to") if b == "<boundary>" else "")
        edges.append(NS(source=a, target=b, kind="wire", signal_count=int(found.group()) if found else 1,
                        signals=(NS(name=name),) if name else ()))
    return spec_diagram.draw(NS(nodes=nodes, edges=edges), str(data.get("module")))


def is_draft(root: Path, ip: str) -> bool:
    """True for a spec that does not point at an RTL instance yet (it needs no database)."""
    try:
        data = yaml.safe_load((root / "spec" / ip / "spec.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError):
        return False
    return bool(isinstance(data, dict) and data.get("draft") and not data.get("instance"))