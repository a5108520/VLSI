"""Check framework: DesignCheck base class, shared context, finding construction.

Checks read the normalized design model only. They are pure functions of a
snapshot, so their findings are stored *inside* the snapshot (immutable).

    class DesignCheck:
        check_id: str
        category: str
        def run(ctx) -> list[CheckFinding]

``CheckRunner.run(snapshot_id)`` builds the context from a stored snapshot, matching
the ``run(snapshot_id)`` shape of the spec.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from typing import Any

from socrtl.model.schema import (
    CheckFinding,
    ConnectivityEdge,
    DesignModel,
    Expression,
    PortConnection,
    Severity,
)
from socrtl.model.schema.entities import Endpoint, Instance


class CheckContext:
    """Indexed, read-only view of one snapshot for checks."""

    def __init__(self, model: DesignModel) -> None:
        self.model = model
        self.inst_by_id = {i.id: i for i in model.instances}
        self.ep_by_id = {e.id: e for e in model.endpoints}
        self.summary = {s.endpoint_id: s for s in model.endpoint_summaries}
        self.def_by_id = {d.id: d for d in model.definitions}
        self.regions = {r.id: r for r in model.regions}
        self.files = {f.id: f for f in model.files}
        self.expr = {x.id: x for x in model.expressions}
        self.conn_by_id = {c.id: c for c in model.port_connections}
        self.syntax = {s.instance_id: s for s in model.instance_syntax}
        cast_ids = {x.id for x in model.expressions if x.kind == "CAST" and x.implicit}
        self.operands: dict[str, list[str]] = {}
        if cast_ids:
            cast_ops = [o for o in model.expression_operands if o.expression_id in cast_ids]
            cast_ops.sort(key=lambda o: (o.expression_id, o.ordinal))
            operands = self.operands
            for o in cast_ops:
                eid = o.expression_id
                lst = operands.get(eid)
                if lst is None:
                    operands[eid] = [o.operand_id]
                else:
                    lst.append(o.operand_id)
        self.in_edges: dict[str, list[ConnectivityEdge]] = {}
        self.out_edges: dict[str, list[ConnectivityEdge]] = {}
        in_edges = self.in_edges
        out_edges = self.out_edges
        for e in model.edges:
            tid = e.target_id
            lst = in_edges.get(tid)
            if lst is None:
                in_edges[tid] = [e]
            else:
                lst.append(e)
            sid = e.source_id
            lst = out_edges.get(sid)
            if lst is None:
                out_edges[sid] = [e]
            else:
                lst.append(e)

    # ----------------------------------------------------------- locations
    def loc(self, region_id: str | None) -> tuple[str | None, int | None, int | None]:
        r = self.regions.get(region_id) if region_id else None
        if r is None:
            return None, None, None
        return self.files[r.file_id].rel_path, r.start_line, r.start_col

    def loc_text(self, region_id: str | None) -> str | None:
        f, line, col = self.loc(region_id)
        return f"{f}:{line}:{col}" if f else None

    def connection_region(self, c: PortConnection) -> str | None:
        """Best RTL anchor for a binding: its expression, else its `.port()` item, else the
        instantiation statement."""
        if c.region_id:
            return c.region_id
        sx = self.syntax.get(c.instance_id)
        if sx:
            for it in sx.items:
                if it.name == c.port_name and it.item_region_id:
                    return it.item_region_id
            if sx.statement_region_id:
                return sx.statement_region_id
        return self.inst_by_id[c.instance_id].region_id

    # ----------------------------------------------------------- expressions
    def root(self, owner_id: str, role: str) -> Expression | None:
        for suffix in ("/expr", "/expr/src", "/expr/tgt"):
            x = self.expr.get(owner_id + suffix)
            if x is not None and x.role == role:
                return x
        return None

    def conversion(self, root: Expression | None) -> tuple[Expression, int | None, int | None] | None:
        """If ``root`` is a compiler-inserted conversion, return (inner, inner_width, outer_width)."""
        if root is None or root.kind != "CAST" or not root.implicit:
            return None
        kids = self.operands.get(root.id, [])
        if not kids:
            return None
        inner = self.expr[kids[0]]
        while inner.kind == "CAST" and inner.implicit and self.operands.get(inner.id):
            inner = self.expr[self.operands[inner.id][0]]
        return inner, inner.width, root.width

    # ----------------------------------------------------------- findings
    def inst_path(self, instance_id: str | None) -> str | None:
        return self.inst_by_id[instance_id].path if instance_id else None

    def finding(self, check: DesignCheck, severity: Severity, title: str, message: str, *,
                instance: Instance | None = None, endpoint: Endpoint | None = None,
                region_id: str | None = None, evidence: dict[str, Any] | None = None,
                actions: tuple[str, ...] = (), key: str = "") -> CheckFinding:
        ipath = instance.path if instance else (
            self.inst_by_id[endpoint.instance_id].path if endpoint else None)
        epath = endpoint.path if endpoint else None
        fp = hashlib.sha256(
            "\x1f".join((check.check_id, ipath or "", epath or "", key)).encode()).hexdigest()[:16]
        file, line, col = self.loc(region_id)
        return CheckFinding(
            id=f"finding:{check.check_id}:{fp}", check_id=check.check_id, severity=severity,
            category=check.category, instance_id=(instance.id if instance else (
                endpoint.instance_id if endpoint else None)), instance_path=ipath,
            endpoint_id=endpoint.id if endpoint else None, endpoint_path=epath, title=title,
            message=message, region_id=region_id, file=file, line=line, column=col,
            evidence=evidence or {}, suggested_actions=actions, fingerprint=fp)


class DesignCheck(ABC):
    check_id: str
    category: str = "connectivity"
    title: str = ""

    @abstractmethod
    def run(self, ctx: CheckContext) -> list[CheckFinding]: ...


_REGISTRY: dict[str, DesignCheck] = {}


def register(cls: type[DesignCheck]) -> type[DesignCheck]:
    inst = cls()
    if inst.check_id in _REGISTRY:
        raise ValueError(f"duplicate check id {inst.check_id}")
    _REGISTRY[inst.check_id] = inst
    return cls


def registered_checks() -> dict[str, DesignCheck]:
    return dict(sorted(_REGISTRY.items()))
