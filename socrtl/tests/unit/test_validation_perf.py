"""Performance and parity tests for validation, workspace staging, diffing, and search."""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import (
    CheckFinding,
    Compilation,
    ConnectivityEdge,
    Definition,
    DesignModel,
    EdgeKind,
    Endpoint,
    EndpointKind,
    Expression,
    Instance,
    InstanceSyntax,
    Language,
    MappingKind,
    Parameter,
    Port,
    PortConnection,
    PortDirection,
    Process,
    ProcessKind,
    Project,
    Severity,
    Signal,
    SignalKind,
    SnapshotStatus,
    SourceFile,
    SourceOrigin,
    SourceRegion,
)
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.search_service import run_search, template_impact
from socrtl.services.transformation_service import AddPort, TransformationEngine
from socrtl.services.validation_service import diff_snapshots, validate_plan
from socrtl.services.validation_service.workspace import create_workspace


def _tree_hash(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".socrtl" not in p.parts
    }


# -------------------------------------------------------------------- 1. persist=False parity & zero DB I/O
def test_compile_project_persist_false_matches_persisted_on_soc_v1(design, store):
    root = design("soc_v1")
    proj = load_project(root / "project.yaml")

    persisted = CompilationManager(store).compile_project(proj)
    in_mem = CompilationManager(None).compile_project(proj, persist=False)

    assert in_mem.created is True
    assert not any(stage == "save the snapshot" for stage, _ in in_mem.timings)
    assert any(stage == "save the snapshot" for stage, _ in persisted.timings)

    m_p, m_i = persisted.model, in_mem.model
    assert m_i.snapshot_id == m_p.snapshot_id
    assert m_i.compilation.status == m_p.compilation.status == SnapshotStatus.OK
    assert m_i.files == m_p.files
    assert m_i.definitions == m_p.definitions
    assert m_i.instances == m_p.instances
    assert m_i.endpoints == m_p.endpoints
    assert m_i.edges == m_p.edges
    assert m_i.resolved_edges == m_p.resolved_edges
    assert m_i.port_connections == m_p.port_connections
    assert m_i.expressions == m_p.expressions
    assert m_i.interface_groups == m_p.interface_groups
    assert m_i.check_findings == m_p.check_findings
    assert m_i.diagnostics == m_p.diagnostics


def test_validate_plan_in_memory_parity_and_no_scratch_db(compile_design, tmp_path, monkeypatch):
    root, out = compile_design("soc_v1")
    base = out.model
    proj = load_project(root / "project.yaml")

    plan = TransformationEngine(base, root).plan(
        [AddPort(module="soc_top", name="perf_obs_en", direction="input", type="logic")]
    )
    assert plan.status == "PLANNED"

    # Reference validation with an explicit SnapshotStore
    ref_db = tmp_path / "ref.db"
    with SnapshotStore(ref_db) as ref_store:
        res_persisted = validate_plan(plan, base, proj, store=ref_store)
        assert res_persisted.passed, [(s.name, s.detail) for s in res_persisted.stages]

    # Default validation (store=None): must NOT instantiate SnapshotStore or create any .db file
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    orig_init = SnapshotStore.__init__

    def forbid_store_init(self, *args, **kwargs):
        raise AssertionError("validate_plan(store=None) should not create a SnapshotStore")

    monkeypatch.setattr(SnapshotStore, "__init__", forbid_store_init)
    try:
        res_mem = validate_plan(plan, base, proj, work_parent=work_dir)
    finally:
        monkeypatch.setattr(SnapshotStore, "__init__", orig_init)

    assert res_mem.passed, [(s.name, s.detail) for s in res_mem.stages]
    assert res_mem.result_snapshot == res_persisted.result_snapshot
    assert [(s.name, s.status, s.detail) for s in res_mem.stages] == [
        (s.name, s.status, s.detail) for s in res_persisted.stages
    ]
    assert res_mem.delta == res_persisted.delta
    assert res_mem.semantic_failures == res_persisted.semantic_failures
    assert res_mem.unexpected_changes == res_persisted.unexpected_changes
    assert res_mem.new_errors == res_persisted.new_errors
    assert res_mem.accepted_findings == res_persisted.accepted_findings
    assert not list(work_dir.rglob("*.db"))


# -------------------------------------------------------------------- 2. fast workspace staging & symlinks
def test_workspace_staging_links_clean_dirs_and_handles_incdir_dot(tmp_path, store):
    proj_dir = tmp_path / "bigproj"
    (proj_dir / "inc_clean").mkdir(parents=True)
    (proj_dir / "rtl" / "ip_clean").mkdir(parents=True)
    (proj_dir / "rtl" / "top").mkdir(parents=True)
    (proj_dir / "logs").mkdir(parents=True)
    (proj_dir / ".git").mkdir(parents=True)

    # Populate clean include dir and clean IP dir with many untouched files
    (proj_dir / "inc_clean" / "defs.svh").write_text("localparam int BUS_W = 8;\n", encoding="utf-8")
    for i in range(60):
        (proj_dir / "inc_clean" / f"unused_{i}.svh").write_text(f"// header {i}\n", encoding="utf-8")
    (proj_dir / "rtl" / "ip_clean" / "leaf.sv").write_text(
        "module leaf (input logic [7:0] d, output logic [7:0] q);\n    assign q = d;\nendmodule\n",
        encoding="utf-8",
    )
    for i in range(60):
        (proj_dir / "rtl" / "ip_clean" / f"spare_{i}.sv").write_text(f"// spare {i}\n", encoding="utf-8")

    # Ignored junk dirs at src_root (must NOT be walked/copied even with include_dirs: [.])
    (proj_dir / "logs" / "sim.log").write_text("big log\n", encoding="utf-8")
    (proj_dir / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    (proj_dir / "rtl" / "top" / "local.svh").write_text("localparam int LOC_W = 8;\n", encoding="utf-8")
    (proj_dir / "rtl" / "top" / "top.sv").write_text(
        '`include "defs.svh"\n'
        '`include "local.svh"\n'
        "module top (input logic [BUS_W-1:0] a, output logic [LOC_W-1:0] y);\n"
        "    leaf u_leaf(.d(a), .q(y));\n"
        "endmodule\n",
        encoding="utf-8",
    )
    (proj_dir / "project.yaml").write_text(
        'schema_version: "1.0"\n'
        "project: {name: bigproj, top: top}\n"
        "include_dirs: ['.', inc_clean, rtl/top]\n"
        "sources:\n"
        "  - language: systemverilog\n"
        "    files: [rtl/ip_clean/leaf.sv, rtl/top/top.sv]\n",
        encoding="utf-8",
    )

    proj = load_project(proj_dir / "project.yaml")
    base = CompilationManager(store).compile_project(proj).model
    assert base.compilation.status == SnapshotStatus.OK

    before_hashes = _tree_hash(proj_dir)
    plan = TransformationEngine(base, proj_dir).plan(
        [AddPort(module="top", name="spare_in", direction="input", type="logic")]
    )
    assert plan.status == "PLANNED"

    # Stage workspace directly and inspect layout before cleanup
    new_bytes = {
        "rtl/top/top.sv": (proj_dir / "rtl" / "top" / "top.sv")
        .read_text(encoding="utf-8")
        .replace("output logic [LOC_W-1:0] y", "output logic [LOC_W-1:0] y, input logic spare_in")
        .encode("utf-8")
    }
    work_parent = tmp_path / "ws_parent"
    work_parent.mkdir()
    ws = create_workspace(proj, base, new_bytes, parent=work_parent)
    try:
        # Ignored root dirs skipped even though include_dirs contains '.'
        assert not (ws.root / "logs").exists()
        assert not (ws.root / ".git").exists()
        # Clean subdirs linked via symlink or Windows junction
        assert (ws.root / "inc_clean" / "defs.svh").is_file()
        assert (ws.root / "rtl" / "ip_clean" / "leaf.sv").is_file()
        assert ws._dir_links, "expected clean subdirectories to be directory-linked"
        # Edited file is a real file distinct from original
        assert (ws.root / "rtl" / "top" / "top.sv").read_bytes() == new_bytes["rtl/top/top.sv"]
        assert not os.path.samefile(proj_dir / "rtl" / "top" / "top.sv", ws.root / "rtl" / "top" / "top.sv")
        # Workspace project keeps exact root-relative paths
        assert ws.project.rel(ws.project.sources[0].path) == "rtl/ip_clean/leaf.sv"
        assert ws.project.rel(ws.project.include_dirs[1]) == "inc_clean"
    finally:
        ws.cleanup()

    # Original tree must be 100% intact after cleanup (junctions/symlinks never delete targets)
    assert _tree_hash(proj_dir) == before_hashes
    assert list(work_parent.iterdir()) == []

    # End-to-end validation with real Slang through linked directories
    res = validate_plan(plan, base, proj, work_parent=work_parent)
    assert res.passed, [(s.name, s.detail) for s in res.stages]
    assert res.delta["files_changed"] == ["rtl/top/top.sv"]
    assert res.delta["ports"]["added"] == 1
    assert _tree_hash(proj_dir) == before_hashes

    # Applying the edit to the real tree must produce the EXACT same snapshot_id
    from socrtl.services.validation_service import apply_change_set

    plan.validation = res
    plan.status = "VALIDATED"
    apply_change_set(plan, proj_dir)
    real_after = CompilationManager(None).compile_project(load_project(proj_dir / "project.yaml"), persist=False).model
    assert real_after.snapshot_id == res.result_snapshot


def test_workspace_edited_sibling_header_when_hardlink_fails(tmp_path, store, monkeypatch):
    """When os.link fails (e.g. cross-filesystem NFS->/tmp), an unedited source sharing a
    directory with an edited header must still resolve relative `include to the edited header."""
    proj_dir = tmp_path / "sibproj"
    (proj_dir / "rtl").mkdir(parents=True)
    (proj_dir / "rtl" / "cfg.svh").write_text("localparam int W = 4;\n", encoding="utf-8")
    (proj_dir / "rtl" / "top.sv").write_text(
        '`include "cfg.svh"\nmodule top (input logic [W-1:0] a, output logic [W-1:0] y);\n    assign y = a;\nendmodule\n',
        encoding="utf-8",
    )
    (proj_dir / "project.yaml").write_text(
        'schema_version: "1.0"\n'
        "project: {name: sibproj, top: top}\n"
        "sources:\n"
        "  - language: systemverilog\n"
        "    files: [rtl/top.sv]\n",
        encoding="utf-8",
    )
    proj = load_project(proj_dir / "project.yaml")
    base = CompilationManager(store).compile_project(proj).model
    assert base.compilation.status == SnapshotStatus.OK

    def fail_link(src, dst):
        raise OSError("EXDEV simulated")

    monkeypatch.setattr(os, "link", fail_link)
    ws = create_workspace(proj, base, {"rtl/cfg.svh": b"localparam int W = 8;\n"}, parent=tmp_path)
    try:
        out = CompilationManager(None).compile_project(ws.project, persist=False, source_root=ws.source_root)
        assert out.model.compilation.status == SnapshotStatus.OK
        a_ep = next(e for e in out.model.endpoints if e.path == "top.a")
        assert a_ep.width == 8
    finally:
        ws.cleanup()
    # Original untouched
    assert "W = 4" in (proj_dir / "rtl" / "cfg.svh").read_text(encoding="utf-8")


# -------------------------------------------------------------------- 3. diff_snapshots big-design benchmark
def _synthetic_big_model(
    n_insts: int = 5000,
    eps_per_inst: int = 4,
    *,
    mutate: bool = False,
) -> DesignModel:
    """Build a realistic synthetic DesignModel (n_insts instances, n_insts*eps_per_inst endpoints/edges)."""
    sf_a = SourceFile(
        id="file:rtl/top.sv", path="/proj/rtl/top.sv", rel_path="rtl/top.sv",
        language=Language.SYSTEMVERILOG, sha256="b" * 64 if mutate else "a" * 64,
        size_bytes=1024, origin=SourceOrigin.DIRECT_SOURCE, writable=True,
        bytes_match_compiler_text=True,
    )
    def_top = Definition(
        id="def:systemverilog:work:top", name="top", kind="SV_MODULE",
        language=Language.SYSTEMVERILOG, elaborated=True, representative_instance="top",
    )
    def_leaf = Definition(
        id="def:systemverilog:work:leaf", name="leaf", kind="SV_MODULE",
        language=Language.SYSTEMVERILOG, elaborated=True, representative_instance="top.u0",
    )
    ports = [
        Port(id=f"port:leaf:p{k}", definition_id=def_leaf.id, name=f"p{k}",
             direction=PortDirection.INPUT if k < 2 else PortDirection.OUTPUT,
             type_text="logic [7:0]", width=16 if (mutate and k == 0) else 8, index=k)
        for k in range(eps_per_inst)
    ]
    if mutate:
        ports.append(Port(
            id="port:leaf:p_extra", definition_id=def_leaf.id, name="p_extra",
            direction=PortDirection.INPUT, type_text="logic", width=1, index=eps_per_inst,
        ))
    signals = [
        Signal(id=f"sig:leaf:s{k}", definition_id=def_leaf.id, name=f"s{k}",
               kind=SignalKind.NET, type_text="logic", width=1)
        for k in range(4)
    ]
    params = [
        Parameter(id="param:leaf:W", definition_id=def_leaf.id, name="W",
                  type_text="int", value="16" if mutate else "8", is_local=False, is_port=True)
    ]

    insts: list[Instance] = [
        Instance(id="inst:top", path="top", name="top", parent_id=None,
                 definition_id=def_top.id, definition_name="top", is_top=True)
    ]
    endpoints: list[Endpoint] = []
    edges: list[ConnectivityEdge] = []
    conns: list[PortConnection] = []
    exprs: list[Expression] = []

    top_ep = Endpoint(
        id="ep:top.clk", instance_id="inst:top", kind=EndpointKind.PORT,
        name="clk", path="top.clk", direction=PortDirection.INPUT, width=1,
    )
    endpoints.append(top_ep)

    count = n_insts + (1 if mutate else 0)
    for idx in range(count):
        iid = f"inst:top.u{idx}"
        ipath = f"top.u{idx}"
        pvals = {"ID": str(idx)}
        if mutate and idx == 10:
            pvals["ID"] = "999999"
        insts.append(Instance(
            id=iid, path=ipath, name=f"u{idx}", parent_id="inst:top",
            definition_id=def_leaf.id, definition_name="leaf", parameter_values=pvals,
        ))
        for k in range(eps_per_inst):
            ep_id = f"ep:{ipath}.p{k}"
            w = 16 if (mutate and idx == 5 and k == 0) else 8
            endpoints.append(Endpoint(
                id=ep_id, instance_id=iid, kind=EndpointKind.PORT,
                name=f"p{k}", path=f"{ipath}.p{k}",
                direction=PortDirection.INPUT if k < 2 else PortDirection.OUTPUT, width=w,
            ))
            edges.append(ConnectivityEdge(
                id=f"edge:{idx}:{k}", kind=EdgeKind.PORT_BINDING,
                source_id="ep:top.clk", source_lsb=0, target_id=ep_id, target_lsb=0,
                width=1, mapping=MappingKind.DIRECT,
            ))
            if k < 3:
                cid = f"{iid}/conn:p{k}"
                eid = f"expr:{cid}"
                txt = "clk_mut" if (mutate and idx == 7 and k == 0) else "clk"
                conns.append(PortConnection(
                    id=cid, instance_id=iid, port_name=f"p{k}",
                    port_id=f"port:leaf:p{k}",
                    direction=PortDirection.INPUT if k < 2 else PortDirection.OUTPUT,
                    port_endpoint_id=ep_id, expression_id=eid, implicit=False,
                ))
                exprs.append(Expression(
                    id=eid, kind="ENDPOINT_REFERENCE", text=txt,
                    owner_id=cid, role="connection",
                ))
        # Extra non-connection expressions (simulates assignment / sub-expression trees)
        for j in range(6):
            exprs.append(Expression(
                id=f"expr:assign:{idx}:{j}", kind="BINARY_OP", text=f"a_{j} & b_{j}",
                owner_id=f"assign:{idx}", role="source" if j == 0 else None,
            ))

    findings = [
        CheckFinding(
            id=f"f:{i}", check_id="CONN001", severity=Severity.ERROR, category="connectivity",
            instance_id=f"inst:top.u{i}", instance_path=f"top.u{i}",
            endpoint_id=f"ep:top.u{i}.p0", endpoint_path=f"top.u{i}.p0",
            title="unconnected", message="unconnected", fingerprint=f"fp:{i}",
        )
        for i in range(2000)
    ]
    if mutate:
        findings.append(CheckFinding(
            id="f:new", check_id="CONN001", severity=Severity.ERROR, category="connectivity",
            instance_id="inst:top.u0", instance_path="top.u0",
            endpoint_id="ep:top.u0.p0", endpoint_path="top.u0.p0",
            title="new", message="new", fingerprint="fp:new",
        ))

    return DesignModel(
        project=Project(name="big", top="top", root_dir="/proj", manifest_sha256="0" * 64, config={}),
        compilation=Compilation(
            snapshot_id="snap-mut" if mutate else "snap-base",
            status=SnapshotStatus.OK, tool_version="test", frontends={"slang": "test"},
            input_hash="1" * 64 if mutate else "0" * 64, created_at="2026-01-01T00:00:00+00:00",
        ),
        files=(sf_a,),
        definitions=(def_top, def_leaf),
        ports=tuple(ports),
        parameters=tuple(params),
        signals=tuple(signals),
        instances=tuple(insts),
        endpoints=tuple(endpoints),
        edges=tuple(edges),
        port_connections=tuple(conns),
        expressions=tuple(exprs),
        check_findings=tuple(findings),
    )


def test_diff_snapshots_big_design_accuracy_and_speed():
    a = _synthetic_big_model(n_insts=5000, eps_per_inst=4, mutate=False)
    b = _synthetic_big_model(n_insts=5000, eps_per_inst=4, mutate=True)

    t0 = time.perf_counter()
    d = diff_snapshots(a, b)
    elapsed = time.perf_counter() - t0

    assert d.instances_added == {"top.u5000"}
    assert not d.instances_removed
    assert d.endpoints_added == {f"top.u5000.p{k}" for k in range(4)}
    assert not d.endpoints_removed
    assert list(d.endpoints_changed) == ["top.u5.p0"]
    assert d.endpoints_changed["top.u5.p0"] == (("PORT", "input", 8), ("PORT", "input", 16))
    assert len(d.edges_added) == 4 and not d.edges_removed
    assert d.connections_changed["top.u7.p0"] == ((True, "clk"), (True, "clk_mut"))
    assert d.ports_added == {("leaf", "p_extra")}
    assert ("leaf", "p0") in d.ports_changed
    assert d.parameters_changed == {("leaf", "W"): ("8", "16")}
    assert d.instance_parameters_changed == {("top.u10", "ID"): ("10", "999999")}
    assert d.files_changed == {"rtl/top.sv"}
    assert set(d.findings_added) == {"fp:new"}
    assert not d.findings_removed
    assert elapsed < 1.0, f"diff_snapshots on 5k insts / 20k endpoints took {elapsed:.3f}s (expected < 1.0s)"


# -------------------------------------------------------------------- 4. search_service perf regressions
def test_search_drivers_large_single_file_is_subquadratic():
    """2,000 processes and 4,000 procedural assignments in one file must run in O(A log P), not O(P * A)."""
    n_procs = 2000
    sf = SourceFile(
        id="file:rtl/big.sv", path="/nonexistent/big.sv", rel_path="rtl/big.sv",
        language=Language.SYSTEMVERILOG, sha256="a" * 64, size_bytes=n_procs * 100,
        origin=SourceOrigin.DIRECT_SOURCE, writable=True, bytes_match_compiler_text=True,
    )
    defn = Definition(
        id="def:sv:work:big", name="big", kind="SV_MODULE",
        language=Language.SYSTEMVERILOG, elaborated=True, representative_instance="big",
    )
    inst = Instance(
        id="inst:big", path="big", name="big", parent_id=None,
        definition_id=defn.id, definition_name="big", is_top=True,
    )
    regions: list[SourceRegion] = []
    procs: list[Process] = []
    endpoints: list[Endpoint] = [
        Endpoint(id="ep:big.src", instance_id=inst.id, kind=EndpointKind.NET, name="src", path="big.src", width=1)
    ]
    edges: list[ConnectivityEdge] = []
    for i in range(n_procs):
        base_byte = i * 100
        prid = f"reg:p:{i}"
        regions.append(SourceRegion(
            id=prid, file_id=sf.id, start_byte=base_byte, end_byte=base_byte + 80,
            start_line=i * 3 + 1, start_col=1, end_line=i * 3 + 3, end_col=1,
            origin=SourceOrigin.DIRECT_SOURCE, source_sha256=sf.sha256,
        ))
        procs.append(Process(
            id=f"proc:{i}", definition_id=defn.id,
            kind=ProcessKind.ALWAYS_FF if i % 2 == 0 else ProcessKind.ALWAYS_COMB,
            index=i, region_id=prid,
        ))
        for j in range(2):
            idx = i * 2 + j
            arid = f"reg:a:{idx}"
            regions.append(SourceRegion(
                id=arid, file_id=sf.id, start_byte=base_byte + 10 + j * 20, end_byte=base_byte + 25 + j * 20,
                start_line=i * 3 + 2, start_col=5, end_line=i * 3 + 2, end_col=20,
                origin=SourceOrigin.DIRECT_SOURCE, source_sha256=sf.sha256,
            ))
            ep_id = f"ep:big.q{idx}"
            endpoints.append(Endpoint(
                id=ep_id, instance_id=inst.id, kind=EndpointKind.VARIABLE,
                name=f"q{idx}", path=f"big.q{idx}", width=1,
            ))
            edges.append(ConnectivityEdge(
                id=f"e:{idx}", kind=EdgeKind.PROCEDURAL_ASSIGNMENT,
                source_id="ep:big.src", source_lsb=0, target_id=ep_id, target_lsb=0,
                width=1, mapping=MappingKind.DIRECT, region_id=arid,
            ))

    model = DesignModel(
        project=Project(name="drv", top="big", root_dir="/nonexistent", manifest_sha256="0" * 64, config={}),
        compilation=Compilation(
            snapshot_id="snap-drv-perf-test", status=SnapshotStatus.OK, tool_version="test",
            frontends={"slang": "test"}, input_hash="0" * 64, created_at="2026-01-01T00:00:00+00:00",
        ),
        files=(sf,), regions=tuple(regions), definitions=(defn,), processes=tuple(procs),
        instances=(inst,), endpoints=tuple(endpoints), edges=tuple(edges),
    )

    t0 = time.perf_counter()
    res = run_search(model, "kind:signal driver:ff", limit=50)
    elapsed = time.perf_counter() - t0
    assert res["total"] == n_procs  # half of 4000 assignments are in ALWAYS_FF
    assert elapsed < 0.5, f"driver:ff search over 2k procs / 4k assigns took {elapsed:.3f}s"


def test_template_impact_does_not_read_unrelated_source_files(tmp_path, monkeypatch):
    """template_impact must index statement keys from regions/files metadata without reading every file on disk."""
    n_files = 200
    files: list[SourceFile] = []
    regions: list[SourceRegion] = []
    insts: list[Instance] = [
        Instance(id="inst:top", path="top", name="top", parent_id=None,
                 definition_id="def:top", definition_name="top", is_top=True)
    ]
    isyn: list[InstanceSyntax] = []
    endpoints: list[Endpoint] = []
    for i in range(n_files):
        fp = tmp_path / f"f{i}.sv"
        fp.write_text(f"leaf u{i} (.a(w));\n", encoding="utf-8")
        fid = f"file:f{i}.sv"
        rid = f"reg:{i}"
        files.append(SourceFile(
            id=fid, path=fp.as_posix(), rel_path=f"f{i}.sv",
            language=Language.SYSTEMVERILOG, sha256="a" * 64, size_bytes=20,
            origin=SourceOrigin.DIRECT_SOURCE, writable=True, bytes_match_compiler_text=True,
        ))
        regions.append(SourceRegion(
            id=rid, file_id=fid, start_byte=0, end_byte=16,
            start_line=1, start_col=1, end_line=1, end_col=17,
            origin=SourceOrigin.DIRECT_SOURCE, source_sha256="a" * 64,
        ))
        iid = f"inst:top.u{i}"
        insts.append(Instance(
            id=iid, path=f"top.u{i}", name=f"u{i}", parent_id="inst:top",
            definition_id="def:leaf", definition_name="leaf",
        ))
        isyn.append(InstanceSyntax(id=iid, instance_id=iid, statement_region_id=rid))
        endpoints.append(Endpoint(
            id=f"ep:top.u{i}.a", instance_id=iid, kind=EndpointKind.PORT,
            name="a", path=f"top.u{i}.a", direction=PortDirection.INPUT, width=1,
        ))

    model = DesignModel(
        project=Project(name="tpl", top="top", root_dir=tmp_path.as_posix(), manifest_sha256="0" * 64, config={}),
        compilation=Compilation(
            snapshot_id="snap-tpl-impact-perf", status=SnapshotStatus.OK, tool_version="test",
            frontends={"slang": "test"}, input_hash="0" * 64, created_at="2026-01-01T00:00:00+00:00",
        ),
        files=tuple(files), regions=tuple(regions),
        definitions=(
            Definition(id="def:top", name="top", kind="SV_MODULE", language=Language.SYSTEMVERILOG, elaborated=True),
            Definition(id="def:leaf", name="leaf", kind="SV_MODULE", language=Language.SYSTEMVERILOG, elaborated=True),
        ),
        instances=tuple(insts), instance_syntax=tuple(isyn), endpoints=tuple(endpoints),
    )

    reads: list[str] = []
    orig_read_text = Path.read_text

    def tracked_read_text(self, *args, **kwargs):
        reads.append(self.name)
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", tracked_read_text)
    imp = template_impact(model, ["top.u0.a"])
    assert imp["selected"] == 1
    assert len(imp["templates"]) == 1
    assert imp["templates"][0]["file"] == "f0.sv"
    assert reads == ["f0.sv"], f"expected only f0.sv to be read from disk, got {len(reads)} file reads"
