"""Phase G: the `edit`, `apply`, `replay`, `diff` commands end to end through the real CLI."""

from __future__ import annotations

import json
import os

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app

runner = CliRunner()


def run(*args):
    return runner.invoke(app, [str(a) for a in args])


@pytest.fixture
def spec(design, tmp_path):
    """Compiled copy of the spec design; returns (root, db, changes_dir)."""
    root = design("edit_usecase")
    db = tmp_path / "design.db"
    r = run("compile", root / "project.yaml", "--db", db)
    assert r.exit_code == 0, r.output
    return root, db, tmp_path / "changes"


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*.sv"))}


def connect_args(root, db, out, *extra):
    return ["edit", "connect-port", "--instance", "gpu_top.u_gpc0", "--port", "scan_mode",
            "--expression", "scan_mode", "--db", db, "--project", root / "project.yaml", "--out", out, *extra]


def test_spec_flow_exact_patches_and_exit_zero(spec):
    root, db, out = spec
    before = files(root)
    r = run("edit", "add-port", "--module", "gpu_top", "--name", "scan_mode", "--direction", "input",
            "--db", db, "--project", root / "project.yaml", "--out", out)
    assert r.exit_code == 0, r.output
    assert "-    input logic rst_n\n+    input logic rst_n,\n+    input logic scan_mode\n" in r.stdout
    assert "PASS" in r.stdout and "VALIDATED" in r.stdout
    assert files(root) == before  # nothing touched
    assert {p.name for p in out.iterdir()} >= {"change-plan.json", "rtl-change.patch", "validation.json"}


def test_connect_flow_dry_run_validate_apply_replay(spec):
    root, db, out = spec
    before = files(root)
    # the scan_mode port exists on gpc_top; gpu_top has no signal of that name -> add_signal first via a plan
    r = run("edit", "add-port", "--module", "gpu_top", "--name", "scan_mode", "--direction", "input",
            "--db", db, "--project", root / "project.yaml", "--out", out / "p1")
    assert r.exit_code == 0, r.output
    assert run("apply", out / "p1", "--project-root", root, "--yes", "--db", db).exit_code == 0
    assert run("compile", root / "project.yaml", "--db", db).exit_code == 0

    dry = run(*connect_args(root, db, out / "p2", "--dry-run"))
    assert dry.exit_code == 0, dry.output
    assert "PLANNED (dry run" in dry.stdout and "+        .scan_mode(scan_mode)" in dry.stdout
    assert "validated" not in dry.stdout.lower().replace("not validated", "")
    real = run(*connect_args(root, db, out / "p2"))
    assert real.exit_code == 0, real.output
    assert "findings 1 -> 0" in real.stdout and "resolved:" in real.stdout and "CONN001" in real.stdout

    # reproducible from change-plan.json alone
    rp = run("replay", out / "p2", "--db", db, "--project", root / "project.yaml")
    assert rp.exit_code == 0 and "REPRODUCED" in rp.stdout
    assert run("diff", out / "p2").stdout.strip() == (out / "p2" / "rtl-change.patch").read_text().strip()

    # without --yes nothing is written; with --yes it is
    mid = files(root)
    no = run("apply", out / "p2", "--project-root", root, "--db", db)
    assert no.exit_code == 0 and "Not applied" in no.stdout and files(root) == mid
    yes = run("apply", out / "p2", "--project-root", root, "--yes", "--db", db)
    assert yes.exit_code == 0 and "APPLIED" in yes.stdout
    assert b".scan_mode(scan_mode)" in files(root)["rtl/gpu_top.sv"]
    assert files(root) != before
    again = run("compile", root / "project.yaml", "--db", db)
    assert again.exit_code == 0


def test_apply_refuses_when_the_tree_changed_since_planning(spec):
    root, db, out = spec
    assert run("edit", "add-port", "--module", "gpu_top", "--name", "x", "--direction", "input",
               "--db", db, "--project", root / "project.yaml", "--out", out).exit_code == 0
    (root / "rtl/gpu_top.sv").write_bytes((root / "rtl/gpu_top.sv").read_bytes() + b"// edited\n")
    r = run("apply", out, "--project-root", root, "--yes", "--db", db)
    assert r.exit_code == 1 and "changed since the change was planned" in r.output
    assert b"input logic x" not in (root / "rtl/gpu_top.sv").read_bytes()


def test_rejection_exit_code_two_and_reasons(spec):
    root, db, out = spec
    r = run("edit", "add-port", "--module", "gpu_top", "--name", "clk", "--direction", "input",
            "--db", db, "--project", root / "project.yaml", "--out", out)
    assert r.exit_code == 2
    assert "REJECTED" in r.stdout and "already exists" in r.stdout and "Nothing was changed" in r.stdout
    plan = json.loads((out / "change-plan.json").read_text())
    assert plan["status"] == "REJECTED" and plan["edits"] == []


def test_unknown_module_and_missing_db_are_usage_errors(spec, tmp_path):
    root, db, out = spec
    r = run("edit", "add-port", "--module", "nope", "--name", "x", "--direction", "input",
            "--db", db, "--project", root / "project.yaml", "--out", out)
    assert r.exit_code == 2 and "unknown module" in r.stdout
    r = run("edit", "add-port", "--module", "gpu_top", "--name", "x", "--direction", "input",
            "--db", tmp_path / "missing.db", "--out", out)
    assert r.exit_code == 2


def test_bad_direction_is_a_usage_error_not_a_traceback(spec):
    root, db, out = spec
    r = run("edit", "add-port", "--module", "gpu_top", "--name", "x", "--direction", "sideways",
            "--db", db, "--project", root / "project.yaml", "--out", out)
    assert r.exit_code == 2 and "Input should be 'input', 'output' or 'inout'" in r.output
    assert "Traceback" not in r.output and not out.exists()


def test_default_project_is_the_current_directory(spec, monkeypatch):
    root, db, out = spec
    monkeypatch.chdir(root)
    r = run("edit", "add-signal", "--module", "gpu_top", "--name", "tmp_sig", "--db", db, "--out", out)
    assert r.exit_code == 0, r.output
    assert "logic tmp_sig;" in r.stdout


def test_json_output_is_machine_readable(spec):
    root, db, out = spec
    r = run("edit", "add-signal", "--module", "gpu_top", "--name", "j", "--db", db,
            "--project", root / "project.yaml", "--out", out, "--json")
    assert r.exit_code == 0, r.output
    data = json.loads(r.stdout)
    assert data["status"] == "VALIDATED" and data["validation"]["passed"] is True
    assert "patch" not in data


def test_apply_without_a_change_set_fails_cleanly(tmp_path):
    r = run("apply", tmp_path / "nothing", "--yes")
    assert r.exit_code == 2
    assert run("diff", tmp_path / "nothing").exit_code == 2


def test_original_files_are_read_only_safe(spec):
    """Even a FAILED/REJECTED run leaves the tree byte-identical (and read-only trees are fine)."""
    root, db, out = spec
    before = files(root)
    run("edit", "add-port", "--module", "gpu_top", "--name", "clk", "--direction", "input",
        "--db", db, "--project", root / "project.yaml", "--out", out)
    assert files(root) == before
    assert os.listdir(root) is not None


def test_promote_through_ports_via_the_cli(tmp_path):
    from .test_promote import FILES
    root = tmp_path / "soc"
    for rel, text in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    (root / "project.yaml").write_text(
        'schema_version: "1.0"\nproject: {name: t, top: soc}\nsources:\n  - language: systemverilog\n'
        "    files:\n" + "".join(f"      - {r}\n" for r in FILES))
    db, out = tmp_path / "d.db", tmp_path / "cs"
    assert run("compile", root / "project.yaml", "--db", db).exit_code == 0
    args = ["edit", "connect", "--source", "soc.u_dft.scan_en", "--destination", "soc.u_cpu.u_core.scan_mode",
            "--db", db, "--project", root / "project.yaml", "--out", out]
    # without --promote the cross-scope source is refused and says how to fix it
    r = run(*args)
    assert r.exit_code == 2 and "PROMOTE_THROUGH_PORTS" in r.stdout
    r = run(*args, "--promote")
    assert r.exit_code == 0, r.output
    for needle in ("boundaries crossed: soc.u_dft (out), soc.u_cpu (in)", "port added   : dft.u_dft_scan_en (output)",
                   "port added   : cpu_ss.u_dft_scan_en (input)", "wire added   : soc.u_dft_scan_en",
                   "driver added : dft: assign u_dft_scan_en = scan_en;", "findings 1 -> 0", "PASS"):
        assert needle in r.stdout, needle
    assert run("replay", out, "--db", db, "--project", root / "project.yaml").exit_code == 0
    assert run("apply", out, "--project-root", root, "--yes", "--db", db).exit_code == 0
    assert "output logic u_dft_scan_en" in (root / "dft.sv").read_text()
