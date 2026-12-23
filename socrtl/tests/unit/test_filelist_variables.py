"""Filelists written with ${VAR} paths: the VARIABLE style, the report of what no variable contains, the API."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.export_service import FilelistRequest, PathStyle, filelist_text
from socrtl.services.export_service.pathvars import path_report
from socrtl.services.export_service.selection import select_design
from socrtl.services.project_service import load_project

from .test_build_graph import NESTED, tree
from .test_export import setup

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture
def soc(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    proj, m, g = setup(root)
    return root.resolve(), proj, m, g


def text_for(m, g, style, variables=None) -> str:
    req = FilelistRequest(snapshot_id=m.snapshot_id, selection_id=select_design(m).selection_id,
                          path_style=style, variables=variables or {})
    plan, text = filelist_text(m, g, select_design(m), req, g and Path(g.root_dir))
    assert not plan.blockers, plan.blockers
    return text


def sources(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip().endswith(".sv")]


def test_variable_style_writes_the_deepest_variable_and_the_rest_relative(soc):
    root, _, m, g = soc
    text = text_for(m, g, PathStyle.VARIABLE, {"SOC_ROOT": str(root), "RTL": str(root / "rtl")})
    s = sources(text)
    assert s and all(x.startswith("${RTL}/") for x in s), s          # RTL is deeper than SOC_ROOT
    assert "${RTL}/gpu_top.sv" in s


def test_a_file_no_variable_contains_is_written_relative(soc):
    root, _, m, g = soc
    text = text_for(m, g, PathStyle.VARIABLE, {"INC": str(root / "include")})
    s = sources(text)
    assert s and not any("${" in x for x in s)
    assert text_for(m, g, PathStyle.RELATIVE) == text_for(m, g, PathStyle.VARIABLE, {})   # no variables: as relative


def test_relative_and_absolute_styles_are_unchanged(soc):
    root, _, m, g = soc
    rel = sources(text_for(m, g, PathStyle.RELATIVE))
    ab = sources(text_for(m, g, PathStyle.ABSOLUTE))
    assert rel and not any(Path(x).is_absolute() for x in rel)
    assert all(Path(x).is_absolute() for x in ab)


def test_report_lists_unmapped_files_and_suggests_a_variable(soc):
    root, proj, m, g = soc
    req = FilelistRequest(snapshot_id=m.snapshot_id, selection_id=select_design(m).selection_id, path_style=PathStyle.VARIABLE)
    plan, _ = filelist_text(m, g, select_design(m), req)
    r = path_report(Path(proj.manifest_path), plan, g, PathStyle.VARIABLE)
    assert r["variables"] == {} and len(r["unmapped"]) >= 4
    assert r["suggestion"]["folder"] == (root / "rtl").as_posix() and r["suggestion"]["name"] == "RTL_ROOT"
    assert r["written_variables"] == {}


def test_report_with_a_new_variable_maps_everything_and_writes_only_when_applied(soc):
    root, proj, m, g = soc
    manifest = Path(proj.manifest_path)
    before = manifest.read_bytes()
    req = FilelistRequest(snapshot_id=m.snapshot_id, selection_id=select_design(m).selection_id, path_style=PathStyle.VARIABLE)
    plan, _ = filelist_text(m, g, select_design(m), req)
    new = {"RTL_ROOT": str(root / "rtl")}
    r = path_report(manifest, plan, g, PathStyle.VARIABLE, new)
    assert r["unmapped"] == [] and r["suggestion"] is None and manifest.read_bytes() == before   # preview only
    r = path_report(manifest, plan, g, PathStyle.VARIABLE, new, apply=True)
    assert r["written_variables"] == {"RTL_ROOT": "rtl"}
    assert yaml.safe_load(manifest.read_text(encoding="utf-8"))["env"] == {"RTL_ROOT": "rtl"}
    assert load_project(manifest).sources            # the project still loads


def test_a_relative_folder_is_relative_to_the_project_and_an_empty_one_is_refused(soc):
    from socrtl.services.export_service import ExportError
    from socrtl.services.export_service.pathvars import path_variables

    root, proj, m, g = soc
    manifest = Path(proj.manifest_path)
    v, _ = path_variables(manifest, PathStyle.VARIABLE, {"RTL": "rtl"})
    assert Path(v["RTL"]) == (root / "rtl")
    with pytest.raises(ExportError, match="give the folder"):
        path_variables(manifest, PathStyle.VARIABLE, {"X": "  "})


def test_nothing_is_written_for_another_style(soc):
    root, proj, m, g = soc
    manifest = Path(proj.manifest_path)
    before = manifest.read_bytes()
    req = FilelistRequest(snapshot_id=m.snapshot_id, selection_id=select_design(m).selection_id)
    plan, _ = filelist_text(m, g, select_design(m), req)
    path_report(manifest, plan, g, PathStyle.RELATIVE, {"X": str(root)}, apply=True)
    assert manifest.read_bytes() == before


def test_api_filelist_variable_style_previews_then_applies(tmp_path, monkeypatch):
    root = tree(tmp_path / "soc", NESTED).resolve()
    monkeypatch.setenv("SOC_ROOT", str(root))
    db = tmp_path / "work" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))
    manifest = root / "project.yaml"
    before = manifest.read_bytes()
    body = {"path_style": "VARIABLE", "new_variables": {"NESTED_ROOT": str(root)}}

    r = c.post("/api/filelist", json=body).json()
    assert "${NESTED_ROOT}/rtl/gpu_top.sv" in r["text"]
    assert r["paths"]["unmapped"] == [] and r["paths"]["written_variables"] == {}
    assert manifest.read_bytes() == before                       # a preview never writes

    r = c.post("/api/filelist", json={**body, "apply_variables": True}).json()
    assert r["paths"]["written_variables"] == {"NESTED_ROOT": "."}
    assert yaml.safe_load(manifest.read_text(encoding="utf-8"))["env"] == {"NESTED_ROOT": "."}

    # later requests need no new_variables: the variable is in project.yaml now
    r = c.post("/api/filelist", json={"path_style": "VARIABLE"}).json()
    assert "${NESTED_ROOT}/rtl/gpu_top.sv" in r["text"] and r["paths"]["unmapped"] == []

    # relative style: no paths report, same text as before
    assert c.post("/api/filelist", json={}).json()["paths"] is None



# ------------------------------------------------------------------------------------ CLI (`socbuilder filelist`)
def cli_design(tmp_path, monkeypatch):
    root = tree(tmp_path / "soc", NESTED).resolve()
    monkeypatch.setenv("SOC_ROOT", str(root))
    db = tmp_path / "work" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db


def run_filelist(root, db, out, *args):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli

    return CliRunner().invoke(cli, ["filelist", "--db", str(db), "--project", str(root / "project.yaml"),
                                    "--path-style", "VARIABLE", "-o", str(out), *args])


def test_cli_var_is_used_for_the_filelist_and_project_yaml_is_not_touched(tmp_path, monkeypatch):
    root, db = cli_design(tmp_path, monkeypatch)
    before = (root / "project.yaml").read_bytes()
    out = tmp_path / "out" / "x.f"
    r = run_filelist(root, db, out, "--var", f"NESTED_ROOT={root}")
    assert r.exit_code == 0, r.output
    assert "${NESTED_ROOT}/rtl/gpu_top.sv" in out.read_text(encoding="utf-8")
    assert (root / "project.yaml").read_bytes() == before


def test_cli_apply_vars_writes_env_to_project_yaml(tmp_path, monkeypatch):
    root, db = cli_design(tmp_path, monkeypatch)
    r = run_filelist(root, db, tmp_path / "x.f", "--var", f"NESTED_ROOT={root}", "--apply-vars")
    assert r.exit_code == 0, r.output
    assert yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))["env"] == {"NESTED_ROOT": "."}


def test_cli_names_the_unmapped_files_and_suggests_a_var(tmp_path, monkeypatch):
    root, db = cli_design(tmp_path, monkeypatch)
    r = run_filelist(root, db, tmp_path / "x.f")
    assert r.exit_code == 0, r.output
    assert "in no variable folder" in r.output and f"--var RTL_ROOT={(root / 'rtl').as_posix()}" in r.output


def test_cli_var_without_the_variable_style_is_refused_not_ignored(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli

    root, db = cli_design(tmp_path, monkeypatch)
    r = CliRunner().invoke(cli, ["filelist", "--db", str(db), "--project", str(root / "project.yaml"),
                                 "--var", f"X={root}"])
    assert r.exit_code == 2 and "only apply with --path-style VARIABLE" in r.output
