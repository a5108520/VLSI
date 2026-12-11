"""IO Studio virtual systems: instances of any modules in a virtual hierarchy of your own -> one .io state per module."""

from __future__ import annotations

import pytest
import yaml

from socrtl.iostudio import studio as S
from socrtl.iostudio import vsystem as V
from socrtl.services import io_service as IO

GPC = [f"soc_top.u_cluster.u_accel.u_gpu.g_gpc[{i}].u_gpc" for i in range(4)]
ACCEL = "soc_top.u_cluster.u_accel"


@pytest.fixture
def soc(compile_design):
    root, out = compile_design("soc_v1")
    return root, out.model


def spec(**over):
    s = {"name": "sys1", "root": {"name": "SYS", "kind": "ordinary", "children": [
        {"name": "OUTER", "kind": "ordinary", "children": [
            {"name": "GRP", "kind": "repeated", "copies": ["g0", "g1"], "members": GPC[:2]}]},
        {"name": "SIDE", "kind": "ordinary", "members": [ACCEL]}]}}
    s.update(over)
    return s


def test_tree_is_checked_explicitly(soc):
    _, m = soc
    s = V.check(m, spec())
    assert V.chains(s)[GPC[0]] == V.chains(s)[GPC[1]] and [n["name"] for n in V.chains(s)[GPC[0]]] == ["GRP", "OUTER", "SYS"]
    for bad, msg in ((spec(name="a b"), "name"), (spec(bogus=1), "unknown"),
                     ({"name": "x", "root": {"name": "S", "members": ["nope.inst"]}}, "not an instance"),
                     ({"name": "x", "root": {"name": "S", "members": [GPC[0]], "children": [{"name": "S"}]}}, "twice"),
                     ({"name": "x", "root": {"name": "S", "members": [GPC[0]], "children": [{"name": "T", "members": [GPC[0]]}]}}, "placed twice"),
                     ({"name": "x", "root": {"name": "S", "kind": "repeated", "members": [GPC[0]]}}, "copies"),
                     ({"name": "x", "root": {"name": "S"}}, "at least one instance")):
        with pytest.raises(V.VsysError, match=msg):
            V.check(m, bad)


def test_connections_are_kept_and_reach_comes_from_the_virtual_levels(soc):
    _, m = soc
    sm = V.summary(m, spec())
    pairs = {(c["a_port"], c["b_port"], c["inside"]) for c in sm["connections"] if {c["a"], c["b"]} == set(GPC[:2])}
    assert ("clk", "clk", "GRP") in pairs and ("data_i", "data_i", "GRP") in pairs
    assert any(ACCEL in (c["a"], c["b"]) and c["inside"] == "SYS" for c in sm["connections"])   # a member containing others
    d = V.derive(m, spec())
    gpc = next(x for x in d["modules"] if x["module"] == "gpc_top")
    st = gpc["state"]
    assert S.structure(st)["mode"] == "virtual" and [lv["name"] for lv in S.structure(st)["levels"]] == ["GRP", "OUTER", "SYS"]
    assert st["vsys"]["real"] == {"g_gpc_0_u_gpc": GPC[0], "g_gpc_1_u_gpc": GPC[1]}
    rows = {r["port"]: r for r in st["rows"]}
    # IO boundaries: the level holding the instance (GRP, repeated) + layout / repeated levels; OUTER / SYS (ordinary,
    # above the first) are hierarchy only. done_o meets only the other GPC (inside GRP): reach 1; clk also meets u_accel
    # (inside SYS): it crosses GRP only -> reach 2
    assert [lv["kind"] for lv in S.structure(st)["levels"]] == ["repeated", "none", "none"]
    assert rows["done_o"]["reach"] == 1 and rows["done_o"]["cells"]["UPTO"]["value"] == "1"
    assert rows["clk"]["reach"] == 2 and rows["clk"]["cells"]["UPTO"]["value"] == "2"
    assert rows["data_i[7:0]"]["cells"]["NET_g_gpc_1_u_gpc"]["value"] == "bus[15:8]"            # the RTL net name
    c = rows["clk"]["cells"]["UPTO"]
    assert c["source"] == "connectivity" and c["status"] == "proposed" and "virtual system sys1" in c["note"]
    acc = next(x for x in d["modules"] if x["module"] == "accel_top")["state"]
    arow = {r["port"]: r for r in acc["rows"]}
    assert arow["clk"]["reach"] == 2                                       # leaves SIDE to meet the GPCs inside SYS
    assert arow["irq"].get("reach") is None and arow["irq"]["cells"]["NET"]["value"] == "irq"   # outside only: yours



def test_a_multi_level_in_a_virtual_system_is_kept_as_multi(soc):
    """multi (several instances, NOT repeated) is a level kind of the virtual system as in IO Studio: an IO boundary
    whose instance names stay in the module's structure."""
    _, m = soc
    s = spec()
    s["root"]["children"][0]["children"][0].update(kind="multi", copies=["grp0", "grp1"])
    assert V.check(m, s)["root"]["children"][0]["children"][0]["kind"] == "multi"
    gpc = next(x for x in V.derive(m, s)["modules"] if x["module"] == "gpc_top")
    assert not gpc.get("error"), gpc
    lv = S.structure(gpc["state"])["levels"]
    assert [x["kind"] for x in lv] == ["multi", "none", "none"] and lv[0]["copies"] == ["grp0", "grp1"]
    with pytest.raises(V.VsysError, match="copies"):
        bad = spec()
        bad["root"]["children"][0]["children"][0].update(kind="multi", copies=[])
        V.check(m, bad)

def test_one_module_in_differently_shaped_chains_is_refused(soc):
    _, m = soc
    s = {"name": "bad", "root": {"name": "SYS", "kind": "ordinary", "members": [GPC[2]], "children": [
        {"name": "A", "kind": "ordinary", "members": GPC[:2]}]}}
    d = V.derive(m, s)
    g = next(x for x in d["modules"] if x["module"] == "gpc_top")
    assert "different virtual chains" in g["error"]
    # the first level is always an IO boundary (even 'none'); a layout level above it is one too
    s2 = {"name": "lay", "root": {"name": "LAY", "kind": "layout", "children": [
        {"name": "P", "kind": "none", "members": GPC[:1]}, {"name": "Q", "kind": "none", "members": [ACCEL]}]}}
    st = next(x for x in V.derive(m, s2)["modules"] if x["module"] == "gpc_top")["state"]
    assert [(lv["name"], lv["kind"]) for lv in S.structure(st)["levels"]] == [("P", "ordinary"), ("LAY", "custom")]
    assert {r["port"]: r for r in st["rows"]}["clk"]["reach"] == 2                # leaves P, meets u_accel inside LAY


def test_files_rest_and_cli(soc, tmp_path):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from socrtl.apps.api.app import create_app
    from socrtl.apps.cli.main import app as cli
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root, _ = soc
    pf = root / "project.yaml"
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(pf))
    c = TestClient(create_app(db, project=pf, changes_dir=tmp_path / "chg"))
    chk = c.post("/api/io/vsys/check", json={"spec": spec()}).json()
    assert chk["chains"][ACCEL] == ["SIDE", "SYS"] and chk["connections"]
    assert c.post("/api/io/vsys/check", json={"spec": {"name": "x"}}).status_code == 422
    assert c.post("/api/io/vsys", json={"spec": spec()}).status_code == 200
    assert (root / "io" / "sys1.vsys.yaml").read_text().startswith("# SoC Builder virtual system")
    assert c.post("/api/io/vsys", json={"spec": spec()}).status_code == 422                      # exists
    assert c.get("/api/io/vsys").json()[0]["members"] == 3
    dry = c.post("/api/io/vsys/sys1/derive", json={"dry_run": True}).json()
    assert {r["module"]: r["status"] for r in dry["modules"]} == {"gpc_top": "preview", "accel_top": "preview"}
    assert not IO.state_path(pf, "gpc_top").exists()
    w = c.post("/api/io/vsys/sys1/derive", json={}).json()
    assert all(r["status"] == "written" for r in w["modules"])
    assert c.get("/api/io/state", params={"module": "gpc_top"}).json()["state"]["vsys"]["name"] == "sys1"
    again = c.post("/api/io/vsys/sys1/derive", json={}).json()
    assert all(r["status"] == "kept" for r in again["modules"])                                   # confirm to replace
    assert all(r["status"] == "written" for r in c.post("/api/io/vsys/sys1/derive", json={"overwrite": True}).json()["modules"])
    one = c.post("/api/io/vsys/sys1/derive", json={"dry_run": True, "modules": ["accel_top"]}).json()["modules"]
    assert [r["module"] for r in one] == ["accel_top"]                                            # one module at a time
    ren = c.post("/api/io/vsys", json={"spec": spec(name="sys2"), "rename_from": "sys1"}).json()
    assert ren["name"] == "sys2" and not (root / "io" / "sys1.vsys.yaml").exists()
    args = ["--db", str(db), "--project", str(pf)]
    run = CliRunner()
    shown = run.invoke(cli, ["io", "vsys", "sys2", *args])
    assert shown.exit_code == 0 and f"{ACCEL}: SIDE < SYS" in shown.output, shown.output
    f = tmp_path / "s3.yaml"
    f.write_text(yaml.safe_dump(spec(name="sys3")))
    d = run.invoke(cli, ["io", "vsys", "--save", str(f), "--derive", "--dry-run", *args])
    assert d.exit_code == 0 and "gpc_top" in d.output and "reach set" in d.output, d.output
    assert c.delete("/api/io/vsys/sys3").json()["deleted"] is True
