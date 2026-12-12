"""Review reports: every change since the baseline build, each labelled by SoC Builder or outside SoC Builder."""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services import recipe_service as RS
from socrtl.services import review_service as RV
from socrtl.services import snapshot_service as SS
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

CONNECT = {"operation": "connect", "source": "soc_top.scan_mode", "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
           "strategy": "PROMOTE_THROUGH_PORTS"}
NAME = re.compile(r"^changes_[a-z0-9._+-]+_\d{4}-\d{2}-\d{2}_\d{4}(_\d+)?$")


def edit(f: Path, old: str, new: str) -> None:
    """Change the file's bytes (keeps its line endings, unlike write_text on Windows)."""
    data = f.read_bytes()
    f.write_bytes(data.replace(old.encode(), new.encode(), 1) if old else data + new.encode())


def env(design, tmp_path, tag, keep=False):
    root = design("soc_v1")
    if keep:
        pf = root / "project.yaml"
        pf.write_text(pf.read_text() + "review:\n  keep_sources: true\n")
    db = tmp_path / tag / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, db, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / tag / "chg"))


def test_changes_by_socbuilder_and_outside_it_are_labelled_per_file(design, tmp_path):
    root, db, c = env(design, tmp_path, "a")
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    soc = root / "rtl" / "soc_top.sv"
    assert "scan_mode" in soc.read_text()
    edit(soc, "", "// fixed by hand\n")                     # outside, after the change set
    cpu = root / "rtl" / "cpu.sv"
    edit(cpu, "module cpu", "// reviewed\nmodule cpu")   # outside only, no copy kept
    r = c.post("/api/review", json={"title": "Scan hookup + fixes"}).json()
    folder = root / "reports" / "changes" / r["folder"].rsplit("/", 1)[1]
    assert folder.is_dir() and NAME.match(folder.name) and "scan-hookup-fixes" in folder.name
    files = {f["path"]: f for f in r["files"]}
    assert set(files) >= {"rtl/soc_top.sv", "rtl/cpu.sv"}
    s = files["rtl/soc_top.sv"]
    assert [ch["by"] for ch in s["changes"]] == ["SoC Builder", "outside SoC Builder"]
    assert s["changes"][0]["change_set"] == p["plan_id"] and s["changes"][0]["validated"] is True
    assert s["diff"] == "full"                                               # the baseline text came from the backup
    assert files["rtl/cpu.sv"]["source"] == "outside SoC Builder"
    assert files["rtl/cpu.sv"]["diff"].startswith("current text only")       # no git, no kept copy
    assert r["summary"]["by_socbuilder"] >= 1 and r["summary"]["outside_socbuilder"] == 2
    patch = (folder / "changes.patch").read_text()
    assert "#   by SoC Builder: " in patch and "#   outside SoC Builder: edited after the last SoC Builder change" in patch
    assert "+// fixed by hand" in patch and "--- a/rtl/soc_top.sv" in patch
    assert (folder / "before" / "rtl" / "soc_top.sv").is_file() and (folder / "after" / "rtl" / "cpu.sv").is_file()
    assert not (folder / "before" / "rtl" / "cpu.sv").exists()
    html = (folder / "report.html").read_text()
    assert "Scan hookup + fixes" in html and "outside SoC Builder" in html and "table class='d side'" in html
    assert "id='log'" in html and p["plan_id"] in html                       # the change log is in the same page
    assert "data-f='__outside__'" in html                                    # outside edits can be filtered too
    data = yaml.safe_load((folder / "report.yaml").read_text())
    assert data["files"] and [x["change_set"] for x in data["record"]["change_log"]] == [p["plan_id"]]
    assert (folder / "change-log.csv").is_file() and "report.html" in (folder / "README.txt").read_text()
    # listed, served; the same title again in the same minute gets its own folder
    again = c.post("/api/review", json={"title": "Scan hookup + fixes"}).json()
    assert again["folder"] != r["folder"]
    lst = c.get("/api/review/reports").json()
    assert {x["folder"] for x in lst["reports"]} >= {r["folder"], again["folder"]}
    page = c.get("/api/review/page", params={"folder": r["folder"]})
    assert page.status_code == 200 and "Scan hookup" in page.text
    assert c.post("/api/review", json={"since": "nope"}).status_code == 422
    log = (root / "logs" / "socbuilder.log").read_text()
    assert "change report written" in log


def test_kept_sources_give_outside_edits_a_diff_and_a_cleanup_prunes_them(design, tmp_path):
    root, db, c = env(design, tmp_path, "k", keep=True)
    assert RV.kept_usage(db)["files"] == 9                                   # one copy per compiled file
    cpu = root / "rtl" / "cpu.sv"
    edit(cpu, "module cpu", "// reviewed\nmodule cpu")
    r = RV.collect(root, db, tmp_path / "k" / "chg")
    (f,) = [x for x in r.files if x.rel == "rtl/cpu.sv"]
    assert f.before_known and f.counts() == (1, 0) and [s.by for s in f.segments] == ["outside"]
    # a new build keeps only the new version; a cleanup removes copies no snapshot uses
    with SnapshotStore(db) as st:
        prev = st.latest_snapshot_id()
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        SS.after_compile(st, prev, out.model.snapshot_id, checkpoint=False)
        assert RV.kept_usage(db)["files"] == 10
        SS.set_auto(st, True)
        edit(cpu, "", "// again\n")
        prev = st.latest_snapshot_id()
        out = CompilationManager(st).compile_project(load_project(root / "project.yaml"))
        SS.after_compile(st, prev, out.model.snapshot_id)
        assert RV.kept_usage(db)["files"] == 11
        plan = SS.clean(st)
        assert plan.remove and plan.kept_sources_removed >= 1
    assert RV.kept_usage(db)["files"] < 11


def test_a_recipe_run_labels_its_change_sets_and_writes_a_last_run_block(design, tmp_path):
    root, db, c = env(design, tmp_path, "r")
    (root / "recipes" / "rtl").mkdir(parents=True)
    f = root / "recipes" / "rtl" / "hook.yaml"
    f.write_text("# my recipe\nname: hook\nsteps:\n  - title: connect scan_mode\n    operations:\n"
                 f"      - {yaml.safe_dump(CONNECT, default_flow_style=True).strip()}\n")
    run = c.post("/api/recipes/hook/run", json={}).json()
    assert run["applied"] == 1 and RS.RUN_BEGIN in run["last_run"]
    text = f.read_text()
    assert text.startswith("# my recipe") and text.count(RS.RUN_BEGIN) == 1 and "changes/" in text
    assert re.search(r"#     rtl/soc_top\.sv  \+\d+ -\d+", text)
    assert RS.load(root / "project.yaml", "hook")["steps"][0]["title"] == "connect scan_mode"   # comments only
    c.post("/api/recipes/hook/run", json={})                                 # already done: the block is replaced
    text = f.read_text()
    assert text.count(RS.RUN_BEGIN) == 1 and ("ALREADY_DONE" in text or "REJECTED" in text)
    r = c.post("/api/review", json={}).json()
    soc = next(x for x in r["files"] if x["path"] == "rtl/soc_top.sv")
    assert soc["changes"][0]["recipe"]["recipe"] == "hook" and 'recipe hook, step 1 "connect scan_mode"' in soc["changes"][0]["what"]


def test_cli_review(design, tmp_path, monkeypatch):
    from socrtl.apps.cli.main import app

    root, db, _c = env(design, tmp_path, "c")
    edit(root / "rtl" / "ddr.sv", "", "// note\n")
    out = tmp_path / "rev"
    res = CliRunner().invoke(app, ["review", "--db", str(db), "--project", str(root / "project.yaml"), "-o", str(out),
                                   "-t", "DDR note", "--no-structure"])
    assert res.exit_code == 0, res.output
    assert "1 file(s) changed" in res.output and "rtl/ddr.sv" in res.output and "outside SoC Builder" in res.output
    (folder,) = out.iterdir()
    assert folder.name.startswith("changes_ddr-note_") and (folder / "report.html").is_file()


def test_keeping_copies_of_identical_files_at_once_never_fails(tmp_path):
    """Regression: many files with the same content (one shared copy) were written by several threads under one
    temporary name, and Windows refused the rename (WinError 32), failing a long compile at its very end."""
    import hashlib
    from concurrent.futures import ThreadPoolExecutor

    db = tmp_path / "design.db"
    body = b"module same; endmodule\n"
    sha = hashlib.sha256(body).hexdigest()
    files = []
    for i in range(40):
        p = tmp_path / f"f{i}.sv"
        p.write_bytes(body)
        files.append((str(p), sha))
    other = tmp_path / "other.sv"
    other.write_bytes(b"module other; endmodule\n")
    files.append((str(other), hashlib.sha256(other.read_bytes()).hexdigest()))

    # several compiles at the same moment, each with the duplicates
    with ThreadPoolExecutor(4) as ex:
        added = sum(ex.map(lambda _: RV.keep_sources(db, files), range(4)))
    assert 2 <= added <= 8                       # each content is kept; a race may count it more than once
    assert RV.kept(db, sha)
    assert not list(RV.sources_dir(db).rglob("*.tmp"))   # no temporary file left behind
    assert RV.keep_sources(db, files) == 0       # already kept


def test_structure_findings_say_where_so_two_instances_do_not_read_as_a_duplicate():
    from types import SimpleNamespace as N

    sev = N(value="note")
    f = {k: N(check_id="CONN007", severity=sev, title="Constant-connected input", endpoint_path=f"top.g[{i}].u.wake_i",
              instance_path=None, message="input tied to 1'b0") for i, k in enumerate(("a", "b"))}
    d = N(**{k: set() for k in ("instances_added", "instances_removed", "ports_added", "ports_removed", "ports_changed",
                                "signals_added", "signals_removed", "definitions_added", "definitions_removed")},
          connections_changed={}, parameters_changed={}, findings_removed={"c": ("CONN001", None, "error")},
          findings_added={"a": ("CONN007", "x", "note"), "b": ("CONN007", "y", "note")})
    st = RV._structure(d, f)
    assert st["findings_added"] == ["CONN007 (note) Constant-connected input at top.g[0].u.wake_i: input tied to 1'b0",
                                    "CONN007 (note) Constant-connected input at top.g[1].u.wake_i: input tied to 1'b0"]
    assert st["findings_removed"] == ["CONN001 (error) at (design)"]      # not in either snapshot's list: still says what it can
