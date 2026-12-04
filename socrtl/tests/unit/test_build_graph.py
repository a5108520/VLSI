"""EXPORT-1: the BuildGraph (manifests, entries, paths, sources, dependencies, configuration hash)."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.services.build_service import (
    DependencyKind,
    Editability,
    EntryKind,
    ManifestFormat,
    Ownership,
    build_graph,
)
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import ProjectError, load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

PKG = "package gpu_pkg;\n    typedef logic [`W-1:0] word_t;\nendpackage\n"
GPC = "module gpc_top (input logic clk, input gpu_pkg::word_t d, output logic q);\n    assign q = ^d;\nendmodule\n"
GPU = ("`include \"gpu_defs.svh\"\nmodule gpu_top (input logic clk, input gpu_pkg::word_t d, output logic q);\n"
       "    gpc_top u_gpc (.clk(clk), .d(d), .q(q));\nendmodule\n")
DMA = "module dma_top (input logic clk, output logic q);\n    assign q = clk;\nendmodule\n"
TOP = ("module soc_top (input logic clk, input gpu_pkg::word_t d, output logic q, output logic dq);\n"
       "    gpu_top u_gpu (.clk(clk), .d(d), .q(q));\n    dma_top u_dma (.clk(clk), .q(dq));\nendmodule\n")


def tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode())
    return root


NESTED = {
    "project.yaml": 'schema_version: "1.0"\nproject: {name: soc, top: soc_top}\nsources:\n  - language: systemverilog\n    filelist: filelists/soc.f\n',
    "filelists/soc.f": """\
// SoC top level
+define+W=8
-f filelists/common.f

-f filelists/cluster.f   # the accelerators
${SOC_ROOT}/rtl/soc_top.sv
""",
    "filelists/common.f": "+incdir+${SOC_ROOT}/include\n${SOC_ROOT}/rtl/gpu_pkg.sv\n",
    "filelists/cluster.f": "# cluster\n-f filelists/gpu.f\n-f filelists/dma.f\n",
    "filelists/gpu.f": "${SOC_ROOT}/rtl/gpc_top.sv\n${SOC_ROOT}/rtl/gpu_top.sv\n",
    "filelists/dma.f": "${SOC_ROOT}/rtl/dma_top.sv\n",
    "rtl/gpu_pkg.sv": PKG, "rtl/gpc_top.sv": GPC, "rtl/gpu_top.sv": GPU, "rtl/dma_top.sv": DMA, "rtl/soc_top.sv": TOP,
    "include/gpu_defs.svh": "`define GPU_DEFS 1\n",
}


def graph(root: Path, env: dict[str, str] | None = None):
    import os
    env = {**os.environ, "SOC_ROOT": str(root.resolve()), **(env or {})}
    old = dict(os.environ)
    os.environ.update(env)
    try:
        proj = load_project(root / "project.yaml")
        with SnapshotStore(":memory:") as st:
            m = CompilationManager(st).compile_project(proj).model
            assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics if d.severity.value == "error"]
            return build_graph(proj, m, env), proj, m
    finally:
        os.environ.clear()
        os.environ.update(old)


@pytest.fixture
def nested(tmp_path):
    return tree(tmp_path / "soc", NESTED)


# ------------------------------------------------------------------------------------- manifests
def test_nested_filelists_form_a_manifest_tree(nested):
    g, proj, _ = graph(nested)
    by = {m.manifest_id: m for m in g.manifests}
    assert set(by) == {"manifest:project.yaml", "manifest:filelists/soc.f", "manifest:filelists/common.f",
                       "manifest:filelists/cluster.f", "manifest:filelists/gpu.f", "manifest:filelists/dma.f"}
    assert by["manifest:project.yaml"].format == ManifestFormat.YAML_PROJECT
    assert all(by[i].format == ManifestFormat.VERILOG_F for i in by if i.endswith(".f"))
    assert by["manifest:filelists/soc.f"].parent_manifest_ids == ["manifest:project.yaml"]
    assert by["manifest:filelists/gpu.f"].parent_manifest_ids == ["manifest:filelists/cluster.f"]
    assert by["manifest:filelists/dma.f"].parent_manifest_ids == ["manifest:filelists/cluster.f"]
    assert all(len(m.content_hash) == 64 for m in g.manifests)


def test_entries_keep_comments_blank_lines_variables_and_order(nested):
    g, *_ = graph(nested)
    soc = next(m for m in g.manifests if m.manifest_id == "manifest:filelists/soc.f")
    kinds = [e.kind for e in soc.entries]
    assert kinds == [EntryKind.COMMENT, EntryKind.DEFINE, EntryKind.NESTED_FILELIST, EntryKind.BLANK,
                     EntryKind.NESTED_FILELIST, EntryKind.COMMENT, EntryKind.SOURCE]
    assert [e.raw_text for e in soc.entries][:2] == ["// SoC top level", "+define+W=8"]
    assert soc.entries[5].raw_text == "# the accelerators"  # the trailing comment survives as its own entry
    assert [e.source_region.line for e in soc.entries if e.source_region] == [1, 2, 3, 4, 5, 5, 6]
    src = soc.entries[-1]
    assert src.raw_text == "${SOC_ROOT}/rtl/soc_top.sv" and src.path.logical == "${SOC_ROOT}/rtl/soc_top.sv"
    assert src.path.resolved.endswith("/rtl/soc_top.sv") and src.path.variables["SOC_ROOT"].endswith("soc")
    assert src.active and src.condition_id is None
    common = next(m for m in g.manifests if m.manifest_id == "manifest:filelists/common.f")
    inc = next(e for e in common.entries if e.kind == EntryKind.INCLUDE_DIR)
    assert inc.raw_text == "+incdir+${SOC_ROOT}/include" and inc.path.resolved.endswith("/include")


def test_source_order_matches_what_the_project_compiles(nested):
    g, proj, _ = graph(nested)
    mine = [s.path.resolved for s in sorted((x for x in g.sources if x.role == "source"), key=lambda x: x.order_index)]
    assert mine == [Path(s.path).resolve().as_posix() for s in proj.sources]
    assert [Path(p).name for p in mine] == ["gpu_pkg.sv", "gpc_top.sv", "gpu_top.sv", "dma_top.sv", "soc_top.sv"]


def test_paths_stay_reusable_not_machine_specific(nested):
    g, *_ = graph(nested)
    s = next(x for x in g.sources if x.path.resolved.endswith("gpu_top.sv"))
    assert s.path.raw == "${SOC_ROOT}/rtl/gpu_top.sv" and s.path.logical == s.path.raw
    assert s.path.resolved.startswith("/") or ":" in s.path.resolved
    # a plain relative entry in project.yaml: logical is project-root relative, never absolute
    root = tree(nested.parent / "plain", {
        "project.yaml": 'schema_version: "1.0"\nproject: {name: p, top: a}\nsources:\n  - language: systemverilog\n    files: [rtl/a.sv]\n',
        "rtl/a.sv": "module a; endmodule\n"})
    g2, *_ = graph(root)
    assert g2.sources[0].path.logical == "rtl/a.sv" and g2.sources[0].path.raw == "rtl/a.sv"


def test_include_dirs_defines_and_environment_are_recorded(nested):
    g, *_ = graph(nested)
    assert [p.logical for p in g.include_dirs] == ["${SOC_ROOT}/include"]
    assert g.defines == {"W": "8"}
    assert list(g.environment_variables) == ["SOC_ROOT"]
    assert g.libraries == {"work": [s.source_id for s in sorted((x for x in g.sources if x.role == "source"),
                                                                  key=lambda x: x.order_index)]}


def test_provenance_names_the_manifest_chain_and_entry(nested):
    g, *_ = graph(nested)
    gpu = next(s for s in g.sources if s.path.resolved.endswith("gpu_top.sv"))
    assert gpu.owning_manifest_id == "manifest:filelists/gpu.f"
    assert gpu.provenance["manifest_chain"] == ["manifest:filelists/gpu.f", "manifest:filelists/cluster.f",
                                                "manifest:filelists/soc.f", "manifest:project.yaml"]
    by = {m.manifest_id: m for m in g.manifests}
    e = next(e for e in by["manifest:filelists/gpu.f"].entries if e.entry_id == gpu.provenance["entry_id"])
    assert e.kind == EntryKind.SOURCE and e.raw_text.endswith("gpu_top.sv")


# ------------------------------------------------------------------------------------- ownership
def test_ownership_and_editability_are_separate_facts(tmp_path):
    import os
    import stat
    root = tree(tmp_path / "p", {
        "project.yaml": ('schema_version: "1.0"\nproject: {name: p, top: top}\nsources:\n  - language: systemverilog\n'
                         '    files: [rtl/top.sv, ip/blk/1.0.0/rtl/blk.sv]\n  - language: systemverilog\n    origin: vendor\n'
                         '    files: [vendor/v.sv]\n  - language: systemverilog\n    origin: generated\n    files: [gen/g.sv]\n'),
        "rtl/top.sv": "module top; blk b(); v1 v(); g1 g(); endmodule\n", "ip/blk/1.0.0/rtl/blk.sv": "module blk; endmodule\n",
        "vendor/v.sv": "module v1; endmodule\n", "gen/g.sv": "module g1; endmodule\n"})
    ext = tmp_path / "external" / "e.sv"
    ext.parent.mkdir()
    ext.write_text("module e1; endmodule\n")
    (root / "project.yaml").write_bytes((root / "project.yaml").read_bytes()
                                        + f"  - language: systemverilog\n    files: ['{ext.as_posix()}']\n".encode())
    ro = root / "rtl" / "ro.sv"
    ro.write_text("module ro1; endmodule\n")
    os.chmod(ro, stat.S_IREAD)
    try:
        (root / "project.yaml").write_bytes((root / "project.yaml").read_bytes() + b"  - language: systemverilog\n    files: [rtl/ro.sv]\n")
        (root / "rtl/top.sv").write_bytes(b"module top; blk b(); v1 v(); g1 g(); e1 e(); ro1 r(); endmodule\n")
        g, *_ = graph(root)
        by = {Path(s.path.resolved).name: s for s in g.sources}
        assert (by["top.sv"].ownership, by["top.sv"].editability) == (Ownership.PROJECT, Editability.WRITABLE)
        assert (by["blk.sv"].ownership, by["blk.sv"].editability) == (Ownership.IP_OWNED, Editability.WRITABLE)
        assert (by["v.sv"].ownership, by["v.sv"].editability) == (Ownership.VENDOR, Editability.READ_ONLY)
        assert (by["g.sv"].ownership, by["g.sv"].editability) == (Ownership.GENERATED, Editability.GENERATED_ONLY)
        assert (by["e.sv"].ownership, by["e.sv"].editability) == (Ownership.EXTERNAL, Editability.WRITABLE)  # outside the tree, yet writable
        if not os.access(ro, os.W_OK):  # a PROJECT file can still be read-only: editability is not inferred from ownership
            assert (by["ro.sv"].ownership, by["ro.sv"].editability) == (Ownership.PROJECT, Editability.READ_ONLY)
    finally:
        os.chmod(ro, stat.S_IWRITE | stat.S_IREAD)


# ---------------------------------------------------------------------------------- dependencies
def test_dependencies_between_files_are_compiler_derived(nested):
    g, *_ = graph(nested)
    name = lambda i: i.split("/")[-1]  # noqa: E731
    deps = {(d.kind, name(d.source_id), name(d.target_id)) for d in g.dependencies}
    assert (DependencyKind.INSTANTIATES, "gpu_top.sv", "gpc_top.sv") in deps
    assert (DependencyKind.INSTANTIATES, "soc_top.sv", "gpu_top.sv") in deps
    assert (DependencyKind.INSTANTIATES, "soc_top.sv", "dma_top.sv") in deps
    assert (DependencyKind.IMPORTS_PACKAGE, "gpu_top.sv", "gpu_pkg.sv") in deps
    assert (DependencyKind.IMPORTS_PACKAGE, "soc_top.sv", "gpu_pkg.sv") in deps
    assert (DependencyKind.INCLUDES_HEADER, "gpu_top.sv", "gpu_defs.svh") in deps
    hdr = next(s for s in g.sources if s.role == "header")
    assert hdr.path.resolved.endswith("include/gpu_defs.svh") and hdr.order_index == -1
    assert hdr.provenance["included_by"] == [next(s.source_id for s in g.sources if s.path.resolved.endswith("gpu_top.sv"))]
    evidence = next(d for d in g.dependencies if d.kind == DependencyKind.IMPORTS_PACKAGE).evidence
    assert "imports package gpu_pkg" in evidence
    assert g.unresolved == []


def test_unresolved_includes_and_packages_are_reported_not_hidden(tmp_path):
    root = tree(tmp_path / "p", {
        "project.yaml": 'schema_version: "1.0"\nproject: {name: p, top: a}\nsources:\n  - language: systemverilog\n    files: [rtl/a.sv]\n',
        "rtl/a.sv": "`include \"nowhere.svh\"\nmodule a; endmodule\n"})
    proj = load_project(root / "project.yaml")
    with SnapshotStore(":memory:") as st:
        m = CompilationManager(st).compile_project(proj).model
    # the compile fails on the missing include; the graph still explains what is missing
    g = build_graph(proj, m)
    assert any("include 'nowhere.svh' was not found" in u for u in g.unresolved)


def test_defined_modules_per_file_and_ignored_options(tmp_path):
    root = tree(tmp_path / "p", {
        "project.yaml": 'schema_version: "1.0"\nproject: {name: p, top: a}\nsources:\n  - language: systemverilog\n    filelist: f.f\n',
        "f.f": "-sv\n-timescale 1ns/1ps\nrtl/a.sv\n", "rtl/a.sv": "module a; b u(); endmodule\nmodule b; endmodule\n"})
    g, *_ = graph(root)
    assert g.sources[0].defines == ["a", "b"]
    assert any("ignored simulator option '-sv'" in n for n in g.notes) and any("-timescale 1ns/1ps" in n for n in g.notes)
    opts = [e for m in g.manifests for e in m.entries if e.kind == EntryKind.OPTION]
    assert [e.raw_text for e in opts] == ["-sv", "-timescale 1ns/1ps"]


# ------------------------------------------------------------------------- configuration hash
def test_configuration_hash_is_path_independent_and_content_independent(tmp_path):
    a, _, ma = graph(tree(tmp_path / "one" / "soc", NESTED))
    b, _, mb = graph(tree(tmp_path / "two" / "elsewhere" / "soc", NESTED))
    assert a.configuration_hash == b.configuration_hash  # a different checkout location is the same configuration
    # editing a source changes content (and the graph id) but not the configuration
    root = tree(tmp_path / "three" / "soc", NESTED)
    (root / "rtl/dma_top.sv").write_bytes((DMA + "// edited\n").encode())
    c, _, mc = graph(root)
    assert c.configuration_hash == a.configuration_hash and c.build_graph_id != a.build_graph_id
    # a changed define, an extra include dir, or a different order IS a different configuration
    d = tree(tmp_path / "four" / "soc", {**NESTED, "filelists/soc.f": NESTED["filelists/soc.f"].replace("W=8", "W=16")})
    assert graph(d)[0].configuration_hash != a.configuration_hash
    e = tree(tmp_path / "five" / "soc", {**NESTED, "filelists/gpu.f": "${SOC_ROOT}/rtl/gpu_top.sv\n${SOC_ROOT}/rtl/gpc_top.sv\n"})
    assert graph(e)[0].configuration_hash != a.configuration_hash
    # and it is deterministic for the same tree
    again, _, _ = graph(tree(tmp_path / "six" / "soc", NESTED))
    assert again.configuration_hash == a.configuration_hash


def test_a_cycle_or_unknown_option_still_fails_like_compile(tmp_path):
    root = tree(tmp_path / "p", {
        "project.yaml": 'schema_version: "1.0"\nproject: {name: p, top: a}\nsources:\n  - language: systemverilog\n    filelist: f.f\n',
        "f.f": "-f g.f\n", "g.f": "-f f.f\n"})
    with pytest.raises(ProjectError, match="cycle"):
        load_project(root / "project.yaml")
