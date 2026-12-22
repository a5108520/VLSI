"""GET /api/logic: on-demand extraction, cache, progressive expansion, errors."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.logic_service.service import cache_stats, clear_cache
from socrtl.services.project_service import load_project

from .test_logic_builder import GLUE, MANY

warnings.filterwarnings("ignore", category=DeprecationWarning)


def client_for(tmp_path, name, text):
    root = tmp_path / name
    root.mkdir()
    (root / f"{name}.sv").write_text(text, encoding="utf-8")
    (root / "project.yaml").write_text(
        f"schema_version: '1.0'\nproject: {{name: {name}, top: {name}}}\nsources:\n  - language: systemverilog\n    files: [{name}.sv]\n",
        encoding="utf-8")
    db = tmp_path / f"{name}.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


@pytest.fixture(autouse=True)
def fresh_cache():
    clear_cache()
    yield
    clear_cache()


def test_first_request_extracts_and_the_second_is_cached(tmp_path):
    c = client_for(tmp_path, "glue", GLUE)
    a = c.get("/api/logic", params={"instance": "glue"}).json()
    assert a["cached"] is False and a["graph"]["partial"] is False
    ops = {n["op"] for n in a["graph"]["nodes"]}
    assert {"AND", "MUX", "EQ", "DFF", "ROR"} <= ops                       # both paths, no trace needed
    b = c.get("/api/logic", params={"instance": "glue"}).json()
    assert b["cached"] is True and b["graph"] == a["graph"]
    s = c.get("/api/logic/stats").json()
    assert (s["hits"], s["misses"], s["hit_rate"]) == (1, 1, 0.5)


def test_nothing_is_extracted_until_it_is_asked_for(tmp_path):
    c = client_for(tmp_path, "glue", GLUE)
    c.get("/api/summary")                                                  # the abstract schematic path
    c.get("/api/graph", params={"scope": "glue"})
    assert cache_stats()["misses"] == 0 and cache_stats()["entries"] == 0


def test_expand_continues_from_the_boundary_until_the_graph_is_complete(tmp_path):
    c = client_for(tmp_path, "many", MANY)
    full = c.get("/api/logic", params={"instance": "many", "max_ops": 1000}).json()["graph"]
    first = c.get("/api/logic", params={"instance": "many", "max_ops": 3}).json()["graph"]
    assert first["partial"] and first["boundaries"]
    ids = {n["id"] for n in first["nodes"] if n["op"] != "EXPAND"}
    pending = first["boundaries"][0]["pending"]
    while pending:
        nxt = c.get("/api/logic", params={"instance": "many", "max_ops": 3, "only": ",".join(pending)}).json()["graph"]
        ids |= {n["id"] for n in nxt["nodes"] if n["op"] != "EXPAND"}
        pending = nxt["boundaries"][0]["pending"] if nxt["boundaries"] else []
    assert ids == {n["id"] for n in full["nodes"]}                         # nothing silently omitted


def test_unknown_instance_is_404_and_bad_limit_is_422(tmp_path):
    c = client_for(tmp_path, "glue", GLUE)
    assert c.get("/api/logic", params={"instance": "nope"}).status_code == 404
    assert c.get("/api/logic", params={"instance": "glue", "max_ops": 0}).status_code == 422


def test_a_changed_design_is_never_answered_from_the_old_cache(tmp_path):
    c1 = client_for(tmp_path, "glue", GLUE)
    a = c1.get("/api/logic", params={"instance": "glue"}).json()["graph"]
    (tmp_path / "v2").mkdir()
    c2 = client_for(tmp_path / "v2", "glue", GLUE.replace("8'hA5", "8'h5A"))
    b = c2.get("/api/logic", params={"instance": "glue"}).json()
    assert b["cached"] is False and b["graph"]["snapshot_id"] != a["snapshot_id"]
    assert "8'h5A" in {n["label"] for n in b["graph"]["nodes"]}


def test_nodes_can_be_traced_to_the_rtl_source(tmp_path):
    c = client_for(tmp_path, "glue", GLUE)
    r = c.get("/api/logic", params={"instance": "glue"}).json()
    nodes = {n["label"]: n for n in r["graph"]["nodes"] if n["op"] not in ("SIGNAL",)}
    eq = r["regions"][nodes["EQ"]["region_id"]]
    assert eq["file"].endswith("glue.sv") and eq["origin"] in ("DIRECT_SOURCE", "direct")
    line = GLUE.splitlines()[eq["start_line"] - 1]
    assert "selected_data == 8'hA5" in line                                  # the line it points at really holds the expression
    assert nodes["EQ"]["expr_text"] == "selected_data == 8'hA5"
    assert all(n["region_id"] in r["regions"] for n in r["graph"]["nodes"] if n["region_id"])
