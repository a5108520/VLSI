"""Planning context: the single place that reads source, checks edit policy and collects edits.

Every precondition is *recorded* (pass or fail) so a rejected plan explains itself and an
accepted plan documents what was verified. A failed precondition aborts that operation.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from socrtl.model.schema import (
    Definition,
    DefinitionKind,
    DefinitionSyntax,
    DesignModel,
    Endpoint,
    EndpointKind,
    Instance,
    InstanceSyntax,
    PortDirection,
)
from socrtl.source.patch_engine import FileCreate, TextEdit, sha256_bytes
from socrtl.source.source_map import SourceMap

from .models import Precondition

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
    smap: SourceMap = field(init=False)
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
        self.smap = SourceMap(self.model, self.root)
        self.files = {f.id: f for f in self.model.files}
        self.regions = {r.id: r for r in self.model.regions}
        self.inst_by_path = {i.path: i for i in self.model.instances}
        self.inst_by_id = {i.id: i for i in self.model.instances}
        self.ep_by_path = {e.path: e for e in self.model.endpoints}
        self.ep_by_id = {e.id: e for e in self.model.endpoints}
        self.def_by_name = {d.name: d for d in self.model.definitions}
        self.def_by_id = {d.id: d for d in self.model.definitions}
        self.dsyntax = {d.definition_id: d for d in self.model.definition_syntax}
        self.isyntax = {i.instance_id: i for i in self.model.instance_syntax}
        self.conn = {c.id: c for c in self.model.port_connections}
        self.expr = {x.id: x for x in self.model.expressions}
        self.summary = {s.endpoint_id: s for s in self.model.endpoint_summaries}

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
                   f"unknown module '{name}'.{self.suggest(name, sorted(self.def_by_name))}")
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
        return sorted((i for i in self.model.instances if i.definition_id == d.id), key=lambda i: i.path)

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
                   f"unknown {what} '{path}'.{self.suggest(path, sorted(self.ep_by_path))}")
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

    def editable(self, object_or_region: str | None, what: str) -> None:
        self.check("region-known", f"source location of {what} is known", object_or_region is not None,
                   f"no source region for {what}")
        v = self.smap.check_editable(object_or_region)  # type: ignore[arg-type]
        ok = v.ok
        if not ok and set(v.reasons) == {"AMBIGUOUS_LOCATION"} and self.shared_ok:
            # a shared template (generate/array) may be edited when the plan covers EVERY instance that shares it
            ok = self.smap.sharers(object_or_region) <= self.shared_ok  # type: ignore[arg-type]
        self.check("editable", f"{what} may be edited", ok,
                   f"{what} cannot be edited: {', '.join(v.reasons)}")

    def read(self, rel: str) -> bytes:
        """A compiled source file, or (project.yaml ...) another file of the project tree."""
        if rel not in self._bytes:
            f = next((x for x in self.model.files if x.rel_path == rel), None)
            if f is not None:
                self._bytes[rel] = self.smap.path_of(f).read_bytes()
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
        f = next((x for x in self.model.files if x.rel_path == rel), None)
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
