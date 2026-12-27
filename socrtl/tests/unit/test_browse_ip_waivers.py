"""Unit tests for /api/fs/browse, IP catalog folder browsing, and waiver file attachment."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api.app import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"


@pytest.fixture()
def project_env(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_WAIVERS", raising=False)
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl", "waivers.yaml"))
    db = tmp_path / "design.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db


def test_fs_browse_dir_hints_and_project_root(project_env):
    root, db = project_env
    # Create an IP catalog directory with 2 IPs and a direct ip.yaml directory
    cat = root / "my_catalog"
    (cat / "uart" / "1.0.0").mkdir(parents=True)
    (cat / "uart" / "1.0.0" / "ip.yaml").write_text("ip:\n  name: uart\n", encoding="utf-8")
    (cat / "spi" / "2.0.0").mkdir(parents=True)
    (cat / "spi" / "2.0.0" / "ip.yaml").write_text("ip:\n  name: spi\n", encoding="utf-8")
    direct_ip = root / "single_ip"
    direct_ip.mkdir()
    (direct_ip / "ip.yaml").write_text("ip:\n  name: single\n", encoding="utf-8")
    (root / ".hidden_dir").mkdir()

    c = TestClient(create_app(db, root / "project.yaml"))
    r = c.get("/api/fs/browse", params={"mode": "dir"})
    assert r.status_code == 200
    body = r.json()
    assert Path(body["path"]).resolve() == root.resolve()
    assert Path(body["project_root"]).resolve() == root.resolve()
    assert body["parent"] is not None
    assert isinstance(body["roots"], list) and len(body["roots"]) >= 1
    assert body["files"] == []

    by_name = {d["name"]: d for d in body["dirs"]}
    assert ".hidden_dir" not in by_name
    assert by_name["my_catalog"]["hint"] == "catalog (2 IPs)"
    assert by_name["single_ip"]["hint"] == "ip.yaml"


def test_fs_browse_file_mode_exts_and_errors(project_env):
    root, db = project_env
    wdir = root / "waivers_extra"
    wdir.mkdir()
    (wdir / "team.yaml").write_text("waivers: []\n", encoding="utf-8")
    (wdir / "alt.yml").write_text("waivers: []\n", encoding="utf-8")
    (wdir / "notes.txt").write_text("hello\n", encoding="utf-8")
    (wdir / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    (wdir / ".secret.yaml").write_text("waivers: []\n", encoding="utf-8")

    c = TestClient(create_app(db, root / "project.yaml"))
    # Relative path resolved against project_root, filtered to .yaml/.yml
    r_yaml = c.get("/api/fs/browse", params={"path": "waivers_extra", "mode": "file", "exts": ".yaml,.yml"})
    assert r_yaml.status_code == 200
    names = [f["name"] for f in r_yaml.json()["files"]]
    assert names == ["alt.yml", "team.yaml"]

    # Extensions without leading dot also work
    r_sv = c.get("/api/fs/browse", params={"path": str(wdir), "mode": "file", "exts": "sv,v"})
    assert r_sv.status_code == 200
    assert [f["name"] for f in r_sv.json()["files"]] == ["top.sv"]

    # Home expansion (~) works
    r_home = c.get("/api/fs/browse", params={"path": "~", "mode": "dir"})
    assert r_home.status_code == 200
    assert Path(r_home.json()["path"]).resolve() == Path.home().resolve()

    # Invalid mode -> 422
    assert c.get("/api/fs/browse", params={"mode": "invalid"}).status_code == 422
    # Missing folder -> 404
    assert c.get("/api/fs/browse", params={"path": str(root / "does_not_exist")}).status_code == 404
    # File passed as folder -> 404
    assert c.get("/api/fs/browse", params={"path": str(wdir / "team.yaml")}).status_code == 404


def test_waiver_files_attach_validation_and_idempotent(project_env, tmp_path):
    root, db = project_env
    pf = root / "project.yaml"
    pf.write_text(pf.read_text("utf-8") + "\n# preserve comment\n", encoding="utf-8")
    before = pf.read_text("utf-8")

    wdir = root / "waivers_team"
    wdir.mkdir()
    good = wdir / "team.yaml"
    good.write_text("waivers:\n  - check: CONN007\n    reason: intentional tie-off\n", encoding="utf-8")
    bad = wdir / "bad.yaml"
    bad.write_text("waivers:\n  - check: CONN007\n", encoding="utf-8")  # missing required reason
    ext = tmp_path / "external_waivers.yml"
    ext.write_text("waivers:\n  - check: CONN001\n    reason: external review\n", encoding="utf-8")

    c = TestClient(create_app(db, pf))

    # Malformed YAML is rejected and project.yaml is untouched
    r_bad = c.post("/api/waivers/files", json={"path": str(bad), "idempotent": True})
    assert r_bad.status_code == 422 and "reason" in r_bad.json()["detail"]
    assert pf.read_text("utf-8") == before

    # Valid project-relative attach
    r_ok = c.post("/api/waivers/files", json={"path": str(good), "idempotent": True})
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["added"] == "waivers_team/team.yaml"
    assert body["waived"] == 2
    assert "# preserve comment" in pf.read_text("utf-8")

    # Default non-idempotent re-attach still returns 409 (backwards-compatible)
    r_dup_409 = c.post("/api/waivers/files", json={"path": "waivers_team/team.yaml"})
    assert r_dup_409.status_code == 409

    # Idempotent re-attach returns 200 without duplicating the line in project.yaml
    after_first = pf.read_text("utf-8")
    r_dup_ok = c.post("/api/waivers/files", json={"path": str(good), "idempotent": True})
    assert r_dup_ok.status_code == 200 and r_dup_ok.json().get("already_listed") is True
    assert pf.read_text("utf-8") == after_first

    # External waiver file outside project root attaches with normalized path and applies immediately
    r_ext = c.post("/api/waivers/files", json={"path": str(ext), "idempotent": True})
    assert r_ext.status_code == 200
    assert r_ext.json()["waived"] > body["waived"]
