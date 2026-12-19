"""EXPORT-2…9: selection, closure, filelist planning/serialisation, export planning, materialisation, validation."""

from __future__ import annotations

import os
import warnings
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.export_service import (
    ClosureMode,
    ExportMode,
    ExportRequest,
    FilelistRequest,
    Materialization,
    PathStyle,
    SERIALIZERS,
    explain_closure_source,
    plan_export,
    plan_filelist,
    resolve_closure,
    run_export,
    select_changed,
    select_instances,
)
from socrtl.services.build_service import build_graph
from socrtl.services.project_service import load_project

from .test_build_graph import NESTED, tree

warnings.filterwarnings("ignore", category=DeprecationWarning)

EXTRA = {"rtl/unrelated.sv": "module unrelated (input logic a);\nendmodule\n"}


def setup(root: Path, files=None):
    if not root.exists():
        tree(root, {**NESTED, **(files or {})})
    old = dict(os.environ)
    os.environ["SOC_ROOT"] = str(root.resolve())
    try:
        proj = load_project(root / "project.yaml")
        st = SnapshotStore(":memory:")
        m = CompilationManager(st).compile_project(proj).model
        assert m.compilation.status.value == "ok"
        return proj, m, build_graph(proj, m, dict(os.environ))
    finally:
        os.environ.clear()
        os.environ.update(old)


@pytest.fixture
def soc(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    proj, m, g = setup(root)
    return root, proj, m, g


def names(g, closure):
    by = {s.source_id: s for s in g.sources}
    return [Path(by[c.source_id].path.resolved).name for c in closure.sources]


def test_closure_of_gpu_excludes_siblings(soc):
    _, _, m, g = soc
    sel = select_instances(m, "gpu", paths=["soc_top.u_gpu"])
    c = resolve_closure(m, g, sel, ClosureMode.COMPILATION)
    n = names(g, c)
    assert "gpu_top.sv" in n and "gpc_top.sv" in n and "gpu_pkg.sv" in n
    assert "dma_top.sv" not in n and "soc_top.sv" not in n
    assert [h for h in c.headers]
    assert c.unresolved == []


def test_explain_chain(soc):
    _, _, m, g = soc
    sel = select_instances(m, "gpu", paths=["soc_top.u_gpu"])
    c = resolve_closure(m, g, sel, ClosureMode.COMPILATION)
    pkg = next(s for s in g.sources if s.path.resolved.endswith("gpu_pkg.sv"))
    chain = explain_closure_source(c, pkg.source_id)
    assert chain and any("gpu_pkg" in x for x in chain)


def test_filelist_single_root_f_and_yaml(soc):
    root, _, m, g = soc
    sel = select_instances(m, "gpu", paths=["soc_top.u_gpu"])
    plan, _ = plan_filelist(m, g, sel, FilelistRequest(snapshot_id=m.snapshot_id, selection_id=sel.selection_id))
    assert plan.effective_top == "gpu_top"
    assert not plan.blockers
    paths = lambda u: u.path
    text = SERIALIZERS["F_FILELIST"](plan, paths, lambda d: d)
    assert "gpu_pkg.sv" in text and "dma_top" not in text
    assert text.index("gpu_pkg.sv") < text.index("gpu_top.sv")  # package before its user


def test_two_roots_need_wrapper_and_boundary_review(soc):
    _, _, m, g = soc
    sel = select_instances(m, "both", paths=["soc_top.u_gpu", "soc_top.u_dma"])
    plan, _ = plan_filelist(m, g, sel, FilelistRequest(snapshot_id=m.snapshot_id, selection_id=sel.selection_id,
                                                     top_strategy="GENERATED_WRAPPER"))
    assert plan.generated_wrapper is not None
    assert plan.blockers  # boundary not reviewed
    plan2, _ = plan_filelist(m, g, sel, FilelistRequest(snapshot_id=m.snapshot_id, selection_id=sel.selection_id,
                                                      top_strategy="GENERATED_WRAPPER", boundary_reviewed=True))
    assert not plan2.blockers


def test_full_export_copy_validates(soc, tmp_path):
    root, _, m, g = soc
    out = tmp_path / "out_full"
    plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, output_directory=str(out)))
    assert plan.status == "COMPLETE", (plan.blockers, v and v.diagnostics)
    assert v.passed and plan.standalone
    assert (out / "project.yaml").is_file() and (out / "export.lock.json").is_file() and (out / "export.yaml").is_file()
    assert not list(tmp_path.glob(".out.tmp.*"))
    # the export compiles on its own
    p2 = load_project(out / "project.yaml")
    with SnapshotStore(":memory:") as st:
        assert CompilationManager(st).compile_project(p2).model.compilation.status.value == "ok"


def test_selection_export_only_closure(soc, tmp_path):
    _, _, m, g = soc
    sel = select_instances(m, "gpu", paths=["soc_top.u_gpu"])
    out = tmp_path / "out_gpu"
    plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.SELECTION, output_directory=str(out)), sel)
    assert plan.status == "COMPLETE", (plan.blockers, v and v.diagnostics)
    files = {p.name for p in out.rglob("*.sv")}
    assert "gpu_top.sv" in files and "dma_top.sv" not in files
    assert plan.effective_top == "gpu_top"


def test_failed_export_never_published(soc, tmp_path):
    _, _, m, g = soc
    out = tmp_path / "o"
    out.mkdir()
    (out / "x").write_text("x")
    plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, output_directory=str(out)))
    assert plan.status == "BLOCKED" and v is None
    assert (out / "x").read_text() == "x"


def test_symlink_warns_not_portable(soc, tmp_path):
    _, _, m, g = soc
    if not hasattr(os, "symlink"):
        pytest.skip("no symlinks")
    planned = plan_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, materialization=Materialization.SYMLINK,
                                              output_directory=str(tmp_path / "s")))
    assert any("not portable" in w for w in planned.plan.warnings)
    assert planned.plan.estimated_symlink_count > 0


def test_changed_export_a_m(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    _, base, _ = setup(root)
    (root / "rtl/dma_top.sv").write_bytes(b"module dma_top (input logic clk, output logic q);\n    assign q = ~clk;\nendmodule\n")
    proj, m, g = setup(root)
    plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.CHANGED, baseline_snapshot_id=base.snapshot_id,
                                             output_directory=str(tmp_path / "chg")), baseline=base)
    assert plan.status == "COMPLETE", (plan.blockers, v and v.diagnostics)
    rtl = [i for i in plan.items if i.kind.value == "RTL"]
    assert [Path(i.output_path).name for i in rtl] == ["dma_top.sv"] and rtl[0].status == "M"
    assert any("NOT standalone" in w for w in plan.warnings)
    assert not plan.standalone


def test_full_export_tags_o_m(tmp_path, monkeypatch):
    """With a baseline every exported source is tagged: M = differs from the baseline, O = original; generated files carry no tag."""
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    _, base, _ = setup(root)
    (root / "rtl/dma_top.sv").write_bytes(b"module dma_top (input logic clk, output logic q);\n    assign q = ~clk;\nendmodule\n")
    proj, m, g = setup(root)
    planned = plan_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, output_directory=str(tmp_path / "full")),
                          baseline=base)
    rtl = {Path(i.output_path).name: i.status for i in planned.plan.items if i.kind.value == "RTL"}
    assert rtl["dma_top.sv"] == "M"
    assert len(rtl) > 1 and {s for n, s in rtl.items() if n != "dma_top.sv"} == {"O"}, rtl
    assert all(i.status is None for i in planned.plan.items if i.action.value == "GENERATE")
    nobase = plan_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, output_directory=str(tmp_path / "f2")))
    assert all(i.status is None for i in nobase.plan.items)   # no baseline: no tags, as before


def test_baseline_tags_new_file_a_and_hybrid_copies_only_changes(tmp_path, monkeypatch):
    """A = not in the baseline, M = differs, O = original; HYBRID copies A and M and links the originals."""
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    _, base, _ = setup(root)
    (root / "rtl/dma_top.sv").write_bytes(b"module dma_top (input logic clk, output logic q);\n    assign q = ~clk;\nendmodule\n")
    _, m, g = setup(root)
    # a baseline without gpu_top.sv: that file is new relative to it
    old = base.model_copy(update={"files": [f for f in base.files if not f.rel_path.endswith("gpu_top.sv")]})
    assert len(old.files) < len(base.files)
    planned = plan_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, materialization=Materialization.HYBRID,
                                              output_directory=str(tmp_path / "hy")), baseline=old)
    rtl = {Path(i.output_path).name: (i.status, i.action.value) for i in planned.plan.items if i.kind.value == "RTL"}
    assert rtl["dma_top.sv"] == ("M", "COPY")
    assert rtl["gpu_top.sv"] == ("A", "COPY")
    assert {v for n, v in rtl.items() if n not in ("dma_top.sv", "gpu_top.sv")} == {("O", "SYMLINK")}, rtl
    # without a baseline HYBRID still links everything
    nobase = plan_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, materialization=Materialization.HYBRID,
                                             output_directory=str(tmp_path / "hy2")))
    assert {i.action.value for i in nobase.plan.items if i.kind.value == "RTL"} == {"SYMLINK"}


def test_rest_unknown_baseline_is_422_in_any_mode(design, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    for mode in ("FULL", "CHANGED"):
        r = c.post("/api/export/plan", json={"mode": mode, "baseline_snapshot_id": "snap-nope", "output_directory": str(tmp_path / "o")})
        assert r.status_code == 422 and "unknown snapshot" in r.json()["detail"], (mode, r.status_code, r.text)
    assert c.post("/api/export/plan", json={"mode": "CHANGED", "output_directory": str(tmp_path / "o")}).status_code == 422
    # a real baseline in a non-CHANGED mode tags the sources
    with SnapshotStore(db) as st:
        sid = st.latest_snapshot_id()
    r = c.post("/api/export/plan", json={"mode": "FULL", "baseline_snapshot_id": sid, "output_directory": str(tmp_path / "o")})
    assert r.status_code == 200, r.text
    tags = {i["status"] for i in r.json()["plan"]["items"] if i["kind"] == "RTL"}
    assert tags == {"O"}, tags


def test_reproducibility_hash_stable(soc, tmp_path):
    _, _, m, g = soc
    r = ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, output_directory=str(tmp_path / "r"))
    assert plan_export(m, g, r).plan.reproducibility_hash == plan_export(m, g, r).plan.reproducibility_hash


def test_standalone_wrapper_export(soc, tmp_path):
    _, _, m, g = soc
    sel = select_instances(m, "both", paths=["soc_top.u_gpu", "soc_top.u_dma"])
    base = dict(snapshot_id=m.snapshot_id, mode=ExportMode.STANDALONE, wrapper_name="blk_wrap", output_directory=str(tmp_path / "sa"))
    plan, v = run_export(m, g, ExportRequest(**base), sel)
    assert plan.status == "BLOCKED" and any("boundary" in b for b in plan.blockers)
    assert not (tmp_path / "sa").exists()
    plan, v = run_export(m, g, ExportRequest(**base, boundary_reviewed=True), sel)
    assert plan.status == "COMPLETE", (plan.blockers, v and v.diagnostics)
    assert plan.standalone and plan.effective_top == "blk_wrap"
    assert (tmp_path / "sa" / "export.yaml").is_file()
    w = next((tmp_path / "sa").rglob("blk_wrap.sv")).read_text()
    assert "gpu_top" in w and "dma_top" in w


# ------------------------------------------------------------------------------------------- CLI
def test_cli_filelist_export_explain(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    tree(root, NESTED)
    db = tmp_path / "d.db"
    r = CliRunner()

    def run(*a, ok=0):
        x = r.invoke(cli, [str(i) for i in a])
        assert x.exit_code == ok, f"{a} -> {x.exit_code}\n{x.output}"
        return x.stdout

    run("compile", root / "project.yaml", "--db", db)
    assert "gpu_top.sv" in run("filelist", "--select", "soc_top.u_gpu", "--db", db, "--project", root / "project.yaml")
    assert "dma_top" not in run("filelist", "--select", "soc_top.u_gpu", "--db", db, "--project", root / "project.yaml")
    assert "gpu_pkg" in run("export", "explain", "gpu_pkg.sv", "--select", "soc_top.u_gpu", "--db", db, "--project", root / "project.yaml")
    run("export", "explain", "dma_top.sv", "--select", "soc_top.u_gpu", "--db", db, "--project", root / "project.yaml", ok=1)
    out = tmp_path / "x"
    t = run("export", "run", out, "--mode", "SELECTION", "--select", "soc_top.u_gpu", "--dry-run", "--db", db, "--project", root / "project.yaml")
    assert "dry run" in t and not out.exists()
    t = run("export", "run", out, "--mode", "SELECTION", "--select", "soc_top.u_gpu", "--db", db, "--project", root / "project.yaml")
    assert "PASSED" in t and (out / "project.yaml").is_file()
    run("export", "run", tmp_path / "y", "--mode", "STANDALONE", "--select", "soc_top.u_gpu", "--select", "soc_top.u_dma",
        "--db", db, "--project", root / "project.yaml", ok=2)
    assert "configuration" in run("build-graph", "--db", db, "--project", root / "project.yaml")


# ------------------------------------------------------------------------------------------ REST + soc_v1
def test_rest_and_regression_design(design, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    gpu = "soc_top.u_cluster.u_accel.u_gpu"
    r = c.post("/api/filelist", json={"selection": [gpu]})
    assert r.status_code == 200, r.text
    assert r.json()["text"] and not r.json()["plan"]["blockers"]
    e = c.get("/api/export/explain", params={"file": "gpu", "select": [gpu]})
    assert e.status_code in (200, 404)
    p = c.post("/api/export/plan", json={"selection": [gpu], "mode": "SELECTION", "output_directory": str(tmp_path / "o")})
    assert p.status_code == 200 and p.json()["validation"] is None
    assert not (tmp_path / "o").exists()
    n_total = len(c.post("/api/export/plan", json={"mode": "FULL", "output_directory": str(tmp_path / "o2")}).json()["plan"]["items"])
    assert len(p.json()["plan"]["items"]) < n_total
    run = c.post("/api/export/run", json={"selection": [gpu], "mode": "SELECTION", "output_directory": str(tmp_path / "o")})
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["plan"]["status"] == "COMPLETE", (body["plan"]["blockers"], body["validation"])
    assert body["validation"]["passed"] and (tmp_path / "o" / "project.yaml").is_file()
    assert c.post("/api/export/run", json={"selection": [gpu], "mode": "SELECTION"}).status_code == 422


# ------------------------------------------------------------------------- selection sets, stored plans
def test_selection_sets_and_stored_plans_cli(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    tree(root, NESTED)
    db, proj = tmp_path / "d.db", root / "project.yaml"
    r = CliRunner()

    def run(*a, ok=0):
        x = r.invoke(cli, [str(i) for i in a])
        assert x.exit_code == ok, f"{a} -> {x.exit_code}\n{x.output}"
        return x.output

    run("compile", proj, "--db", db)
    common = ("--db", db, "--project", proj)
    assert "saved set blocks: 2" in run("export", "set", "save", "blocks", "--select", "soc_top.u_*", *common)
    assert "soc_top.u_gpu" in run("export", "set", "show", "blocks", *common)
    assert "blocks" in run("export", "set", "list", "--db", db)
    run("export", "set", "save", "empty", "--select", "soc_top.nothing_*", *common, ok=2)
    assert "gpu_top.sv" in run("filelist", "--set", "blocks", "--boundary-reviewed", *common)
    run("filelist", "--set", "blocks", "--select", "soc_top.u_gpu", *common, ok=2)
    out = run("export", "run", tmp_path / "o", "--set", "blocks", "--boundary-reviewed", "--mode", "STANDALONE", "--dry-run", *common)
    pid = next(w for w in out.split() if w.startswith("exp-"))
    assert pid in run("export", "plans", "--db", db)
    run("export", "run", tmp_path / "o", "--plan-id", pid, *common)
    assert (tmp_path / "o" / "project.yaml").is_file()
    # the design changes -> the stored plan is refused
    (root / "rtl/dma_top.sv").write_bytes(b"module dma_top (input logic clk, output logic q);\n    assign q = ~clk;\nendmodule\n")
    run("compile", proj, "--db", db)
    run("export", "run", tmp_path / "o2", "--plan-id", pid, *common, ok=2)
    run("export", "set", "delete", "blocks", "--db", db)
    run("export", "set", "show", "blocks", *common, ok=2)


# ------------------------------------------------------------------------------------------------ binds
BIND_FILES = {
    "rtl/dma_chk.sv": "module dma_chk (input logic clk, input logic q);\nendmodule\n",
    "rtl/dma_bind.sv": "bind dma_top dma_chk u_chk (.clk(clk), .q(q));\n",
    "filelists/dma.f": "${SOC_ROOT}/rtl/dma_top.sv\n${SOC_ROOT}/rtl/dma_chk.sv\n${SOC_ROOT}/rtl/dma_bind.sv\n",
}


def test_bind_files_follow_the_selection_only_when_asked(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    tree(root, {**NESTED, **BIND_FILES})
    proj, m, g = setup(root)
    from socrtl.services.build_service import DependencyKind
    assert {d.kind for d in g.dependencies if "bind" in d.evidence} == {DependencyKind.BINDS}
    sel = select_instances(m, "dma", paths=["soc_top.u_dma"])
    off = resolve_closure(m, g, sel, ClosureMode.COMPILATION)
    assert "dma_bind.sv" not in names(g, off) and any("binds into the selection" in n for n in off.notes)
    on = resolve_closure(m, g, sel, ClosureMode.COMPILATION, include_binds=True)
    assert {"dma_top.sv", "dma_bind.sv", "dma_chk.sv"} <= set(names(g, on))
    by = {s.source_id: s for s in g.sources}
    bind_src = next(c for c in on.sources if by[c.source_id].path.resolved.endswith("dma_bind.sv"))
    assert bind_src.reason.value == "BIND_REQUIRED"
    # both variants export, compile and keep the hierarchy
    for flag in (False, True):
        out = tmp_path / f"o{flag}"
        plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.SELECTION, include_verification=flag,
                                                 output_directory=str(out)), sel)
        assert plan.status == "COMPLETE", (flag, plan.blockers, v and v.diagnostics)
        assert (out / "rtl" / "dma_bind.sv").exists() == flag


def test_rest_validate_and_filelist_rows(design, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    two = ["soc_top.u_ddr", "soc_top.u_smmu"]
    f = c.post("/api/filelist", json={"selection": ["soc_top.u_cluster.u_accel.u_gpu"]}).json()
    assert f["rows"] and all({"path", "reason", "chain", "kind"} <= set(r) for r in f["rows"])
    out = tmp_path / "published"
    body = {"mode": "STANDALONE", "selection": two, "output_directory": str(out), "wrapper_name": "blk_top"}
    assert c.post("/api/export/plan", json=body).json()["plan"]["status"] == "BLOCKED"       # boundary not reviewed
    v = c.post("/api/export/validate", json={**body, "boundary_reviewed": True}).json()
    assert v["plan"]["status"] == "COMPLETE" and v["validation"]["passed"] and "export.yaml" in v["files"]
    assert not out.exists()                                                                   # validate publishes nothing
    r = c.post("/api/export/run", json={**body, "boundary_reviewed": True}).json()
    assert r["plan"]["status"] == "COMPLETE" and (out / "export.lock.json").is_file()


def test_filelist_is_written_into_the_output_run(design, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    root = design("soc_v1")
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    run = c.post("/api/outputs/run", json={"what": "all"}).json()
    r = c.post("/api/filelist", json={"selection": ["soc_top.u_cluster.u_accel.u_gpu"], "run": run["path"]})
    assert r.status_code == 200, r.text
    f = Path(run["path"]) / "filelist" / "export.f"
    assert f.is_file() and f.read_text(encoding="utf-8") == r.json()["text"] and r.json()["run"] == run["run"]
    assert "filelist/export.f" in (Path(run["path"]) / "run.yaml").read_text(encoding="utf-8")
    assert "written" not in c.post("/api/filelist", json={"selection": ["soc_top.u_cluster.u_accel.u_gpu"]}).json()   # no run: nothing written

def _changed_setup(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    _, base, _ = setup(root)
    (root / "rtl/dma_top.sv").write_bytes(b"module dma_top (input logic clk, output logic q);\n    assign q = ~clk;\nendmodule\n")
    _, m, g = setup(root)
    return root, base, m, g


def test_changed_export_writes_a_filelist_that_compiles_the_whole_top(tmp_path, monkeypatch):
    """Changed / new files are written to the output; the filelist lists them there and every unchanged file at its original path."""
    root, base, m, g = _changed_setup(tmp_path, monkeypatch)
    out = tmp_path / "chg"
    plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.CHANGED, baseline_snapshot_id=base.snapshot_id,
                                             output_directory=str(out)), baseline=base)
    assert plan.status == "COMPLETE", (plan.blockers, v and v.diagnostics)
    assert (out / "rtl/dma_top.sv").is_file() and not (out / "rtl/gpu_top.sv").exists()      # only the changed file is written
    fl = (out / "filelists/export.f").read_text()
    assert "../rtl/dma_top.sv" in fl                                                         # changed: the copy in the output
    assert (root.resolve() / "rtl/gpu_top.sv").as_posix() in fl                              # unchanged: where it is now
    assert v.compile_status == "OK" and v.elaborate_status == "OK", v.diagnostics            # compiled from that filelist
    assert not plan.standalone and any("ORIGINAL path" in w for w in plan.warnings)
    # the generated project.yaml compiles on its own too
    with SnapshotStore(":memory:") as st:
        assert CompilationManager(st).compile_project(load_project(out / "project.yaml")).model.compilation.status.value == "ok"


def test_link_copies_only_what_differs_and_lists_the_original_path_of_the_rest(tmp_path, monkeypatch):
    root, base, m, g = _changed_setup(tmp_path, monkeypatch)
    # LINK without a baseline is refused
    nb = plan_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, materialization=Materialization.LINK,
                                         output_directory=str(tmp_path / "l0")))
    assert nb.plan.status == "BLOCKED" and any("LINK needs a baseline" in b for b in nb.plan.blockers)
    out = tmp_path / "lnk"
    plan, v = run_export(m, g, ExportRequest(snapshot_id=m.snapshot_id, mode=ExportMode.FULL, materialization=Materialization.LINK,
                                             output_directory=str(out)), baseline=base)
    assert plan.status == "COMPLETE", (plan.blockers, v and v.diagnostics)
    rtl = {Path(i.output_path).name: i.action.value for i in plan.items if i.kind.value == "RTL"}
    assert rtl["dma_top.sv"] == "COPY" and {a for n, a in rtl.items() if n != "dma_top.sv"} == {"SKIP"}, rtl
    assert (out / "rtl/dma_top.sv").is_file() and not (out / "rtl/gpu_top.sv").exists() and not any(out.rglob("*.lnk"))
    fl = (out / "filelists/export.f").read_text()
    assert "../rtl/dma_top.sv" in fl and (root.resolve() / "rtl/gpu_top.sv").as_posix() in fl
    assert v.passed and not plan.standalone                                                  # it needs the original tree
    assert any("needs the original tree" in w for w in plan.warnings)
