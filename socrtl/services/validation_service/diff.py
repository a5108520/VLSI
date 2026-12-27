"""Snapshot comparison by *stable identity* (never by region/edge ids, which move with the text).

Identity: instances and endpoints by hierarchical path; edges by content
(kind, source, source range, target, target range, width, mapping); definitions' ports/signals
by (definition, name); connections by (instance, port); findings by fingerprint; files by path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from socrtl.model.schema import DesignModel, EndpointKind

EdgeKey = tuple


def _ep_key(m: DesignModel, ep_id: str, eps: dict[str, Any], insts: dict[str, Any]) -> str:
    e = eps[ep_id]
    if e.kind == EndpointKind.CONSTANT:  # constant ids embed regions: key them by value + scope
        return f"const[{e.constant_value}]@{insts[e.instance_id].path}"
    return e.path


def edge_keys(m: DesignModel) -> set[EdgeKey]:
    eps = {e.id: e for e in m.endpoints}
    insts = {i.id: i for i in m.instances}
    return {(e.kind.value, _ep_key(m, e.source_id, eps, insts), e.source_lsb,
             _ep_key(m, e.target_id, eps, insts), e.target_lsb, e.width, e.target_width, e.mapping.value)
            for e in m.edges}


@dataclass
class SnapshotDiff:
    instances_added: set[str] = field(default_factory=set)
    instances_removed: set[str] = field(default_factory=set)
    endpoints_added: set[str] = field(default_factory=set)
    endpoints_removed: set[str] = field(default_factory=set)
    endpoints_changed: dict[str, tuple] = field(default_factory=dict)
    edges_added: set[EdgeKey] = field(default_factory=set)
    edges_removed: set[EdgeKey] = field(default_factory=set)
    connections_changed: dict[str, tuple] = field(default_factory=dict)  # "inst.port" -> (old, new)
    ports_added: set[tuple[str, str]] = field(default_factory=set)
    ports_removed: set[tuple[str, str]] = field(default_factory=set)
    ports_changed: dict[tuple[str, str], tuple] = field(default_factory=dict)
    signals_added: set[tuple[str, str]] = field(default_factory=set)
    signals_removed: set[tuple[str, str]] = field(default_factory=set)
    parameters_changed: dict[tuple[str, str], tuple] = field(default_factory=dict)
    instance_parameters_changed: dict[tuple[str, str], tuple] = field(default_factory=dict)
    definitions_added: set[str] = field(default_factory=set)
    definitions_removed: set[str] = field(default_factory=set)
    files_changed: set[str] = field(default_factory=set)
    # fingerprint -> (check_id, endpoint_path, severity, instance_path, message)
    findings_added: dict[str, tuple[str, str | None, str, str | None, str]] = field(default_factory=dict)
    findings_removed: dict[str, tuple[str, str | None, str, str | None, str]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {
            "instances": {"added": len(self.instances_added), "removed": len(self.instances_removed)},
            "definitions": {"added": len(self.definitions_added), "removed": len(self.definitions_removed)},
            "endpoints": {"added": len(self.endpoints_added), "removed": len(self.endpoints_removed),
                          "changed": len(self.endpoints_changed)},
            "edges": {"added": len(self.edges_added), "removed": len(self.edges_removed)},
            "ports": {"added": len(self.ports_added), "removed": len(self.ports_removed),
                      "changed": len(self.ports_changed)},
            "connections_changed": len(self.connections_changed),
            "parameters_changed": len(self.parameters_changed),
            "instance_parameters_changed": len(self.instance_parameters_changed),
            "signals": {"added": len(self.signals_added), "removed": len(self.signals_removed)},
            "files_changed": sorted(self.files_changed),
            "findings": {"added": len(self.findings_added), "removed": len(self.findings_removed)},
        }


def _conn_text(m: DesignModel) -> dict[str, tuple]:
    inst = {i.id: i for i in m.instances}
    expr = {x.id: x for x in m.expressions}
    out = {}
    for c in m.port_connections:
        x = expr.get(c.expression_id) if c.expression_id else None
        out[f"{inst[c.instance_id].path}.{c.port_name}"] = (bool(x), x.text if x else None)
    return out


def diff_snapshots(a: DesignModel, b: DesignModel) -> SnapshotDiff:
    d = SnapshotDiff()
    ia, ib = {i.path for i in a.instances}, {i.path for i in b.instances}
    d.instances_added, d.instances_removed = ib - ia, ia - ib
    ea = {e.path: (e.kind.value, e.direction.value if e.direction else None, e.width)
          for e in a.endpoints if e.kind != EndpointKind.CONSTANT}
    eb = {e.path: (e.kind.value, e.direction.value if e.direction else None, e.width)
          for e in b.endpoints if e.kind != EndpointKind.CONSTANT}
    d.endpoints_added, d.endpoints_removed = set(eb) - set(ea), set(ea) - set(eb)
    d.endpoints_changed = {p: (ea[p], eb[p]) for p in set(ea) & set(eb) if ea[p] != eb[p]}
    ka, kb = edge_keys(a), edge_keys(b)
    d.edges_added, d.edges_removed = kb - ka, ka - kb
    ca, cb = _conn_text(a), _conn_text(b)
    d.connections_changed = {k: (ca.get(k), cb.get(k)) for k in set(ca) | set(cb) if ca.get(k) != cb.get(k)}
    da, db = {x.id: x.name for x in a.definitions}, {x.id: x.name for x in b.definitions}
    d.definitions_added = {db[i] for i in set(db) - set(da)}
    d.definitions_removed = {da[i] for i in set(da) - set(db)}
    pa = {(da[p.definition_id], p.name): (p.direction.value, p.width, p.index) for p in a.ports}
    pb = {(db[p.definition_id], p.name): (p.direction.value, p.width, p.index) for p in b.ports}
    d.ports_added, d.ports_removed = set(pb) - set(pa), set(pa) - set(pb)
    d.ports_changed = {k: (pa[k], pb[k]) for k in set(pa) & set(pb) if pa[k][:2] != pb[k][:2]}
    sa = {(da[s.definition_id], s.name): (s.kind.value, s.width) for s in a.signals}
    sb = {(db[s.definition_id], s.name): (s.kind.value, s.width) for s in b.signals}
    d.signals_added, d.signals_removed = set(sb) - set(sa), set(sa) - set(sb)
    qa = {(da[p.definition_id], p.name): p.value for p in a.parameters}
    qb = {(db[p.definition_id], p.name): p.value for p in b.parameters}
    d.parameters_changed = {k: (qa.get(k), qb.get(k)) for k in set(qa) | set(qb) if qa.get(k) != qb.get(k)}
    ipa = {i.path: i.parameter_values for i in a.instances}
    ipb = {i.path: i.parameter_values for i in b.instances}
    for ipath in set(ipa) & set(ipb):
        pa_map, pb_map = ipa[ipath], ipb[ipath]
        for pname in set(pa_map) | set(pb_map):
            if pa_map.get(pname) != pb_map.get(pname):
                d.instance_parameters_changed[(ipath, pname)] = (pa_map.get(pname), pb_map.get(pname))
    fa = {f.rel_path: f.sha256 for f in a.files}
    fb = {f.rel_path: f.sha256 for f in b.files}
    d.files_changed = {p for p in set(fa) | set(fb) if fa.get(p) != fb.get(p)}
    na = {f.fingerprint: (f.check_id, f.endpoint_path, f.severity.value, f.instance_path, f.message)
          for f in a.check_findings}
    nb = {f.fingerprint: (f.check_id, f.endpoint_path, f.severity.value, f.instance_path, f.message)
          for f in b.check_findings}
    d.findings_added = {k: nb[k] for k in set(nb) - set(na)}
    d.findings_removed = {k: na[k] for k in set(na) - set(nb)}
    return d
