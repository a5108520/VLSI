"""`socbuilder export | filelist | build-graph`: RTL export and selected-block filelist generation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from socrtl.apps.cli.dbpath import resolve_db
from socrtl.services.export_service import (
    ClosureMode,
    ExportError,
    ExportMode,
    ExportRequest,
    FilelistRequest,
    Materialization,
    PathStyle,
    TopStrategy,
    explain_closure_source,
    filelist_text,
    find_source,
    load_baseline,
    load_context,
    plan_export,
    resolve_closure,
    run_export,
    selection_from,
    SetError,
    load_plan,
    load_set,
    save_plan,
    save_set,
)
from socrtl.model.persistence import SnapshotStore

export_app = typer.Typer(help="Export RTL (full / selected block / changed files) as a validated, standalone tree.",
                         no_args_is_help=True)

DbOpt = Annotated[Path | None, typer.Option("--db", help="Design database (default: $SOCBUILDER_DB or ./.socrtl/design.db).")]
SnapOpt = Annotated[str | None, typer.Option("--snapshot", help="Snapshot id (default: latest).")]
ProjOpt = Annotated[Path | None, typer.Option("--project", help="project.yaml (default: the snapshot's project root).")]
SelOpt = Annotated[list[str], typer.Option("--select", help="Instance path to export (repeatable, glob * ** allowed in the path).")]


def _fail(msg: str, code: int = 2) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(code)


def _db(db: Path | None) -> Path:
    p = resolve_db(db)
    if not p.exists():
        raise _fail(f"database not found: {p}. Run 'compile' first.")
    return p


def _ctx(db, snapshot, project):
    try:
        return load_context(_db(db), snapshot, project)
    except ExportError as exc:
        raise _fail(str(exc)) from exc


SetOpt = Annotated[str | None, typer.Option("--set", help="A saved selection set (see `export set save`) instead of --select.")]


def _sel(model, db, select, set_name, whole=False):
    if set_name:
        if select:
            raise _fail("give --set OR --select, not both")
        try:
            with SnapshotStore(_db(db)) as st:
                return load_set(st, model, set_name)
        except SetError as exc:
            raise _fail(str(exc)) from exc
    try:
        return selection_from(model, select, whole)
    except Exception as exc:  # SelectionError: unknown instance / empty pattern
        raise _fail(str(exc)) from exc


def _boundary(actions: list[str]) -> dict[str, dict[str, str]]:
    """--boundary NET=expose | NET=tie:0 | NET=exclude"""
    out: dict[str, dict[str, str]] = {}
    for a in actions:
        net, _, act = a.partition("=")
        if not act:
            raise _fail(f"--boundary expects NET=expose|tie:VALUE|exclude, got {a!r}")
        kind, _, val = act.partition(":")
        k = {"expose": "EXPOSE_AS_PORT", "tie": "EXPLICIT_TIE", "exclude": "EXCLUDE"}.get(kind)
        if k is None:
            raise _fail(f"unknown boundary action {kind!r} (KEEP_INTERFACE / BLACKBOX_BOUNDARY are NOT IMPLEMENTED)")
        out[net] = {"action": k, **({"tie": val} if val else {})}
    return out


@export_app.command("run")
def run_cmd(out: Annotated[Path, typer.Argument(help="Output directory (created atomically).")],
            mode: Annotated[ExportMode, typer.Option(help="FULL | SELECTION | STANDALONE | CHANGED")] = ExportMode.SELECTION,
            select: SelOpt = [],  # noqa: B006
            set_name: SetOpt = None,
            include_binds: Annotated[bool, typer.Option("--include-binds", help="Also include bind files that target the selected modules (and their checkers).")] = False,
            plan_id: Annotated[str | None, typer.Option("--plan-id", help="Run a stored plan; refused when the design changed since.")] = None,
            materialization: Annotated[Materialization, typer.Option("--materialize", help="COPY | SYMLINK | HYBRID")] = Materialization.COPY,
            wrapper: Annotated[str | None, typer.Option(help="Name of the generated wrapper module (several roots).")] = None,
            boundary: Annotated[list[str], typer.Option("--boundary", help="NET=expose|tie:VALUE|exclude (repeatable)")] = [],  # noqa: B006
            boundary_reviewed: Annotated[bool, typer.Option("--boundary-reviewed", help="Confirm the boundary was reviewed.")] = False,
            baseline_snapshot: Annotated[str | None, typer.Option(help="CHANGED: snapshot to compare with.")] = None,
            baseline_dir: Annotated[Path | None, typer.Option(help="CHANGED: tree of the baseline (for changes.patch).")] = None,
            replace: Annotated[bool, typer.Option("--replace", help="Replace an existing output directory.")] = False,
            dry_run: Annotated[bool, typer.Option("--dry-run", help="Plan only: write nothing.")] = False,
            as_json: Annotated[bool, typer.Option("--json")] = False,
            db: DbOpt = None, snapshot: SnapOpt = None, project: ProjOpt = None) -> None:
    """Export. Nothing in the project is modified; the result is validated by compiling the exported tree."""
    model, graph = _ctx(db, snapshot, project)
    base = None
    if mode == ExportMode.CHANGED:
        if not baseline_snapshot:
            raise _fail("--mode CHANGED needs --baseline-snapshot")
        try:
            base = load_baseline(_db(db), baseline_snapshot)
        except Exception as exc:  # unknown snapshot
            raise _fail(f"cannot load baseline snapshot: {exc}") from exc
    stored_hash = None
    if plan_id:
        try:
            with SnapshotStore(_db(db)) as st:
                sreq, entries, stored_hash = load_plan(st, plan_id)
        except SetError as exc:
            raise _fail(str(exc)) from exc
        mode, select, set_name = sreq.mode, entries, None
        materialization, wrapper, boundary_reviewed = sreq.materialization, sreq.wrapper_name, sreq.boundary_reviewed
        baseline_snapshot = sreq.baseline_snapshot_id
        boundary = []
    if mode in (ExportMode.SELECTION, ExportMode.STANDALONE) and not select and not set_name:
        raise _fail(f"--mode {mode.value} needs --select INSTANCE_PATH or --set NAME")
    sel = _sel(model, db, select, set_name, whole=mode in (ExportMode.FULL, ExportMode.CHANGED))
    req = ExportRequest(snapshot_id=model.snapshot_id, mode=mode, output_directory=str(out), materialization=materialization,
                        wrapper_name=wrapper, boundary_actions=_boundary(boundary), boundary_reviewed=boundary_reviewed,
                        include_verification=include_binds, baseline_snapshot_id=baseline_snapshot, baseline_directory=str(baseline_dir) if baseline_dir else None,
                        overwrite_policy="REPLACE" if replace else "FAIL")
    if plan_id:
        req.boundary_actions = sreq.boundary_actions
        req.baseline_directory = sreq.baseline_directory
        if plan_export(model, graph, req, sel, base).plan.reproducibility_hash != stored_hash:
            raise _fail(f"stored plan {plan_id} no longer matches the design (files or configuration changed): plan again")
    try:
        if dry_run:
            plan = plan_export(model, graph, req, sel, base).plan
            v = None
        else:
            plan, v = run_export(model, graph, req, sel, base)
    except ExportError as exc:
        raise _fail(str(exc)) from exc
    with SnapshotStore(_db(db)) as st:
        save_plan(st, plan)
    if as_json:
        typer.echo(json.dumps({"plan": json.loads(plan.model_dump_json()),
                               "validation": json.loads(v.model_dump_json()) if v else None}, indent=2))
    else:
        typer.echo(f"plan id {plan.export_id} (stored: `export run OUT --plan-id {plan.export_id}`)")
        typer.echo(f"export {plan.export_id}  mode {plan.request.mode.value}  status {plan.status}  top {plan.effective_top}")
        for i in plan.items:
            typer.echo(f"  {i.action.value:8} {i.kind.value:17} {i.output_path}")
        for w in plan.warnings:
            typer.echo(f"warning: {w}")
        for b in plan.blockers:
            typer.echo(f"BLOCKED: {b}")
        if v is not None:
            typer.echo(f"validation: {'PASSED' if v.passed else 'FAILED'}  compile {v.compile_status}  elaborate {v.elaborate_status}  "
                       f"hierarchy preserved {v.selected_hierarchy_preserved}  unresolved {v.unresolved_dependencies}")
            for d in v.diagnostics:
                typer.echo(f"  {d}")
            if plan.standalone:
                typer.echo("standalone: yes (the exported tree compiled and elaborated on its own)")
        if dry_run:
            typer.echo("dry run: nothing written")
    if plan.status == "BLOCKED":
        raise typer.Exit(2)
    if v is not None and not v.passed:
        raise typer.Exit(1)


set_app = typer.Typer(help="Named selection sets (stored in the design database).", no_args_is_help=True)
export_app.add_typer(set_app, name="set")


@set_app.command("save")
def set_save(name: Annotated[str, typer.Argument(help="Set name.")], select: SelOpt = [],  # noqa: B006
             db: DbOpt = None, snapshot: SnapOpt = None, project: ProjOpt = None) -> None:
    """Save instance paths / glob patterns (`*`, `**`, `[*]`, `[a:b]`) under NAME. It must select something now."""
    if not select:
        raise _fail("give at least one --select")
    model, _ = _ctx(db, snapshot, project)
    try:
        with SnapshotStore(_db(db)) as st:
            sel = save_set(st, model, name, select)
    except Exception as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"saved set {name}: {len(sel.object_paths)} instance(s)")


@set_app.command("list")
def set_list(db: DbOpt = None) -> None:
    """List the saved sets."""
    with SnapshotStore(_db(db)) as st:
        rows = st.list_artifacts("selection_set")
    for r in rows:
        typer.echo(f"{r['name']:24} {', '.join(r['entries'])}")
    if not rows:
        typer.echo("no selection sets")


@set_app.command("show")
def set_show(name: Annotated[str, typer.Argument()], db: DbOpt = None, snapshot: SnapOpt = None, project: ProjOpt = None) -> None:
    """Resolve a set against the snapshot and list its instances."""
    model, _ = _ctx(db, snapshot, project)
    with SnapshotStore(_db(db)) as st:
        try:
            sel = load_set(st, model, name)
        except SetError as exc:
            raise _fail(str(exc)) from exc
    for p in sel.object_paths:
        typer.echo(p)


@set_app.command("delete")
def set_delete(name: Annotated[str, typer.Argument()], db: DbOpt = None) -> None:
    """Delete a set."""
    with SnapshotStore(_db(db)) as st:
        if not st.delete_artifact("selection_set", name):
            raise _fail(f"no selection set {name!r}")
    typer.echo(f"deleted {name}")


@export_app.command("plans")
def plans_cmd(db: DbOpt = None) -> None:
    """List stored export plans (created by every `export run`, also --dry-run)."""
    with SnapshotStore(_db(db)) as st:
        rows = st.list_artifacts("export_plan")
    for r in rows:
        typer.echo(f"{r['name']}  {r['request']['mode']:10} {r['status']:10} snapshot {r['snapshot_id']}  {', '.join(r['entries'])}")
    if not rows:
        typer.echo("no stored plans")


@export_app.command("explain")
def explain_cmd(file: Annotated[str, typer.Argument(help="Source file (path or name) to explain.")],
                select: SelOpt = [],  # noqa: B006
                set_name: SetOpt = None,
                db: DbOpt = None, snapshot: SnapOpt = None, project: ProjOpt = None) -> None:
    """Why is FILE included in the closure of the selection?"""
    model, graph = _ctx(db, snapshot, project)
    sel = _sel(model, db, select, set_name)
    closure = resolve_closure(model, graph, sel, ClosureMode.COMPILATION)
    src = find_source(graph, file)
    if src is None:
        raise _fail(f"no source matching {file!r}")
    chain = explain_closure_source(closure, src.source_id)
    if not chain:
        typer.echo(f"{src.path.logical} is NOT part of the closure of the selection")
        raise typer.Exit(1)
    typer.echo(f"{src.path.logical} is included because:")
    for c in chain:
        typer.echo(f"  {c}")


def _vars(pairs: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for s in pairs:
        name, sep, folder = s.partition("=")
        if not sep or not name.strip() or not folder.strip():
            raise _fail(f"--var expects NAME=FOLDER, got {s!r}")
        out[name.strip()] = folder.strip()
    return out


def filelist_cmd(out: Annotated[Path | None, typer.Option("-o", "--out", help="Write here (default: stdout).")] = None,
                 select: SelOpt = [],  # noqa: B006
                 set_name: SetOpt = None,
                 include_binds: Annotated[bool, typer.Option("--include-binds", help="Include bind files that target the selected modules.")] = False,
                 fmt: Annotated[str, typer.Option("--format", help="F_FILELIST | YAML")] = "F_FILELIST",
                 closure: Annotated[ClosureMode, typer.Option(help="DEFINITION | ELABORATED | COMPILATION | STANDALONE")] = ClosureMode.COMPILATION,
                 path_style: Annotated[PathStyle, typer.Option(help="RELATIVE | LOGICAL | ABSOLUTE | VARIABLE (${NAME}/... from project.yaml env: and --var)")] = PathStyle.RELATIVE,
                 wrapper: Annotated[str | None, typer.Option(help="Generated wrapper name (several roots).")] = None,
                 boundary: Annotated[list[str], typer.Option("--boundary", help="NET=expose|tie:VALUE|exclude")] = [],  # noqa: B006
                 boundary_reviewed: Annotated[bool, typer.Option("--boundary-reviewed")] = False,
                 var: Annotated[list[str], typer.Option("--var", help="VARIABLE style: NAME=FOLDER, a new project.yaml env: variable for files no variable contains (repeatable; previewed unless --apply-vars).")] = [],  # noqa: B006
                 apply_vars: Annotated[bool, typer.Option("--apply-vars", help="VARIABLE style: write the --var variables to project.yaml env: (otherwise only used for this filelist).")] = False,
                 db: DbOpt = None, snapshot: SnapOpt = None, project: ProjOpt = None) -> None:
    """Generate a VCS/xrun filelist for the selected blocks (a plan first; project.yaml is modified only by --apply-vars)."""
    model, graph = _ctx(db, snapshot, project)
    sel = _sel(model, db, select, set_name)
    req = FilelistRequest(snapshot_id=model.snapshot_id, selection_id=sel.selection_id, closure_mode=closure, output_format=fmt,
                          path_style=path_style, wrapper_name=wrapper, boundary_actions=_boundary(boundary),
                          boundary_reviewed=boundary_reviewed, include_verification_binds=include_binds,
                          top_strategy=TopStrategy.GENERATED_WRAPPER if len(sel.object_paths) > 1 else TopStrategy.EXISTING_COMMON_PARENT)
    try:
        from socrtl.services.export_service.pathvars import path_report, path_variables

        new_vars = _vars(var)
        if (new_vars or apply_vars) and path_style != PathStyle.VARIABLE:
            raise _fail("--var / --apply-vars only apply with --path-style VARIABLE")
        manifest = None
        if path_style == PathStyle.VARIABLE:
            manifest = Path(project) if project else Path(model.project.root_dir) / "project.yaml"
            req = req.model_copy(update={"variables": path_variables(manifest, path_style, new_vars)[0]})
        plan, text = filelist_text(model, graph, sel, req, out.resolve().parent if out else Path.cwd())
        info = path_report(manifest, plan, graph, path_style, new_vars, apply_vars) if manifest is not None else None
    except ExportError as exc:
        raise _fail(str(exc)) from exc
    if info is not None:
        for n, v in info["written_variables"].items():
            typer.echo(f"project.yaml: env: {n}: {v} added", err=True)
        if info["unmapped"]:
            typer.echo(f"note: {len(info['unmapped'])} file(s) are in no variable folder and are written relative", err=True)
            s = info["suggestion"]
            if s:
                typer.echo(f"      to give them a variable: --var {s['name']}={s['folder']}  (--apply-vars keeps it in project.yaml env:)", err=True)
    for w in plan.warnings:
        typer.echo(f"warning: {w}", err=True)
    if plan.blockers:
        for b in plan.blockers:
            typer.echo(f"BLOCKED: {b}", err=True)
        raise typer.Exit(2)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        typer.echo(f"wrote {out}  ({len(plan.compilation_units)} sources, top {plan.effective_top})")
    else:
        typer.echo(text, nl=False)


def build_graph_cmd(as_json: Annotated[bool, typer.Option("--json")] = False,
                    db: DbOpt = None, snapshot: SnapOpt = None, project: ProjOpt = None) -> None:
    """Show the effective build: manifests, sources (ownership/editability), include dirs, defines, configuration hash."""
    model, graph = _ctx(db, snapshot, project)
    if as_json:
        typer.echo(graph.model_dump_json(indent=2))
        return
    typer.echo(f"project {graph.project_name}  top {graph.top}  configuration {graph.configuration_hash[:12]}")
    for m in graph.manifests:
        typer.echo(f"manifest {m.format.value:13} {m.path.logical}  ({len(m.entries)} entries)")
    for s in sorted(graph.sources, key=lambda x: (x.role, x.order_index)):
        typer.echo(f"  {s.role:6} {s.language or '-':14} {s.ownership.value:10} {s.editability.value:9} {s.path.logical}")
    for p in graph.include_dirs:
        typer.echo(f"  incdir {p.logical}")
    for k, v in sorted(graph.defines.items()):
        typer.echo(f"  define {k}" + (f"={v}" if v is not None else ""))
    for d in graph.unresolved:
        typer.echo(f"  UNRESOLVED {d}")

def dossier_inputs(model, graph, scope, db, filelist: bool = True, changes: bool = True):
    """(filelist text, review record, change report page) of a dossier."""
    fl = None
    if filelist:
        try:
            sel = selection_from(model, [scope or model.project.top])
            req = FilelistRequest(snapshot_id=model.snapshot_id, selection_id=sel.selection_id,
                                  closure_mode=ClosureMode("COMPILATION"), output_format="F_FILELIST",
                                  top_strategy="EXISTING_COMMON_PARENT")
            _p, fl, _c = filelist_text(model, graph, sel, req, return_closure=True)
        except Exception as exc:  # noqa: BLE001
            fl = f"(filelist not available for this scope: {exc})"
    review = None
    report_html = None
    if changes:
        try:
            from socrtl.services import review_service as RV

            # exactly the change report (summary, by ECR, change log, diffs), built in memory; change sets in the
            # changes/ folder next to the database, as `socbuilder review` uses
            dbp = _db(db)
            report_html, review = RV.page(Path(model.project.root_dir), dbp, Path(dbp).resolve().parent / "changes",
                                          structure=True)
        except Exception as exc:  # noqa: BLE001 - the dossier still renders; it says why the report is missing
            review, report_html = {"error": str(exc)}, None
    return fl, review, report_html


@export_app.command("dossier")
def dossier(
    out: Annotated[Path, typer.Argument(help="Write the self-contained HTML dossier here.")],
    select: SelOpt = None,
    db: DbOpt = None,
    snapshot: SnapOpt = None,
    project: ProjOpt = None,
    filelist: Annotated[bool, typer.Option("--filelist/--no-filelist", help="Include the scope's filelist.")] = True,
    changes: Annotated[bool, typer.Option("--changes/--no-changes", help="Include the change / review record.")] = True,
) -> None:
    """A nicely styled, self-contained HTML with the (scoped) design: hierarchy, parameters, interfaces, errors and
    findings, the filelist and the change record. Headless, so it has no schematic - open the scope in the GUI and use
    Export there for the diagram."""
    import socrtl
    from socrtl.services.export_service.dossier import render_dossier

    model, graph = _ctx(db, snapshot, project)
    scope = (select or [None])[0]
    fl, review, report_html = dossier_inputs(model, graph, scope, db, filelist, changes)
    from socrtl.services.spec_export import design_dossier

    html = design_dossier(model, scope, filelist=fl, review=review, report=report_html) or render_dossier(
        model, scope=scope, schematic=None, filelist_text=fl, review=review,
                          change_report_html=report_html, tool_version=socrtl.__version__)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    typer.echo(f"wrote {len(html)} bytes to {out}" + (" (no schematic: export from the GUI for the diagram)" if not scope else ""))

