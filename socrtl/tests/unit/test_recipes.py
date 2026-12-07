"""Recipes: change sets saved once and replayed on a new delivery of the original design."""

from __future__ import annotations

import warnings

import pytest
import yaml
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services import recipe_service as RS
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

CONNECT = {"operation": "connect", "source": "soc_top.scan_mode", "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
           "strategy": "PROMOTE_THROUGH_PORTS"}


def env(design, tmp_path, tag):
    root = design("soc_v1")
    db = tmp_path / tag / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / tag / "chg"))


def open_inputs(c) -> set[str]:
    return {f["endpoint_path"] for f in c.get("/api/findings").json() if f["check_id"] == "CONN001"}


def test_record_from_a_change_set_and_replay_on_a_new_delivery(design, tmp_path):
    root, c = env(design, tmp_path, "a")
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    assert p["status"] == "VALIDATED"
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    r = c.post("/api/recipes", json={"name": "hook_scan", "description": "scan_mode to the gpu", "plan_ids": [p["plan_id"]]})
    assert r.status_code == 200, r.text
    f = root / "recipes" / "hook_scan.yaml"
    data = yaml.safe_load(f.read_text())
    assert data["steps"][0]["operations"][0]["destination"] == CONNECT["destination"]     # semantic operations, not a patch
    assert c.get("/api/recipes").json()["recipes"][0]["steps"] == 1
    assert c.post("/api/recipes", json={"name": "hook_scan", "plan_ids": [p["plan_id"]]}).status_code == 422   # exists

    # a new delivery of the original design: replay the recipe file there
    root2, c2 = env(design, tmp_path, "b")
    (root2 / "recipes").mkdir()
    (root2 / "recipes" / "hook_scan.yaml").write_text(f.read_text())
    gpu = CONNECT["destination"]
    assert gpu in open_inputs(c2)
    dry = c2.post("/api/recipes/hook_scan/run", json={"apply": False}).json()
    assert dry["steps"][0]["status"] == "VALIDATED" and gpu in open_inputs(c2)           # dry run writes nothing
    run = c2.post("/api/recipes/hook_scan/run", json={}).json()
    assert run["ok"] and run["applied"] == 1 and run["steps"][0]["status"] == "APPLIED", run
    assert gpu not in open_inputs(c2)                                                    # rebuilt after the step
    snaps = c2.get("/api/snapshots").json()
    assert snaps[-1]["checkpoint"] is True                                               # a run ends with a checkpoint
    assert any(h["plan_id"] == run["steps"][0]["plan_id"] for h in c2.get("/api/edit/history").json())   # revertible
    again = c2.post("/api/recipes/hook_scan/run", json={}).json()                         # nothing left to do
    assert again["applied"] == 0 and again["steps"][0]["status"] in ("ALREADY_DONE", "REJECTED"), again


def test_variables_explicit_steps_errors_and_stop_on_failure(design, tmp_path):
    root, c = env(design, tmp_path, "a")
    steps = [{"title": "scan", "operations": [{**CONNECT, "source": "${SRC}"}]},
             {"title": "bad", "operations": [{"operation": "connect", "source": "soc_top.nope", "destination": "soc_top.u_cpu.irq_i"}]},
             {"title": "never", "operations": [{"operation": "disconnect", "port": "soc_top.u_cpu.irq_i"}]}]
    assert c.post("/api/recipes", json={"name": "v", "steps": steps}).status_code == 200
    assert c.get("/api/recipes/v").json()["uses"] == ["SRC"]
    nov = c.post("/api/recipes/v/run", json={"apply": False})
    assert nov.status_code == 422 and "SRC" in nov.json()["detail"]                       # a variable without a value
    run = c.post("/api/recipes/v/run", json={"variables": {"SRC": "soc_top.scan_mode"}}).json()
    assert "steps" in run, run
    st = [s["status"] for s in run["steps"]]
    assert st[0] == "APPLIED" and st[1] in ("REJECTED", "ERROR") and st[2] == "SKIPPED" and not run["ok"]
    resume = c.post("/api/recipes/v/run", json={"from_step": 3, "apply": False}).json()   # fix / continue from a step
    assert [s["index"] for s in resume["steps"]] == [3]
    bad = c.post("/api/recipes", json={"name": "x", "steps": [{"operations": [{"operation": "teleport"}]}]})
    assert bad.status_code == 422 and "step 1" in bad.json()["detail"]
    assert c.post("/api/recipes", json={"name": "bad name!", "steps": steps}).status_code == 422
    assert c.delete("/api/recipes/v").status_code == 200 and c.get("/api/recipes/v").status_code == 404


def test_recipe_file_validation():
    with pytest.raises(RS.RecipeError, match="steps"):
        RS.validate({"name": "a"})
    r = RS.validate({"name": "a", "variables": {"N": 3}, "steps": [{"operations": [{"operation": "add_port", "module": "m",
                                                                                     "name": "p", "direction": "input"}]}]})
    assert r["steps"][0]["title"] == "add_port p"
