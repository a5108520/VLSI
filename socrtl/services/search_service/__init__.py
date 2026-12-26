"""Pattern search over the elaborated design and shared-source-template impact.

    kind:port name:scan_* scope:soc_top.u_cluster dir:input state:open width:1 def:gpc_top   (free words match the name)
    kind:signal driver:ff                      every flip-flop (each object assigned in an always_ff block)

``kind``: port | net | variable | signal (ports, nets and variables) | instance.
``driver``: what assigns the object, from the compiled model (the process kind that contains each assignment):
ff (always_ff), comb (always_comb), latch (always_latch), always (plain always / VHDL process: edge-triggered or not
is NOT decided - no guessing), assign (continuous assignment), none (no assignment at all inside its module).

Results can be written to a file (``export_search``): csv, tsv, txt (one path per line) or json.

name / scope / def and free words take the shared pattern syntax (socrtl.services.pattern): glob ``*`` (one level),
``**`` (any levels), ``?``, or a regex ``re:<expr>`` / ``/<expr>/``. A literal name is exact, a literal scope a prefix,
a literal free word a substring.

Results are grouped by hierarchy group (`g_gpc[2]` and `g_gpc[3]` are one group `g_gpc[*]`). Every hit carries the SOURCE
TEMPLATE it comes from: the binding / instantiation statement in the RTL. Elaborated objects that share one statement
(generate loops, arrays, a module instantiated through one statement) are reported together, so an engineer knows that
editing that statement changes ALL of them - the selection is never broadened silently.
"""

from __future__ import annotations

from bisect import bisect_right
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from socrtl.model.schema import DesignModel, EdgeKind, EndpointKind
from socrtl.services.pattern import PatternError, compile_pattern, is_pattern, scope_matcher

_IDX = re.compile(r"\[\d+\]")
KINDS = ("port", "net", "variable", "signal", "instance")
_EP_KINDS = {"port": {EndpointKind.PORT}, "net": {EndpointKind.NET}, "variable": {EndpointKind.VARIABLE},
             "signal": {EndpointKind.PORT, EndpointKind.NET, EndpointKind.VARIABLE}}
# driver filter value -> the label stored on each hit (process kinds of the model, plus continuous assignments)
DRIVERS = {"ff": "always_ff", "comb": "always_comb", "latch": "always_latch", "always": "always", "assign": "assign", "none": None}
EXPORT_FORMATS = ("csv", "tsv", "txt", "json")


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
    driver: str | None = None
    words: list[str] = field(default_factory=list)

    def describe(self) -> str:
        return " ".join(x for x in (f"kind:{self.kind}", self.name and f"name:{self.name}", self.scope and f"scope:{self.scope}",
                                    self.direction and f"dir:{self.direction}", self.state and f"state:{self.state}",
                                    self.width is not None and f"width:{self.width}", self.definition and f"def:{self.definition}",
                                    self.driver and f"driver:{self.driver}", *self.words) if x)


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
            if v not in KINDS:
                raise SearchError(f"kind must be port, net, variable, signal or instance, not '{v}'")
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
        elif k in ("driver", "driven_by"):
            if v not in DRIVERS:
                raise SearchError(f"driver must be {', '.join(DRIVERS)}, not '{v}'")
            q.driver = v
        else:
            raise SearchError(f"unknown filter '{k}:' (kind, name, scope, dir, state, width, def, driver)")
    return q


_CTX_CACHE: dict[str, _Ctx] = {}
_CTX_KEEP = 2   # snapshots whose lookup context is kept (the current one and e.g. an older one being viewed)
_CTX_LOCK = threading.Lock()


def _ctx_for(model: DesignModel) -> _Ctx:
    """The lookup context of a snapshot, built once: snapshots are immutable, so it never goes stale."""
    sid = model.snapshot_id
    with _CTX_LOCK:
        ctx = _CTX_CACHE.get(sid)
        if ctx is None:
            ctx = _Ctx(model)
            _CTX_CACHE[sid] = ctx
            while len(_CTX_CACHE) > _CTX_KEEP:
                _CTX_CACHE.pop(next(iter(_CTX_CACHE)))
        else:   # most recently used last
            _CTX_CACHE[sid] = _CTX_CACHE.pop(sid)
        return ctx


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
        self._where_cache: dict[str, dict[str, Any] | None] = {}
        self._inst_group: dict[str, str] = {}
        self._drivers: dict[str, list[str]] | None = None
        self._eps_sorted: list[Any] | None = None
        self._inst_sorted: list[Any] | None = None
        self._insts_dot_sorted: list[Any] | None = None
        self._eps_by_kind: dict[EndpointKind, list[Any]] | None = None
        self._eps_by_inst: dict[str, list[Any]] | None = None
        self._eps_by_name_lower: dict[str, list[Any]] | None = None
        self._by_path: dict[str, Any] | None = None
        self._members: dict[str, list[str]] | None = None

    # computed once per snapshot (a snapshot never changes), then reused by every query / export / impact
    def endpoints_sorted(self) -> list[Any]:
        if self._eps_sorted is None:
            self._eps_sorted = sorted(self.m.endpoints, key=lambda x: x.path)
        return self._eps_sorted

    def instances_sorted(self) -> list[Any]:
        if self._inst_sorted is None:
            self._inst_sorted = sorted(self.m.instances, key=lambda x: x.path)
        return self._inst_sorted

    def instances_dot_sorted(self) -> list[Any]:
        if self._insts_dot_sorted is None:
            self._insts_dot_sorted = sorted(self.m.instances, key=lambda x: x.path + ".")
        return self._insts_dot_sorted

    def eps_by_kind(self, kind_str: str) -> list[Any]:
        if self._eps_by_kind is None:
            by_k: dict[EndpointKind, list[Any]] = {}
            for ep in self.endpoints_sorted():
                by_k.setdefault(ep.kind, []).append(ep)
            self._eps_by_kind = by_k
        if kind_str == "signal":
            return self.endpoints_sorted()
        want = next(iter(_EP_KINDS[kind_str]))
        return self._eps_by_kind.get(want, [])

    def eps_by_inst(self) -> dict[str, list[Any]]:
        if self._eps_by_inst is None:
            by_i: dict[str, list[Any]] = {}
            for ep in self.endpoints_sorted():
                by_i.setdefault(ep.instance_id, []).append(ep)
            self._eps_by_inst = by_i
        return self._eps_by_inst

    def eps_by_name_lower(self) -> dict[str, list[Any]]:
        if self._eps_by_name_lower is None:
            by_n: dict[str, list[Any]] = {}
            for ep in self.endpoints_sorted():
                by_n.setdefault(ep.name.lower(), []).append(ep)
            self._eps_by_name_lower = by_n
        return self._eps_by_name_lower

    def group_of_inst(self, inst_id: str, fallback_path: str) -> str:
        cached = self._inst_group.get(inst_id)
        if cached is not None:
            return cached
        inst = self.inst.get(inst_id)
        g = _IDX.sub("[*]", inst.path) if inst is not None else group_of(fallback_path)
        self._inst_group[inst_id] = g
        return g

    def eps_by_path(self) -> dict[str, Any]:
        if self._by_path is None:
            self._by_path = {e.path: e for e in self.m.endpoints}
        return self._by_path

    def template_members(self) -> dict[str, list[str]]:
        """statement key -> every elaborated object it binds (model order), for the 'affected' counts."""
        if self._members is None:
            by_key: dict[str, list[str]] = {}
            for ep in self.m.endpoints:
                t = self.template_of(ep)
                if t:
                    by_key.setdefault(t["key"], []).append(ep.path)
            self._members = by_key
        return self._members

    def drivers(self) -> dict[str, list[str]]:
        """endpoint id -> the kinds of what assigns it (``always_ff``, ``always_comb``, ``assign``, ...): every
        assignment edge of the compiled model, placed in the process whose source region contains it."""
        if self._drivers is not None:
            return self._drivers
        procs: dict[str, list[tuple[int, int, str]]] = {}
        for p in self.m.processes:
            r = self.regions.get(p.region_id or "")
            if r is not None and p.kind.value != "continuous_assign":
                procs.setdefault(r.file_id, []).append((r.start_byte, r.end_byte, p.kind.value))
        proc_starts: dict[str, list[int]] = {}
        for fid, plist in procs.items():
            plist.sort(key=lambda x: (x[0], -(x[1] - x[0])))
            proc_starts[fid] = [x[0] for x in plist]
        region_kind: dict[str, str] = {}
        out: dict[str, set[str]] = {}
        for e in self.m.edges:
            if e.kind == EdgeKind.CONTINUOUS_ASSIGNMENT:
                out.setdefault(e.target_id, set()).add("assign")
            elif e.kind == EdgeKind.PROCEDURAL_ASSIGNMENT:
                rid = e.region_id
                if rid is None:
                    kind = "always"
                elif rid in region_kind:
                    kind = region_kind[rid]
                else:
                    kind = "always"
                    r = self.regions.get(rid)
                    if r is not None:   # the innermost process containing the assignment
                        plist = procs.get(r.file_id)
                        if plist:
                            idx = bisect_right(proc_starts[r.file_id], r.start_byte) - 1
                            best_span = None
                            while idx >= 0:
                                ps, pe, pk = plist[idx]
                                if r.start_byte < pe:
                                    span = pe - ps
                                    if best_span is None or span < best_span:
                                        best_span = span
                                        kind = pk
                                idx -= 1
                    region_kind[rid] = kind
                out.setdefault(e.target_id, set()).add(kind)
        self._drivers = {k: sorted(v) for k, v in out.items()}
        return self._drivers

    def where(self, region_id: str | None) -> dict[str, Any] | None:
        if not region_id:
            return None
        if region_id in self._where_cache:
            return self._where_cache[region_id]
        r = self.regions.get(region_id)
        if r is None:
            self._where_cache[region_id] = None
            return None
        f = self.files[r.file_id]
        if f.path not in self._lines:
            try:
                self._lines[f.path] = Path(f.path).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                self._lines[f.path] = []
        lines = self._lines[f.path]
        text = lines[r.start_line - 1].strip() if 0 < r.start_line <= len(lines) else ""
        res = {"key": f"{f.rel_path}:{r.start_line}:{r.start_col}", "file": f.rel_path, "line": r.start_line, "text": text}
        self._where_cache[region_id] = res
        return res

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
    ctx = _ctx_for(model)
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

    def_cache: dict[str | None, bool] = {}

    def ok_def(d: str | None) -> bool:
        if m_def is None:
            return True
        res = def_cache.get(d)
        if res is None:
            res = d is not None and m_def(d)
            def_cache[d] = res
        return res

    total = 0
    groups: dict[str, dict[str, Any]] = {}
    templates: dict[str, dict[str, Any]] = {}

    def _record_meta(grp: str, state: str, path: str, tpl: dict[str, Any] | None) -> None:
        g = groups.get(grp)
        if g is None:
            groups[grp] = {"group": grp, "count": 1, "states": {state: 1}, "paths": [path]}
        else:
            g["count"] += 1
            g["states"][state] = g["states"].get(state, 0) + 1
            if len(g["paths"]) < 200:
                g["paths"].append(path)
        if tpl is not None:
            tk = tpl["key"]
            e = templates.get(tk)
            if e is None:
                templates[tk] = {**tpl, "count": 1}
            else:
                e["count"] += 1

    if q.kind == "instance":
        for i in ctx.instances_sorted():
            if not (ok_name(i.name) and in_scope(i.path)) or not ok_def(i.definition_name):
                continue
            syn = ctx.isyn.get(i.id)
            tpl = ctx.where(syn.statement_region_id) if syn else None
            grp = group_of(i.path)
            total += 1
            _record_meta(grp, "Elaborated", i.path, tpl)
            if len(hits) < limit:
                hits.append({"path": i.path, "name": i.name, "kind": "instance", "direction": None, "width": None,
                             "definition": i.definition_name, "state": "Elaborated", "group": grp, "template": tpl})
    else:
        want = _EP_KINDS[q.kind]
        drv = ctx.drivers() if q.driver is not None else None
        inst_scope_cache: dict[str, bool] = {}
        name_literal = q.name is not None and not is_pattern(q.name)
        scope_literal = q.scope is not None and not is_pattern(q.scope)
        scope_low = q.scope.lower() if scope_literal and q.scope is not None else ""
        if name_literal and q.name is not None:
            candidates = ctx.eps_by_name_lower().get(q.name.lower(), ())
        elif q.definition or scope_literal:
            by_inst = ctx.eps_by_inst()
            cands: list[Any] = []
            for inst in ctx.instances_dot_sorted():
                if not ok_def(inst.definition_name):
                    continue
                if scope_literal:
                    ip = inst.path.lower()
                    if not (ip == scope_low or ip.startswith(scope_low + ".") or ip.startswith(scope_low + "[")
                            or scope_low.startswith(ip + ".") or scope_low.startswith(ip + "[")):
                        continue
                eps_i = by_inst.get(inst.id)
                if eps_i:
                    cands.extend(eps_i)
            candidates = cands
        else:
            candidates = ctx.eps_by_kind(q.kind)
        for ep in candidates:
            if ep.kind not in want:
                continue
            if not name_literal and not ok_name(ep.name):
                continue
            if name_literal and m_words and not all(w(ep.name) for w in m_words):
                continue
            if m_scope is not None:
                iok = inst_scope_cache.get(ep.instance_id)
                if iok is None:
                    inst_o = ctx.inst.get(ep.instance_id)
                    iok = bool(inst_o and m_scope(inst_o.path))
                    inst_scope_cache[ep.instance_id] = iok
                if not iok and not m_scope(ep.path):
                    continue
            if q.direction and (ep.direction is None or ep.direction.value != q.direction):
                continue
            if q.width is not None and ep.width != q.width:
                continue
            inst = ctx.inst.get(ep.instance_id)
            if not ok_def(inst.definition_name if inst else None):
                continue
            if q.driver is not None:
                assert drv is not None
                kinds = drv.get(ep.id, [])
                if q.driver == "none":
                    if kinds:
                        continue
                elif DRIVERS[q.driver] not in kinds:
                    continue
            st = ctx.state_of(ep)
            if q.state and st.lower() != q.state:
                continue
            grp = ctx.group_of_inst(ep.instance_id, ep.path)
            tpl = ctx.template_of(ep)
            total += 1
            _record_meta(grp, st, ep.path, tpl)
            if len(hits) < limit:
                if drv is None:
                    drv = ctx.drivers()
                kinds = drv.get(ep.id, [])
                decl = ctx.where(ep.region_id)
                hits.append({"path": ep.path, "name": ep.name, "kind": ep.kind.value.lower(),
                             "direction": ep.direction.value if ep.direction else None,
                             "width": ep.width, "range": f"[{ep.msb}:{ep.lsb}]" if ep.msb is not None and ep.lsb is not None else None,
                             "definition": inst.definition_name if inst else None, "state": st, "driver": kinds,
                             "declared": decl and {"file": decl["file"], "line": decl["line"]},
                             "group": grp, "template": tpl})
    return {"query": q.describe(), "total": total, "truncated": total > limit, "hits": hits,
            "groups": sorted(groups.values(), key=lambda g: g["group"]),
            "templates": sorted(templates.values(), key=lambda t: (t["file"], t["line"]))}


def template_impact(model: DesignModel, paths: list[str]) -> dict[str, Any]:
    """For a SELECTION of ports: which statements they come from and how many elaborated objects each statement drives."""
    ctx = _ctx_for(model)
    eps = ctx.eps_by_path()
    unknown = [p for p in paths if p not in eps]
    if unknown:
        raise SearchError(f"unknown object(s): {', '.join(unknown[:3])}")
    sel = set(paths)
    by_key = ctx.template_members()   # every elaborated object, so the 'affected' count is complete (built once)
    tpl: dict[str, dict[str, Any]] = {}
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


_COLUMNS = ("path", "name", "kind", "direction", "width", "range", "module", "state", "driver",
            "declared_file", "declared_line", "statement_file", "statement_line", "statement")


def _row(h: dict[str, Any]) -> dict[str, Any]:
    t, d = h.get("template") or {}, h.get("declared") or {}
    return {"path": h["path"], "name": h["name"], "kind": h["kind"], "direction": h.get("direction") or "",
            "width": h.get("width") if h.get("width") is not None else "", "range": h.get("range") or "",
            "module": h.get("definition") or "", "state": h["state"], "driver": " ".join(h.get("driver") or ()),
            "declared_file": d.get("file", ""), "declared_line": d.get("line", ""),
            "statement_file": t.get("file", ""), "statement_line": t.get("line", ""), "statement": t.get("text", "")}


def export_search(model: DesignModel, text: str, fmt: str = "csv", paths: list[str] | None = None) -> tuple[str, int]:
    """Every hit of ``text`` (never truncated), or only ``paths`` of it (a selection), as csv / tsv / txt / json.
    Returns (content, row count). A selected path that the query does not return is an error, not dropped."""
    import csv
    import io
    import json

    if fmt not in EXPORT_FORMATS:
        raise SearchError(f"format must be {', '.join(EXPORT_FORMATS)}, not '{fmt}'")
    r = run_search(model, text, limit=10**9)
    hits = r["hits"]
    if paths:
        by = {h["path"]: h for h in hits}
        missing = [p for p in paths if p not in by]
        if missing:
            raise SearchError(f"{len(missing)} selected object(s) are not results of this query, e.g. {missing[0]}")
        hits = [by[p] for p in dict.fromkeys(paths)]
    rows = [_row(h) for h in hits]
    if fmt == "txt":
        return "".join(x["path"] + "\n" for x in rows), len(rows)
    if fmt == "json":
        return json.dumps({"query": r["query"], "count": len(rows), "rows": rows}, indent=1) + "\n", len(rows)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=_COLUMNS, delimiter="," if fmt == "csv" else "\t", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue(), len(rows)
