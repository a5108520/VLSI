"""Output runs over REST: /api/outputs/run, /api/review and /api/export/dossier with `run` write into one run folder."""

from __future__ import annotations

import warnings
from pathlib import Path

from socrtl.services import outputs as OUT

from .test_review import env  # noqa: F401  (helper: a compiled soc_v1 + a TestClient)

warnings.filterwarnings("ignore", category=DeprecationWarning)


def test_review_and_dossier_go_into_one_run(design, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_OUTPUT_DIR", str(tmp_path / "outs"))
    root, _db, c = env(design, tmp_path, "r")
    run = c.post("/api/outputs/run", json={"what": "gpu"}).json()
    run_path = Path(run["path"])
    assert run_path.parent == tmp_path / "outs" and run["run"].startswith("out_gpu_")

    rv = c.post("/api/review", json={"title": "scan", "run": run["path"]})
    assert rv.status_code == 200, rv.text
    assert Path(rv.json()["folder"]).parent == run_path / "changes"

    dos = c.post("/api/export/dossier", json={"scope": "soc_top.u_cluster.u_accel.u_gpu", "run": run["path"],
                                              "include_changes": False})
    assert dos.status_code == 200, dos.text
    assert dos.json()["run"] == run["run"]
    assert any((run_path / "dossier").glob("dossier_*.html"))

    kinds = [o["kind"] for o in OUT.load(run_path)["outputs"]]
    assert kinds == ["changes", "dossier"]
    listed = c.get("/api/outputs").json()
    assert [r["run"] for r in listed["runs"]] == [run["run"]]
    assert (tmp_path / "outs" / "index.html").is_file()


def test_review_without_run_keeps_the_reports_folder(design, tmp_path, monkeypatch):
    monkeypatch.setenv("SOCBUILDER_OUTPUT_DIR", str(tmp_path / "outs"))
    root, _db, c = env(design, tmp_path, "n")
    r = c.post("/api/review", json={"title": "plain"}).json()
    assert Path(r["folder"]).parent == root / "reports" / "changes"
    assert not (tmp_path / "outs").exists()