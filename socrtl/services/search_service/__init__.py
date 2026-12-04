"""Pattern search over the elaborated design and shared-source-template impact.

    kind:port name:scan_* scope:soc_top.u_cluster dir:input state:open width:1 def:gpc_top   (free words match the name)

name / scope / def and free words take the shared pattern syntax (socrtl.services.pattern): glob ``*`` (one level),
``**`` (any levels), ``?``, or a regex ``re:<expr>`` / ``/<expr>/``. A literal name is exact, a literal scope a prefix,
a literal free word a substring.

Results are grouped by hierarchy group (`g_gpc[2]` and `g_gpc[3]` are one group `g_gpc[*]`). Every hit carries the SOURCE
TEMPLATE it comes from: the binding / instantiation statement in the RTL. Elaborated objects that share one statement
(generate loops, arrays, a module instantiated through one statement) are reported together, so an engineer knows that
editing that statement changes ALL of them - the selection is never broadened silently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from socrtl.model.schema import DesignModel, EndpointKind
from socrtl.services.pattern import PatternError, compile_pattern, scope_matcher

_IDX = re.compile(r"\[\d+\]")


class SearchError(Exception):
    pass


@dataclass
class Query:
    kind: str = "port"
    name: str | None = None
    scope: str | None = None
    direction: str | None = None
    state: str | None = None
    width: int | None = None
    definition: str | None = None
    words: list[str] = field(default_factory=list)

    def describe(self) -> str:
        return " ".join(x for x in (f"kind:{self.kind}", self.name and f"name:{self.name}", self.scope and f"scope:{self.scope}",
                                    self.direction and f"dir:{self.direction}", self.state and f"state:{self.state}",
                                    self.width is not None and f"width:{self.width}", self.definition and f"def:{self.definition}",
                                    *self.words) if x)


def parse_query(text: str) -> Query:
    q = Query()
    for tok in re.findall(r'"[^"]*"|\S+', text.strip()):
        tok = tok.strip('"')
        if tok.lower() == "unconnected":
            q.state = "open"
            continue
        if ":" not in tok:
            q.words.append(tok)
            continue
        k, _, v = tok.partition(":")
        k = k.lower()
        if k == "kind":
            if v not in ("port", "net", "instance"):
                raise SearchError(f"kind must be port, net or instance, not '{v}'")
            q.kind = v
        elif k == "name":
            q.name = v
        elif k == "scope":
            q.scope = v
        elif k in ("dir", "direction"):
            if v not in ("input", "output", "inout"):
                raise SearchError(f"dir must be input, output or inout, not '{v}'")
            q.direction = v
        elif k == "state":
            if v not in ("open", "connected", "driven", "undriven"):
                raise SearchError(f"state must be open, connected, driven or undriven, not '{v}'")
            q.state = v
        elif k == "width":
            if not v.isdigit():
                raise SearchError(f"width must be a number, not '{v}'")
            q.width = int(v)
        elif k in ("def", "definition", "module"):
            q.definition = v
        elif k == "unconnected":
            q.state = "open"
        else:
            raise SearchError(f"unknown filter '{k}:' (kind, name, scope, dir, state, width, def)")
    return q


def group_of(path: str) -> str:
    parent = path.rpartition(".")[0]
    return _IDX.sub("[*]", parent) or path


class _Ctx:
    def __init__(self, model: DesignModel) -> None:
        self.m = model
        self.inst = {i.id: i for i in model.instances}
        self.conn = {(c.instance_id, c.port_name): c for c in model.port_connections}
        self.regions = {r.id: r for r in model.regions}
        self.files = {f.id: f for f in model.files}
        self.isyn = {s.instance_id: s for s in model.instance_syntax}
        self.summary = {s.endpoint_id: s for s in model.endpoint_summaries}
        self.defs = {d.id: d for d in model.definitions}
        self._lines: dict[str, list[str]] = {}

    def where(self, region_id: str | None) -> dict[str, Any] | None:
        r = self.regions.get(region_id or "")
        if r is None:
            return None
        f = self.files[r.file_id]
        if f.path not in self._lines:
            try:
                self._lines[f.path] = Path(f.path).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                self._lines[f.path] = []
        lines = self._lines[f.path]
        text = lines[r.start_line - 1].strip() if 0 < r.start_line <= len(lines) else ""
        return {"key": f"{f.rel_path}:{r.start_line}:{r.start_col}", "file": f.rel_path, "line": r.start_line, "text": text}

    def template_of(self, ep) -> dict[str, Any] | None:
        inst = self.inst.get(ep.instance_id)
        if inst is None:
            return None
        if ep.kind == EndpointKind.PORT and inst.parent_id is not None:
            c = self.conn.get((inst.id, ep.name))
            if c is not None and c.region_id:
                return self.where(c.region_id)
            syn = self.isyn.get(inst.id)
            if syn is not None:
                return self.where(syn.statement_region_id)
        return None

    def state_of(self, ep) -> str:
        inst = self.inst.get(ep.instance_id)
        if ep.kind == EndpointKind.PORT and inst is not None and inst.parent_id is not None:
            c = self.conn.get((inst.id, ep.name))
            return "Open" if c is None or c.expression_id is None else "Connected"
        s = self.summary.get(ep.id)
        if s is None or s.fully_driven is None:
            return "Unknown"
        return "Driven" if s.fully_driven else "Undriven"


def run_search(model: DesignModel, text: str, limit: int = 3000) -> dict[str, Any]:
    q = parse_query(text)
    ctx = _Ctx(model)
    hits: list[dict[str, Any]] = []
    try:
        m_name = compile_pattern(q.name) if q.name else None
        m_words = [compile_pattern(w, "substring") for w in q.words]
        m_scope = scope_matcher(q.scope) if q.scope else None
        m_def = compile_pattern(q.definition) if q.definition else None
    except PatternError as exc:
        raise SearchError(str(exc)) from None

    def ok_name(name: str) -> bool:
        return (m_name is None or m_name(name)) and all(w(name) for w in m_words)

    def in_scope(path: str) -> bool:
        return m_scope is None or m_scope(path)

    def ok_def(d: str | None) -> bool:
        return m_def is None or (d is not None and m_def(d))

    if q.kind == "instance":
        for i in sorted(model.instances, key=lambda x: x.path):
            if not (ok_name(i.name) and in_scope(i.path)) or not ok_def(i.definition_name):
                continue
            syn = ctx.isyn.get(i.id)
            hits.append({"path": i.path, "name": i.name, "kind": "instance", "direction": None, "width": None, "definition": i.definition_name,
                         "state": "Elaborated", "group": group_of(i.path), "template": ctx.where(syn.statement_region_id) if syn else None})
    else:
        want = EndpointKind.PORT if q.kind == "port" else EndpointKind.NET
        for ep in sorted(model.endpoints, key=lambda x: x.path):
            if ep.kind != want or not ok_name(ep.name) or not in_scope(ep.path):
                continue
            if q.direction and (ep.direction is None or ep.direction.value != q.direction):
                continue
            if q.width is not None and ep.width != q.width:
                continue
            inst = ctx.inst.get(ep.instance_id)
            if not ok_def(inst.definition_name if inst else None):
                continue
            st = ctx.state_of(ep)
            if q.state and st.lower() != q.state:
                continue
            hits.append({"path": ep.path, "name": ep.name, "kind": q.kind, "direction": ep.direction.value if ep.direction else None,
                         "width": ep.width, "definition": inst.definition_name if inst else None, "state": st,
                         "group": group_of(ep.path), "template": ctx.template_of(ep)})
    total = len(hits)
    groups: dict[str, dict[str, Any]] = {}
    for h in hits:
        g = groups.setdefault(h["group"], {"group": h["group"], "count": 0, "states": {}, "paths": []})
        g["count"] += 1
        g["states"][h["state"]] = g["states"].get(h["state"], 0) + 1
        if len(g["paths"]) < 200:
            g["paths"].append(h["path"])
    templates: dict[str, dict[str, Any]] = {}
    for h in hits:
        t = h["template"]
        if t:
            e = templates.setdefault(t["key"], {**t, "count": 0})
            e["count"] += 1
    return {"query": q.describe(), "total": total, "truncated": total > limit, "hits": hits[:limit],
            "groups": sorted(groups.values(), key=lambda g: g["group"]),
            "templates": sorted(templates.values(), key=lambda t: (t["file"], t["line"]))}


def template_impact(model: DesignModel, paths: list[str]) -> dict[str, Any]:
    """For a SELECTION of ports: which statements they come from and how many elaborated objects each statement drives."""
    ctx = _Ctx(model)
    eps = {e.path: e for e in model.endpoints}
    unknown = [p for p in paths if p not in eps]
    if unknown:
        raise SearchError(f"unknown object(s): {', '.join(unknown[:3])}")
    sel = set(paths)
    by_key: dict[str, list[str]] = {}
    tpl: dict[str, dict[str, Any]] = {}
    for ep in model.endpoints:  # every elaborated object, so the 'affected' count is complete
        t = ctx.template_of(ep)
        if t:
            by_key.setdefault(t["key"], []).append(ep.path)
    for p in paths:
        t = ctx.template_of(eps[p])
        if t:
            tpl[t["key"]] = t
    rows = []
    for key, t in sorted(tpl.items()):
        affected = by_key[key]
        chosen = [a for a in affected if a in sel]
        rows.append({**t, "selected": len(chosen), "affected": len(affected), "shared": len(affected) > len(chosen),
                     "unselected_sample": [a for a in affected if a not in sel][:8]})
    return {"selected": len(sel), "templates": rows, "any_shared": any(r["shared"] for r in rows),
            "no_template": [p for p in paths if ctx.template_of(eps[p]) is None][:20]}
