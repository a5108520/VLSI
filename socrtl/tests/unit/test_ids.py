from socrtl.model.schema import ids


def test_ids_are_deterministic_and_readable():
    d = ids.definition_id("systemverilog", "work", "gpu_top")
    assert d == "def:sv:work:gpu_top" == ids.definition_id("verilog", "work", "gpu_top")
    assert ids.definition_id("vhdl", "work", "x") == "def:vhdl:work:x"
    assert ids.port_id(d, "clk") == "def:sv:work:gpu_top/port:clk"
    assert ids.instance_id("gpu_top.u_gpc0") == "inst:gpu_top.u_gpc0"
    assert ids.connection_id("inst:a.b", "clk") == "inst:a.b/conn:clk"
    assert ids.file_id("rtl/a.sv") == "file:rtl/a.sv"


def test_region_and_edge_ids_depend_on_content_only():
    assert ids.region_id("file:a", 1, 5) == ids.region_id("file:a", 1, 5)
    assert ids.region_id("file:a", 1, 5) != ids.region_id("file:a", 1, 6)
    e = ids.edge_id("PORT_BINDING", "a", 0, "b", 0, 8, "v")
    assert e == ids.edge_id("PORT_BINDING", "a", 0, "b", 0, 8, "v")
    assert e != ids.edge_id("PORT_BINDING", "a", 8, "b", 0, 8, "v")  # different bus slice
    assert e != ids.edge_id("ALIAS", "a", 0, "b", 0, 8, "v")
