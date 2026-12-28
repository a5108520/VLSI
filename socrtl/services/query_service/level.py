"""The part of a design that ONE schematic level needs: the scope, its direct children and what is wired inside it.

``level_model`` cuts it out of a full model. It defines what a per-block loader must read from the database; the tests
require the schematic built from it to equal the one built from the full design. Expanded children are not covered yet.
"""

from __future__ import annotations

from socrtl.model.schema import DesignModel, EndpointKind


def level_model(model: DesignModel, scope: str) -> DesignModel:
    top = next(i for i in model.instances if i.path == scope)
    kids = [i for i in model.instances if i.parent_id == top.id]
    child_ids = {i.id for i in kids}
    ids = {top.id, *child_ids}
    def drawn(binding: str) -> bool:   # made in the scope, or a port binding of one of its children
        owner = binding.partition("/")[0]
        return owner == top.id or (owner in child_ids and "/conn:" in binding)

    edges = tuple(e for e in model.edges if e.binding_id and drawn(e.binding_id))
    wired = {x for e in edges for x in (e.source_id, e.target_id)}
    groups = tuple(g for g in model.interface_groups if g.instance_id in ids)
    wired |= {m.endpoint_id for g in groups for m in g.members}
    eps = tuple(e for e in model.endpoints
                if e.instance_id == top.id or e.id in wired or (e.instance_id in child_ids and e.kind == EndpointKind.PORT))
    ep_ids = {e.id for e in eps}
    grandkids = [i for i in model.instances if i.parent_id in child_ids]   # only their number is shown
    instances = (top, *kids, *grandkids)
    def_ids = {i.definition_id for i in (top, *kids)}
    below = top.path + "."
    definitions = tuple(d for d in model.definitions if d.id in def_ids)
    region_ids = {d.region_id for d in definitions}
    connections = tuple(c for c in model.port_connections if c.instance_id in child_ids)
    expr_ids = {c.expression_id for c in connections}
    return model.model_copy(update={
        "instances": instances,
        "endpoints": eps,
        "edges": edges,
        "interface_groups": groups,
        "definitions": definitions,
        "regions": tuple(r for r in model.regions if r.id in region_ids),
        "ports": tuple(p for p in model.ports if p.definition_id in def_ids),
        "port_connections": connections,
        "expressions": tuple(x for x in model.expressions if x.id in expr_ids),
        # a child's badge counts everything below it: a per-block store keeps these as precomputed counts
        "check_findings": tuple(f for f in model.check_findings
                                if f.endpoint_id in ep_ids or (f.instance_path or "") == top.path
                                or (f.instance_path or "").startswith(below)),
    })