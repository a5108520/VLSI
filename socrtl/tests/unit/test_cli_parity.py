"""Unit tests for Priority 3 CLI parity subcommands and desktop.py SOCBUILDER_DB support."""

from __future__ import annotations

import csv
import json
import shutil
import urllib.request
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps import desktop
from socrtl.apps.cli.main import app as cli

SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"
GPU = "soc_top.u_cluster.u_accel.u_gpu"

runner = CliRunner()


def run(*args):
    return runner.invoke(cli, [str(a) for a in args])


@pytest.fixture()
def soc_env(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    monkeypatch.delenv("SOCBUILDER_WAIVERS", raising=False)
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl", "waivers.yaml"))
    db = tmp_path / "soc.db"
    r = run("compile", root / "project.yaml", "--db", db)
    assert r.exit_code == 0, r.output
    return root, db


# ----------------------------------------------------------------- connectivity
def test_connectivity_table_json_csv_and_filters(soc_env, tmp_path):
    _, db = soc_env

    # Default text table
    r = run("connectivity", GPU, "--db", db)
    assert r.exit_code == 0, r.output
    assert GPU in r.stdout and "PORT" in r.stdout and "PEER INSTANCE" in r.stdout
    assert "cfg_i" in r.stdout and "soc_top.u_cpu" in r.stdout
    assert "m_awaddr" in r.stdout and "soc_top.u_noc" in r.stdout
    assert "-- unconnected --" in r.stdout

    # JSON output + direction filter + limit
    rj = run("connectivity", GPU, "--direction", "in", "--limit", "2", "--json", "--db", db)
    assert rj.exit_code == 0, rj.output
    data = json.loads(rj.stdout)
    assert data["instance"] == GPU
    assert data["direction"] == "in"
    assert len(data["rows"]) == 2
    assert all(row["link_direction"] == "in" for row in data["rows"])
    assert data["total_rows"] >= 2

    # Out direction filter
    ro = run("connectivity", GPU, "--direction", "out", "--json", "--db", db)
    assert ro.exit_code == 0, ro.output
    out_data = json.loads(ro.stdout)
    assert out_data["rows"] and all(row["link_direction"] == "out" for row in out_data["rows"])

    # CSV export
    csv_path = tmp_path / "gpu_conn.csv"
    rc = run("connectivity", GPU, "--csv", csv_path, "--db", db)
    assert rc.exit_code == 0, rc.output
    assert "wrote" in rc.stdout and csv_path.is_file()
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == data["port_count"] or len(rows) >= 10
    assert {"target_port", "target_range", "net", "peer_instance", "peer_port", "peer_range"} <= set(rows[0])
    assert any(row["target_port"] == "cfg_i" and row["peer_instance"] == "soc_top.u_cpu" for row in rows)

    # Error handling
    assert run("connectivity", GPU, "--direction", "sideways", "--db", db).exit_code == 2
    assert run("connectivity", "soc_top.u_nope", "--db", db).exit_code == 2


# ----------------------------------------------------------------- logic
def test_logic_instance_and_endpoint_text_and_json(soc_env):
    _, db = soc_env

    # Instance with internal logic (soc_top has XOR/CONCAT/PART_SELECT)
    r = run("logic", "soc_top", "--db", db)
    assert r.exit_code == 0, r.output
    assert "logic soc_top" in r.stdout
    assert "nodes:" in r.stdout
    assert "XOR" in r.stdout or "combinational" in r.stdout

    # JSON output for instance
    rj = run("logic", "soc_top", "--json", "--db", db)
    assert rj.exit_code == 0, rj.output
    payload = json.loads(rj.stdout)
    assert payload["target"] == "soc_top"
    assert payload["target_kind"] == "instance"
    assert payload["instance"] == "soc_top"
    assert payload["graph"]["nodes"]
    assert "regions" in payload and "ms" in payload

    # Endpoint target (resolves parent instance + computes driving cone)
    ep_path = None
    for n in payload["graph"]["nodes"]:
        if n["op"] == "SIGNAL" and n.get("is_output") and n.get("endpoint_id"):
            ep_path = n["endpoint_id"].removeprefix("ep:")
            break
    if ep_path is None:
        ep_path = "soc_top.gpu_status"
    re_j = run("logic", ep_path, "--json", "--db", db)
    assert re_j.exit_code == 0, re_j.output
    ep_payload = json.loads(re_j.stdout)
    assert ep_payload["target_kind"] == "endpoint"
    assert ep_payload["endpoint"] == ep_path
    assert isinstance(ep_payload["cone_node_ids"], list) and len(ep_payload["cone_node_ids"]) >= 1

    re_t = run("logic", ep_path, "--db", db)
    assert re_t.exit_code == 0 and f"endpoint: {ep_path}" in re_t.stdout

    # Unknown target fails cleanly
    assert run("logic", "soc_top.does_not_exist", "--db", db).exit_code == 2


# ----------------------------------------------------------------- blackbox
def test_blackbox_list_add_remove(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    root = tmp_path / "bb_proj"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "top.sv").write_text(
        "module top(input logic clk, input logic [7:0] a, output logic [3:0] y);\n"
        "  logic [3:0] w;\n"
        "  ip_missing u_ip (.clk(clk), .din(a), .dout(w));\n"
        "  assign y = w;\n"
        "endmodule\n",
        encoding="utf-8",
    )
    pf = root / "project.yaml"
    pf.write_text(
        "schema_version: '1.0'\n# keep comment\nproject: {name: bb_proj, top: top}\n"
        "sources:\n  - language: systemverilog\n    files: [rtl/top.sv]\n",
        encoding="utf-8",
    )
    db = tmp_path / "bb.db"

    # Empty list initially
    r0 = run("blackbox", "list", "--project", pf, "--json")
    assert r0.exit_code == 0, r0.output
    assert json.loads(r0.stdout)["configured_modules"] == []

    # Add two modules (one needed by RTL, one extra)
    ra = run("blackbox", "add", "ip_missing", "ip_extra", "--project", pf, "--json")
    assert ra.exit_code == 0, ra.output
    assert set(json.loads(ra.stdout)["modules"]) == {"ip_missing", "ip_extra"}
    assert "# keep comment" in pf.read_text(encoding="utf-8")

    # Compile now succeeds with ip_missing elaborated as BLACKBOX
    rc = run("compile", pf, "--db", db)
    assert rc.exit_code == 0, rc.output

    # List shows both configured modules and elaborated BLACKBOX definitions
    rl = run("blackbox", "list", "--project", pf, "--db", db, "--json")
    assert rl.exit_code == 0, rl.output
    ldata = json.loads(rl.stdout)
    assert ldata["configured_modules"] == ["ip_missing", "ip_extra"]
    assert any(e["name"] == "ip_missing" and e["instances"] == 1 and e["ports"] == 3 for e in ldata["elaborated"])

    rl_txt = run("blackbox", "list", "--project", pf, "--db", db)
    assert rl_txt.exit_code == 0 and "ip_missing" in rl_txt.stdout and "elaborated blackbox" in rl_txt.stdout

    # Remove ip_extra
    rr = run("blackbox", "remove", "ip_extra", "--project", pf, "--json")
    assert rr.exit_code == 0, rr.output
    rdata = json.loads(rr.stdout)
    assert rdata["removed"] == ["ip_extra"] and rdata["modules"] == ["ip_missing"]

    # Removing a module not in project.yaml exits 2
    assert run("blackbox", "remove", "ip_extra", "--project", pf).exit_code == 2

    # Remove final module -> block cleanly removed, comment still preserved
    rr2 = run("blackbox", "remove", "ip_missing", "--project", pf)
    assert rr2.exit_code == 0, rr2.output
    txt = pf.read_text(encoding="utf-8")
    assert "# keep comment" in txt and "ip_missing" not in txt


def test_blackbox_add_remove_handwritten_section(tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    root = tmp_path / "hw"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "top.sv").write_text("module top; endmodule\n", encoding="utf-8")
    pf = root / "project.yaml"
    pf.write_text(
        "schema_version: '1.0'\nproject: {name: hw, top: top}\n"
        "sources:\n  - language: systemverilog\n    files: [rtl/top.sv]\n"
        "blackbox:\n  modules:\n    - bb_a\n",
        encoding="utf-8",
    )
    ra = run("blackbox", "add", "bb_b", "--project", pf, "--json")
    assert ra.exit_code == 0, ra.output
    assert json.loads(ra.stdout)["modules"] == ["bb_a", "bb_b"]
    rr = run("blackbox", "remove", "bb_a", "--project", pf, "--json")
    assert rr.exit_code == 0, rr.output
    assert json.loads(rr.stdout)["modules"] == ["bb_b"]


# ----------------------------------------------------------------- waivers
def test_waivers_add_file_validation_idempotent_and_prune(soc_env):
    root, db = soc_env
    pf = root / "project.yaml"
    before = pf.read_text(encoding="utf-8")

    wdir = root / "waivers_team"
    wdir.mkdir()
    good = wdir / "team.yaml"
    good.write_text(
        "waivers:\n"
        "  - check: CONN007\n"
        "    reason: intentional tie-off\n"
        "  - check: CONN005\n"
        "    where: soc_top.u_nowhere\n"
        "    reason: stale entry\n",
        encoding="utf-8",
    )
    bad = wdir / "bad.yaml"
    bad.write_text("waivers:\n  - check: CONN007\n", encoding="utf-8")  # missing reason

    # Invalid YAML refused, project.yaml untouched
    r_bad = run("waivers", "add-file", bad, "--project", pf)
    assert r_bad.exit_code == 2 and "reason" in r_bad.output
    assert pf.read_text(encoding="utf-8") == before

    # Missing file refused
    assert run("waivers", "add-file", wdir / "missing.yaml", "--project", pf).exit_code == 2

    # Valid attach
    r_ok = run("waivers", "add-file", good, "--project", pf, "--json")
    assert r_ok.exit_code == 0, r_ok.output
    j = json.loads(r_ok.stdout)
    assert j["added"] == "waivers_team/team.yaml" and j["already_listed"] is False
    assert "waivers_team/team.yaml" in pf.read_text(encoding="utf-8")

    # Duplicate without --idempotent fails with exit 2
    r_dup = run("waivers", "add-file", good, "--project", pf)
    assert r_dup.exit_code == 2 and "already listed" in r_dup.output

    # Duplicate with --idempotent succeeds cleanly
    r_idem = run("waivers", "add-file", good, "--project", pf, "--idempotent", "--json")
    assert r_idem.exit_code == 0, r_idem.output
    assert json.loads(r_idem.stdout)["already_listed"] is True

    # `waivers` lists entries including stale status
    r_list = run("waivers", "--db", db, "--json")
    assert r_list.exit_code == 0, r_list.output
    wdata = json.loads(r_list.stdout)
    assert len(wdata["waivers"]) == 2 and wdata["stale"] == 1

    # `waivers prune --dry-run` reports stale without deleting; `waivers prune` removes it
    r_pdry = run("waivers", "prune", "--dry-run", "--db", db, "--json")
    assert r_pdry.exit_code == 0 and json.loads(r_pdry.stdout)["removed"] == 1
    assert len(json.loads(run("waivers", "--db", db, "--json").stdout)["waivers"]) == 2

    r_prune = run("waivers", "prune", "--db", db, "--json")
    assert r_prune.exit_code == 0 and json.loads(r_prune.stdout)["removed"] == 1
    assert len(json.loads(run("waivers", "--db", db, "--json").stdout)["waivers"]) == 1

    # `waivers remove 0` removes the remaining waiver
    r_rem = run("waivers", "remove", "0", "--db", db, "--json")
    assert r_rem.exit_code == 0 and json.loads(r_rem.stdout)["removed"]["check"] == "CONN007"
    assert len(json.loads(run("waivers", "--db", db, "--json").stdout)["waivers"]) == 0

    # `waivers remove-file` detaches from project.yaml
    r_rf = run("waivers", "remove-file", "waivers_team/team.yaml", "--project", pf, "--json")
    assert r_rf.exit_code == 0 and json.loads(r_rf.stdout)["removed"] == "waivers_team/team.yaml"
    assert "waivers_team/team.yaml" not in pf.read_text(encoding="utf-8")


# ----------------------------------------------------------------- desktop.py SOCBUILDER_DB
def test_desktop_project_db_and_run_app_honor_socbuilder_db(tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl"))
    pf = root / "project.yaml"

    # Without SOCBUILDER_DB -> defaults to <project>/db/design.db
    monkeypatch.delenv("SOCBUILDER_DB", raising=False)
    assert desktop.project_db(pf) == root / "db" / "design.db"

    # With SOCBUILDER_DB -> honors env var
    custom_db = tmp_path / "local_disk" / "custom.db"
    monkeypatch.setenv("SOCBUILDER_DB", str(custom_db))
    assert desktop.project_db(pf) == custom_db

    # run_app compiles into SOCBUILDER_DB and serves it directly (never creating <project>/db/design.db)
    seen = {}

    class FakeWindow:
        def __init__(self, args):
            url = next(a for a in args if a.startswith("--app=")).split("=", 1)[1]
            seen["url"] = url
            seen["summary"] = json.loads(urllib.request.urlopen(url + "api/summary", timeout=10).read())

        def wait(self):
            return 0

    monkeypatch.setattr(desktop, "app_browser", lambda: "fake-edge")
    monkeypatch.setattr(desktop.subprocess, "Popen", FakeWindow)
    monkeypatch.setattr(desktop, "HANDOFF_S", 0)

    lines: list[str] = []
    assert desktop.run_app(pf, say=lines.append) == 0
    assert custom_db.is_file()
    assert not (root / "db" / "design.db").exists()
    assert seen["summary"]["project"] == "soc_v1"
    assert "?" not in seen["url"]
    assert any(str(custom_db) in ln for ln in lines)
