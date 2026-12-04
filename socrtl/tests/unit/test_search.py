"""Pattern search, hierarchy groups, shared-source-template impact."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.search_service import SearchError, group_of, parse_query

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture
def client(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return TestClient(create_app(db, project=root / "project.yaml"))


def test_query_parsing_and_errors():
    q = parse_query('kind:port name:scan_* dir:input unconnected width:1 scope:soc_top.u_cluster')
    assert (q.kind, q.name, q.direction, q.state, q.width, q.scope) == ("port", "scan_*", "input", "open", 1, "soc_top.u_cluster")
    for bad in ("kind:wire", "dir:up", "width:x", "bogus:1", "state:maybe"):
        with pytest.raises(SearchError):
            parse_query(bad)
    assert group_of("soc_top.u_gpu.g_gpc[2].u_gpc.scan_en") == "soc_top.u_gpu.g_gpc[*].u_gpc"


def test_search_groups_replicated_objects(client):
    r = client.get("/api/search", params={"q": "kind:port name:scan_en def:gpc_top"}).json()
    assert r["total"] == 4                                          # g_gpc[0:3]
    assert [g["group"] for g in r["groups"]] == ["soc_top.u_cluster.u_accel.u_gpu.g_gpc[*].u_gpc"]
    assert r["groups"][0]["count"] == 4
    assert len(r["templates"]) == 1 and r["templates"][0]["count"] == 4        # one statement drives all four
    assert r["templates"][0]["file"].endswith("gpu_top.sv") and "scan_en" in r["templates"][0]["text"]


def test_filters_narrow_the_result(client):
    allp = client.get("/api/search", params={"q": "kind:port dir:input state:open"}).json()
    assert allp["total"] > 0 and all(h["state"] == "Open" and h["direction"] == "input" for h in allp["hits"])
    one = client.get("/api/search", params={"q": "kind:port name:scan_mode scope:soc_top.u_cluster"}).json()
    assert one["total"] >= 1 and all(h["path"].startswith("soc_top.u_cluster") for h in one["hits"])
    assert client.get("/api/search", params={"q": "kind:instance def:gpc_top"}).json()["total"] == 4
    assert client.get("/api/search", params={"q": "kind:port width:9999"}).json()["total"] == 0
    assert client.get("/api/search", params={"q": "dir:sideways"}).status_code == 422


def test_partial_selection_of_a_shared_template_is_reported_never_broadened(client):
    hits = client.get("/api/search", params={"q": "kind:port name:scan_en def:gpc_top"}).json()["hits"]
    paths = [h["path"] for h in hits]
    part = client.post("/api/search/impact", json={"paths": paths[:2]}).json()
    assert part["any_shared"] is True
    t = part["templates"][0]
    assert (t["selected"], t["affected"], t["shared"]) == (2, 4, True) and len(t["unselected_sample"]) == 2
    full = client.post("/api/search/impact", json={"paths": paths}).json()
    assert full["any_shared"] is False and full["templates"][0]["selected"] == 4
    assert client.post("/api/search/impact", json={"paths": ["soc_top.nothing"]}).status_code == 422


def test_bulk_selection_is_saved_by_name(client):
    assert client.post("/api/bulk_selections", json={"name": "scan", "paths": ["soc_top.a"], "query": "q"}).json()["count"] == 1
    assert [r["name"] for r in client.get("/api/bulk_selections").json()] == ["scan"]
    assert client.post("/api/bulk_selections", json={"name": "bad name", "paths": ["x"]}).status_code == 422


def test_flip_flop_list_from_the_compiled_processes(client):
    r = client.get("/api/search", params={"q": "kind:signal driver:ff"}).json()
    paths = {h["path"]: h for h in r["hits"]}
    acc = [p for p in paths if p.endswith(".u_gpc.acc")]
    assert len(acc) == 4 and paths[acc[0]]["driver"] == ["always_ff"] and paths[acc[0]]["kind"] == "variable"
    assert paths[acc[0]]["declared"]["file"] == "rtl/gpc_top.sv" and paths[acc[0]]["range"] == "[7:0]"
    assert any(p.endswith("u_cpu.cfg_o") and paths[p]["kind"] == "port" for p in paths)       # output ports assigned in always_ff
    assert not any(p.endswith(".done_o") for p in paths)                                     # continuous assign: not a flop
    comb = client.get("/api/search", params={"q": "kind:signal driver:assign name:done_o"}).json()
    assert comb["total"] == 4 and comb["hits"][0]["driver"] == ["assign"]
    assert client.get("/api/search", params={"q": "driver:clocked"}).status_code == 422


def test_search_export_csv_txt_json_and_selection(client):
    q = "kind:signal driver:ff"
    total = client.get("/api/search", params={"q": q}).json()["total"]
    r = client.post("/api/search/export", json={"query": q, "format": "csv", "filename": "flops"})
    assert r.status_code == 200 and 'filename="flops.csv"' in r.headers["content-disposition"]
    lines = r.text.splitlines()
    assert lines[0].startswith("path,name,kind,direction,width,range,module,state,driver,declared_file")
    assert len(lines) == total + 1 and int(r.headers["x-row-count"]) == total
    txt = client.post("/api/search/export", json={"query": q, "format": "txt"}).text.splitlines()
    sel = txt[:2]
    js = client.post("/api/search/export", json={"query": q, "format": "json", "paths": sel}).json()
    assert js["count"] == 2 and [x["path"] for x in js["rows"]] == sel and js["rows"][0]["driver"] == "always_ff"
    tsv = client.post("/api/search/export", json={"query": q, "format": "tsv", "paths": sel}).text
    assert tsv.splitlines()[0].split("\t")[0] == "path"
    bad = client.post("/api/search/export", json={"query": q, "format": "csv", "paths": ["soc_top.nope"]})
    assert bad.status_code == 422 and "not results" in bad.json()["detail"]
    assert client.post("/api/search/export", json={"query": q, "format": "xlsx"}).status_code == 422
