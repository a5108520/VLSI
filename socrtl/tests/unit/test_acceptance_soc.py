"""End-to-end acceptance on the regression SoC (soc_v1): compile -> query -> check -> edit -> IP -> apply.

30 numbered steps through the real CLI and REST API; nothing mocked. The tree is a private copy and
every step that must not write is checked to leave it byte-identical.
"""

from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api import create_app
from socrtl.apps.cli.main import app as cli

warnings.filterwarnings("ignore", category=DeprecationWarning)
CATALOG = Path(__file__).parents[1] / "ip_catalog"
GPU = "soc_top.u_cluster.u_accel.u_gpu"
runner = CliRunner()


# what differs from the pristine tree at the end: the three modules the promotion edited (gpu_top already had the
# port) + the timer files that remove_ip unlisted but, by design, never deleted
CHANGED = ["ip/timer/1.0.0/ip.yaml", "ip/timer/1.0.0/rtl/timer_top.sv", "rtl/accel_top.sv", "rtl/cluster_top.sv",
           "rtl/soc_top.sv"]


def tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and ".socrtl" not in p.parts}


@pytest.fixture
def world(design, tmp_path, monkeypatch):
    root = design("soc_v1")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setenv("SOCBUILDER_DB", str(work / "design.db"))
    monkeypatch.chdir(root)
    return root, work


def run(*args, ok=0):
    r = runner.invoke(cli, [str(a) for a in args])
    assert r.exit_code == ok, f"{args} -> {r.exit_code}\n{r.output}"
    return r.stdout


def test_thirty_step_acceptance(world):  # noqa: PLR0915 - one narrative, deliberately linear
    root, work = world
    cs = lambda n: work / "changes" / n  # noqa: E731
    pristine = tree(root)
    project = root / "project.yaml"

    # 1-2 -- compile and record ---------------------------------------------------------------
    out = run("compile", project)
    assert "OK:" in out and "snap-" in out                                                        # 1
    assert "snap-" in run("snapshots")                                                            # 2

    # 3-9 -- query: hierarchy, objects, ports, checks, traces, interfaces -----------------------
    h = run("hierarchy", "--depth", "4")
    assert "u_cluster" in h and "u_accel" in h and "g_gpc[0:3].u_gpc" in h                         # 3
    assert "gpu_top" in run("show", GPU)                                                          # 4
    assert "scan_mode" in run("ports", GPU) and "unconnected" in run("ports", GPU)                # 5
    findings = run("check", ok=1)  # exit 1: the design has error findings
    assert "CONN001" in findings and "scan_mode" in findings                                      # 6
    t = run("trace", "soc_top.dft_en", "--direction", "loads", "--collapse")
    assert "u_gpc" in t                                                                           # 7
    assert "irq" in run("loads", "soc_top.irq_gpu", "--resolved")                                  # 8
    assert "DFT" in run("interfaces") and "no connected interfaces" in run("interfaces", "--links")  # 9

    # 10 -- advisory candidate ranking (REST) ------------------------------------------------------
    client = TestClient(create_app(work / "design.db", project=project))
    cands = client.get("/api/candidates", params={"port": f"{GPU}.scan_mode"}).json()
    assert cands["candidates"][0]["path"] == "soc_top.scan_mode"                                 # 10
    assert cands["candidates"][0]["strategy"] == "PROMOTE_THROUGH_PORTS" and cands["candidates"][0]["reasons"]
    assert tree(root) == pristine

    # 11-17 -- cross-hierarchy connect: dry run, validate, replay, review, apply, recompile --------
    conn = ["edit", "connect", "--source", "soc_top.scan_mode", "--destination", f"{GPU}.scan_mode"]
    refused = run(*conn, "--out", cs("c0"), ok=2)
    assert "PROMOTE_THROUGH_PORTS" in refused                                                     # 11 (needs --promote)
    dry = run(*conn, "--promote", "--dry-run", "--out", cs("c1"))
    assert "PLANNED (dry run" in dry and "boundaries crossed" in dry and tree(root) == pristine    # 12
    ok = run(*conn, "--promote", "--out", cs("c2"))
    assert "PASS" in ok and "findings 5 -> 4" in ok                                               # 13
    assert "REPRODUCED" in run("replay", cs("c2"))                                                # 14
    assert "diff --git" in run("diff", cs("c2"))                                                  # 15
    assert "Not applied" in run("apply", cs("c2")) and tree(root) == pristine                     # 16
    run("apply", cs("c2"), "--yes")
    after_connect = tree(root)
    assert after_connect != pristine
    c = json.loads(run("compile", project, "--json"))                                             # 17
    plan2 = json.loads((cs("c2") / "validation.json").read_text())
    assert c["status"] == "ok" and c["snapshot_id"] == plan2["result_snapshot"]
    assert "CONN001" not in run("check", ok=1)                                                    # 17b: resolved

    # 18-19 -- a local net, then the IP catalog ------------------------------------------------------
    run("edit", "add-signal", "--module", "soc_top", "--name", "timer_irq", "--out", cs("s1"))   # 18
    run("apply", cs("s1"), "--yes")
    run("compile", project)
    cat = ["--catalog", CATALOG / "uart", "--catalog", CATALOG / "timer"]
    assert "timer" in run("ip", "list", *cat) and "uart" in run("ip", "list", *cat)                # 19
    project_before_ip = project.read_bytes()

    # 20-23 -- add an IP (vendored + registered), tune it -----------------------------------------------
    assert "OK" in run("ip", "validate", CATALOG / "timer" / "1.0.0")                              # 20
    before_ip = tree(root)
    add = run("edit", "add-ip", "--ip", "timer", "--parent", "soc_top", "--name", "u_timer",
              "--connect", "clk=clk_sys", "--connect", "rst_n=rst_sys_n", "--connect", "irq=timer_irq",
              "--param", "WIDTH=24", *cat, "--out", cs("ip1"))
    assert "IP timer@1.0.0 as soc_top.u_timer" in add and "PASS" in add                           # 21
    assert tree(root) == before_ip
    run("apply", cs("ip1"), "--yes")
    run("compile", project)
    assert "u_timer" in run("hierarchy", "--depth", "2")                                          # 22
    sp = run("edit", "set-parameter", "--instance", "soc_top.u_timer", "--name", "WIDTH", "--value", "32",
             "--out", cs("p1"))
    assert "PASS" in sp and ".WIDTH(32)" in sp                                                    # 23
    run("apply", cs("p1"), "--yes")
    run("compile", project)

    # 24-27 -- refusals: nothing is guessed, nothing is written -------------------------------------------
    snapshot_now = tree(root)
    bad = run("edit", "remove-ip", "--instance", "soc_top.u_smmu", "--out", cs("r1"), ok=2)
    assert "REQUIRES_REVIEW" in bad and "soc_top.u_cpu.irq_i" in bad                              # 24
    unknown = run("edit", "connect-port", "--instance", "soc_top.u_cluster", "--port", "no_such_port",
                  "--expression", "clk_gpu", "--out", cs("r2"), ok=2)
    assert "unknown" in unknown.lower()                                                           # 25
    low = run("edit", "set-parameter", "--instance", "soc_top.u_timer", "--name", "WIDTH", "--value", "2",
              "--out", cs("r3"), ok=2)
    assert "allows WIDTH in [8, 64]" in low                                                       # 26
    cands2 = client.get("/api/candidates", params={"port": "soc_top.u_timer.enable"}).json()
    assert cands2["currently_connected"] == "1'b1"                                                # 27
    assert tree(root) == snapshot_now

    # 28-30 -- remove the IP again: back to the post-connect design ------------------------------------------
    rm = run("edit", "remove-ip", "--instance", "soc_top.u_timer", "--remove-sources", "--out", cs("rm1"))
    assert "SAFE_TO_REMOVE" in rm and "PASS" in rm                                                # 28
    run("apply", cs("rm1"), "--yes")
    c2 = json.loads(run("compile", project, "--json"))
    assert c2["status"] == "ok"
    assert "u_timer" not in run("hierarchy", "--depth", "2")                                      # 29
    assert (root / "ip/timer/1.0.0/rtl/timer_top.sv").is_file()  # unlisted, never deleted
    assert project.read_bytes() == project_before_ip                                             # 30: project.yaml restored
    now = tree(root)
    changed = sorted(k for k in now if now[k] != pristine.get(k))
    assert changed == CHANGED, changed
