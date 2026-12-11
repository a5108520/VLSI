from __future__ import annotations

import pytest

from socrtl.frontends.ghdl import GhdlFrontend

from socrtl.model.schema import SnapshotStatus
from socrtl.services.compilation_service import (
    CompilationManager,
    UnsupportedProjectError,
)
from socrtl.services.project_service import load_project


def test_identical_inputs_reuse_snapshot(design, store):
    root = design("first_usecase")
    mgr = CompilationManager(store)
    a = mgr.compile_project(load_project(root / "project.yaml"))
    b = mgr.compile_project(load_project(root / "project.yaml"))
    assert a.created and not b.created
    assert a.model.snapshot_id == b.model.snapshot_id
    assert len(store.list_snapshots()) == 1


def test_snapshot_id_is_independent_of_workspace_location(design, store):
    """Required for M3: a temp modified workspace copy must map to the same IDs."""
    import shutil

    src = design("first_usecase")
    a = CompilationManager(store).compile_project(load_project(src / "project.yaml")).model
    other = src.parent / "elsewhere"  # same content, different directory
    shutil.copytree(src, other, ignore=shutil.ignore_patterns(".socrtl"))
    b = CompilationManager(store).compile_project(load_project(other / "project.yaml")).model
    assert a.snapshot_id == b.snapshot_id
    assert {i.id for i in a.instances} == {i.id for i in b.instances}
    assert {f.id for f in a.files} == {f.id for f in b.files}


def test_edit_creates_new_snapshot_old_one_unchanged(design, store):
    root = design("first_usecase")
    mgr = CompilationManager(store)
    a = mgr.compile_project(load_project(root / "project.yaml")).model
    before = store.load(a.snapshot_id)

    (root / "rtl" / "gpu_top.sv").write_text(
        (root / "rtl" / "gpu_top.sv").read_text().replace("input logic rst_n",
                                                           "input logic rst_n,\n    input logic scan_mode"))
    b = mgr.compile_project(load_project(root / "project.yaml")).model

    assert b.snapshot_id != a.snapshot_id and b.compilation.status == SnapshotStatus.OK
    assert any(p.name == "scan_mode" for p in b.ports)
    assert not any(p.name == "scan_mode" for p in store.load(a.snapshot_id).ports)
    assert store.load(a.snapshot_id) == before  # untouched
    assert len(store.list_snapshots()) == 2


def test_failed_compile_is_recorded_not_raised(compile_design, store):
    _, out = compile_design("syntax_error")
    assert out.model.compilation.status == SnapshotStatus.FAILED
    assert store.exists(out.model.snapshot_id)


@pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")
def test_vhdl_project_compiles_with_ghdl(design, store):
    out = CompilationManager(store).compile_project(load_project(design("vhdl_project") / "project.yaml"))
    assert out.model.compilation.status == SnapshotStatus.OK
    assert [(d.name, d.kind.value, d.language.value) for d in out.model.definitions] == [("ent", "VHDL_ENTITY", "vhdl")]


def test_vhdl_without_pyghdl_is_unavailable_not_silent(monkeypatch):
    from socrtl.frontends.base import CompileRequest, FrontendUnavailableError, SourceSpec
    from socrtl.frontends.ghdl import adapter

    def boom():
        raise FrontendUnavailableError("the VHDL frontend needs the pyGHDL package")

    monkeypatch.setattr(adapter, "_import", boom)
    req = CompileRequest(root_dir=".", top="ent", sources=(SourceSpec(path="x.vhd", language="vhdl"),))
    with pytest.raises(FrontendUnavailableError, match="pyGHDL"):
        adapter.GhdlFrontend().compile(req)


def test_subprocess_worker_matches_inprocess(design, tmp_path):
    from socrtl.model.persistence import SnapshotStore

    root = design("param_generate")
    proj = load_project(root / "project.yaml")
    with SnapshotStore(tmp_path / "a.db") as s1, SnapshotStore(tmp_path / "b.db") as s2:
        a = CompilationManager(s1, isolation="inprocess").compile_project(proj).model
        b = CompilationManager(s2, isolation="subprocess").compile_project(proj).model
    assert a.snapshot_id == b.snapshot_id
    strip = lambda m: m.model_copy(update={"compilation": m.compilation.model_copy(update={"created_at": ""})})  # noqa: E731
    assert strip(a) == strip(b)


@pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")
def test_subprocess_worker_compiles_vhdl(design, store):
    out = CompilationManager(store, isolation="subprocess").compile_project(
        load_project(design("vhdl_project") / "project.yaml"))
    assert out.model.compilation.status == SnapshotStatus.OK


@pytest.mark.parametrize("ts, errors", [(None, 0), ("10ns/1ps", 0), ("none", 1)])
def test_files_without_timescale_get_the_default_one(tmp_path, store, ts, errors):
    """Some files set `timescale and others do not (generated packages): slang's MissingTimeScale, which VCS avoids with
    -timescale=. A default time scale (1ns/1ps, or compiler.slang.timescale) is given; "none" keeps the check."""
    (tmp_path / "a.sv").write_text("`timescale 1ns/1ps\nmodule a; b u_b(); endmodule\n", encoding="utf-8")
    (tmp_path / "b.sv").write_text("`resetall\nmodule b; endmodule\n", encoding="utf-8")
    comp = f"compiler: {{slang: {{timescale: '{ts}'}}}}\n" if ts else ""
    (tmp_path / "project.yaml").write_text(
        "schema_version: '1.0'\nproject: {name: t, top: a}\n" + comp +
        "sources:\n  - {language: systemverilog, files: [a.sv, b.sv]}\n", encoding="utf-8")
    out = CompilationManager(store).compile_project(load_project(tmp_path / "project.yaml"))
    codes = [d.code for d in out.model.diagnostics if d.severity.value == "error"]
    assert len([c for c in codes if "MissingTimeScale" in c]) == errors, codes
    if not errors:
        assert out.model.compilation.status == SnapshotStatus.OK
