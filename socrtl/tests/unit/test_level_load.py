"""The schematic of one level built from only that level's data must equal the one built from the full design."""

from __future__ import annotations

from socrtl.model.persistence import SnapshotStore
from socrtl.model.persistence.blocks import load_head_info, load_level, read_blocks
from socrtl.services.query_service.level import level_model
from socrtl.services.query_service.schematic import scope_graph


def test_saved_blocks_hold_what_a_level_needs(compile_design, tmp_path):
    _root, out = compile_design("soc_v1")
    m = out.model
    with SnapshotStore(tmp_path / "b.db") as st:
        st.save(m)
    with SnapshotStore(tmp_path / "b.db", read_only=True) as st:
        top = next(i for i in m.instances if i.path == m.project.top)
        kids = read_blocks(st._conn, m.snapshot_id, "children", [top.id])
        blocks = [top.id, *(k.id for k in kids)]
        ports = read_blocks(st._conn, m.snapshot_id, "ports", blocks)
        edges = read_blocks(st._conn, m.snapshot_id, "edges", blocks)
    part = level_model(m, top.path)
    assert {k.id for k in kids} == {i.id for i in m.instances if i.parent_id == top.id}
    assert {e.id for e in part.endpoints} <= {e.id for e in ports} | {e.id for e in m.endpoints if e.instance_id == top.id}
    assert {e.id for e in part.edges} <= {e.id for e in edges}


def test_level_read_from_the_database_draws_the_same_schematic(compile_design, tmp_path):
    _root, out = compile_design("showcase_soc")
    m = out.model
    with SnapshotStore(tmp_path / "c.db") as st:
        st.save(m)
    parents = {i.parent_id for i in m.instances}
    scopes = [i.path for i in m.instances if i.id in parents]
    wrong = []
    with SnapshotStore(tmp_path / "c.db", read_only=True) as st:
        head = st.load_head(m.snapshot_id)
        full_model = st.load(m.snapshot_id)
        for path in scopes:
            part = load_level(st._conn, m.snapshot_id, path, head.project, head.compilation)
            for detail in (False, True):
                args = (path, (), 5000, True, detail)
                full = scope_graph(full_model, *args, active_findings=full_model.check_findings).model_dump(mode="json")
                got = scope_graph(part, *args, active_findings=part.check_findings).model_dump(mode="json")
                if got != full:
                    wrong.append((path, detail, sorted(k for k in full if full[k] != got.get(k))))
    assert not wrong, f"{len(wrong)} of {2 * len(scopes)} views differ, e.g. {wrong[:6]}"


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


def test_head_info_matches_the_design(compile_design, tmp_path):
    _root, out = compile_design("soc_v1")
    m = out.model
    with SnapshotStore(tmp_path / "h.db") as st:
        st.save(m)
    with SnapshotStore(tmp_path / "h.db", read_only=True) as st:
        info = load_head_info(st._conn, m.snapshot_id)
        assert load_head_info(st._conn, "snap-none") is None
    assert info["instances"] == len(m.instances) and info["endpoints"] == len(m.endpoints)
    assert sum(info["issues"].values()) == len(m.check_findings)
