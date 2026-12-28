"""The schematic of one level built from only that level's data must equal the one built from the full design."""

from __future__ import annotations

from socrtl.services.query_service.level import level_model
from socrtl.services.query_service.schematic import scope_graph


def test_one_level_gives_the_same_schematic_at_every_scope(compile_design):
    _root, out = compile_design("showcase_soc")
    m = out.model
    parents = {i.parent_id for i in m.instances}
    scopes = [i.path for i in m.instances if i.id in parents]
    assert len(scopes) > 10
    wrong = []
    for path in scopes:
        part = level_model(m, path)
        for detail in (False, True):
            args = (path, (), 5000, True, detail)
            full = scope_graph(m, *args, active_findings=m.check_findings).model_dump(mode="json")
            got = scope_graph(part, *args, active_findings=part.check_findings).model_dump(mode="json")
            if got != full:
                wrong.append((path, detail, sorted(k for k in full if full[k] != got.get(k))))
    assert not wrong, f"{len(wrong)} of {2 * len(scopes)} views differ, e.g. {wrong[:6]}"