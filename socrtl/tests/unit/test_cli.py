from __future__ import annotations

import json
from pathlib import Path

import pytest

from socrtl.frontends.ghdl import GhdlFrontend
from typer.testing import CliRunner

from socrtl.apps.cli.main import app

runner = CliRunner()


def run(*args):
    return runner.invoke(app, [str(a) for a in args])


def test_version_and_help():
    r = run("--version")
    assert r.exit_code == 0 and r.stdout.startswith("socrtl ")
    assert "compile" in run("--help").stdout


def test_compile_first_usecase(design, tmp_path):
    root = design("first_usecase")
    db = tmp_path / "x.db"
    r = run("compile", root / "project.yaml", "--db", db)
    assert r.exit_code == 0, r.output
    assert "OK:" in r.stdout and "snap-" in r.stdout and "2 instances" in r.stdout
    assert db.exists()
    again = run("compile", root / "project.yaml", "--db", db)
    assert "reused" in again.stdout


def test_compile_default_db_location_and_json(design, tmp_path, monkeypatch):
    root = design("first_usecase")
    ws = tmp_path / "workspace"
    ws.mkdir()
    monkeypatch.chdir(ws)  # the default database is ./.socrtl/design.db of the CURRENT directory ...
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    r = run("compile", root / "project.yaml", "--json")
    assert r.exit_code == 0, r.output
    info = json.loads(r.stdout)
    assert info["status"] == "ok" and info["counts"]["instances"] == 2 and info["top"] == "gpu_top"
    assert (ws / ".socrtl" / "design.db").is_file()  # ... where serve / check / hierarchy look as well
    assert not (root / ".socrtl").exists()  # not next to the project


def test_compile_error_exit_code_and_located_diagnostic(design, tmp_path):
    root = design("unknown_module")
    r = run("compile", root / "project.yaml", "--db", tmp_path / "e.db")
    assert r.exit_code == 1
    assert "rtl/top.sv:2:" in r.stdout and "missing_mod" in r.stdout and "FAILED" in r.stdout


def test_bad_manifest_exit_2(tmp_path):
    p = tmp_path / "project.yaml"
    p.write_text("schema_version: '1.0'\n")
    r = run("compile", p, "--db", tmp_path / "x.db")
    assert r.exit_code == 2 and "schema validation" in r.output
    assert run("compile", tmp_path / "missing.yaml").exit_code == 2


@pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")
def test_vhdl_project_compiles(design, tmp_path):
    r = run("compile", design("vhdl_project") / "project.yaml", "--db", tmp_path / "v.db")
    assert r.exit_code == 0 and "1 definitions" in r.output


def test_bad_isolation_option(design):
    assert run("compile", design("first_usecase") / "project.yaml",
               "--isolation", "docker").exit_code == 2


def test_query_and_edit_commands_fail_cleanly_without_a_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # an empty workspace: no ./.socrtl, no record
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    for cmd in (["hierarchy"], ["ports", "top"], ["drivers", "top.x"], ["check"], ["interfaces"],
                ["edit", "add-signal", "--module", "m", "--name", "s"], ["serve"]):
        r = run(*cmd)
        assert r.exit_code == 2, (cmd, r.exit_code, r.output)
        assert "database not found" in r.output and "Traceback" not in r.output, (cmd, r.output)


@pytest.mark.parametrize("name", ["param_generate", "macros_includes", "interface_package"])
def test_corpus_compiles_via_cli(design, tmp_path, name):
    r = run("compile", design(name) / "project.yaml", "--db", tmp_path / f"{name}.db")
    assert r.exit_code == 0, r.output


def test_compile_db_is_remembered_by_the_other_commands_of_the_workspace(design, tmp_path, monkeypatch):
    root = design("first_usecase")
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.chdir(ws)
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    elsewhere = tmp_path / "somewhere" / "my.db"
    elsewhere.parent.mkdir()

    # compile --db X  ->  hierarchy / check / serve-style lookups use X with no flag
    assert run("compile", root / "project.yaml", "--db", elsewhere).exit_code == 0
    assert (ws / ".socrtl" / "last_db").read_text().strip() == str(elsewhere.resolve())
    assert not (ws / ".socrtl" / "design.db").exists()
    h = run("hierarchy")
    assert h.exit_code == 0 and "gpu_top" in h.stdout
    from socrtl.apps.cli.main import query_db
    assert query_db(None) == elsewhere.resolve()

    # an explicit --db still wins over the record
    assert run("hierarchy", "--db", tmp_path / "missing.db").exit_code == 2

    # SOCBUILDER_DB does not override a recorded --db ...
    other = tmp_path / "env.db"
    monkeypatch.setenv("SOCBUILDER_DB", str(other))
    assert query_db(None) == elsewhere.resolve()

    # ... but compile WITHOUT --db forgets the record: the environment variable applies again
    assert run("compile", root / "project.yaml").exit_code == 0
    assert not (ws / ".socrtl" / "last_db").exists() and other.is_file()
    assert query_db(None) == other
    monkeypatch.delenv("SOCBUILDER_DB")
    assert run("compile", root / "project.yaml").exit_code == 0
    assert query_db(None) == Path(".socrtl") / "design.db" and (ws / ".socrtl" / "design.db").is_file()


def test_serve_reports_a_taken_port_and_can_pick_a_free_one(design, tmp_path, monkeypatch):
    import socket

    from socrtl.apps.cli.main import _free_port

    monkeypatch.chdir(tmp_path)
    root = design("first_usecase")
    assert run("compile", root / "project.yaml").exit_code == 0
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        r = run("serve", "--port", taken)
        assert r.exit_code == 2 and f"port {taken}" in r.output and "--port 0" in r.output
        assert "Traceback" not in r.output
    free = _free_port("127.0.0.1", 0)
    assert 1024 < free < 65536 and _free_port("127.0.0.1", free) == free
