from __future__ import annotations

import copy

import pytest

from socrtl.model.schema import Language, SourceOrigin
from socrtl.services.project_service import (
    ProjectError,
    load_project,
    parse_filelist,
    project_schema,
    validate_manifest,
)

GOOD = {
    "schema_version": "1.0",
    "project": {"name": "p", "top": "t"},
    "sources": [{"language": "systemverilog", "files": ["a.sv"]}],
}


def write(root, rel, text=""):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def manifest(root, body: str):
    return write(root, "project.yaml", body)


# ----------------------------------------------------------------- schema
def test_schema_itself_is_valid():
    from jsonschema import Draft202012Validator

    Draft202012Validator.check_schema(project_schema())


def test_spec_example_manifest_validates():
    spec = {
        "schema_version": "1.0",
        "project": {"name": "gpu_subsystem", "top": "gpu_top"},
        "sources": [
            {"language": "systemverilog", "filelist": "filelists/gpu.f"},
            {"language": "vhdl", "files": ["rtl/common/reset_sync.vhd"]},
        ],
        "include_dirs": ["rtl/include"],
        "defines": {"SYNTHESIS": "1"},
        "parameters": {"GPU_DATA_WIDTH": "128"},
    }
    assert validate_manifest(spec) == []


@pytest.mark.parametrize("mutate, needle", [
    (lambda d: d.pop("project"), "project"),
    (lambda d: d["project"].pop("top"), "top"),
    (lambda d: d.update(schema_version="2.0"), "schema_version"),
    (lambda d: d.update(unknown_key=1), "unknown_key"),
    (lambda d: d["sources"][0].update(language="chisel"), "language"),
    (lambda d: d["sources"][0].pop("files"), "sources/0"),
    (lambda d: d["sources"].clear(), "sources"),
    (lambda d: d["project"].update(top="1bad"), "top"),
    (lambda d: d.update(defines={"A": 1}), "defines"),
    (lambda d: d["sources"][0].update(origin="magic"), "origin"),
])
def test_invalid_manifests_are_rejected(mutate, needle):
    d = copy.deepcopy(GOOD)
    mutate(d)
    errs = validate_manifest(d)
    assert errs and any(needle in e for e in errs), errs


def test_load_reports_schema_errors(tmp_path):
    p = manifest(tmp_path, "schema_version: '1.0'\nproject: {name: x}\nsources: []\n")
    with pytest.raises(ProjectError, match="schema validation"):
        load_project(p)


def test_load_rejects_bad_yaml_and_missing_manifest(tmp_path):
    with pytest.raises(ProjectError, match="not found"):
        load_project(tmp_path / "nope.yaml")
    with pytest.raises(ProjectError, match="invalid YAML"):
        load_project(manifest(tmp_path, "a: [unclosed"))


# ----------------------------------------------------------------- loader
def test_load_resolves_everything(tmp_path):
    write(tmp_path, "rtl/a.sv")
    write(tmp_path, "rtl/b.sv")
    write(tmp_path, "inc/x.svh")
    write(tmp_path, "fl/list.f", "+incdir+inc\n+define+FROM_FL=1+SHARED=fl\nrtl/b.sv\n")
    p = manifest(tmp_path, """
schema_version: "1.0"
project: {name: demo, top: top}
sources:
  - {language: systemverilog, files: [rtl/a.sv]}
  - {language: verilog, filelist: fl/list.f, origin: vendor}
include_dirs: [inc]
defines: {SHARED: "man", EMPTY: ""}
parameters: {W: "8"}
compiler: {slang: {language_version: "1800-2023"}}
""")
    r = load_project(p)
    assert [(s.path.name, s.language, s.origin) for s in r.sources] == [
        ("a.sv", Language.SYSTEMVERILOG, SourceOrigin.DIRECT_SOURCE),
        ("b.sv", Language.VERILOG, SourceOrigin.VENDOR_SOURCE)]
    assert {d.name for d in r.include_dirs} == {"inc"} and len(r.include_dirs) == 1  # deduped
    assert r.defines == {"FROM_FL": "1", "SHARED": "man", "EMPTY": None}  # manifest wins
    assert r.parameters == {"W": "8"}
    assert r.compiler["slang"]["language_version"] == "1800-2023"
    cfg = r.canonical_config()
    assert cfg["sources"][0]["path"] == "rtl/a.sv" and str(tmp_path) not in str(cfg)


def test_missing_files_and_dirs_are_listed(tmp_path):
    p = manifest(tmp_path, """
schema_version: "1.0"
project: {name: d, top: t}
sources: [{language: systemverilog, files: [nope1.sv, nope2.sv]}]
""")
    with pytest.raises(ProjectError) as e:
        load_project(p)
    assert "nope1.sv" in str(e.value) and "nope2.sv" in str(e.value)

    write(tmp_path, "a.sv")
    p = manifest(tmp_path, """
schema_version: "1.0"
project: {name: d, top: t}
sources: [{language: systemverilog, files: [a.sv]}]
include_dirs: [missing_dir]
""")
    with pytest.raises(ProjectError, match="include directories not found"):
        load_project(p)


def test_duplicate_file_keeps_first_and_conflicting_language_errors(tmp_path):
    write(tmp_path, "a.sv")
    p = manifest(tmp_path, """
schema_version: "1.0"
project: {name: d, top: t}
sources: [{language: systemverilog, files: [a.sv, a.sv]}]
""")
    assert len(load_project(p).sources) == 1
    p = manifest(tmp_path, """
schema_version: "1.0"
project: {name: d, top: t}
sources:
  - {language: systemverilog, files: [a.sv]}
  - {language: vhdl, files: [a.sv]}
""")
    with pytest.raises(ProjectError, match="two languages"):
        load_project(p)


# --------------------------------------------------------------- filelist
def test_filelist_syntax(tmp_path):
    write(tmp_path, "src/a.sv")
    write(tmp_path, "src/b.sv")
    f = write(tmp_path, "top.f", """
// leading comment
# another comment
src/a.sv   // trailing comment
-I src -Iinc2
-D X=1 -DY
+define+Z=3
"src/b.sv"
""")
    fl = parse_filelist(f, tmp_path, env={})
    assert [p.name for p in fl.files] == ["a.sv", "b.sv"]
    assert [p.name for p in fl.include_dirs] == ["src", "inc2"]
    assert fl.defines == {"X": "1", "Y": None, "Z": "3"}


def test_filelist_nested_f_vs_F_and_env(tmp_path):
    write(tmp_path, "sub/inner.f", "leaf.sv\n")
    write(tmp_path, "sub/leaf.sv")
    write(tmp_path, "leaf.sv")
    f = write(tmp_path, "top.f", "-F sub/inner.f\n-f sub/inner.f\n$ROOT/leaf.sv\n${ROOT}/leaf.sv\n")
    fl = parse_filelist(f, tmp_path, env={"ROOT": str(tmp_path)})
    # -F: entries relative to the nested filelist's dir; -f: relative to the project root
    assert [p.relative_to(tmp_path).as_posix() for p in fl.files] == [
        "sub/leaf.sv", "leaf.sv", "leaf.sv", "leaf.sv"]


def test_filelist_errors_are_explicit(tmp_path):
    bad = write(tmp_path, "bad.f", "-frobnicate libdir\n")
    with pytest.raises(ProjectError, match="unsupported filelist option '-frobnicate'"):
        parse_filelist(bad, tmp_path, env={})
    envf = write(tmp_path, "env.f", "$NOPE/a.sv\n")
    with pytest.raises(ProjectError, match="'NOPE' is not set"):
        parse_filelist(envf, tmp_path, env={})
    a = write(tmp_path, "a.f", "-f b.f\n")
    write(tmp_path, "b.f", "-f a.f\n")
    with pytest.raises(ProjectError, match="cycle"):
        parse_filelist(a, tmp_path, env={})
    noarg = write(tmp_path, "noarg.f", "-I\n")
    with pytest.raises(ProjectError, match="needs an argument"):
        parse_filelist(noarg, tmp_path, env={})
    with pytest.raises(ProjectError, match="not found"):
        parse_filelist(tmp_path / "missing.f", tmp_path, env={})


def test_filelist_unc_style_path_is_not_a_comment(tmp_path):
    f = write(tmp_path, "unc.f", "//server/share/dir/a.sv\n// real comment\n")
    fl = parse_filelist(f, tmp_path, env={})
    assert len(fl.files) == 1 and fl.files[0].name == "a.sv"


def test_filelist_commented_out_variable_path_is_a_comment(tmp_path):
    # "//${GPUBASE}/f.v" disables a file: a host name never starts with $ (or $( )
    f = write(tmp_path, "c.f", "//${GPUBASE}/old.v\n//$(GPUBASE)/old2.v\n//$GPUBASE/old3.v\n${GPUBASE}/a.sv\n")
    fl = parse_filelist(f, tmp_path, env={"GPUBASE": str(tmp_path)})
    assert [p.name for p in fl.files] == ["a.sv"]
