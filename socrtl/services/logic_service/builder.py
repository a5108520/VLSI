"""Build the operator-level logic graph of ONE elaborated instance, on demand, from the stored expression trees and
process trees (never from signal names, never for the whole design at once).

* Expressions become operator nodes by slang's exact operator names; a node is shared only when it IS the same stored
  expression (two similar looking expressions stay two nodes).
* A clocked block becomes a DFF only when its structure is exactly "register with an optional asynchronous reset and an
  optional enable" and all its assignments are non-blocking whole-signal assignments; a synchronous reset is the MUX
  in front of the flop, a value that is held feeds the flop's own output back. Anything else (combinational blocks,
  blocking assignments, casez / casex / inside, loops, VHDL processes without a tree) is ONE explicit PROCESS node
  with the reason, which keeps every input and output connection.
* Work is done per driver (one assignment or one process) and is capped: when the cap is reached the rest is a
  Boundary (an EXPAND node) and the graph says it is partial; expanding passes the pending driver ids back in.
"""

from __future__ import annotations

import hashlib
import re
import threading
import weakref
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from socrtl.model.schema import DesignModel
from socrtl.model.schema.entities import StmtNode

from .ir import BINARY_OPS, SYMBOL, UNARY_OPS, Boundary, LogicGraph, LogicNode, Op, Pin

_OWNER = re.compile(r"(.*?)(?:/proc:(\d+))?/assign:(\d+)")
_COMPARE = {Op.EQ, Op.NE, Op.LT, Op.LE, Op.GT, Op.GE}
_LEAF = (Op.SIGNAL, Op.CONST)
MAX_OPS = 200
_LITERAL = re.compile(r"\d*'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+|\d+")


class _Fail(Exception):
    """This block is not a register we can model exactly: it becomes one explicit PROCESS node."""


@dataclass(frozen=True)
class _Cond:
    cond: tuple  # ("expr", expression id) | ("case", selector expression id, label expression ids)
    t: Any       # str (node id) | None (the register holds its value) | _Cond
    e: Any


@dataclass
class Driver:
    id: str
    kind: str                 # assign | process
    owner: str | None = None  # assign: the assignment id
    tree: Any = None          # process: its ProcessTree (None: the frontend gave no control structure)
    process: int = 0
    owners: list[str] = field(default_factory=list)   # process: its assignment ids, in order


class _Index:
    """Lookups over the stored expressions / trees, built once per (immutable) snapshot model."""

    def __init__(self, model: DesignModel) -> None:
        self.ex = {x.id: x for x in model.expressions}
        self.kids: dict[str, list[str]] = defaultdict(list)
        for o in sorted(model.expression_operands, key=lambda o: (o.expression_id, o.ordinal)):
            self.kids[o.expression_id].append(o.operand_id)
        self.ep = {e.id: e for e in model.endpoints}
        self.inst = {i.path: i for i in model.instances}
        self.defs = {d.id: d for d in model.definitions}
        self.trees: dict[str, dict[int, Any]] = defaultdict(dict)
        for t in model.process_trees:
            self.trees[t.instance_id][t.process] = t
        self.cont: dict[str, list[tuple[int, str]]] = defaultdict(list)
        self.proc: dict[str, dict[int, list[tuple[int, str]]]] = defaultdict(lambda: defaultdict(list))
        for x in model.expressions:
            if x.role == "source" and x.owner_id:
                m = _OWNER.fullmatch(x.owner_id)
                if m is None:
                    continue
                iid, p, k = m.group(1), m.group(2), int(m.group(3))
                (self.cont[iid] if p is None else self.proc[iid][int(p)]).append((k, x.owner_id))
        self.edges: dict[str, list[Any]] = defaultdict(list)
        for e in model.edges:
            if e.binding_id and "/assign:" in e.binding_id:
                self.edges[e.binding_id].append(e)

    def drivers(self, iid: str) -> list[Driver]:
        out = [Driver(id=o, kind="assign", owner=o) for _, o in sorted(self.cont.get(iid, []))]
        procs = sorted(set(self.proc.get(iid, {})) | set(self.trees.get(iid, {})))
        for p in procs:
            tree = self.trees.get(iid, {}).get(p)
            owners = [o for _, o in sorted(self.proc.get(iid, {}).get(p, []))]
            out.append(Driver(id=tree.id if tree else f"{iid}/proc:{p}/tree", kind="process", tree=tree, process=p, owners=owners))
        return out


_INDEX_LOCK = threading.Lock()
_INDEX: list[tuple[weakref.ref[DesignModel], str, _Index]] = []   # weak refs so evicted models are never pinned in RAM


def _index(model: DesignModel) -> _Index:
    with _INDEX_LOCK:
        alive: list[tuple[weakref.ref[DesignModel], str, _Index]] = []
        hit: _Index | None = None
        for ref, sid, ix in _INDEX:
            m = ref()
            if m is None:
                continue
            if m is model:
                hit = ix
            alive.append((ref, sid, ix))
        _INDEX[:] = alive
        if hit is not None:
            return hit
    ix = _Index(model)
    with _INDEX_LOCK:
        _INDEX.insert(0, (weakref.ref(model), model.snapshot_id, ix))
        del _INDEX[4:]
    return ix


def prune_index(keep_sids: set[str] | None = None) -> None:
    """Drop dead weak refs (and entries outside ``keep_sids`` when given) from the builder index cache."""
    with _INDEX_LOCK:
        _INDEX[:] = [
            (ref, sid, ix)
            for ref, sid, ix in _INDEX
            if ref() is not None and (keep_sids is None or sid in keep_sids)
        ]


class _Builder:
    def __init__(self, ix: _Index, model: DesignModel, inst: Any) -> None:
        self.ix, self.inst = ix, inst
        self.nodes: dict[str, LogicNode] = {}
        self.memo: dict[str, str] = {}
        self.notes: list[str] = []
        d = ix.defs.get(inst.definition_id)
        lang = getattr(getattr(d, "language", None), "value", "")
        self.lang = "VHDL" if lang == "vhdl" else "SV"
        self._uid = 0

    # ------------------------------------------------------------------ bookkeeping
    def op_count(self) -> int:
        return sum(1 for n in self.nodes.values() if n.op not in _LEAF)

    def snapshot(self) -> tuple[dict, dict, int]:
        return dict(self.nodes), dict(self.memo), len(self.notes)

    def restore(self, s: tuple[dict, dict, int]) -> None:
        self.nodes, self.memo = dict(s[0]), dict(s[1])
        del self.notes[s[2]:]

    def uid(self) -> int:
        self._uid += 1
        return self._uid

    def _mk(self, nid: str, op: Op, **kw: Any) -> str:
        if nid not in self.nodes:
            self.nodes[nid] = LogicNode(id=nid, op=op, instance_path=self.inst.path, language=self.lang,
                                        param_context=dict(self.inst.parameter_values), **kw)
        return nid

    def _node(self, eid: str, op: Op, x: Any, *, label: str = "", pins: tuple[Pin, ...] = (), params: dict | None = None,
              reason: str | None = None, signed: bool | None = None, const: str | None = None) -> str:
        return self._mk("L:" + eid, op, label=label or SYMBOL.get(op, ""), width=x.width, signed=x.signed if signed is None else signed,
                        pins=pins, params=params or {}, reason=reason, const=const, expression_ids=(eid,),
                        region_id=x.region_id, expr_text=x.text)

    def _attach(self, nid: str, pin: Pin) -> None:
        n = self.nodes[nid]
        names = {p.name for p in n.pins}
        name, k = pin.name, 2
        while name in names:
            name, k = f"{pin.name}#{k}", k + 1
        self.nodes[nid] = n.model_copy(update={"pins": (*n.pins, pin.model_copy(update={"name": name}))})

    def sig(self, ep_id: str) -> str:
        nid = f"L:sig:{ep_id}"
        if nid in self.nodes:
            return nid
        e = self.ix.ep.get(ep_id)
        if e is None:
            return self._mk(nid, Op.SIGNAL, label=ep_id, endpoint_id=ep_id, reason="endpoint not found in the model")
        pre = self.inst.path + "."
        port = e.kind.value == "PORT"
        d = e.direction.value if e.direction else ""
        return self._mk(nid, Op.SIGNAL, label=e.path[len(pre):] if e.path.startswith(pre) else e.path, width=e.width,
                        endpoint_id=ep_id, is_output=port and d == "output", is_input=port and d == "input",
                        region_id=e.region_id)

    # ------------------------------------------------------------------ expressions
    def _pin(self, name: str, eid: str) -> Pin:
        return Pin(name=name, src=self.conv(eid), width=self.ix.ex[eid].width)

    def conv(self, eid: str) -> str:
        if eid in self.memo:
            return self.memo[eid]
        x, kids = self.ix.ex[eid], self.ix.kids.get(eid, [])
        k = x.kind
        letters = "abcdefgh"
        if k == "ENDPOINT_REFERENCE":
            out = self.sig(x.endpoint_id) if x.endpoint_id else self._node(
                eid, Op.UNKNOWN, x, label=x.text or "?", reason="a block-local variable or an object that is not an endpoint")
        elif k == "CONSTANT":
            lit = x.text if x.text and _LITERAL.fullmatch(x.text) else None   # the RTL spelling (8'hA5), else the folded value
            out = self._node(eid, Op.CONST, x, label=lit or x.const or x.text or "", const=x.const or x.text)
        elif k == "CAST":
            out = self._cast(eid, x, kids)
        elif k in ("BINARY_OPERATOR", "UNARY_OPERATOR"):
            name = (x.op or "").rsplit(".", 1)[-1].strip()
            table = BINARY_OPS if k == "BINARY_OPERATOR" else UNARY_OPS
            op = table.get(name) or table.get(name.lower())
            want = 2 if k == "BINARY_OPERATOR" else 1
            if op is None or len(kids) != want:
                out = self._node(eid, Op.UNKNOWN, x, label=x.text or name, reason=f"operator {x.op} is not modelled",
                                 pins=tuple(self._pin(f"in{i}", c) for i, c in enumerate(kids)))
            else:
                signed = all(self.ix.ex[c].signed for c in kids) if op in _COMPARE else x.signed
                out = self._node(eid, op, x, signed=signed, pins=tuple(self._pin(letters[i], c) for i, c in enumerate(kids)))
        elif k == "TERNARY_OPERATOR" and len(kids) == 3:
            out = self._node(eid, Op.MUX, x, pins=tuple(self._pin(n, c) for n, c in zip(("sel", "true", "false"), kids)))
        elif k == "CONCATENATION":
            out = self._node(eid, Op.CONCAT, x, pins=tuple(self._pin(f"in{i}", c) for i, c in enumerate(kids)))
        elif k == "REPLICATION" and len(kids) == 1:
            out = self._node(eid, Op.REPLICATE, x, params={"count": str(x.count)}, pins=(self._pin("a", kids[0]),))
        elif k in ("BIT_SELECT", "PART_SELECT", "INDEXED_PART_SELECT") and kids:
            const = x.index_lo is not None and (x.sel_width is not None)
            if const:
                op = Op.BIT_SELECT if k == "BIT_SELECT" else Op.PART_SELECT
                prm = {"index_lo": str(x.index_lo), "sel_width": str(x.sel_width)}
                if k == "INDEXED_PART_SELECT":
                    prm["indexed"] = "true"
                out = self._node(eid, op, x, params=prm, pins=(self._pin("a", kids[0]),))
            elif len(kids) >= 2:   # the index is a real input: v[n] reads v and n
                out = self._node(eid, Op.DYN_SELECT, x, pins=(self._pin("a", kids[0]), self._pin("idx", kids[1])),
                                 params={"sel_width": str(x.sel_width)} if x.sel_width else {})
            else:
                out = self._node(eid, Op.DYN_SELECT, x, reason="the index is not a constant and was not exported with this select",
                                 pins=(self._pin("a", kids[0]),))
        elif k == "UNKNOWN" and len(kids) == 1 and (x.text or "").startswith(("$signed(", "$unsigned(")):
            out = self._node(eid, Op.SIGNED if x.text.startswith("$signed(") else Op.UNSIGNED, x, pins=(self._pin("a", kids[0]),))
        else:
            why = {"ARRAY_INDEX": "an array / unpacked element select", "MEMBER_SELECT": "a struct / member select"}.get(
                k, f"{x.op or k} expression")
            out = self._node(eid, Op.UNKNOWN, x, label=x.text or k, reason=f"{why} is not modelled",
                             pins=tuple(self._pin(f"in{i}", c) for i, c in enumerate(kids)))
        self.memo[eid] = out
        return out

    def _cast(self, eid: str, x: Any, kids: list[str]) -> str:
        if len(kids) != 1:
            return self._node(eid, Op.UNKNOWN, x, reason="a conversion without exactly one operand", pins=())
        cx = self.ix.ex[kids[0]]
        pin = (self._pin("a", kids[0]),)
        cw, kw = x.width, cx.width
        if cw is None or kw is None or cw == kw:
            if not x.implicit and cw == kw and cx.signed != x.signed:
                return self._node(eid, Op.SIGNED if x.signed else Op.UNSIGNED, x, pins=pin)
            return pin[0].src  # a conversion that changes nothing is not drawn
        op = Op.TRUNC if cw < kw else (Op.SEXT if cx.signed else Op.ZEXT)
        return self._node(eid, op, x, pins=pin, params={"from": str(kw), "to": str(cw)})

    # ------------------------------------------------------------------ drivers
    def extract(self, d: Driver) -> None:
        if d.kind == "assign":
            self._assign(d.owner)  # type: ignore[arg-type]
            return
        t = d.tree
        if t is not None and t.kind in ("initial", "final"):
            self.notes.append(f"{d.id}: {t.kind} block is not logic and is not drawn")
            return
        if not d.owners:
            self.notes.append(f"{d.id}: a procedural block without assignments is not drawn")
            return
        if t is None:
            self._opaque(d, "the frontend did not export the control structure of this block")
            return
        s = self.snapshot()
        try:
            self._comb(d) if t.kind == "always_comb" else self._ff(d)
        except _Fail as f:
            self.restore(s)
            self._opaque(d, str(f))

    def _assign(self, owner: str) -> None:
        src, tgt = f"{owner}/expr/src", f"{owner}/expr/tgt"
        if src not in self.ix.ex or tgt not in self.ix.ex:
            self.notes.append(f"{owner}: assignment has no stored expression")
            return
        self._drive(tgt, self.conv(src), src)

    def _drive(self, tgt: str, src_node: str, src_eid: str) -> None:
        t, kids = self.ix.ex[tgt], self.ix.kids.get(tgt, [])
        pin = Pin(name="d", src=src_node, width=self.ix.ex[src_eid].width)
        if t.kind == "ENDPOINT_REFERENCE" and t.endpoint_id:
            self._attach(self.sig(t.endpoint_id), pin)
            return
        base = self.ix.ex[kids[0]] if kids else None
        if (t.kind in ("BIT_SELECT", "PART_SELECT") and t.index_lo is not None and t.sel_width is not None
                and base is not None and base.kind == "ENDPOINT_REFERENCE" and base.endpoint_id):
            self._attach(self.sig(base.endpoint_id), pin.model_copy(update={"name": f"d[{t.index_lo + t.sel_width - 1}:{t.index_lo}]"}))
            return
        n = self._node(tgt, Op.UNKNOWN, t, label=t.text or "?", reason="the assignment target is not a whole signal or a constant select",
                       pins=(pin,))
        self.notes.append(f"{tgt}: the assignment target is not modelled; the driven signal is not shown")
        del n

    # ------------------------------------------------------------------ clocked blocks
    def _strip(self, eid: str) -> str:
        x = self.ix.ex[eid]
        while x.kind == "CAST" and x.implicit and len(self.ix.kids.get(x.id, [])) == 1:
            eid = self.ix.kids[x.id][0]
            x = self.ix.ex[eid]
        return eid

    def _whole_signal(self, eid: str) -> str | None:
        x = self.ix.ex[self._strip(eid)]
        return x.endpoint_id if x.kind == "ENDPOINT_REFERENCE" and x.endpoint_id else None

    def _cond_signal(self, eid: str) -> tuple[str, bool] | None:
        """(endpoint, active high) of a plain `sig`, `!sig` or `~sig` condition on a 1-bit signal."""
        eid = self._strip(eid)
        x = self.ix.ex[eid]
        pol = True
        if x.kind == "UNARY_OPERATOR" and (x.op or "").rsplit(".", 1)[-1] in ("LogicalNot", "BitwiseNot"):
            kids = self.ix.kids.get(eid, [])
            if len(kids) != 1:
                return None
            eid, pol = kids[0], False
        ep = self._whole_signal(eid)
        e = self.ix.ep.get(ep) if ep else None
        return (ep, pol) if ep and e is not None and e.width in (1, None) else None

    def _flat(self, s: StmtNode | None) -> StmtNode | None:
        while s is not None and s.kind == "seq" and len(s.children) <= 1:
            s = s.children[0] if s.children else None
        return s

    def _walk(self, s: StmtNode | None):
        if s is None:
            return
        yield s
        for c in s.children:
            yield from self._walk(c)
        yield from self._walk(s.then_)
        yield from self._walk(s.else_)
        for it in s.items:
            yield from self._walk(it.body)
        yield from self._walk(s.default_)

    def _next(self, s: StmtNode | None, T: str, prev: Any) -> Any:
        """The next value of register T after statement s: a node id, None (it holds), or a _Cond."""
        if s is None:
            return prev
        if s.kind == "assign":
            return self.conv(f"{s.assignment_id}/expr/src") if self._whole_signal(f"{s.assignment_id}/expr/tgt") == T else prev
        if s.kind == "seq":
            for c in s.children:
                prev = self._next(c, T, prev)
            return prev
        if s.kind == "if":
            a, b = self._next(s.then_, T, prev), self._next(s.else_, T, prev)
            return a if a == b else _Cond(("expr", s.cond_expression_id), a, b)
        if s.kind == "case":
            if s.case_kind != "case":
                raise _Fail(f"a {s.case_kind} statement is not modelled (wildcard matching)")
            res = self._next(s.default_, T, prev) if s.default_ is not None else prev
            for it in reversed(s.items):
                b = self._next(it.body, T, prev)
                if b != res:
                    res = _Cond(("case", s.cond_expression_id, tuple(it.label_expression_ids)), b, res)
            return res
        raise _Fail(s.reason or f"a {s.kind} statement is not modelled")

    def _cond_node(self, c: tuple) -> str:
        if c[0] == "expr":
            return self.conv(c[1])
        sel = self.conv(c[1])
        eqs = [self._mk(f"L:ceq:{c[1]}:{lab}", Op.CEQ, label=SYMBOL[Op.CEQ], width=1, expression_ids=(c[1], lab),
                        pins=(Pin(name="a", src=sel), Pin(name="b", src=self.conv(lab)))) for lab in c[2]]
        if len(eqs) == 1:
            return eqs[0]
        return self._mk(f"L:cor:{c[1]}:{'|'.join(c[2])}", Op.LOR, label=SYMBOL[Op.LOR], width=1, expression_ids=(c[1], *c[2]),
                        pins=tuple(Pin(name=f"in{i}", src=q) for i, q in enumerate(eqs)))

    @staticmethod
    def _holds(v: Any) -> bool:
        return v is None or (isinstance(v, _Cond) and (_Builder._holds(v.t) or _Builder._holds(v.e)))

    def _lower(self, v: Any, T: str, tag: str) -> str:
        if v is None:
            return self.sig(T)  # the register keeps its value: its own output feeds back
        if isinstance(v, str):
            return v
        sel, a, b = self._cond_node(v.cond), self._lower(v.t, T, tag), self._lower(v.e, T, tag)
        return self._mk(f"L:mux:{tag}:{self.uid()}", Op.MUX, label=SYMBOL[Op.MUX], width=self.ix.ep[T].width if T in self.ix.ep else None,
                        pins=(Pin(name="sel", src=sel), Pin(name="true", src=a), Pin(name="false", src=b)))

    def _comb(self, d: Driver) -> None:
        """An always_comb block as plain logic, only when that is exact: every target a whole signal, assigned on every path
        (no latch), no signal read after it is assigned in the block, plain `case` only. Else _Fail -> one PROCESS node."""
        tree, ex = d.tree, self.ix.ex
        targets: list[str] = []
        reads: set[str] = set()
        for s in self._walk(tree.body):
            if s.kind == "opaque":
                raise _Fail(s.reason or "an unmodelled statement")
            if s.kind == "case" and s.case_kind != "case":
                raise _Fail(f"a {s.case_kind} statement is not modelled (wildcard matching)")
            for q in (s.cond_expression_id, *[i for it in s.items for i in it.label_expression_ids]):
                if q:
                    reads.update(ex[q].dependencies)
            if s.kind == "assign":
                t = self._whole_signal(f"{s.assignment_id}/expr/tgt")
                if t is None:
                    raise _Fail("an assignment to a part of a signal or to a block-local variable is not decomposed")
                if t not in targets:
                    targets.append(t)
                reads.update(ex[f"{s.assignment_id}/expr/src"].dependencies)
        if not targets:
            raise _Fail("no signal is assigned")
        if reads & set(targets):
            raise _Fail("a signal is read in the block that also assigns it (the order of the blocking assignments matters)")
        for T in targets:
            v = self._next(tree.body, T, None)
            if self._holds(v):
                raise _Fail(f"{T.split('.')[-1]} is not assigned on every path (it would be a latch)")
            self._attach(self.sig(T), Pin(name="d", src=self._lower(v, T, f"{tree.id}:{T}"), width=self.ix.ep[T].width if T in self.ix.ep else None))

    def _ff(self, d: Driver) -> None:
        tree = d.tree
        ex = self.ix.ex
        if tree.kind not in ("always_ff", "always"):
            raise _Fail(f"a {tree.kind} block is kept as one process (only clocked registers are decomposed)")
        if tree.implicit_events or not tree.events:
            raise _Fail("the block has no explicit event control")
        if len(tree.events) > 2 or any(e.edge not in ("posedge", "negedge") or e.iff_expression_id for e in tree.events):
            raise _Fail("the event control is not `clock` or `clock, asynchronous reset` on plain edges")
        targets: list[str] = []
        for s in self._walk(tree.body):
            if s.kind == "opaque":
                raise _Fail(s.reason or "an unmodelled statement")
            if s.kind != "assign":
                continue
            infos = self.ix.edges.get(s.assignment_id or "", [])
            details = {e.detail for e in infos}
            if "nonblocking" not in details or "blocking" in details or any(x and "compound" in x for x in details):
                raise _Fail("a blocking or compound assignment in a clocked block (the order of assignments matters)")
            t = self._whole_signal(f"{s.assignment_id}/expr/tgt")
            if t is None:
                raise _Fail("an assignment to a part of a signal is not decomposed")
            if t not in targets:
                targets.append(t)
        if not targets:
            raise _Fail("no register is assigned")
        ev = [(e.edge, self._whole_signal(e.expression_id)) for e in tree.events]
        if any(sg is None for _, sg in ev):
            raise _Fail("an event is not a plain signal")
        body, clk, rst = self._flat(tree.body), ev[0], None
        if len(ev) == 2:
            top = self._cond_signal(body.cond_expression_id) if body is not None and body.kind == "if" else None
            if top is None:
                raise _Fail("two events but the block does not start with `if (reset)` on one of them")
            hit = [i for i, (_, sg) in enumerate(ev) if sg == top[0]]
            if len(hit) != 1:
                raise _Fail("the reset condition is not one of the two events")
            rst, clk = ev[hit[0]], ev[1 - hit[0]]
            if (rst[0] == "negedge") == top[1]:
                raise _Fail("the reset condition does not match the edge of its event (polarity)")
        for T in targets:
            tag = f"{tree.id}:{T}"
            rv = None
            if rst is not None:
                r = self._next(body.then_, T, None)
                if not isinstance(r, str) or self.nodes[r].op != Op.CONST:
                    raise _Fail(f"the asynchronous reset value of {T} is not a constant")
                rv, v = r, self._next(body.else_, T, None)
            else:
                v = self._next(body, T, None)
            en = None
            if isinstance(v, _Cond) and (v.t is None) != (v.e is None):
                other = v.e if v.t is None else v.t
                if not self._holds(other):
                    sel = self._cond_node(v.cond)
                    en = sel if v.e is None else self._mk(f"L:not:{tag}:{self.uid()}", Op.LNOT, label=SYMBOL[Op.LNOT], width=1,
                                                         pins=(Pin(name="a", src=sel),))
                    v = other
            dn = self._lower(v, T, tag)
            pins = [Pin(name="d", src=dn, width=self.ix.ep[T].width if T in self.ix.ep else None),
                    Pin(name="clk", src=self.sig(clk[1]))]
            prm = {"edge": clk[0]}
            if rst is not None:
                pins.append(Pin(name="rst", src=self.sig(rst[1])))
                prm.update(rst_kind="async", rst_active="low" if rst[0] == "negedge" else "high", rst_value=self.nodes[rv].const or "")
            if en is not None:
                pins.append(Pin(name="en", src=en))
            ffid = self._mk(f"L:dff:{tag}", Op.DFF, label="DFF", width=self.ix.ep[T].width if T in self.ix.ep else None,
                            pins=tuple(pins), params=prm, process_tree_id=tree.id, region_id=tree.region_id,
                            expression_ids=tuple(e.expression_id for e in tree.events if e.expression_id))
            self._attach(self.sig(T), Pin(name="d", src=ffid, width=self.nodes[ffid].width))

    # ------------------------------------------------------------------ everything else: one explicit process node
    def _root_endpoint(self, eid: str) -> str | None:
        x = self.ix.ex[eid]
        while x.kind != "ENDPOINT_REFERENCE":
            kids = self.ix.kids.get(x.id, [])
            if not kids or x.kind not in ("BIT_SELECT", "PART_SELECT", "INDEXED_PART_SELECT", "ARRAY_INDEX", "MEMBER_SELECT"):
                return None
            x = self.ix.ex[kids[0]]
        return x.endpoint_id

    def _opaque(self, d: Driver, reason: str) -> None:
        ex, tree = self.ix.ex, d.tree
        reads: dict[str, None] = {}
        writes: dict[str, None] = {}
        for o in d.owners:
            s = ex.get(f"{o}/expr/src")
            t = self._root_endpoint(f"{o}/expr/tgt") if f"{o}/expr/tgt" in ex else None
            reads.update(dict.fromkeys(s.dependencies if s else ()))
            if t:
                writes[t] = None
        events = ""
        if tree is not None:
            events = ", ".join(f"{e.edge} {ex[e.expression_id].text}" for e in tree.events if e.expression_id in ex)
            for e in tree.events:
                for q in (e.expression_id, e.iff_expression_id):
                    if q in ex:
                        reads.update(dict.fromkeys(ex[q].dependencies))
            for s in self._walk(tree.body):
                for q in (s.cond_expression_id, *[i for it in s.items for i in it.label_expression_ids]):
                    if q and q in ex:
                        reads.update(dict.fromkeys(ex[q].dependencies))
                reads.update(dict.fromkeys(s.ref_endpoint_ids))
        pins = tuple(Pin(name=f"in{i}", src=self.sig(r), width=self.ix.ep[r].width if r in self.ix.ep else None)
                     for i, r in enumerate(reads))
        kind = tree.kind if tree is not None else "process"
        pid = self._mk(f"L:proc:{d.id}", Op.PROCESS, label=kind, pins=pins, reason=reason, process_tree_id=tree.id if tree else None,
                       region_id=tree.region_id if tree else None, params={"events": events} if events else {})
        for w in writes:
            self._attach(self.sig(w), Pin(name="d", src=pid))
        if not writes:
            self.notes.append(f"{d.id}: the process drives no whole signal that could be shown")


def drivers_of(model: DesignModel, instance_path: str) -> list[str]:
    """The ids of the drivers (assignments / processes) of an instance, in extraction order."""
    ix = _index(model)
    return [d.id for d in ix.drivers(ix.inst[instance_path].id)]


def build_logic_graph(model: DesignModel, instance_path: str, *, max_ops: int = MAX_OPS,
                      only: tuple[str, ...] | None = None, skip: tuple[str, ...] = ()) -> LogicGraph:
    """The operator graph of ``instance_path`` (KeyError when it does not exist).

    ``max_ops`` caps the operator nodes of one request; a driver is never split, so the first driver may exceed it
    (said in ``notes``). What is left is a Boundary: pass its ``pending`` ids as ``only`` to continue, and the ids
    already shown as ``skip`` - node ids are stable, so graphs of successive requests merge by id."""
    ix = _index(model)
    inst = ix.inst[instance_path]
    b = _Builder(ix, model, inst)
    ds = ix.drivers(inst.id)
    if only is not None:
        keep = set(only)
        ds = [d for d in ds if d.id in keep]
    ds = [d for d in ds if d.id not in set(skip)]
    taken: list[str] = []
    pending: list[str] = []
    for n, d in enumerate(ds):
        snap = b.snapshot()
        b.extract(d)
        if taken and b.op_count() > max_ops:
            b.restore(snap)
            pending = [x.id for x in ds[n:]]
            break
        if not taken and b.op_count() > max_ops:
            b.notes.append(f"{d.id}: one driver has {b.op_count()} operators, more than the limit of {max_ops}; drivers are not split")
        taken.append(d.id)
    nodes = list(b.nodes.values())
    boundaries: tuple[Boundary, ...] = ()
    if pending:
        nid = f"L:expand:{pending[0]}"
        nodes.append(LogicNode(id=nid, op=Op.EXPAND, label=f"+ Expand more ({len(pending)} drivers)", instance_path=instance_path,
                               reason=f"limit of {max_ops} operators per request reached"))
        boundaries = (Boundary(id=f"B:{pending[0]}", node_id=nid, pending=tuple(pending), reason=f"limit of {max_ops} operators reached"),)
    gid = "lg-" + hashlib.sha256(f"{model.snapshot_id}|{instance_path}|{max_ops}|{','.join(taken)}".encode()).hexdigest()[:16]
    return LogicGraph(graph_id=gid, snapshot_id=model.snapshot_id, instance_path=instance_path, nodes=tuple(nodes),
                      boundaries=boundaries, partial=bool(pending), notes=tuple(b.notes), limits={"max_ops": max_ops})