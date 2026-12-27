"""Wave 5 backend tests for checks, IO Studio, Search, Path Finder, and Equiv."""

from __future__ import annotations

import shutil
import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.check_service import CheckRunner, registered_checks, run_checks
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import ProjectError, load_project
from socrtl.services.search_service import SearchError, group_paths, parse_query, run_search

warnings.filterwarnings("ignore", category=DeprecationWarning)


def _compile_sv(tmp_path: Path, name: str, files: dict[str, str], extra_yaml: str = ""):
    root = tmp_path / name
    (root / "rtl").mkdir(parents=True, exist_ok=True)
    rel_files = []
    for fname, body in files.items():
        p = root / "rtl" / fname
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
        rel_files.append(f"rtl/{fname}")
    file_lines = "\n".join(f"      - {f}" for f in rel_files)
    (root / "project.yaml").write_text(
        'schema_version: "1.0"\n'
        "project:\n"
        f"  name: {name}\n"
        "  top: top\n"
        "sources:\n"
        "  - language: systemverilog\n"
        "    files:\n"
        f"{file_lines}\n"
        f"{extra_yaml}",
        encoding="utf-8",
    )
    db = tmp_path / f"{name}.db"
    proj = load_project(root / "project.yaml")
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(proj)
    return root, db, out.model


# ------------------------------------------------------------------ 1. COMB001 combinational loop check
def test_comb001_detects_continuous_and_always_comb_and_cross_module_loops(tmp_path):
    assert "COMB001" in registered_checks()

    # Positive 1: continuous assignment cycle a -> b -> c -> a
    _, _, m_cont = _compile_sv(tmp_path, "comb_cont", {
        "top.sv": (
            "module top(input logic en, output logic y);\n"
            "  logic a, b, c;\n"
            "  assign a = b & en;\n"
            "  assign b = ~c;\n"
            "  assign c = a;\n"
            "  assign y = c;\n"
            "endmodule\n"
        ),
    })
    loops = [f for f in m_cont.check_findings if f.check_id == "COMB001"]
    assert len(loops) == 1
    assert loops[0].severity.value == "error"
    assert loops[0].category == "combinational"
    assert set(loops[0].evidence["cycle"]) == {"top.a", "top.b", "top.c"}
    for ep_name in ("top.a", "top.b", "top.c"):
        assert ep_name in loops[0].message

    # Positive 2: always_comb feedback loop
    _, _, m_ac = _compile_sv(tmp_path, "comb_always", {
        "top.sv": (
            "module top(input logic en, output logic y);\n"
            "  logic p, q;\n"
            "  always_comb begin\n"
            "    p = q ^ en;\n"
            "    q = ~p;\n"
            "  end\n"
            "  assign y = q;\n"
            "endmodule\n"
        ),
    })
    loops_ac = [f for f in m_ac.check_findings if f.check_id == "COMB001"]
    assert len(loops_ac) == 1
    assert set(loops_ac[0].evidence["cycle"]) == {"top.p", "top.q"}

    # Positive 3: cross-module combinational loop through port bindings
    _, _, m_hier = _compile_sv(tmp_path, "comb_hier", {
        "inv.sv": "module inv(input logic a, output logic y); assign y = ~a; endmodule\n",
        "top.sv": (
            "module top(output logic out);\n"
            "  logic w1, w2;\n"
            "  inv u1(.a(w1), .y(w2));\n"
            "  inv u2(.a(w2), .y(w1));\n"
            "  assign out = w1;\n"
            "endmodule\n"
        ),
    })
    loops_h = [f for f in m_hier.check_findings if f.check_id == "COMB001"]
    assert len(loops_h) == 1
    assert {"top.w1", "top.w2"} <= set(loops_h[0].evidence["cycle"])


def test_comb001_no_false_positives_on_ff_or_disjoint_bus_slices(tmp_path):
    _, _, m = _compile_sv(tmp_path, "comb_clean", {
        "top.sv": (
            "module top(\n"
            "  input  logic       clk,\n"
            "  input  logic       rst_n,\n"
            "  input  logic [3:0] din,\n"
            "  output logic [7:0] q_out,\n"
            "  output logic [7:0] slice_out,\n"
            "  output logic [3:0] ripple_out\n"
            ");\n"
            "  // Sequential loop broken by always_ff: NOT a combinational loop\n"
            "  logic [7:0] q, next_q;\n"
            "  assign next_q = q + 8'd1;\n"
            "  always_ff @(posedge clk or negedge rst_n) begin\n"
            "    if (!rst_n) q <= 8'd0;\n"
            "    else        q <= next_q;\n"
            "  end\n"
            "  assign q_out = q;\n"
            "\n"
            "  // Disjoint bus slices & ripple shift on same net: NOT a combinational loop\n"
            "  logic [7:0] bus;\n"
            "  assign bus[3:0] = din;\n"
            "  assign bus[7:4] = bus[3:0];\n"
            "  assign slice_out = bus;\n"
            "\n"
            "  logic [3:0] rip;\n"
            "  assign rip[0] = din[0];\n"
            "  assign rip[3:1] = rip[2:0];\n"
            "  assign ripple_out = rip;\n"
            "endmodule\n"
        ),
    })
    assert [f for f in m.check_findings if f.check_id == "COMB001"] == []


# ------------------------------------------------------------------ 2. project.yaml checks: config
def test_project_yaml_checks_disable_and_severity_overrides(design, tmp_path):
    root = design("soc_v1")
    pf = root / "project.yaml"

    # Without checks: backwards compatible, canonical_config omits "checks"
    base_proj = load_project(pf)
    assert "checks" not in base_proj.canonical_config()

    # With checks: disable CONN007 and downgrade CONN005 from error to warning
    pf.write_text(
        pf.read_text(encoding="utf-8")
        + "\nchecks:\n  disable:\n    - CONN007\n  severity:\n    CONN005: warning\n",
        encoding="utf-8",
    )
    proj = load_project(pf)
    assert proj.checks == {"disable": ["CONN007"], "severity": {"CONN005": "warning"}}
    assert proj.canonical_config()["checks"] == {"disable": ["CONN007"], "severity": {"CONN005": "warning"}}

    db = tmp_path / "cfg.db"
    with SnapshotStore(db) as st:
        m = CompilationManager(st).compile_project(proj).model
        by_id = {}
        for f in m.check_findings:
            by_id.setdefault(f.check_id, []).append(f.severity.value)
        assert "CONN007" not in by_id
        assert by_id["CONN005"] == ["warning"]
        assert by_id["CONN001"] == ["error"]
        assert CheckRunner(st).run(m.snapshot_id) == m.check_findings

    # Direct config override on run_checks
    overridden = run_checks(m, config={"disable": ["CONN001", "CONN007"], "severity": {"CONN003": "note"}})
    assert not any(f.check_id in ("CONN001", "CONN007") for f in overridden)
    assert all(f.severity.value == "note" for f in overridden if f.check_id == "CONN003")

    # Invalid severity rejected by project schema
    pf_bad = tmp_path / "bad_project.yaml"
    pf_bad.write_text(
        pf.read_text(encoding="utf-8").replace("CONN005: warning", "CONN005: critical"),
        encoding="utf-8",
    )
    with pytest.raises(ProjectError, match="schema validation"):
        load_project(pf_bad)


# ------------------------------------------------------------------ 3. IO Studio DELETE state & bulk-fill
def test_io_state_delete_and_single_request_bulk_fill(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "io.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))

    inst = "soc_top.u_cluster.u_accel.u_gpu"
    mod_info = c.get("/api/io/module", params={"instance": inst}).json()
    mod = mod_info["module"]
    assert mod_info["has_state"] is False

    # Generate working state
    gen = c.post("/api/io/generate", json={"instances": [inst]})
    assert gen.status_code == 200
    st_json = gen.json()
    assert c.get("/api/io/module", params={"instance": inst}).json()["has_state"] is True
    assert st_json["summary"]["cells"].get("unresolved", 0) > 0

    # Single-request bulk-fill: fill all empty non-PORT columns with '-'
    bf = c.post("/api/io/bulk-fill", json={"module": mod, "value": "-"})
    assert bf.status_code == 200
    bf_json = bf.json()
    assert bf_json["result"]["filled"] > 0
    assert len(bf_json["result"]["columns"]) >= 1
    assert bf_json["summary"]["cells"].get("unresolved", 0) == 0
    for row in bf_json["state"]["rows"]:
        for col in bf_json["state"]["columns"]:
            if col != "PORT":
                assert row["cells"][col]["value"] not in (None, "")

    # Invalid column in bulk-fill -> 422
    assert c.post("/api/io/bulk-fill", json={"module": mod, "columns": ["NO_SUCH_COL"], "value": "-"}).status_code == 422

    # DELETE /api/io/state genuinely removes persisted server state
    r_del = c.delete("/api/io/state", params={"module": mod})
    assert r_del.status_code == 200 and r_del.json() == {"deleted": True}
    assert c.get("/api/io/module", params={"instance": inst}).json()["has_state"] is False
    assert c.get("/api/io/state", params={"module": mod}).status_code == 404
    # Idempotent second delete
    assert c.delete("/api/io/state", params={"module": mod}).json() == {"deleted": False}


# ------------------------------------------------------------------ 4. Search loads:/drivers: & >200 group-paths
def test_search_loads_drivers_predicates_and_uncapped_group_paths(tmp_path):
    # Parse checks
    q = parse_query("kind:signal loads:0 drivers:>1")
    assert q.loads.exact == 0 and q.drivers.lo == 2
    q2 = parse_query("kind:net loads:1..10 -drivers:0")
    assert (q2.loads.lo, q2.loads.hi) == (1, 10) and len(q2.not_driver_counts) == 1
    for bad in ("loads:abc", "loads:10..2", "drivers:-1"):
        with pytest.raises(SearchError):
            parse_query(bad)

    # Compile a design with 230 replicated instances in one group + varied fanout/driver counts
    root, db, model = _compile_sv(tmp_path, "search230", {
        "leaf_cell.sv": "module leaf_cell(input logic d, output logic q); assign q = d; endmodule\n",
        "top.sv": (
            "module top(input logic fan_src, output logic [229:0] outs);\n"
            "  logic zero_drv_net;\n"
            "  logic multi_drv;\n"
            "  assign multi_drv = fan_src;\n"
            "  assign multi_drv = ~fan_src;\n"
            "  logic dead_net;\n"
            "  assign dead_net = multi_drv;\n"
            "  genvar i;\n"
            "  generate\n"
            "    for (i = 0; i < 230; i = i + 1) begin : g_u\n"
            "      leaf_cell u_cell(.d(fan_src), .q(outs[i]));\n"
            "    end\n"
            "  endgenerate\n"
            "endmodule\n"
        ),
    })
    assert model.compilation.status.value == "ok", [d.message for d in model.diagnostics]

    # loads:>50 finds top.fan_src (fans out to 230 cells + 2 assigns)
    high_fanout = run_search(model, "kind:signal loads:>50")
    assert any(h["path"] == "top.fan_src" and h["loads"] > 50 for h in high_fanout["hits"])

    # loads:0 finds dead_net
    unloaded = run_search(model, "kind:signal loads:0")
    assert any(h["path"] == "top.dead_net" for h in unloaded["hits"])

    # drivers:>1 finds multi_drv
    multi = run_search(model, "kind:signal drivers:>1")
    assert any(h["path"] == "top.multi_drv" and h["drivers"] >= 2 for h in multi["hits"])

    # drivers:0 finds zero_drv_net
    undriven = run_search(model, "kind:signal drivers:0")
    assert any(h["path"] == "top.zero_drv_net" for h in undriven["hits"])

    # loads:1..5 excludes top.fan_src (>200) and top.dead_net (0)
    mid_loads = run_search(model, "kind:signal loads:1..5")
    mid_paths = {h["path"] for h in mid_loads["hits"]}
    assert "top.multi_drv" in mid_paths and "top.dead_net" not in mid_paths and "top.fan_src" not in mid_paths

    # >200 group cap test via REST API
    c = TestClient(create_app(db, project=root / "project.yaml"))
    r = c.get("/api/search", params={"q": "kind:port name:d def:leaf_cell"}).json()
    assert r["total"] == 230
    assert len(r["groups"]) == 1
    grp = r["groups"][0]
    assert grp["group"] == "top.g_u[*].u_cell"
    assert grp["count"] == 230
    assert len(grp["paths"]) == 200
    assert grp["paths_truncated"] is True

    # POST /api/search/group-paths returns ALL 230 paths without cap
    gp = c.post("/api/search/group-paths", json={"query": "kind:port name:d def:leaf_cell", "group": grp["group"]})
    assert gp.status_code == 200
    gp_json = gp.json()
    assert gp_json["count"] == 230
    assert len(gp_json["paths"]) == 230
    assert len(set(gp_json["paths"])) == 230
    assert group_paths(model, "kind:port name:d def:leaf_cell", grp["group"])["count"] == 230


# ------------------------------------------------------------------ 5. Path Finder mode, max_depth, max_paths
def test_path_finder_mode_direct_max_depth_and_k_shortest_paths(tmp_path):
    root, db, _ = _compile_sv(tmp_path, "path_opts", {
        "buf_wire.sv": "module buf_wire(input logic [7:0] a, output logic [7:0] y); assign y = a; endmodule\n",
        "ff_stage.sv": (
            "module ff_stage(input logic clk, input logic [7:0] d, output logic [7:0] q);\n"
            "  always_ff @(posedge clk) q <= d;\n"
            "endmodule\n"
        ),
        "top.sv": (
            "module top(\n"
            "  input  logic       clk,\n"
            "  input  logic [7:0] src,\n"
            "  output logic [7:0] dst_wire,\n"
            "  output logic [7:0] dst_ff,\n"
            "  output logic [7:0] dst_multi\n"
            ");\n"
            "  // Pure wire/port path\n"
            "  logic [7:0] w_mid;\n"
            "  buf_wire u_b1(.a(src), .y(w_mid));\n"
            "  assign dst_wire = w_mid;\n"
            "\n"
            "  // Through-FF path (not direct)\n"
            "  ff_stage u_ff(.clk(clk), .d(src), .q(dst_ff));\n"
            "\n"
            "  // Multiple distinct simple paths from src to dst_multi (different hop counts)\n"
            "  logic [7:0] p1, p2a, p2b, p3a, p3b, p3c;\n"
            "  assign p1 = src;\n"
            "  assign p2a = src;\n"
            "  assign p2b = p2a;\n"
            "  assign p3a = src;\n"
            "  assign p3b = p3a;\n"
            "  assign p3c = p3b;\n"
            "  assign dst_multi = p1 ^ p2b ^ p3c;\n"
            "endmodule\n"
        ),
    })
    c = TestClient(create_app(db, project=root / "project.yaml"))

    # mode=resolved crosses FF; mode=direct does NOT cross FF
    r_ff_res = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_ff", "mode": "resolved"}).json()
    assert len(r_ff_res["edges"]) >= 2
    r_ff_dir = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_ff", "mode": "direct"}).json()
    assert r_ff_dir["edges"] == [] and r_ff_dir["notes"]

    # mode=direct succeeds on pure wire/port path
    r_wire_dir = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_wire", "mode": "direct"}).json()
    assert len(r_wire_dir["edges"]) >= 3 and r_wire_dir["mode"] == "direct"

    # max_depth caps traversal
    r_shallow = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_wire", "max_depth": 2}).json()
    assert r_shallow["edges"] == []
    r_deep = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_wire", "max_depth": 10}).json()
    assert len(r_deep["edges"]) >= 3

    # max_paths=1 keeps backwards-compatible schema (no "paths" key)
    r_one = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_multi"}).json()
    assert "paths" not in r_one and len(r_one["edges"]) == 2

    # max_paths=3 returns 3 distinct shortest simple paths ordered by length (2, 3, 4 hops)
    r_k = c.get("/api/path", params={"src": "top.src", "dst": "top.dst_multi", "max_paths": 3}).json()
    assert len(r_k["paths"]) == 3
    lengths = [len(p["edges"]) for p in r_k["paths"]]
    assert lengths == [2, 3, 4]
    assert r_k["edges"] == r_k["paths"][0]["edges"]

    # /api/paths with mode=direct skips dst_ff
    r_pat = c.get("/api/paths", params={"src": "top.src", "dst": "top.dst_*", "mode": "direct"}).json()
    targets = {p["edges"][-1]["target"] for p in r_pat["paths"]}
    assert "top.dst_wire" in targets and "top.dst_ff" not in targets

    # invalid mode -> 422
    assert c.get("/api/path", params={"src": "top.src", "dst": "top.dst_wire", "mode": "bogus"}).status_code == 422


# ------------------------------------------------------------------ 6. Equivalence unpacked-array blackbox stub
def test_equiv_unpacked_array_blackbox_stub_passes_yosys(tmp_path):
    pytest.importorskip("yowasp_yosys")
    from socrtl.services import equiv_service as EQ

    root, db, _ = _compile_sv(
        tmp_path,
        "eq_unpacked",
        {
            "child.sv": (
                "module child(input logic [7:0] arr [0:1], output logic [7:0] y);\n"
                "  assign y = arr[0] ^ arr[1];\n"
                "endmodule\n"
            ),
            "top.sv": (
                "module top(input logic [7:0] a, b, output logic [7:0] y);\n"
                "  logic [7:0] bus [0:1];\n"
                "  assign bus[0] = a;\n"
                "  assign bus[1] = b;\n"
                "  child u(.arr(bus), .y(y));\n"
                "endmodule\n"
            ),
        },
        extra_yaml="review:\n  keep_sources: true\n",
    )

    # Equivalent refactor in top (reorder assignments): must be proven EQUIVALENT with child blackboxed!
    top_sv = root / "rtl" / "top.sv"
    top_sv.write_text(
        "module top(input logic [7:0] a, b, output logic [7:0] y);\n"
        "  logic [7:0] bus [0:1];\n"
        "  assign bus[1] = b;\n"
        "  assign bus[0] = a;\n"
        "  child u(.arr(bus), .y(y));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    res_eq = EQ.check(load_project(root / "project.yaml"), db, None)
    by_m = {m["module"]: m for m in res_eq["modules"]}
    assert by_m["top"]["verdict"] == EQ.EQUIVALENT
    assert "child" in by_m["top"]["black_boxes"]

    # Real bug in top (swap a and b into bus): must be caught as NOT PROVEN!
    top_sv.write_text(
        "module top(input logic [7:0] a, b, output logic [7:0] y);\n"
        "  logic [7:0] bus [0:1];\n"
        "  assign bus[0] = b;\n"
        "  assign bus[1] = a;\n"
        "  child u(.arr(bus), .y(y));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    res_bad = EQ.check(load_project(root / "project.yaml"), db, None)
    by_m2 = {m["module"]: m for m in res_bad["modules"]}
    assert by_m2["top"]["verdict"] == EQ.NOT_PROVEN


def test_equiv_stub_refuses_interface_port_cleanly():
    from socrtl.services import equiv_service as EQ

    class P:
        def __init__(self, name, direction, width, index, type_text=""):
            self.name, self.width, self.index, self.type_text = name, width, index, type_text
            self.direction = type("D", (), {"value": direction})()

    class I:
        def __init__(self, path):
            self.path, self.parameter_values = path, {}

    class E:
        def __init__(self, w, modport=None, unpacked=False, data_type_id=None):
            self.width, self.modport, self.unpacked, self.data_type_id = w, modport, unpacked, data_type_id

    gx = type("GX", (), {"data_types": {}})()
    d = type("Def", (), {"id": "d"})()
    gx.ports = {"d": [P("bus", "interface", None, 0, "my_if.slv")]}
    gx.inst = {"t.u": I("t.u")}
    gx.eps = {"t.u.bus": E(None, modport="slv")}
    text, why = EQ.stub_for("ichild", gx, ["t.u"], d)
    assert text is None and "interface" in why.lower()


# ------------------------------------------------------------------ 7. /api/edit/plan validation_scope
def test_edit_plan_validation_scope_param(design, tmp_path):
    root = design("soc_v1")
    db = tmp_path / "val_scope.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))
    op = {"operation": "add_signal", "module": "soc_top", "name": "wave5_dbg_sig", "width": 1}

    r_auto = c.post("/api/edit/plan", json={"operations": [op], "validation_scope": "auto"})
    assert r_auto.status_code == 200
    j_auto = r_auto.json()
    assert j_auto["status"] == "VALIDATED"
    assert j_auto["validation"]["validation_scope"] == "full"
    assert isinstance(j_auto["validation"]["validation_seconds"], (int, float))

    r_full = c.post("/api/edit/plan", json={"operations": [op], "validation_scope": "full"})
    assert r_full.status_code == 200 and r_full.json()["validation"]["validation_scope"] == "full"

    r_bad = c.post("/api/edit/plan", json={"operations": [op], "validation_scope": "invalid"})
    assert r_bad.status_code == 422
