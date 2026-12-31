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
    one = next(s for s in c.get("/api/spec/sections?ip=top").json()["sections"] if s["id"] == "design")
    body = {"ip": "top", "id": "design", "text": "Edited in the panel.\n", "version": one["version"]}
    assert c.post("/api/spec/section", json=body).status_code == 200
    assert c.post("/api/spec/section", json=body).status_code == 422          # stale version: not overwritten
    assert c.post("/api/spec/section", json={**body, "id": "nope"}).status_code == 422
    assert c.get("/api/spec/sections?ip=../x").status_code == 422
    sch = {"nodes": [{"id": "a", "label": "u_arbiter", "x": 0, "y": 0}], "edges": []}
    written = c.post("/api/spec/export", json={"ip": "top", "schematic": sch}).json()["written"]
    with open(written, encoding="utf-8") as fh:
        h = fh.read()
    assert "<svg" in h and "A thick line is a bus" in h
    assert c.post("/api/spec/new", json={"ip": "fresh", "draft": True}).status_code == 200
    assert c.post("/api/spec/check", json={"ip": "fresh"}).status_code == 200
    assert c.post("/api/spec/refresh", json={"ip": "fresh"}).status_code == 422
    w2 = c.post("/api/spec/export", json={"ip": "fresh"}).json()["written"]
    with open(w2, encoding="utf-8") as fh:
        assert "none (draft, no RTL)" in fh.read()

    # tables of a draft
    assert c.get("/api/spec").json()["drafts"] == ["fresh"]
    assert c.get("/api/spec/lists?ip=top").status_code == 422
    lists = c.get("/api/spec/lists?ip=fresh").json()
    body = {"ip": "fresh", "version": lists["version"], "blocks": [{"name": "regs"}], "connections": [{"from": "clk", "to": "regs"}],
            "ports": [{"name": "clk", "direction": "input", "width": "1"}]}
    assert c.post("/api/spec/lists", json={**body, "ports": [{"name": " "}]}).status_code == 422
    assert c.post("/api/spec/lists", json=body).status_code == 200
    assert c.post("/api/spec/lists", json=body).status_code == 422          # stale version
    assert c.get("/api/spec/lists?ip=fresh").json()["ports"] == body["ports"]
    modules = c.get("/api/spec/rtl-modules").json()["modules"]
    assert modules
    pins = c.get(f"/api/spec/rtl-pins?module={modules[0]}").json()["pins"]
    assert pins and set(pins[0]) == {"name", "direction", "width"}
    assert c.get("/api/spec/rtl-pins?module=nope").status_code == 422
    design = next(x for x in c.get("/api/spec/sections?ip=fresh").json()["sections"] if x["id"] == "design")
    assert "## regs (regs)" in design["text"]
    assert "<path" in c.get("/api/spec/preview?ip=fresh").json()["html"]          # the typed clock wire is drawn
    now = c.get("/api/spec/lists?ip=fresh").json()
    now["parameters"] = [{"block": "regs", "name": "DEPTH", "value": "16"}]
    assert c.post("/api/spec/lists", json={"ip": "fresh", **now}).status_code == 200
    assert ">DEPTH<" in c.get("/api/spec/preview?ip=fresh").json()["html"]
    pic = c.post("/api/spec/image", json={"ip": "fresh", "name": "a.png", "data": "iVBORw0KGgo="}).json()["path"]
    assert c.post("/api/spec/image", json={"ip": "fresh", "name": "../a.png", "data": "iVBORw0KGgo="}).status_code == 422
    text = ("## Arbiter {#sec-arb}\n\nTable: Priorities {#tbl-prio}\n| a |\n|---|\n| 1 |\n\n"
            f"![Path]({pic}){{#fig-path}}\n\nSee [@tbl-prio], [@fig-path], [@sec-arb] and [@nope]. "
            "{red:hot} ==mark== *it* `**raw**` <script>")
    h = c.post("/api/spec/preview-section", json={"ip": "fresh", "id": "design", "text": text}).json()["html"]
    for part in (">Table 6-1</a>", ">Figure 6-1</a>", ">Section 6.1</a>", "missing reference: nope", "color:#b42318",
                 "<mark>mark</mark>", "<i>it</i>", "<code>**raw**</code>", "data:image/png;base64,", "&lt;script&gt;"):
        assert part in h, part
    assert "params" in c.get(f"/api/spec/rtl-pins?module={modules[0]}").json()
    assert c.get(f"/api/spec/for?instance={m.project.top}").json()["specs"] == ["top"]
    assert c.get("/api/spec/for?instance=nowhere").json()["specs"] == []


def test_file_routes_do_not_load_the_design(tmp_path):
    from threading import RLock

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from socrtl.apps.api import spec_routes

    def never():
        raise AssertionError("the design was loaded")

    app = FastAPI()
    spec_routes.register(app, never, RLock(), None, lambda: str(tmp_path))
    c = TestClient(app)
    assert c.get("/api/spec").json()["specs"] == []
    assert c.post("/api/spec/new", json={"ip": "d", "draft": True}).status_code == 200
    assert c.get("/api/spec").json()["drafts"] == ["d"]
    assert c.get("/api/spec/sections", params={"ip": "d"}).status_code == 200
    assert c.get("/api/spec/lists", params={"ip": "d"}).status_code == 200
    assert c.get("/api/spec/preview", params={"ip": "d"}).status_code == 200
    assert c.post("/api/spec/check", json={"ip": "d"}).status_code == 200


def test_reading_spec_files_does_not_take_the_write_lock(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from socrtl.apps.api.spec_routes import register

    class Busy:
        def __enter__(self):
            raise AssertionError("the write lock was taken")

        def __exit__(self, *exc):
            return False

    spec = tmp_path / "spec" / "ip" / "spec.yaml"
    spec.parent.mkdir(parents=True)
    spec.write_text("module: ip\ndraft: true\n")
    app = FastAPI()
    register(app, lambda: None, Busy(), root_of=lambda: tmp_path)
    client = TestClient(app)
    assert client.get("/api/spec/sections", params={"ip": "ip"}).status_code == 200
    assert client.get("/api/spec/lists", params={"ip": "ip"}).status_code == 200
    assert client.get("/api/spec/sections", params={"ip": "none"}).status_code == 422
