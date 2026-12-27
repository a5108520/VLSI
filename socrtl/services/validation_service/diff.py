"""Snapshot comparison by *stable identity* (never by region/edge ids, which move with the text).

Identity: instances and endpoints by hierarchical path; edges by content
(kind, source, source range, target, target range, width, mapping); definitions' ports/signals
by (definition, name); connections by (instance, port); findings by fingerprint; files by path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from socrtl.model.schema import DesignModel, EdgeKind, EndpointKind, MappingKind, PortDirection

EdgeKey = tuple

_EP_KIND_VAL = {k: k.value for k in EndpointKind}
_DIR_VAL = {k: k.value for k in PortDirection}
_EDGE_KIND_VAL = {k: k.value for k in EdgeKind}
_MAP_VAL = {k: k.value for k in MappingKind}
_CONST_KIND = EndpointKind.CONSTANT


def _ep_key_map(m: DesignModel, inst_path: dict[str, str]) -> dict[str, str]:
    const = _CONST_KIND
    return {
        e.id: (f"const[{e.constant_value}]@{inst_path[e.instance_id]}" if e.kind == const else e.path)
        for e in m.endpoints
    }


def _edge_keys_with(m: DesignModel, ep_key: dict[str, str]) -> set[EdgeKey]:
    ek = _EDGE_KIND_VAL
    mk = _MAP_VAL
    return {
        (ek.get(e.kind, e.kind.value), ep_key[e.source_id], e.source_lsb,
         ep_key[e.target_id], e.target_lsb, e.width, e.target_width, mk.get(e.mapping, e.mapping.value))
        for e in m.edges
    }


def edge_keys(m: DesignModel) -> set[EdgeKey]:
    inst_path = {i.id: i.path for i in m.instances}
    return _edge_keys_with(m, _ep_key_map(m, inst_path))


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


def _conn_text_with(m: DesignModel, inst_path: dict[str, str]) -> dict[str, tuple]:
    conns = m.port_connections
    if not conns:
        return {}
    needed = {c.expression_id for c in conns if c.expression_id}
    expr_text = {x.id: x.text for x in m.expressions if x.id in needed} if needed else {}
    out: dict[str, tuple] = {}
    for c in conns:
        eid = c.expression_id
        if eid is not None and eid in expr_text:
            val = (True, expr_text[eid])
        else:
            val = (False, None)
        out[f"{inst_path[c.instance_id]}.{c.port_name}"] = val
    return out


def _conn_text(m: DesignModel) -> dict[str, tuple]:
    return _conn_text_with(m, {i.id: i.path for i in m.instances})


def _index_endpoints(m: DesignModel, inst_path: dict[str, str]) -> tuple[dict[str, tuple], dict[str, str]]:
    """Single pass over ``m.endpoints``: builds both the non-constant endpoint summary map (by path)
    and the ``id -> edge key`` map (including constants) for ``_edge_keys_with``."""
    const = _CONST_KIND
    epk = _EP_KIND_VAL
    dv = _DIR_VAL
    ep_info: dict[str, tuple] = {}
    ep_key: dict[str, str] = {}
    for e in m.endpoints:
        k = e.kind
        if k == const:
            ep_key[e.id] = f"const[{e.constant_value}]@{inst_path[e.instance_id]}"
        else:
            p = e.path
            ep_key[e.id] = p
            ed = e.direction
            ep_info[p] = (epk.get(k, k.value), dv.get(ed, ed.value) if ed is not None else None, e.width)
    return ep_info, ep_key


def diff_snapshots(a: DesignModel, b: DesignModel) -> SnapshotDiff:
    if a is b:
        return SnapshotDiff()
    d = SnapshotDiff()

    # Instances (single pass per snapshot for paths, id->path map, and parameter maps)
    inst_path_a: dict[str, str] = {}
    ipa: dict[str, dict[str, Any]] = {}
    for i in a.instances:
        inst_path_a[i.id] = i.path
        ipa[i.path] = i.parameter_values
    inst_path_b: dict[str, str] = {}
    ipb: dict[str, dict[str, Any]] = {}
    for i in b.instances:
        inst_path_b[i.id] = i.path
        ipb[i.path] = i.parameter_values

    d.instances_added = ipb.keys() - ipa.keys()
    d.instances_removed = ipa.keys() - ipb.keys()

    # Instance parameter diffs (skip identical parameter dicts without allocating key sets)
    inst_params_changed = d.instance_parameters_changed
    for ipath, pb_map in ipb.items():
        pa_map = ipa.get(ipath)
        if pa_map is None or pa_map == pb_map:
            continue
        for pname, vb in pb_map.items():
            va = pa_map.get(pname)
            if va != vb:
                inst_params_changed[(ipath, pname)] = (va, vb)
        for pname, va in pa_map.items():
            if pname not in pb_map and va is not None:
                inst_params_changed[(ipath, pname)] = (va, None)

    # Endpoints + edge keys (single pass per snapshot over endpoints)
    ea, ep_key_a = _index_endpoints(a, inst_path_a)
    eb, ep_key_b = _index_endpoints(b, inst_path_b)
    ep_added = d.endpoints_added
    ep_changed = d.endpoints_changed
    for p, vb in eb.items():
        va = ea.get(p)
        if va is None:
            ep_added.add(p)
        elif va != vb:
            ep_changed[p] = (va, vb)
    d.endpoints_removed = ea.keys() - eb.keys()

    # Edges
    ka = _edge_keys_with(a, ep_key_a)
    kb = _edge_keys_with(b, ep_key_b)
    d.edges_added, d.edges_removed = kb - ka, ka - kb

    # Port connections
    ca = _conn_text_with(a, inst_path_a)
    cb = _conn_text_with(b, inst_path_b)
    conn_changed = d.connections_changed
    for k, vb in cb.items():
        va = ca.get(k)
        if va != vb:
            conn_changed[k] = (va, vb)
    for k, va in ca.items():
        if k not in cb:
            conn_changed[k] = (va, None)

    # Definitions
    da = {x.id: x.name for x in a.definitions}
    db = {x.id: x.name for x in b.definitions}
    d.definitions_added = {db[i] for i in db.keys() - da.keys()}
    d.definitions_removed = {da[i] for i in da.keys() - db.keys()}

    # Ports
    dv = _DIR_VAL
    pa = {(da[p.definition_id], p.name): (dv.get(p.direction, p.direction.value), p.width, p.index) for p in a.ports}
    pb = {(db[p.definition_id], p.name): (dv.get(p.direction, p.direction.value), p.width, p.index) for p in b.ports}
    ports_added = d.ports_added
    ports_changed = d.ports_changed
    for k, vb in pb.items():
        va = pa.get(k)
        if va is None:
            ports_added.add(k)
        elif va[:2] != vb[:2]:
            ports_changed[k] = (va, vb)
    d.ports_removed = pa.keys() - pb.keys()

    # Signals
    sa = {(da[s.definition_id], s.name) for s in a.signals}
    sb = {(db[s.definition_id], s.name) for s in b.signals}
    d.signals_added, d.signals_removed = sb - sa, sa - sb

    # Definition parameters
    qa = {(da[p.definition_id], p.name): p.value for p in a.parameters}
    qb = {(db[p.definition_id], p.name): p.value for p in b.parameters}
    params_changed = d.parameters_changed
    for k, vb in qb.items():
        va = qa.get(k)
        if va != vb:
            params_changed[k] = (va, vb)
    for k, va in qa.items():
        if k not in qb and va is not None:
            params_changed[k] = (va, None)

    # Files
    fa = {f.rel_path: f.sha256 for f in a.files}
    fb = {f.rel_path: f.sha256 for f in b.files}
    files_changed = d.files_changed
    for p, vb in fb.items():
        if fa.get(p) != vb:
            files_changed.add(p)
    for p, va in fa.items():
        if p not in fb and va is not None:
            files_changed.add(p)

    # Check findings (only materialize 5-tuples for added/removed findings)
    na = {f.fingerprint: f for f in a.check_findings}
    nb = {f.fingerprint: f for f in b.check_findings}
    d.findings_added = {
        k: (f.check_id, f.endpoint_path, f.severity.value, f.instance_path, f.message)
        for k, f in nb.items() if k not in na
    }
    d.findings_removed = {
        k: (f.check_id, f.endpoint_path, f.severity.value, f.instance_path, f.message)
        for k, f in na.items() if k not in nb
    }
    return d
