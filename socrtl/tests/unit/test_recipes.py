"""Recipes: change sets saved once and replayed on a new delivery of the original design."""

from __future__ import annotations

import warnings

import pytest
import yaml
from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services import recipe_service as RS
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

warnings.filterwarnings("ignore", category=DeprecationWarning)

CONNECT = {"operation": "connect", "source": "soc_top.scan_mode", "destination": "soc_top.u_cluster.u_accel.u_gpu.scan_mode",
           "strategy": "PROMOTE_THROUGH_PORTS"}


def env(design, tmp_path, tag):
    root = design("soc_v1")
    db = tmp_path / tag / "design.db"
    db.parent.mkdir()
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    return root, TestClient(create_app(db, project=root / "project.yaml", changes_dir=tmp_path / tag / "chg"))


def open_inputs(c) -> set[str]:
    return {f["endpoint_path"] for f in c.get("/api/findings").json() if f["check_id"] == "CONN001"}


def test_record_from_a_change_set_and_replay_on_a_new_delivery(design, tmp_path):
    root, c = env(design, tmp_path, "a")
    p = c.post("/api/edit/plan", json={"operations": [CONNECT]}).json()
    assert p["status"] == "VALIDATED"
    assert c.post("/api/edit/apply", json={"plan_id": p["plan_id"], "confirm": True}).status_code == 200
    r = c.post("/api/recipes", json={"name": "hook_scan", "description": "scan_mode to the gpu", "plan_ids": [p["plan_id"]]})
    assert r.status_code == 200, r.text
    f = root / "recipes" / "rtl" / "hook_scan.yaml"
    data = yaml.safe_load(f.read_text())
    assert data["steps"][0]["operations"][0]["destination"] == CONNECT["destination"]     # semantic operations, not a patch
    lst = c.get("/api/recipes").json()
    assert lst["recipes"][0]["steps"] == 1 and lst["recipes"][0]["legacy"] is False and lst["io"] == []
    shown = c.get("/api/recipes/hook_scan").json()
    assert shown["text"] == f.read_text() and shown["legacy"] is False                   # the file as it is, for review
    # edited by hand: checked before it is written (an invalid recipe changes nothing); comments kept; name: renames
    before = f.read_text()
    bad = c.put("/api/recipes/hook_scan", json={"text": before.replace("operations:", "operationz:")})
    assert bad.status_code == 422 and "operations" in bad.json()["detail"] and f.read_text() == before
    assert c.put("/api/recipes/hook_scan", json={"text": "steps: ["}).status_code == 422
    ed = c.put("/api/recipes/hook_scan", json={"text": "# my note\r\n" + before.replace("scan_mode to the gpu", "edited")}).json()
    assert ed["description"] == "edited" and f.read_text().startswith("# my note")
    rn = c.put("/api/recipes/hook_scan", json={"text": f.read_text().replace("name: hook_scan", "name: hook2")}).json()
    assert rn["name"] == "hook2" and not f.exists() and (root / "recipes" / "rtl" / "hook2.yaml").is_file()
    c.put("/api/recipes/hook2", json={"text": (root / "recipes" / "rtl" / "hook2.yaml").read_text().replace("name: hook2", "name: hook_scan")})
    assert c.put("/api/recipes/nope", json={"text": before}).status_code == 404
    assert c.post("/api/recipes", json={"name": "hook_scan", "plan_ids": [p["plan_id"]]}).status_code == 422   # exists

    # a new delivery of the original design: replay the recipe file there (in recipes/ as older versions stored it)
    root2, c2 = env(design, tmp_path, "b")
    (root2 / "recipes").mkdir()
    (root2 / "recipes" / "hook_scan.yaml").write_text(f.read_text())
    assert c2.get("/api/recipes").json()["recipes"][0]["legacy"] is True
    gpu = CONNECT["destination"]
    assert gpu in open_inputs(c2)
    dry = c2.post("/api/recipes/hook_scan/run", json={"apply": False}).json()
    assert dry["steps"][0]["status"] == "VALIDATED" and gpu in open_inputs(c2)           # dry run writes nothing
    run = c2.post("/api/recipes/hook_scan/run", json={}).json()
    assert run["ok"] and run["applied"] == 1 and run["steps"][0]["status"] == "APPLIED", run
    assert gpu not in open_inputs(c2)                                                    # rebuilt after the step
    snaps = c2.get("/api/snapshots").json()
    assert snaps[-1]["checkpoint"] is True                                               # a run ends with a checkpoint
    assert any(h["plan_id"] == run["steps"][0]["plan_id"] for h in c2.get("/api/edit/history").json())   # revertible
    again = c2.post("/api/recipes/hook_scan/run", json={}).json()                         # nothing left to do
    assert again["applied"] == 0 and again["steps"][0]["status"] in ("ALREADY_DONE", "REJECTED"), again
    # migrate: older recipes/*.yaml move into recipes/rtl/ (IO recipes in recipes/io/ are not touched)
    (root2 / "recipes" / "io").mkdir()
    (root2 / "recipes" / "io" / "x.yaml").write_text("kind: io\r\n")
    mv = c2.post("/api/recipes/migrate").json()["moved"]
    assert mv == [{"name": "hook_scan", "status": "moved", "file": (root2 / "recipes" / "rtl" / "hook_scan.yaml").as_posix()}]
    assert not (root2 / "recipes" / "hook_scan.yaml").exists() and (root2 / "recipes" / "io" / "x.yaml").exists()
    assert c2.get("/api/recipes").json()["recipes"][0]["legacy"] is False


def test_variables_explicit_steps_errors_and_stop_on_failure(design, tmp_path):
    root, c = env(design, tmp_path, "a")
    steps = [{"title": "scan", "operations": [{**CONNECT, "source": "${SRC}"}]},
             {"title": "bad", "operations": [{"operation": "connect", "source": "soc_top.nope", "destination": "soc_top.u_cpu.irq_i"}]},
             {"title": "never", "operations": [{"operation": "disconnect", "port": "soc_top.u_cpu.irq_i"}]}]
    assert c.post("/api/recipes", json={"name": "v", "steps": steps}).status_code == 200
    assert c.get("/api/recipes/v").json()["uses"] == ["SRC"]
    nov = c.post("/api/recipes/v/run", json={"apply": False})
    assert nov.status_code == 422 and "SRC" in nov.json()["detail"]                       # a variable without a value
    run = c.post("/api/recipes/v/run", json={"variables": {"SRC": "soc_top.scan_mode"}}).json()
    assert "steps" in run, run
    st = [s["status"] for s in run["steps"]]
    assert st[0] == "APPLIED" and st[1] in ("REJECTED", "ERROR") and st[2] == "SKIPPED" and not run["ok"]
    resume = c.post("/api/recipes/v/run", json={"from_step": 3, "apply": False}).json()   # fix / continue from a step
    assert [s["index"] for s in resume["steps"]] == [3]
    bad = c.post("/api/recipes", json={"name": "x", "steps": [{"operations": [{"operation": "teleport"}]}]})
    assert bad.status_code == 422 and "step 1" in bad.json()["detail"]
    assert c.post("/api/recipes", json={"name": "bad name!", "steps": steps}).status_code == 422
    assert c.delete("/api/recipes/v").status_code == 200 and c.get("/api/recipes/v").status_code == 404


def test_recipe_file_validation():
    with pytest.raises(RS.RecipeError, match="steps"):
        RS.validate({"name": "a"})
    r = RS.validate({"name": "a", "variables": {"N": 3}, "steps": [{"operations": [{"operation": "add_port", "module": "m",
                                                                                     "name": "p", "direction": "input"}]}]})
    assert r["steps"][0]["title"] == "add_port p"


def test_auto_apply_setting_and_recipe_files_anywhere(design, tmp_path):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli

    root, c = env(design, tmp_path, "a")
    db = tmp_path / "a" / "design.db"
    team = tmp_path / "team"
    team.mkdir()
    ext = team / "hook.yaml"
    ext.write_text("# team recipe\r\nname: hook\r\ndescription: scan to gpu\r\nsteps:\r\n"
                   "  - title: scan\r\n    operations:\r\n      - " + yaml.safe_dump(CONNECT, default_flow_style=True).strip() + "\r\n")
    (team / "notes.yaml").write_text("just: data\r\n")
    (team / "sub").mkdir()

    # GUI: browse a folder, open a recipe file from there, dry run it, copy it into the project
    b = c.get("/api/recipe-files/browse", params={"path": str(team)}).json()
    assert [d["name"] for d in b["dirs"]] == ["sub"] and b["parent"]
    files = {f["name"]: f for f in b["files"]}
    assert files["hook.yaml"]["recipe"] == "hook" and files["hook.yaml"]["steps"] == 1 and "error" in files["notes.yaml"]
    assert c.get("/api/recipe-files/browse").json()["path"] == root.resolve().as_posix()      # default: the project folder
    r = c.get("/api/recipe-files", params={"path": str(ext)}).json()
    assert r["name"] == "hook" and r["external"] is True and r["auto_apply"] is False
    assert c.get("/api/recipe-files", params={"path": str(team / "nope.yaml")}).status_code == 404
    dry = c.post("/api/recipe-files/run", json={"path": str(ext), "apply": False}).json()
    assert dry["steps"][0]["status"] == "VALIDATED" and dry["applied"] == 0
    imp = c.post("/api/recipe-files/import", json={"path": str(ext)}).json()
    assert imp["file"].endswith("recipes/rtl/hook.yaml") and (root / "recipes" / "rtl" / "hook.yaml").read_text().startswith("# team recipe")
    assert c.post("/api/recipe-files/import", json={"path": str(ext)}).status_code == 422          # exists: explicit overwrite
    assert c.post("/api/recipe-files/import", json={"path": str(ext), "overwrite": True}).status_code == 200

    # auto apply: stored in the recipe (comments kept), shown in the list
    s = c.post("/api/recipes/hook/settings", json={"auto_apply": True}).json()
    assert s["auto_apply"] is True
    text = (root / "recipes" / "rtl" / "hook.yaml").read_text()
    assert text.startswith("# team recipe") and "auto_apply: true" in text
    assert c.get("/api/recipes").json()["recipes"][0]["auto_apply"] is True
    assert c.post("/api/recipes/nope/settings", json={"auto_apply": True}).status_code == 404

    # CLI: a recipe with auto_apply applies without --yes; --dry-run overrides it; set / import / a file path as NAME
    run = CliRunner()
    args = ["--db", str(db), "--project", str(root / "project.yaml")]
    shown = run.invoke(cli, ["recipe", "show", str(ext), *args])
    assert shown.exit_code == 0 and "auto-apply: off" in shown.output
    lst = run.invoke(cli, ["recipe", "list", *args]).output
    assert "[auto-apply]" in lst
    d = run.invoke(cli, ["recipe", "run", "hook", "--dry-run", *args])
    assert d.exit_code == 0 and "VALIDATED" in d.output and "dry run" in d.output
    assert run.invoke(cli, ["recipe", "run", "hook", "--dry-run", "--yes", *args]).exit_code != 0
    a = run.invoke(cli, ["recipe", "run", "hook", *args])
    assert a.exit_code == 0 and "auto-apply" in a.output and "APPLIED" in a.output, a.output
    assert CONNECT["destination"] not in open_inputs(c)
    off = run.invoke(cli, ["recipe", "set", "hook", "--no-auto-apply", *args])
    assert off.exit_code == 0 and "auto_apply: false" in (root / "recipes" / "rtl" / "hook.yaml").read_text()
    assert run.invoke(cli, ["recipe", "set", "hook", *args]).exit_code != 0                     # nothing to set
    again = run.invoke(cli, ["recipe", "run", str(ext), *args])                                  # a file path; dry run now
    assert "dry run" in again.output and "APPLIED" not in again.output
    (root / "recipes" / "rtl" / "hook.yaml").unlink()
    imp2 = run.invoke(cli, ["recipe", "import", str(ext), *args])
    assert imp2.exit_code == 0 and (root / "recipes" / "rtl" / "hook.yaml").is_file()
    txt = run.invoke(cli, ["recipe", "show", "hook", "--text", *args])
    assert txt.exit_code == 0 and txt.output.startswith("# team recipe")                       # the file as it is
    assert "nothing to move" in run.invoke(cli, ["recipe", "migrate", *args]).output
    with pytest.raises(RS.RecipeError, match="auto_apply"):
        RS.validate({"name": "a", "auto_apply": "yes", "steps": [{"operations": [CONNECT]}]})


def test_project_yaml_recipes_are_replayed_by_their_apply_mode(design, tmp_path):
    """project.yaml `recipes:` - ask: planned + validated only; auto: applied; never: skipped; a second run skips what is done."""
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli

    root, c = env(design, tmp_path, "l")
    db = tmp_path / "l" / "design.db"
    (root / "team").mkdir()
    hook = root / "team" / "hook.yaml"
    hook.write_text("name: hook\r\nsteps:\r\n  - title: scan\r\n    operations:\r\n      - "
                    + yaml.safe_dump(CONNECT, default_flow_style=True).strip() + "\r\n", encoding="utf-8")
    pf = root / "project.yaml"
    base = pf.read_text(encoding="utf-8")
    run = CliRunner()
    args = ["--db", str(db), "--project", str(pf)]
    pf.write_text(base + "\r\nrecipes:\r\n  - team/hook.yaml\r\n", encoding="utf-8")                # short form = ask
    r = run.invoke(cli, ["recipe", "listed", *args])
    assert r.exit_code == 0 and "VALIDATED" in r.output and "APPLIED" not in r.output, r.output
    assert CONNECT["destination"] in open_inputs(c)                                             # nothing was applied
    pf.write_text(base + "\r\nrecipes:\r\n  - {file: team/hook.yaml, apply: never}\r\n", encoding="utf-8")
    r = run.invoke(cli, ["recipe", "listed", *args])
    assert r.exit_code == 0 and "skipped" in r.output and CONNECT["destination"] in open_inputs(c)
    pf.write_text(base + "\r\nrecipes:\r\n  - {file: team/hook.yaml, apply: auto}\r\n", encoding="utf-8")
    assert "VALIDATED" in run.invoke(cli, ["recipe", "listed", "--dry-run", *args]).output       # --dry-run beats auto
    r = run.invoke(cli, ["recipe", "listed", *args])
    assert r.exit_code == 0 and "APPLIED" in r.output, r.output
    assert CONNECT["destination"] not in open_inputs(c)
    again = run.invoke(cli, ["recipe", "listed", *args])                                        # next run: already done, skipped
    assert again.exit_code == 0 and "ALREADY_DONE" in again.output and "APPLIED" not in again.output, again.output


def test_rest_project_recipes_list_and_replay(design, tmp_path):
    root, c = env(design, tmp_path, "pr")
    (root / "team").mkdir()
    (root / "team" / "hook.yaml").write_text("name: hook\nsteps:\n  - title: scan\n    operations:\n      - "
                                             + yaml.safe_dump(CONNECT, default_flow_style=True).strip() + "\n", encoding="utf-8")
    pf = root / "project.yaml"
    pf.write_text(pf.read_text(encoding="utf-8") + "\nrecipes:\n  - {file: team/hook.yaml, apply: ask}\n  - team/missing.yaml\n", encoding="utf-8")
    rows = c.get("/api/project-recipes").json()["recipes"]
    assert rows[0]["name"] == "hook" and rows[0]["steps"] == 1 and rows[0]["apply"] == "ask" and "error" in rows[1]
    r = c.post("/api/project-recipes/run", json={}).json()          # ask: only checked; the second is missing: reported, run stops
    assert r["results"][0]["steps"][0]["status"] == "VALIDATED" and r["results"][1]["status"] == "ERROR" and not r["ok"]
    assert CONNECT["destination"] in open_inputs(c)


def test_rest_project_inputs_reports_problems_at_open(design, tmp_path):
    """One call loads what project.yaml pulls in (waiver files, IP catalogs, listed recipes) and names whatever is broken."""
    root, c = env(design, tmp_path, "pi")
    ok = c.get("/api/project-inputs")
    assert ok.status_code == 200, ok.text
    assert ok.json()["problems"] == [] and ok.json()["recipes"] == [] and ok.json()["catalog"] is not None
    pf = root / "project.yaml"
    pf.write_text(pf.read_text(encoding="utf-8") + "\nwaivers: [team/gone_waivers.yaml]\nrecipes:\n  - team/missing.yaml\n", encoding="utf-8")
    bad = c.get("/api/project-inputs").json()
    kinds = {p["kind"] for p in bad["problems"]}
    assert {"waivers", "recipe"} <= kinds, bad["problems"]
    assert any("gone_waivers" in p["message"] for p in bad["problems"] if p["kind"] == "waivers")
    assert bad["recipes"][0]["file"].endswith("missing.yaml") and "error" in bad["recipes"][0]


def test_bulk_select_pattern_is_resolved_when_planned(design, tmp_path):
    """A bulk operation with `select` keeps the search, not the paths: it plans like the explicit list and a bad pattern is refused."""
    root, c = env(design, tmp_path, "sel")
    q = "kind:port name:data_i def:gpc_top"
    hits = [h["path"] for h in c.get("/api/search", params={"q": q}).json()["hits"]]
    assert len(hits) == 4
    explicit = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "ports": hits}]}).json()
    by_sel = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "select": q}]}).json()
    assert by_sel["status"] == explicit["status"] and by_sel["files_affected"] == explicit["files_affected"], (by_sel["status"], explicit["status"])
    assert any("selection" in n and "4 port(s)" in n for n in by_sel["report"]["summary"])
    none = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "select": "kind:port name:nope_*"}]}).json()
    assert none["status"] == "REJECTED"
    wrong = c.post("/api/edit/plan", json={"operations": [{"operation": "bulk_disconnect", "select": "kind:instance def:gpc_top"}]}).json()
    assert wrong["status"] == "REJECTED"


def test_set_top_and_wrap_top_are_validated_edits(design, tmp_path):
    root, c = env(design, tmp_path, "top")
    top = c.get("/api/summary").json()["top"]
    w = c.post("/api/edit/plan", json={"operations": [{"operation": "wrap_top", "module": "chip_top", "instance_name": "u_core"}]}).json()
    assert w["status"] == "VALIDATED", (w["status"], w.get("validation"), [p for p in w["preconditions"] if not p["ok"]])
    assert "chip_top" in w["patch"] and "u_core" in w["patch"] and any("top" in n for n in w["report"]["summary"])
    assert c.post("/api/edit/apply", json={"plan_id": w["plan_id"], "confirm": True}).status_code == 200
    assert c.post("/api/recompile").json()["status"] == "ok"
    assert c.get("/api/summary").json()["top"] == "chip_top"
    assert c.post("/api/edit/plan", json={"operations": [{"operation": "wrap_top", "module": "chip_top"}]}).json()["status"] == "REJECTED"   # exists now
    back = c.post("/api/edit/plan", json={"operations": [{"operation": "set_top", "top": top}]}).json()
    assert back["status"] == "VALIDATED", (back["status"], back.get("validation"))
    assert c.post("/api/edit/plan", json={"operations": [{"operation": "set_top", "top": "nope_mod"}]}).json()["status"] == "REJECTED"
