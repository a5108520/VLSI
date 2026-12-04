from __future__ import annotations

import os
import stat

import pytest

from socrtl.source.source_map import SourceMap, SourceMapError


def obj(items, **kw):
    out = [i for i in items if all(getattr(i, k) == v for k, v in kw.items())]
    assert len(out) == 1
    return out[0]


def test_get_source_returns_exact_text(compile_design):
    _, out = compile_design("first_usecase")
    m = out.model
    sm = SourceMap(m)
    port = obj(m.ports, definition_id=obj(m.definitions, name="gpu_top").id, name="rst_n")
    s = sm.get_source(port.id)
    assert s.text == "rst_n" and not s.stale and s.rel_path == "rtl/gpu_top.sv"
    assert (s.start_line, s.start_col) == (3, 17)
    conn = obj(m.port_connections, id="inst:gpu_top.u_gpc0/conn:rst_n")
    assert sm.get_source(conn.id).text == "rst_n"
    with pytest.raises(SourceMapError):
        sm.get_source("def:sv:work:nope")


def test_direct_source_is_editable(compile_design):
    _, out = compile_design("first_usecase")
    sm = SourceMap(out.model)
    for d in out.model.definitions:
        v = sm.check_editable(d.id)
        assert v.ok and v.reasons == ()


def test_hash_mismatch_blocks_edit_and_marks_stale(compile_design):
    root, out = compile_design("first_usecase")
    sm = SourceMap(out.model)
    gpu = obj(out.model.definitions, name="gpu_top")
    (root / "rtl" / "gpu_top.sv").write_text("// changed after compile\n" +
                                             (root / "rtl" / "gpu_top.sv").read_text())
    assert sm.check_editable(gpu.id).reasons == ("HASH_MISMATCH",)
    assert sm.get_source(gpu.id).stale
    # an object in an untouched file is still fine
    assert sm.check_editable(obj(out.model.definitions, name="gpc_top").id).ok


def test_missing_file_blocks_edit(compile_design):
    root, out = compile_design("first_usecase")
    gpu = obj(out.model.definitions, name="gpu_top")
    (root / "rtl" / "gpu_top.sv").unlink()
    assert SourceMap(out.model).check_editable(gpu.id).reasons == ("FILE_MISSING",)


def test_read_only_file_blocks_edit(compile_design):
    root, out = compile_design("first_usecase")
    f = root / "rtl" / "gpu_top.sv"
    os.chmod(f, stat.S_IREAD)
    try:
        if os.access(f, os.W_OK):  # e.g. running as root: cannot simulate
            pytest.skip("cannot make file read-only in this environment")
        gpu = obj(out.model.definitions, name="gpu_top")
        assert "FILE_NOT_WRITABLE" in SourceMap(out.model).check_editable(gpu.id).reasons
    finally:
        os.chmod(f, stat.S_IWRITE | stat.S_IREAD)


def test_replicated_locations_are_ambiguous(compile_design):
    _, out = compile_design("param_generate")
    m = out.model
    sm = SourceMap(m)
    a0 = obj(m.instances, path="top.u_arr[0]")
    assert sm.check_editable(a0.id).reasons == ("AMBIGUOUS_LOCATION",)
    lane = obj(m.instances, path="top.g_lane[1].u_lane")
    assert "AMBIGUOUS_LOCATION" in sm.check_editable(lane.id).reasons
    # a non-replicated instance in the same file is unambiguous
    assert sm.check_editable(obj(m.instances, path="top.u_main").id).ok
    # the shared definition is not ambiguous: it exists once in the source
    assert sm.check_editable(obj(m.definitions, name="leaf").id).ok


def test_object_without_region_is_not_editable(compile_design):
    _, out = compile_design("first_usecase")
    sm = SourceMap(out.model)
    assert sm.check_editable("inst:no.such").reasons == ("NO_REGION",)
