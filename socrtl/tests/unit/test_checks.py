"""Phase D: connectivity checks CONN001..CONN012."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app
from socrtl.model.schema import DefinitionKind, Severity
from socrtl.services.check_service import (
    CheckRunner,
    filter_findings,
    registered_checks,
    run_checks,
)

SOC, GPU = "soc_top", "soc_top.u_cluster.u_accel.u_gpu"
runner = CliRunner()


def keys(findings):
    return sorted((f.check_id, f.endpoint_path, f.severity.value) for f in findings)


def text_at(model, f) -> str:
    r = next(x for x in model.regions if x.id == f.region_id)
    fl = next(x for x in model.files if x.id == r.file_id)
    return Path(fl.path).read_bytes()[r.start_byte:r.end_byte].decode()


@pytest.fixture
def soc(compile_design):
    return compile_design("soc_v1")[1].model


@pytest.fixture
def defects(compile_design):
    return compile_design("check_defects")[1].model


# ------------------------------------------------------------------ registry
def test_all_checks_are_registered_with_categories():
    checks = registered_checks()
    assert [c for c in checks if c.startswith("CONN")] == [f"CONN{i:03d}" for i in range(1, 13)]
    assert [c for c in checks if c.startswith("IF")] == [f"IF{i:03d}" for i in range(1, 8)]
    assert {c.category for k, c in checks.items() if k.startswith("CONN")} == {"connectivity"}
    assert {c.category for k, c in checks.items() if k.startswith("IF")} == {"interface"}
    assert all(c.title for c in checks.values())


# ----------------------------------------------------------- the regression SoC
def test_soc_findings_are_exactly_the_intentional_defects(soc):
    """The four intentional defects, and nothing else: no false positives on clean wiring."""
    assert keys(soc.check_findings) == [
        ("CONN001", f"{GPU}.scan_mode", "error"),
        ("CONN003", f"{SOC}.u_cluster.u_accel.accel_orphan", "error"),
        ("CONN005", f"{SOC}.u_cluster.u_accel.cfg_i", "error"),
        ("CONN007", f"{GPU}.tie_lo", "note"),
        ("CONN007", f"{SOC}.u_smmu.bypass", "note"),
    ]


def test_findings_point_at_the_exact_rtl_text(soc):
    by = {(f.check_id, f.endpoint_path): f for f in soc.check_findings}
    unconnected = by[("CONN001", f"{GPU}.scan_mode")]
    assert text_at(soc, unconnected).replace(" ", "") == ".scan_mode()"
    assert (unconnected.file, unconnected.line) == ("rtl/accel_top.sv", 26)
    orphan = by[("CONN003", f"{SOC}.u_cluster.u_accel.accel_orphan")]
    assert text_at(soc, orphan) == "accel_orphan" and orphan.file == "rtl/accel_top.sv"
    trunc = by[("CONN005", f"{SOC}.u_cluster.u_accel.cfg_i")]
    assert text_at(soc, trunc) == "cfg_bus" and (trunc.file, trunc.line) == ("rtl/cluster_top.sv", 20)
    assert trunc.evidence["source_width"] == 24 and trunc.evidence["destination_width"] == 16
    assert trunc.evidence["effect"] == "truncation"


def test_finding_fields_are_complete(soc):
    for f in soc.check_findings:
        assert f.check_id and f.category == "connectivity" and f.title and f.message
        assert f.instance_path and f.endpoint_path and f.fingerprint and len(f.fingerprint) == 16
        assert f.file and f.line and f.column and f.region_id
        assert f.id == f"finding:{f.check_id}:{f.fingerprint}"
    err = next(f for f in soc.check_findings if f.check_id == "CONN001")
    assert err.suggested_actions and "connect_port" in err.suggested_actions[0]


def test_findings_are_stored_inside_the_immutable_snapshot(compile_design, store):
    _, out = compile_design("soc_v1")
    assert store.load(out.model.snapshot_id).check_findings == out.model.check_findings
    n = store.connection.execute(
        "SELECT SUM(n) FROM snapshot_chunks WHERE snapshot_id=? AND tbl='check_findings'", (out.model.snapshot_id,)
    ).fetchone()[0]
    assert n == len(out.model.check_findings) == 5
    import sqlite3

    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        store.connection.execute("DELETE FROM snapshot_chunks WHERE tbl='check_findings'")
    assert CheckRunner(store).run(out.model.snapshot_id) == out.model.check_findings


def test_running_checks_twice_is_deterministic(soc):
    assert run_checks(soc) == run_checks(soc) == soc.check_findings


def test_run_single_check_and_unknown_check_id(soc):
    assert keys(run_checks(soc, ["CONN001"])) == [("CONN001", f"{GPU}.scan_mode", "error")]
    with pytest.raises(KeyError, match="CONN999"):
        run_checks(soc, ["CONN999"])


def test_failed_compile_has_no_findings(compile_design):
    assert compile_design("syntax_error")[1].model.check_findings == ()


# ------------------------------------------------------------- stable fingerprint
def test_fingerprints_survive_unrelated_edits_but_lines_move(design, store):
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("soc_v1")
    mgr = CompilationManager(store)
    before = mgr.compile_project(load_project(root / "project.yaml")).model
    f = root / "rtl" / "accel_top.sv"
    f.write_text("// header comment\n\n\n" + f.read_text())  # shifts every line by 3
    after = mgr.compile_project(load_project(root / "project.yaml")).model
    assert before.snapshot_id != after.snapshot_id
    fp = lambda m: {x.check_id + x.endpoint_path: x.fingerprint for x in m.check_findings}  # noqa: E731
    assert fp(before) == fp(after)
    line = lambda m, c: next(x.line for x in m.check_findings if x.check_id == c)  # noqa: E731
    assert line(after, "CONN001") == line(before, "CONN001") + 3


def test_fixing_a_defect_removes_exactly_its_finding(design, store):
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("soc_v1")
    mgr = CompilationManager(store)
    before = mgr.compile_project(load_project(root / "project.yaml")).model
    f = root / "rtl" / "accel_top.sv"
    f.write_text(f.read_text().replace(".scan_mode (),  ", ".scan_mode (1'b0),"))
    after = mgr.compile_project(load_project(root / "project.yaml")).model
    gone = {x.fingerprint for x in before.check_findings} - {x.fingerprint for x in after.check_findings}
    new = {x.fingerprint for x in after.check_findings} - {x.fingerprint for x in before.check_findings}
    assert {x.check_id for x in before.check_findings if x.fingerprint in gone} == {"CONN001"}
    assert {x.check_id for x in after.check_findings if x.fingerprint in new} == {"CONN007"}


# --------------------------------------------------------------- defect corpus
def test_defect_corpus_exact_findings(defects):
    got = sorted(keys(defects.check_findings))
    want = sorted([
        ("CONN004", "top.multi", "error"), ("CONN005", "top.u_c7.d", "error"),
        ("CONN005", "top.u_c8.q", "error"), ("CONN008", "top.in_bus", "error"),
        ("CONN008", "top.in_conflict", "error"), ("CONN009", "top.clash", "error"),
        ("CONN002", "top.u_c3.q", "warning"), ("CONN005", "top.u_c6.d", "warning"),
        ("CONN005", "top.u_c9.q", "warning"), ("CONN006", "top.partial", "warning"),
        ("CONN012", "top.o_ext", "warning"), ("CONN012", "top.o_trunc", "warning"),
        ("CONN002", "top.u_c4.q", "note"),
    ])
    assert got == want


def test_multiple_drivers_report_overlap_and_both_drivers(defects):
    f = next(x for x in defects.check_findings if x.check_id == "CONN004")
    assert f.evidence["overlap"] == [[2, 4]] and len(f.evidence["drivers"]) == 2
    assert "[3:2]" in f.message
    assert {d["kind"] for d in f.evidence["drivers"]} == {"CONTINUOUS_ASSIGNMENT"}


def test_one_process_with_several_assignments_is_one_driver(defects):
    assert not [f for f in defects.check_findings if f.endpoint_path == "top.o_proc"]


def test_output_conflict_is_cong009_not_conn004(defects):
    clash = [f for f in defects.check_findings if f.endpoint_path == "top.clash"]
    assert [f.check_id for f in clash] == ["CONN009"]
    assert set(clash[0].evidence["outputs"]) == {"top.u_c1.q", "top.u_c2.q"}


def test_width_findings_distinguish_truncation_from_extension(defects):
    w = {f.endpoint_path: f for f in defects.check_findings if f.check_id == "CONN005"}
    assert w["top.u_c7.d"].evidence["effect"] == "truncation" and w["top.u_c7.d"].severity == Severity.ERROR
    assert w["top.u_c6.d"].evidence["effect"] == "extension" and w["top.u_c6.d"].severity == Severity.WARNING
    assert w["top.u_c8.q"].evidence["effect"] == "truncation"  # 4-bit output into 2-bit net
    assert w["top.u_c9.q"].evidence["effect"] == "extension"  # 4-bit output into 8-bit net
    assert (w["top.u_c8.q"].evidence["source_width"], w["top.u_c8.q"].evidence["destination_width"]) == (4, 2)


def test_constants_and_logical_results_are_not_width_findings(defects):
    assert not [f for f in defects.check_findings if f.endpoint_path in ("top.k8", "top.o_flag")]


def test_partial_bus_reports_driven_and_undriven_ranges(defects):
    f = next(x for x in defects.check_findings if x.check_id == "CONN006")
    assert f.evidence["driven"] == [[0, 4]] and f.evidence["undriven"] == [[4, 8]]


def test_both_direction_conflicts(defects):
    why = {f.endpoint_path: f.message for f in defects.check_findings if f.check_id == "CONN008"}
    assert "child output drives an input port" in why["top.in_bus"]
    assert "assigns its own input port" in why["top.in_conflict"]


def test_unloaded_outputs_have_two_severities(defects):
    c2 = {f.endpoint_path: f for f in defects.check_findings if f.check_id == "CONN002"}
    assert c2["top.u_c3.q"].severity == Severity.WARNING and c2["top.u_c3.q"].evidence["reason"] == "unconnected"
    assert c2["top.u_c4.q"].severity == Severity.NOTE and c2["top.u_c4.q"].evidence["reason"] == "dead net"


# ----------------------------------- checks that need black boxes (synthetic)
def test_conn010_unresolved_instance_for_black_boxes(soc):
    d = next(d for d in soc.definitions if d.name == "ddr")
    boxed = soc.model_copy(update={"definitions": tuple(
        x.model_copy(update={"kind": DefinitionKind.BLACKBOX}) if x.id == d.id else x
        for x in soc.definitions)})
    f = [x for x in run_checks(boxed, ["CONN010"])]
    assert [(x.instance_path, x.severity) for x in f] == [(f"{SOC}.u_ddr", Severity.WARNING)]
    assert f[0].evidence == {"definition": "ddr", "language": "systemverilog"}
    assert not [x for x in run_checks(boxed, ["CONN003"]) if "u_ddr" in (x.instance_path or "")]


def test_conn011_unresolved_port(soc):
    c = soc.port_connections[0]
    broken = soc.model_copy(update={"port_connections": (
        c.model_copy(update={"port_id": None}), *soc.port_connections[1:])})
    f = run_checks(broken, ["CONN011"])
    assert len(f) == 1 and f[0].severity == Severity.ERROR and c.port_name in f[0].message


# ------------------------------------------------------------------- filtering
def test_filter_by_severity_instance_category_check(soc):
    fs = soc.check_findings
    assert {f.severity for f in filter_findings(fs, Severity.ERROR)} == {Severity.ERROR}
    assert len(filter_findings(fs, Severity.NOTE)) == 5
    assert len(filter_findings(fs, Severity.WARNING)) == 3
    sub = filter_findings(fs, instance=f"{SOC}.u_cluster")
    assert {f.check_id for f in sub} == {"CONN001", "CONN003", "CONN005", "CONN007"}
    assert filter_findings(fs, instance=f"{SOC}.u_clu") == []  # prefix must align to a path segment
    assert filter_findings(fs, category="nope") == []
    assert [f.check_id for f in filter_findings(fs, check_id="CONN003")] == ["CONN003"]


# ------------------------------------------------------------------------- CLI
@pytest.fixture
def db(design, tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    path = tmp_path / "soc.db"
    runner.invoke(app, ["compile", str(design("soc_v1") / "project.yaml"), "--db", str(path)])
    return path


def run(db, *args):
    return runner.invoke(app, ["check", *[str(a) for a in args], "--db", str(db)])


def test_cli_check_shows_findings_and_fails_on_errors(db):
    r = run(db)
    assert r.exit_code == 1  # CI-friendly: errors present
    assert "CONN001 ERROR  Unconnected input" in r.stdout
    assert "RTL      : rtl/accel_top.sv:26:" in r.stdout
    assert "5 finding(s): 3 error, 2 note" in r.stdout
    assert run(db, "--no-fail").exit_code == 0


def test_cli_filters(db):
    r = run(db, "--severity", "error", "--no-fail")
    assert "CONN007" not in r.stdout and "3 finding(s)" in r.stdout
    r = run(db, "--instance", f"{SOC}.u_smmu", "--no-fail")
    assert "1 finding(s)" in r.stdout and "CONN007" in r.stdout
    r = run(db, "--check", "CONN005", "--category", "connectivity")
    assert "1 finding(s)" in r.stdout and r.exit_code == 1
    assert run(db, "--severity", "loud").exit_code == 2


def test_cli_warning_only_selection_exits_zero(db):
    assert run(db, "--instance", f"{SOC}.u_smmu").exit_code == 0  # only a NOTE in scope


def test_cli_json_and_list(db):
    js = json.loads(run(db, "--json", "--no-fail").stdout)
    assert len(js) == 5 and {f["check_id"] for f in js} == {"CONN001", "CONN003", "CONN005", "CONN007"}
    assert all(f["fingerprint"] for f in js)
    lst = run(db, "--list").stdout
    assert "CONN001" in lst and "CONN012" in lst and "Unconnected input" in lst
