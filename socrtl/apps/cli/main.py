"""socrtl / socbuilder command line interface.

Exit codes:  0 ok | 1 design has compile errors (snapshot still recorded, status=failed)
             2 bad project / usage / unknown object | 3 NOT IMPLEMENTED functionality requested
             4 internal error

Database: ``--db``, else $SOCBUILDER_DB, else ``<project dir>/.socrtl/design.db`` for
``compile`` and ``./.socrtl/design.db`` for the query commands. Use a LOCAL disk.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Annotated

import typer

import socrtl
from socrtl.model.persistence import SnapshotStore, StoreError
from socrtl.model.schema import DesignModel, Severity
from socrtl.apps.cli.edit import apply_cmd, diff_cmd, edit_app, replay_cmd, revert_cmd
from socrtl.apps.cli.ip import ip_app
from socrtl.apps.cli.project import project_app
from socrtl.services.check_service import filter_findings, registered_checks, sort_for_display
from socrtl.services.interface_service import find_links
from socrtl.services.compilation_service import (
    CompilationError,
    CompilationManager,
    UnsupportedProjectError,
)
from socrtl.services.project_service import ProjectError, load_project
from socrtl.services.query_service import QueryError, QueryService
from socrtl.services.query_service.models import TraceResult

app = typer.Typer(
    name="socrtl", help="HDLBOX / SoC Builder: compiler-backed SoC query, check and safe-edit platform.",
    no_args_is_help=True, add_completion=False)

from socrtl.apps.cli.dbpath import DEFAULT_DB, record_compile, resolve_db  # noqa: E402
app.add_typer(edit_app, name="edit")
app.add_typer(ip_app, name="ip")
app.add_typer(project_app, name="project")
from socrtl.apps.cli.recipe import recipe_app  # noqa: E402
app.add_typer(recipe_app, name="recipe")
from socrtl.apps.cli.io import io_app  # noqa: E402
app.add_typer(io_app, name="io")
from socrtl.apps.cli.export import build_graph_cmd, export_app, filelist_cmd  # noqa: E402
app.add_typer(export_app, name="export")
app.command("filelist")(filelist_cmd)
app.command("build-graph")(build_graph_cmd)
app.command("apply")(apply_cmd)
app.command("revert")(revert_cmd)
app.command("replay")(replay_cmd)
app.command("diff")(diff_cmd)
DbOpt = Annotated[Path | None, typer.Option("--db", help="SQLite design database "
                                            "(default: $SOCBUILDER_DB or ./.socrtl/design.db). "
                                            "Use a LOCAL disk, not a network share.")]
SnapOpt = Annotated[str | None, typer.Option("--snapshot", help="Snapshot id (default: latest).")]
JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]


def _version(value: bool) -> None:
    if value:
        typer.echo(f"socrtl {socrtl.__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True,
                                          help="Show version and exit.")] = False,
) -> None:
    pass


def fail(msg: str, code: int = 2) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(code)


def query_db(db: Path | None) -> Path:
    p = resolve_db(db)
    if not p.exists():
        raise fail(f"database not found: {p}. Run 'compile' first, or pass --db / set SOCBUILDER_DB.")
    return p


def open_query(db: Path | None, snapshot: str | None) -> tuple[QueryService, SnapshotStore]:
    try:
        store = SnapshotStore(query_db(db), read_only=True)
    except StoreError as exc:
        raise fail(str(exc)) from None
    try:
        return QueryService.from_store(store, snapshot), store
    except (QueryError, StoreError) as exc:
        store.close()
        raise fail(str(exc)) from None


def parse_bits(text: str | None) -> tuple[int, int] | None:
    """'15:8' -> (lo=8, width=8); '3' -> (3, 1)."""
    if text is None:
        return None
    try:
        if ":" in text:
            hi, lo = (int(x) for x in text.split(":"))
            if hi < lo:
                raise ValueError
            return lo, hi - lo + 1
        return int(text), 1
    except ValueError:
        raise fail(f"--bits expects 'msb:lsb' or 'bit', got '{text}'") from None


def format_diagnostic(model: DesignModel, diag_id: str) -> str:
    d = next(x for x in model.diagnostics if x.id == diag_id)
    where = d.location_text or "<no location>"
    if d.region_id:
        r = next(x for x in model.regions if x.id == d.region_id)
        f = next(x for x in model.files if x.id == r.file_id)
        where = f"{f.rel_path}:{r.start_line}:{r.start_col}"
    return f"{where}: {d.severity.value}: {d.message} [{d.code}]"


def summarize(model: DesignModel, created: bool, db_path: Path) -> dict[str, object]:
    return {
        "snapshot_id": model.snapshot_id,
        "status": model.compilation.status.value,
        "new_snapshot": created,
        "database": str(db_path),
        "project": model.project.name,
        "top": model.project.top,
        "counts": {
            "files": len(model.files), "definitions": len(model.definitions),
            "instances": len(model.instances), "ports": len(model.ports),
            "parameters": len(model.parameters), "signals": len(model.signals),
            "port_connections": len(model.port_connections),
            "endpoints": len(model.endpoints), "edges": len(model.edges),
            "resolved_edges": len(model.resolved_edges),
            "errors": model.error_count, "warnings": model.warning_count,
        },
        "diagnostics": [format_diagnostic(model, d.id) for d in model.diagnostics
                        if d.severity != Severity.NOTE],
    }


def _range(lsb: int | None, width: int | None) -> str:
    return "" if lsb is None or width is None else f"[{lsb}+:{width}]"


# ----------------------------------------------------------------- compile
@app.command()
def compile(
    project: Annotated[Path, typer.Argument(help="Path to project.yaml.", exists=False)],
    db: DbOpt = None,
    isolation: Annotated[str, typer.Option(help="inprocess | subprocess (isolated worker).")] = "inprocess",
    force: Annotated[bool, typer.Option("--force", help="Compile even when no input changed since the latest snapshot.")] = False,
    log: Annotated[Path | None, typer.Option("--log", "-l", help="Write a compile log (like a simulator's -l): design files, "
                                             "progress, every error / warning with its source line, summary, times.")] = None,
    json_out: JsonOpt = False,
) -> None:
    """Compile and elaborate a project, then record an immutable design snapshot. When no input changed since the latest
    snapshot (configuration, compiler versions, every file read, its folders), the compile is skipped: same snapshot."""
    if isolation not in ("inprocess", "subprocess"):
        raise fail("--isolation must be 'inprocess' or 'subprocess'")
    from socrtl.services.compilation_service.compile_log import CompileLog

    clog = CompileLog(log, command=" ".join(["socbuilder", *sys.argv[1:]])) if log else None
    try:
        resolved = load_project(project)
    except ProjectError as exc:
        if clog:
            clog.header(project)
            clog.finish(error=str(exc))
        raise fail(str(exc)) from exc
    if clog:
        clog.header(project, resolved)

    env_db = os.environ.get("SOCBUILDER_DB")
    db_path = db or (Path(env_db) if env_db else DEFAULT_DB)  # same default as every other command: ./.socrtl/design.db
    try:
        from socrtl.services import snapshot_service as SS

        with SnapshotStore(db_path) as store:
            prev = store.latest_snapshot_id()
            outcome = CompilationManager(store, isolation=isolation).compile_project(  # type: ignore[arg-type]
                resolved, force=force, progress=clog.progress if clog else None)
            if outcome.created or outcome.model.snapshot_id != prev:
                SS.after_compile(store, prev, outcome.model.snapshot_id, checkpoint=True)  # an explicit build is a checkpoint
    except UnsupportedProjectError as exc:
        if clog:
            clog.finish(error=str(exc))
        raise fail(str(exc), 3) from exc
    except StoreError as exc:
        if clog:
            clog.finish(error=str(exc))
        raise fail(str(exc), 2) from exc
    except CompilationError as exc:
        if clog:
            clog.finish(error=str(exc))
        raise fail(str(exc), 4) from exc
    if clog:
        clog.finish(outcome, database=db_path)
    record_compile(db)  # `--db` given: the other commands in this workspace follow it; not given: forget it

    model = outcome.model
    info = summarize(model, outcome.created, db_path)
    info["notes"] = list(resolved.notes)  # e.g. ignored simulator options of a filelist
    if json_out:
        typer.echo(json.dumps(info, indent=2))
    else:
        c = info["counts"]
        for line in info["diagnostics"]:  # type: ignore[union-attr]
            typer.echo(line)
        for note in resolved.notes:
            typer.echo(f"note: {note}")
        typer.echo(
            f"{'FAILED' if model.error_count else 'OK'}: project '{model.project.name}' "
            f"top '{model.project.top}'\n"
            f"  snapshot : {model.snapshot_id}"
            f"{'' if outcome.created else '  (no input changed; existing snapshot reused)'}\n"
            f"  database : {db_path}\n"
            f"  model    : {c['definitions']} definitions, {c['instances']} instances, "  # type: ignore[index]
            f"{c['ports']} ports, {c['signals']} signals, {c['port_connections']} port connections\n"  # type: ignore[index]
            f"  graph    : {c['endpoints']} endpoints, {c['edges']} connectivity edges "  # type: ignore[index]
            f"(+{c['resolved_edges']} resolved)\n"  # type: ignore[index]
            f"  messages : {c['errors']} errors, {c['warnings']} warnings")  # type: ignore[index]
    raise typer.Exit(1 if model.error_count else 0)


def _free_port(host: str, port: int) -> int:
    """Fail early and helpfully when the port is taken; port 0 asks the OS for a free one."""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError as exc:
            raise fail(f"port {port} on {host} is not available ({exc.strerror or exc}). Another 'serve' may still be "
                       f"running (check: ss -ltnp | grep {port}) - stop it, or use --port <other> / --port 0", 2) from exc
        return int(sock.getsockname()[1])


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Bind address. Default is local only: the GUI "
                                      "shows your RTL, so expose it deliberately (e.g. via an SSH tunnel).")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="TCP port (0 = pick a free one).")] = 8765,
    db: DbOpt = None,
    project: Annotated[Path | None, typer.Option(help="project.yaml used by the edit endpoints (default: the project root recorded in the snapshot).")] = None,
    changes: Annotated[Path | None, typer.Option(help="Where generated change sets are stored (default: <db dir>/changes).")] = None,
    catalog: Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="IP catalog directory (repeatable; default: ip.catalogs of the project).")] = None,
) -> None:
    """Serve the SoC Builder GUI and REST API (OpenAPI at /docs) for the recorded design."""
    path = query_db(db)
    try:
        import uvicorn
    except ImportError:
        raise fail("uvicorn is not installed: pip install 'socrtl[api]'", 3) from None
    from socrtl.apps.api import create_app

    port = _free_port(host, port)
    typer.echo(f"SoC Builder: http://{host}:{port}/   (API docs: /docs)   database: {path}")
    uvicorn.run(create_app(path, project, changes, catalog), host=host, port=port, log_level="warning")


@app.command("app")
def app_cmd(
    project: Annotated[Path | None, typer.Argument(help="project.yaml (default: no project - the window starts empty; "
                                                    "File > Open Project lists the built-in demo and the recent ones).")] = None,
    project_opt: Annotated[Path | None, typer.Option("--project", "-p", help="project.yaml (the same as PROJECT; "
                                                     "Verdi style: socbuilder -gui -project P.yaml).")] = None,
    db: DbOpt = None,
    catalog: Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="IP catalog directory (repeatable).")] = None,
    rebuild: Annotated[bool, typer.Option("--rebuild", help="Compile again before opening.")] = False,
    no_window: Annotated[bool, typer.Option("--no-window", help="Only serve; print the URL.")] = False,
    port: Annotated[int | None, typer.Option("--port", help="Serve on this port (exit code 5 if it is busy; default: a free one).")] = None,
    exit_on_stdin_close: Annotated[bool, typer.Option("--exit-on-stdin-close", help="Stop when stdin closes (used by File > Connect to "
                                                      "Server: the server lives as long as the SSH session).")] = False,
) -> None:
    """The desktop app: serve and open an app window, with no project or with PROJECT (compiled if needed, with progress).
    Also ``socbuilder -gui [-project P.yaml]``. On Linux the window is a native Qt window (no browser): run it from your
    desktop's terminal (ETX, VNC, ssh -X) or in an LSF job like Verdi (bs ... socbuilder -gui -project P.yaml)."""
    try:
        import uvicorn  # noqa: F401
    except ImportError:
        raise fail("uvicorn is not installed: pip install 'socrtl[api]'", 3) from None
    from socrtl.apps.desktop import run_app

    if project is not None and project_opt is not None and project.resolve() != project_opt.resolve():
        raise fail(f"two projects given: {project} and --project {project_opt}")
    p = project or project_opt
    if p is None and no_window:
        raise fail("no project: --no-window needs PATH/TO/project.yaml (without --no-window the window starts with no project)")
    if p is not None and not p.is_file():
        raise fail(f"project file not found: {p}")
    if db is not None:
        os.environ["SOCBUILDER_DB"] = str(db.resolve())
    try:
        code = run_app(p, catalog, rebuild=rebuild, window=not no_window, say=typer.echo, port=port,
                       exit_on_stdin_close=exit_on_stdin_close)
    except (ProjectError, CompilationError, UnsupportedProjectError, StoreError) as exc:
        raise fail(str(exc)) from None
    raise typer.Exit(code)


@app.command()
def doctor(
    no_compile: Annotated[bool, typer.Option("--no-compile", help="Skip the VHDL test compile.")] = False,
    gui: Annotated[bool, typer.Option("--gui", help="Also check the app window: starts Qt WebEngine offscreen (no display "
                                      "needed) and lists any library it cannot load.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Check this installation: SystemVerilog, VHDL (libghdl, GNAT runtime, worker launcher, a real test compile), with
    --gui the app window, and the fix."""
    from socrtl.services.doctor import diagnose, format_report

    rep = diagnose(vhdl_compile=not no_compile, gui=gui)
    typer.echo(json.dumps(rep.as_dict(), indent=2) if as_json else format_report(rep))
    raise typer.Exit(0 if rep.ok else 1)


snapshots_app = typer.Typer(help="List snapshots (kind, estimated size), clean up old ones, auto snapshot on/off.",
                             invoke_without_command=True, no_args_is_help=False)
app.add_typer(snapshots_app, name="snapshots")


@snapshots_app.callback()
def snapshots(ctx: typer.Context, db: DbOpt = None,
              sizes: Annotated[bool, typer.Option("--sizes/--no-sizes", help="Estimate each snapshot's size.")] = True) -> None:
    """List recorded snapshots: kind (checkpoint / auto / working), estimated size, why one is protected."""
    if ctx.invoked_subcommand is not None:
        return
    from socrtl.services import snapshot_service as SS

    try:
        with SnapshotStore(query_db(db), read_only=True) as s:
            rows = SS.listing(s, sizes=sizes)
            use, st = s.file_usage(), SS.settings(s)
    except StoreError as exc:
        raise fail(str(exc)) from None
    for r in rows:
        typer.echo(f"{r['snapshot_id']}  {r['created_at'][:19]}  {r['kind']:<10} {r['status']:6} "
                   + (f"{SS.mb(r['bytes']):>10}  " if sizes else "") + f"{r['project_name']}  top={r['top']}"
                   + (f"  [kept: {r['protected']}]" if r["protected"] else ""))
    typer.echo(f"{len(rows)} snapshot(s); database {SS.mb(use['bytes'])} ({SS.mb(use['free_bytes'])} free inside); "
               f"auto snapshot {'on' if st['auto'] else 'off'}")


@snapshots_app.command("clean")
def snapshots_clean(
    ids: Annotated[list[str] | None, typer.Argument(help="Remove exactly these snapshot ids (any kind; see `socbuilder snapshots`). "
                                                        "Without: the rule options below choose.")] = None,
    db: DbOpt = None,
    yes: Annotated[bool, typer.Option("--yes", help="Remove them (without: only list what would go).")] = False,
    keep_last: Annotated[int, typer.Option("--keep-last", help="Keep the N newest of the candidates.")] = 0,
    older_than: Annotated[float | None, typer.Option("--older-than", help="Only snapshots older than DAYS.")] = None,
    include_checkpoints: Annotated[bool, typer.Option("--checkpoints", help="Checkpoints are candidates too.")] = False,
    keep_auto: Annotated[bool, typer.Option("--keep-auto", help="Keep auto snapshots.")] = False,
    no_compact: Annotated[bool, typer.Option("--no-compact", help="Do not VACUUM afterwards (the space is reused, the file does not shrink).")] = False,
) -> None:
    """Remove snapshots: the ids given, or by rule working and auto ones (never the latest, the first, or one a selection
    set / export plan uses)."""
    from socrtl.services import snapshot_service as SS

    kw = {"keep_last": keep_last, "older_than_days": older_than, "include_checkpoints": include_checkpoints, "keep_auto": keep_auto,
          "ids": list(ids) if ids else None}
    try:
        with SnapshotStore(query_db(db), read_only=not yes) as s:
            try:
                p = SS.clean(s, compact=not no_compact, **kw) if yes else SS.plan_clean(s, **kw)
            except SS.SnapshotPolicyError as exc:
                raise fail(str(exc)) from exc
    except StoreError as exc:
        raise fail(str(exc)) from None
    for r in p.remove:
        typer.echo(f"  {'removed' if yes else 'would remove'}  {r['snapshot_id']}  {r['created_at'][:19]}  {r['kind']:<10} {SS.mb(r['bytes'])}")
    if not yes:
        typer.echo(f"{len(p.remove)} snapshot(s), about {SS.mb(p.bytes)}; {len(p.keep)} kept. Nothing removed: re-run with --yes.")
    else:
        typer.echo(f"removed {len(p.remove)} snapshot(s); database {SS.mb(p.file_bytes)} -> {SS.mb(p.file_bytes_after)}"
                   + ("" if p.compacted else " (not compacted: the space is reused by later snapshots)"))


@snapshots_app.command("auto")
def snapshots_auto(state: Annotated[str | None, typer.Argument(help="on | off (omit: show).")] = None, db: DbOpt = None) -> None:
    """Auto snapshot: keep a snapshot of every applied change (off: only Build & Check / compile make one to keep)."""
    from socrtl.services import snapshot_service as SS

    try:
        with SnapshotStore(query_db(db), read_only=(state is None)) as s:
            if state is not None:
                if state not in ("on", "off"):
                    raise fail("state must be on or off")
                SS.set_auto(s, state == "on")
            typer.echo(f"auto snapshot {'on' if SS.settings(s)['auto'] else 'off'}")
    except StoreError as exc:
        raise fail(str(exc)) from None


# ------------------------------------------------------------------- query
WaiversOpt = Annotated[Path | None, typer.Option(
    "--waivers", help="Waivers file (default: $SOCBUILDER_WAIVERS, else waivers.yaml in the project folder).")]


def _waivers(model: DesignModel, path: Path | None):
    from socrtl.services.waiver_service import WaiverError, default_path, load, load_all, sources

    wf = path or default_path(model.project.root_dir)
    try:
        return wf, (load(wf) if (path or os.environ.get("SOCBUILDER_WAIVERS")) else load_all(sources(model.project.root_dir)))
    except WaiverError as exc:
        raise fail(f"waivers: {exc}") from None


@app.command()
def check(
    severity: Annotated[str | None, typer.Option(help="Minimum severity: note | warning | error")] = None,
    instance: Annotated[str | None, typer.Option(help="Only this instance and everything below it.")] = None,
    category: Annotated[str | None, typer.Option(help="e.g. connectivity")] = None,
    check_id: Annotated[str | None, typer.Option("--check", help="One check id, e.g. CONN005")] = None,
    no_fail: Annotated[bool, typer.Option("--no-fail", help="Exit 0 even if errors are found.")] = False,
    list_checks: Annotated[bool, typer.Option("--list", help="List available checks and exit.")] = False,
    summary: Annotated[bool, typer.Option("--summary", help="One line per check: severity, active, waived.")] = False,
    explain: Annotated[bool, typer.Option("--explain", help="Add what / why / how to fix for each check.")] = False,
    show_waived: Annotated[bool, typer.Option("--show-waived", help="Also list waived findings (marked).")] = False,
    fmt: Annotated[str, typer.Option("--format", help="text | json | csv | html")] = "text",
    out: Annotated[Path | None, typer.Option("--out", help="Write the report to this file (e.g. report.html).")] = None,
    waivers: WaiversOpt = None,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Show the findings of the snapshot (computed at compile time, stored with it), with waivers applied.

    Exit code 1 if any ERROR finding that is not waived is in the selection (CI friendly), unless --no-fail."""
    from socrtl.services import report_service as R
    from socrtl.services.check_service.explain import all_checks
    from socrtl.services.waiver_service import apply as apply_waivers

    if list_checks:
        for c in all_checks():
            typer.echo(f"{c['check']}  {c['category']:13} {c['title']}")
            if explain:
                for k in ("what", "why", "fix"):
                    if c[k]:
                        typer.echo(f"    {k:4}: {c[k]}")
        return
    fmt = "json" if json_out else fmt.lower()
    if fmt not in ("text", "json", "csv", "html"):
        raise fail("--format must be text, json, csv or html")
    sev = None
    if severity is not None:
        try:
            sev = Severity(severity.lower())
        except ValueError:
            raise fail("--severity must be note, warning or error") from None
    q, store = open_query(db, snapshot)
    store.close()
    wf, ws = _waivers(q.model, waivers)
    sel = sort_for_display(filter_findings(q.model.check_findings, sev, instance, category, check_id))
    applied = apply_waivers(sel, ws)
    rep = R.build(q.model, applied, str(wf) if ws else None)
    errors = sum(1 for f in applied.active if f.severity in (Severity.ERROR, Severity.FATAL))
    if fmt == "json" and out is None:
        from socrtl.services.waiver_service import finding_row

        rows = [finding_row(f, w) for f, w in applied.rows if w is None or show_waived]
        typer.echo(json.dumps(rows, indent=2))
    elif fmt == "text" and out is None:
        if summary:
            typer.echo(R.render_summary(rep))
        else:
            typer.echo(R.render_text(rep, show_waived=show_waived, explain=explain))
        typer.echo(R.footer(rep))
    else:
        text = {"json": R.render_json, "csv": R.render_csv, "html": R.render_html,
                "text": lambda r: R.render_text(r, show_waived=show_waived, explain=explain) + "\n" + R.footer(r)}[fmt](rep)
        if out is None:
            typer.echo(text)
        else:
            out.write_text(text, encoding="utf-8")
            typer.echo(f"report written: {out}  ({R.footer(rep)})")
    raise typer.Exit(1 if errors and not no_fail else 0)


@app.command()
def waive(
    check_id: Annotated[str, typer.Argument(help="Check id (CONN007) or a glob / regex over check ids.")],
    reason: Annotated[str, typer.Option("--reason", help="Why this is acceptable (required).")],
    where: Annotated[str | None, typer.Option("--where", help="Instance / endpoint scope (covers everything below); "
                                                              "glob / regex allowed.")] = None,
    fingerprint: Annotated[str | None, typer.Option("--fingerprint", help="Exactly one finding (its id).")] = None,
    by: Annotated[str | None, typer.Option("--by", help="Who reviewed it.")] = None,
    until: Annotated[str | None, typer.Option("--until", help="Expiry date YYYY-MM-DD.")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show what it would cover; write nothing.")] = False,
    waivers: WaiversOpt = None, db: DbOpt = None, snapshot: SnapOpt = None,
) -> None:
    """Record a reviewed finding (or a group of them) in the waivers file, with the reason. Not an RTL edit."""
    from socrtl.services.waiver_service import Waiver, WaiverError, _make, add, apply as apply_waivers

    q, store = open_query(db, snapshot)
    store.close()
    wf, ws = _waivers(q.model, waivers)
    if wf is None:
        raise fail("no waivers file: pass --waivers FILE")
    entry = {"check": check_id, "where": where, "fingerprint": fingerprint, "reason": reason, "by": by, "until": until}
    try:
        w: Waiver = _make(len(ws), {k: v for k, v in entry.items() if v})
    except WaiverError as exc:
        raise fail(str(exc)) from None
    covered = [f for f, x in apply_waivers(q.model.check_findings, [w]).rows if x is not None]
    already = {f.id for f, x in apply_waivers(q.model.check_findings, ws).rows if x is not None}
    new = [f for f in covered if f.id not in already]
    for f in covered:
        typer.echo(f"  {f.check_id} {f.severity.value:7} {f.endpoint_path or f.instance_path or ''}"
                   + ("   (already waived)" if f.id in already else ""))
    if not covered:
        raise fail("this waiver covers no finding of the snapshot (check the id / --where / --fingerprint)")
    if dry_run:
        typer.echo(f"would waive {len(new)} finding(s) ({len(covered)} covered) in {wf}")
        return
    try:
        add(wf, entry)
    except WaiverError as exc:
        raise fail(str(exc)) from None
    typer.echo(f"waived {len(new)} finding(s) ({len(covered)} covered) - recorded in {wf}")


@app.command()
def interfaces(
    instance: Annotated[str | None, typer.Option(help="Only this instance and below.")] = None,
    protocol: Annotated[str | None, typer.Option(help="e.g. AXI4, APB, clock, reset")] = None,
    source: Annotated[str | None, typer.Option(help="SV_INTERFACE | IP_MANIFEST | USER_DEFINED | INFERRED")] = None,
    links: Annotated[bool, typer.Option("--links", help="Show connected interface pairs with the compatibility table.")] = False,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """List logical interfaces (grouped ports) and, with --links, how they connect."""
    q, store = open_query(db, snapshot)
    store.close()
    m = q.model
    inst_by_id = {i.id: i for i in m.instances}
    groups = [g for g in m.interface_groups
              if (instance is None or inst_by_id[g.instance_id].path == instance
                  or inst_by_id[g.instance_id].path.startswith(instance + "."))
              and (protocol is None or g.protocol.lower() == protocol.lower())
              and (source is None or g.source == source.upper())]
    if links:
        ls = [l for l in find_links(m, tuple(groups) if (instance or protocol or source) else None)]
        if json_out:
            typer.echo(json.dumps([{"source": l.a.id, "target": l.b.id, "status": l.status,
                                    "rows": [r.__dict__ for r in l.rows]} for l in ls], indent=2))
            return
        if not ls:
            typer.echo("no connected interfaces")
        for l in ls:
            typer.echo(f"{l.a.id.removeprefix('if:')}  ->  {l.b.id.removeprefix('if:')}   [{l.status}]")
            for r in l.rows:
                typer.echo(f"  {r.check:30} {r.left:>14}  {r.right:<14} {r.status}"
                           f"{'  ' + r.detail if r.detail else ''}")
        return
    if json_out:
        typer.echo(json.dumps([g.model_dump(mode="json") for g in groups], indent=2))
        return
    for g in groups:
        path = inst_by_id[g.instance_id].path
        miss = f"  MISSING required: {', '.join(g.missing_required)}" if g.missing_required else ""
        par = " ".join(f"{k}={v}" for k, v in g.parameters.items())
        typer.echo(f"{path}/{g.name:14} {g.protocol:10} {g.role or '-':7} {g.source:13} "
                   f"{len(g.members):>3} port(s)  {par}{miss}")
    typer.echo(f"{len(groups)} interface(s)")


@app.command()
def hierarchy(
    depth: Annotated[int, typer.Option(help="Maximum depth.")] = 5,
    root: Annotated[str | None, typer.Option(help="Start at this instance path.")] = None,
    no_group: Annotated[bool, typer.Option("--no-group", help="Do not collapse replicated instances.")] = False,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Show the instance hierarchy (replicated siblings are grouped, e.g. g_gpc[0:3].u_gpc)."""
    q, store = open_query(db, snapshot)
    try:
        rows = q.hierarchy(depth=depth, root=root, group_replicated=not no_group)
    except QueryError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(rows, indent=2))
        return
    for r in rows:
        grp = f"  x{r['group_size']}" if r["group_size"] > 1 else ""
        more = f"  (+{r['child_count']} children)" if r["depth"] >= depth and r["child_count"] else ""
        typer.echo(f"{'  ' * r['depth']}{r['name']}  [{r['definition']}]{grp}{more}")


@app.command()
def show(
    path: Annotated[str, typer.Argument(help="Instance path or endpoint path.")],
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Show an instance (definition, parameters, children, source) or an endpoint."""
    q, store = open_query(db, snapshot)
    try:
        try:
            info = q.get_instance(path)
        except QueryError:
            info = None
        if info is not None:
            data: dict[str, object] = {
                "kind": "instance", "path": info.instance.path,
                "definition": info.definition.name, "ports": info.ports,
                "children": info.children, "parameters": info.parameters,
                "top": info.instance.is_top}
            try:
                s = q.get_source(info.instance.id)
                data["source"] = f"{s.rel_path}:{s.start_line}:{s.start_col}"
            except Exception:  # noqa: BLE001 - source is best effort for display
                pass
        else:
            ei = q.get_endpoint(path)
            e, s = ei.endpoint, ei.summary
            data = {"kind": e.kind.value, "path": e.path, "instance": ei.instance_path,
                    "direction": e.direction.value if e.direction else None, "width": e.width,
                    "range": None if e.msb is None else f"[{e.msb}:{e.lsb}]",
                    "drivers": s.in_edges if s else 0, "loads": s.out_edges if s else 0,
                    "fully_driven": s.fully_driven if s else None}
            try:
                src = q.get_source(e.id)
                data["source"] = f"{src.rel_path}:{src.start_line}:{src.start_col}"
            except Exception:  # noqa: BLE001
                pass
    except QueryError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(data, indent=2))
    else:
        for k, v in data.items():
            typer.echo(f"{k:13}: {v}")


@app.command()
def ports(
    instance: Annotated[str, typer.Argument(help="Instance path.")],
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """List an instance's ports with their connections."""
    q, store = open_query(db, snapshot)
    try:
        rows = q.list_ports(instance)
    except QueryError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps([r.model_dump() for r in rows], indent=2))
        return
    typer.echo(f"{'PORT':18} {'DIR':9} {'WIDTH':>5}  {'DRV':>3} {'LD':>3}  CONNECTED TO")
    for r in rows:
        conn = r.expression if r.connected else "-- unconnected --"
        typer.echo(f"{r.name:18} {r.direction:9} {r.width if r.width else '?':>5}  "
                   f"{r.drivers:>3} {r.loads:>3}  {conn}")


def _hops(label: str, hops, none_msg: str) -> None:
    if not hops:
        typer.echo(none_msg)
        return
    typer.echo(f"{len(hops)} {label}:")
    for h in hops:
        via = f"  via {len(h.via)} hop(s): {' > '.join(h.via)}" if h.via else ""
        typer.echo(f"  {h.path}{_range(h.lo, h.width)}  {h.kind}/{h.mapping}"
                   f"{'  (' + h.detail + ')' if h.detail else ''}{via}")


@app.command()
def drivers(
    endpoint: Annotated[str, typer.Argument(help="Endpoint path, e.g. soc_top.u_gpu.reset_n")],
    bits: Annotated[str | None, typer.Option(help="Bit range 'msb:lsb' or 'bit'.")] = None,
    resolved: Annotated[bool, typer.Option("--resolved", help="Ultimate drivers through pass-through hierarchy.")] = False,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Find what drives an endpoint (direct hops, or --resolved ultimate drivers)."""
    q, store = open_query(db, snapshot)
    try:
        hops = q.find_drivers(endpoint, parse_bits(bits), resolved)
    except QueryError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps([h.model_dump() for h in hops], indent=2))
    else:
        _hops("driver(s)" + (" (resolved)" if resolved else ""), hops,
              "no drivers (primary input, unconnected, or driven outside the modeled wiring)")


@app.command()
def loads(
    endpoint: Annotated[str, typer.Argument(help="Endpoint path, e.g. soc_top.scan_mode")],
    bits: Annotated[str | None, typer.Option(help="Bit range 'msb:lsb' or 'bit'.")] = None,
    resolved: Annotated[bool, typer.Option("--resolved", help="Final loads through pass-through hierarchy.")] = False,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Find what an endpoint drives (direct hops, or --resolved final loads)."""
    q, store = open_query(db, snapshot)
    try:
        hops = q.find_loads(endpoint, parse_bits(bits), resolved)
    except QueryError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps([h.model_dump() for h in hops], indent=2))
    else:
        _hops("load(s)" + (" (resolved)" if resolved else ""), hops, "no loads (unused)")


def _print_trace(t: TraceResult) -> None:
    bits = f" bits={t.bits}" if t.bits else ""
    typer.echo(f"trace {t.root}{bits}  direction={t.direction}  mode={t.mode}  "
               f"{len(t.nodes)} node(s), {len(t.edges)} edge(s)")
    by_depth: dict[int, list] = {}
    for n in t.nodes:
        by_depth.setdefault(n.depth, []).append(n)
    for d in sorted(by_depth):
        for n in by_depth[d]:
            typer.echo(f"  {'  ' * d}{n.path}  [{n.kind.lower()}{' ' + str(n.width) if n.width else ''}]")
    typer.echo("edges:")
    for e in t.edges:
        extra = f"  ({e.hops} hops via {' > '.join(e.via)})" if e.hops > 1 else ""
        typer.echo(f"  {e.source}{_range(e.source_lsb, e.width)} -> "
                   f"{e.target}{_range(e.target_lsb, e.target_width or e.width)}  "
                   f"{e.kind}/{e.mapping}{extra}")
    if t.groups:
        typer.echo("replicated groups:")
        for g in t.groups:
            typer.echo(f"  {g.label}   {g.count} endpoints")
    for n in t.notes:
        typer.echo(f"note: {n}")
    if t.truncated:
        typer.echo(f"TRUNCATED: more connectivity exists beyond --depth {t.max_depth} / "
                   f"--max-nodes {t.max_nodes}")


@app.command()
def trace(
    endpoint: Annotated[str, typer.Argument(help="Endpoint path.")],
    direction: Annotated[str, typer.Option(help="loads | drivers | both")] = "both",
    depth: Annotated[int, typer.Option(help="Maximum hops from the endpoint.")] = 10,
    max_nodes: Annotated[int, typer.Option(help="Node cap (never an unbounded graph).")] = 500,
    collapse: Annotated[bool, typer.Option("--collapse", help="Hide pure pass-through hierarchy.")] = False,
    resolved: Annotated[bool, typer.Option("--resolved", help="Driver -> final loads only.")] = False,
    bits: Annotated[str | None, typer.Option(help="Bit range 'msb:lsb' or 'bit'.")] = None,
    no_group: Annotated[bool, typer.Option("--no-group", help="Do not group replicated endpoints.")] = False,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Trace connectivity across hierarchy (every hop preserved unless --collapse/--resolved)."""
    q, store = open_query(db, snapshot)
    try:
        t = q.trace_connectivity(endpoint, direction=direction, max_depth=depth,
                                 max_nodes=max_nodes, preserve_hierarchy=not resolved,
                                 collapse_passthrough=collapse, bits=parse_bits(bits),
                                 group_replicated=not no_group)
    except QueryError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(t.model_dump_json(indent=2))
    else:
        _print_trace(t)


@app.command()
def path(
    source: Annotated[str, typer.Argument(help="Source port / net path, or a pattern (glob * ** ?, regex re:... or /.../).")],
    destination: Annotated[str, typer.Argument(help="Destination path or pattern.")],
    max_paths: Annotated[int, typer.Option(help="Cap on the reported paths (pattern mode).")] = 50,
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Shortest connection path between two endpoints; with patterns, every matching (source, destination) pair."""
    from socrtl.services.pattern import PatternError, is_pattern

    q, store = open_query(db, snapshot)
    try:
        if is_pattern(source) or is_pattern(destination):
            r = q.find_paths(source, destination, max_paths=max_paths)
        else:
            t = q.get_connection_path(source, destination)
            r = {"sources": 1, "destinations": 1, "found": 1 if t.edges or not t.notes else 0,
                 "unconnected_pairs": 0 if t.edges or not t.notes else 1, "truncated": False,
                 "paths": [t.model_dump(mode="json")] if t.edges else [], "notes": list(t.notes)}
    except (QueryError, PatternError) as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(r, indent=2))
        return
    trunc = " - TRUNCATED" if r["truncated"] else ""
    typer.echo(f"{r['found']} path(s) - {r['sources']} source(s) x {r['destinations']} destination(s)"
               f" - {r['unconnected_pairs']} pair(s) not connected{trunc}")
    for p in r["paths"]:
        last = p["edges"][-1]["target"] if p["edges"] else p["root"]
        typer.echo(f"{p['root']} -> {last}  ({len(p['edges'])} hop(s))")
        for e in p["edges"]:
            typer.echo(f"    {e['source']} -> {e['target']}  {e['kind'].lower()}")
    for n in r.get("notes", []):
        typer.echo(f"note: {n}")


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="e.g. 'kind:port name:scan_* scope:soc_top.**.u_gpc dir:input state:open'")],
    limit: Annotated[int, typer.Option(help="Cap on the listed hits.")] = 200,
    output: Annotated[Path | None, typer.Option("--output", "-o", help="Write EVERY hit to this file (not truncated).")] = None,
    fmt: Annotated[str, typer.Option("--format", help="File format for --output: csv | tsv | txt | json.")] = "csv",
    db: DbOpt = None, snapshot: SnapOpt = None, json_out: JsonOpt = False,
) -> None:
    """Pattern search over the elaborated design (the GUI's Pattern Search): glob, regex and filters.
    `kind:signal driver:ff -o flops.csv` writes the flip-flop list."""
    from socrtl.services.search_service import SearchError, export_search, run_search

    q, store = open_query(db, snapshot)
    try:
        if output is not None:
            text, n = export_search(q.model, query, fmt)
            output.write_text(text, encoding="utf-8")
            typer.echo(f"wrote {n} row(s) to {output} ({fmt})")
            return
        r = run_search(q.model, query, limit)
    except SearchError as exc:
        raise fail(str(exc)) from exc
    finally:
        store.close()
    if json_out:
        typer.echo(json.dumps(r, indent=2))
        return
    typer.echo(f"{r['total']} hit(s) for {r['query']}{' (list truncated)' if r['truncated'] else ''}")
    for h in r["hits"]:
        typer.echo(f"  {h['path']}  {h['state'].lower()}{'  ' + h['direction'] if h['direction'] else ''}"
                   f"{'  [' + str(h['width']) + ']' if h['width'] else ''}")



@app.command("review")
def review_cmd(
    since: Annotated[str | None, typer.Option("--since", help="Compare from this snapshot (id or its start; default: "
                                              "the first build in the database = the baseline).")] = None,
    title: Annotated[str | None, typer.Option("--title", "-t", help="Title; also names the report folder.")] = None,
    out: Annotated[Path | None, typer.Option("--out", "-o", help="Folder to put the report folder in (default: "
                                             "review.reports_dir of project.yaml, else reports/changes next to it).")] = None,
    project: Annotated[Path | None, typer.Option("--project", help="project.yaml (default: ./project.yaml, else the "
                                                 "latest snapshot's project folder).")] = None,
    changes: Annotated[Path | None, typer.Option("--changes", help="Change-set folder (default: changes/ next to the "
                                                 "database).")] = None,
    no_structure: Annotated[bool, typer.Option("--no-structure", help="Leave out the design structure comparison "
                                               "(faster on big designs).")] = False,
    equiv: Annotated[bool, typer.Option("--equiv", help="Also check the equivalence of the changed modules (like "
                                        "'socbuilder equiv') and put the result in the report.")] = False,
    ref: Annotated[str | None, typer.Option("--ref", help="Only the changes of these ECRs (e.g. ECR0001 or 'ECR0001,ECR0002'; '(no ECR)': those applied without one).")] = None,
    db: DbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Change report: every change since the baseline build (by SoC Builder or outside it) and the change log (ECR, why,
    who, when) in ONE report.html (print = PDF); also changes.patch, before/ + after/ (vimdiff), change-log.csv,
    report.yaml, README.txt in reports/changes/changes_<what>_<date_time>/."""
    from socrtl.services import review_service as RV

    dbp = resolve_db(db)
    if not dbp.exists():
        typer.echo(f"error: database not found: {dbp}. Run 'compile' first.", err=True)
        raise typer.Exit(2)
    proj = _review_project(dbp, project)
    eq = None
    if equiv:
        from socrtl.services import equiv_service as EQ

        try:
            eq = EQ.check(proj, dbp, changes or dbp.resolve().parent / "changes", since=since or "baseline",
                          say=lambda m: typer.echo(m, err=True))
        except (EQ.EquivError, StoreError) as exc:
            typer.echo(f"error: equivalence check: {exc}", err=True)
            raise typer.Exit(2) from exc
    try:
        r = RV.report(proj.root_dir, dbp, changes or dbp.resolve().parent / "changes",
                      out or RV.default_out(proj.root_dir, proj.reports_dir), since=since, title=title,
                      structure=not no_structure, equiv=eq, ref=ref, trace=_trace_settings(proj))
    except (RV.ReviewError, StoreError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    if as_json:
        typer.echo(json.dumps(r, indent=1, default=str))
        return
    s = r["summary"]
    typer.echo(f"review report: {r['folder']}")
    typer.echo(f"  {s['files']} file(s) changed since snapshot {r['compared']['from']['snapshot']} "
               f"({r['compared']['from']['what']}): {s['by_socbuilder']} by SoC Builder, {s['outside_socbuilder']} "
               f"outside SoC Builder; +{s['added_lines']} -{s['removed_lines']} lines")
    for f in r["files"]:
        typer.echo(f"    {f['path']}  ({f['status']}, +{f['added']} -{f['removed']})  # {f['source']}"
                   + ("" if f["diff"] == "full" else f"; {f['diff']}"))
    typer.echo(f"  open {r['html']}")


def _trace_settings(proj):
    from socrtl.services import trace_service as TR

    return TR.settings(proj)


ecr_app = typer.Typer(help="Traceability: the ECR / RFQ numbers of the applied changes and the change record.",
                      invoke_without_command=True, no_args_is_help=False)
app.add_typer(ecr_app, name="ecr")


@ecr_app.callback()
def ecr_cmd(
    ctx: typer.Context,
    ref: Annotated[str | None, typer.Option("--ref", help="Only these requests (e.g. ECR0001 or 'ECR0001,ECR0002'; '(no ECR)': the changes "
                                            "without one).")] = None,
    write: Annotated[bool, typer.Option("--write", "-w", help="Also write the change report (like 'socbuilder review "
                                        "--ref ...'): one report.html with the change log and the diffs, change-log.csv, "
                                        "report.yaml.")] = False,
    project: Annotated[Path | None, typer.Option("--project", help="project.yaml.")] = None,
    changes: Annotated[Path | None, typer.Option("--changes", help="Change-set folder (default: changes/ next to the "
                                                 "database).")] = None,
    db: DbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """The change record: every applied change set with its ECR numbers, reason and author, and a summary per ECR."""
    if ctx.invoked_subcommand is not None:
        return
    from socrtl.services import trace_service as TR

    dbp = resolve_db(db)
    proj = _review_project(dbp, project)
    rec = TR.change_record(changes or dbp.resolve().parent / "changes", TR.settings(proj), ref)
    files = None
    if write:
        from socrtl.services import review_service as RV

        try:
            r = RV.report(proj.root_dir, dbp, changes or dbp.resolve().parent / "changes",
                          RV.default_out(proj.root_dir, proj.reports_dir), ref=ref, trace=TR.settings(proj))
        except (RV.ReviewError, StoreError) as exc:
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(2) from exc
        files = {"html": r["html"], "csv": f"{r['folder']}/change-log.csv", "yaml": f"{r['folder']}/report.yaml"}
    if as_json:
        typer.echo(json.dumps({**rec, **({"written": files} if files else {})}, indent=1, default=str))
        return
    c = rec["counts"]
    typer.echo(f"{c['change_sets']} applied change set(s), {c['reverted']} reverted, {c['refs']} ECR(s), "
               f"{c['without_ref']} without an ECR")
    for g in rec["by_ref"]:
        typer.echo(f"  {g['ref']:<12} {g['applied']} applied" + (f", {g['reverted']} reverted" if g["reverted"] else "")
                   + f"  {len(g['files'])} file(s)" + (f"  {g['link']}" if g.get("link") else ""))
    for r in rec["rows"]:
        typer.echo(f"    {r['applied_at'][:16]}  {' '.join(r['refs']) or '(no ECR)':<12} {r['summary'][:70]}"
                   + (f"  - {r['reason'][:50]}" if r["reason"] else "") + ("  [reverted]" if r["state"] == "reverted" else "")
                   + f"  changes/{r['change_set']}")
    if files:
        typer.echo(f"  written: {files['html']}")


@ecr_app.command("amend")
def ecr_amend_cmd(
    change_set: Annotated[str, typer.Argument(help="Change-set id (or its folder).")],
    ref: Annotated[list[str] | None, typer.Option("--ref", help="The right ECR number(s) (repeatable).")] = None,
    reason: Annotated[str | None, typer.Option("--reason", help="Why (when there is no ECR).")] = None,
    project: Annotated[Path | None, typer.Option("--project", help="project.yaml.")] = None,
    changes: Annotated[Path | None, typer.Option("--changes", help="Change-set folder.")] = None,
    db: DbOpt = None,
) -> None:
    """Correct the ECR numbers of an applied change set (recorded as an amendment; the change set is not rewritten)."""
    from socrtl.services import trace_service as TR

    dbp = resolve_db(db)
    d = Path(change_set)
    if not d.is_dir():
        d = (changes or dbp.resolve().parent / "changes") / change_set
    if not d.is_dir():
        typer.echo(f"error: no change set {change_set}", err=True)
        raise typer.Exit(2)
    try:
        t = TR.amend(TR.settings(_review_project(dbp, project)), d, ref, reason)
    except TR.TraceError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"change set {d.name}: {' '.join(t['refs']) or 'no ECR'}" + (f" - {t['reason']}" if t["reason"] else ""))


def _review_project(dbp: Path, project: Path | None):
    """--project, else ./project.yaml, else the latest snapshot's project folder (review, equiv)."""
    pf = project or (Path("project.yaml") if Path("project.yaml").is_file() else None)
    if pf is None:
        try:
            with SnapshotStore(dbp, read_only=True) as store:
                sid = store.latest_snapshot_id()
                pf = Path(store.load_head(sid).project.root_dir) / "project.yaml" if sid else None
        except StoreError as exc:
            raise fail(str(exc)) from None
    if pf is None or not Path(pf).is_file():
        typer.echo("error: cannot find project.yaml: pass --project, or run from the project folder", err=True)
        raise typer.Exit(2)
    try:
        return load_project(Path(pf))
    except ProjectError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc


@app.command("equiv")
def equiv_cmd(
    scope: Annotated[str | None, typer.Option("--scope", "-s", help="Instance path to check under (default: the whole "
                                              "design), e.g. soc_top.u_cluster.")] = None,
    since: Annotated[str | None, typer.Option("--since", help="Compare with this snapshot: id or its start, 'baseline' "
                                              "(the first build) or 'previous' (default: the previous build).")] = None,
    out: Annotated[Path | None, typer.Option("--out", "-o", help="Folder for the result folder (default: "
                                             "reports/equiv next to project.yaml).")] = None,
    depth: Annotated[int, typer.Option("--depth", help="Clock cycles the proof looks at (equiv_simple / "
                                       "equiv_induct -seq).")] = 8,
    jobs: Annotated[int, typer.Option("--jobs", "-j", help="Modules checked at the same time.")] = 2,
    project: Annotated[Path | None, typer.Option("--project", help="project.yaml (default: ./project.yaml, else the "
                                                 "latest snapshot's project folder).")] = None,
    changes: Annotated[Path | None, typer.Option("--changes", help="Change-set folder (default: changes/ next to the "
                                                 "database).")] = None,
    db: DbOpt = None,
    as_json: JsonOpt = False,
) -> None:
    """Equivalence check of every module that changed since the previous build (``--since baseline``: since the first
    build; or a snapshot) (SystemVerilog and VHDL), each on its
    own with its sub-instances as black boxes. Exit 0 when every changed module is EQUIVALENT (or none changed), 1
    otherwise (NOT PROVEN, INTERFACE CHANGED, NOT CHECKED), 2 when it cannot run."""
    from socrtl.services import equiv_service as EQ

    dbp = resolve_db(db)
    if not dbp.exists():
        typer.echo(f"error: database not found: {dbp}. Run 'compile' first.", err=True)
        raise typer.Exit(2)
    proj = _review_project(dbp, project)
    try:
        r = EQ.check(proj, dbp, changes or dbp.resolve().parent / "changes", scope=scope, since=since,
                     out_root=out, depth=depth, jobs=jobs, say=(lambda m: None) if as_json else typer.echo)
    except (EQ.EquivError, StoreError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    if as_json:
        typer.echo(json.dumps(r, indent=1, default=str))
    else:
        s = r["summary"]
        typer.echo(f"{s['EQUIVALENT']} equivalent, {s['NOT PROVEN']} not proven, {s['INTERFACE CHANGED']} interface "
                   f"changed, {s['NOT CHECKED']} not checked; {s['unchanged']} unchanged ({r['seconds']}s)")
        for m in r["modules"]:
            if m["verdict"] != EQ.EQUIVALENT:
                for d in m["differences"][:10]:
                    typer.echo(f"    {m['module']}: {d}")
        typer.echo(f"  result: {r['folder']}")
    raise typer.Exit(0 if all(m["verdict"] == EQ.EQUIVALENT for m in r["modules"]) else 1)

def _long_options() -> set[str]:
    """Every ``--name`` option of every command (for the Verdi-style single-dash spelling)."""
    import click

    out: set[str] = set()

    def walk(cmd: click.Command) -> None:
        for prm in cmd.params:
            out.update(o for o in [*getattr(prm, "opts", []), *getattr(prm, "secondary_opts", [])] if o.startswith("--"))
        for sub in getattr(cmd, "commands", {}).values():
            walk(sub)

    walk(typer.main.get_command(app))
    return out


def _commands() -> set[str]:
    """The top-level command names (``doctor``, ``compile``, ...)."""
    return set(getattr(typer.main.get_command(app), "commands", {}) or {})


def verdi_argv(argv: list[str]) -> list[str]:
    """Verdi-style command lines, as EDA tools are started::

        socbuilder -gui [-project P.yaml] [-rebuild]   ->  socbuilder app [--project P.yaml] [--rebuild]
        socbuilder -batch compile -project P.yaml      ->  socbuilder compile --project P.yaml
        socbuilder -version / -help                    ->  --version / --help

    A single-dash word becomes ``--word`` only when some command has that option (``-o DIR``, ``-t TITLE`` stay as they
    are); ``-opt=value`` too. Nothing after ``--`` is touched. After a command (``doctor --gui``) ``-gui`` is that
    command's own option, not the window switch."""
    if not argv:
        return argv
    known = None
    out: list[str] = []
    gui = False
    cmds: set[str] | None = None
    command = False                                   # a command word was seen: -gui belongs to it
    for i, a in enumerate(argv):
        if a == "--":
            out += argv[i:]
            break
        low = a.lower()
        if low in ("-gui", "--gui"):
            if command:
                out.append("--gui")
            else:
                gui = True
            continue
        if not command and not a.startswith("-"):
            cmds = _commands() if cmds is None else cmds
            command = a in cmds and a != "app"
        if low in ("-batch", "--batch"):
            continue
        if len(a) > 2 and a[0] == "-" and a[1] != "-" and a[1].isalpha():
            known = _long_options() if known is None else known
            name, eq, val = a.partition("=")
            if "-" + name in known:
                a = "-" + name + eq + val
        out.append(a)
    if gui and (not out or out[0] != "app"):
        out = ["app", *out]
    return out


def main() -> None:
    """The ``socbuilder`` command (also ``python -m socrtl.apps.cli.main``): Verdi-style single-dash options accepted."""
    sys.argv[1:] = verdi_argv(sys.argv[1:])
    try:
        app()
    except StoreError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
