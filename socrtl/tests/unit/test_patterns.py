"""One pattern syntax (glob / regex) for pattern search, the path finder, the CLI and the GUI filters."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

import shutil
from pathlib import Path

from socrtl.apps.api.app import create_app
from socrtl.apps.cli.main import app as cli
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.query_service import QueryService
from socrtl.services.pattern import PatternError, compile_pattern, glob_regex, is_pattern, scope_matcher
from socrtl.services.search_service import SearchError, run_search

GPU = "soc_top.u_cluster.u_accel.u_gpu"
SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"


@pytest.fixture(scope="module")
def soc_v1_db(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("pat") / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl"))
    db = root.parent / "design.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return db


@pytest.fixture(scope="module")
def soc_v1_query(soc_v1_db) -> QueryService:
    with SnapshotStore(soc_v1_db) as st:
        return QueryService.from_store(st, st.latest_snapshot_id())


@pytest.fixture(scope="module")
def soc_v1_model(soc_v1_query):
    return soc_v1_query.model


def test_literal_glob_regex():
    assert compile_pattern("scan_en")("SCAN_EN") and not compile_pattern("scan_en")("scan_en2")
    assert compile_pattern("scan", "substring")("u_scan_x")
    assert compile_pattern("soc_top.*.clk")("soc_top.u_cpu.clk")
    assert not compile_pattern("soc_top.*.clk")("soc_top.u_a.u_b.clk")          # * never crosses a level
    assert compile_pattern("soc_top.**.clk")("soc_top.u_a.u_b.clk")
    assert compile_pattern("g_gpc[2].u_?pc")("g_gpc[2].u_gpc")                  # [ ] are literal
    assert not compile_pattern("g_gpc[2].u_gpc")("g_gpc2.u_gpc")
    assert compile_pattern("re:_(i|o)$")("data_o") and compile_pattern("/^irq/")("irq_x")
    assert not compile_pattern("/^irq/")("x_irq")
    assert is_pattern("a*") and is_pattern("re:x") and is_pattern("/x/") and not is_pattern("soc_top.a")
    assert glob_regex("a.*") == r"a\.[^.]*"
    with pytest.raises(PatternError, match="bad regular expression"):
        compile_pattern("re:(")


def test_scope_matcher_prefix_and_ancestors():
    lit = scope_matcher("soc_top.u_cluster")
    assert lit("soc_top.u_cluster.u_accel.x") and lit("soc_top.u_cluster") and not lit("soc_top.u_clusterx")
    pat = scope_matcher("soc_top.*.u_accel")
    assert pat("soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc") and not pat("soc_top.u_cpu")


def test_search_takes_patterns(soc_v1_model):
    r = run_search(soc_v1_model, "kind:port name:re:^scan scope:soc_top.*.u_accel")
    assert r["total"] == 10 and all(h["name"].startswith("scan") for h in r["hits"])
    r = run_search(soc_v1_model, "kind:instance def:gp?_top")
    assert {h["definition"] for h in r["hits"]} == {"gpu_top", "gpc_top"} and r["total"] == 5
    r = run_search(soc_v1_model, f"kind:port scope:{GPU}.g_gpc[*].u_gpc name:scan_*")
    assert r["total"] == 8
    with pytest.raises(SearchError, match="bad regular expression"):
        run_search(soc_v1_model, "name:re:(")


def test_find_paths_over_patterns(soc_v1_query):
    r = soc_v1_query.find_paths("soc_top.dft_en", "soc_top.u_cluster.**.scan*")
    assert r["sources"] == 1 and r["destinations"] == 10 and r["found"] == 5
    hops = [len(p["edges"]) for p in r["paths"]]
    assert hops == sorted(hops) and hops[0] == 2                              # shortest first
    assert r["paths"][0]["edges"][-1]["target"] == "soc_top.u_cluster.u_accel.scan_enable"
    r = soc_v1_query.find_paths(r"re:^soc_top\.u_cpu\.m_aw", "soc_top.u_noc.*")
    assert r["sources"] == 3 and r["found"] >= 3


def test_api_path_patterns(soc_v1_db):
    c = TestClient(create_app(db_path=soc_v1_db))
    r = c.get("/api/path", params={"src": "soc_top.dft_en", "dst": "soc_top.u_cluster.**.scan*"}).json()
    assert r["found"] == 5 and len(r["paths"]) == 5
    r = c.get("/api/paths", params={"src": "soc_top.dft_en", "dst": "soc_top.u_cluster.**.scan*", "max_paths": 2}).json()
    assert len(r["paths"]) == 2 and r["truncated"]
    assert c.get("/api/path", params={"src": "soc_top.dft_en", "dst": "re:("}).status_code == 422
    single = c.get("/api/path", params={"src": "soc_top.dft_en", "dst": f"{GPU}.g_gpc[0].u_gpc.scan_en"}).json()
    assert single["mode"] == "path" and single["edges"]                       # literals: unchanged answer


def test_cli_path_and_search(soc_v1_db):
    run = CliRunner()
    r = run.invoke(cli, ["path", "soc_top.dft_en", "soc_top.u_cluster.**.scan*", "--db", str(soc_v1_db)])
    assert r.exit_code == 0, r.output
    assert r.output.startswith("5 path(s)") and "scan_enable" in r.output
    r = run.invoke(cli, ["search", "kind:instance def:gp?_top", "--db", str(soc_v1_db)])
    assert r.exit_code == 0 and r.output.startswith("5 hit(s)")
    r = run.invoke(cli, ["search", "name:re:(", "--db", str(soc_v1_db)])
    assert r.exit_code != 0 and "bad regular expression" in r.output
