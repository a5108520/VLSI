"""Validated save of RTL edited as text (GUI editor / IDE) + IDE sync (stale detection)."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
F = "rtl/dma_top.sv"


@pytest.fixture
def env(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def rel_of(client, name):
    return next(f["rel_path"] for f in [{"rel_path": r} for r in
                [x for x in _files(client)]] if f["rel_path"].endswith(name))


def _files(client):
    return [c["rel_path"] for c in client.get("/api/stale").json()["changed"]] or []


def plan(client, rel, text):
    r = client.post("/api/edit/plan", json={"operations": [{"operation": "edit_file", "file": rel, "new_text": text}]})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_valid_text_edit_is_validated_then_applied_and_the_design_follows(env):
    root, c = env
    rel = next(p for p in ("rtl/gpu_top.sv",) if (root / p).is_file())
    old = (root / rel).read_text()
    p = plan(c, rel, old + "\n// reviewed in the GUI\n")
    assert p["status"] == "VALIDATED", p
    assert "reviewed in the GUI" in p["patch"] and p["validation"]["passed"]
    assert (root / rel).read_text() == old                              # nothing written before apply
    a = c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True})
    assert a.status_code == 200 and (root / rel).read_text().endswith("// reviewed in the GUI\n")
    assert c.post("/api/recompile").json()["status"] == "ok"


def test_a_text_edit_that_breaks_the_build_is_blocked_with_the_error(env):
    root, c = env
    rel = "rtl/gpu_top.sv"
    p = plan(c, rel, (root / rel).read_text().replace("endmodule", "endmodul"))
    assert p["status"] == "FAILED"
    assert any(s["status"] == "FAIL" for s in p["validation"]["stages"])
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code in (409, 422)


def test_unknown_and_unchanged_files_are_refused(env):
    root, c = env
    assert plan(c, "rtl/nothing.sv", "x")["status"] == "REJECTED"
    rel = "rtl/gpu_top.sv"
    p = plan(c, rel, (root / rel).read_text())
    assert p["status"] == "REJECTED" and any("nothing changed" in x["detail"] for x in p["preconditions"] if not x["ok"])


def test_edit_reports_the_semantic_delta_without_judging_it(env):
    root, c = env
    rel = "rtl/gpu_top.sv"
    text = (root / rel).read_text()
    # a harmless but real change: a new local signal
    p = plan(c, rel, text.replace("endmodule", "    logic spare_w;\nendmodule", 1))
    assert p["status"] == "VALIDATED"
    assert "delta" in p["validation"]


def test_ide_sync_reports_files_changed_outside_the_gui(env):
    root, c = env
    assert c.get("/api/stale").json()["changed"] == []
    (root / "rtl/gpu_top.sv").write_text((root / "rtl/gpu_top.sv").read_text() + "\n// edited in an IDE\n")
    ch = c.get("/api/stale").json()["changed"]
    assert [x["rel_path"] for x in ch] == ["rtl/gpu_top.sv"] and ch[0]["state"] == "changed"
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert c.get("/api/stale").json()["changed"] == []


def test_ide_sync_hashes_a_file_again_only_when_it_changed(env, monkeypatch):
    """Polled every few seconds: a big design on a share must not be re-read on each poll."""
    import hashlib

    root, c = env
    assert c.get("/api/stale").json()["changed"] == []
    calls = []
    real = hashlib.sha256
    monkeypatch.setattr(hashlib, "sha256", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    assert c.get("/api/stale").json()["changed"] == [] and calls == []     # unchanged: nothing read again
    f = root / "rtl/gpu_top.sv"
    f.write_text(f.read_text() + "\n// edited\n")
    assert [x["rel_path"] for x in c.get("/api/stale").json()["changed"]] == ["rtl/gpu_top.sv"] and len(calls) == 1
