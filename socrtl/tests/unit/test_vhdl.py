"""VHDL through GHDL (libghdl): hierarchy, generics, generate, connectivity, checks, build graph, explicit refusals."""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.frontends.ghdl import GhdlFrontend
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)
pytestmark = pytest.mark.skipif(not GhdlFrontend.available(), reason="pyGHDL (libghdl) is not installed")


def build(design, tmp_path, name="vhdl_soc", edit=None):
    root = design(name)
    if edit:
        edit(root)
    db = tmp_path / "w" / "design.db"
    db.parent.mkdir(exist_ok=True)
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db, out.model


def client(root, db, tmp_path):
    return TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / "chg"))


def test_hierarchy_generics_and_generate_are_elaborated(design, tmp_path):
    _, _, m = build(design, tmp_path)
    paths = sorted(i.path for i in m.instances)
    assert paths == ["top", "top.g_arr[0].u_arr", "top.g_arr[1].u_arr", "top.g_if.u_wide", "top.u_hi", "top.u_lo"]
    assert {d.name: (d.kind.value, d.language.value) for d in m.definitions} == {
        "leaf": ("VHDL_ENTITY", "vhdl"), "top": ("VHDL_ENTITY", "vhdl")}
    top = next(i for i in m.instances if i.path == "top")
    assert top.parameter_values == {"n": "2", "wide": "True"}            # N comes from soc_pkg.N_LEAF
    width = {e.path: e.width for e in m.endpoints}
    assert width["top.d_in"] == 16 and width["top.u_lo.din"] == 8 and width["top.u_lo.r"] == 8
    assert width["top.u_lo.flag"] == 1


def test_generics_of_the_project_override_the_top(design, tmp_path):
    def edit(root):
        y = root / "project.yaml"
        y.write_text(y.read_text() + "parameters:\n  N: \"3\"\n  WIDE: \"false\"\n")

    _, _, m = build(design, tmp_path, edit=edit)
    paths = sorted(i.path for i in m.instances)
    assert [p for p in paths if "g_arr" in p] == [f"top.g_arr[{i}].u_arr" for i in range(3)]
    assert not any("g_if" in p for p in paths)                           # if-generate with WIDE=false


def test_connectivity_slices_constants_and_processes(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    t = c.get("/api/trace", params={"endpoint": "top.d_in", "direction": "loads", "depth": 6}).json()
    edges = {(e["source"], e["target"]) for e in t["edges"]}
    assert ("top.d_in", "top.u_lo.din") in edges and ("top.d_in", "top.u_hi.din") in edges
    lo = [e for e in t["edges"] if e["target"] == "top.u_lo.din"][0]
    hi = [e for e in t["edges"] if e["target"] == "top.u_hi.din"][0]
    assert (lo["source_lsb"], lo["width"]) == (0, 8) and (hi["source_lsb"], hi["width"]) == (8, 8)
    # the register behind the port, then the output, then the concatenation into q_out
    d = c.get("/api/trace", params={"endpoint": "top.q_out", "direction": "drivers", "depth": 8}).json()
    srcs = {e["source"] for e in d["edges"]}
    assert "top.u_hi.dout" in srcs and "top.u_lo.dout" in srcs
    assert "top.u_lo.r" in {e["source"] for e in d["edges"]} | {e["target"] for e in d["edges"]}


def test_checks_run_on_vhdl_without_false_multiple_drivers(design, tmp_path):
    root, db, m = build(design, tmp_path)
    ids = [f.check_id for f in m.check_findings]
    assert "CONN004" not in ids                      # a process / a conditional assignment is ONE driver
    assert ids.count("CONN002") == 8                 # the `open` outputs
    f = next(x for x in m.check_findings if x.check_id == "CONN002")
    assert f.file and f.file.endswith(".vhd") and f.line


def test_ghdl_errors_are_diagnostics_with_locations(design, tmp_path):
    def edit(root):
        f = root / "rtl/top.vhd"
        f.write_text(f.read_text().replace("en => go, sel => \"11\"", "sel => \"11\""))  # a mandatory input left out

    _, _, m = build(design, tmp_path, edit=edit)
    assert m.compilation.status.value == "failed"
    bad = [d for d in m.diagnostics if d.severity.value == "error"]
    assert bad and "must be connected" in bad[0].message and bad[0].region_id


def test_syntax_error_fails_the_compile(design, tmp_path):
    def edit(root):
        f = root / "rtl/leaf.vhd"
        f.write_text(f.read_text().replace("dout <= r;", "dout <= r"))

    _, _, m = build(design, tmp_path, edit=edit)
    assert m.compilation.status.value == "failed"


def test_build_graph_has_vhdl_dependencies(design, tmp_path):
    from socrtl.services.build_service import build_graph

    root, db, m = build(design, tmp_path)
    g = build_graph(load_project(root / "project.yaml"), m)
    by = {s.source_id: s.path.logical for s in g.sources}
    deps = {(by[d.source_id], by[d.target_id], d.kind.value) for d in g.dependencies}
    assert ("rtl/leaf.vhd", "rtl/soc_pkg.vhd", "IMPORTS_PACKAGE") in deps
    assert ("rtl/top.vhd", "rtl/soc_pkg.vhd", "IMPORTS_PACKAGE") in deps
    assert ("rtl/top.vhd", "rtl/leaf.vhd", "INSTANTIATES") in deps
    assert not [n for n in g.notes if "NOT IMPLEMENTED" in n]


def test_vhdl_ports_are_edited_other_operations_refused(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "connect", "source": "scan",
                                                       "destination": "top.u_hi.sel"}]}).json()
    assert p["status"] == "REJECTED"                       # already connected / unknown source: refused, not guessed
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "add_port", "module": "leaf", "name": "x",
                                                       "direction": "input"}]}).json()
    assert p["status"] == "VALIDATED", p.get("validation")
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "set_parameter", "instance": "top.u_hi",
                                                       "name": "W", "value": "4"}]}).json()
    assert p["status"] == "REJECTED"


def test_two_compiles_in_one_process(design, tmp_path):
    for i in range(2):
        _, _, m = build(design, tmp_path / f"r{i}" if False else tmp_path, name="vhdl_project")
        assert m.compilation.status.value == "ok"
        (tmp_path / "w" / "design.db").unlink()


def test_mixed_sv_top_elaborates_the_vhdl_entity_under_its_instance(design, tmp_path):
    root, db, m = build(design, tmp_path, name="mixed_sv_vhdl")
    assert m.compilation.status.value == "ok"
    kinds = {d.name: (d.kind.value, d.language.value) for d in m.definitions}
    assert kinds == {"mix_top": ("SV_MODULE", "systemverilog"), "sv_cnt": ("SV_MODULE", "systemverilog"),
                     "vleaf": ("VHDL_ENTITY", "vhdl")}
    vleaf = next(d for d in m.definitions if d.name == "vleaf")
    assert vleaf.region_id and next(r for r in m.regions if r.id == vleaf.region_id)      # points at the VHDL file
    assert not [x for x in m.check_findings if x.check_id == "CONN010"]
    c = client(root, db, tmp_path)
    t = c.get("/api/trace", params={"endpoint": "mix_top.cnt_w", "direction": "loads"}).json()
    assert ("mix_top.cnt_w", "mix_top.u_v.d") in {(e["source"], e["target"]) for e in t["edges"]}
    q = c.get("/api/trace", params={"endpoint": "mix_top.u_v.d", "direction": "loads"}).json()
    assert ("mix_top.u_v.d", "mix_top.u_v.q") in {(e["source"], e["target"]) for e in q["edges"]}     # q <= d inside the VHDL


def test_mixed_vhdl_top_elaborates_the_sv_module_under_it(design, tmp_path):
    def edit(root):
        (root / "rtl/vtop.vhd").write_text(
            "library ieee;\nuse ieee.std_logic_1164.all;\n"
            "entity vtop is\n  port (clk : in std_logic; q : out std_logic_vector(3 downto 0));\nend entity vtop;\n"
            "architecture rtl of vtop is\n"
            "  component sv_cnt is\n    port (clk : in std_logic; cnt : out std_logic_vector(3 downto 0));\n  end component;\n"
            "begin\n  u_c : sv_cnt port map (clk => clk, cnt => q);\nend architecture rtl;\n")
        y = root / "project.yaml"
        y.write_text(y.read_text().replace("top: mix_top", "top: vtop").replace("files: [rtl/vleaf.vhd]", "files: [rtl/vleaf.vhd, rtl/vtop.vhd]"))

    _, _, m = build(design, tmp_path, name="mixed_sv_vhdl", edit=edit)
    assert m.compilation.status.value == "ok"
    assert sorted(i.path for i in m.instances) == ["vtop", "vtop.u_c"]
    d = {x.name: (x.kind.value, x.language.value) for x in m.definitions}
    assert d["sv_cnt"] == ("SV_MODULE", "systemverilog")                     # elaborated by Slang, re-rooted at vtop.u_c
    assert not [f for f in m.check_findings if f.check_id == "CONN010"]


def test_vhdl_export_follows_package_order_and_validates(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    f = c.post("/api/filelist", json={"selection": ["top.u_lo"]}).json()
    assert [r["path"] for r in f["rows"]] == ["rtl/soc_pkg.vhd", "rtl/leaf.vhd"]        # the package first
    assert not any("mixed-language" in w for w in f["plan"]["warnings"])
    out = tmp_path / "published"
    run = c.post("/api/export/run", json={"mode": "SELECTION", "selection": ["top.u_lo"], "output_directory": str(out)}).json()
    assert run["plan"]["status"] == "COMPLETE", (run["plan"]["blockers"], run["validation"])
    assert run["validation"]["passed"] and (out / "rtl/leaf.vhd").is_file()


def test_vhdl_text_edit_is_validated_by_recompiling_with_ghdl(design, tmp_path):
    root, db, _ = build(design, tmp_path)
    c = client(root, db, tmp_path)
    f = c.get("/api/file", params={"rel_path": "rtl/leaf.vhd"}).json()
    assert f["language"] == "vhdl" and f["writable"]
    good = f["text"].replace("dout <= r;", "dout <= r;  -- reviewed")
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "edit_file", "file": "rtl/leaf.vhd", "new_text": good}]}).json()
    assert p["status"] == "VALIDATED", p.get("validation")
    bad = f["text"].replace("dout <= r;", "dout <= r_missing;")
    p = c.post("/api/edit/plan", json={"operations": [{"operation": "edit_file", "file": "rtl/leaf.vhd", "new_text": bad}]}).json()
    assert p["status"] == "FAILED" and any("r_missing" in x for x in (p["validation"]["new_errors"] + p["validation"]["semantic_failures"] + [s["detail"] for s in p["validation"]["stages"]]))


def test_a_case_on_a_slice_of_an_unconstrained_value_gets_a_rewrite_suggestion(tmp_path):
    """VHDL-93 rejects it (VHDL-2008 and commercial simulators accept it): the build says how to rewrite it."""
    from socrtl.frontends.base import CompileRequest, SourceSpec
    from socrtl.frontends.registry import create_frontend
    from socrtl.model.schema.enums import Language

    f = tmp_path / "p.vhd"
    f.write_text("library ieee;\nuse ieee.std_logic_1164.all;\npackage p is\n  function f(x : std_logic_vector) return integer;\n"
                 "end p;\npackage body p is\n  function f(x : std_logic_vector) return integer is\n  begin\n"
                 "    case x(1 downto 0) is\n      when \"00\" => return 0;\n      when others => return 1;\n    end case;\n"
                 "  end f;\nend p;\n", encoding="utf-8")
    req = CompileRequest(root_dir=tmp_path.as_posix(), top="p", sources=(SourceSpec(path=f.as_posix(), language=Language.VHDL),),
                         options={"std": "93c", "ghdl_options": ["-fsynopsys", "-fexplicit"]})
    diags = create_frontend("ghdl").compile(req).diagnostics
    assert any("not locally static" in d.message for d in diags)
    hint = next(d for d in diags if d.code == "ghdl-rewrite-hint")
    assert "line 9" in hint.message and "variable case_sel_9 : std_logic_vector(1 downto 0);" in hint.message
    assert "case_sel_9 := x(1 downto 0);" in hint.message
    assert any(d.code == "ghdl-synopsys-attributes" for d in diags)


COMPAT_VHD = """library ieee; use ieee.std_logic_1164.all;
package p is function f(e : std_logic_vector) return std_logic; end p;
package body p is
  --lint comment
  function f(e : std_logic_vector) return std_logic is
  begin
    case e(6 downto 0) is
      when "0000000" => return '1';
      when others => return '0';
    end case;
  end f;
end p;
library ieee; use ieee.std_logic_1164.all; use work.p.all;
entity t is port (a : in std_logic_vector(15 downto 0); y : out std_logic); end t;
architecture rtl of t is
  signal later_sig : std_logic;
begin
  later_sig <= f(a);
  y <= later_sig;
end rtl;
"""


@pytest.mark.parametrize("agreed", [False, True])
def test_vhdl93_case_select_rewrite_only_when_the_designer_agreed(tmp_path, agreed):
    """VHDL-93 'choice subtype is not locally static': option 1 = the designer rewrites the RTL (suggested); option 2 =
    project.yaml compat.vhdl_case_select_rewrite (the designer agreed): SoC Builder compiles a rewritten copy, the file on
    disk is unchanged, positions still point into it, and SoC Builder does not edit it."""
    import hashlib

    if not GhdlFrontend.available():
        pytest.skip("libghdl not available")
    (tmp_path / "t.vhd").write_text(COMPAT_VHD, encoding="utf-8")
    before = hashlib.sha256((tmp_path / "t.vhd").read_bytes()).hexdigest()
    (tmp_path / "project.yaml").write_text(
        "schema_version: '1.0'\nproject: {name: t, top: t}\ncompiler: {ghdl: {std: '93c'}}\n"
        + ("compat: {vhdl_case_select_rewrite: true, agreed_by: me}\n" if agreed else "")
        + "sources:\n  - {language: vhdl, files: [t.vhd]}\n", encoding="utf-8")
    with SnapshotStore(tmp_path / "d.db") as st:
        m = CompilationManager(st).compile_project(load_project(tmp_path / "project.yaml")).model
    codes = [d.code for d in m.diagnostics]
    assert hashlib.sha256((tmp_path / "t.vhd").read_bytes()).hexdigest() == before        # never changed on disk
    assert "ghdl-compat-plan" not in codes
    if not agreed:
        assert m.error_count == 1 and "ghdl-rewrite-hint" in codes and "ghdl-compat-rewrite" not in codes
        hint = next(d for d in m.diagnostics if d.code == "ghdl-option-hint")
        assert "option 2" in hint.message and "vhdl_case_select_rewrite" in hint.message
        return
    assert m.error_count == 0 and codes.count("ghdl-compat-rewrite") == 1
    note = next(d for d in m.diagnostics if d.code == "ghdl-compat-rewrite")
    assert "socb_case_sel_7 := e(6 downto 0)" in note.message and "unchanged" in note.message
    # positions after the rewritten lines still point into the file on disk
    text = (tmp_path / "t.vhd").read_bytes()
    sig = next(s for s in m.signals if s.name == "later_sig")
    r = next(x for x in m.regions if x.id == sig.region_id)
    assert text[r.start_byte:r.end_byte] == b"later_sig" and r.start_line == 16
    f = next(x for x in m.files if x.path.endswith("t.vhd"))
    assert f.bytes_match_compiler_text is False          # compiled from a copy: SoC Builder refuses to edit it


def test_app_asks_option_1_or_2_and_records_who_agreed(tmp_path, monkeypatch):
    import hashlib

    import yaml

    from socrtl.apps import desktop

    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    (tmp_path / "t.vhd").write_text(COMPAT_VHD, encoding="utf-8")
    before = hashlib.sha256((tmp_path / "t.vhd").read_bytes()).hexdigest()
    proj = tmp_path / "project.yaml"
    proj.write_text("schema_version: '1.0'\n# mine\nproject: {name: t, top: t}\ncompiler: {ghdl: {std: '93c'}}\n"
                    "sources:\n  - {language: vhdl, files: [t.vhd]}\n", encoding="utf-8")
    c = TestClient(create_app(None, None, app_mode=True))
    r = c.post("/api/app/open", json={"project": str(proj)}).json()
    cp = r["needs_compat"]
    assert r["compiled"] and cp["case_statements"] == ["t.vhd:7"] and "case_sel_7" in cp["suggestions"][0]
    again = c.post("/api/app/open", json={"project": str(proj)}).json()          # up to date: asked again
    assert not again["compiled"] and again["needs_compat"]["case_statements"] == ["t.vhd:7"]
    a = c.post("/api/app/compat", json={"project": str(proj)}).json()            # the designer agreed (option 2)
    text = proj.read_text(encoding="utf-8")
    assert "# mine" in text and desktop.CP_BEGIN in text and a["agreed_by"]
    data = yaml.safe_load(text)["compat"]
    assert data["vhdl_case_select_rewrite"] is True and data["agreed_by"] == a["agreed_by"] and data["agreed_at"]
    r = c.post("/api/app/open", json={"project": str(proj), "rebuild": True}).json()
    assert r["compiled"] and r["needs_compat"] is None
    s = c.get("/api/summary").json()
    assert s["compile_pass"] and s["counts"]["instances"] >= 1
    assert hashlib.sha256((tmp_path / "t.vhd").read_bytes()).hexdigest() == before
    c.post("/api/app/compat", json={"project": str(proj)})                         # again: one block, replaced
    assert proj.read_text(encoding="utf-8").count(desktop.CP_BEGIN) == 1


def test_the_compat_question_is_asked_as_soon_as_the_vhdl_step_finds_them(tmp_path, monkeypatch):
    """Not only after a finished build: a big design's later steps can run for a long time (or fail), and the designer
    must be able to choose option 1 / 2 meanwhile. The notice comes through the compile's own process too."""
    import threading

    from socrtl.apps import desktop

    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    (tmp_path / "t.vhd").write_text(COMPAT_VHD, encoding="utf-8")
    proj = tmp_path / "project.yaml"
    proj.write_text("schema_version: '1.0'\nproject: {name: t, top: t}\ncompiler: {ghdl: {std: '93c'}}\n"
                    "sources:\n  - {language: vhdl, files: [t.vhd]}\n", encoding="utf-8")
    for inprocess in ("1", ""):
        monkeypatch.setenv("SOCBUILDER_COMPILE_INPROCESS", inprocess)
        got: list[tuple[str, dict]] = []
        lines: list[str] = []
        desktop.compile_cancellable(proj, tmp_path / f"db{inprocess}" / "design.db", None, lines.append,
                                    threading.Event(), notice=lambda k, d: got.append((k, d)))
        assert [k for k, _ in got] == ["compat"], (inprocess, got)
        assert got[0][1]["case_statements"] == ["t.vhd:7"] and "case_sel_7" in got[0][1]["suggestions"][0]
    # the app keeps it in its progress: the Open dialog asks while the compile goes on
    monkeypatch.setenv("SOCBUILDER_COMPILE_INPROCESS", "1")
    c = TestClient(create_app(None, None, app_mode=True))
    c.post("/api/app/open", json={"project": str(proj), "rebuild": True})
    assert c.get("/api/app/progress").json()["needs_compat"]["case_statements"] == ["t.vhd:7"]
