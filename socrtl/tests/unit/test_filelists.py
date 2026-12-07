"""VCS / xrun style filelists: parsing, simulator-only options, libraries (-y/-v/+libext+, -makelib), compile."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import ProjectError, load_project, parse_filelist
from socrtl.services.transformation_service import AddSignal, TransformationEngine

warnings.filterwarnings("ignore", category=DeprecationWarning)
runner = CliRunner()


def tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode())
    return tmp_path


def project(root: Path, extra: str = "", flist: str = "filelists/top.f", top: str = "top") -> Path:
    (root / "project.yaml").write_bytes((
        f'schema_version: "1.0"\nproject: {{name: t, top: {top}}}\nsources:\n  - language: systemverilog\n'
        f"    filelist: {flist}\n{extra}").encode())
    return root / "project.yaml"


LEAF = "module leaf (input logic a, output logic y);\n    assign y = ~a;\nendmodule\n"
TOP = "module top (input logic a, output logic y);\n    leaf u (.a(a), .y(y));\nendmodule\n"


# ------------------------------------------------------------------------------------ parsing
def test_every_vcs_and_xrun_construct_is_understood(tmp_path):
    root = tree(tmp_path, {
        "env.f": "",
        "filelists/top.f": """\
// a VCS style list
+incdir+inc1+inc2
-incdir inc3
-I inc4
-Iinc5
+define+A=1+B
-define C=2
-D E
-DF=3
-y libdir
+libext+.v+.sv
-v lib/cells.v
rtl/top.sv
rtl/leaf.sv   # trailing comment
"inc space/file.sv"
-F sub/sub.f
-f filelists/nested.f
""",
        "filelists/nested.f": "rtl/nested.sv\n",
        "filelists/sub/sub.f": "local.sv\n",
        "filelists/sub/local.sv": "", "rtl/top.sv": "", "rtl/leaf.sv": "", "rtl/nested.sv": "", "lib/cells.v": "",
        "inc space/file.sv": "",
    })
    c = parse_filelist(root / "filelists/top.f", root, env={})
    rel = lambda ps: [p.relative_to(root.resolve()).as_posix() for p in ps]  # noqa: E731
    assert rel(c.include_dirs) == ["inc1", "inc2", "inc3", "inc4", "inc5"]
    assert c.defines == {"A": "1", "B": None, "C": "2", "E": None, "F": "3"}
    assert rel(c.library_dirs) == ["libdir"] and rel(c.library_files) == ["lib/cells.v"] and c.library_exts == [".v", ".sv"]
    # -f resolves from the project root, -F from the list's own folder; quoted names with spaces work
    assert rel(c.files) == ["rtl/top.sv", "rtl/leaf.sv", "inc space/file.sv", "filelists/sub/local.sv", "rtl/nested.sv"]
    assert c.notes == []


def test_block_comments_and_line_numbers(tmp_path):
    root = tree(tmp_path, {"a.f": "/* header\n   spanning\n   lines */\nx.sv\n/* inline */ y.sv /* more */\n-bogus\n", "x.sv": "", "y.sv": ""})
    with pytest.raises(ProjectError, match=r"a\.f:6: unsupported filelist option '-bogus'"):  # line 6 after the comments
        parse_filelist(root / "a.f", root, env={})
    ok = tree(tmp_path / "b", {"a.f": "/* c */ x.sv /* d\ne */ y.sv\n", "x.sv": "", "y.sv": ""})
    assert [p.name for p in parse_filelist(ok / "a.f", ok, env={}).files] == ["x.sv", "y.sv"]


def test_simulator_only_options_are_recorded_and_ignored(tmp_path):
    root = tree(tmp_path, {"a.f": """\
-sv
-full64
-timescale 1ns/1ps
-timescale=1ns/10ps
-access +rwc
-debug_access+all
+vcs+lic+wait
+nowarnTFMPC
-l run.log
-top tb
-uvm
x.sv
""", "x.sv": ""})
    c = parse_filelist(root / "a.f", root, env={})
    assert [p.name for p in c.files] == ["x.sv"]  # the option arguments were consumed, not taken for files
    got = " | ".join(c.notes)
    for opt in ("'-sv'", "'-timescale 1ns/1ps'", "'-timescale=1ns/10ps'", "'-access +rwc'", "'-debug_access+all'",
                "'+vcs+lic+wait'", "'-l run.log'", "'-top tb'"):
        assert opt in got, opt
    assert all(n.startswith(str(root.resolve())) or "a.f:" in n for n in c.notes)  # each note says where


@pytest.mark.parametrize("text, needle", [
    ("-frobnicate\n", "unsupported filelist option '-frobnicate'"),
    ("+UVM_TESTNAME=x\n", "unsupported filelist option"),
    ("-makelib lib\nx.sv\n", "without a closing -endlib"),
    ("-endlib\n", "-endlib without -makelib"),
    ("-makelib a\n-makelib b\n-endlib\n", "inside another -makelib"),
    ("-y\n", "needs an argument"),
    ("-f nope.f\n", "filelist not found"),
    ("$NOT_SET/x.sv\n", "environment variable 'NOT_SET' is not set"),
])
def test_everything_else_is_an_explicit_error_with_the_line(tmp_path, text, needle):
    root = tree(tmp_path, {"a.f": text, "x.sv": ""})
    with pytest.raises(ProjectError, match=needle) as e:
        parse_filelist(root / "a.f", root, env={})
    assert "a.f" in str(e.value) or "filelist" in str(e.value)


def test_filelist_cycles_are_detected(tmp_path):
    root = tree(tmp_path, {"a.f": "-f b.f\n", "b.f": "-f a.f\n"})
    with pytest.raises(ProjectError, match="filelist cycle"):
        parse_filelist(root / "a.f", root, env={})


def test_environment_variables_in_paths(tmp_path):
    root = tree(tmp_path, {"a.f": "$IP_HOME/x.sv\n+incdir+${IP_HOME}/inc\n-v $(IP_HOME)/cells.v\n"})
    c = parse_filelist(root / "a.f", root, env={"IP_HOME": "/opt/ip"})
    assert c.files[0].as_posix().endswith("/opt/ip/x.sv")
    assert c.include_dirs[0].name == "inc" and c.library_files[0].name == "cells.v"


def test_project_env_gives_defaults_for_filelist_variables(tmp_path):
    root = tree(tmp_path, {"ip/gpu/rtl/leaf.sv": LEAF, "ip/gpu/inc/defs.svh": "",
                           "filelists/top.f": "${GPUBASE}/rtl/leaf.sv\n+incdir+$GPUBASE/inc\ntop.sv\n", "top.sv": TOP})
    # the project.yaml default (relative to the project, using another variable) when the environment does not set it
    m = project(root, 'env:\n  IP_ROOT: ip\n  GPUBASE: ${IP_ROOT}/gpu\n')
    p = load_project(m, env={})
    assert any(s.path.as_posix().endswith("ip/gpu/rtl/leaf.sv") for s in p.sources)
    assert p.include_dirs[0].as_posix().endswith("ip/gpu/inc")
    # the environment wins over the default
    other = tree(tmp_path / "elsewhere", {"rtl/leaf.sv": LEAF, "inc/x.svh": ""})
    p2 = load_project(m, env={"GPUBASE": str(other)})
    assert any(s.path.as_posix().startswith(other.as_posix()) for s in p2.sources)
    # paths in project.yaml itself are expanded too
    m3 = project(root, 'env:\n  GPUBASE: ip/gpu\ninclude_dirs: ["${GPUBASE}/inc"]\n')
    assert load_project(m3, env={}).include_dirs[-1].as_posix().endswith("ip/gpu/inc")
    # not set anywhere: an explicit error that says how to fix it
    with pytest.raises(ProjectError, match=r"GPUBASE.*not set.*env:"):
        load_project(project(root), env={})


# ------------------------------------------------------------------------------------- libraries
def test_makelib_assigns_files_to_libraries(tmp_path):
    root = tree(tmp_path, {
        "filelists/top.f": "-makelib ies_lib/xil_defaultlib -sv\nrtl/leaf.sv\n-endlib\n-makelib other:/tmp/x\nrtl/extra.sv\n-endlib\nrtl/top.sv\n",
        "rtl/leaf.sv": LEAF, "rtl/extra.sv": "module extra; endmodule\n", "rtl/top.sv": TOP})
    p = load_project(project(root))
    libs = {s.path.name: s.library for s in p.sources}
    assert libs == {"leaf.sv": "xil_defaultlib", "extra.sv": "other", "top.sv": "work"}
    assert any("-sv" in n for n in p.notes)


def test_dash_y_resolves_modules_from_library_directories(tmp_path, store):
    root = tree(tmp_path, {
        "filelists/top.f": "-y libdir\n+libext+.sv\nrtl/top.sv\n",
        "rtl/top.sv": TOP,
        "libdir/leaf.sv": "module leaf (input logic a, output logic y);\n    deep d (.a(a), .y(y));\nendmodule\n",  # needs another one
        "libdir/deep.sv": "module deep (input logic a, output logic y);\n    assign y = ~a;\nendmodule\n",
        "libdir/unused.sv": "module unused; endmodule\n"})
    m = CompilationManager(store).compile_project(load_project(project(root))).model
    assert m.compilation.status.value == "ok", [d.message for d in m.diagnostics if d.severity.value == "error"]
    names = {d.name for d in m.definitions}
    assert {"top", "leaf", "deep"} <= names and "unused" not in names  # transitive, and only what is needed
    leaf_file = next(f for f in m.files if f.rel_path.endswith("libdir/leaf.sv"))
    assert leaf_file.origin.value == "INCLUDED_SOURCE" or leaf_file.origin.value.lower().startswith("included")
    assert any("resolved from library file" in d.message for d in m.diagnostics)
    # a library file is never edited
    p = TransformationEngine(m, root).plan([AddSignal(module="leaf", name="s")])
    assert p.rejected and "cannot be edited" in " ".join(c.detail for c in p.failures())


def test_dash_v_only_compiles_a_library_file_when_one_of_its_modules_is_needed(tmp_path, store):
    cells = "module leaf (input logic a, output logic y);\n    assign y = ~a;\nendmodule\nmodule spare; endmodule\n"
    root = tree(tmp_path, {"filelists/top.f": "-v lib/cells.v\nrtl/top.sv\n", "rtl/top.sv": TOP, "lib/cells.v": cells})
    m = CompilationManager(store).compile_project(load_project(project(root))).model
    assert m.compilation.status.value == "ok"
    assert {"leaf", "spare"} <= {d.name for d in m.definitions}  # the whole -v file is in once it is needed
    root2 = tree(tmp_path / "two", {"filelists/top.f": "-v lib/cells.v\nrtl/top.sv\n",
                                    "rtl/top.sv": "module top (input logic a); endmodule\n", "lib/cells.v": cells})
    m2 = CompilationManager(store).compile_project(load_project(project(root2))).model
    assert "leaf" not in {d.name for d in m2.definitions}  # nothing instantiates it: not compiled


def test_a_module_that_is_nowhere_is_still_an_error(tmp_path, store):
    root = tree(tmp_path, {"filelists/top.f": "-y libdir\nrtl/top.sv\n", "rtl/top.sv": TOP, "libdir/other.v": "module other; endmodule\n"})
    m = CompilationManager(store).compile_project(load_project(project(root))).model
    assert m.compilation.status.value == "failed"
    assert any("unknown module 'leaf'" in d.message for d in m.diagnostics)


def test_default_extensions_are_v_and_sv_and_libext_restricts(tmp_path, store):
    files = {"rtl/top.sv": TOP, "libdir/leaf.v": LEAF}
    root = tree(tmp_path, {**files, "filelists/top.f": "-y libdir\nrtl/top.sv\n"})
    assert CompilationManager(store).compile_project(load_project(project(root))).model.compilation.status.value == "ok"
    root2 = tree(tmp_path / "two", {**files, "filelists/top.f": "-y libdir\n+libext+.sv\nrtl/top.sv\n"})
    assert CompilationManager(store).compile_project(load_project(project(root2))).model.compilation.status.value == "failed"


def test_project_yaml_can_declare_the_libraries_directly(tmp_path, store):
    root = tree(tmp_path, {"filelists/top.f": "rtl/top.sv\n", "rtl/top.sv": TOP, "cells/leaf.v": LEAF})
    p = load_project(project(root, "library_dirs: [cells]\nlibrary_exts: [v]\n"))
    assert [d.name for d in p.library_dirs] == ["cells"] and p.library_exts == (".v",)
    assert CompilationManager(store).compile_project(p).model.compilation.status.value == "ok"
    with pytest.raises(ProjectError, match="library directories/files not found"):
        load_project(project(root, "library_dirs: [nope]\n"))


def test_library_settings_are_part_of_the_snapshot_input_and_deterministic(tmp_path, store):
    files = {"filelists/top.f": "rtl/top.sv\n", "rtl/top.sv": TOP, "cells/leaf.v": LEAF}
    a = CompilationManager(store).compile_project(load_project(project(tree(tmp_path / "a", files), "library_dirs: [cells]\n"))).model
    b = CompilationManager(store).compile_project(load_project(project(tree(tmp_path / "b", files), "library_dirs: [cells]\n"))).model
    assert a.snapshot_id == b.snapshot_id  # path independent
    c = tree(tmp_path / "c", {**files, "rtl/leaf.sv": LEAF, "filelists/top.f": "rtl/top.sv\nrtl/leaf.sv\n"})
    assert CompilationManager(store).compile_project(load_project(project(c))).model.snapshot_id != a.snapshot_id


# ---------------------------------------------------------------------------------------------- CLI
def test_compile_reports_ignored_options_and_library_files(tmp_path):
    root = tree(tmp_path, {"filelists/top.f": "-sv\n-timescale 1ns/1ps\n-y libdir\nrtl/top.sv\n", "rtl/top.sv": TOP, "libdir/leaf.v": LEAF})
    r = runner.invoke(cli, ["compile", str(project(root)), "--db", str(tmp_path / "d.db")])
    assert r.exit_code == 0, r.output
    assert "note: " in r.stdout and "ignored simulator option '-sv'" in r.stdout
    assert "ignored simulator option '-timescale 1ns/1ps'" in r.stdout
    j = json.loads(runner.invoke(cli, ["compile", str(project(root)), "--db", str(tmp_path / "d.db"), "--json"]).stdout)
    assert len(j["notes"]) == 2 and j["status"] == "ok"
