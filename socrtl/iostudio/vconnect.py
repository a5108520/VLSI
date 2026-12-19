"""Virtual Design Studio: smart connectivity for the catalog IPs / clones of a draft.

Works in DECISIONS, not ports: one decision wires many ports. Nothing is applied by ``propose``; ``accept`` writes the chosen
decisions into the draft (``connect: now`` + ``connections``) and the wrapper generator does the rest.

  domain  a clock / reset / DFT / IRQ input of several members: ONE net for all of them, which becomes an input port of the new
          top (broadcast; the generator routes it through every level)
  pair    one output and input(s) of OTHER members with the same normalized name and width (m_/s_ and _i/_o stripped)
  port    an input nobody drives: proposed as an input port of the new top, named <member>_<port>   (needs review)
  ambiguous  several candidate drivers: listed, never accepted automatically

Width mismatches are never matched; unmatched outputs stay open (counted).
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from typing import Any

from socrtl.iostudio import vsystem as V
from socrtl.iostudio import vwrap as W
from socrtl.services.query_service.portgroups import port_group

_LEAD = re.compile(r"^(m|s|mst|slv|master|slave)_", re.I)
_TRAIL = re.compile(r"_(i|o|in|out)$", re.I)
_DOMAIN = {"Clock/Reset", "DFT", "Interrupts"}
HIGH = 0.8


def _norm(n: str) -> str:
    return _TRAIL.sub("", _LEAD.sub("", n.lower()))


def member_ports(model: Any, s: dict[str, Any], catalog: Any) -> dict[str, dict[str, Any]]:
    """{instance name: {module, params, ports: [(name, direction, width)]}} of every IP / clone of the draft."""
    nodes = {n["name"]: n for n, _ in V._walk(s["root"], [])}
    ports_of: dict[str, list[str]] = {}
    for p in sorted(model.ports, key=lambda p: (p.definition_id, p.index)):
        ports_of.setdefault(p.definition_id, []).append(p.name)
    ex, _files, _build = W._resolve_extras(model, nodes, {i.path: i for i in model.instances}, {e.path: e for e in model.endpoints},
                                   ports_of, catalog, {d.name for d in model.definitions}, [])
    return ex


def propose(model: Any, spec: Any, catalog: Any = None) -> dict[str, Any]:
    s = V.check(model, spec)
    ex = member_ports(model, s, catalog)
    have: dict[str, dict[str, str]] = {}
    for n, _ in V._walk(s["root"], []):
        for x in [*n["ips"], *n["clones"]]:
            have[x["name"]] = x["connections"] if x["connect"] == "now" else {}
    free = [(m, p, d, w) for m, e in ex.items() for p, d, w in e["ports"] if not have[m].get(p)]
    decisions: list[dict[str, Any]] = []
    used: set[tuple[str, str]] = set()
    names: set[str] = set(ex)

    def uniq(base: str) -> str:
        nm, i = base, 2
        while nm in names:
            nm, i = f"{base}_{i}", i + 1
        names.add(nm)
        return nm

    def add(kind: str, net: str | None, w: int, ms: list[tuple[str, str, str, int]], conf: float, why: str, status: str = "proposed") -> None:
        decisions.append({"id": f"d{len(decisions) + 1}", "kind": kind, "net": net, "width": w, "confidence": conf, "status": status,
                          "reason": why, "members": [{"member": m, "port": p, "direction": d} for m, p, d, _ in ms]})
        used.update((m, p) for m, p, _d, _w in ms)

    dom: dict[tuple[str, str, int], list] = defaultdict(list)
    for t in free:
        if t[2] == "input" and port_group(t[1], t[2]) in _DOMAIN:
            dom[(port_group(t[1], t[2]), _norm(t[1]), t[3])].append(t)
    for (g, key, w), ms in sorted(dom.items()):
        raw = {t[1] for t in ms}
        add("domain", uniq(raw.pop() if len(raw) == 1 else key), w, ms, 0.9,
            f"{g} input '{key}' of {len(ms)} member(s): one net, an input port of the new top")
    rest = [t for t in free if (t[0], t[1]) not in used]
    grp: dict[tuple[str, int], list] = defaultdict(list)
    for t in rest:
        grp[(_norm(t[1]), t[3])].append(t)
    for (key, w), ms in sorted(grp.items()):
        outs = [t for t in ms if t[2] == "output"]
        ins = [t for t in ms if t[2] == "input"]
        if not (outs and ins):
            continue
        if len(outs) > 1:
            add("ambiguous", None, w, [*outs, *ins], 0.3, f"{len(outs)} outputs named like '{key}' could drive {len(ins)} input(s): decide by hand", "ambiguous")
            continue
        o = outs[0]
        ins2 = [t for t in ins if t[0] != o[0]]
        if ins2:
            add("pair", uniq(f"{o[0]}_{o[1]}"), w, [o, *ins2], 0.85, f"{o[0]}.{o[1]} drives the same-named, same-width input(s) of other member(s)")
    for t in [t for t in rest if (t[0], t[1]) not in used and t[2] == "input"]:
        add("port", uniq(f"{t[0]}_{t[1]}"), t[3], [t], 0.5, "nobody drives it: an input port of the new top (review)")
    left = [t for t in free if (t[0], t[1]) not in used]
    return {"decisions": decisions,
            "summary": {"members": len(ex), "ports": sum(len(e["ports"]) for e in ex.values()), "already_connected": sum(len(h) for h in have.values()),
                        "decisions": len(decisions), "high_confidence": sum(1 for d in decisions if d["status"] == "proposed" and d["confidence"] >= HIGH),
                        "needs_review": sum(1 for d in decisions if d["status"] == "proposed" and d["confidence"] < HIGH),
                        "ambiguous": sum(1 for d in decisions if d["status"] == "ambiguous"),
                        "unresolved_outputs": sum(1 for t in left if t[2] == "output"), "unresolved_other": sum(1 for t in left if t[2] != "output")}}


def accept(model: Any, spec: Any, decisions: list[dict[str, Any]], ids: list[str] | None = None, min_confidence: float | None = None) -> dict[str, Any]:
    """The draft with the chosen decisions written into it: ``ids`` (exactly these) or every proposal at / above ``min_confidence``
    (default 0.8). Ambiguous decisions are never accepted."""
    new = copy.deepcopy(V.check(model, spec))
    thr = HIGH if min_confidence is None else min_confidence
    take = [d for d in decisions if d["status"] == "proposed" and (d["id"] in ids if ids is not None else d["confidence"] >= thr)]
    wire: dict[str, dict[str, str]] = defaultdict(dict)
    for d in take:
        for m in d["members"]:
            wire[m["member"]][m["port"]] = d["net"]
    for n, _ in V._walk(new["root"], []):
        for x in [*n["ips"], *n["clones"]]:
            if x["name"] in wire:
                x["connections"].update(wire[x["name"]])
                x["connect"] = "now"
    return new
