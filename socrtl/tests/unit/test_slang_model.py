"""Slang frontend -> normalizer -> DesignModel, on the real language corpus."""

from __future__ import annotations

from pathlib import Path

import pytest

from socrtl.model.schema import (
    DefinitionKind,
    DesignModel,
    PortDirection,
    ProcessKind,
    SignalKind,
    SnapshotStatus,
    SourceOrigin,
)
from socrtl.source.source_map import SourceMap


def by(items, **kw):
    out = [i for i in items if all(getattr(i, k) == v for k, v in kw.items())]
    assert len(out) == 1, f"expected exactly one match for {kw}, got {len(out)}"
    return out[0]


def text_of(model: DesignModel, region_id: str) -> str:
    r = by(model.regions, id=region_id)
    f = by(model.files, id=r.file_id)
    return Path(f.path).read_bytes()[r.start_byte : r.end_byte].decode()


# --------------------------------------------------------- first use case
def test_first_usecase_hierarchy_ports_connections(compile_design):
    _, out = compile_design("first_usecase")
    m = out.model
    assert m.compilation.status == SnapshotStatus.OK
    assert m.error_count == 0

    top = by(m.instances, path="gpu_top")
    child = by(m.instances, path="gpu_top.u_gpc0")
    assert top.is_top and top.parent_id is None
    assert child.parent_id == top.id and not child.is_top
    assert child.definition_name == "gpc_top"

    gpu = by(m.definitions, name="gpu_top")
    assert gpu.kind == DefinitionKind.SV_MODULE and gpu.elaborated
    ports = sorted((p for p in m.ports if p.definition_id == gpu.id), key=lambda p: p.index)
    assert [(p.name, p.direction, p.width) for p in ports] == [
        ("clk", PortDirection.INPUT, 1), ("rst_n", PortDirection.INPUT, 1)]

    conns = {c.port_name: c for c in m.port_connections if c.instance_id == child.id}
    assert set(conns) == {"clk", "rst_n"}
    for name, c in conns.items():
        expr = by(m.expressions, id=c.expression_id)
        assert expr.text == name and not c.implicit
        # the recorded region must slice back to exactly the expression text in the file
        assert text_of(m, expr.region_id) == name
        assert c.direction == PortDirection.INPUT and c.port_id is not None


def test_regions_slice_to_declared_names(compile_design):
    _, out = compile_design("first_usecase")
    m = out.model
    gpu = by(m.definitions, name="gpu_top")
    p = by(m.ports, definition_id=gpu.id, name="rst_n")
    assert text_of(m, p.region_id) == "rst_n"
    assert text_of(m, gpu.region_id).startswith("module gpu_top")
    assert text_of(m, gpu.region_id).rstrip().endswith("endmodule")
    r = by(m.regions, id=p.region_id)
    assert r.origin == SourceOrigin.DIRECT_SOURCE
    f = by(m.files, id=r.file_id)
    assert r.source_sha256 == f.sha256 and len(f.sha256) == 64 and f.bytes_match_compiler_text


def test_signals_and_processes(compile_design):
    _, out = compile_design("first_usecase")
    m = out.model
    gpc = by(m.definitions, name="gpc_top")
    count = by(m.signals, definition_id=gpc.id, name="count")
    assert count.kind == SignalKind.VARIABLE and count.width == 4 and count.port_id is None
    clk_sig = by(m.signals, definition_id=gpc.id, name="clk")
    clk_port = by(m.ports, definition_id=gpc.id, name="clk")
    assert clk_sig.port_id == clk_port.id and clk_port.signal_id == clk_sig.id
    procs = [p for p in m.processes if p.definition_id == gpc.id]
    assert [p.kind for p in procs] == [ProcessKind.ALWAYS_FF]


# ------------------------------------------------- parameters, generates
def test_parameters_generates_arrays_implicit(compile_design):
    _, out = compile_design("param_generate")
    m = out.model
    assert m.error_count == 0
    paths = {i.path for i in m.instances}
    assert {"top", "top.u_main", "top.g_lane[0].u_lane", "top.g_lane[1].u_lane",
            "top.u_arr[0]", "top.u_arr[1]", "top.u_wrap", "top.u_wrap.u_imp"} <= paths

    # per-instance parameter values reflect the elaboration, not the defaults
    assert by(m.instances, path="top.u_main").parameter_values == {"N": "2", "W": "8"}
    assert by(m.instances, path="top.g_lane[0].u_lane").parameter_values == {"N": "1", "W": "8"}
    assert by(m.instances, path="top.u_arr[0]").parameter_values == {"N": "2", "W": "4"}

    # generate-scope signal keeps its scope-qualified name
    top_def = by(m.definitions, name="top")
    assert by(m.signals, definition_id=top_def.id, name="g_lane[0].lane_d").width == 8

    # an instance array / generate replicate one source text -> same region
    a0, a1 = by(m.instances, path="top.u_arr[0]"), by(m.instances, path="top.u_arr[1]")
    assert a0.region_id == a1.region_id and a0.name == "u_arr[0]"

    # `.*` connections: implicit, resolved to the same-named signals
    imp = [c for c in m.port_connections if c.instance_id == "inst:top.u_wrap.u_imp"]
    assert {c.port_name for c in imp} == {"clk", "d", "q"}
    assert all(c.implicit for c in imp)
    assert by(m.expressions, id=by(imp, port_name="d").expression_id).text == "d"

    # explicitly empty `.q()` -> no expression
    lane = by(m.port_connections, id="inst:top.g_lane[0].u_lane/conn:q")
    assert lane.expression_id is None

    # definitions never reached from the top are reported but not populated
    unused = by(m.definitions, name="unused_mod")
    assert not unused.elaborated and not [p for p in m.ports if p.definition_id == unused.id]


def test_manifest_parameter_override(design, store):
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("param_generate")
    (root / "project.yaml").write_text(
        (root / "project.yaml").read_text() + 'parameters:\n  DATA_W: "16"\n')
    m = CompilationManager(store).compile_project(load_project(root / "project.yaml")).model
    assert by(m.instances, path="top").parameter_values == {"DATA_W": "16"}
    assert by(m.instances, path="top.u_main").parameter_values["W"] == "16"


# --------------------------------------------- macros, includes, origins
def test_macro_and_include_origins(compile_design):
    _, out = compile_design("macros_includes")
    m = out.model
    assert m.error_count == 0
    top = by(m.definitions, name="top")
    # -D from the manifest took effect
    assert by(m.signals, definition_id=top.id, name="feature_on")
    # signal produced by `MK_SIG(...)` is MACRO_EXPANSION
    from_macro = by(m.signals, definition_id=top.id, name="from_macro")
    r = by(m.regions, id=from_macro.region_id)
    assert r.origin == SourceOrigin.MACRO_EXPANSION and r.macro_name == "MK_SIG"
    # module defined in the included header is INCLUDED_SOURCE
    inc = by(m.definitions, name="inc_mod")
    assert by(m.regions, id=inc.region_id).origin == SourceOrigin.INCLUDED_SOURCE
    hdr = by(m.files, rel_path="inc/defs.svh")
    assert hdr.origin == SourceOrigin.INCLUDED_SOURCE
    # ...and neither is editable
    sm = SourceMap(m)
    assert "ORIGIN_NOT_DIRECT:MACRO_EXPANSION" in sm.check_editable(from_macro.id).reasons
    assert "ORIGIN_NOT_DIRECT:INCLUDED_SOURCE" in sm.check_editable(inc.id).reasons
    # a direct-source object in the same design stays editable
    assert sm.check_editable(by(m.signals, definition_id=top.id, name="feature_on").id).ok


def test_manifest_declared_generated_origin(compile_design):
    _, out = compile_design("origin_generated")
    m = out.model
    leaf = by(m.definitions, name="gen_leaf")
    assert by(m.regions, id=leaf.region_id).origin == SourceOrigin.GENERATED_SOURCE
    sm = SourceMap(m)
    assert sm.check_editable(leaf.id).reasons == ("ORIGIN_NOT_DIRECT:GENERATED_SOURCE",)
    assert sm.check_editable(by(m.definitions, name="top").id).ok


# ---------------------------------------------- interfaces and packages
def test_interface_port_and_package(compile_design):
    _, out = compile_design("interface_package")
    m = out.model
    assert m.error_count == 0
    assert by(m.definitions, name="bus_if").kind == DefinitionKind.SV_INTERFACE
    assert by(m.definitions, name="pk").kind == DefinitionKind.SV_PACKAGE
    assert not any(d.name == "std" for d in m.definitions)
    cons = by(m.definitions, name="consumer")
    b = by(m.ports, definition_id=cons.id, name="b")
    assert b.direction == PortDirection.INTERFACE and b.type_text == "bus_if.sink"
    assert by(m.instances, path="top.bi").definition_name == "bus_if"
    conn = by(m.port_connections, id="inst:top.u_c/conn:b")
    assert by(m.expressions, id=conn.expression_id).text == "bi"


# ------------------------------------------------------------- failures
def test_syntax_error_is_failed_snapshot_with_located_diagnostics(compile_design):
    _, out = compile_design("syntax_error")
    m = out.model
    assert m.compilation.status == SnapshotStatus.FAILED
    assert m.error_count >= 1
    assert not m.definitions and not m.instances  # no partial model
    errs = [d for d in m.diagnostics if d.region_id]
    assert errs and by(m.regions, id=errs[0].region_id).start_line >= 1


def test_unknown_module_fails_elaboration(compile_design):
    _, out = compile_design("unknown_module")
    m = out.model
    assert m.compilation.status == SnapshotStatus.FAILED
    assert any("missing_mod" in d.message for d in m.diagnostics)
    assert not m.instances


def test_missing_top_is_an_error(design, store):
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    root = design("first_usecase")
    (root / "project.yaml").write_text(
        (root / "project.yaml").read_text().replace("top: gpu_top", "top: no_such_top"))
    m = CompilationManager(store).compile_project(load_project(root / "project.yaml")).model
    assert m.compilation.status == SnapshotStatus.FAILED
    assert any("no_such_top" in d.message for d in m.diagnostics)


@pytest.mark.parametrize("name", ["first_usecase", "param_generate", "macros_includes",
                                  "interface_package"])
def test_model_is_referentially_consistent(compile_design, name):
    _, out = compile_design(name)
    m = out.model
    regions, files = {r.id for r in m.regions}, {f.id for f in m.files}
    defs, insts = {d.id for d in m.definitions}, {i.id for i in m.instances}
    assert all(r.file_id in files for r in m.regions)
    for coll in (m.definitions, m.ports, m.parameters, m.signals, m.processes, m.instances,
                 m.expressions, m.port_connections):
        assert all(o.region_id is None or o.region_id in regions for o in coll)
    assert all(p.definition_id in defs for p in m.ports)
    assert all(i.definition_id in defs for i in m.instances)
    assert all(i.parent_id is None or i.parent_id in insts for i in m.instances)
    assert all(c.instance_id in insts for c in m.port_connections)
    assert sum(i.is_top for i in m.instances) == 1
