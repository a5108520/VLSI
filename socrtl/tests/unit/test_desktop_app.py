"""`socbuilder app`: per-user database folder, last project, server + app window lifetime."""

from __future__ import annotations

import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from typer.testing import CliRunner

from socrtl.apps import desktop
from socrtl.apps.cli.main import app as cli

SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns("__pycache__", ".socrtl"))
    return root / "project.yaml"


def test_project_folders_are_per_project_and_local(home, tmp_path):
    a = desktop.local_project_dir(home)
    other = tmp_path / "x" / "soc_v1" / "project.yaml"
    assert a == desktop.local_project_dir(home) and a != desktop.local_project_dir(other)
    assert a.parent.parent == tmp_path / "home" and a.name.startswith("soc_v1-")
    # the database lives next to the project: <folder>/db, or db/<stem> for another project file name
    assert desktop.project_dir(home) == home.parent / "db" and (home.parent / "db").is_dir()
    alt = home.parent / "alt.yaml"
    assert desktop.project_dir(alt) == home.parent / "db" / "alt"
    assert desktop.last_project() is None
    desktop.remember(home)
    assert desktop.last_project() == home.resolve()


def test_app_compiles_serves_and_stops_with_the_window(home, monkeypatch):
    seen = {}

    class FakeWindow:  # the app window: the server must be up while it is open
        def __init__(self, args):
            seen["args"] = args
            url = next(a for a in args if a.startswith("--app=")).split("=", 1)[1]
            seen["url"] = url
            base = url.split("?", 1)[0]
            seen["state"] = json.loads(urllib.request.urlopen(base + "api/app/state", timeout=10).read())
            try:
                seen["summary"] = json.loads(urllib.request.urlopen(base + "api/summary", timeout=10).read())
            except urllib.error.HTTPError as exc:
                seen["summary"] = exc.code

        def wait(self):
            return 0

    monkeypatch.setattr(desktop, "app_browser", lambda: "fake-edge")
    monkeypatch.setattr(desktop.subprocess, "Popen", FakeWindow)
    monkeypatch.setattr(desktop, "HANDOFF_S", 0)
    lines = []
    assert desktop.run_app(None, say=lines.append) == 0                     # no project: the window starts empty
    assert seen["summary"] == 409 and seen["state"]["current"] is None and "?" not in seen["url"]
    assert seen["args"][0] == "fake-edge" and any(a.startswith("--user-data-dir=") for a in seen["args"])

    # a project that needs compiling: the window opens at once and compiles it through File > Open Project (progress)
    assert desktop.run_app(home, say=lines.append) == 0
    db = desktop.project_dir(home) / "design.db"
    assert not db.exists() and seen["summary"] == 409 and "?open=" in seen["url"] and "soc_v1" in seen["url"]
    assert not any("compiling" in x for x in lines)

    # with a database too: the window opens it through the dialog (which checks it for changes)
    desktop.compile_into(home, db, say=lines.append)
    lines.clear()
    assert desktop.run_app(home, say=lines.append) == 0
    assert seen["summary"] == 409 and "?open=" in seen["url"] and not any("compiling" in x for x in lines)
    # compiling into it again with no change: skipped (what --no-window / Connect to Server does at each start)
    desktop.compile_into(home, db, say=lines.append)
    assert any("compile skipped" in x for x in lines)


def test_cli_app_without_a_window_needs_a_project(home):
    r = CliRunner().invoke(cli, ["app", "--no-window"])
    assert r.exit_code == 2 and "no project" in r.output
    r = CliRunner().invoke(cli, ["app", "nope/project.yaml"])
    assert r.exit_code == 2 and "not found" in r.output


SOC_FILES = ["gpc_top", "gpu_top", "accel_top", "cluster_top", "cpu", "noc", "smmu", "ddr", "soc_top"]


def test_app_mode_open_and_new_project(home, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api.app import create_app

    desktop.compile_into(home, desktop.project_dir(home) / "design.db", say=lambda *_: None)
    c = TestClient(create_app(desktop.project_dir(home) / "design.db", home, app_mode=True))
    assert c.get("/api/summary").json()["project"] == "soc_v1"
    st = c.get("/api/app/state").json()
    assert st["app"] and st["current"] == str(home)
    b = c.get("/api/app/browse").json()                                   # starts in the open project's folder
    assert b["path"] == str(home.parent.resolve()) and {"name": "project.yaml", "kind": "project"} in b["files"]
    assert "rtl" in b["dirs"] and b["roots"]
    assert c.get("/api/app/browse", params={"path": str(tmp_path / "nope")}).status_code == 404

    # a second design: a simulator filelist + top -> project.yaml written next to it, compiled, opened
    other = tmp_path / "other"
    shutil.copytree(SOC_V1 / "rtl", other / "rtl")
    (other / "sim.f").write_text("".join(f"rtl/{f}.sv\n" for f in SOC_FILES))
    assert c.post("/api/app/new", json={"filelist": str(other / "sim.f"), "top": "bad name"}).status_code == 422
    r = c.post("/api/app/new", json={"filelist": str(other / "sim.f"), "top": "soc_top", "name": "mydesign"})
    assert r.status_code == 200 and r.json()["compiled"] and (other / "project.yaml").is_file()
    s = c.get("/api/summary").json()
    assert s["project"] == "mydesign" and s["counts"]["instances"] == 12     # the server now shows the new design
    assert c.post("/api/app/new", json={"filelist": str(other / "sim.f"), "top": "soc_top"}).status_code == 409

    # back to the first one: no recompile, recent list has both
    r = c.post("/api/app/open", json={"project": str(home)})
    assert r.status_code == 200 and not r.json()["compiled"] and c.get("/api/summary").json()["project"] == "soc_v1"
    assert [x["name"] for x in c.get("/api/app/state").json()["recent"]] == ["soc_v1", "other"]
    assert c.post("/api/app/open", json={"project": str(tmp_path / "x.yaml")}).status_code == 404

    # plain `serve` never has these endpoints
    plain = TestClient(create_app(desktop.project_dir(home) / "design.db", home))
    assert plain.get("/api/app/state").status_code == 404
    assert plain.get("/api/app/progress").status_code == 404


def test_app_open_reports_project_inputs(home, tmp_path):
    """Opening a design as is loads its waivers / IP catalogs / listed recipes: what is broken is named in `inputs` and the log."""
    from fastapi.testclient import TestClient

    from socrtl.apps.api.app import create_app

    db = desktop.project_dir(home) / "design.db"
    desktop.compile_into(home, db, say=lambda *_: None)
    c = TestClient(create_app(db, home, app_mode=True))
    clean = c.post("/api/app/open", json={"project": str(home)}).json()
    assert not clean["compiled"] and clean["inputs"] is not None and clean["inputs"]["problems"] == []

    home.write_text(home.read_text(encoding="utf-8") + "\nwaivers: [team/gone_waivers.yaml]\nrecipes:\n  - team/missing.yaml\n", encoding="utf-8")
    desktop.compile_into(home, db, say=lambda *_: None)                    # built from this project.yaml: it opens as is
    r = c.post("/api/app/open", json={"project": str(home)})
    assert r.status_code == 200, r.text
    inputs = r.json()["inputs"]
    assert {p["kind"] for p in inputs["problems"]} >= {"waivers", "recipe"}, inputs
    assert any("gone_waivers" in p["message"] for p in inputs["problems"] if p["kind"] == "waivers")
    log = (home.parent / "logs" / "socbuilder.log").read_text(encoding="utf-8")
    assert "project input problem (waivers" in log and "project input problem (recipe" in log

def test_app_open_shows_compile_progress_and_writes_a_log(home, tmp_path):
    from fastapi.testclient import TestClient

    from socrtl.apps.api.app import create_app
    from socrtl.model.persistence import SnapshotStore

    desktop.compile_into(home, desktop.project_dir(home) / "design.db", say=lambda *_: None)
    c = TestClient(create_app(desktop.project_dir(home) / "design.db", home, app_mode=True))
    assert c.get("/api/app/progress").json()["running"] is False

    r = c.post("/api/app/open", json={"project": str(home), "rebuild": True})   # nothing changed: up to date, skipped
    assert r.status_code == 200 and r.json()["compiled"] and r.json()["stale"] is None
    assert "compile skipped" in "\n".join(c.get("/api/app/progress").json()["lines"])

    # an edited file: opening reports it (the GUI offers Rebuild now / Open as is); Rebuild compiles it
    rtl = sorted((home.parent / "rtl").glob("*.sv"))[0]
    rtl.write_text(rtl.read_text(encoding="utf-8") + "\n// edited\n", encoding="utf-8")
    r = c.post("/api/app/open", json={"project": str(home)})
    st = r.json()["stale"]
    assert r.status_code == 200 and not r.json()["compiled"] and st["changed_count"] == 1 and rtl.name in st["changed"][0]
    r = c.post("/api/app/open", json={"project": str(home), "rebuild": True})
    assert r.status_code == 200 and r.json()["compiled"]
    p = c.get("/api/app/progress").json()
    assert not p["running"] and p["error"] is None and p["elapsed"] >= 0
    text = "\n".join(p["lines"])
    for stage in ("source file(s)", "SystemVerilog (slang)", "normalizing", "saving the snapshot", "done"):
        assert stage in text, stage
    log = Path(p["log"])
    assert log.parent == home.parent / "logs" and log.name.startswith("compile_") and log.suffix == ".log"
    assert "normalizing" in log.read_text(encoding="utf-8")

    # a project that fails to load: the 422 names the log, the log has the error, and no empty database is left
    bad = tmp_path / "bad" / "project.yaml"
    bad.parent.mkdir()
    bad.write_text("schema_version: '1.0'\nproject: {name: bad, top: t}\nsources:\n  - langauge: systemverilog\n"
                   "    files: [x.sv]\n", encoding="utf-8")   # invalid (typo); a missing file would ask about black boxes
    r = c.post("/api/app/open", json={"project": str(bad)})
    assert r.status_code == 422 and "log:" in r.json()["detail"]
    p = c.get("/api/app/progress").json()
    assert p["error"] and "FAILED" in Path(p["log"]).read_text(encoding="utf-8")
    assert not (desktop.project_dir(bad) / "design.db").exists()

    # an empty database (an interrupted compile) is compiled again on open, never opened empty
    shutil.copytree(home.parent, tmp_path / "soc2", ignore=shutil.ignore_patterns("logs", "db"))
    two = tmp_path / "soc2" / "project.yaml"
    dbf = desktop.project_dir(two) / "design.db"
    dbf.parent.mkdir(parents=True, exist_ok=True)
    SnapshotStore(dbf).close()
    assert dbf.is_file() and desktop.needs_rebuild(dbf) is True
    r = c.post("/api/app/open", json={"project": str(two)})
    assert r.status_code == 200 and r.json()["compiled"] and c.get("/api/summary").json()["project"] == "soc_v1"


def test_a_database_built_by_an_earlier_version_is_copied_next_to_the_project(home):
    old = desktop.local_project_dir(home)
    (old / "changes" / "cs1").mkdir(parents=True)
    (old / "changes" / "cs1" / "plan.json").write_text("{}", encoding="utf-8")
    (old / "design.db").write_bytes(b"db")
    d = desktop.project_dir(home)
    assert d == home.parent / "db" and (d / "design.db").read_bytes() == b"db"
    assert (d / "changes" / "cs1" / "plan.json").is_file()
    (d / "design.db").write_bytes(b"new")
    desktop.project_dir(home)   # copied once: a database already there is never replaced
    assert (d / "design.db").read_bytes() == b"new"


def test_a_read_only_project_folder_falls_back_to_the_local_folder(home, monkeypatch):
    monkeypatch.setattr(desktop, "_writable", lambda d: False)
    assert desktop.project_dir(home) == desktop.local_project_dir(home)


def test_the_idle_stop_waits_for_a_request_still_being_answered():
    import threading
    import time

    stop = threading.Event()
    th = threading.Thread(target=stop.wait, daemon=True)
    th.start()
    seen, busy = [time.time() - 10], [1]
    t = threading.Thread(target=desktop.wait_idle, args=(th, seen, 0.5, 0.05), kwargs={"busy": busy}, daemon=True)
    t.start()
    time.sleep(0.4)
    assert t.is_alive()          # a long request (a compile) in flight: not idle
    busy[0] = 0
    t.join(2)
    assert not t.is_alive()      # answered and nothing since: idle
    stop.set()


def test_a_compile_in_its_own_process_returns_its_snapshot_and_typed_errors(home, tmp_path):
    import threading

    from socrtl.services.project_service import MissingSourcesError

    lines: list[str] = []
    db = tmp_path / "p" / "design.db"
    sid = desktop.compile_cancellable(home, db, tmp_path / "c.log", lines.append, threading.Event())
    assert sid.startswith("snap-") and any("normalizing" in x for x in lines) and lines[-1].endswith("done")
    assert "normalizing" in (tmp_path / "c.log").read_text(encoding="utf-8")
    bad = home.parent / "bad.yaml"
    bad.write_text("schema_version: '1.0'\nproject: {name: b, top: t}\nsources:\n  - {language: systemverilog, files: [nope.sv]}\n",
                   encoding="utf-8")
    with pytest.raises(MissingSourcesError) as e:
        desktop.compile_cancellable(bad, tmp_path / "b" / "design.db", None, lambda _l: None, threading.Event())
    assert e.value.missing and e.value.missing[0].endswith("nope.sv")


def test_cancel_stops_the_compile_and_keeps_the_database_as_it_was(home, tmp_path):
    import threading

    from socrtl.model.persistence import SnapshotStore

    db = tmp_path / "x" / "design.db"
    first = desktop.compile_cancellable(home, db, None, lambda _l: None, threading.Event())
    cancel = threading.Event()   # cancelled at its first progress line, i.e. while it is compiling
    with pytest.raises(desktop.CompileCancelled):
        desktop.compile_cancellable(home, db, None, lambda _l: cancel.set(), cancel)
    with SnapshotStore(db) as st:
        assert st.latest_snapshot_id() == first


def test_app_cancel_endpoint(home):
    from fastapi.testclient import TestClient

    from socrtl.apps.api.app import create_app

    c = TestClient(create_app(None, None, app_mode=True))
    assert c.post("/api/app/cancel").json() == {"cancelled": False, "running": False}   # nothing running


def test_the_icon_opens_a_window_of_the_running_app_instead_of_a_second_server(home, monkeypatch):
    assert desktop.running_server() is None                                    # nothing recorded
    desktop._claim_server("http://127.0.0.1:9/")                               # recorded, but nothing answers there
    assert desktop.running_server() is None
    opened = []
    monkeypatch.setattr(desktop, "running_server", lambda: "http://127.0.0.1:5555/")
    monkeypatch.setattr(desktop, "app_browser", lambda: "fake-edge")
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda cmd, **_k: opened.append(cmd))
    lines: list[str] = []
    assert desktop.run_app(home, say=lines.append) == 0
    assert opened and opened[0][1].startswith("--app=http://127.0.0.1:5555/?open=")
    assert "already running" in lines[-1]


def test_the_launcher_starts_also_when_another_one_holds_the_log(tmp_path, monkeypatch):
    import sys

    from socrtl.apps import winlaunch

    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    logs = tmp_path / "home" / "logs"
    logs.mkdir(parents=True)
    held = open(logs / "app.log", "a", encoding="utf-8")   # another SoC Builder still running   # noqa: SIM115
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    try:
        log = winlaunch._log_to_file()
        assert log is not None and log.parent == logs
        if sys.platform == "win32":
            assert log.name.startswith("app-")                             # its own log: no crash on the rename
    finally:
        sys.stdout.close() if sys.stdout not in (None, sys.__stdout__) else None
        held.close()


def test_new_empty_project_from_nothing(tmp_path, monkeypatch):
    """The app starts with no project; File > New empty project builds the layout, compiles it and opens it."""
    from fastapi.testclient import TestClient

    from socrtl.apps.api import create_app
    monkeypatch.setenv("SOCBUILDER_APP_HOME", str(tmp_path / "home"))
    c = TestClient(create_app(None, None, None, None, app_mode=True))
    assert c.get("/api/app/state").json()["current"] is None
    folder = tmp_path / "fresh"
    assert c.post("/api/app/new-empty", json={"folder": str(folder), "top": "bad name"}).status_code == 422
    r = c.post("/api/app/new-empty", json={"folder": str(folder), "name": "scratch", "top": "chip"})
    assert r.status_code == 200 and r.json()["compiled"], r.text
    for rel in ("project.yaml", "filelists/rtl.f", "rtl/chip.sv", "catalog", "ip"):
        assert (folder / rel).exists(), rel
    assert c.get("/api/summary").json()["project"] == "scratch"
    assert c.post("/api/app/new-empty", json={"folder": str(folder)}).status_code == 409      # never overwrites
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x.txt").write_text("x")
    assert c.post("/api/app/new-empty", json={"folder": str(tmp_path / "busy")}).status_code == 409
