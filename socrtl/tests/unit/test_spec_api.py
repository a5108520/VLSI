"""Spec Studio REST endpoints."""

from __future__ import annotations

from threading import RLock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from socrtl.apps.api import spec_routes

from .test_export import soc  # noqa: F401  (fixture: a compiled design)


class _At:
    """The fixture's model with its project root moved to a temporary folder."""

    def __init__(self, model, root):
        self._m = model
        self.project = model.project.model_copy(update={"root_dir": str(root)})

    def __getattr__(self, name):
        return getattr(self._m, name)


def test_new_check_export_with_schematic(soc, tmp_path):  # noqa: F811
    _root, _proj, m, _g = soc
    app = FastAPI()
    spec_routes.register(app, lambda: _At(m, tmp_path), RLock())
    c = TestClient(app)
    assert c.post("/api/spec/new", json={"ip": "../x"}).status_code == 422
    assert c.post("/api/spec/new", json={"ip": "top"}).status_code == 200
    assert c.post("/api/spec/new", json={"ip": "top"}).status_code == 422
    assert c.get("/api/spec").json()["specs"] == ["top"]
    assert c.post("/api/spec/check", json={"ip": "top"}).json()["problems"]
    assert c.post("/api/spec/refresh", json={"ip": "top"}).json()["changes"] == []
    one = next(s for s in c.get("/api/spec/sections?ip=top").json()["sections"] if s["id"] == "function")
    body = {"ip": "top", "id": "function", "text": "Edited in the panel.\n", "version": one["version"]}
    assert c.post("/api/spec/section", json=body).status_code == 200
    assert c.post("/api/spec/section", json=body).status_code == 422          # stale version: not overwritten
    assert c.post("/api/spec/section", json={**body, "id": "nope"}).status_code == 422
    assert c.get("/api/spec/sections?ip=../x").status_code == 422
    sch = {"nodes": [{"id": "a", "label": "u_arbiter", "x": 0, "y": 0}], "edges": []}
    written = c.post("/api/spec/export", json={"ip": "top", "schematic": sch}).json()["written"]
    with open(written, encoding="utf-8") as fh:
        h = fh.read()
    assert "<svg" in h and "Line width shows bus size" in h
    assert c.post("/api/spec/new", json={"ip": "fresh", "draft": True}).status_code == 200
    assert c.post("/api/spec/check", json={"ip": "fresh"}).status_code == 200
    assert c.post("/api/spec/refresh", json={"ip": "fresh"}).status_code == 422
    w2 = c.post("/api/spec/export", json={"ip": "fresh"}).json()["written"]
    with open(w2, encoding="utf-8") as fh:
        assert "none (draft, no RTL)" in fh.read()
