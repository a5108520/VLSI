"""Demo soc_v1_rs: add a top port `rs`, then fan it out to every dangling deep `rs` input in ONE validated plan.

Destinations: the 4 copies of the generate statement g_gpc[i].u_gpc (depth 5, one shared statement in gpu_top) and two
plain instances u_pwr0 / u_pwr1 (depth 3, in accel_top). The route through u_cluster / u_accel is built once and reused.
"""

from __future__ import annotations

import re
import warnings

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
G = "soc_top.u_cluster.u_accel.u_gpu.g_gpc"
A = "soc_top.u_cluster.u_accel"
DEEP = [f"{G}[{i}].u_gpc.rs" for i in range(4)] + [f"{A}.u_pwr0.rs", f"{A}.u_pwr1.rs"]


def reasons(p):
    return " | ".join(x["detail"] or x["description"] for x in p["preconditions"] if not x["ok"])


def make(design, tmp_path):
    root = design("soc_v1_rs")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def run(c, ops):
    p = c.post("/api/edit/plan", json={"operations": ops}).json()
    assert p["status"] == "VALIDATED", (reasons(p), p.get("validation"))
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    return p


def test_add_top_port_then_fan_out_to_every_deep_rs(design, tmp_path):
    root, c = make(design, tmp_path)
    found = c.get("/api/search", params={"q": "kind:port name:rs dir:input state:open"}).json()
    assert sorted(h["path"] for h in found["hits"]) == sorted(DEEP)

    run(c, [{"operation": "add_port", "module": "soc_top", "name": "rs", "direction": "input"}])
    # a partial selection of the shared generate statement is refused, never widened
    part = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_connect", "destinations": DEEP[:2],
                                                          "source": "soc_top.rs", "strategy": "PROMOTE_THROUGH_PORTS"}]}).json()
    assert part["status"] == "REJECTED" and "2 of 4 selected" in reasons(part)

    p = run(c, [{"operation": "bulk_connect", "destinations": DEEP, "source": "soc_top.rs",
                 "strategy": "PROMOTE_THROUGH_PORTS"}])
    rep = p["report"]["bulk_connect"]
    assert [r["kind"] for r in rep].count("template") == 1 and next(r for r in rep if r["kind"] == "template")["shared_by"] == 4
    # the route is built once: one new input `rs` in each of cluster_top, accel_top, gpu_top
    for f in ("cluster_top", "accel_top", "gpu_top"):
        assert (root / f"rtl/{f}.sv").read_text().count("input logic rs") == 1, f
    gpu = (root / "rtl/gpu_top.sv").read_text()
    assert len(re.findall(r"\.rs\s*\(rs\)", gpu)) == 1          # ONE edit of the shared generate statement
    acc = (root / "rtl/accel_top.sv").read_text()
    assert ".rs    ()" not in acc and len(re.findall(r"\.rs\s*\(rs\)", acc)) == 3   # u_gpu + u_pwr0 + u_pwr1
    left = c.get("/api/search", params={"q": "kind:port name:rs dir:input state:open"}).json()
    assert left["total"] == 0
    for d in DEEP:  # every deep rs is now driven from the top port
        r = c.get("/api/trace", params={"endpoint": d, "direction": "drivers"}).json()
        assert "soc_top.rs" in str(r), d
