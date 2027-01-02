"""`socbuilder spec`: design specifications kept in ``spec/<ip>/`` next to project.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
import yaml

from socrtl.apps.cli.export import DbOpt, ProjOpt, SnapOpt, _ctx, _fail, dossier_inputs
from socrtl.services.ecr_service import EcrError, export_ecr, new_ecr
from socrtl.services.spec_draft import is_draft

from socrtl.services.spec_export import export_spec
from socrtl.services.spec_import import import_spec
from socrtl.services.spec_shells import write_shells
from socrtl.services.spec_service import SpecError, check_spec, new_spec, refresh_spec

spec_app = typer.Typer(help="Design specifications (spec/<ip>/ next to project.yaml).", no_args_is_help=True)


@spec_app.command("new")
def new(
    ip: Annotated[str, typer.Argument(help="Name of the spec folder: spec/<IP>/.")],
    instance: Annotated[str | None, typer.Option("--instance", help="Instance to describe (default: the top).")] = None,
    db: DbOpt = None,
    snapshot: SnapOpt = None,
    project: ProjOpt = None,
    draft: Annotated[bool, typer.Option("--draft", help="A new design with no RTL: no database is needed.")] = False,
    block: Annotated[list[str] | None, typer.Option("--block", help="With --draft: a planned block (repeatable).")] = None,
    import_: Annotated[bool, typer.Option("--import", help="A draft copied from the instance: ports, sub-blocks, wiring.")] = False,
) -> None:
    """Create spec/<IP>/ from the section template and the compiled design (--draft: without RTL). An existing spec is
    never overwritten."""
    model = None if draft else _ctx(db, snapshot, project)[0]
    root = Path(project).resolve().parent if project else Path.cwd()
    if not draft and not (root / "project.yaml").is_file() and not project:
        raise _fail("no project.yaml here: run in the project folder or pass --project")
    if import_ and draft:
        raise _fail("--import copies from the design: it cannot be used with --draft")
    try:
        if import_:
            folder, notes = import_spec(model, root, ip, instance)
            for note in notes:
                typer.echo(note)
        else:
            folder = new_spec(model, root, ip, instance, block)
    except SpecError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"created {folder}")


@spec_app.command("ecr-new")
def ecr_new(
    ecr: Annotated[str, typer.Argument(help="ECR number, e.g. ECR0001: spec/ecr/<ID>/.")],
    title: Annotated[str, typer.Option("--title", help="Short title of the change.")] = "",
    project: ProjOpt = None,
) -> None:
    """Create spec/ecr/<ID>/ (ecr.yaml with the impact list, rationale.md). Never overwrites."""
    try:
        folder = new_ecr(Path(project).resolve().parent if project else Path.cwd(), ecr, title)
    except EcrError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"created {folder}")


@spec_app.command("ecr-export")
def ecr_export(
    ecr: Annotated[str, typer.Argument(help="ECR number: spec/ecr/<ID>/.")],
    db: DbOpt = None,
    project: ProjOpt = None,
    changes: Annotated[Path | None, typer.Option("--changes", help="Change-set folder (default: changes/ next to the database).")] = None,
) -> None:
    """Write the ECR review page (rationale, impact, applied change sets) into a new run folder under out/."""
    from socrtl.apps.cli.main import resolve_db

    root = Path(project).resolve().parent if project else Path.cwd()
    try:
        path = export_ecr(root, ecr, changes or resolve_db(db).resolve().parent / "changes")
    except EcrError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"wrote {path}")


@spec_app.command("shells")

def shells(
    ip: Annotated[str, typer.Argument(help="Name of a draft spec: spec/<IP>/.")],
    project: ProjOpt = None,
    vhdl: Annotated[bool, typer.Option("--vhdl", help="Write VHDL entities instead of SystemVerilog modules.")] = False,
) -> None:
    """Write empty SystemVerilog modules (ports and wiring) from a draft into out/out_<IP>-shells_<date>/rtl/. Never overwrites."""
    try:
        out = write_shells(Path(project).resolve().parent if project else Path.cwd(), ip, vhdl)
    except SpecError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"wrote {out}: review, then add the files to your project")


@spec_app.command("edit")
def edit(
    ip: Annotated[str, typer.Argument(help="Name of the spec folder: spec/<IP>/.")],
    project: ProjOpt = None,
    port: Annotated[int, typer.Option("--port", help="Local port of the editor.")] = 8765,
) -> None:
    """Edit spec/<IP>/ in the browser with a live preview. No compiled design is needed; only this computer can connect.
    Stop it by closing the command (kill the process)."""
    import uvicorn

    from socrtl.apps.api.spec_editor import create_app

    try:
        app = create_app(Path(project).resolve().parent if project else Path.cwd(), ip)
    except SpecError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"spec editor: http://127.0.0.1:{port}/")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


@spec_app.command("export")
def export(
    ip: Annotated[str, typer.Argument(help="Name of the spec folder: spec/<IP>/.")],
    out: Annotated[Path | None, typer.Option("--out", "-o", help="Write here instead of out/out_<IP>_<date>/spec/.")] = None,
    db: DbOpt = None,
    snapshot: SnapOpt = None,
    project: ProjOpt = None,
    dossier: Annotated[bool, typer.Option("--dossier", help="Also add findings, changes, hierarchy and filelist.")] = False,
) -> None:
    """Write the specification as one self-contained HTML page. An existing file is never overwritten."""
    root = Path(project).resolve().parent if project else Path.cwd()
    model, graph = (None, None) if is_draft(root, ip) else _ctx(db, snapshot, project)
    extra = None
    if dossier and model is not None:
        spec = yaml.safe_load((root / "spec" / ip / "spec.yaml").read_text(encoding="utf-8-sig")) or {}
        fl, review, report = dossier_inputs(model, graph, spec.get("instance") or model.project.top, db)
        extra = {"filelist": fl, "review": review, "report": report}
    elif dossier:
        raise _fail("a draft has no design to make a dossier from: export the spec only")
    try:
        path = export_spec(model, root, ip, out, dossier=extra)
    except SpecError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"wrote {path}")


@spec_app.command("check")
def check(
    ip: Annotated[str, typer.Argument(help="Name of the spec folder: spec/<IP>/.")],
    db: DbOpt = None,
    snapshot: SnapOpt = None,
    project: ProjOpt = None,
    strict: Annotated[bool, typer.Option("--strict", help="Also register collisions, dead references, missing pictures and ports with no description.")] = False,
) -> None:
    """Differences from the RTL, blocks to review and required sections not written (exit 1 if any). A draft is checked
    for consistency only."""
    root = Path(project).resolve().parent if project else Path.cwd()
    model = None if is_draft(root, ip) else _ctx(db, snapshot, project)[0]
    try:
        problems = check_spec(model, root, ip, strict)
    except SpecError as exc:
        raise _fail(str(exc)) from exc
    for p in problems:
        typer.echo(p)
    typer.echo(f"{len(problems)} problem(s)")
    if problems:
        raise typer.Exit(1)


@spec_app.command("refresh")
def refresh(
    ip: Annotated[str, typer.Argument(help="Name of the spec folder: spec/<IP>/.")],
    db: DbOpt = None,
    snapshot: SnapOpt = None,
    project: ProjOpt = None,
) -> None:
    """Update ports and blocks in spec.yaml from the RTL; descriptions and section files are kept."""
    model, _graph = _ctx(db, snapshot, project)
    try:
        done = refresh_spec(model, Path(project).resolve().parent if project else Path.cwd(), ip)
    except SpecError as exc:
        raise _fail(str(exc)) from exc
    for d in done:
        typer.echo(d)
    typer.echo(f"{len(done)} change(s) from the RTL")