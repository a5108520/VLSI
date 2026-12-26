"""Tests for search_service optimizations, server-side hierarchy search, and big-design responsiveness."""

from __future__ import annotations

import subprocess
import sys
import time
import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.pattern import PatternError
from socrtl.services.project_service import load_project
from socrtl.services.query_service import QueryService
from socrtl.services.search_service import run_search

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture(scope="module")
def real_design(tmp_path_factory):
    root = tmp_path_factory.mktemp("real2")
    subprocess.run([sys.executable, "-m", "socrtl.tests.perf.gen_real", str(root), "--gpus", "2"], check=True)
    proj = root / "project.yaml"
    db = root / "real.db"
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(proj))
    return proj, db, out.model


def test_hierarchy_search_and_api(real_design):
    proj, db, m = real_design
    q = QueryService(m)
    res = q.hierarchy_search("alu", limit=50)
    assert res["matches"] > 0 and res["rows"]
    # Every matched leaf has its ancestors emitted before it
    paths = [r["path"] for r in res["rows"]]
    assert paths[0] == m.project.top
    assert any(r["definition"] == "alu" for r in res["rows"])

    trunc = q.hierarchy_search("u_", limit=5)
    assert trunc["matches"] == 5 and trunc["truncated"] is True

    with pytest.raises(PatternError):
        q.hierarchy_search("re:(")

    c = TestClient(create_app(db, project=proj))
    r = c.get("/api/hierarchy/search", params={"q": "fifo", "limit": 20})
    assert r.status_code == 200
    assert r.json()["matches"] > 0
    assert c.get("/api/hierarchy/search", params={"q": "re:("}).status_code == 422


def test_search_optimizations_parity_and_speed(real_design):
    _, _, m = real_design
    # Warm context + indexes
    run_search(m, "kind:port name:clk")

    t0 = time.perf_counter()
    r_exact = run_search(m, "kind:port name:clk")
    dt_exact = time.perf_counter() - t0
    assert r_exact["total"] > 0 and dt_exact < 1.0
    assert all(h["name"].lower() == "clk" for h in r_exact["hits"])

    t0 = time.perf_counter()
    r_def = run_search(m, "kind:port def:alu dir:input")
    dt_def = time.perf_counter() - t0
    assert r_def["total"] > 0 and dt_def < 1.0
    assert all(h["definition"] == "alu" and h["direction"] == "input" for h in r_def["hits"])

    t0 = time.perf_counter()
    r_scope = run_search(m, "kind:port scope:soc_top.g_gpu[0].u_gpu.g_gpc[0] name:rst_*")
    dt_scope = time.perf_counter() - t0
    assert r_scope["total"] > 0 and dt_scope < 1.0
    assert all("g_gpu[0].u_gpu.g_gpc[0]" in h["path"] and h["name"].startswith("rst_") for h in r_scope["hits"])

    t0 = time.perf_counter()
    r_ff = run_search(m, "kind:signal driver:ff", limit=25)
    dt_ff = time.perf_counter() - t0
    assert r_ff["total"] > 25 and r_ff["truncated"] is True and len(r_ff["hits"]) == 25 and dt_ff < 2.0
    assert sum(g["count"] for g in r_ff["groups"]) == r_ff["total"]
    assert all("always_ff" in h["driver"] for h in r_ff["hits"])

    r_inst = run_search(m, "kind:instance def:reg_slice", limit=10)
    assert r_inst["total"] > 10 and r_inst["truncated"] is True and len(r_inst["hits"]) == 10
    assert sum(g["count"] for g in r_inst["groups"]) == r_inst["total"]
