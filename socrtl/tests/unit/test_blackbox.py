"""Missing RTL: listed files that do not exist are skipped and undefined modules are kept as black boxes - only when
project.yaml says so (blackbox:), which the app writes after the user confirmed. Reported in the compile log and the
activity log."""

from __future__ import annotations

from pathlib import Path

import pytest

TOP = """module top(input logic clk, input logic [7:0] a, output logic [3:0] y);
  logic [3:0] w;
  ip_missing #(.W(8)) u_ip (.clk(clk), .din(a), .dout(w), .nc());
  ip_pos u_pos (clk, a[3:0]);
  assign y = w;
endmodule
"""


@pytest.fixture()
def design(tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    root = tmp_path / "bbt"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "top.sv").write_text(TOP, encoding="utf-8")
    (root / "project.yaml").write_text(
        "schema_version: '1.0'\n# my comment stays\nproject: {name: bbt, top: top}\nsources:\n"
        "  - language: systemverilog\n    files: [rtl/top.sv, rtl/gone.sv]\n", encoding="utf-8")
    return root / "project.yaml"


def _compile(proj: Path, db: Path):
    from socrtl.model.persistence import SnapshotStore
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.project_service import load_project

    with SnapshotStore(db) as st:
        return CompilationManager(st).compile_project(load_project(proj)).model


def test_missing_files_and_undefined_modules_only_with_blackbox_entries(design, tmp_path):
    from socrtl.apps import desktop
    from socrtl.model.schema import DefinitionKind
    from socrtl.services.project_service import MissingSourcesError, load_project

    with pytest.raises(MissingSourcesError) as exc:
        load_project(design)
    assert exc.value.missing == [str((design.parent / "rtl" / "gone.sv").resolve())]

    desktop.add_blackboxes(design, [], exc.value.missing)
    text = design.read_text(encoding="utf-8")
    assert "# my comment stays" in text and desktop.BB_BEGIN in text and '"rtl/gone.sv"' in text
    p = load_project(design)
    assert [s.path.name for s in p.sources] == ["top.sv"] and any("skipped missing file" in n for n in p.notes)

    m = _compile(design, tmp_path / "a.db")                     # undefined modules: still an error
    assert m.error_count == 2 and all("UnknownModule" in d.code for d in m.diagnostics if d.severity.value == "error")

    desktop.add_blackboxes(design, ["ip_missing", "ip_pos"], [])
    desktop.add_blackboxes(design, ["ip_pos"], [])               # merged, not duplicated; one block
    text = design.read_text(encoding="utf-8")
    assert text.count(desktop.BB_BEGIN) == 1 and text.count('"ip_pos"') == 1 and '"rtl/gone.sv"' in text

    m = _compile(design, tmp_path / "b.db")
    assert m.error_count == 0
    boxes = {d.name: d for d in m.definitions if d.kind == DefinitionKind.BLACKBOX}
    assert set(boxes) == {"ip_missing", "ip_pos"}
    assert [p.name for p in m.ports if p.definition_id == boxes["ip_missing"].id] == ["clk", "din", "dout", "nc"]
    assert [p.name for p in m.ports if p.definition_id == boxes["ip_pos"].id] == ["p0", "p1"]
    u_ip = next(i for i in m.instances if i.path == "top.u_ip")
    assert u_ip.definition_id == boxes["ip_missing"].id
    # the net driven only by the black box is not reported as undriven; each black box is a CONN010 finding
    assert {f.check_id for f in m.check_findings} == {"CONN010"}
    assert sum(1 for d in m.diagnostics if d.code == "blackbox") == 2

    # a black box that is no longer needed is said, and another undefined module is still an error
    (design.parent / "rtl" / "top.sv").write_text(TOP.replace("ip_pos u_pos", "other_ip u_pos"), encoding="utf-8")
    m = _compile(design, tmp_path / "c.db")
    assert any(d.code == "blackbox-not-needed" and "ip_pos" in d.message for d in m.diagnostics)
    assert any("other_ip" in d.message and d.severity.value == "error" for d in m.diagnostics)


def test_a_blackbox_section_written_by_the_user_is_not_rewritten(design):
    from socrtl.apps import desktop

    design.write_text(design.read_text(encoding="utf-8") + "blackbox:\n  modules: [x]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="add these there"):
        desktop.add_blackboxes(design, ["y"], [])


def test_app_asks_then_blackboxes_and_logs_it(design, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api.app import create_app

    c = TestClient(create_app(None, None, None, None, app_mode=True))
    r = c.post("/api/app/open", json={"project": str(design)}).json()      # a file is missing: asked, nothing compiled
    assert not r["compiled"] and r["needs_blackbox"]["missing_files"][0].endswith("gone.sv")
    assert c.get("/api/app/state").json()["current"] is None

    assert c.post("/api/app/blackbox", json={"project": str(design), "missing_files": r["needs_blackbox"]["missing_files"]}).status_code == 200
    r = c.post("/api/app/open", json={"project": str(design), "rebuild": True}).json()
    mods = r["needs_blackbox"]["modules"]                                    # now: the undefined modules, with where
    assert r["compiled"] and [m["name"] for m in mods] == ["ip_missing", "ip_pos"]
    assert mods[0]["used_at"] == ["rtl/top.sv:3"]
    assert r["needs_blackbox"]["other_errors"] == {"count": 0, "first": []}
    # opened again, up to date: the same offer (the build still failed on them)
    again = c.post("/api/app/open", json={"project": str(design)}).json()
    assert not again["compiled"] and [m["name"] for m in again["needs_blackbox"]["modules"]] == ["ip_missing", "ip_pos"]

    assert c.post("/api/app/blackbox", json={"project": str(design), "modules": [m["name"] for m in mods]}).status_code == 200
    r = c.post("/api/app/open", json={"project": str(design), "rebuild": True}).json()
    assert r["compiled"] and r["needs_blackbox"] is None
    assert c.get("/api/summary").json()["project"] == "bbt"

    log = Path(r["log"]).read_text(encoding="utf-8")                         # the compile log names them
    assert "Black boxes (2;" in log and "ip_missing" in log and "skipped missing file" in log
    act = (design.parent / "logs" / "socbuilder.log").read_text(encoding="utf-8")
    assert "black boxes added" in act and "missing file rtl/gone.sv" in act and "module ip_missing" in act
    assert "compiled project.yaml" in act and f"opened {design.resolve()}" in act


def test_blackboxes_are_offered_also_when_other_errors_remain(design, tmp_path):
    """One VHDL file GHDL cannot analyse must not hide the offer: the other errors are listed next to it."""
    from socrtl.apps import desktop

    top = design.parent / "rtl" / "top.sv"
    top.write_text(TOP.replace("  assign y = w;", "  assign y = w;\n  assign w = no_such_signal;"), encoding="utf-8")
    desktop.add_blackboxes(design, [], ["rtl/gone.sv"])
    db = tmp_path / "o.db"
    desktop.compile_into(design, db, say=lambda *_: None)
    bb = desktop.blackbox_candidates(db)
    assert bb and [m["name"] for m in bb["modules"]] == ["ip_missing", "ip_pos"]
    assert bb["other_errors"]["count"] >= 1 and bb["other_errors"]["first"]
