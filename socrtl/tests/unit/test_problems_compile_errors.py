"""The Problems list of a FAILED build shows its compile errors.

A failed build has no design checks (they need an elaborated design), and Problems listed only design checks, so the
"Show the errors" button of the empty-design banner opened an empty list. /api/findings now returns the compile errors
of a failed build as COMPILE rows, each with its file and line, and the RTL view opens at the error."""

from __future__ import annotations

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project


def client_for(design, tmp_path, name):
    root = design(name)
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir(exist_ok=True)
    with SnapshotStore(db) as st:
        m = CompilationManager(st).compile_project(load_project(root / "project.yaml")).model
    return TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg")), m


def test_a_failed_build_lists_its_compile_errors_as_problems(design, tmp_path):
    c, m = client_for(design, tmp_path, "unknown_module")
    assert m.compilation.status.value != "ok"
    errors = [d for d in m.diagnostics if d.severity.value in ("error", "fatal")]
    rows = c.get("/api/findings").json()
    comp = [r for r in rows if r["check_id"] == "COMPILE"]
    assert len(comp) == len(errors) > 0
    r = comp[0]
    assert r["severity"] == "error" and r["file"] == "rtl/top.sv" and r["line"] and not r["waived"]
    assert {x["id"] for x in comp} == {d.id for d in errors}
    # the "errors only" filter keeps them, a warnings filter does not; clicking a row opens the error's line
    assert len([x for x in c.get("/api/findings", params={"severity": "error"}).json() if x["check_id"] == "COMPILE"]) == len(comp)
    assert not [x for x in c.get("/api/findings", params={"severity": "warning"}).json() if x["check_id"] == "COMPILE"]
    src = c.get("/api/source", params={"object": r["id"]}).json()
    assert src["rel_path"] == "rtl/top.sv" and src["start_line"] == r["line"]


def test_a_good_build_has_no_compile_rows(design, tmp_path):
    c, m = client_for(design, tmp_path, "mixed_soc")
    assert m.compilation.status.value == "ok"
    assert not [r for r in c.get("/api/findings").json() if r["check_id"] == "COMPILE"]
