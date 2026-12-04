"""The project folder as a workspace: Explorer listing, new folder / file, and the build changes as change sets.

* listing: every file with its role (listed in project.yaml, compiled, not in the project);
* new folder / new unlisted file: written directly, never overwriting, never outside the project;
* create_file + add_sources / remove_sources / add_catalog: project.yaml edited in place (comments kept), validated by a
  recompile of the copy, applied only after review; a source that does not compile is blocked.
"""

from __future__ import annotations

import warnings

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.transformation_service.projectfile import add_files_edit

warnings.filterwarnings("ignore", category=DeprecationWarning)

YAML = """schema_version: "1.0"
project:
  name: x
  top: top
sources:
  # the core
  - language: systemverilog
    files:
      - rtl/a.sv   # first
      - rtl/b.sv
  - language: vhdl
    library: lib1
    files:
      - rtl/c.vhd
"""


def test_add_files_edit_appends_to_the_matching_group_and_keeps_comments():
    a, b, t = add_files_edit(YAML, ["rtl/new.sv"], "systemverilog")
    out = YAML[:a] + t + YAML[b:]
    assert "      - rtl/b.sv\n      - rtl/new.sv\n  - language: vhdl" in out and "# first" in out and "# the core" in out
    a, b, t = add_files_edit(YAML, ["rtl/d.vhd"], "vhdl")             # library work != lib1: a new group
    out = YAML[:a] + t + YAML[b:]
    assert out.endswith("  - language: vhdl\n    files:\n      - rtl/d.vhd\n")
    a, b, t = add_files_edit(YAML, ["rtl/e.vhd"], "vhdl", "lib1")
    assert (YAML[:a] + t + YAML[b:]).endswith("      - rtl/c.vhd\n      - rtl/e.vhd\n")


def make(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def plan(c, ops):
    return c.post("/api/edit/plan", json={"operations": ops}).json()


def test_workspace_listing_and_direct_actions(design, tmp_path):
    root, c = make(design, tmp_path)
    w = c.get("/api/workspace").json()
    e = {x["path"]: x for x in w["entries"]}
    assert e["rtl"]["dir"] and e["rtl/soc_top.sv"]["in_project"] and e["rtl/soc_top.sv"]["compiled"]
    assert w["project_file"] == "project.yaml" and w["manifest_changed"] is False and w["not_in_project"] == []
    assert c.post("/api/workspace/folder", json={"path": "rtl/new_blk"}).json() == {"created": "rtl/new_blk"}
    r = c.post("/api/workspace/file", json={"path": "rtl/new_blk/foo.sv"}).json()
    assert r == {"created": "rtl/new_blk/foo.sv"} and "module foo" in (root / "rtl/new_blk/foo.sv").read_text()
    w = c.get("/api/workspace").json()
    assert "rtl/new_blk/foo.sv" in w["not_in_project"]                  # a new HDL file the build does not list (yet)
    # never overwrite, never outside the project, never SoC Builder's own files
    assert c.post("/api/workspace/file", json={"path": "rtl/soc_top.sv", "text": ""}).status_code == 409
    assert c.post("/api/workspace/file", json={"path": "../evil.sv", "text": ""}).status_code == 409
    assert c.post("/api/workspace/file", json={"path": "project.yaml", "text": ""}).status_code == 409
    assert c.post("/api/workspace/folder", json={"path": ".socrtl/x"}).status_code == 409
    # the file created in the Explorer (never compiled) is listed by a plan: the validation copy includes it
    p = plan(c, [{"operation": "add_sources", "files": ["rtl/new_blk/foo.sv"]}])
    assert p["status"] == "VALIDATED", p.get("validation") or p["preconditions"]
    # a workspace file outside the build is saved as is; a build file never is (Validate & Review)
    t = c.get("/api/workspace/text", params={"path": "rtl/new_blk/foo.sv"}).json()
    assert t["in_build"] is False and t["language"] == "systemverilog"
    assert c.post("/api/workspace/save", json={"path": "rtl/new_blk/foo.sv", "text": "// x\n", "base_sha256": t["sha256"]}).status_code == 200
    assert c.post("/api/workspace/save", json={"path": "rtl/new_blk/foo.sv", "text": "// y\n", "base_sha256": t["sha256"]}).status_code == 409  # stale
    s = c.get("/api/workspace/text", params={"path": "rtl/soc_top.sv"}).json()
    assert s["in_build"] is True
    assert c.post("/api/workspace/save", json={"path": "rtl/soc_top.sv", "text": "", "base_sha256": s["sha256"]}).status_code == 409
    assert c.get("/api/workspace/text", params={"path": "project.yaml"}).json()["language"] == "yaml"


def test_new_file_listed_in_project_yaml_through_a_validated_change_set(design, tmp_path):
    root, c = make(design, tmp_path)
    before = (root / "project.yaml").read_text()
    text = "module blk_new (input logic clk);\nendmodule\n"
    p = plan(c, [{"operation": "create_file", "file": "rtl/blk_new.sv", "text": text},
                 {"operation": "add_sources", "files": ["rtl/blk_new.sv"]}])
    assert p["status"] == "VALIDATED", p.get("validation") or p["preconditions"]
    assert not (root / "rtl/blk_new.sv").exists() and (root / "project.yaml").read_text() == before   # nothing written yet
    r = c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True})
    assert r.status_code == 200, r.text
    assert (root / "rtl/blk_new.sv").read_text() == text
    y = (root / "project.yaml").read_text()
    assert "      - rtl/soc_top.sv\n      - rtl/blk_new.sv\n" in y.replace("\r\n", "\n")
    assert c.get("/api/workspace").json()["manifest_changed"] is True   # Build & Check picks it up
    c.post("/api/recompile")
    files = {f["rel_path"] for f in c.get("/api/files").json()}
    assert "rtl/blk_new.sv" in files
    # ... and unlisted again: the file stays on disk
    p = plan(c, [{"operation": "remove_sources", "files": ["rtl/blk_new.sv"]}])
    assert p["status"] == "VALIDATED", p.get("validation") or p["preconditions"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert "blk_new" not in (root / "project.yaml").read_text() and (root / "rtl/blk_new.sv").exists()


def test_a_source_that_does_not_compile_is_blocked(design, tmp_path):
    root, c = make(design, tmp_path)
    p = plan(c, [{"operation": "create_file", "file": "rtl/broken.sv", "text": "module broken (\n"},
                 {"operation": "add_sources", "files": ["rtl/broken.sv"]}])
    assert p["status"] == "FAILED"
    assert c.get(f"/api/edit/plans/{p['plan_id']}/override").json()["allowed"] is False   # not even with an override


def test_refusals_say_why(design, tmp_path):
    root, c = make(design, tmp_path)
    p = plan(c, [{"operation": "add_sources", "files": ["rtl/soc_top.sv"]}])
    assert p["status"] == "REJECTED" and any("already part of the build" in x["detail"] for x in p["preconditions"] if not x["ok"])
    p = plan(c, [{"operation": "add_sources", "files": ["rtl/defs.svh"]}])
    assert p["status"] == "REJECTED"
    p = plan(c, [{"operation": "remove_sources", "files": ["rtl/not_listed.sv"]}])
    assert p["status"] == "REJECTED" and any("not listed" in x["detail"] for x in p["preconditions"] if not x["ok"])
    p = plan(c, [{"operation": "create_file", "file": "rtl/soc_top.sv", "text": "x"}])
    assert p["status"] == "REJECTED"


def test_ip_catalog_registered_through_a_change_set(design, tmp_path):
    root, c = make(design, tmp_path)
    (root / "cat").mkdir()
    p = plan(c, [{"operation": "add_catalog", "path": "cat"}])
    assert p["status"] == "VALIDATED", p.get("validation") or p["preconditions"]
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    assert "    - cat" in (root / "project.yaml").read_text()
    assert plan(c, [{"operation": "add_catalog", "path": "missing_dir"}])["status"] == "REJECTED"
