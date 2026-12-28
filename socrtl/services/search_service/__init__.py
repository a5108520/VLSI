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
class _NumFilter:
    exact: int | None = None
    lo: int | None = None
    hi: int | None = None
    expr: str | None = None

    def matches(self, val: int | None) -> bool:
        if self.exact is None and self.lo is None and self.hi is None:
            return True
        if val is None:
            return False
        if self.exact is not None and val != self.exact:
            return False
        if self.lo is not None and val < self.lo:
            return False
        if self.hi is not None and val > self.hi:
            return False
        return True

    def is_set(self) -> bool:
        return self.exact is not None or self.lo is not None or self.hi is not None


@dataclass
class Query:
    kind: str = "port"
    name: str | None = None
    scope: str | None = None
    direction: str | None = None
    state: str | None = None
    width: int | None = None
    width_min: int | None = None
    width_max: int | None = None
    width_expr: str | None = None
    loads: _NumFilter = field(default_factory=_NumFilter)
    drivers: _NumFilter = field(default_factory=_NumFilter)
    definition: str | None = None
    driver: str | None = None
    words: list[str] = field(default_factory=list)
    not_names: list[str] = field(default_factory=list)
    not_scopes: list[str] = field(default_factory=list)
    not_definitions: list[str] = field(default_factory=list)
    not_directions: list[str] = field(default_factory=list)
    not_states: list[str] = field(default_factory=list)
    not_drivers: list[str] = field(default_factory=list)
    not_loads: list[_NumFilter] = field(default_factory=list)
    not_driver_counts: list[_NumFilter] = field(default_factory=list)
    not_words: list[str] = field(default_factory=list)

    def describe(self) -> str:
        w = (f"width:{self.width_expr}" if self.width_expr is not None
             else (f"width:{self.width}" if self.width is not None else None))
        ld = f"loads:{self.loads.expr}" if self.loads.expr is not None else None
        dc = f"drivers:{self.drivers.expr}" if self.drivers.expr is not None else None
        negs = [
            *(f"-name:{x}" for x in self.not_names),
            *(f"-scope:{x}" for x in self.not_scopes),
            *(f"-def:{x}" for x in self.not_definitions),
            *(f"-dir:{x}" for x in self.not_directions),
            *(f"-state:{x}" for x in self.not_states),
            *(f"-driver:{x}" for x in self.not_drivers),
            *(f"-loads:{x.expr}" for x in self.not_loads if x.expr is not None),
            *(f"-drivers:{x.expr}" for x in self.not_driver_counts if x.expr is not None),
            *(f"-{x}" for x in self.not_words),
        ]
        return " ".join(x for x in (f"kind:{self.kind}", self.name and f"name:{self.name}", self.scope and f"scope:{self.scope}",
                                    self.direction and f"dir:{self.direction}", self.state and f"state:{self.state}",
                                    w, ld, dc, self.definition and f"def:{self.definition}",
                                    self.driver and f"driver:{self.driver}", *self.words, *negs) if x)


def _split_csv(v: str, allowed: tuple[str, ...] | dict[str, Any], label: str) -> list[str]:
    parts = [p.strip().lower() for p in v.split(",")]
    if not parts or any(not p for p in parts):
        raise SearchError(f"{label} must be {', '.join(allowed)}, not '{v}'")
    bad = [p for p in parts if p not in allowed]
    if bad:
        raise SearchError(f"{label} must be {', '.join(allowed)}, not '{v}'")
    return list(dict.fromkeys(parts))


def _parse_num_filter(v: str, label: str, target: _NumFilter | None = None) -> _NumFilter:
    f = target if target is not None else _NumFilter()
    if v.isdigit():
        f.exact = int(v)
        f.expr = v if f.expr is None else f"{f.expr},{v}"
        return f
    m = re.fullmatch(r"(\d+)\.\.(\d+)", v)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if lo > hi:
            raise SearchError(f"{label} range '{v}' has min > max")
        f.lo = max(f.lo, lo) if f.lo is not None else lo
        f.hi = min(f.hi, hi) if f.hi is not None else hi
        f.expr = v if f.expr is None else f"{f.expr},{v}"
        return f
    m = re.fullmatch(r"(>=|<=|>|<)(\d+)", v)
    if m:
        op, n = m.group(1), int(m.group(2))
        if op == ">=":
            f.lo = max(f.lo, n) if f.lo is not None else n
        elif op == ">":
            f.lo = max(f.lo, n + 1) if f.lo is not None else n + 1
        elif op == "<=":
            f.hi = min(f.hi, n) if f.hi is not None else n
        elif op == "<":
            f.hi = min(f.hi, n - 1) if f.hi is not None else n - 1
        f.expr = v if f.expr is None else f"{f.expr},{v}"
        return f
    raise SearchError(f"{label} must be a number or range (e.g. 0, >1, >=8, <10, 1..10), not '{v}'")


def _parse_width(v: str, q: Query) -> None:
    tmp = _NumFilter(exact=q.width, lo=q.width_min, hi=q.width_max, expr=q.width_expr)
    _parse_num_filter(v, "width", tmp)
    q.width, q.width_min, q.width_max, q.width_expr = tmp.exact, tmp.lo, tmp.hi, tmp.expr


def _is_regex_str(t: str) -> bool:
    return t.startswith("re:") or (len(t) >= 2 and t.startswith("/") and t.endswith("/"))


def _compile_multi(expr: str, plain: str = "exact", *, is_scope: bool = False):
    if not _is_regex_str(expr) and "," in expr:
        parts = [p.strip() for p in expr.split(",") if p.strip()]
        if not parts:
            raise SearchError(f"empty pattern '{expr}'")
        ms = [scope_matcher(p) if is_scope else compile_pattern(p, plain) for p in parts]
        return lambda s: any(m(s) for m in ms)
    return scope_matcher(expr) if is_scope else compile_pattern(expr, plain)


def parse_query(text: str) -> Query:
    q = Query()
    for raw in re.findall(r'"[^"]*"|\S+', text.strip()):
        tok = raw.strip('"')
        neg = False
        if not raw.startswith('"') and len(tok) > 1 and tok[0] in ("-", "!"):
            neg = True
            tok = tok[1:]
        if tok.lower() == "unconnected":
            if neg:
                q.not_states.append("open")
            else:
                q.state = "open"
            continue
        if ":" not in tok:
            if neg:
                q.not_words.append(tok)
            else:
                q.words.append(tok)
            continue
        k, _, v = tok.partition(":")
        k = k.lower()
        if neg:
            if k == "name":
                q.not_names.append(v)
            elif k == "scope":
                q.not_scopes.append(v)
            elif k in ("def", "definition", "module"):
                q.not_definitions.append(v)
            elif k in ("dir", "direction"):
                q.not_directions.extend(_split_csv(v, ("input", "output", "inout"), "dir"))
            elif k == "state":
                q.not_states.extend(_split_csv(v, ("open", "connected", "driven", "undriven"), "state"))
            elif k in ("driver", "driven_by"):
                q.not_drivers.extend(_split_csv(v, DRIVERS, "driver"))
            elif k in ("loads", "fanout"):
                q.not_loads.append(_parse_num_filter(v, "loads"))
            elif k == "drivers":
                q.not_driver_counts.append(_parse_num_filter(v, "drivers"))
            else:
                raise SearchError(f"cannot negate filter '{k}:' (supported: -name, -scope, -def, -dir, -state, -driver, -loads, -drivers)")
            continue
        if k == "kind":
            if v not in KINDS:
                raise SearchError(f"kind must be port, net, variable, signal or instance, not '{v}'")
            q.kind = v
        elif k == "name":
            q.name = v
        elif k == "scope":
            q.scope = v
        elif k in ("dir", "direction"):
            q.direction = ",".join(_split_csv(v, ("input", "output", "inout"), "dir"))
        elif k == "state":
            q.state = ",".join(_split_csv(v, ("open", "connected", "driven", "undriven"), "state"))
        elif k == "width":
            _parse_width(v, q)
        elif k in ("loads", "fanout"):
            _parse_num_filter(v, "loads", q.loads)
        elif k == "drivers":
            _parse_num_filter(v, "drivers", q.drivers)
        elif k in ("def", "definition", "module"):
            q.definition = v
        elif k == "unconnected":
            q.state = "open"
        elif k in ("driver", "driven_by"):
            q.driver = ",".join(_split_csv(v, DRIVERS, "driver"))
        else:
            raise SearchError(f"unknown filter '{k}:' (kind, name, scope, dir, state, width, loads, drivers, def, driver)")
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
        from socrtl.model.gc_pause import paused

        self.m = model
        with paused():
            self.inst = {i.id: i for i in model.instances}
            self.files = {f.id: f for f in model.files}
            self.defs = {d.id: d for d in model.definitions}
        self._conn: dict[tuple[str, str], Any] | None = None
        self._regions: dict[str, Any] | None = None
        self._isyn: dict[str, Any] | None = None
        self._summary: dict[str, Any] | None = None
        self._lines: dict[str, list[str]] = {}
        self._where_cache: dict[str, dict[str, Any] | None] = {}
        self._key_cache: dict[str, str | None] = {}
        self._inst_group: dict[str, str] = {}
        self._drivers: dict[str, list[str]] | None = None
        self._eps_sorted: list[Any] | None = None
        self._inst_sorted: list[Any] | None = None
        self._insts_dot_sorted: list[Any] | None = None
        self._eps_by_kind: dict[EndpointKind, list[Any]] | None = None
        self._eps_by_inst: dict[str, list[Any]] | None = None
        self._eps_by_name_lower: dict[str, list[Any]] | None = None
        self._by_path: dict[str, Any] | None = None
        self._inst_by_path: dict[str, Any] | None = None
        self._members: dict[str, list[str]] | None = None
        self._inst_members: dict[str, list[str]] | None = None

    @property
    def conn(self) -> dict[tuple[str, str], Any]:
        if self._conn is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._conn = {(c.instance_id, c.port_name): c for c in self.m.port_connections}
        return self._conn

    @property
    def regions(self) -> dict[str, Any]:
        if self._regions is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._regions = {r.id: r for r in self.m.regions}
        return self._regions

    @property
    def isyn(self) -> dict[str, Any]:
        if self._isyn is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._isyn = {s.instance_id: s for s in self.m.instance_syntax}
        return self._isyn

    @property
    def summary(self) -> dict[str, Any]:
        if self._summary is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._summary = {s.endpoint_id: s for s in self.m.endpoint_summaries}
        return self._summary

    # computed once per snapshot (a snapshot never changes), then reused by every query / export / impact
    def endpoints_sorted(self) -> list[Any]:
        if self._eps_sorted is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._eps_sorted = sorted(self.m.endpoints, key=lambda x: x.path)
        return self._eps_sorted

    def instances_sorted(self) -> list[Any]:
        if self._inst_sorted is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._inst_sorted = sorted(self.m.instances, key=lambda x: x.path)
        return self._inst_sorted

    def instances_dot_sorted(self) -> list[Any]:
        if self._insts_dot_sorted is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._insts_dot_sorted = sorted(self.m.instances, key=lambda x: x.path + ".")
        return self._insts_dot_sorted

    def eps_by_kind(self, kind_str: str) -> list[Any]:
        if self._eps_by_kind is None:
            from socrtl.model.gc_pause import paused

            eps = self.endpoints_sorted()
            with paused():
                by_k: dict[EndpointKind, list[Any]] = {}
                for ep in eps:
                    k = ep.kind
                    lst = by_k.get(k)
                    if lst is None:
                        by_k[k] = [ep]
                    else:
                        lst.append(ep)
                self._eps_by_kind = by_k
        if kind_str == "signal":
            return self.endpoints_sorted()
        want = next(iter(_EP_KINDS[kind_str]))
        return self._eps_by_kind.get(want, [])

    def eps_by_inst(self) -> dict[str, list[Any]]:
        if self._eps_by_inst is None:
            from socrtl.model.gc_pause import paused

            eps = self.endpoints_sorted()
            with paused():
                by_i: dict[str, list[Any]] = {}
                for ep in eps:
                    iid = ep.instance_id
                    lst = by_i.get(iid)
                    if lst is None:
                        by_i[iid] = [ep]
                    else:
                        lst.append(ep)
                self._eps_by_inst = by_i
        return self._eps_by_inst

    def eps_by_name_lower(self) -> dict[str, list[Any]]:
        if self._eps_by_name_lower is None:
            from socrtl.model.gc_pause import paused

            eps = self.endpoints_sorted()
            with paused():
                by_n: dict[str, list[Any]] = {}
                for ep in eps:
                    nl = ep.name.lower()
                    lst = by_n.get(nl)
                    if lst is None:
                        by_n[nl] = [ep]
                    else:
                        lst.append(ep)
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
            from socrtl.model.gc_pause import paused

            with paused():
                self._by_path = {e.path: e for e in self.m.endpoints}
        return self._by_path

    def insts_by_path(self) -> dict[str, Any]:
        if self._inst_by_path is None:
            from socrtl.model.gc_pause import paused

            with paused():
                self._inst_by_path = {i.path: i for i in self.m.instances}
        return self._inst_by_path

    def inst_template_of(self, inst: Any) -> dict[str, Any] | None:
        syn = self.isyn.get(inst.id)
        return self.where(syn.statement_region_id) if syn is not None else None

    def _region_key(self, region_id: str | None) -> str | None:
        """Statement key ``rel_path:line:col`` without reading the source file from disk."""
        if not region_id:
            return None
        if region_id in self._key_cache:
            return self._key_cache[region_id]
        r = self.regions.get(region_id)
        if r is None:
            self._key_cache[region_id] = None
            return None
        f = self.files[r.file_id]
        key = f"{f.rel_path}:{r.start_line}:{r.start_col}"
        self._key_cache[region_id] = key
        return key

    def _template_key(self, ep) -> str | None:
        inst = self.inst.get(ep.instance_id)
        if inst is None:
            return None
        if ep.kind == EndpointKind.PORT and inst.parent_id is not None:
            c = self.conn.get((inst.id, ep.name))
            if c is not None and c.region_id:
                return self._region_key(c.region_id)
            syn = self.isyn.get(inst.id)
            if syn is not None:
                return self._region_key(syn.statement_region_id)
        return None

    def template_members(self) -> dict[str, list[str]]:
        """statement key -> every elaborated endpoint it binds (model order), for the 'affected' counts."""
        if self._members is None:
            from socrtl.model.gc_pause import paused

            with paused():
                by_key: dict[str, list[str]] = {}
                for ep in self.m.endpoints:
                    k = self._template_key(ep)
                    if k:
                        lst = by_key.get(k)
                        if lst is None:
                            by_key[k] = [ep.path]
                        else:
                            lst.append(ep.path)
                self._members = by_key
        return self._members

    def inst_template_members(self) -> dict[str, list[str]]:
        """statement key -> every elaborated instance created by that instantiation statement."""
        if self._inst_members is None:
            from socrtl.model.gc_pause import paused

            isyn = self.isyn
            with paused():
                by_key: dict[str, list[str]] = {}
                for inst in self.m.instances:
                    syn = isyn.get(inst.id)
                    k = self._region_key(syn.statement_region_id) if syn is not None else None
                    if k:
                        lst = by_key.get(k)
                        if lst is None:
                            by_key[k] = [inst.path]
                        else:
                            lst.append(inst.path)
                self._inst_members = by_key
        return self._inst_members

    def drivers(self) -> dict[str, list[str]]:
        """endpoint id -> the kinds of what assigns it (``always_ff``, ``always_comb``, ``assign``, ...): every
        assignment edge of the compiled model, placed in the process whose source region contains it."""
        if self._drivers is not None:
            return self._drivers
        from socrtl.model.gc_pause import paused

        regions = self.regions
        with paused():
            procs: dict[str, list[tuple[int, int, str]]] = {}
            for p in self.m.processes:
                r = regions.get(p.region_id or "")
                if r is not None and p.kind.value != "continuous_assign":
                    fid = r.file_id
                    lst = procs.get(fid)
                    item = (r.start_byte, r.end_byte, p.kind.value)
                    if lst is None:
                        procs[fid] = [item]
                    else:
                        lst.append(item)
            proc_starts: dict[str, list[int]] = {}
            proc_max_ends: dict[str, list[int]] = {}
            for fid, plist in procs.items():
                plist.sort(key=lambda x: (x[0], -(x[1] - x[0])))
                proc_starts[fid] = [x[0] for x in plist]
                max_ends: list[int] = []
                cur_max = -1
                for _, pe, _ in plist:
                    if pe > cur_max:
                        cur_max = pe
                    max_ends.append(cur_max)
                proc_max_ends[fid] = max_ends
            region_kind: dict[str, str] = {}
            out: dict[str, set[str]] = {}
            ek_cont = EdgeKind.CONTINUOUS_ASSIGNMENT
            ek_proc = EdgeKind.PROCEDURAL_ASSIGNMENT
            for e in self.m.edges:
                ek = e.kind
                if ek == ek_cont:
                    tid = e.target_id
                    s = out.get(tid)
                    if s is None:
                        out[tid] = {"assign"}
                    else:
                        s.add("assign")
                elif ek == ek_proc:
                    rid = e.region_id
                    if rid is None:
                        kind = "always"
                    elif rid in region_kind:
                        kind = region_kind[rid]
                    else:
                        kind = "always"
                        r = regions.get(rid)
                        if r is not None:   # the innermost process containing the assignment
                            plist = procs.get(r.file_id)
                            if plist:
                                idx = bisect_right(proc_starts[r.file_id], r.start_byte) - 1
                                max_ends = proc_max_ends[r.file_id]
                                best_span = None
                                sb = r.start_byte
                                while idx >= 0 and max_ends[idx] > sb:
                                    ps, pe, pk = plist[idx]
                                    if sb < pe:
                                        span = pe - ps
                                        if best_span is None or span < best_span:
                                            best_span = span
                                            kind = pk
                                    idx -= 1
                        region_kind[rid] = kind
                    tid = e.target_id
                    s = out.get(tid)
                    if s is None:
                        out[tid] = {kind}
                    else:
                        s.add(kind)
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


def _search_impl(model: DesignModel, text: str, limit: int = 3000,
                 group_filter: str | None = None) -> dict[str, Any]:
    q = parse_query(text)
    ctx = _ctx_for(model)
    hits: list[dict[str, Any]] = []
    group_matched_paths: list[str] = []
    try:
        m_name = _compile_multi(q.name) if q.name else None
        m_words = [compile_pattern(w, "substring") for w in q.words]
        m_scope = _compile_multi(q.scope, is_scope=True) if q.scope else None
        m_def = _compile_multi(q.definition) if q.definition else None
        m_not_names = [_compile_multi(x) for x in q.not_names]
        m_not_words = [compile_pattern(w, "substring") for w in q.not_words]
        m_not_scopes = [_compile_multi(x, is_scope=True) for x in q.not_scopes]
        m_not_defs = [_compile_multi(x) for x in q.not_definitions]
    except PatternError as exc:
        raise SearchError(str(exc)) from None

    dir_set = set(q.direction.split(",")) if q.direction else None
    not_dir_set = set(q.not_directions) if q.not_directions else None
    state_set = set(q.state.split(",")) if q.state else None
    not_state_set = set(q.not_states) if q.not_states else None
    drv_list = q.driver.split(",") if q.driver else None
    not_drv_list = q.not_drivers if q.not_drivers else None
    has_loads_filter = q.loads.is_set() or bool(q.not_loads)
    has_drivers_filter = q.drivers.is_set() or bool(q.not_driver_counts)

    def ok_name(name: str) -> bool:
        if m_name is not None and not m_name(name):
            return False
        if m_words and not all(w(name) for w in m_words):
            return False
        if m_not_names and any(m(name) for m in m_not_names):
            return False
        if m_not_words and any(w(name) for w in m_not_words):
            return False
        return True

    def in_scope(path: str) -> bool:
        if m_scope is not None and not m_scope(path):
            return False
        if m_not_scopes and any(m(path) for m in m_not_scopes):
            return False
        return True

    def_cache: dict[str | None, bool] = {}

    def ok_def(d: str | None) -> bool:
        if m_def is None and not m_not_defs:
            return True
        res = def_cache.get(d)
        if res is None:
            res = True
            if m_def is not None:
                res = d is not None and m_def(d)
            if res and m_not_defs and d is not None:
                res = not any(m(d) for m in m_not_defs)
            def_cache[d] = res
        return res

    def _drv_matches(want_drv: str, kinds: list[str]) -> bool:
        return (not kinds) if want_drv == "none" else (DRIVERS[want_drv] in kinds)

    def ok_width(w: int | None) -> bool:
        if q.width is not None:
            return w == q.width
        if q.width_min is not None or q.width_max is not None:
            if w is None:
                return False
            if q.width_min is not None and w < q.width_min:
                return False
            if q.width_max is not None and w > q.width_max:
                return False
        return True

    def ok_counts(n_loads: int, n_drivers: int) -> bool:
        if q.loads.is_set() and not q.loads.matches(n_loads):
            return False
        if q.not_loads and any(nf.matches(n_loads) for nf in q.not_loads):
            return False
        if q.drivers.is_set() and not q.drivers.matches(n_drivers):
            return False
        if q.not_driver_counts and any(nf.matches(n_drivers) for nf in q.not_driver_counts):
            return False
        return True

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
        if not (has_loads_filter or has_drivers_filter):
            for i in ctx.instances_sorted():
                if not (ok_name(i.name) and in_scope(i.path)) or not ok_def(i.definition_name):
                    continue
                grp = group_of(i.path)
                if group_filter is not None:
                    if grp == group_filter:
                        group_matched_paths.append(i.path)
                    continue
                tpl = ctx.inst_template_of(i)
                total += 1
                _record_meta(grp, "Elaborated", i.path, tpl)
                if len(hits) < limit:
                    hits.append({"path": i.path, "name": i.name, "kind": "instance", "direction": None, "width": None,
                                 "definition": i.definition_name, "state": "Elaborated", "group": grp, "template": tpl})
    else:
        want = _EP_KINDS[q.kind]
        drv = ctx.drivers() if (drv_list is not None or not_drv_list is not None) else None
        inst_scope_cache: dict[str, bool] = {}
        inst_not_scope_cache: dict[str, bool] = {}
        name_literal = q.name is not None and not is_pattern(q.name) and "," not in q.name
        scope_literal = q.scope is not None and not is_pattern(q.scope) and "," not in q.scope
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
            if group_filter is not None:
                grp = ctx.group_of_inst(ep.instance_id, ep.path)
                if grp != group_filter:
                    continue
            if not name_literal:
                if not ok_name(ep.name):
                    continue
            else:
                if (m_words and not all(w(ep.name) for w in m_words)) or (
                        m_not_names and any(m(ep.name) for m in m_not_names)) or (
                        m_not_words and any(w(ep.name) for w in m_not_words)):
                    continue
            if m_scope is not None:
                iok = inst_scope_cache.get(ep.instance_id)
                if iok is None:
                    inst_o = ctx.inst.get(ep.instance_id)
                    iok = bool(inst_o and m_scope(inst_o.path))
                    inst_scope_cache[ep.instance_id] = iok
                if not iok and not m_scope(ep.path):
                    continue
            if m_not_scopes:
                ibad = inst_not_scope_cache.get(ep.instance_id)
                if ibad is None:
                    inst_o = ctx.inst.get(ep.instance_id)
                    ibad = bool(inst_o and any(m(inst_o.path) for m in m_not_scopes))
                    inst_not_scope_cache[ep.instance_id] = ibad
                if ibad or any(m(ep.path) for m in m_not_scopes):
                    continue
            if dir_set is not None and (ep.direction is None or ep.direction.value not in dir_set):
                continue
            if not_dir_set is not None and ep.direction is not None and ep.direction.value in not_dir_set:
                continue
            if not ok_width(ep.width):
                continue
            s_ep = ctx.summary.get(ep.id)
            n_loads = s_ep.out_edges if s_ep is not None else 0
            n_drivers = s_ep.in_edges if s_ep is not None else 0
            if (has_loads_filter or has_drivers_filter) and not ok_counts(n_loads, n_drivers):
                continue
            inst = ctx.inst.get(ep.instance_id)
            if not ok_def(inst.definition_name if inst else None):
                continue
            if drv_list is not None or not_drv_list is not None:
                assert drv is not None
                kinds = drv.get(ep.id, [])
                if drv_list is not None and not any(_drv_matches(d, kinds) for d in drv_list):
                    continue
                if not_drv_list is not None and any(_drv_matches(d, kinds) for d in not_drv_list):
                    continue
            st = ctx.state_of(ep)
            st_low = st.lower()
            if state_set is not None and st_low not in state_set:
                continue
            if not_state_set is not None and st_low in not_state_set:
                continue
            if group_filter is not None:
                group_matched_paths.append(ep.path)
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
                             "drivers": n_drivers, "loads": n_loads,
                             "declared": decl and {"file": decl["file"], "line": decl["line"]},
                             "group": grp, "template": tpl})
    if group_filter is not None:
        return {"query": q.describe(), "group": group_filter, "count": len(group_matched_paths),
                "paths": group_matched_paths}
    group_rows = []
    for g in sorted(groups.values(), key=lambda g: g["group"]):
        g["paths_truncated"] = g["count"] > len(g["paths"])
        group_rows.append(g)
    return {"query": q.describe(), "total": total, "truncated": total > limit, "hits": hits,
            "groups": group_rows,
            "templates": sorted(templates.values(), key=lambda t: (t["file"], t["line"]))}


def run_search(model: DesignModel, text: str, limit: int = 3000) -> dict[str, Any]:
    return _search_impl(model, text, limit=limit)


def group_paths(model: DesignModel, text: str, group: str) -> dict[str, Any]:
    """Return EVERY path matching ``text`` that belongs to hierarchy ``group`` (never capped at 200)."""
    return _search_impl(model, text, limit=0, group_filter=group)


def template_impact(model: DesignModel, paths: list[str]) -> dict[str, Any]:
    """For a SELECTION of ports/endpoints or instances: which RTL statements they come from and how many elaborated
    objects each statement drives."""
    ctx = _ctx_for(model)
    eps = ctx.eps_by_path()
    insts = ctx.insts_by_path()
    unknown = [p for p in paths if p not in eps and p not in insts]
    if unknown:
        raise SearchError(f"unknown object(s): {', '.join(unknown[:3])}")
    sel = set(paths)
    ep_paths = [p for p in paths if p in eps]
    inst_paths = [p for p in paths if p not in eps and p in insts]
    by_key = ctx.template_members() if ep_paths else {}
    inst_by_key = ctx.inst_template_members() if inst_paths else {}
    tpl: dict[str, tuple[dict[str, Any], list[str]]] = {}
    no_template: list[str] = []
    for p in ep_paths:
        t = ctx.template_of(eps[p])
        if t:
            tpl[t["key"]] = (t, by_key.get(t["key"], []))
        elif len(no_template) < 20:
            no_template.append(p)
    for p in inst_paths:
        t = ctx.inst_template_of(insts[p])
        if t:
            tpl[t["key"]] = (t, inst_by_key.get(t["key"], []))
        elif len(no_template) < 20:
            no_template.append(p)
    rows = []
    for key, (t, affected) in sorted(tpl.items()):
        chosen = [a for a in affected if a in sel]
        rows.append({**t, "selected": len(chosen), "affected": len(affected), "shared": len(affected) > len(chosen),
                     "unselected_sample": [a for a in affected if a not in sel][:8]})
    return {"selected": len(sel), "templates": rows, "any_shared": any(r["shared"] for r in rows),
            "no_template": no_template}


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
