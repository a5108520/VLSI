"""Backend behaviour the schematic edit menus rely on.

* accept_new_findings: an edit that is correct but leaves new error findings (a net without its driver) fails the
  diagnostics stage unless the engineer explicitly accepts them; accepted findings are listed and recorded.
* bulk_connect with PROMOTE_THROUGH_PORTS and mode=reconnect replaces an existing binding when the source is already
  visible in the destination's scope (the schematic always sends that strategy for hierarchical sources).
"""

from __future__ import annotations

import json
import warnings

import pytest

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
S = "soc_top"


def make(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def plan(c, ops, **kw):
    return c.post("/api/edit/plan", json={"operations": ops, **kw}).json()


def test_disconnecting_a_driver_needs_explicit_acceptance(design, tmp_path):
    _, c = make(design, tmp_path)
    ops = [{"operation": "disconnect", "port": f"{S}.u_noc.s0_awready"}]
    p = plan(c, ops)
    assert p["status"] == "FAILED" and p["validation"]["new_errors"] == ["CONN003 soc_top.cpu_awready"]
    ok = plan(c, ops, accept_new_findings=True)
    assert ok["status"] == "VALIDATED", ok["validation"]
    assert ok["validation"]["accepted_findings"] == ["CONN003 soc_top.cpu_awready"] and not ok["validation"]["new_errors"]
    assert ok["report"]["accepted_findings"] == ["CONN003 soc_top.cpu_awready"]
    stage = next(s for s in ok["validation"]["stages"] if s["name"] == "diagnostics")
    assert stage["status"] == "PASS" and "accepted" in stage["detail"]
    # every other stage still applies: a wrong edit is not rescued by accepting findings
    bad = plan(c, [{"operation": "reconnect", "source": "soc_top.status_o", "destination": f"{S}.u_smmu.bypass"}], accept_new_findings=True)
    assert bad["status"] in ("REJECTED", "FAILED")


def test_accepted_findings_are_recorded_in_the_change_set(design, tmp_path):
    _, c = make(design, tmp_path)
    ok = plan(c, [{"operation": "disconnect", "port": f"{S}.u_noc.s0_awready"}], accept_new_findings=True)
    stored = json.loads((tmp_path / "chg" / ok["plan_id"] / "change-plan.json").read_text())
    assert stored["report"]["accepted_findings"] == ["CONN003 soc_top.cpu_awready"]


def test_routed_bulk_reconnect_replaces_a_binding_in_the_same_scope(design, tmp_path):
    root, c = make(design, tmp_path)
    p = plan(c, [{"operation": "bulk_connect", "source": "soc_top.scan_mode", "mode": "reconnect",
                  "strategy": "PROMOTE_THROUGH_PORTS", "destinations": [f"{S}.u_smmu.bypass", f"{S}.u_noc.s1_awvalid"]}])
    assert p["status"] == "VALIDATED", p["preconditions"]
    assert ".bypass (scan_mode)" in p["patch"].replace("  ", " ") or "(scan_mode)" in p["patch"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert "(scan_mode)" in (root / "rtl/soc_top.sv").read_text()


def test_disconnecting_a_hierarchical_instance_port_validates(design, tmp_path):
    """u_cluster.clk also drives the instances INSIDE u_cluster: those inner edges stay, and must not count as 'still
    connected' (the bug: semantic failed with 'a port-binding edge to ... still exists' for every non-leaf instance)."""
    _, c = make(design, tmp_path)
    p = plan(c, [{"operation": "disconnect", "port": f"{S}.u_cluster.clk"}], accept_new_findings=True)
    assert p["status"] == "VALIDATED", p["validation"]
    sem = next(s for s in p["validation"]["stages"] if s["name"] == "semantic")
    assert sem["status"] == "PASS"


def test_failed_change_set_can_be_applied_after_review_with_a_reason(design, tmp_path):
    root, c = make(design, tmp_path)
    ops = [{"operation": "disconnect", "port": f"{S}.u_noc.s0_awready"}]
    p = plan(c, ops)                                                    # FAILED: leaves a new undriven net
    assert p["status"] == "FAILED"
    chk = c.get(f"/api/edit/plans/{p['plan_id']}/override").json()
    assert chk == {"validated": False, "allowed": True, "blockers": []}
    r = c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True})
    assert r.status_code == 409 and "override" in r.json()["detail"]   # never without an explicit reason
    r = c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True, "override_reason": "bring-up"})
    assert r.status_code == 200 and r.json()["override"]
    hist = c.get("/api/edit/history").json()[0]
    assert hist["override"]["reason"] == "bring-up" and hist["override"]["new_errors"] == ["CONN003 soc_top.cpu_awready"]
    assert c.post("/api/edit/revert", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200


def test_override_never_applies_a_patch_that_does_not_build(tmp_path):
    from socrtl.services.transformation_service.models import Stage, ValidationResult
    from socrtl.services.validation_service.changes import ChangeSetError, apply_change_set, override_blockers

    class P:  # just enough of a plan for the gate
        validation = ValidationResult(passed=False, stages=[Stage(name="patch_consistency", status="PASS"),
                                                            Stage(name="workspace", status="PASS"),
                                                            Stage(name="parse", status="PASS"),
                                                            Stage(name="compile", status="FAIL", detail="syntax error")])
    assert override_blockers(P()) == ["compile: syntax error", "elaborate: did not run"]
    with pytest.raises(ChangeSetError, match="does not build"):
        apply_change_set(P(), tmp_path, override_reason="please")
