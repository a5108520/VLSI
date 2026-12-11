"""Up-to-date check: a compile with no changed input is skipped (same snapshot); any real change is found, exactly."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

SOC_V1 = Path(__file__).parents[1] / "regression_designs" / "soc_v1"


def _compile(proj: Path, db: Path, force: bool = False):
    lines: list[str] = []
    with SnapshotStore(db) as st:
        out = CompilationManager(st).compile_project(load_project(proj), progress=lines.append, force=force)
    return out, lines


def _check(proj: Path, db: Path):
    with SnapshotStore(db) as st:
        return CompilationManager(st).check_inputs(load_project(proj))


def test_unchanged_design_is_not_compiled_again_and_changes_are_found(tmp_path):
    root = tmp_path / "soc_v1"
    shutil.copytree(SOC_V1, root, ignore=shutil.ignore_patterns(".socrtl", "__pycache__"))
    proj, db = root / "project.yaml", tmp_path / "design.db"

    first, lines = _compile(proj, db)
    assert first.created and any("normalizing" in x for x in lines)
    assert _check(proj, db).up_to_date

    again, lines = _compile(proj, db)                                   # nothing changed: skipped, same snapshot
    assert not again.created and again.model.snapshot_id == first.model.snapshot_id
    assert any("compile skipped" in x for x in lines) and not any("normalizing" in x for x in lines)

    forced, lines = _compile(proj, db, force=True)                      # --force compiles anyway: same snapshot
    assert not forced.created and forced.model.snapshot_id == first.model.snapshot_id
    assert any("normalizing" in x for x in lines)

    # same bytes written again (an editor's save): the time changed, the content did not -> still up to date
    rtl = sorted((root / "rtl").glob("*.sv"))[0]
    text = rtl.read_bytes()
    rtl.write_bytes(text)
    st = rtl.stat()
    os.utime(rtl, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert _check(proj, db).up_to_date

    # a real edit: found, compiled into a new snapshot, then up to date again
    rtl.write_bytes(text + b"\n// edited\n")
    chk = _check(proj, db)
    assert not chk.up_to_date and chk.changed == [rtl.resolve().as_posix()]
    edited, lines = _compile(proj, db)
    assert edited.created and edited.model.snapshot_id != first.model.snapshot_id
    assert any("changed:" in x and rtl.name in x for x in lines)
    assert _check(proj, db).up_to_date

    # a new file next to the sources (it could shadow an `include`): the folder is reported
    (root / "rtl" / "new_header.svh").write_text("// new\n")
    chk = _check(proj, db)
    assert not chk.up_to_date and any(c.endswith("rtl/ (files added or removed)") for c in chk.changed)
    (root / "rtl" / "new_header.svh").unlink()
    assert _check(proj, db).up_to_date

    # the configuration (a define) changed
    y = proj.read_text(encoding="utf-8")
    proj.write_text(y + "\ndefines:\n  SOME_NEW_DEFINE: \"1\"\n", encoding="utf-8")
    chk = _check(proj, db)
    assert not chk.up_to_date and "configuration" in chk.reason
    proj.write_text(y, encoding="utf-8")

    # a snapshot without an input record (built by an older SoC Builder) is never taken as up to date
    with SnapshotStore(db) as st:
        sid = st.latest_snapshot_id()
        rec = st.get_artifact("build", sid)
        rec.pop("inputs")
        st.put_artifact("build", sid, rec, sid)
    chk = _check(proj, db)
    assert not chk.up_to_date and "no record" in chk.reason


SHOWCASE = Path(__file__).parents[1] / "regression_designs" / "showcase_soc"


def test_unchanged_compiler_runs_are_reused_and_the_log_reads_like_a_compile_log(tmp_path):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli

    root = tmp_path / "showcase_soc"
    shutil.copytree(SHOWCASE, root, ignore=shutil.ignore_patterns(".socrtl", "__pycache__", "logs"))
    proj, db = root / "project.yaml", tmp_path / "design.db"
    run = lambda log: CliRunner().invoke(cli, ["compile", str(proj), "--db", str(db), "-l", str(log)])  # noqa: E731

    r = run(tmp_path / "a.log")
    assert r.exit_code == 0, r.output
    a = (tmp_path / "a.log").read_text(encoding="utf-8")
    for part in ("SoC Builder  Version", "Parsing design file", "VHDL (GHDL)", "SystemVerilog (slang)",
                 "Warning-[", "Top Level Modules:", "       soc_top", "Design summary:", "Diagnostics by code:",
                 "Stage times:", "0 error(s)", "Compilation completed", "CPU time:"):
        assert part in a, part
    assert list(db.parent.glob("design.db.fecache/*.json.gz"))           # the runs are cached next to the database

    # only SystemVerilog edited: both VHDL (GHDL) runs are reused, slang runs, a new snapshot
    sv = root / "rtl" / "cpu.sv"
    sv.write_text(sv.read_text(encoding="utf-8") + "\n// edited\n", encoding="utf-8")
    r = run(tmp_path / "b.log")
    assert r.exit_code == 0, r.output
    b = (tmp_path / "b.log").read_text(encoding="utf-8")
    assert b.count("VHDL (GHDL): 4 file(s) top soc_top: reused") == 2 and "SystemVerilog (slang): 31 file(s) top soc_top ..." in b
    assert "changed: " in b and "cpu.sv" in b and "(new)" in b

    # a VHDL body edited: GHDL runs again (its inputs changed)
    vhd = root / "rtl" / "mux4.vhd"
    vhd.write_text(vhd.read_text(encoding="utf-8") + "\n-- edited\n", encoding="utf-8")
    r = run(tmp_path / "c.log")
    c = (tmp_path / "c.log").read_text(encoding="utf-8")
    assert r.exit_code == 0 and "VHDL (GHDL): 4 file(s) top soc_top ..." in c

    # nothing changed: the whole compile is skipped
    r = run(tmp_path / "d.log")
    d = (tmp_path / "d.log").read_text(encoding="utf-8")
    assert r.exit_code == 0 and "compile skipped" in d and "existing snapshot reused" in d

    # --force: everything compiles again, the cache is not used
    r = CliRunner().invoke(cli, ["compile", str(proj), "--db", str(db), "--force", "-l", str(tmp_path / "e.log")])
    e = (tmp_path / "e.log").read_text(encoding="utf-8")
    assert r.exit_code == 0 and "reused, its inputs" not in e and "compile skipped" not in e


def test_a_compile_log_of_a_project_that_does_not_load(tmp_path):
    from typer.testing import CliRunner

    from socrtl.apps.cli.main import app as cli

    bad = tmp_path / "project.yaml"
    bad.write_text("schema_version: '1.0'\nproject: {name: bad, top: t}\nsources:\n  - language: systemverilog\n"
                   "    files: [missing.sv]\n", encoding="utf-8")
    r = CliRunner().invoke(cli, ["compile", str(bad), "--db", str(tmp_path / "d.db"), "-l", str(tmp_path / "x.log")])
    log = (tmp_path / "x.log").read_text(encoding="utf-8")
    assert r.exit_code != 0 and "Error-[COMPILE-STOPPED]" in log and "missing.sv" in log and "Compilation FAILED" in log


def test_a_copy_of_the_project_in_another_folder_is_not_taken_as_up_to_date(tmp_path):
    a, b = tmp_path / "a" / "soc_v1", tmp_path / "b" / "soc_v1"
    for d in (a, b):
        shutil.copytree(SOC_V1, d, ignore=shutil.ignore_patterns(".socrtl", "__pycache__"))
    db = tmp_path / "design.db"
    _compile(a / "project.yaml", db)
    rtl = sorted((b / "rtl").glob("*.sv"))[0]
    rtl.write_text(rtl.read_text(encoding="utf-8") + "\n// only in b\n", encoding="utf-8")
    chk = _check(b / "project.yaml", db)
    assert not chk.up_to_date and "another project folder" in chk.reason
