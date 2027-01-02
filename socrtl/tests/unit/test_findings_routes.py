"""The summary and page routes agree with ``GET /api/findings``, from the light view and after a full load."""

from __future__ import annotations

from fastapi.testclient import TestClient

from socrtl.apps.api.app import create_app
from socrtl.model.persistence import SnapshotStore


def test_summary_and_pages_agree_with_the_full_list(compile_design, tmp_path):
    root, out = compile_design("soc_v1")
    with SnapshotStore(tmp_path / "f.db") as st:
        st.save(out.model)
    c = TestClient(create_app(tmp_path / "f.db", root / "project.yaml"))
    first = c.get("/api/findings/summary").json()          # answered before anything loads the design
    every = c.get("/api/findings").json()
    assert every and first["total"] == len(every)
    got = []
    while True:
        p = c.get("/api/findings/page", params={"offset": len(got), "limit": 2, "waived": True}).json()
        got += p["items"]
        if not p["items"]:
            break
    assert sorted(f["id"] for f in got) == sorted(f["id"] for f in every)
    one = every[0]
    assert c.get("/api/findings/page", params={"id": one["id"]}).json()["items"][0]["message"] == one["message"]
    c.get("/api/instance", params={"path": out.model.project.top})   # now the design is loaded
    assert c.get("/api/findings/summary").json() == first
    assert c.get("/api/findings/page", params={"q": "re:("}).status_code == 422
    assert c.get("/api/findings/page", params={"severity": "none"}).json()["filtered"] == 0