"""Semantic verification: did the requested change *actually* happen, and nothing else?

``verify`` answers the first question per operation (from the plan's ``expectations``);
``unexpected_changes`` answers the second by subtracting what the operations are allowed to
change from the full snapshot diff. Compilation success alone proves neither.
"""

from __future__ import annotations

import re
from typing import Any

from socrtl.model.schema import DesignModel
from socrtl.services.query_service import QueryError, QueryService

from .diff import SnapshotDiff, edge_keys


def _norm(t: str | None) -> str | None:
    return None if t is None else re.sub(r"\s+", "", t)


def _insts(m: DesignModel, module: str) -> list[str]:
    ids = {d.id for d in m.definitions if d.name == module}
    return sorted(i.path for i in m.instances if i.definition_id in ids)


def verify(expectations: list[dict[str, Any]], a: DesignModel, b: DesignModel) -> list[str]:
    fails: list[str] = []
    moves = [e for e in expectations if e["kind"] == "hierarchy_moved"]
    if len(moves) > 1:  # several instances moved by one plan: ONE combined mapping (each move alone sees the others as unexpected)
        fails.extend(_hierarchy_moved_all(moves, a, b))
        expectations = [e for e in expectations if e["kind"] != "hierarchy_moved"]
    for exp in expectations:
        fn = _VERIFIERS.get(exp["kind"])
        if fn is None:
            fails.append(f"no verifier for expectation kind '{exp['kind']}'")
        else:
            fails.extend(fn(exp, a, b))
    return fails


def _port_added(exp, a, b) -> list[str]:
    out: list[str] = []
    mod, name = exp["module"], exp["name"]
    d = next((x for x in b.definitions if x.name == mod), None)
    if d is None:
        return [f"module '{mod}' no longer exists"]
    p = next((x for x in b.ports if x.definition_id == d.id and x.name == name), None)
    if p is None:
        return [f"'{name}' is not a port of '{mod}' after the change"]
    if p.direction.value != exp["direction"]:
        out.append(f"port '{name}' is {p.direction.value}, expected {exp['direction']}")
    if p.width != exp["width"]:
        out.append(f"port '{name}' is {p.width} bit(s), expected {exp['width']}")
    if not p.type_text.startswith(exp["type"]):
        out.append(f"port '{name}' has type '{p.type_text}', not compatible with '{exp['type']}'")
    if p.signal_id is None and d.language.value != "vhdl":  # a VHDL port is its own signal
        out.append(f"port '{name}' has no internal signal")
    before, after = _insts(a, mod), _insts(b, mod)
    if before != after:
        out.append(f"the instances of '{mod}' changed ({len(before)} -> {len(after)})")
    eps = {e.path: e for e in b.endpoints}
    for path in after:
        e = eps.get(f"{path}.{name}")
        if e is None or e.kind.value != "PORT":
            out.append(f"{path}.{name} does not exist as a port endpoint")
    return out


def _port_removed(exp, a, b) -> list[str]:
    mod, name = exp["module"], exp["name"]
    out = []
    d = next((x for x in b.definitions if x.name == mod), None)
    if d is None:
        return [f"module '{mod}' no longer exists"]
    if any(x.definition_id == d.id and x.name == name for x in b.ports):
        out.append(f"port '{name}' still exists in '{mod}'")
    eps = {e.path for e in b.endpoints}
    out += [f"{p}.{name} still exists" for p in _insts(b, mod) if f"{p}.{name}" in eps]
    return out


def _signal_added(exp, a, b) -> list[str]:
    mod, name = exp["module"], exp["name"]
    d = next((x for x in b.definitions if x.name == mod), None)
    if d is None:
        return [f"module '{mod}' no longer exists"]
    s = next((x for x in b.signals if x.definition_id == d.id and x.name == name), None)
    if s is None:
        return [f"signal '{name}' does not exist in '{mod}'"]
    out = []
    if s.width != exp["width"]:
        out.append(f"signal '{name}' is {s.width} bit(s), expected {exp['width']}")
    if s.port_id is not None:
        out.append(f"signal '{name}' unexpectedly became a port")
    eps = {e.path for e in b.endpoints}
    out += [f"{p}.{name} is missing" for p in _insts(b, mod) if f"{p}.{name}" not in eps]
    return out


def _signal_removed(exp, a, b) -> list[str]:
    mod, name = exp["module"], exp["name"]
    d = next((x for x in b.definitions if x.name == mod), None)
    if d is None:
        return [f"module '{mod}' no longer exists"]
    out = []
    if any(x.definition_id == d.id and x.name == name for x in b.signals):
        out.append(f"signal '{name}' still exists in '{mod}'")
    return out


def _rename_map(exp, a) -> dict[str, str]:
    return {f"{p}.{exp['old']}": f"{p}.{exp['new']}" for p in _insts(a, exp["module"])}


def _signal_renamed(exp, a, b) -> list[str]:
    mod, old, new = exp["module"], exp["old"], exp["new"]
    out = []
    d = next((x for x in b.definitions if x.name == mod), None)
    if d is None:
        return [f"module '{mod}' no longer exists"]
    names = {s.name for s in b.signals if s.definition_id == d.id}
    if new not in names:
        out.append(f"signal '{new}' does not exist after the rename")
    if old in names:
        out.append(f"signal '{old}' still exists after the rename")
    mp = _rename_map(exp, a)
    ka = {(k[0], mp.get(k[1], k[1]), k[2], mp.get(k[3], k[3]), *k[4:]) for k in edge_keys(a)}
    kb = edge_keys(b)
    if ka != kb:  # the rename must be a pure relabelling of the connectivity graph
        miss, extra = sorted(ka - kb), sorted(kb - ka)
        out.append(f"connectivity changed by the rename: {len(miss)} edge(s) lost, {len(extra)} gained"
                   + (f" (e.g. lost {miss[0][1]} -> {miss[0][3]})" if miss else ""))
    return out


def _connected(exp, a, b) -> list[str]:
    inst, port, dest = exp["instance"], exp["port"], exp["destination"]
    out: list[str] = []
    ib = {i.path: i for i in b.instances}
    if inst not in ib:
        return [f"instance '{inst}' no longer exists"]
    conn = next((c for c in b.port_connections if c.id == f"{ib[inst].id}/conn:{port}"), None)
    expr = {x.id: x for x in b.expressions}
    if conn is None or not conn.expression_id:
        return [f"{inst}.{port} is still unconnected"]
    got = _norm(expr[conn.expression_id].text)
    if got != _norm(exp["text"]):
        out.append(f"{inst}.{port} is bound to '{expr[conn.expression_id].text}', expected '{exp['text']}'")
    eps = {e.id: e for e in b.endpoints}
    edges = []
    for e in b.edges:
        s, t = eps[e.source_id], eps[e.target_id]
        if exp["direction"] == "output":
            if s.path == dest:
                edges.append((e, t))
        elif t.path == dest:
            edges.append((e, s))
    if not edges:
        out.append(f"no connectivity edge reaches {dest}")
    elif exp.get("source"):
        want = exp["source"]
        hit = [e for e, other in edges if other.path == want]
        if not hit:
            out.append(f"{dest} is not driven from {want} (found: "
                       f"{sorted({o.path for _, o in edges})})")
        else:
            lo = (exp["source_bits"] or [0])[0]
            if exp["direction"] != "output" and not any(e.source_lsb == lo for e in hit):
                out.append(f"source bits start at {hit[0].source_lsb}, expected {lo}")
            if exp["width"] and not any((e.width or 0) >= min(exp["width"], 1) for e in hit):
                out.append(f"edge width {hit[0].width} does not cover the connection")
    elif exp.get("parts"):   # concatenation: every named signal reaches the port
        missing = [w for w in exp["parts"] if not any(other.path == w for _, other in edges)]
        if missing:
            out.append(f"{dest} is not driven from {', '.join(missing)}")
    elif exp.get("constant"):
        if not any(e.kind.value == "CONSTANT_DRIVE" for e, _ in edges):
            out.append(f"{dest} is not driven by the constant {exp['constant']}")
    if exp.get("source") and exp["direction"] != "output":
        try:
            path = QueryService(b).get_connection_path(exp["source"], dest)
            if not path.edges:
                out.append(f"{dest} is not reachable from {exp['source']}")
        except QueryError as e:
            out.append(str(e))
    pe = next((e for e in b.endpoints if e.path == dest), None)
    if pe is not None and pe.direction is not None and exp["direction"] and pe.direction.value != exp["direction"]:
        out.append(f"{dest} changed direction")
    still = [f for f in b.check_findings if f.check_id == "CONN001" and f.endpoint_path == dest]
    if still:
        out.append(f"the 'unconnected input' finding for {dest} is still present")
    return out


def _disconnected(exp, a, b) -> list[str]:
    inst, port, dest = exp["instance"], exp["port"], exp["destination"]
    ib = {i.path: i for i in b.instances}
    if inst not in ib:
        return [f"instance '{inst}' no longer exists"]
    conn = next((c for c in b.port_connections if c.id == f"{ib[inst].id}/conn:{port}"), None)
    out = []
    if conn is not None and conn.expression_id:
        out.append(f"{inst}.{port} is still connected")
    # only edges created by THIS binding count: a hierarchical instance legitimately keeps the edges from its port into its
    # own children (`.clk(clk)` inside it), which also touch the port endpoint
    conn_id = f"{ib[inst].id}/conn:{port}"
    if any(e.binding_id == conn_id for e in b.edges if e.kind.value == "PORT_BINDING"):
        out.append(f"a port-binding edge to {dest} still exists")
    return out


def _ip_added(exp, a, b) -> list[str]:
    inst, module = exp["instance"], exp["module"]
    out: list[str] = []
    ib = {i.path: i for i in b.instances}
    if inst not in ib:
        return [f"instance '{inst}' does not exist after the change"]
    defs = {d.id: d for d in b.definitions}
    if defs[ib[inst].definition_id].name != module:
        out.append(f"{inst} is a '{defs[ib[inst].definition_id].name}', expected '{module}'")
    if exp["parameters"]:
        got = QueryService(b).get_instance(inst).parameters
        for k, v in exp["parameters"].items():
            if str(got.get(k, "")).strip() != str(v).strip():
                out.append(f"parameter {k} of {inst} is {got.get(k)!r}, expected {v!r}")
    names = {d.name for d in b.definitions}
    out += [f"module '{d}' is missing after the change" for d in exp["definitions"] if d not in names]
    have = {f.rel_path for f in b.files}
    out += [f"file {f} is not part of the new design" for f in exp["files"] if f not in have]
    if exp.get("manifest"):
        listed = [x["path"] for x in b.project.config.get("ip_manifests", [])]
        if exp["manifest"] not in listed:
            out.append(f"{exp['manifest']} is not registered in the project")
    conn = {c.id: c for c in b.port_connections}
    expr = {x.id: x for x in b.expressions}
    iid = ib[inst].id

    def bound(port: str) -> str | None:
        c = conn.get(f"{iid}/conn:{port}")
        return _norm(expr[c.expression_id].text) if c is not None and c.expression_id else None

    for c in exp["connections"]:
        if bound(c["port"]) != _norm(c["text"]):
            out.append(f"{inst}.{c['port']} is bound to {bound(c['port'])!r}, expected {c['text']!r}")
        elif c["direction"] == "input" and c.get("source"):
            out += _reachable({"source": c["source"], "destination": f"{inst}.{c['port']}"}, a, b)
        elif c["direction"] == "output":
            out += _reachable({"source": f"{inst}.{c['port']}", "destination": c["target"]}, a, b)
    for port, tie in exp["ties"].items():
        if bound(port) != _norm(tie):
            out.append(f"{inst}.{port} is bound to {bound(port)!r}, expected the tie {tie!r}")
    for port in exp["inputs"]:
        if bound(port) is None:
            out.append(f"input {inst}.{port} is unconnected")
    opened = {f"{inst}.{p}" for p in exp.get("open") or []}
    bad = [f.endpoint_path for f in b.check_findings
           if f.check_id == "CONN001" and f.endpoint_path and f.endpoint_path.startswith(inst + ".")
           and f.endpoint_path not in opened]
    out += [f"unconnected-input finding on {p}" for p in bad]
    return out


def _instance_removed(exp, a, b) -> list[str]:
    out: list[str] = []
    have = {i.path for i in b.instances}
    still = [p for p in exp["subtree"] if p in have]
    if still:
        out.append(f"instance(s) still exist: {', '.join(still[:3])}")
    eps = {e.path for e in b.endpoints}
    left = [p for p in eps if p == exp["instance"] or p.startswith(exp["instance"] + ".")]
    if left:
        out.append(f"{len(left)} endpoint(s) of the removed instance remain (e.g. {sorted(left)[0]})")
    defs = {d.name: d for d in b.definitions}
    out += [f"module '{n}' is still elaborated" for n in exp["definitions"] if n in defs and defs[n].elaborated]
    have_files = {f.rel_path for f in b.files}
    out += [f"{f} is still part of the design" for f in exp["sources_removed"] if f in have_files]
    return out


def _ip_replaced(exp, a, b) -> list[str]:
    out = _ip_added(exp, a, b)
    defs = {d.name: d for d in b.definitions}
    new = set(exp["definitions"]) | {exp["module"]}
    out += [f"old module '{n}' is still elaborated" for n in exp["old_definitions"]
            if n not in new and n in defs and defs[n].elaborated]
    have = {f.rel_path for f in b.files}
    out += [f"{f} is still part of the design" for f in exp["sources_removed"] if f in have]
    listed = [x["path"] for x in b.project.config.get("ip_manifests", [])]
    out += [f"{m} is still registered in the project" for m in exp["manifests_removed"] if m in listed]
    return out


def _parameter_set(exp, a, b) -> list[str]:
    inst, name, value = exp["instance"], exp["name"], exp["value"]
    if inst not in {i.path for i in b.instances}:
        return [f"instance '{inst}' no longer exists"]
    got = QueryService(b).get_instance(inst).parameters
    if name not in got:
        return [f"{inst} has no parameter {name} after the change"]
    if re.fullmatch(r"-?\d+", value) and str(got[name]).strip() != value:
        return [f"{inst}.{name} is {got[name]} after the change, expected {value}"]
    return []


def _reachable(exp, a, b) -> list[str]:
    """The end-to-end promise of a cross-hierarchy connect: the source now reaches the destination."""
    src, dest = exp["source"], exp["destination"]
    try:
        path = QueryService(b).get_connection_path(src, dest)
    except QueryError as e:
        return [str(e)]
    out = [] if path.edges else [f"{dest} is not reachable from {src}"]
    if any(f.check_id == "CONN001" and f.endpoint_path == dest for f in b.check_findings):
        out.append(f"the 'unconnected input' finding for {dest} is still present")
    return out


def _remapped(a, b, mapped, extra_before: dict[str, str] | None = None, gone: set[str] | None = None,
              expr_ports: dict[str, str] | None = None) -> list[str]:
    """Shared structure + connectivity check for hierarchy moves: every instance of ``a`` exists in ``b`` at mapped(path) with
    the same definition (minus ``gone``), plus ``extra_before`` new instances; each moved port endpoint keeps its driver / load
    counts. NOT functional equivalence."""
    gone = gone or set()
    before = {mapped(i.path): i.definition_name for i in a.instances if i.path not in gone}
    before.update(extra_before or {})
    after = {i.path: i.definition_name for i in b.instances}
    out: list[str] = []
    missing = sorted(set(before) - set(after))
    extra = sorted(set(after) - set(before))
    if missing:
        out.append(f"instances missing after the change: {missing[:4]}")
    if extra:
        out.append(f"unexpected new instances: {extra[:4]}")
    out += [f"{p} is now {after[p]}, was {before[p]}" for p in sorted(set(before) & set(after)) if before[p] != after[p]][:4]
    ia = {i.id: i.path for i in a.instances}
    ib = {i.id: i.path for i in b.instances}
    sa = {s.endpoint_id: s for s in a.endpoint_summaries}
    sb = {s.endpoint_id: s for s in b.endpoint_summaries}
    eb = {e.path: e for e in b.endpoints}
    bad = []
    for e in a.endpoints:
        if e.kind.value != "PORT" or ia.get(e.instance_id) in gone:
            continue
        mp = mapped(e.path)
        if mp == e.path:
            continue
        q = eb.get(mp)
        if q is None:
            bad.append(f"{e.path} has no counterpart {mp}")
            continue
        x, y = sa.get(e.id), sb.get(q.id)
        side = (expr_ports or {}).get(e.path)   # bound to an expression that was materialised as one net or substituted in-place
        if x and y and side == "input":          # driver count of an expression input may change; loads must be kept
            if x.out_edges != y.out_edges:
                bad.append(f"{e.path}: loads {x.out_edges} -> {y.out_edges}")
        elif x and y and side == "output":       # load count of an expression output may change; drivers must be kept
            if x.in_edges != y.in_edges:
                bad.append(f"{e.path}: drivers {x.in_edges} -> {y.in_edges}")
        elif x and y and side == "inout":
            if (x.in_edges > 0) != (y.in_edges > 0) or (x.out_edges > 0) != (y.out_edges > 0):
                bad.append(f"{e.path}: drivers/loads {x.in_edges}/{x.out_edges} -> {y.in_edges}/{y.out_edges}")
        elif x and y and (x.in_edges, x.out_edges) != (y.in_edges, y.out_edges):
            bad.append(f"{e.path}: drivers/loads {x.in_edges}/{x.out_edges} -> {y.in_edges}/{y.out_edges}")
    del ib
    return out + bad[:6]


def _connections_named(exp, a, b) -> list[str]:
    """Every connection item of the converted instance(s) is a named `.port(expr)`; the strict unexpected-change check
    (nothing is expected to change) proves the connectivity is identical."""
    ib = {i.path: i.id for i in b.instances}
    sx = {s.instance_id: s for s in b.instance_syntax}
    out = []
    for p in exp["instances"]:
        if p not in ib:
            out.append(f"instance {p} no longer exists")
            continue
        left = [i.kind for i in sx[ib[p]].items if i.kind != "named"] if ib[p] in sx else ["unknown"]
        if left:
            out.append(f"{p} still has {len(left)} non-named connection(s): {sorted(set(left))}")
    return out


def _hierarchy_flattened(exp, a, b) -> list[str]:
    X, ren = exp["instance"], exp["renamed"]

    def mapped(p: str) -> str:
        for old, new in ren.items():
            if p == old or p.startswith(old + "."):
                return new + p[len(old):]
        return p
    return _remapped(a, b, mapped, gone={X}, expr_ports=exp.get("expression_ports"))


def _hierarchy_moved(exp, a, b) -> list[str]:
    X, Q = exp["instance"], exp["into"]
    name = X.rsplit(".", 1)[-1]

    def mapped(p: str) -> str:
        if p == X or p.startswith(X + "."):
                        return f"{Q}.{name}" + p[len(X):]
        return p
    return _remapped(a, b, mapped, expr_ports=exp.get("expression_ports"))


def _hierarchy_moved_all(moves, a, b) -> list[str]:
    pairs = [(m["instance"], m["into"]) for m in moves]

    def mapped(p: str) -> str:
        for X, Q in pairs:
            if p == X or p.startswith(X + "."):
                                return f"{Q}.{X.rsplit('.', 1)[-1]}" + p[len(X):]
        return p
    return _remapped(a, b, mapped, expr_ports={k: v for m in moves for k, v in (m.get("expression_ports") or {}).items()})


def _hierarchy_extracted(exp, a, b) -> list[str]:
    """Structure: every moved instance exists under the new level with the same definition, nothing else moved.
    Connectivity sanity: each moved endpoint keeps its driver / load counts. NOT functional equivalence."""
    parent, new_inst, moved = exp["parent"], exp["instance"], exp["moved"]
    newroot = f"{parent}.{new_inst}"

    def mapped(p: str) -> str:
        for m in moved:
            if p == m or p.startswith(m + "."):
                return newroot + "." + m[len(parent) + 1:] + p[len(m):]
        return p
    before = {mapped(i.path): i.definition_name for i in a.instances}
    before[newroot] = exp["module"]
    after = {i.path: i.definition_name for i in b.instances}
    out: list[str] = []
    missing = sorted(set(before) - set(after))
    extra = sorted(set(after) - set(before))
    if missing:
        out.append(f"instances missing after the change: {missing[:4]}")
    if extra:
        out.append(f"unexpected new instances: {extra[:4]}")
    out += [f"{p} is now {after[p]}, was {before[p]}" for p in sorted(set(before) & set(after)) if before[p] != after[p]][:4]
    ea = {e.path: e for e in a.endpoints}
    eb = {e.path: e for e in b.endpoints}
    sa = {s.endpoint_id: s for s in a.endpoint_summaries}
    sb = {s.endpoint_id: s for s in b.endpoint_summaries}
    bad = []
    for p, e in ea.items():
        if not any(p == m or p.startswith(m + ".") for m in moved):
            continue
        q = eb.get(mapped(p))
        if q is None:
            bad.append(f"{p} has no counterpart")
            continue
        x, y = sa.get(e.id), sb.get(q.id)
        if x and y and (x.in_edges, x.out_edges) != (y.in_edges, y.out_edges):
            bad.append(f"{p}: drivers/loads {x.in_edges}/{x.out_edges} -> {y.in_edges}/{y.out_edges}")
    out += bad[:6]
    return out


def _sources_changed(exp, a, b) -> list[str]:
    """add_sources / remove_sources: the files are (no longer) compiled; the rest of the delta is reported."""
    files = {f.rel_path for f in b.files}
    out = [f"{r} is not compiled after adding it" for r in exp.get("added", []) if r not in files]
    out += [f"{r} is still compiled after removing it" for r in exp.get("removed", []) if r in files]
    return out


def verify_build(expectations: list[dict[str, Any]], before, after) -> list[str]:
    """Build-description expectations, checked on the two RESOLVED projects (original / validation workspace):
    the effective sources (order, language, library), include dirs and defines must be identical."""
    out: list[str] = []
    if not any(e["kind"] == "build_unchanged" for e in expectations):
        return out

    def view(p):
        return ([(p.rel(s.path), s.language.value if hasattr(s.language, "value") else str(s.language), s.library) for s in p.sources],
                [p.rel(d) for d in p.include_dirs], dict(p.defines), [p.rel(d) for d in p.library_dirs])
    (sa, ia, da, la), (sb, ib, db_, lb) = view(before), view(after)
    if sa != sb:
        first = next((i for i, (x, y) in enumerate(zip(sa, sb, strict=False)) if x != y), min(len(sa), len(sb)))
        out.append(f"the effective source list changed (first difference at position {first + 1}: "
                   f"{sa[first][0] if first < len(sa) else '-'} vs {sb[first][0] if first < len(sb) else '-'})")
    if ia != ib:
        out.append("the include directories changed")
    if da != db_:
        out.append("the defines changed")
    if la != lb:
        out.append("the library directories changed")
    return out


def _instance_added(exp, a, b) -> list[str]:
    got = next((i for i in b.instances if i.path == exp["instance"]), None)
    if got is None:
        return [f"{exp['instance']} does not exist after the change"]
    return [] if got.definition_name == exp["module"] else [f"{exp['instance']} is {got.definition_name}, expected {exp['module']}"]


_VERIFIERS = {
    "instance_added": _instance_added,
    "build_unchanged": lambda exp, a, b: [],
    "hierarchy_extracted": lambda exp, a, b: _hierarchy_extracted(exp, a, b),
    "hierarchy_flattened": lambda exp, a, b: _hierarchy_flattened(exp, a, b),
    "hierarchy_moved": lambda exp, a, b: _hierarchy_moved(exp, a, b),
    "connections_named": lambda exp, a, b: _connections_named(exp, a, b),
    "sources_changed": lambda exp, a, b: _sources_changed(exp, a, b),
    "top_changed": lambda exp, a, b: [] if b.project.top == exp["top"] else [f"the top is {b.project.top}, expected {exp['top']}"],
    "workspace_changed": lambda exp, a, b: [],  # a new file / catalog: no effect on the design expected
    "free_edit": lambda exp, a, b: [],  # a text edit predicts nothing: the delta is reported, errors block  # checked on the resolved projects by verify_build
    "port_added": _port_added, "port_removed": _port_removed, "signal_added": _signal_added,
    "signal_removed": _signal_removed, "signal_renamed": _signal_renamed, "connected": _connected,
    "disconnected": _disconnected, "reachable": _reachable, "ip_added": _ip_added, "instance_removed": _instance_removed,
    "ip_replaced": _ip_replaced, "parameter_set": _parameter_set,
}


# ----------------------------------------------------------------------- unexpected deltas
def unexpected_changes(expectations: list[dict[str, Any]], a: DesignModel, b: DesignModel,
                       diff: SnapshotDiff, files_affected: list[str]) -> list[str]:
    ep_add: set[str] = set()
    ep_rm: set[str] = set()
    ports_add: set[tuple[str, str]] = set()
    ports_rm: set[tuple[str, str]] = set()
    sig_add: set[tuple[str, str]] = set()
    sig_rm: set[tuple[str, str]] = set()
    conns: set[str] = set()
    touched: set[str] = set()  # endpoint paths whose edges may legitimately change
    rename_conn: list[tuple[str, str]] = []
    new_inst: list[str] = []  # instances an add_ip creates: everything below them is expected
    new_defs: set[str] = set()
    gone_inst: list[str] = []  # instances a remove_ip deletes (with their subtree)
    gone_defs: set[str] = set()
    gone_files: set[str] = set()
    for e in expectations:
        k = e["kind"]
        if k in ("port_added", "port_removed", "signal_added", "signal_removed"):
            names = _insts(b if k.endswith("added") else a, e["module"])
            paths = {f"{p}.{e['name']}" for p in names}
            is_port = k.startswith("port")
            add = k.endswith("added")
            (ep_add if add else ep_rm).update(paths)
            (ports_add if add else ports_rm).update({(e["module"], e["name"])} if is_port else set())
            (sig_add if add else sig_rm).add((e["module"], e["name"]))
            if is_port:
                conns.update(paths)
            touched |= paths
        elif k == "signal_renamed":
            for p in _insts(a, e["module"]):
                ep_rm.add(f"{p}.{e['old']}")
                ep_add.add(f"{p}.{e['new']}")
                touched |= {f"{p}.{e['old']}", f"{p}.{e['new']}"}
            sig_rm.add((e["module"], e["old"]))
            sig_add.add((e["module"], e["new"]))
            rename_conn.append((e["old"], e["new"]))
        elif k in ("connected", "disconnected"):
            conns.add(f"{e['instance']}.{e['port']}")
            touched.add(e["destination"])
        elif k == "ip_replaced":  # everything below the instance is rebuilt: old and new modules, ports, signals
            new_inst.append(e["instance"])
            gone_inst.append(e["instance"])
            new_defs.update(e["definitions"], [e["module"]])
            gone_defs.update(e["old_definitions"], [e["module"]])
            gone_files.update(e["sources_removed"])
        elif k == "parameter_set":  # the subtree may reshape: that is the reported delta, not a surprise
            new_inst.append(e["instance"])
            gone_inst.append(e["instance"])
            for m in (a, b):
                ids = {i.definition_id for i in m.instances
                       if i.path == e["instance"] or i.path.startswith(e["instance"] + ".")}
                names = {d.name for d in m.definitions if d.id in ids}
                new_defs.update(names)
                gone_defs.update(names)
        elif k == "instance_removed":
            gone_inst.append(e["instance"])
            gone_defs.update(e["definitions"])
            gone_files.update(e["sources_removed"])
        elif k == "ip_added":
            new_inst.append(e["instance"])
            new_defs.update(e["definitions"])
    if any(e["kind"] in ("free_edit", "hierarchy_extracted", "hierarchy_flattened", "hierarchy_moved", "sources_changed", "workspace_changed", "instance_added", "top_changed") for e in expectations):
        return []  # reported in the delta, not judged
    out: list[str] = []

    def rest(name: str, items) -> None:
        if items:
            out.append(f"{name}: {sorted(map(str, items))[:5]}{' ...' if len(items) > 5 else ''}")

    def under_new(path: str) -> bool:
        if path.startswith("const["):  # constants are keyed `const[value]@scope`
            path = path.rsplit("@", 1)[-1]
        return any(path == p or path.startswith(p + ".") for p in new_inst)

    rest("unexpected new instances", {p for p in diff.instances_added if not under_new(p)})
    def under_gone(path: str) -> bool:
        if path.startswith("const["):
            path = path.rsplit("@", 1)[-1]
        return any(path == p or path.startswith(p + ".") for p in gone_inst)

    rest("unexpected removed instances", {p for p in diff.instances_removed if not under_gone(p)})
    rest("unexpected new endpoints", {p for p in diff.endpoints_added - ep_add if not under_new(p)})
    rest("unexpected removed endpoints", {p for p in diff.endpoints_removed - ep_rm if not under_gone(p)})
    rest("unexpected endpoint changes",
         {p for p in set(diff.endpoints_changed) - touched if not under_new(p) and not under_gone(p)})
    rest("unexpected new ports", {k for k in diff.ports_added - ports_add if k[0] not in new_defs})
    rest("unexpected removed ports", {k for k in diff.ports_removed - ports_rm if k[0] not in gone_defs})
    rest("unexpected port changes", {k for k in diff.ports_changed if k[0] not in new_defs | gone_defs})
    rest("unexpected new signals", {k for k in diff.signals_added - sig_add if k[0] not in new_defs})
    rest("unexpected removed signals", {k for k in diff.signals_removed - sig_rm if k[0] not in gone_defs})
    rest("unexpected definitions", (diff.definitions_added - new_defs) | (diff.definitions_removed - gone_defs))
    rest("unexpected parameter changes", {k for k in diff.parameters_changed if k[0] not in new_defs | gone_defs})

    def edge_ok(k) -> bool:
        return (k[1] in touched or k[3] in touched or under_new(k[1]) or under_new(k[3])
                or under_gone(k[1]) or under_gone(k[3]))

    rest("unexpected new edges", {k for k in diff.edges_added if not edge_ok(k)})
    rest("unexpected removed edges", {k for k in diff.edges_removed if not edge_ok(k)})

    def conn_ok(key: str, vals: tuple) -> bool:
        if key in conns or under_new(key) or under_gone(key):
            return True
        for old, new in rename_conn:  # an expression that mentions the renamed signal
            o, n = vals
            if o and n and o[1] and n[1] and re.sub(rf"\b{re.escape(old)}\b", new, o[1]) == n[1]:
                return True
        return False

    rest("unexpected binding changes", {k for k, v in diff.connections_changed.items() if not conn_ok(k, v)})
    stray = set(diff.files_changed) - set(files_affected) - gone_files
    rest("files changed that the plan does not list", stray)
    return out


def allowed_new_findings(expectations: list[dict[str, Any]], b: DesignModel) -> set[tuple[str, str]]:
    """(check_id, endpoint path) pairs that are the *expected consequence* of an operation."""
    ok: set[tuple[str, str]] = set()
    for e in expectations:
        if e["kind"] == "port_added" and e["direction"] == "input":
            ok |= {("CONN001", f"{p}.{e['name']}") for p in _insts(b, e["module"])}
        if e["kind"] == "port_added" and e["direction"] == "output":  # a new output is driven by a LATER edit
            ok |= {("CONN003", f"{p}.{e['name']}") for p in _insts(b, e["module"])}
        if e["kind"] == "disconnected":
            ok.add(("CONN001", e["destination"]))
        if e["kind"] == "ip_added":      # inputs left open on purpose (connected next, e.g. in the GUI)
            ok |= {("CONN001", f"{e['instance']}.{p}") for p in e.get("open") or []}
        if e["kind"] == "signal_added":  # a wire the user just created has no driver YET: that is expected
            ok |= {("CONN003", f"{p}.{e['name']}") for p in _insts(b, e["module"])}
    return ok
