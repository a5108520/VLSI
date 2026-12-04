"""Phase C CLI: hierarchy / show / ports / drivers / loads / trace / snapshots."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app, parse_bits

runner = CliRunner()
SOC, GPU = "soc_top", "soc_top.u_cluster.u_accel.u_gpu"


@pytest.fixture
def db(design, tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    path = tmp_path / "soc.db"
    r = runner.invoke(app, ["compile", str(design("soc_v1") / "project.yaml"), "--db", str(path)])
    assert r.exit_code == 0, r.output
    return path


def run(db, *args):
    return runner.invoke(app, [*[str(a) for a in args], "--db", str(db)])


def test_parse_bits():
    assert parse_bits("15:8") == (8, 8) and parse_bits("3") == (3, 1) and parse_bits(None) is None
    with pytest.raises(Exception):  # noqa: B017 - typer.Exit
        parse_bits("8:15")


def test_hierarchy_text_and_json(db):
    r = run(db, "hierarchy", "--depth", 5)
    assert r.exit_code == 0
    assert "g_gpc[0:3].u_gpc  [gpc_top]  x4" in r.stdout
    assert r.stdout.splitlines()[0].startswith("soc_top")
    flat = run(db, "hierarchy", "--no-group")
    assert flat.stdout.count("[gpc_top]") == 4
    js = json.loads(run(db, "hierarchy", "--depth", 1, "--json").stdout)
    assert {r["depth"] for r in js} == {0, 1}
    shallow = run(db, "hierarchy", "--depth", 1)
    assert "(+" in shallow.stdout  # tells the user children are hidden


def test_ports_marks_unconnected(db):
    r = run(db, "ports", GPU)
    assert r.exit_code == 0
    line = next(x for x in r.stdout.splitlines() if x.startswith("scan_mode"))
    assert "-- unconnected --" in line
    assert "scan_enable" in next(x for x in r.stdout.splitlines() if x.startswith("dft_in"))
    js = json.loads(run(db, "ports", GPU, "--json").stdout)
    assert {p["name"]: p["connected"] for p in js}["scan_mode"] is False


def test_show_instance_and_endpoint(db):
    r = run(db, "show", GPU)
    assert r.exit_code == 0 and "gpu_top" in r.stdout and "GPC_NUM" in r.stdout
    assert "rtl/accel_top.sv" in r.stdout
    e = run(db, "show", f"{GPU}.scan_mode")
    assert "PORT" in e.stdout and "fully_driven" in e.stdout and "False" in e.stdout
    assert "rtl/gpu_top.sv" in e.stdout
    j = json.loads(run(db, "show", f"{GPU}.m_awaddr", "--json").stdout)
    assert j["width"] == 40 and j["range"] == "[39:0]"


def test_drivers_and_loads(db):
    r = run(db, "drivers", f"{GPU}.g_gpc[0].u_gpc.scan_en")
    assert r.exit_code == 0 and f"{GPU}.dft_in" in r.stdout
    r = run(db, "drivers", f"{GPU}.g_gpc[0].u_gpc.scan_en", "--resolved")
    assert f"{SOC}.dft_en" in r.stdout and "via 3 hop(s)" in r.stdout
    r = run(db, "loads", f"{SOC}.scan_mode")
    assert "no loads" in r.stdout
    r = run(db, "drivers", f"{SOC}.dft_en")
    assert "no drivers" in r.stdout
    j = json.loads(run(db, "loads", f"{GPU}.bus", "--bits", "23:16", "--json").stdout)
    assert any(h["path"].endswith("g_gpc[2].u_gpc.data_i") for h in j)
    assert not any(h["path"].endswith("g_gpc[0].u_gpc.data_i") for h in j)


def test_trace_modes(db):
    r = run(db, "trace", f"{SOC}.dft_en", "--direction", "loads", "--depth", 4)
    assert r.exit_code == 0 and "mode=hierarchical" in r.stdout
    assert f"{SOC}.u_cluster.test_mode" in r.stdout
    c = run(db, "trace", f"{SOC}.dft_en", "--direction", "loads", "--collapse", "--depth", 2)
    assert "mode=collapsed" in c.stdout and "3 hops via" in c.stdout
    assert f"{SOC}.u_cluster.test_mode  [" not in c.stdout  # hidden pass-through node
    res = run(db, "trace", f"{SOC}.dft_en", "--direction", "loads", "--resolved")
    assert "mode=resolved" in res.stdout and "replicated groups" in res.stdout
    assert "g_gpc[0:3].u_gpc.scan_en" in res.stdout
    cap = run(db, "trace", f"{SOC}.dft_en", "--direction", "loads", "--max-nodes", 3)
    assert "TRUNCATED" in cap.stdout and "3 node(s)" in cap.stdout


def test_trace_json_is_machine_readable_and_bounded(db):
    t = json.loads(run(db, "trace", f"{SOC}.dft_en", "--json", "--max-nodes", 7).stdout)
    assert t["max_nodes"] == 7 and len(t["nodes"]) <= 7 and t["truncated"] is True
    assert t["root"] == f"{SOC}.dft_en"


def test_unknown_objects_exit_2_with_suggestion(db):
    r = run(db, "drivers", f"{GPU}.scan_mod")
    assert r.exit_code == 2 and "unknown endpoint" in r.output
    r = run(db, "ports", f"{SOC}.u_clustr")
    assert r.exit_code == 2 and "Did you mean" in r.output and "u_cluster" in r.output
    assert run(db, "trace", f"{SOC}.dft_en", "--direction", "x").exit_code == 2
    assert run(db, "loads", f"{GPU}.bus", "--bits", "99:90").exit_code == 2


def test_missing_database_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    monkeypatch.chdir(tmp_path)
    r = runner.invoke(app, ["hierarchy"])
    assert r.exit_code == 2 and "database not found" in r.output and "compile" in r.output


def test_env_var_selects_the_database(db, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_DB", str(db))
    r = runner.invoke(app, ["hierarchy", "--depth", 1])
    assert r.exit_code == 0 and "soc_top" in r.stdout


def test_compile_honours_env_db_and_snapshots_lists_it(design, tmp_path, monkeypatch):
    target = tmp_path / "env.db"
    monkeypatch.setenv("SOCBUILDER_DB", str(target))
    r = runner.invoke(app, ["compile", str(design("soc_v1") / "project.yaml")])
    assert r.exit_code == 0 and target.exists() and "resolved" in r.stdout
    s = runner.invoke(app, ["snapshots"])
    assert "snap-" in s.stdout and "soc_v1" in s.stdout


def test_snapshot_option_selects_older_snapshot(design, tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    root = design("first_usecase")
    db = tmp_path / "s.db"
    runner.invoke(app, ["compile", str(root / "project.yaml"), "--db", str(db)])
    first = runner.invoke(app, ["snapshots", "--db", str(db)]).stdout.split()[0]
    (root / "rtl" / "gpu_top.sv").write_text(
        (root / "rtl" / "gpu_top.sv").read_text().replace("input logic rst_n",
                                                           "input logic rst_n,\n    input logic scan_mode"))
    runner.invoke(app, ["compile", str(root / "project.yaml"), "--db", str(db)])
    now = runner.invoke(app, ["ports", "gpu_top", "--db", str(db)])
    old = runner.invoke(app, ["ports", "gpu_top", "--db", str(db), "--snapshot", first])
    assert "scan_mode" in now.stdout and "scan_mode" not in old.stdout
