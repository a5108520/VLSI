"""The design dossier (dashboard, boundary I/O in the IO Studio format, sections) and the output run folders."""

from __future__ import annotations

import datetime as dt

from socrtl.services import outputs as OUT
from socrtl.services.export_service.dossier import render_dossier

from .test_export import soc  # noqa: F401  (fixture: a compiled design)

BAD = ("Traceback", "not a valid closure", "filelist not available", "change report could not")


def _top(m):
    return next(i for i in m.instances if i.is_top)


def test_dossier_whole_design_has_dashboard_and_sections(soc):  # noqa: F811
    _root, _proj, m, _g = soc
    h = render_dossier(m)
    for part in ('class="navy"', "rule-clean", 'class="hero"', "Design size by block", "Findings by severity",
                 "Boundary I/O profile", 'id="sec-io"', 'id="sec-chk"', 'id="sec-hier"', "<!doctype html>"):
        assert part in h, part
    assert not any(b in h for b in BAD)


def test_dossier_io_section_is_in_the_io_format_and_scope_only(soc):  # noqa: F811
    _root, _proj, m, _g = soc
    gpu = next(i for i in m.instances if i.path.endswith("u_gpu"))
    h = render_dossier(m, scope=gpu.path)
    assert "<th>ATTR</th>" in h and "<th>PORT</th>" in h and 'id="iofile"' in h
    text = h.split('id="iofile">', 1)[1].split("</pre>", 1)[0]
    assert "!ATTR" in text
    ports = {p.name for p in m.ports if p.definition_id == gpu.definition_id}
    rows = [ln.split()[1].split("[")[0] for ln in text.splitlines() if ln and ln[0] not in "#!"]
    assert rows and set(rows) <= ports                      # only the scope's own ports, no submodule pins
    assert "Connects to" not in h                           # the old plain table is gone when IO Studio answers


def test_dossier_shows_a_port_missing_from_a_saved_io_state(soc, monkeypatch):  # noqa: F811
    from socrtl.iostudio import studio as S
    from socrtl.services import io_service as IO

    _root, _proj, m, _g = soc
    gpu = next(i for i in m.instances if i.path.endswith("u_gpu"))
    st = S.generate(m, [gpu.path])
    gone = st["rows"].pop(0)["port"]                                   # a port added after the state was saved
    monkeypatch.setattr(IO, "load_state", lambda pf, module: st)
    h = render_dossier(m, scope=gpu.path)
    assert "new in the RTL" in h and gone.split("[")[0] in h

def test_dossier_changes_fall_back_without_a_report(soc):  # noqa: F811
    _root, _proj, m, _g = soc
    h = render_dossier(m, scope=_top(m).path, review=None, change_report_html=None)
    assert 'id="sec-chg"' in h and "No change / review record" in h


def test_dossier_embeds_the_change_report_page(soc):  # noqa: F811
    _root, _proj, m, _g = soc
    h = render_dossier(m, change_report_html="<html><body>REPORT</body></html>",
                       review={"summary": {"files": 2, "by_socbuilder": 1, "outside_socbuilder": 1,
                                           "added_lines": 3, "removed_lines": 1},
                               "files": [{"path": "rtl/a.sv", "added": 3, "removed": 1}]})
    assert "<iframe" in h and "REPORT" in h and "rtl/a.sv" in h  # the page itself + the change rank card


def test_output_runs_are_unique_and_recorded(tmp_path):
    now = dt.datetime(2026, 12, 18, 10, 0)
    a = OUT.new_run(tmp_path, "u_gpu", now=now)
    b = OUT.new_run(tmp_path, "u_gpu", now=now)
    assert a.name == "out_u_gpu_2026-12-18_1000" and b.name == a.name + "_2"
    f = OUT.part(a, "dossier") / "dossier_u_gpu.html"
    f.parent.mkdir(parents=True)
    f.write_text("x")
    OUT.record(a, "dossier", f, "u_gpu")
    assert OUT.load(a)["outputs"][0]["path"] == "dossier/dossier_u_gpu.html"
    assert (a / "README.txt").is_file() and (tmp_path / "out" / "index.html").is_file()
    assert OUT.latest(tmp_path / "out", "dossier") == a


def test_output_root_follows_the_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_OUTPUT_DIR", raising=False)
    assert OUT.root(tmp_path) == tmp_path / "out"
    monkeypatch.setenv("SOCBUILDER_OUTPUT_DIR", str(tmp_path / "scratch"))
    assert OUT.root(tmp_path) == tmp_path / "scratch"
    assert OUT.root(tmp_path, "rel") == tmp_path / "rel"    # an explicit setting wins