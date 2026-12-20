"""socbuilder recipe ...: save change sets as a re-playable recipe and replay it on a new delivery of the design."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from pydantic import TypeAdapter

from socrtl.model.persistence import SnapshotStore
from socrtl.services import recipe_service as RS

recipe_app = typer.Typer(help="Recipes: saved semantic change sets, replayed (re-planned + validated) on the current design.",
                         no_args_is_help=True)

ProjectOpt = Annotated[Path | None, typer.Option("--project", "-p", help="project.yaml (default: ./project.yaml or the snapshot's).")]
DbOpt = Annotated[Path | None, typer.Option("--db", help="Design database (default: $SOCBUILDER_DB or ./.socrtl/design.db).")]


def _fail(msg: str, code: int = 2) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(code)


def _ctx(project: Path | None, db: Path | None):
    from socrtl.apps.cli.edit import _db, _load_project

    dbp = _db(db)
    with SnapshotStore(dbp) as s:
        sid = s.latest_snapshot_id()
        if sid is None:
            raise _fail("the database has no snapshots: run 'compile' first")
        proj = _load_project(project, s.load(sid))
    return dbp, proj


@recipe_app.command("list")
def list_cmd(project: ProjectOpt = None, db: DbOpt = None) -> None:
    """The design recipes in recipes/rtl/ next to project.yaml (and older ones still in recipes/)."""
    _, proj = _ctx(project, db)
    rows = RS.list_recipes(Path(proj.manifest_path))
    if not rows:
        typer.echo(f"no recipes in {RS.recipes_dir(Path(proj.manifest_path))}")
    for r in rows:
        typer.echo(f"  {r['name']}: ERROR {r['error']}" if "error" in r else
                   f"  {r['name']}  {r['steps']} step(s)" + ("  [auto-apply]" if r.get("auto_apply") else "") + f"  {r['description']}"
                   + (f"  variables: {', '.join(r['uses'])}" if r["uses"] else ""))
    if any(r.get("legacy") for r in rows):
        typer.echo("some recipes are still in recipes/ (older versions): 'socbuilder recipe migrate' moves them to recipes/rtl/")


@recipe_app.command("edit")
def edit_cmd(name: str, file: Annotated[Path, typer.Option("--from", help="The edited recipe YAML to store as recipe NAME.")],
             project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Replace recipe NAME by an edited YAML file (validated first; a different name: renames it)."""
    _, proj = _ctx(project, db)
    try:
        r = RS.save_text(Path(proj.manifest_path), name, file.read_text("utf-8"))
    except (RS.RecipeError, OSError) as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"saved {r['file']} ({len(r['steps'])} step(s))")


@recipe_app.command("migrate")
def migrate_cmd(project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Move the design recipes of recipes/*.yaml (older versions) into recipes/rtl/ (IO recipes stay in recipes/io/)."""
    _, proj = _ctx(project, db)
    rows = RS.migrate(Path(proj.manifest_path))
    if not rows:
        typer.echo("nothing to move: no recipe in recipes/*.yaml")
    for r in rows:
        typer.echo(f"  {r['name']}: {r['status']}" + (f" -> {r['file']}" if r.get("file") else f" ({r.get('reason')})"))


@recipe_app.command("show")
def show_cmd(name: Annotated[str, typer.Argument(help="Recipe name, or the path of a recipe .yaml file anywhere.")],
             text: Annotated[bool, typer.Option("--text", help="Print the recipe file as it is.")] = False,
             project: ProjectOpt = None, db: DbOpt = None) -> None:
    """The steps of a recipe (--text: the file as it is)."""
    _, proj = _ctx(project, db)
    try:
        r = RS.load(Path(proj.manifest_path), name)
    except RS.RecipeError as exc:
        raise _fail(str(exc)) from exc
    if text:
        typer.echo(r["text"].rstrip("\n"))
        return
    typer.echo(f"{r['name']}: {r['description']}  ({r['file']})")
    typer.echo("auto-apply: " + ("on ('recipe run' applies each validated step without --yes)" if r["auto_apply"] else
                                 "off ('recipe run' is a dry run unless --yes)"))
    if r["variables"] or r["uses"]:
        typer.echo("variables: " + ", ".join(f"{k}={r['variables'].get(k, '<required>')}" for k in sorted(set(r["uses"]) | set(r["variables"]))))
    for i, s in enumerate(r["steps"], 1):
        typer.echo(f"  {i}. {s['title']}")
        for op in s["operations"]:
            typer.echo(f"       {json.dumps(op)}")


@recipe_app.command("save")
def save_cmd(name: str,
             changes: Annotated[list[Path], typer.Argument(help="Change-set directories, in order (one step each).")],
             description: Annotated[str, typer.Option("--description", "-d")] = "",
             var: Annotated[list[str] | None, typer.Option("--var", help="NAME=VALUE default variable (repeatable).")] = None,
             auto_apply: Annotated[bool, typer.Option("--auto-apply", help="Later 'recipe run NAME' applies without --yes.")] = False,
             overwrite: bool = False, project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Save change sets (e.g. the ones applied for a restructuring) as recipe NAME."""
    from socrtl.services.validation_service import ChangeSetError, load_change_set

    _, proj = _ctx(project, db)
    try:
        plans = [load_change_set(c) for c in changes]
        data = RS.from_change_sets(name, plans, description, list(changes))
        data["variables"] = _vars(var)
        data["auto_apply"] = auto_apply
        r = RS.save(Path(proj.manifest_path), data, overwrite=overwrite)
    except (ChangeSetError, RS.RecipeError) as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"saved {r['file']} ({len(r['steps'])} step(s)); edit it to use ${{VARIABLES}}, replay with 'socbuilder recipe run {name}'")


def _vars(items: list[str] | None) -> dict[str, str]:
    out = {}
    for it in items or []:
        if "=" not in it:
            raise _fail(f"--var needs NAME=VALUE, not '{it}'")
        k, v = it.split("=", 1)
        out[k.strip()] = v
    return out


@recipe_app.command("set")
def set_cmd(name: str,
            auto_apply: Annotated[bool | None, typer.Option("--auto-apply/--no-auto-apply",
                                                            help="Store in the recipe whether 'recipe run' applies without --yes.")] = None,
            project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Change a recipe's settings for the next runs (stored in its file; comments and layout are kept)."""
    if auto_apply is None:
        raise _fail("nothing to set: give --auto-apply or --no-auto-apply")
    _, proj = _ctx(project, db)
    try:
        r = RS.set_auto_apply(Path(proj.manifest_path), name, auto_apply)
    except RS.RecipeError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"{r['name']}: auto-apply {'on' if auto_apply else 'off'} ({r['file']})"
               + (f"; 'socbuilder recipe run {name}' now applies each validated step (--dry-run to only check)" if auto_apply else ""))


@recipe_app.command("import")
def import_cmd(path: Annotated[Path, typer.Argument(help="A recipe .yaml file (another project, a team folder, ...).")],
               overwrite: bool = False, project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Copy a recipe file into this project's recipes/rtl/ (as it is, comments included)."""
    _, proj = _ctx(project, db)
    try:
        r = RS.import_file(Path(proj.manifest_path), path, overwrite=overwrite)
    except RS.RecipeError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"copied {r['copied_from']} -> {r['file']}; run it with 'socbuilder recipe run {r['name']}'")


@recipe_app.command("run")
def run_cmd(name: Annotated[str, typer.Argument(help="Recipe name, or the path of a recipe .yaml file anywhere.")],
            yes: Annotated[bool, typer.Option("--yes", help="Apply each validated step (default for a recipe with auto_apply: true; "
                                                            "otherwise a dry run, nothing written).")] = False,
            dry_run: Annotated[bool, typer.Option("--dry-run", help="Only plan + validate, even if the recipe has auto_apply.")] = False,
            var: Annotated[list[str] | None, typer.Option("--var", help="NAME=VALUE (repeatable), overrides the recipe's variables.")] = None,
            from_step: Annotated[int, typer.Option(help="First step (1-based): continue after fixing a step.")] = 1,
            to_step: Annotated[int | None, typer.Option(help="Last step.")] = None,
            continue_on_error: bool = False,
            stop_if_done: Annotated[bool, typer.Option(help="Stop when a step is already done (default: skip it).")] = False,
            ref: Annotated[list[str] | None, typer.Option("--ref", help="ECR number(s) for every step of this run (else the "
                                                          "recipe's / step's refs:).")] = None,
            reason: Annotated[str | None, typer.Option("--reason", help="Why, when there is no ECR.")] = None,
            project: ProjectOpt = None, db: DbOpt = None, json_out: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Replay recipe NAME on the current design: each step is planned on the latest snapshot, validated in a temporary
    copy and, with --yes (or auto_apply: true in the recipe), applied and rebuilt before the next step. A refused /
    failing step stops the run."""
    from socrtl.services.compilation_service import CompilationManager
    from socrtl.services.transformation_service import Operation, TransformationEngine
    from socrtl.services.validation_service import apply_change_set, validate_plan, write_change_set

    dbp, proj = _ctx(project, db)
    try:
        recipe = RS.load(Path(proj.manifest_path), name)
    except RS.RecipeError as exc:
        raise _fail(str(exc)) from exc
    if yes and dry_run:
        raise _fail("--yes and --dry-run contradict each other")
    yes = (yes or recipe["auto_apply"]) and not dry_run
    if yes and recipe["auto_apply"] and not json_out:
        typer.echo(f"auto-apply (set in {recipe['file']}): validated steps are applied; --dry-run to only check")
    rname = recipe["name"]
    ta = TypeAdapter(Operation)
    changes_root = dbp.resolve().parent / "changes"

    def plan_step(ops):
        with SnapshotStore(dbp) as store:
            base = store.load(store.latest_snapshot_id())
            plan = TransformationEngine(base, proj.root_dir, proj).plan([ta.validate_python(o) for o in ops])
            if plan.status == "PLANNED":
                plan.validation = validate_plan(plan, base, proj)
                plan.status = "VALIDATED" if plan.validation.passed else "FAILED"
            write_change_set(plan, changes_root / plan.plan_id)
            return plan

    from socrtl.services import trace_service as TR

    tst = TR.settings(proj)

    def apply_step(plan, st):
        from socrtl.services.project_service import load_project

        written = apply_change_set(plan, proj.root_dir, changes_root / plan.plan_id, trace=TR.check(tst, *st))
        from socrtl.services import snapshot_service as SS

        with SnapshotStore(dbp) as store:
            prev = store.latest_snapshot_id()
            out = CompilationManager(store).compile_project(load_project(proj.manifest_path))
            SS.after_compile(store, prev, out.model.snapshot_id, recipe=rname)
        return list(written), out.model.snapshot_id

    try:
        steps = RS.run(recipe, plan_step=plan_step, apply_step=apply_step if yes else None, from_step=from_step,
                       to_step=to_step, overrides=_vars(var), skip_done=not stop_if_done, continue_on_error=continue_on_error,
                       refs=ref, reason=reason, check_trace=lambda r, w: TR.check(tst, r, w))
    except (RS.RecipeError, TR.TraceError) as exc:
        raise _fail(str(exc)) from exc
    try:   # origin.json per applied change set; the last-run block in the recipe file (comments only)
        RS.record_run(recipe, steps, changes_root, applied=yes)
    except (OSError, RS.RecipeError) as exc:
        typer.echo(f"note: the last-run block was not written: {exc}", err=True)
    if yes and any(s.status == "APPLIED" for s in steps):
        from socrtl.services import snapshot_service as SS

        with SnapshotStore(dbp) as store:
            SS.mark_checkpoint(store, store.latest_snapshot_id(), recipe=rname)   # same as the GUI: a run ends with a checkpoint
    if json_out:
        from dataclasses import asdict
        typer.echo(json.dumps([asdict(s) for s in steps], indent=1))
    else:
        for s in steps:
            typer.echo(f"  {s.index}. {s.status:<12} {s.title}" + (f"  - {s.reason}" if s.reason else "")
                       + (f"  [{', '.join(s.files)}]" if s.files else "") + (f"  ({s.plan_id})" if s.plan_id else ""))
        if not yes:
            typer.echo("dry run: nothing written (add --yes to apply each validated step, or "
                       f"'socbuilder recipe set {rname} --auto-apply' to make that the default)")
    if any(s.status in ("FAILED", "REJECTED", "ERROR") for s in steps):
        raise typer.Exit(1)


@recipe_app.command("listed")
def listed_cmd(dry_run: Annotated[bool, typer.Option("--dry-run", help="Only plan + validate every listed recipe, apply none (even apply: auto).")] = False,
               project: ProjectOpt = None, db: DbOpt = None) -> None:
    """Replay the recipes listed under `recipes:` in project.yaml, in that order, on the current design.
    apply: auto = planned, validated and applied; ask (default) = planned and validated only; never = skipped.
    A step that is already done is skipped, so running it again after a new delivery only applies what is missing."""
    _, proj = _ctx(project, db)
    entries = list(getattr(proj, "recipe_files", ()) or ())
    if not entries:
        typer.echo("project.yaml lists no recipes (add a `recipes:` list)")
        return
    failed = 0
    for e in entries:
        mode = "ask" if dry_run and e["apply"] == "auto" else e["apply"]
        typer.echo(f"== {e['file']}  (apply: {e['apply']}{', dry run' if mode != e['apply'] else ''})")
        if mode == "never":
            typer.echo("   skipped (apply: never)")
            continue
        try:
            run_cmd(name=e["file"], yes=(mode == "auto"), dry_run=(mode != "auto"), var=None, from_step=1, to_step=None,
                    continue_on_error=False, stop_if_done=False, ref=None, reason=None, project=project, db=db, json_out=False)
        except typer.Exit as ex:
            if ex.exit_code:
                failed += 1
                typer.echo(f"   {e['file']}: a step failed or was refused; the next recipes are not run")
                break
    if failed:
        raise typer.Exit(1)


@recipe_app.command("delete")
def delete_cmd(name: str, project: ProjectOpt = None, db: DbOpt = None) -> None:
    _, proj = _ctx(project, db)
    try:
        RS.delete(Path(proj.manifest_path), name)
    except RS.RecipeError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"deleted recipe {name}")
