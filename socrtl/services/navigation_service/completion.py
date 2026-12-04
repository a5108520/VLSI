"""Editor completion data from the compiled model (no parsing of the text being typed).

* ``modules``: every definition with its ports and overridable parameters - the editor turns a module name into an
  instantiation snippet with named connections;
* ``scopes``: the definitions declared in the requested file with their line range and their ports, signals and
  parameters - the editor offers the names of the module the cursor is in.
"""

from __future__ import annotations

from typing import Any

from socrtl.model.schema import DesignModel


def _port(p) -> dict[str, Any]:
    return {"name": p.name, "direction": p.direction.value if hasattr(p.direction, "value") else str(p.direction),
            "width": p.width, "type": p.type_text}


def completions(m: DesignModel, rel_path: str | None = None) -> dict[str, Any]:
    ports: dict[str, list] = {}
    for p in sorted(m.ports, key=lambda x: x.index):
        ports.setdefault(p.definition_id, []).append(p)
    params: dict[str, list] = {}
    for q in m.parameters:
        params.setdefault(q.definition_id, []).append(q)
    sigs: dict[str, list] = {}
    for s in m.signals:
        sigs.setdefault(s.definition_id, []).append(s)
    modules = [{"name": d.name, "kind": d.kind.value if hasattr(d.kind, "value") else str(d.kind),
                "ports": [_port(p) for p in ports.get(d.id, [])],
                "parameters": [{"name": q.name, "value": q.value} for q in params.get(d.id, []) if not q.is_local]}
               for d in sorted(m.definitions, key=lambda d: d.name)]
    scopes = []
    if rel_path:
        fid = next((f.id for f in m.files if f.rel_path == rel_path), None)
        regions = {r.id: r for r in m.regions}
        for d in m.definitions:
            r = regions.get(d.region_id or "")
            if fid is None or r is None or r.file_id != fid:
                continue
            port_names = {p.name for p in ports.get(d.id, [])}
            scopes.append({
                "module": d.name, "start_line": r.start_line, "end_line": r.end_line,
                "ports": [_port(p) for p in ports.get(d.id, [])],
                "signals": [{"name": s.name, "width": s.width, "type": s.type_text}
                            for s in sigs.get(d.id, []) if s.name not in port_names and "." not in s.name],
                "parameters": [{"name": q.name, "value": q.value, "local": q.is_local} for q in params.get(d.id, [])],
            })
    return {"modules": modules, "scopes": scopes}
