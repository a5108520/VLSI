"""showcase_soc: ONE design holding every demo scenario (soc_v1 + deep rs fan-out + AXI/APB + mixed VHDL/SV + 100 cores).

The fixtures it is assembled from (soc_v1, soc_v1_rs, axi_soc, mixed_soc) stay unchanged; this test only guards that the
showcase keeps compiling and keeps each scenario it is documented for (README "Showcase SoC")."""

from __future__ import annotations

import pytest

from socrtl.frontends.ghdl.adapter import GhdlFrontend
from socrtl.model.schema import Language
from socrtl.services.query_service import QueryService
from socrtl.services.query_service.schematic import scope_graph
from socrtl.services.search_service import run_search


# the showcase contains the mixed VHDL + SystemVerilog part: it needs GHDL like the other mixed-language tests
pytestmark = pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")

# the always-on branch: 10 instance levels below soc_top, through a generate block (g_bank[*]) at level 5
DEEP = "soc_top.u_aon.u_pmu.u_pwr_seq.u_dom_ctl.u_isl.g_bank[1].u_sw_bank.u_sw_grp.u_sw_cell.u_rst_sync.u_ff"


@pytest.fixture(scope="module")
def showcase(tmp_path_factory):
    import shutil
    from pathlib import Path

    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    src = Path(__file__).parents[1] / "regression_designs" / "showcase_soc"
    root = tmp_path_factory.mktemp("show") / "showcase_soc"
    shutil.copytree(src, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl"))
    with SnapshotStore(root.parent / "design.db") as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        q = QueryService.from_store(st, st.latest_snapshot_id())
    return out, q


def test_compiles_with_every_part(showcase):
    out, q = showcase
    m = q.model
    assert m.error_count == 0
    paths = {i.path for i in m.instances}
    for p in ("soc_top.u_cluster.u_accel.u_gpu.g_gpc[3].u_gpc", "soc_top.u_cluster.u_accel.u_pwr1",
              "soc_top.u_axi.u_gpu", "soc_top.u_axi.u_apbm", "soc_top.u_mixed.u_fifo", "soc_top.u_many.u_core99.u_leaf", DEEP):
        assert p in paths, p
    assert any(d.language == Language.VHDL for d in m.definitions if d.elaborated)


def test_each_scenario_is_there(showcase):
    _, q = showcase
    m = q.model
    # deep fan-out demo: 6 dangling rs inputs, soc_top has no rs yet
    assert run_search(m, "kind:port name:rs dir:input state:open")["total"] == 6
    assert all(e.path != "soc_top.rs" for e in m.endpoints)
    # logical interfaces (AXI / APB) in u_axi
    protos = {g.protocol for g in m.interface_groups}
    assert {"AXI4", "APB"} <= protos
    # a big scope: 100 siblings with high-fanout nets (net flags in the GUI)
    g = scope_graph(m, "soc_top.u_many", (), 400, True, False)
    assert sum(1 for n in g.nodes if n.kind == "instance") == 100
    # problems to triage from every part
    checks = {f.check_id for f in m.check_findings}
    assert {"CONN001", "CONN003", "CONN005"} <= checks
    # patterns + path finder across parts
    r = q.find_paths("soc_top.dft_en", "soc_top.u_many.*.scan_en")
    assert r["found"] == 100


def test_deep_hierarchy(showcase):
    _, q = showcase
    m = q.model
    inst = {i.id: i for i in m.instances}

    def depth(i):
        d = 0
        while i.parent_id:
            i, d = inst[i.parent_id], d + 1
        return d
    assert max(depth(i) for i in m.instances) == 10
    # the deep open input (both generate copies) is a CONN001 at level 10
    open_wake = run_search(m, "kind:port name:wake_i dir:input state:open")
    assert open_wake["total"] == 2 and all(h["path"].startswith("soc_top.u_aon.") for h in open_wake["hits"])
    r = q.find_paths("soc_top.clk_sys", "soc_top.u_aon.**.u_ff.clk")
    assert r["found"] == 2 and len(r["paths"][0]["edges"]) >= 10
