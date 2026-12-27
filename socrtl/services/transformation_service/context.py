"""Planning context: the single place that reads source, checks edit policy and collects edits.

Every precondition is *recorded* (pass or fail) so a rejected plan explains itself and an
accepted plan documents what was verified. A failed precondition aborts that operation.
"""

from __future__ import annotations

import difflib
import hashlib
import os
import re
import weakref
from bisect import bisect_left
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Generic, TypeVar

from socrtl.model.schema import (
    Definition,
    DefinitionKind,
    DefinitionSyntax,
    DesignModel,
    Endpoint,
    EndpointKind,
    Instance,
    InstanceSyntax,
    Language,
    PortConnection,
    PortDirection,
    SourceFile,
    SourceOrigin,
)
from socrtl.source.patch_engine import FileCreate, TextEdit, sha256_bytes
from socrtl.source.source_map import SourceMap

from .models import Precondition

_T = TypeVar("_T")
_SMALL_SEQ = 512
_MODEL_CACHE: dict[int, dict[str, Any]] = {}


def _model_cache(model: DesignModel) -> dict[str, Any]:
    key = id(model)
    c = _MODEL_CACHE.get(key)
    if c is None:
        c = {}
        _MODEL_CACHE[key] = c
        weakref.finalize(model, _MODEL_CACHE.pop, key, None)
    return c


class _IdKeySeq:
    __slots__ = ("seq",)

    def __init__(self, seq: tuple[Any, ...]) -> None:
        self.seq = seq

    def __len__(self) -> int:
        return len(self.seq)

    def __getitem__(self, i: int) -> str:
        return self.seq[i].id


def _is_sorted_by_id(model: DesignModel, name: str, seq: tuple[Any, ...]) -> bool:
    cache = _model_cache(model)
    key = f"sorted:{name}"
    val = cache.get(key)
    if val is not None:
        return val
    ok = True
    prev = ""
    for item in seq:
        cur = item.id
        if cur < prev:
            ok = False
            break
        prev = cur
    cache[key] = ok
    return ok


class _SortedIdMapping(Mapping[str, _T], Generic[_T]):
    """Read-only O(log N) mapping over a ``DesignModel`` tuple sorted by ``.id``.

    Avoids materializing multi-million-entry Python dicts (expressions, regions,
    port_connections, endpoints) when an edit only inspects a handful of objects.
    Transparently falls back to a lazy dict for small tuples, unsorted hand-built
    test models, or full iteration.
    """

    __slots__ = ("_model", "_name", "_seq", "_keys", "_id_prefix", "_attr", "_dict")

    def __init__(self, model: DesignModel, name: str, seq: tuple[_T, ...],
                 *, id_prefix: str = "", attr: str = "id") -> None:
        self._model = model
        self._name = name
        self._seq = seq
        self._keys = _IdKeySeq(seq)
        self._id_prefix = id_prefix
        self._attr = attr
        self._dict: dict[str, _T] | None = (
            {getattr(x, attr): x for x in seq} if len(seq) <= _SMALL_SEQ else None
        )

    def _materialize(self) -> dict[str, _T]:
        d = self._dict
        if d is None:
            attr = self._attr
            d = {getattr(x, attr): x for x in self._seq}
            self._dict = d
        return d

    def get(self, key: str, default: Any = None) -> Any:
        d = self._dict
        if d is not None:
            return d.get(key, default)
        if not isinstance(key, str):
            return default
        target = self._id_prefix + key if self._id_prefix else key
        seq = self._seq
        idx = bisect_left(self._keys, target)
        if idx < len(seq):
            item = seq[idx]
            if item.id == target and (not self._id_prefix or getattr(item, self._attr) == key):
                return item
        if _is_sorted_by_id(self._model, self._name, seq):
            return default
        return self._materialize().get(key, default)

    def __getitem__(self, key: str) -> _T:
        val = self.get(key, _MISSING)
        if val is _MISSING:
            raise KeyError(key)
        return val

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and self.get(key, _MISSING) is not _MISSING

    def __iter__(self) -> Iterator[str]:
        return iter(self._materialize())

    def __len__(self) -> int:
        if self._dict is not None:
            return len(self._dict)
        return len(self._seq) if not self._id_prefix else len(self._materialize())


_MISSING = object()


class _ScopeTaken:
    """Membership-checkable set of names already taken in a parent instance scope.

    Checks ``inst_by_path`` and ``ep_by_path`` in O(log N) instead of scanning all
    instances and endpoints of the entire SoC.
    """

    __slots__ = ("_ctx", "_prefix", "_extra")

    def __init__(self, ctx: PlanContext, scope_path: str) -> None:
        self._ctx = ctx
        self._prefix = scope_path + "."
        self._extra: set[str] = set()

    def add(self, name: str) -> None:
        self._extra.add(name)

    def __contains__(self, name: object) -> bool:
        if not isinstance(name, str):
            return False
        if name in self._extra:
            return True
        full = self._prefix + name
        return full in self._ctx.inst_by_path or full in self._ctx.ep_by_path

# IEEE 1800-2017 reserved words: a new identifier must not collide with one.
SV_KEYWORDS = frozenset("""
accept_on alias always always_comb always_ff always_latch and assert assign assume automatic before
begin bind bins binsof bit break buf bufif0 bufif1 byte case casex casez cell chandle checker class
clocking cmos config const constraint context continue cover covergroup coverpoint cross deassign
default defparam design disable dist do edge else end endcase endchecker endclass endclocking
endconfig endfunction endgenerate endgroup endinterface endmodule endpackage endprimitive
endprogram endproperty endsequence endspecify endtable endtask enum event eventually expect export
extends extern final first_match for force foreach forever fork forkjoin function generate genvar
global highz0 highz1 if iff ifnone ignore_bins illegal_bins implements implies import incdir
include initial inout input inside instance int integer interconnect interface intersect join
join_any join_none large let liblist library local localparam logic longint macromodule matches
medium modport module nand negedge nettype new nexttime nmos nor noshowcancelled not notif0 notif1
null or output package packed parameter pmos posedge primitive priority program property protected
pull0 pull1 pulldown pullup pulsestyle_ondetect pulsestyle_onevent pure rand randc randcase
randsequence rcmos real realtime ref reg reject_on release repeat restrict return rnmos rpmos rtran
rtranif0 rtranif1 s_always s_eventually s_nexttime s_until s_until_with scalared sequence shortint
shortreal showcancelled signed small soft solve specify specparam static string strong strong0
strong1 struct super supply0 supply1 sync_accept_on sync_reject_on table tagged task this
throughout time timeprecision timeunit tran tranif0 tranif1 tri tri0 tri1 triand trior trireg type
typedef union unique unique0 unsigned until until_with untyped use uwire var vectored virtual void
wait wait_order wand weak weak0 weak1 while wildcard wire with within wor xnor xor
""".split())

# IEEE 1076-2008 reserved words (VHDL identifiers are case-insensitive)
VHDL_KEYWORDS = frozenset("""
abs access after alias all and architecture array assert assume assume_guarantee attribute begin block body buffer bus
case component configuration constant context cover default disconnect downto else elsif end entity exit fairness file
for force function generate generic group guarded if impure in inertial inout is label library linkage literal loop map
mod nand new next nor not null of on open or others out package parameter port postponed procedure process property
protected pure range record register reject release rem report restrict restrict_guarantee return rol ror select
sequence severity shared signal sla sll sra srl strong subtype then to transport type unaffected units until use
variable vmode vprop vunit wait when while with xnor xor
""".split())

# what the VHDL planners support (the other operations edit SystemVerilog text only)
VHDL_OPERATIONS = "add / remove port, add / remove / rename signal, connect / reconnect / disconnect (also in bulk)"

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_VHDL_IDENT = re.compile(r"^[A-Za-z](?:_?[A-Za-z0-9])*$")
_TYPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(::[A-Za-z_][A-Za-z0-9_$]*)?(\s+(signed|unsigned))?$")


class Reject(Exception):
    """A precondition failed: the current operation cannot be planned."""


@dataclass
class PlanContext:
    model: DesignModel
    root: Path | None = None
    project: object | None = None  # ResolvedProject (manifest path, IP catalogs)
    catalog: object | None = None  # IPCatalog override
    progress: Callable[[str], None] | None = None
    _smap: SourceMap | None = field(default=None, init=False, repr=False)
    _summary_cache: dict | None = field(default=None, init=False, repr=False)
    _disk_sha: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    edits: list[TextEdit] = field(default_factory=list)
    creates: list[FileCreate] = field(default_factory=list)
    preconditions: list[Precondition] = field(default_factory=list)
    affected: list[str] = field(default_factory=list)
    expectations: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    _bytes: dict[str, bytes] = field(default_factory=dict)
    # names introduced earlier in THIS plan, per definition id (so two operations cannot add the same name)
    pending_names: dict[str, set[str]] = field(default_factory=dict)
    # port-list insertions already planned per definition id: later add_port calls extend them
    port_appends: dict[str, dict] = field(default_factory=dict)
    # connection-list appends already planned per instance id (same reason: one anchor, one edit)
    inst_appends: dict[str, dict] = field(default_factory=dict)
    # PROMOTE_THROUGH_PORTS records for the plan report
    promotions: list[dict] = field(default_factory=list)
    # signals / ports that an EARLIER operation of this plan creates: later operations may refer to them
    pending_signals: dict[str, dict[str, int]] = field(default_factory=dict)  # definition id -> name -> width
    pending_ports: dict[str, dict[str, tuple[str, int]]] = field(default_factory=dict)  # -> name -> (dir, width)
    project_edited: bool = False  # an add_ip of this plan already edited project.yaml
    report_extra: dict[str, list] = field(default_factory=dict)  # extra sections of plan.report
    driven_pending: set[str] = field(default_factory=set)  # nets an earlier operation of this plan will drive
    # instances whose shared (generate/array) template this plan edits ON PURPOSE for all of them (bulk_connect)
    shared_ok: set[str] = field(default_factory=set)
    # promote_through_ports routes already built by this plan: (endpoint id, source text, instance id) -> kind
    routes: set[tuple[str, str, str, str]] = field(default_factory=set)
    # VHDL packages a context clause of THIS plan already makes visible, per definition id
    vhdl_context: dict[str, set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        m = self.model
        self.files = {f.id: f for f in m.files}
        self._files_by_rel = {f.rel_path: f for f in m.files}
        self.def_by_name = {d.name: d for d in m.definitions}
        self.def_by_id = {d.id: d for d in m.definitions}
        self.dsyntax = {d.definition_id: d for d in m.definition_syntax}
        self.regions: Mapping[str, Any] = _SortedIdMapping(m, "regions", m.regions)
        self.inst_by_id: Mapping[str, Instance] = _SortedIdMapping(m, "instances", m.instances)
        self.inst_by_path: Mapping[str, Instance] = _SortedIdMapping(
            m, "instances", m.instances, id_prefix="inst:", attr="path")
        self.ep_by_id: Mapping[str, Endpoint] = _SortedIdMapping(m, "endpoints", m.endpoints)
        self.ep_by_path: Mapping[str, Endpoint] = _SortedIdMapping(
            m, "endpoints", m.endpoints, id_prefix="ep:", attr="path")
        self.isyntax: Mapping[str, InstanceSyntax] = _SortedIdMapping(
            m, "instance_syntax", m.instance_syntax, attr="instance_id")
        self.conn: Mapping[str, PortConnection] = _SortedIdMapping(
            m, "port_connections", m.port_connections)
        self.expr: Mapping[str, Any] = _SortedIdMapping(m, "expressions", m.expressions)

    @property
    def smap(self) -> SourceMap:
        if self._smap is None:
            self._smap = SourceMap(self.model, self.root)
        return self._smap

    @property
    def summary(self) -> dict[str, Any]:
        if self._summary_cache is None:
            self._summary_cache = {s.endpoint_id: s for s in self.model.endpoint_summaries}
        return self._summary_cache

    def say(self, message: str) -> None:
        if self.progress is not None:
            self.progress(message)

    def _inst_indexes(self) -> tuple[dict[str | None, list[Instance]], dict[str, list[Instance]]]:
        cache = _model_cache(self.model)
        idx = cache.get("inst_indexes")
        if idx is None:
            by_parent: dict[str | None, list[Instance]] = {}
            by_def: dict[str, list[Instance]] = {}
            for i in self.model.instances:
                by_parent.setdefault(i.parent_id, []).append(i)
                by_def.setdefault(i.definition_id, []).append(i)
            for lst in by_parent.values():
                lst.sort(key=lambda x: x.path)
            for lst in by_def.values():
                lst.sort(key=lambda x: x.path)
            idx = (by_parent, by_def)
            cache["inst_indexes"] = idx
        return idx

    def children_of(self, parent_id: str) -> list[Instance]:
        by_parent, _ = self._inst_indexes()
        return list(by_parent.get(parent_id, ()))

    def conns_of(self, inst_id: str) -> list[PortConnection]:
        """All ``PortConnection`` records of one instance in O(log N + K) when sorted by id."""
        conns = self.model.port_connections
        if len(conns) > _SMALL_SEQ and _is_sorted_by_id(self.model, "port_connections", conns):
            prefix = f"{inst_id}/conn:"
            idx = bisect_left(_IdKeySeq(conns), prefix)
            out: list[PortConnection] = []
            n = len(conns)
            while idx < n and conns[idx].id.startswith(prefix):
                if conns[idx].instance_id == inst_id:
                    out.append(conns[idx])
                idx += 1
            return out
        return [c for c in conns if c.instance_id == inst_id]

    def scope_taken(self, scope_path: str) -> _ScopeTaken:
        return _ScopeTaken(self, scope_path)

    def hier_refs_into(self, prefix: str) -> list[str]:
        """Hierarchical references pointing into ``prefix`` from modules defined outside it."""
        cache = _model_cache(self.model)
        hrefs = cache.get("hier_refs")
        if hrefs is None:
            hrefs = tuple(r for r in self.model.references if r.hierarchical)
            cache["hier_refs"] = hrefs
        if not hrefs:
            return []
        dot = prefix + "."
        cand = [r for r in hrefs if r.endpoint_path == prefix or r.endpoint_path.startswith(dot)]
        if not cand:
            return []
        insts = self.model.instances
        if len(insts) > _SMALL_SEQ and _is_sorted_by_id(self.model, "instances", insts):
            keys = _IdKeySeq(insts)
            lo = bisect_left(keys, "inst:" + prefix)
            defs_in: set[str] = set()
            n = len(insts)
            while lo < n:
                p = insts[lo].path
                if p == prefix or p.startswith(dot):
                    defs_in.add(insts[lo].definition_id)
                elif p > dot and not p.startswith(prefix):
                    break
                lo += 1
        else:
            defs_in = {i.definition_id for i in insts if i.path == prefix or i.path.startswith(dot)}
        return [f"{r.endpoint_path} is referenced hierarchically from module {self.def_by_id[r.definition_id].name}"
                for r in cand if r.definition_id not in defs_in]

    # ------------------------------------------------------------ preconditions
    def check(self, pid: str, description: str, ok: bool, detail: str = "") -> None:
        self.preconditions.append(Precondition(id=pid, description=description, ok=ok, detail=detail))
        if not ok:
            raise Reject(f"{description}: {detail}" if detail else description)

    def suggest(self, key: str, universe: list[str]) -> str:
        close = difflib.get_close_matches(key, universe, n=3, cutoff=0.6)
        return f" Did you mean: {', '.join(close)}?" if close else ""

    def valid_new_name(self, name: str, taken: set[str], what: str, vhdl: bool = False) -> None:
        if vhdl:
            self.check("name-syntax", f"'{name}' is a legal VHDL {what} identifier", bool(_VHDL_IDENT.match(name)),
                       f"'{name}' is not a basic VHDL identifier (a letter first; letters, digits, single '_' between them)")
            self.check("name-keyword", f"'{name}' is not a VHDL reserved word", name.lower() not in VHDL_KEYWORDS,
                       f"'{name}' is reserved")
            self.check("name-unique", f"'{name}' is not already used in the entity / architecture",
                       name.lower() not in {t.lower() for t in taken}, f"'{name}' already exists (VHDL names ignore case)")
            return
        self.check("name-syntax", f"'{name}' is a legal {what} identifier",
                   bool(_IDENT.match(name)), f"'{name}' is not a plain identifier")
        self.check("name-keyword", f"'{name}' is not a SystemVerilog keyword",
                   name not in SV_KEYWORDS, f"'{name}' is reserved")
        self.check("name-unique", f"'{name}' is not already used in the module",
                   name not in taken, f"'{name}' already exists")

    def valid_type(self, type_text: str) -> None:
        self.check("type-syntax", f"type '{type_text}' is a simple data type",
                   bool(_TYPE.match(type_text.strip())),
                   "only simple types (logic, wire, reg, bit, a typedef name, optional signed/unsigned)")

    # --------------------------------------------------------------- objects
    def definition(self, name: str, vhdl: bool = False) -> Definition:
        """The module to edit. ``vhdl``: the operation also edits VHDL entities (see VHDL_OPERATIONS)."""
        d = self.def_by_name.get(name)
        if d is None and vhdl:  # VHDL names ignore case
            d = next((x for x in self.model.definitions if x.kind == DefinitionKind.VHDL_ENTITY
                      and x.name.lower() == name.lower()), None)
        self.check("definition-exists", f"module '{name}' exists", d is not None,
                   "" if d is not None else f"unknown module '{name}'.{self.suggest(name, sorted(self.def_by_name))}")
        assert d is not None
        if d.kind == DefinitionKind.VHDL_ENTITY:
            self.check("definition-kind", f"'{name}' can be edited by this operation", vhdl,
                       f"'{name}' is a VHDL entity: VHDL supports {VHDL_OPERATIONS}; edit the file for the rest")
        else:
            self.check("definition-kind", f"'{name}' is a module", d.kind == DefinitionKind.SV_MODULE,
                       f"'{name}' is a {d.kind.value}; only SystemVerilog modules and VHDL entities can be edited")
        self.check("definition-elaborated", f"module '{name}' is part of the elaborated design",
                   d.elaborated, "the module is not reachable from the top; its ports/signals are unknown")
        return d

    def def_syntax(self, d: Definition) -> DefinitionSyntax:
        s = self.dsyntax.get(d.id)
        self.check("definition-syntax", f"source anchors for '{d.name}' are available", s is not None,
                   "no syntax anchors (definition comes from an unsupported construct)")
        assert s is not None
        return s

    def instances_of(self, d: Definition) -> list[Instance]:
        _, by_def = self._inst_indexes()
        return list(by_def.get(d.id, ()))

    def lookup_endpoint(self, path: str) -> Endpoint | None:
        """An endpoint of the design, or a stand-in for a signal/port that an earlier operation of this
        plan declares (so `add_signal` + `connect` can be one atomic plan)."""
        e = self.ep_by_path.get(path)
        if e is not None:
            return e
        inst_path, _, name = path.rpartition(".")
        inst = self.inst_by_path.get(inst_path)
        if inst is None:
            return None
        w = self.pending_signals.get(inst.definition_id, {}).get(name)
        if w is not None:
            return Endpoint(id=f"ep:pending:{path}", instance_id=inst.id, kind=EndpointKind.NET, name=name,
                            path=path, width=w, msb=w - 1, lsb=0)
        p = self.pending_ports.get(inst.definition_id, {}).get(name)
        if p is not None:
            return Endpoint(id=f"ep:pending:{path}", instance_id=inst.id, kind=EndpointKind.PORT, name=name,
                            path=path, direction=PortDirection(p[0]), width=p[1], msb=p[1] - 1, lsb=0)
        return None

    def endpoint(self, path: str, what: str = "endpoint") -> Endpoint:
        e = self.lookup_endpoint(path)
        self.check("endpoint-exists", f"{what} '{path}' exists", e is not None,
                   "" if e is not None else f"unknown {what} '{path}'.{self.suggest(path, sorted(self.ep_by_path))}")
        assert e is not None
        return e

    def instance_syntax(self, inst: Instance, vhdl: bool = False) -> InstanceSyntax:
        """``vhdl``: the operation can also edit a VHDL instantiation (a port map)."""
        if self.vhdl_inst(inst):
            self.check("instance-language", f"the instantiation of '{inst.path}' can be edited by this operation", vhdl,
                       f"{inst.path} is instantiated in VHDL: VHDL supports {VHDL_OPERATIONS}; edit the file for the rest")
        s = self.isyntax.get(inst.id)
        self.check("instance-syntax", f"source anchors for instance '{inst.path}' are available",
                   s is not None, "the instantiation's syntax is unavailable"
                   + (" (VHDL: a partial association `p(0) => x` is not edited)" if self.vhdl_inst(inst) else ""))
        assert s is not None
        return s

    def is_vhdl(self, d: Definition) -> bool:
        return d.kind == DefinitionKind.VHDL_ENTITY

    def vhdl_inst(self, inst: Instance) -> bool:
        """The instantiation statement of ``inst`` is VHDL text (its parent is a VHDL entity)."""
        p = self.inst_by_id.get(inst.parent_id or "")
        return p is not None and self.is_vhdl(self.def_by_id[p.definition_id])

    # ------------------------------------------------------------ source access
    def span(self, region_id: str | None, what: str) -> tuple[str, int, int]:
        self.check("region-known", f"source location of {what} is known", region_id is not None,
                   f"no source region for {what}")
        r = self.regions[region_id]  # type: ignore[index]
        rel = self.files[r.file_id].rel_path
        self.check("inside-project", f"{what} is in a file under the project root",
                   not Path(rel).is_absolute(),
                   f"{rel} is outside the project root: changes are only generated for the project's own tree")
        return rel, r.start_byte, r.end_byte

    def path_of(self, f: SourceFile) -> Path:
        if self.root is not None and not Path(f.rel_path).is_absolute():
            return Path(self.root).resolve() / f.rel_path
        return Path(f.path)

    def _resolve_region_id(self, object_or_region: str) -> str | None:
        if object_or_region in self.regions:
            return object_or_region
        d = self.def_by_id.get(object_or_region)
        if d is not None:
            return d.region_id
        inst = self.inst_by_id.get(object_or_region)
        if inst is not None:
            return inst.region_id
        c = self.conn.get(object_or_region)
        if c is not None:
            return c.region_id
        x = self.expr.get(object_or_region)
        if x is not None:
            return x.region_id
        for coll in (self.model.ports, self.model.parameters, self.model.signals,
                     self.model.processes, self.model.diagnostics):
            for obj in coll:
                if obj.id == object_or_region:
                    return obj.region_id
        return None

    def _sharers_of_region(self, rid: str, file_id: str) -> set[str]:
        """Instances whose ``region_id`` or ``port_connection.region_id`` equals ``rid``.

        In pure-SV designs, any instantiation or port-connection in DIRECT file ``file_id``
        belongs to a child of a module defined in ``file_id``, avoiding a full-chip scan of
        millions of port connections.
        """
        has_vhdl = any(d.language == Language.VHDL for d in self.model.definitions)
        if not has_vhdl:
            parent_defs = {
                d.id for d in self.model.definitions
                if d.region_id is not None and (dr := self.regions.get(d.region_id)) is not None
                and dr.file_id == file_id
            }
            if parent_defs:
                by_parent, by_def = self._inst_indexes()
                out: set[str] = set()
                for did in parent_defs:
                    for pinst in by_def.get(did, ()):
                        for child in by_parent.get(pinst.id, ()):
                            if child.region_id == rid:
                                out.add(child.id)
                            for pc in self.conns_of(child.id):
                                if pc.region_id == rid:
                                    out.add(pc.instance_id)
                return out
        out = {inst.id for inst in self.model.instances if inst.region_id == rid}
        for pc in self.model.port_connections:
            if pc.region_id == rid:
                out.add(pc.instance_id)
        return out

    def editable(self, object_or_region: str | None, what: str) -> None:
        self.check("region-known", f"source location of {what} is known", object_or_region is not None,
                   f"no source region for {what}")
        assert object_or_region is not None
        rid = self._resolve_region_id(object_or_region)
        if rid is None or rid not in self.regions:
            self.check("editable", f"{what} may be edited", False, f"{what} cannot be edited: NO_REGION")
            return
        r = self.regions[rid]
        f = self.files[r.file_id]
        reasons: list[str] = []
        if r.origin != SourceOrigin.DIRECT_SOURCE:
            reasons.append(f"ORIGIN_NOT_DIRECT:{r.origin.value}")
        p = self.path_of(f)
        if not p.is_file():
            reasons.append("FILE_MISSING")
        else:
            if not f.writable or not os.access(p, os.W_OK):
                reasons.append("FILE_NOT_WRITABLE")
            disk_sha = self._disk_sha.get(f.rel_path)
            if disk_sha is None:
                data = p.read_bytes()
                self._bytes.setdefault(f.rel_path, data)
                disk_sha = hashlib.sha256(data).hexdigest()
                self._disk_sha[f.rel_path] = disk_sha
            if disk_sha != f.sha256:
                reasons.append("HASH_MISMATCH")
        if not f.bytes_match_compiler_text:
            reasons.append("COMPILER_TEXT_MISMATCH")
        sharers = self._sharers_of_region(rid, r.file_id)
        if len(sharers) > 1:
            reasons.append("AMBIGUOUS_LOCATION")
        ok = not reasons
        if not ok and set(reasons) == {"AMBIGUOUS_LOCATION"} and self.shared_ok:
            # a shared template (generate/array) may be edited when the plan covers EVERY instance that shares it
            ok = sharers <= self.shared_ok
        self.check("editable", f"{what} may be edited", ok,
                   "" if ok else f"{what} cannot be edited: {', '.join(reasons)}")

    def read(self, rel: str) -> bytes:
        """A compiled source file, or (project.yaml ...) another file of the project tree."""
        if rel not in self._bytes:
            f = self._files_by_rel.get(rel)
            if f is not None:
                self._bytes[rel] = self.path_of(f).read_bytes()
            else:
                self._bytes[rel] = self.tree_path(rel).read_bytes()
        return self._bytes[rel]

    def tree_path(self, rel: str) -> Path:
        base = self.root if self.root is not None else Path(self.model.project.root_dir)
        return Path(base) / rel

    def exists(self, rel: str) -> bool:
        return self.tree_path(rel).exists() or rel in {c.file for c in self.creates}

    def add_create(self, rel: str, content: str, reason: str) -> None:
        self.creates.append(FileCreate(file=rel, content=content, reason=reason))

    def text(self, region_id: str | None, what: str) -> str:
        rel, s, e = self.span(region_id, what)
        return self.read(rel)[s:e].decode("utf-8", "replace")

    def sha(self, rel: str) -> str:
        f = self._files_by_rel.get(rel)
        return f.sha256 if f is not None else sha256_bytes(self.read(rel))

    def replace_edit_text(self, index: int, text: str) -> None:
        self.edits[index] = self.edits[index].model_copy(update={"replacement": text})

    def replace_file_text(self, rel: str, old: str, new: str, reason: str) -> None:
        """One edit that turns ``old`` into ``new`` (common prefix/suffix kept): for files changed in
        several places by a pipeline of text transforms, where per-transform offsets would collide."""
        if old == new:
            return
        a = 0
        n = min(len(old), len(new))
        while a < n and old[a] == new[a]:
            a += 1
        b = 0
        while b < n - a and old[len(old) - 1 - b] == new[len(new) - 1 - b]:
            b += 1
        start = len(old[:a].encode("utf-8"))
        end = len(old.encode("utf-8")) - len(old[len(old) - b:].encode("utf-8")) if b else len(old.encode("utf-8"))
        self.add_edit(rel, start, end, new[a:len(new) - b if b else len(new)], reason)

    def add_edit(self, rel: str, start: int, end: int, text: str, reason: str) -> None:
        self.edits.append(TextEdit(file=rel, start_byte=start, end_byte=end, replacement=text,
                                   expected_original_hash=self.sha(rel), reason=reason))
