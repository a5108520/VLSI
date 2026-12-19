"""clone_instance / create_module: new structure in the current design, validated by a recompile."""

from __future__ import annotations

from .test_move_out import exists, make, reasons, run

AC = "soc_top.u_cluster.u_accel"


def plan(c, op):
    return c.post("/api/edit/plan", json={"operations": [op]}).json()


def test_clone_instance_copies_module_and_parameters_and_leaves_outputs_open(design, tmp_path):
    root, c = make(design, tmp_path)
    p, _, _ = run(c, [{"operation": "clone_instance", "instance": f"{AC}.u_gpu", "instance_name": "u_gpu2", "inherit_inputs": True}])
    assert exists(c, f"{AC}.u_gpu2") and exists(c, f"{AC}.u_gpu")
    acc = (root / "rtl/accel_top.sv").read_text()
    assert ".ADDR_W(40), .DATA_W(128), .GPC_NUM(4)) u_gpu2" in acc, acc          # every parameter of the original is copied
    rep = p["report"]["instances_cloned"][0]
    assert rep["of"] == f"{AC}.u_gpu" and rep["open_ports"] and rep["connections"]      # inputs inherited, outputs open


def test_clone_instance_overrides_and_refusals(design, tmp_path):
    _, c = make(design, tmp_path)
    p = plan(c, {"operation": "clone_instance", "instance": f"{AC}.u_gpu", "instance_name": "u_gpu3", "parameters": {"NOPE": 1}})
    assert p["status"] == "REJECTED" and "unknown parameter" in reasons(p)
    p = plan(c, {"operation": "clone_instance", "instance": f"{AC}.u_gpu", "instance_name": "u_gpu"})
    assert p["status"] == "REJECTED"                                                     # the name is taken
    p = plan(c, {"operation": "clone_instance", "instance": f"{AC}.u_gpu.g_gpc[0].u_gpc", "instance_name": "u_x"})
    assert p["status"] == "REJECTED" and "generate" in reasons(p)
    p = plan(c, {"operation": "clone_instance", "instance": f"{AC}.u_gpu", "instance_name": "u_y", "parent": "soc_top", "inherit_inputs": True})
    assert p["status"] == "REJECTED" and "the original sits in" in reasons(p)


def test_create_module_writes_the_file_and_lists_it(design, tmp_path):
    root, c = make(design, tmp_path)
    op = {"operation": "create_module", "module": "new_blk", "ports": [{"name": "clk", "direction": "input"}, {"name": "d", "direction": "output", "width": 8}]}
    run(c, [op])
    text = (root / "rtl/new_blk.sv").read_text()
    assert "module new_blk (" in text and "output logic [7:0] d" in text
    assert "new_blk.sv" in (root / "project.yaml").read_text()
    p = plan(c, {"operation": "create_module", "module": "gpu_top"})
    assert p["status"] == "REJECTED" and "already exists" in reasons(p)


def test_create_module_can_place_an_instance_with_open_ports(design, tmp_path):
    root, c = make(design, tmp_path)
    op = {"operation": "create_module", "module": "new_blk", "ports": [{"name": "clk", "direction": "input"}, {"name": "d", "direction": "output", "width": 8}],
          "parent": AC, "instance_name": "u_new"}
    run(c, [op])
    assert exists(c, f"{AC}.u_new")
    assert "new_blk u_new" in (root / "rtl/accel_top.sv").read_text()
    p = plan(c, {"operation": "create_module", "module": "other_blk", "parent": AC})
    assert p["status"] == "REJECTED" and "BOTH" in reasons(p)
