"""`socbuilder edit ...`, `apply`, `replay`, `diff`: the safe-editing commands.

Flow of every edit command (nothing touches the original tree):

    request -> semantic plan -> temp workspace -> recompile/elaborate -> new snapshot
            -> verify the requested change -> check nothing else changed -> changes/ + patch
            -> engineer review -> `socbuilder apply changes --yes`

Exit codes: 0 validated | 1 validation FAILED | 2 rejected by a precondition / bad usage
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated

import typer

from socrtl.model.persistence import SnapshotStore
from socrtl.services.ip_service import IPCatalog
from socrtl.services.project_service import ProjectError, load_project
from socrtl.services.transformation_service import (
    AddIP,
    AddPort,
    AddSignal,
    ChangeIPVersion,
    BulkConnect,
    BulkDisconnect,
    ConvertNamed,
    ExtractHierarchy,
    FlattenInstance,
    MoveInstance,
    MoveInstanceOut,
    BulkSetParameter,
    Connect,
    Disconnect,
    Reconnect,
    RemoveIP,
    RemovePort,
    RemoveSignal,
    RenameLocalSignal,
    ReplaceIP,
    ExtractFilelist,
    SetParameter,
    TransformationEngine,
    TransformationPlan,
)
from socrtl.services.transformation_service.models import (
    CloneInstance,
    CreateModule,
    ModulePort,
    SetTop,
    WrapTop,
)
from socrtl.services.validation_service import (
    ChangeSetError,
    apply_change_set,
    revert_change_set,
    load_change_set,
    replay,
    validate_plan,
    write_change_set,
)

edit_app = typer.Typer(help="Safe semantic edits: plan, validate and emit a patch (never edits the repo).",
                       no_args_is_help=True)

DbOpt = Annotated[Path | None, typer.Option("--db", help="Design database (default: $SOCBUILDER_DB or ./.socrtl/design.db).")]
SnapOpt = Annotated[str | None, typer.Option("--snapshot", help="Base snapshot id (default: latest).")]
ProjectOpt = Annotated[Path | None, typer.Option("--project", help="project.yaml of the base design "
                                                 "(default: <snapshot project root>/project.yaml).")]
OutOpt = Annotated[Path, typer.Option("--out", help="Directory for change-plan.json / rtl-change.patch / validation.json.")]
DryOpt = Annotated[bool, typer.Option("--dry-run", help="Plan only: show the patch, do not recompile/validate.")]
JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable result.")]


def _fail(msg: str, code: int = 2) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(code)


def _db(db: Path | None) -> Path:
    from socrtl.apps.cli.dbpath import resolve_db
    p = resolve_db(db)
    if not p.exists():
        raise _fail(f"database not found: {p}. Run 'compile' first.")
    return p


def _load_project(project_path: Path | None, base):
    """The tree to edit: --project, else ./project.yaml, else the snapshot's recorded root.
    (A snapshot id does not depend on paths, so the recorded root may belong to another checkout.)"""
    candidates = [project_path] if project_path else [Path("project.yaml"), Path(base.project.root_dir) / "project.yaml"]
    for c in candidates:
        if c is not None and Path(c).is_file():
            try:
                return load_project(c)
            except ProjectError as exc:
                raise _fail(str(exc)) from exc
    raise _fail("cannot find project.yaml: pass --project, or run from the project directory")


def run_operations(ops, db: Path | None, snapshot: str | None, project_path: Path | None,
                   out: Path, dry_run: bool, json_out: bool, catalogs: list[Path] | None = None) -> None:
    with SnapshotStore(_db(db)) as store:
        sid = snapshot or store.latest_snapshot_id()
        if sid is None:
            raise _fail("the database has no snapshots: run 'compile' first")
        base = store.load(sid)
        project = _load_project(project_path, base)
        catalog = IPCatalog.scan(catalogs) if catalogs else None  # else: ip.catalogs of project.yaml
        plan = TransformationEngine(base, project.root_dir, project, catalog).plan(list(ops))
        if plan.status == "PLANNED" and not dry_run:
            plan.validation = validate_plan(plan, base, project)
            plan.status = "VALIDATED" if plan.validation.passed else "FAILED"
        write_change_set(plan, out)
        _report(plan, out, json_out, dry_run)
        if plan.status == "REJECTED":
            raise typer.Exit(2)
        if plan.status == "FAILED":
            raise typer.Exit(1)


def _report(plan: TransformationPlan, out: Path, json_out: bool, dry_run: bool) -> None:
    if json_out:
        typer.echo(plan.model_dump_json(indent=2, exclude={"patch"}))
        return
    typer.echo(f"plan {plan.plan_id}  base {plan.base_snapshot}  -> {plan.status}")
    for line in plan.report.get("summary", []):
        typer.echo(f"  {line}")
    if plan.status == "REJECTED":
        typer.echo("REJECTED. Nothing was changed. Reasons:")
        for p in plan.failures():
            typer.echo(f"  [{p.id}] {p.detail or p.description}")
        typer.echo(f"(plan written to {out})")
        return
    for pr in plan.report.get("promotions", []):
        typer.echo(f"  promotion '{pr['name']}' [{pr['width']} bit(s)]: {pr['source']} -> {pr['destination']}")
        typer.echo(f"    boundaries crossed: {', '.join(pr['boundaries_crossed'])}")
        for x in pr["ports_added"]:
            typer.echo(f"    port added   : {x['module']}.{x['name']} ({x['direction']})")
        for b in pr["bindings_added"]:
            typer.echo(f"    binding added: {b['instance']}.{b['port']}({b['expression']})")
        if pr["signal_added"]:
            typer.echo(f"    wire added   : {pr['signal_added']['module']}.{pr['signal_added']['name']}")
        if pr["assign_added"]:
            typer.echo(f"    driver added : {pr['assign_added']['module']}: {pr['assign_added']['text']}")
    for dep in plan.report.get("dependencies", []):
        typer.echo(f"  dependency analysis of {dep['instance']}:")
        for c in dep["classification"]:
            typer.echo(f"    {c['classification']:<16} {c['object']}  {c['reason']}")
    for mg in plan.report.get("migration", []):
        typer.echo(f"  migration {mg['from']} -> {mg['to']} at {mg['instance']}")
        for st in mg["steps"]:
            typer.echo(f"    {st}")
        for itf in mg["interfaces"]:
            typer.echo(f"    interface {itf['name']}: {itf['old']} -> {itf['new']}  [{itf['status']}]")
    for ia in plan.report.get("ips_added", []):
        typer.echo(f"  IP {ia['ip']} as {ia['instance']}  (module {ia['module']})")
        for f in ia["files_created"]:
            typer.echo(f"    file created : {f}")
        for port, expr in ia["connections"].items():
            tied = "  (tied to the manifest default)" if port in ia["tied_to_manifest_defaults"] else ""
            typer.echo(f"    connection   : .{port}({expr}){tied}")
        if ia["unconnected_outputs"]:
            typer.echo(f"    left open    : {', '.join(ia['unconnected_outputs'])}")
    typer.echo(f"files affected: {', '.join(plan.files_affected)}  ({len(plan.edits)} edit(s), {len(plan.creates)} new file(s))")
    typer.echo("")
    typer.echo(plan.patch.rstrip("\n"))
    typer.echo("")
    v = plan.validation
    if v is None:
        typer.echo(f"PLANNED (dry run: not validated). Written to {out}")
        return
    for s in v.stages:
        typer.echo(f"  {s.status:7} {s.name}{'  ' + s.detail if s.detail else ''}")
    d = v.delta
    if d:
        typer.echo(f"  delta: {d['instances']['added']:+d}/-{d['instances']['removed']} instances, "
                   f"{d['edges']['added']:+d}/-{d['edges']['removed']} edges, "
                   f"findings {d['findings_before']} -> {d['findings_after']}")
        h = d.get("hierarchy", {})
        if h.get("instances_added") or h.get("instances_removed"):
            typer.echo(f"  hierarchy: +{len(h['instances_added'])} / -{len(h['instances_removed'])} instance(s)"
                       + (f"  e.g. +{h['instances_added'][0]}" if h["instances_added"] else "")
                       + (f"  -{h['instances_removed'][0]}" if h["instances_removed"] else ""))
        elif plan.report.get("parameters_set"):
            typer.echo("  hierarchy: unchanged")
        for c in d.get("endpoint_changes", [])[:5]:
            typer.echo(f"  changed: {c['endpoint']} {c['before']['width']} -> {c['after']['width']} bit(s)")
        for f in d.get("findings_resolved", []):
            typer.echo(f"    resolved: {f}")
        for f in d.get("findings_added", []):
            typer.echo(f"    new     : {f}")
    if v.passed:
        typer.echo(f"\nPASS: validated against new snapshot {v.result_snapshot}.")
        typer.echo(f"Change set: {out}   (the original RTL is untouched)")
        typer.echo(f"Review the patch, then apply with:  socbuilder apply {out} --yes")
    else:
        for x in [*v.semantic_failures, *v.unexpected_changes, *v.new_errors]:
            typer.echo(f"  ! {x}")
        typer.echo(f"\nFAIL: the change set in {out} is NOT safe to apply.")


# ------------------------------------------------------------------------------- commands
@edit_app.command("add-port")
def add_port(module: Annotated[str, typer.Option(help="Module to add the port to.")],
             name: Annotated[str, typer.Option()], direction: Annotated[str, typer.Option(help="input|output|inout")],
             type: Annotated[str, typer.Option("--type")] = "logic",
             width: Annotated[int, typer.Option(help="Bit width.")] = 1,
             db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
             out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Add a port to a module (it appears, unconnected, on every instance)."""
    run_operations([_op(AddPort, module=module, name=name, direction=direction, type=type, width=width)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("remove-port")
def remove_port(module: Annotated[str, typer.Option()], name: Annotated[str, typer.Option()],
                db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Remove an unused port and its bindings at every instance."""
    run_operations([_op(RemovePort, module=module, name=name)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("add-signal")
def add_signal(module: Annotated[str, typer.Option()], name: Annotated[str, typer.Option()],
               type: Annotated[str, typer.Option("--type")] = "logic",
               width: Annotated[int, typer.Option()] = 1,
               db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
               out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Declare a new local signal in a module."""
    run_operations([_op(AddSignal, module=module, name=name, type=type, width=width)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("remove-signal")
def remove_signal(module: Annotated[str, typer.Option()], name: Annotated[str, typer.Option()],
                  db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                  out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Remove an unused local signal."""
    run_operations([_op(RemoveSignal, module=module, name=name)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("rename-signal")
def rename_signal(module: Annotated[str, typer.Option()], old: Annotated[str, typer.Option()],
                  new: Annotated[str, typer.Option()],
                  db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                  out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Rename a local signal and every reference to it."""
    run_operations([_op(RenameLocalSignal, module=module, old_name=old, new_name=new)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("connect")
def connect(source: Annotated[str, typer.Option(help="Endpoint path (or name in the destination's parent) or a constant.")],
            destination: Annotated[str, typer.Option(help="Instance port path, e.g. soc_top.u_gpu.scan_mode")],
            bits: Annotated[str | None, typer.Option(help="Source bits 'msb:lsb' or 'bit'.")] = None,
            allow_width_mismatch: Annotated[bool, typer.Option("--allow-width-mismatch")] = False,
            promote: Annotated[bool, typer.Option("--promote", help="The source is in another module: route it "
                                                  "through new ports (PROMOTE_THROUGH_PORTS, atomic).")] = False,
            promoted_name: Annotated[str | None, typer.Option(help="Name of the new ports/wire (with --promote).")] = None,
            db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
            out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Connect an unconnected instance port to a signal (semantic request, no raw RTL)."""
    run_operations([_op(Connect, source=source, destination=destination, bits=bits,
                        allow_width_mismatch=allow_width_mismatch,
                        strategy="PROMOTE_THROUGH_PORTS" if promote else "SAME_SCOPE",
                        promoted_name=promoted_name)], db, snapshot, project, out, dry_run, json_out)


_EXPR = re.compile(r"^\s*([A-Za-z_][\w$]*)\s*(?:\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\])?\s*$")


@edit_app.command("connect-port")
def connect_port(instance: Annotated[str, typer.Option(help="Instance path, e.g. gpu_top.u_gpc0")],
                 port: Annotated[str, typer.Option()],
                 expression: Annotated[str, typer.Option(help="A signal name in the parent module, "
                                                         "name[bit], name[msb:lsb], or a constant.")],
                 db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                 out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Connect `instance.port` to an expression. The expression is validated as a *semantic* source
    (a signal of the parent, a slice of one, or a constant), never pasted as raw text."""
    m = _EXPR.match(expression)
    if m:
        src, bits = m.group(1), None
        if m.group(2) is not None:
            bits = f"{m.group(2)}:{m.group(3)}" if m.group(3) is not None else m.group(2)
    else:
        src, bits = expression.strip(), None  # constants are validated by the planner
    run_operations([_op(Connect, source=src, destination=f"{instance}.{port}", bits=bits)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("reconnect")
def reconnect(source: Annotated[str, typer.Option()], destination: Annotated[str, typer.Option()],
              bits: Annotated[str | None, typer.Option()] = None,
              allow_width_mismatch: Annotated[bool, typer.Option("--allow-width-mismatch")] = False,
              db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
              out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Replace the current binding of an instance port."""
    run_operations([_op(Reconnect, source=source, destination=destination, bits=bits,
                        allow_width_mismatch=allow_width_mismatch)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("bulk-connect")
def bulk_connect(source: Annotated[str, typer.Option(help="One source: a name in each destination's parent, an endpoint path, or a constant.")],
                 destination: Annotated[list[str], typer.Option("--destination", help="Instance port path (repeatable). The copies of a shared generate/array statement must ALL be listed.")],
                 bits: Annotated[str | None, typer.Option(help="Source bits 'msb:lsb' or 'bit'.")] = None,
                 reconnect: Annotated[bool, typer.Option("--reconnect", help="Replace existing bindings instead of requiring unconnected ports.")] = False,
                 promote: Annotated[bool, typer.Option("--promote", help="Route the source through new ports (PROMOTE_THROUGH_PORTS); shared routes are built once.")] = False,
                 promoted_name: Annotated[str | None, typer.Option(help="Name of the new ports/wire (with --promote).")] = None,
                 allow_width_mismatch: Annotated[bool, typer.Option("--allow-width-mismatch")] = False,
                 per_copy: Annotated[str, typer.Option(help="Copies of a generate statement: none | bit (copy i <- source[i]) | slice (source[i*W +: W]).")] = "none",
                 genvar: Annotated[str | None, typer.Option(help="The generate loop variable, as written in the RTL (with --per-copy).")] = None,
                 slice_width: Annotated[int | None, typer.Option(help="W for --per-copy slice (default: the port width).")] = None,
                 shared_tie: Annotated[str | None, typer.Option(help="With --promote through a module that has other instances: the constant they get.")] = None,
                 db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                 out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Bind MANY ports to ONE source in one atomic plan; a shared template is edited once, only if every copy is listed."""
    run_operations([_op(BulkConnect, source=source, destinations=list(destination), bits=bits,
                        mode="reconnect" if reconnect else "connect",
                        strategy="PROMOTE_THROUGH_PORTS" if promote else "SAME_SCOPE",
                        promoted_name=promoted_name, allow_width_mismatch=allow_width_mismatch,
                        per_copy=per_copy, genvar=genvar, slice_width=slice_width, shared_tie=shared_tie)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("extract-hierarchy")
def extract_hierarchy(instance: Annotated[list[str], typer.Option("--instance", help="Sibling instance to group (repeatable).")],
                      module: Annotated[str, typer.Option(help="Name of the NEW module.")],
                      name: Annotated[str, typer.Option(help="Instance name of the new module in the parent.")],
                      file: Annotated[str | None, typer.Option(help="New file (default rtl/<module>.sv).")] = None,
                      db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                      out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Group sibling instances into a NEW module (a new hierarchy level); registered next to the parent's file."""
    run_operations([_op(ExtractHierarchy, instances=list(instance), module=module, instance_name=name, file=file)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("flatten-instance")
def flatten_instance(instance: Annotated[str, typer.Option(help="Instance to dissolve into its parent.")],
                     db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                     out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Dissolve one hierarchy level: the children and internal nets of a structural module move up into its parent."""
    run_operations([_op(FlattenInstance, instance=instance)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("move-instance")
def move_instance(instance: Annotated[str, typer.Option(help="Instance to move.")],
                  into: Annotated[str, typer.Option(help="Sibling instance whose module receives it.")],
                  db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                  out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Move an instance into a sibling's module; that module gets the ports the instance needs."""
    run_operations([_op(MoveInstance, instance=instance, into=into)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("move-instance-out")
def move_instance_out(instance: Annotated[str, typer.Option(help="Instance to move one level up (out of its parent's module).")],
                      db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                      out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Move an instance out of its parent's module into the grandparent (inverse of move-instance)."""
    run_operations([_op(MoveInstanceOut, instance=instance)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("convert-named")
def convert_named(instance: Annotated[str, typer.Option(help="Instance whose positional / .name / .* connections are rewritten.")],
                  db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                  out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Rewrite an instance's connections as explicit .port(expr) (connectivity unchanged, checked strictly)."""
    run_operations([_op(ConvertNamed, instance=instance)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("bulk-disconnect")
def bulk_disconnect(port: Annotated[list[str], typer.Option("--port", help="Instance port path (repeatable). The copies of a shared generate/array statement must ALL be listed.")],
                    db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                    out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Disconnect MANY ports in one atomic plan; a shared template is edited once, only if every copy is listed."""
    run_operations([_op(BulkDisconnect, ports=list(port))], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("bulk-set-parameter")
def bulk_set_parameter(instance: Annotated[list[str], typer.Option("--instance", help="Instance path (repeatable). The copies of a shared generate/array statement must ALL be listed.")],
                       name: Annotated[str, typer.Option(help="Parameter name.")],
                       value: Annotated[str, typer.Option(help="Constant value or expression.")],
                       db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                       out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Set one parameter override on MANY instances in one atomic plan; a shared template is edited once, only if every copy is listed."""
    v: int | str = int(value) if re.fullmatch(r"-?\d+", value.strip()) else value
    run_operations([_op(BulkSetParameter, instances=list(instance), name=name, value=v)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("disconnect")
def disconnect(port: Annotated[str, typer.Option(help="Instance port path.")],
               db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
               out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Disconnect an instance port (`.port(expr)` becomes `.port()`)."""
    run_operations([_op(Disconnect, port=port)], db, snapshot, project, out, dry_run, json_out)


def _kv(items: list[str] | None, what: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for it in items or []:
        k, sep, v = it.partition("=")
        if not sep or not k.strip() or not v.strip():
            raise _fail(f"--{what} expects NAME=VALUE, got '{it}'")
        if k.strip() in out:
            raise _fail(f"--{what} {k.strip()} given twice")
        out[k.strip()] = v.strip()
    return out


@edit_app.command("remove-ip")
def remove_ip(instance: Annotated[str, typer.Option(help="Instance path, e.g. soc_top.u_uart.")],
              remove_sources: Annotated[bool, typer.Option("--remove-sources", help="Also unlist source files that "
                                                           "become unused from project.yaml (never deletes files).")] = False,
              db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
              out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Remove an instance after a dependency analysis (REJECTED if anything still depends on it)."""
    run_operations([_op(RemoveIP, instance=instance, remove_sources=remove_sources)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("extract-filelist")
def extract_filelist(source: Annotated[list[str], typer.Option("--source", help="Source to move, as listed or a unique path suffix (repeatable).")],
                     filelist: Annotated[str, typer.Option(help="New nested filelist, relative to the project root (e.g. filelists/gpu.f).")],
                     db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                     out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Move adjacent sources of one .f into a NEW nested .f (`-f` in their place). The effective build must not change."""
    run_operations([_op(ExtractFilelist, sources=list(source), filelist=filelist)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("set-parameter")
def set_parameter(instance: Annotated[str, typer.Option(help="Instance path, e.g. soc_top.u_gpu.")],
                  name: Annotated[str, typer.Option(help="Parameter name.")],
                  value: Annotated[str, typer.Option(help="Constant value or expression.")],
                  db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                  out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Set one parameter override of one instance; the report shows the hierarchy/connectivity delta."""
    v: int | str = int(value) if re.fullmatch(r"-?\d+", value.strip()) else value
    run_operations([_op(SetParameter, instance=instance, name=name, value=v)],
                   db, snapshot, project, out, dry_run, json_out)


def _migration_args(param, connect, port_map, drop, drop_param=None):
    params: dict[str, int | str] = {k: (int(v) if re.fullmatch(r"-?\d+", v) else v) for k, v in _kv(param, "param").items()}
    return dict(parameters=params, connections=_kv(connect, "connect"), port_map=_kv(port_map, "map-port"),
                drop_ports=list(drop or []), drop_parameters=list(drop_param or []))


@edit_app.command("replace-ip")
def replace_ip(instance: Annotated[str, typer.Option(help="Instance path of the IP to replace.")],
               ip: Annotated[str | None, typer.Option(help="IP name (default: the IP it runs now).")] = None,
               ip_version: Annotated[str | None, typer.Option("--ip-version", help="Exact, 1.x or >=1.0.0 (default latest).")] = None,
               param: Annotated[list[str] | None, typer.Option("--param", help="PARAM=VALUE (repeatable).")] = None,
               connect: Annotated[list[str] | None, typer.Option("--connect", help="NEW_PORT=EXPR for new ports (repeatable).")] = None,
               map_port: Annotated[list[str] | None, typer.Option("--map-port", help="OLD=NEW rename (repeatable).")] = None,
               drop_port: Annotated[list[str] | None, typer.Option("--drop-port", help="Old port without a counterpart (repeatable).")] = None,
               drop_param: Annotated[list[str] | None, typer.Option("--drop-param", help="Old parameter override to drop (repeatable).")] = None,
               catalog: Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="IP catalog directory (repeatable).")] = None,
               db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
               out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Swap the IP behind an instance and migrate its connections (the plan IS the migration plan)."""
    run_operations([_op(ReplaceIP, instance=instance, ip=ip, version=ip_version,
                        **_migration_args(param, connect, map_port, drop_port, drop_param))],
                   db, snapshot, project, out, dry_run, json_out, catalog)


@edit_app.command("change-ip-version")
def change_ip_version(instance: Annotated[str, typer.Option(help="Instance path of the IP.")],
                      to_version: Annotated[str, typer.Option("--to-version", help="Target version (exact, 1.x, >=1.0.0).")],
                      param: Annotated[list[str] | None, typer.Option("--param", help="PARAM=VALUE (repeatable).")] = None,
                      connect: Annotated[list[str] | None, typer.Option("--connect", help="NEW_PORT=EXPR (repeatable).")] = None,
                      map_port: Annotated[list[str] | None, typer.Option("--map-port", help="OLD=NEW rename (repeatable).")] = None,
                      drop_port: Annotated[list[str] | None, typer.Option("--drop-port", help="Old port to drop (repeatable).")] = None,
                      catalog: Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="IP catalog directory (repeatable).")] = None,
                      db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                      out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Move an IP instance to another version of the same IP."""
    run_operations([_op(ChangeIPVersion, instance=instance, version=to_version,
                        **_migration_args(param, connect, map_port, drop_port))],
                   db, snapshot, project, out, dry_run, json_out, catalog)


@edit_app.command("add-ip")
def add_ip(ip: Annotated[str, typer.Option(help="IP name from the catalog.")],
           parent: Annotated[str, typer.Option(help="Instance path of the module that gets the new instance, e.g. soc_top.")],
           name: Annotated[str, typer.Option(help="Instance name.")],
           ip_version: Annotated[str | None, typer.Option("--ip-version", help="Exact, 1.x or >=1.0.0 (default latest).")] = None,
           param: Annotated[list[str] | None, typer.Option("--param", help="PARAM=VALUE (repeatable).")] = None,
           connect: Annotated[list[str] | None, typer.Option("--connect", help="PORT=EXPR: a signal/bit-select of the parent or a constant (repeatable).")] = None,
           destination: Annotated[str | None, typer.Option(help="Vendor directory (default ip/<name>/<version>).")] = None,
           leave_open: Annotated[bool, typer.Option("--leave-open", help="Leave unconnected inputs without manifest ties open instead of refusing.")] = False,
           catalog: Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="IP catalog directory (repeatable; default: ip.catalogs of project.yaml).")] = None,
           db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
           out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Instantiate a catalog IP: vendors its files, registers it in project.yaml, inserts the instance."""
    params: dict[str, int | str] = {k: (int(v) if re.fullmatch(r"-?\d+", v) else v) for k, v in _kv(param, "param").items()}
    run_operations([_op(AddIP, ip=ip, version=ip_version, parent=parent, instance_name=name, parameters=params,
                        connections=_kv(connect, "connect"), destination=destination, leave_open=leave_open)],
                   db, snapshot, project, out, dry_run, json_out, catalog)


def _parse_ports(items: list[str] | None) -> list[ModulePort]:
    out: list[ModulePort] = []
    for raw in items or []:
        parts = [p.strip() for p in raw.split(":")]
        if len(parts) not in (2, 3) or not parts[0] or parts[1] not in ("input", "output", "inout"):
            raise _fail(f"--port expects NAME:DIR[:WIDTH] (DIR in input|output|inout), got '{raw}'")
        width = 1
        if len(parts) == 3:
            if not re.fullmatch(r"\d+", parts[2]) or int(parts[2]) < 1:
                raise _fail(f"--port width must be a positive integer, got '{parts[2]}'")
            width = int(parts[2])
        out.append(_op(ModulePort, name=parts[0], direction=parts[1], width=width))
    return out


@edit_app.command("create-module")
def create_module(module: Annotated[str, typer.Option(help="Name of the new module.")],
                  file: Annotated[str | None, typer.Option(help="New file relative to project root (default rtl/<module>.sv).")] = None,
                  port: Annotated[list[str] | None, typer.Option("--port", help="Port spec NAME:DIR[:WIDTH], e.g. clk:input or data:output:8 (repeatable).")] = None,
                  body: Annotated[str, typer.Option(help="Inline SystemVerilog body text placed inside the module.")] = "",
                  body_file: Annotated[Path | None, typer.Option("--body-file", help="File whose contents are used as the module body.")] = None,
                  add_to_project: Annotated[bool, typer.Option("--add-to-project/--no-add-to-project", help="Register the new file in project.yaml.")] = True,
                  parent: Annotated[str | None, typer.Option(help="Parent instance path to also instantiate the new module in.")] = None,
                  name: Annotated[str | None, typer.Option(help="Instance name when instantiating in --parent.")] = None,
                  db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                  out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Create a new SystemVerilog module file (and optionally register and instantiate it)."""
    if body and body_file is not None:
        raise _fail("pass either --body or --body-file, not both")
    if body_file is not None:
        try:
            body = body_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise _fail(f"cannot read --body-file {body_file}: {exc}") from exc
    run_operations([_op(CreateModule, module=module, file=file, ports=_parse_ports(port), body=body,
                        add_to_project=add_to_project, parent=parent, instance_name=name)],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("clone-instance")
def clone_instance(instance: Annotated[str, typer.Option(help="Instance path to copy.")],
                   name: Annotated[str, typer.Option(help="Instance name for the copy.")],
                   parent: Annotated[str | None, typer.Option(help="Target parent instance path (default: original's parent).")] = None,
                   inherit_parameters: Annotated[bool, typer.Option("--inherit-parameters/--no-inherit-parameters", help="Copy parameter overrides from the original.")] = True,
                   param: Annotated[list[str] | None, typer.Option("--param", help="PARAM=VALUE override (repeatable).")] = None,
                   inherit_inputs: Annotated[bool, typer.Option("--inherit-inputs", help="Copy input port connections from the original (same parent only).")] = False,
                   connect: Annotated[list[str] | None, typer.Option("--connect", help="PORT=EXPR binding (repeatable).")] = None,
                   db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
                   out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Place a copy of an existing instance (same module) into a module of the design."""
    params: dict[str, int | str] = {k: (int(v) if re.fullmatch(r"-?\d+", v) else v) for k, v in _kv(param, "param").items()}
    run_operations([_op(CloneInstance, instance=instance, instance_name=name, parent=parent,
                        inherit_parameters=inherit_parameters, parameters=params,
                        inherit_inputs=inherit_inputs, connections=_kv(connect, "connect"))],
                   db, snapshot, project, out, dry_run, json_out)


@edit_app.command("set-top")
def set_top(top: Annotated[str, typer.Option(help="Module name to set as project.top in project.yaml.")],
            db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
            out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Change project.yaml project.top to another module in the design and rebuild from it."""
    run_operations([_op(SetTop, top=top)], db, snapshot, project, out, dry_run, json_out)


@edit_app.command("wrap-top")
def wrap_top(module: Annotated[str, typer.Option(help="Name of the new wrapper module.")],
             name: Annotated[str, typer.Option(help="Instance name of the current top inside the wrapper.")] = "u_core",
             file: Annotated[str | None, typer.Option(help="New file relative to project root (default rtl/<module>.sv).")] = None,
             make_top: Annotated[bool, typer.Option("--make-top/--no-make-top", help="Make the new wrapper module project.top.")] = True,
             db: DbOpt = None, snapshot: SnapOpt = None, project: ProjectOpt = None,
             out: OutOpt = Path("changes"), dry_run: DryOpt = False, json_out: JsonOpt = False) -> None:
    """Wrap the current top module in a new outer module with matching ports."""
    run_operations([_op(WrapTop, module=module, instance_name=name, file=file, make_top=make_top)],
                   db, snapshot, project, out, dry_run, json_out)


def _op(cls, **kw):
    try:
        return cls(**kw)
    except ValueError as exc:
        raise _fail(str(exc)) from exc


# ------------------------------------------------------------------- apply / replay / diff
def apply_cmd(changes: Annotated[Path, typer.Argument(help="Change-set directory.")],
              project_root: Annotated[Path | None, typer.Option("--project-root", help="Tree to patch "
                                                                "(default: the snapshot's project root).")] = None,
              yes: Annotated[bool, typer.Option("--yes", help="Explicit engineer approval: write the files.")] = False,
              override: Annotated[str | None, typer.Option("--override", help="Apply a FAILED change set after review, "
                                                           "with this reason (only if the patched design still builds).")] = None,
              ref: Annotated[list[str] | None, typer.Option("--ref", help="ECR / RFQ number this change implements, e.g. "
                                                            "ECR0001 (repeatable; project.yaml trace:).")] = None,
              reason: Annotated[str | None, typer.Option("--reason", help="Why: needed when there is no ECR and "
                                                         "project.yaml trace.required is set.")] = None,
              db: DbOpt = None) -> None:
    """Apply a VALIDATED change set to the real tree. Requires --yes (and --override REASON for a FAILED one);
    --ref ECR0001 records the request it implements (or --reason)."""
    try:
        plan = load_change_set(changes)
    except ChangeSetError as exc:
        raise _fail(str(exc)) from exc
    root = project_root or (Path.cwd() if Path("project.yaml").is_file() else None)
    if root is None:
        with SnapshotStore(_db(db)) as s:
            root = Path(s.load(plan.base_snapshot).project.root_dir)
    typer.echo(f"change set {plan.plan_id}  validation: {'PASS' if plan.validation and plan.validation.passed else 'NOT VALIDATED'}")
    typer.echo(f"files: {', '.join(plan.files_affected)}  target tree: {root}")
    if not yes:
        typer.echo("Not applied. Review the patch (socbuilder diff), then re-run with --yes to approve.")
        raise typer.Exit(0)
    from socrtl.services import trace_service as TR

    proj = None
    if (Path(root) / "project.yaml").is_file():
        try:
            from socrtl.services.project_service import load_project

            proj = load_project(Path(root) / "project.yaml")
        except Exception:  # noqa: BLE001 - its trace settings only; the apply reports real problems
            proj = None
    try:
        trace = TR.check(TR.settings(proj), ref, reason or override)
    except TR.TraceError as exc:
        raise _fail(str(exc), 2) from exc
    try:
        written = apply_change_set(plan, root, changes, override_reason=override, trace=trace)
    except ChangeSetError as exc:
        raise _fail(str(exc), 1) from exc
    if trace:
        typer.echo(f"recorded: {' '.join(trace['refs']) or 'no ECR'}" + (f" - {trace['reason']}" if trace["reason"] else ""))
    if override and not (plan.validation and plan.validation.passed):
        typer.echo(f"APPLIED WITH OVERRIDE (reason recorded: {override})")
    typer.echo(f"APPLIED to {len(written)} file(s): {', '.join(written)}")
    typer.echo("Re-run 'socbuilder compile' to record the new design snapshot.")


def revert_cmd(changes: Annotated[Path, typer.Argument(help="Change-set directory that was applied.")],
               yes: Annotated[bool, typer.Option("--yes", help="Explicit approval: restore the files.")] = False) -> None:
    """Undo an applied change set: restore the original files (refused if they were edited after the apply)."""
    if not yes:
        typer.echo("Not reverted. Re-run with --yes to restore the files this change set wrote.")
        raise typer.Exit(0)
    try:
        files = revert_change_set(changes)
    except ChangeSetError as exc:
        raise _fail(str(exc), 1) from exc
    typer.echo(f"REVERTED {len(files)} file(s): {', '.join(files)}")
    typer.echo("Re-run 'socbuilder compile' to record the restored design.")


def replay_cmd(changes: Annotated[Path, typer.Argument(help="Change-set directory.")],
               project: ProjectOpt = None, db: DbOpt = None,
               catalog: Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="IP catalog (add_ip plans).")] = None) -> None:
    """Prove a change set is reproducible: re-derive it from change-plan.json."""
    try:
        plan = load_change_set(changes)
    except ChangeSetError as exc:
        raise _fail(str(exc)) from exc
    with SnapshotStore(_db(db)) as s:
        if not s.exists(plan.base_snapshot):
            raise _fail(f"base snapshot {plan.base_snapshot} is not in the database")
        base = s.load(plan.base_snapshot)
        proj = _load_project(project, base)
        problems = replay(plan, base, proj.root_dir, proj, IPCatalog.scan(catalog) if catalog else None)
    if problems:
        for p in problems:
            typer.echo(f"  ! {p}")
        raise typer.Exit(1)
    typer.echo(f"REPRODUCED: {plan.plan_id} regenerates identical edits and patch from its operations.")


def diff_cmd(changes: Annotated[Path, typer.Argument(help="Change-set directory.")]) -> None:
    """Print the unified diff of a change set."""
    try:
        typer.echo(load_change_set(changes).patch.rstrip("\n"))
    except ChangeSetError as exc:
        raise _fail(str(exc)) from exc


__all__ = ["apply_cmd", "diff_cmd", "edit_app", "replay_cmd", "run_operations"]
