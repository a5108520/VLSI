"""The first screen served from the per-block rows must equal what the app answers after loading the design."""

from __future__ import annotations

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.query_service.light import LightView


def test_first_screen_equals_the_full_load(compile_design, tmp_path):
    root, out = compile_design("soc_v1")
    m = out.model
    db = tmp_path / "l.db"
    with SnapshotStore(db) as st:
        st.save(m)
    top = m.project.top
    calls = ["/api/summary", "/api/hierarchy?depth=2", "/api/findings", f"/api/graph?scope={top}",
             f"/api/graph?scope={top}&detail=true"]
    lv = LightView(db, m.snapshot_id)
    assert lv.summary() is not None and lv.hierarchy(2, None, True) is not None and lv.graph(top, (), 400, True, False)
    c = TestClient(create_app(db, root / "project.yaml"))
    light = [c.get(u).json() for u in calls]          # nothing is loaded yet
    assert c.get("/api/children", params={"path": top}).status_code == 200   # loads the design
    full = [c.get(u).json() for u in calls]
    for url, a, b in zip(calls, light, full):
        assert a == b, url