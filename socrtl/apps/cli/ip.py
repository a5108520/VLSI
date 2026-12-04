"""`socbuilder ip ...`: browse and verify the IP catalog.

Catalog directories come from ``--catalog`` (repeatable), else ``$SOCBUILDER_IP_PATH``
(os.pathsep separated), else the ``ip.catalogs`` of ./project.yaml.
Exit codes: 0 ok | 1 verification found errors | 2 usage error / unknown IP.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

import typer

from socrtl.services.ip_service import IPCatalog, IPError, load_manifest, verify_manifest
from socrtl.services.project_service import ProjectError, load_project

ip_app = typer.Typer(help="IP catalog: list, show, search and verify IP manifests.", no_args_is_help=True)

CatOpt = Annotated[list[Path] | None, typer.Option("--catalog", "-c", help="Catalog directory (repeatable).")]
JsonOpt = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]


def _fail(msg: str, code: int = 2) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(code)


def catalog_roots(catalogs: list[Path] | None) -> list[Path]:
    if catalogs:
        return list(catalogs)
    if os.environ.get("SOCBUILDER_IP_PATH"):
        return [Path(p) for p in os.environ["SOCBUILDER_IP_PATH"].split(os.pathsep) if p]
    if Path("project.yaml").is_file():
        try:
            return list(load_project(Path("project.yaml")).ip_catalogs)
        except ProjectError as exc:
            raise _fail(str(exc)) from exc
    raise _fail("no catalog: pass --catalog DIR, set SOCBUILDER_IP_PATH, or add ip.catalogs to project.yaml")


def _catalog(catalogs: list[Path] | None) -> IPCatalog:
    return IPCatalog.scan(catalog_roots(catalogs))


def summary(lm) -> dict:
    m = lm.manifest
    return {"name": m.ip.name, "version": m.ip.version, "vendor": m.ip.vendor, "module": m.module,
            "description": m.ip.description, "interfaces": [i.protocol or i.kind for i in m.interfaces],
            "path": str(lm.path)}


@ip_app.command("list")
def list_cmd(catalog: CatOpt = None, json_out: JsonOpt = False,
             search: Annotated[str | None, typer.Option("--search", help="Filter by text.")] = None) -> None:
    """List the catalog (newest version first) and any broken manifests."""
    cat = _catalog(catalog)
    rows = cat.search(search) if search else cat.list()
    if json_out:
        typer.echo(json.dumps({"ips": [summary(r) for r in rows],
                               "problems": [p.__dict__ for p in cat.problems]}, indent=2))
        return
    for r in rows:
        s = summary(r)
        typer.echo(f"{s['name']:<16} {s['version']:<10} {s['module']:<14} {', '.join(s['interfaces']) or '-':<12} {s['description']}")
    if not rows:
        typer.echo("(no matching IP)")
    for p in cat.problems:
        typer.echo(f"problem: {p.path}: {p.message.splitlines()[0]}", err=True)


@ip_app.command("show")
def show_cmd(name: Annotated[str, typer.Argument(help="IP name.")],
             version: Annotated[str | None, typer.Option("--version", "-v", help="Exact, 1.x or >=1.0.0 (default latest).")] = None,
             catalog: CatOpt = None, json_out: JsonOpt = False) -> None:
    """Show one IP: parameters, ports, interfaces, required connections, migrations."""
    cat = _catalog(catalog)
    try:
        lm = cat.get(name, version)
    except IPError as exc:
        raise _fail(str(exc)) from exc
    m = lm.manifest
    if json_out:
        typer.echo(m.model_dump_json(indent=2))
        return
    typer.echo(f"{m.ip.name} {m.ip.version}  ({m.ip.vendor or 'no vendor'})  module {m.module}")
    typer.echo(f"  {m.ip.description}")
    typer.echo(f"  manifest: {lm.path}")
    typer.echo(f"  versions: {', '.join(cat.versions(name))}")
    typer.echo("  parameters: " + (", ".join(f"{p.name}={p.default}" for p in m.parameters) or "-"))
    typer.echo("  interfaces: " + (", ".join(f"{i.name} ({i.protocol or i.kind}, {i.role or '?'})" for i in m.interfaces) or "-"))
    typer.echo("  ports:")
    for p in m.ports:
        typer.echo(f"    {p.direction:<6} {p.name:<16} {p.width}  {p.role or ''}")
    typer.echo("  required connections:")
    for r in m.required_connections:
        typer.echo(f"    {r.port:<16} {r.kind:<9} {'optional' if r.optional else 'REQUIRED'}"
                   f"{'  tie ' + r.tie if r.tie else ''}")
    for mg in m.migrations:
        typer.echo(f"  migration from {mg.from_version}: renames {mg.port_renames or '-'}, "
                   f"added {[a['name'] for a in mg.added_ports] or '-'}  {mg.notes}")


@ip_app.command("validate")
def validate_cmd(target: Annotated[Path, typer.Argument(help="An ip.yaml (or its directory).")],
                 json_out: JsonOpt = False) -> None:
    """Validate a manifest against its schema AND its RTL (compiled with Slang)."""
    try:
        lm = load_manifest(target)
    except IPError as exc:
        raise _fail(str(exc), 1) from exc
    issues = verify_manifest(lm)
    errors = [i for i in issues if i.severity == "error"]
    if json_out:
        typer.echo(json.dumps({"ip": lm.manifest.key, "ok": not errors, "issues": [i.__dict__ for i in issues]}, indent=2))
    else:
        for i in issues:
            typer.echo(f"{i.severity.upper():7} {i.code} {i.message}")
        typer.echo(f"{lm.manifest.key}: {'OK' if not errors else 'FAILED'} "
                   f"({len(errors)} error(s), {len(issues) - len(errors)} warning(s))")
    if errors:
        raise typer.Exit(1)


# ------------------------------------------------------------------------- growing the catalog
def _issues(issues) -> None:
    for i in issues:
        typer.echo(f"{i.severity.upper():7} {i.code} {i.message}")


@ip_app.command("new")
def new_cmd(out: Annotated[Path, typer.Argument(help="Directory to create (must be empty or missing).")],
            name: Annotated[str, typer.Option(help="IP name.")],
            module: Annotated[str, typer.Option(help="Top module of the IP.")],
            version: Annotated[str, typer.Option(help="MAJOR.MINOR.PATCH")] = "1.0.0",
            vendor: Annotated[str | None, typer.Option()] = None) -> None:
    """Scaffold an empty, valid IP (ip.yaml + a module template) to start from."""
    from socrtl.services.ip_service import scaffold_ip
    try:
        scaffold_ip(out, name, module, version, vendor)
    except IPError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"created {out}: edit rtl/{module}.sv and ip.yaml, then `socbuilder ip validate {out}` "
               f"and `socbuilder ip add {out} --catalog <catalog>`")


@ip_app.command("import")
def import_cmd(rtl: Annotated[list[Path], typer.Argument(help="RTL file(s) of the IP.")],
               module: Annotated[str, typer.Option(help="Top module of the IP.")],
               name: Annotated[str, typer.Option(help="IP name.")],
               version: Annotated[str, typer.Option(help="MAJOR.MINOR.PATCH")] = "1.0.0",
               catalog: Annotated[Path | None, typer.Option("--catalog", "-c", help="Place it in this catalog as "
                                                            "<catalog>/<name>/<version>.")] = None,
               out: Annotated[Path | None, typer.Option("--out", help="Or write the IP directory here.")] = None,
               vendor: Annotated[str | None, typer.Option()] = None,
               description: Annotated[str, typer.Option()] = "") -> None:
    """Make an IP from existing RTL: ip.yaml is INFERRED (ports + roles, parameters, interfaces, required
    connections) and verified against the RTL. Review the generated manifest."""
    from socrtl.services.ip_service import import_ip
    if (catalog is None) == (out is None):
        raise _fail("give exactly one of --catalog or --out")
    dest = out if out is not None else Path(catalog) / name / version  # type: ignore[arg-type]
    try:
        lm, issues = import_ip(list(rtl), module, name, version, dest, vendor, description)
    except IPError as exc:
        raise _fail(str(exc), 1) from exc
    _issues(issues)
    m = lm.manifest
    typer.echo(f"created {m.key} in {dest}: {len(m.ports)} port(s), {len(m.parameters)} parameter(s), "
               f"{len(m.interfaces)} interface(s) [{', '.join(i.protocol or i.kind for i in m.interfaces) or 'none'}], "
               f"{sum(1 for r in m.required_connections if not r.optional)} required connection(s)")
    typer.echo(f"REVIEW {lm.path}")


@ip_app.command("add")
def add_cmd(ip_dir: Annotated[Path, typer.Argument(help="IP directory (with ip.yaml).")],
            catalog: Annotated[Path | None, typer.Option("--catalog", "-c", help="Destination catalog "
                               "(default: the first catalog of project.yaml / $SOCBUILDER_IP_PATH).")] = None) -> None:
    """Verify an IP and add it to a catalog as <catalog>/<name>/<version>/."""
    from socrtl.services.ip_service import add_to_catalog
    dest_root = catalog or catalog_roots(None)[0]
    try:
        dest, issues = add_to_catalog(ip_dir, dest_root)
    except IPError as exc:
        raise _fail(str(exc), 1) from exc
    _issues(issues)
    typer.echo(f"added to the catalog: {dest}")


@ip_app.command("register-catalog")
def register_catalog_cmd(path: Annotated[Path, typer.Argument(help="Catalog directory to add to project.yaml.")],
                         project: Annotated[Path, typer.Option("--project", help="project.yaml.")] = Path("project.yaml")) -> None:
    """Add a catalog directory to `ip: {catalogs: [...]}` of project.yaml (comments and layout are kept)."""
    from socrtl.services.transformation_service.projectfile import ProjectFileError, ip_catalog_edit
    if not project.is_file():
        raise _fail(f"{project} not found: run from the project folder or pass --project")
    if not path.is_dir():
        raise _fail(f"catalog directory not found: {path}")
    root = project.resolve().parent
    try:
        ref = path.resolve().relative_to(root).as_posix()
    except ValueError:
        ref = path.resolve().as_posix()
    text = project.read_bytes().decode("utf-8")
    try:
        edit = ip_catalog_edit(text, ref)
    except ProjectFileError as exc:
        raise _fail(f"project.yaml cannot be edited safely: {exc}") from exc
    if edit is None:
        typer.echo(f"{ref} is already a catalog of {project}")
        return
    a, b, t = edit
    project.write_bytes((text[:a] + t + text[b:]).encode("utf-8"))
    typer.echo(f"added catalog {ref} to {project}")
