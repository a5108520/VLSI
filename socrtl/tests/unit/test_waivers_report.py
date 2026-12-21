"""Error reports that are easy to use and check: explanations, waivers (file, CLI, REST), summary, HTML / CSV export."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api.app import create_app
from socrtl.apps.cli.main import app as cli
from socrtl.model.persistence import SnapshotStore
from socrtl.services.check_service import registered_checks
from socrtl.services.check_service.explain import WHY_FIX, about
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project
from socrtl.services.query_service import QueryService
from socrtl.services import report_service as R
from socrtl.services import waiver_service as W

SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"
GPU = "soc_top.u_cluster.u_accel.u_gpu"


@pytest.fixture()
def design(tmp_path, monkeypatch):
    monkeypatch.delenv("SOCBUILDER_WAIVERS", raising=False)
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl", "waivers.yaml"))
    db = tmp_path / "design.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db


def model_of(db):
    with SnapshotStore(db) as st:
        return QueryService.from_store(st, st.latest_snapshot_id()).model


def test_every_check_is_explained():
    for cid in registered_checks():
        a = about(cid)
        assert cid in WHY_FIX and a["why"] and a["fix"] and a["what"], cid
    assert "no connected expression" in about("CONN001")["what"]          # the check's own documentation


def test_waiver_file_validation(tmp_path):
    f = tmp_path / "waivers.yaml"
    assert W.load(f) == []                                                    # no file: no waivers
    for text, msg in (("waivers:\n  - check: CONN007\n", "'reason' is required"),
                      ("waivers:\n  - reason: x\n", "'check' is required"),
                      ("waivers:\n  - {check: CONN007, reason: x, colour: red}\n", "unknown key"),
                      ("waivers:\n  - {check: CONN007, reason: x, until: soon}\n", "YYYY-MM-DD"),
                      ("waivers:\n  - {check: 're:(', reason: x}\n", "regular expression"),
                      ("waivers: [\n", "not valid YAML")):
        f.write_text(text)
        with pytest.raises(W.WaiverError, match=msg):
            W.load(f)


def test_waivers_scope_fingerprint_expiry_and_stale(design):
    root, db = design
    m = model_of(db)
    by_check = {f.check_id: f for f in m.check_findings}
    f1 = by_check["CONN001"]
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    ws = [W._make(0, {"check": "CONN007", "where": "soc_top.**", "reason": "tie-offs"}),
          W._make(1, {"check": "re:^CONN00[13]$", "fingerprint": f1.fingerprint, "reason": "one finding"}),
          W._make(2, {"check": "CONN005", "where": "soc_top.u_nowhere", "reason": "stale"}),
          W._make(3, {"check": "CONN003", "reason": "expired", "until": yesterday})]
    ap = W.apply(m.check_findings, ws)
    waived = {(f.check_id, w.index) for f, w in ap.waived}
    assert ("CONN001", 1) in waived and {c for c, _ in waived} == {"CONN001", "CONN007"}
    assert [w.index for w in ap.stale] == [2] and [w.index for w in ap.expired] == [3]
    assert {f.check_id for f in ap.active} == {"CONN003", "CONN005"}         # expired waiver not applied


def test_cli_waive_check_summary_and_exports(design, tmp_path):
    root, db = design
    r = CliRunner()
    out = r.invoke(cli, ["check", "--db", str(db), "--summary"])
    assert out.exit_code == 1 and "CONN007  note" in out.output and "5 finding(s): 3 error, 2 note" in out.output
    bad = r.invoke(cli, ["waive", "CONN007", "--where", "soc_top.u_nowhere", "--reason", "x", "--db", str(db)])
    assert bad.exit_code == 2 and "covers no finding" in bad.output
    nor = r.invoke(cli, ["waive", "CONN007", "--reason", "", "--db", str(db)])
    assert nor.exit_code == 2 and "reason" in nor.output
    dry = r.invoke(cli, ["waive", "CONN007", "--reason", "tie-offs", "--db", str(db), "--dry-run"])
    assert dry.exit_code == 0 and "would waive 2" in dry.output and not (root / "waivers" / "waivers.yaml").exists()
    ok = r.invoke(cli, ["waive", "CONN007", "--where", "soc_top.**", "--reason", "tie-offs by design", "--by", "rev",
                        "--db", str(db)])
    assert ok.exit_code == 0 and "waived 2 finding(s)" in ok.output
    assert W.load(root / "waivers" / "waivers.yaml")[0].reason == "tie-offs by design"   # new waivers: <project>/waivers/
    assert not (root / "waivers.yaml").exists()
    s = r.invoke(cli, ["check", "--db", str(db), "--summary"])
    assert "3 finding(s): 3 error; 2 waived" in s.output and "CONN007  note          0      2" in s.output
    # waive the errors too: check passes (exit 0) - waived findings do not fail CI
    for cid in ("CONN001", "CONN003", "CONN005"):
        assert r.invoke(cli, ["waive", cid, "--reason", "known", "--db", str(db)]).exit_code == 0
    t = r.invoke(cli, ["check", "--db", str(db)])
    assert t.exit_code == 0 and "0 finding(s): none; 5 waived" in t.output
    sw = r.invoke(cli, ["check", "--db", str(db), "--show-waived"])
    assert sw.output.count("[WAIVED]") == 5 and "waived   : tie-offs by design" in sw.output
    j = json.loads(r.invoke(cli, ["check", "--db", str(db), "--json", "--show-waived"]).output)
    assert all(x["waived"] for x in j) and j[0]["waiver"]["reason"]
    # exports
    html = tmp_path / "r.html"
    e = r.invoke(cli, ["check", "--db", str(db), "--format", "html", "--out", str(html)])
    assert e.exit_code == 0 and "report written" in e.output
    h = html.read_text("utf-8")
    assert "Summary by check" in h and "tie-offs by design" in h and "scan_mode" in h and "<pre>" in h
    c = list(csv.DictReader(io.StringIO(r.invoke(cli, ["check", "--db", str(db), "--format", "csv"]).output)))
    assert len(c) == 5 and set(R.CSV_COLUMNS) <= set(c[0]) and {x["waived"] for x in c} == {"yes"}


def test_malformed_waivers_file_is_refused(design):
    root, db = design
    (root / "waivers.yaml").write_text("waivers:\n  - check: CONN007\n")
    out = CliRunner().invoke(cli, ["check", "--db", str(db)])
    assert out.exit_code == 2 and "'reason' is required" in out.output


def test_report_excerpt_marks_changed_files(design):
    root, db = design
    m = model_of(db)
    f = next(x for x in m.check_findings if x.check_id == "CONN001")
    x = R.excerpt(m, f.file, f.line)
    assert not x["stale"] and any(hl and "scan_mode" in txt for _, txt, hl in x["lines"])
    p = root / f.file
    p.write_text(p.read_text() + "\n// edited\n")
    assert R.excerpt(m, f.file, f.line)["stale"]


def test_api_waivers_findings_summary_report(design):
    root, db = design
    c = TestClient(create_app(db, root / "project.yaml"))
    assert c.get("/api/summary").json()["issues"]["note"] == 2
    pins0 = {p["name"]: p for n in c.get("/api/graph", params={"scope": "soc_top.u_cluster.u_accel", "detail": True}).json()["nodes"]
             if n["id"] == GPU for p in n["pins"]}
    assert pins0["tie_lo"]["issue"] == "note"
    assert all(not f["waived"] for f in c.get("/api/findings").json())
    assert any(x["check"] == "CONN005" and x["fix"] for x in c.get("/api/checks").json())
    assert c.post("/api/waivers", json={"check": "CONN007", "reason": ""}).status_code == 422
    assert c.post("/api/waivers", json={"check": "CONN007", "where": "soc_top.zz", "reason": "x"}).status_code == 422
    r = c.post("/api/waivers", json={"check": "CONN007", "reason": "tie-offs", "by": "gui"})
    assert r.status_code == 200 and r.json()["covered"] == 2 and r.json()["waivers"][0]["covers"] == 2
    s = c.get("/api/summary").json()
    assert s["issues"]["note"] == 0 and s["waived"] == 2
    fs = c.get("/api/findings").json()
    assert sum(f["waived"] for f in fs) == 2 and len(c.get("/api/findings?waived=false").json()) == 3
    # schematic colours follow: the waived CONN007 pin no longer carries an issue, the CONN001 pin still does
    pins = {p["name"]: p for n in c.get("/api/graph", params={"scope": "soc_top.u_cluster.u_accel", "detail": True}).json()["nodes"]
            if n["id"] == GPU for p in n["pins"]}
    assert pins["tie_lo"]["issue"] is None and pins["scan_mode"]["issue"] == "error"
    rep = c.get("/api/report?format=html")
    assert rep.status_code == 200 and "attachment" in rep.headers["content-disposition"] and "tie-offs" in rep.text
    assert c.get("/api/report?format=csv").text.startswith("severity,check_id")
    assert c.get("/api/report?format=pdf").status_code == 422
    dup = c.post("/api/waivers", json={"check": "CONN007", "reason": "again"})          # nothing new to waive
    assert dup.status_code == 422 and "already waived" in dup.json()["detail"]
    nxt = c.post("/api/waivers", json={"check": "CONN001", "reason": "known open input"})  # a second waiver right after the first
    assert nxt.status_code == 200 and c.get("/api/summary").json()["waived"] == 2 + nxt.json()["covered"]
    assert c.post("/api/waivers", json={"check": "CONN001", "reason": "x"}).status_code == 422
    (root / "waivers" / "waivers.yaml").write_text("waivers: 3\n")   # the API created waivers/waivers.yaml: it wins over a legacy root file
    w = c.get("/api/waivers").json()
    assert "must be a list" in w["error"] and c.get("/api/summary").json()["issues"]["note"] == 2


def test_project_yaml_lists_waiver_files(design):
    """project.yaml `waivers:` names more files (any folder, merged in order with waivers/waivers.yaml); a bad one is reported."""
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    root, db = design
    (root / "team").mkdir()
    (root / "team" / "w.yaml").write_text("waivers:\n  - check: CONN007\n    reason: from the team file\n", encoding="utf-8")
    pf = root / "project.yaml"
    pf.write_text(pf.read_text(encoding="utf-8") + "\nwaivers:\n  - team/w.yaml\n", encoding="utf-8")
    c = TestClient(create_app(db, project=pf))
    w = c.get("/api/waivers").json()
    assert w["error"] is None and [Path(f).name for f in w["files"]] == ["w.yaml"], w
    assert w["waivers"][0]["reason"] == "from the team file" and w["waivers"][0]["covers"] == 2
    assert c.get("/api/summary").json()["waived"] == 2
    # a listed file that is missing is an error naming it, never silently ignored
    pf.write_text(pf.read_text(encoding="utf-8").replace("team/w.yaml", "team/gone.yaml"), encoding="utf-8")
    w = c.get("/api/waivers").json()
    assert w["error"] and "gone.yaml" in w["error"]


def test_rest_add_waiver_file_lists_it_in_project_yaml(design):
    root, db = design
    c = TestClient(create_app(db, project=root / "project.yaml"))
    before = (root / "project.yaml").read_text(encoding="utf-8")
    (root / "team").mkdir()
    (root / "team" / "w.yaml").write_text("waivers:\n  - {check: CONN007, reason: tie-offs are intended}\n", encoding="utf-8")
    (root / "team" / "bad.yaml").write_text("waivers: 3\n", encoding="utf-8")
    assert c.post("/api/waivers/files", json={"path": ""}).status_code == 422
    assert c.post("/api/waivers/files", json={"path": "team/gone.yaml"}).status_code == 422       # missing
    assert c.post("/api/waivers/files", json={"path": "team/bad.yaml"}).status_code == 422        # malformed: not added
    assert (root / "project.yaml").read_text(encoding="utf-8") == before
    r = c.post("/api/waivers/files", json={"path": "team/w.yaml"})
    assert r.status_code == 200 and r.json()["added"] == "team/w.yaml"
    after = (root / "project.yaml").read_text(encoding="utf-8")
    assert after.startswith(before.rstrip("\r\n")) and "waivers:" in after and "team/w.yaml" in after
    assert any(str(f).replace("\\", "/").endswith("team/w.yaml") for f in r.json()["files"])
    assert c.post("/api/waivers/files", json={"path": "team/w.yaml"}).status_code == 409           # already listed