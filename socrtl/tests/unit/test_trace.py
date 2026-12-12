"""ECR / RFQ traceability of applied changes (trace_service).

Recorded with each apply, required by project.yaml trace:, carried by recipes, amended without rewriting, in the
change record and in review reports."""

from __future__ import annotations

import json
from pathlib import Path
import warnings

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services import trace_service as TR
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

CONNECT = {"operation": "connect", "source": "soc_top.scan_mode", "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
           "strategy": "PROMOTE_THROUGH_PORTS"}
SIGNAL = {"operation": "add_signal", "module": "soc_top", "name": "dbg_trace", "width": 1}


def env(design, tmp_path, tag, trace=None):
    root = design("soc_v1")
    if trace is not None:
        pf = root / "project.yaml"
        pf.write_text(pf.read_text() + yaml.safe_dump({"trace": trace}))
    db = tmp_path / tag / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / tag / "chg"))


def test_check_rules():
    st = TR.TraceSettings(required=True)
    assert TR.parse_refs("ecr0001, ECR0002 ecr0001") == ["ECR0001", "ECR0002"]
    assert TR.check(st, "ECR0001", None)["refs"] == ["ECR0001"]
    assert TR.check(st, None, "lint cleanup, no request")["reason"] == "lint cleanup, no request"
    with pytest.raises(TR.TraceError, match="give the ECR number"):
        TR.check(st, None, "  ")
    with pytest.raises(TR.TraceError, match="ECR001 is not a request number"):
        TR.check(st, "ECR001", None)                                 # a typo is refused, not recorded
    assert TR.check(TR.TraceSettings(), None, None) is None          # not required: nothing to record
    assert TR.TraceSettings(links={"ECR": "https://jira/browse/{id}"}).link("ECR0007") == "https://jira/browse/ECR0007"



def test_tracker_links_and_full_urls_as_references():
    rm = "http://masl002.eda.renesas.com/issues/{n}"
    st = TR.TraceSettings(required=True, links={"RM": rm, "ECR": "https://jira.example/browse/{id}"})
    # a Redmine number by its prefix ({n} = what follows it); a pasted Redmine URL becomes that short form
    t = TR.check(st, "RM304108 http://masl002.eda.renesas.com/issues/304109", None)
    assert t["refs"] == ["RM304108", "RM304109"]
    assert st.link("RM304108") == "http://masl002.eda.renesas.com/issues/304108"
    # any other ticket link (SPO, a tracker not in links:) is kept as the URL and is its own link
    spo = "https://renesas.sharepoint.com/sites/x/Lists/ECR/DispForm.aspx?ID=7"
    assert TR.check(st, spo, None)["refs"] == [spo] and st.link(spo) == spo
    assert TR.check(TR.TraceSettings(required=True), spo, None)["refs"] == [spo]      # no links: needed for a URL
    assert TR.label(spo) == "renesas/DispForm.aspx?ID=7"
    # the pattern still catches typos of the numbers it defines, even with an ECR link
    with pytest.raises(TR.TraceError, match="ECR001"):
        TR.check(st, "ECR001", None)
    with pytest.raises(TR.TraceError, match="XY12"):
        TR.check(st, "XY12", None)


def test_apply_records_the_ecr_and_the_change_record_sums_it_up(design, tmp_path):
    root, db, c = env(design, tmp_path, "a", {"required": True, "links": {"ECR": "https://jira.example/browse/{id}"}})
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    r = c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True})
    assert r.status_code == 422 and "ECR" in r.json()["detail"]                 # required: refused, nothing written
    assert not (tmp_path / "a" / "chg" / p["plan_id"] / "applied.json").exists()
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True, "refs": "ECR12"}).status_code == 422
    r = c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True, "refs": ["ecr0001"]}).json()
    assert r["trace"]["refs"] == ["ECR0001"] and r["trace"]["by"]
    info = json.loads((tmp_path / "a" / "chg" / p["plan_id"] / "applied.json").read_text())
    assert info["trace"]["refs"] == ["ECR0001"]
    c.post("/api/recompile", json={})
    q = c.post("/api/edit/plan", json={"operations": [SIGNAL]}).json()
    r = c.post("/api/edit/apply", json={"plan_id": q["plan_id"], "confirm": True, "reason": "debug probe, no request"})
    assert r.status_code == 200 and r.json()["trace"]["refs"] == []
    rec = c.get("/api/ecr").json()
    assert rec["counts"] == {"change_sets": 2, "reverted": 0, "refs": 1, "without_ref": 1}
    g = {x["ref"]: x for x in rec["by_ref"]}
    assert g["ECR0001"]["link"] == "https://jira.example/browse/ECR0001" and "rtl/soc_top.sv" in g["ECR0001"]["files"]
    assert g["(no ECR)"]["change_sets"] == [q["plan_id"]]
    assert "ECR0001" in rec["files"]["rtl/soc_top.sv"]
    # history shows it; a wrong number is corrected by an amendment (the change set is not rewritten)
    h = {x["plan_id"]: x for x in c.get("/api/edit/history").json()}
    assert h[q["plan_id"]]["trace"]["reason"] == "debug probe, no request"
    a = c.post("/api/ecr/amend", json={"plan_id": q["plan_id"], "refs": "ECR0002"})
    assert a.status_code == 200
    assert json.loads((tmp_path / "a" / "chg" / q["plan_id"] / "applied.json").read_text())["trace"]["refs"] == []
    rec = c.get("/api/ecr", params={"ref": "ECR0002"}).json()
    assert [x["change_set"] for x in rec["rows"]] == [q["plan_id"]] and rec["rows"][0]["amended"]
    # "Write change record" writes the one change report: the change log, the diffs and the rest in report.html
    w = c.post("/api/ecr/report", json={}).json()
    html = Path(w["files"]["html"]).read_text()
    assert w["files"]["html"].endswith("/report.html") and Path(w["files"]["csv"]).name == "change-log.csv"
    assert Path(w["files"]["csv"]).is_file() and "ECR0001" in html and "ECR0002" in html
    assert "https://jira.example/browse/ECR0001" in html
    assert "id='by-ecr'" in html and "id='log'" in html and "id='files'" in html and "table class='d side'" in html
    assert "class='chip' data-f='ECR0001'" in html and "data-f='__none__'" not in html   # the ECR filter (all have one)
    assert w["counts"]["change_sets"] == 2
    # the review report: an ECR tag per change, a summary per ECR, and a report of one ECR only
    rv = c.post("/api/review", json={}).json()
    refs = {x["ref"] for x in rv["by_ref"]}
    assert {"ECR0001", "ECR0002"} <= refs
    soc = next(x for x in rv["files"] if x["path"] == "rtl/soc_top.sv")
    assert [ch["refs"] for ch in soc["changes"] if ch["by"] == "SoC Builder"] == [["ECR0001"], ["ECR0002"]]
    one = c.post("/api/review", json={"ref": "ECR0001"}).json()
    assert "changes_ecr0001_" in one["folder"] and {x["ref"] for x in one["by_ref"]} == {"ECR0001"}
    assert any("also contains" in n for n in one["notes"]) is False      # ECR0002 came after: not in between
    assert "ECR0002" not in "".join(ch.get("refs", [""])[0] for f in one["files"] for ch in f["changes"] if ch.get("refs"))


def test_a_recipe_carries_its_ecr_and_a_missing_one_stops_before_anything_is_applied(design, tmp_path):
    root, db, c = env(design, tmp_path, "r", {"required": True})
    (root / "recipes" / "rtl").mkdir(parents=True)
    f = root / "recipes" / "rtl" / "hook.yaml"
    f.write_text("name: hook\nsteps:\n  - title: connect scan_mode\n    operations:\n"
                 f"      - {yaml.safe_dump(CONNECT, default_flow_style=True).strip()}\n")
    r = c.post("/api/recipes/hook/run", json={})
    assert r.status_code == 422 and "ECR" in r.json()["detail"]
    assert not list((tmp_path / "r" / "chg").glob("*/applied.json"))
    f.write_text("name: hook\nrefs: ECR0042\nsteps:\n  - title: connect scan_mode\n    operations:\n"
                 f"      - {yaml.safe_dump(CONNECT, default_flow_style=True).strip()}\n")
    run = c.post("/api/recipes/hook/run", json={}).json()
    assert run["applied"] == 1 and "[ECR0042]" in run["last_run"]
    rec = c.get("/api/ecr").json()
    assert rec["rows"][0]["refs"] == ["ECR0042"] and rec["rows"][0]["recipe"] == "hook"
    # a recipe saved from applied changes keeps their ECR per step (the same request on the next delivery)
    saved = c.post("/api/recipes", json={"name": "again", "plan_ids": [rec["rows"][0]["change_set"]]}).json()
    assert saved["steps"][0]["refs"] == ["ECR0042"]
    assert "ECR0042" in (root / "recipes" / "rtl" / "again.yaml").read_text()


def test_cli_apply_ref_and_trace(design, tmp_path, monkeypatch):
    from socrtl.apps.cli.main import app

    root, db, c = env(design, tmp_path, "c", {"required": True})
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    chg = tmp_path / "c" / "chg" / p["plan_id"]
    run = CliRunner().invoke
    r = run(app, ["apply", str(chg), "--yes", "--project-root", str(root), "--db", str(db)])
    assert r.exit_code == 2 and "ECR" in r.output
    r = run(app, ["apply", str(chg), "--yes", "--project-root", str(root), "--db", str(db), "--ref", "ECR0003"])
    assert r.exit_code == 0, r.output
    assert "recorded: ECR0003" in r.output
    r = run(app, ["ecr", "--db", str(db), "--project", str(root / "project.yaml"), "--changes", str(tmp_path / "c" / "chg"),
                  "--write"])
    assert r.exit_code == 0, r.output
    assert "ECR0003" in r.output and next((root / "reports" / "changes").glob("changes_*/change-log.csv")).is_file()
    r = run(app, ["ecr", "amend", str(chg), "--ref", "ECR0004", "--db", str(db), "--project", str(root / "project.yaml")])
    assert r.exit_code == 0, r.output
    assert TR.effective(chg, json.loads((chg / "applied.json").read_text()))["refs"] == ["ECR0004"]


def test_an_ecr_is_shown_by_its_number_and_points_to_its_ticket(design, tmp_path):
    ticket = "http://masl002.eda.renesas.com/issues/304108"
    st = TR.TraceSettings(required=True)
    for written in (f"ECR0001={ticket}", f"[ECR0001]({ticket})", f"ECR0001 {ticket}", {"ECR0001": ticket}):
        t = TR.check(st, written, None)
        assert t["refs"] == ["ECR0001"] and t["urls"] == {"ECR0001": ticket}, written
    assert TR.format_refs(["ECR0001", "ECR0002"], {"ECR0001": ticket}) == [f"ECR0001={ticket}", "ECR0002"]
    root, db, c = env(design, tmp_path, "l", {"required": True})
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True, "refs": f"ECR0001={ticket}"}).status_code == 200
    c.post("/api/recompile", json={})
    q = c.post("/api/edit/plan", json={"operations": [SIGNAL]}).json()
    assert c.post("/api/edit/apply", json={"plan_id": q["plan_id"], "confirm": True, "refs": "ECR0001"}).status_code == 200
    rec = c.get("/api/ecr").json()
    g = {x["ref"]: x for x in rec["by_ref"]}
    assert list(g) == ["ECR0001"] and g["ECR0001"]["link"] == ticket and rec["links"] == {"ECR0001": ticket}
    rv = c.post("/api/review", json={}).json()
    assert {x["ref"]: x["link"] for x in rv["by_ref"]}["ECR0001"] == ticket
    html = (root / "reports" / "changes" / rv["folder"].rsplit("/", 1)[1] / "report.html").read_text()
    assert f"href='{ticket}'" in html and ">ECR0001</a>" in html              # the number shown, the ticket linked
    # a recipe saved from these changes keeps the number with its link
    saved = c.post("/api/recipes", json={"name": "keep", "plan_ids": [p["plan_id"]]}).json()
    assert saved["steps"][0]["refs"] == [f"ECR0001={ticket}"]


def test_filter_by_one_or_more_ecrs(design, tmp_path):
    from socrtl.services.trace_service import matches, ref_filter

    assert ref_filter("ECR0001, ecr0002") == ({"ECR0001", "ECR0002"}, False)
    assert ref_filter(["ECR0001", "(no ECR)"]) == ({"ECR0001"}, True) and ref_filter("none") == (set(), True)
    assert matches([], set(), True) and not matches(["ECR0003"], {"ECR0001"}, True)
    root, db, c = env(design, tmp_path, "m", {"links": {}})
    ids = []
    for op, refs in ((CONNECT, "ECR0001"), (SIGNAL, "")):
        p = c.post("/api/edit/plan", json={"operations": [op]}).json()
        body = {"plan_id": p["plan_id"], "confirm": True, **({"refs": refs} if refs else {"reason": "probe"})}
        assert c.post("/api/edit/apply", json=body).status_code == 200
        c.post("/api/recompile", json={})
        ids.append(p["plan_id"])
    both = c.get("/api/ecr", params={"ref": "ECR0001, (no ECR)"}).json()
    assert sorted(x["change_set"] for x in both["rows"]) == sorted(ids) and both["filter"] == "ECR0001, (no ECR)"
    assert [x["change_set"] for x in c.get("/api/ecr", params={"ref": "ECR0001"}).json()["rows"]] == [ids[0]]
    w = c.post("/api/ecr/report", json={"ref": "ECR0001"}).json()
    assert "changes_ecr0001_" in w["files"]["folder"]                         # its own folder: never replaces another
    assert [x["change_set"] for x in yaml.safe_load(Path(w["files"]["yaml"]).read_text())["record"]["change_log"]] == [ids[0]]
    rv = c.post("/api/review", json={"ref": "ECR0001, (no ECR)"}).json()
    assert {x["ref"] for x in rv["by_ref"]} == {"ECR0001", "(no ECR)"}
