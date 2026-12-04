"""`socbuilder project new | init`: create the project folder layout the tools expect."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from socrtl.services.project_service import ProjectError, init_project, new_project

project_app = typer.Typer(help="Create a project folder (layout, filelist, catalog).", no_args_is_help=True)


def _fail(msg: str) -> typer.Exit:
    typer.echo(f"error: {msg}", err=True)
    return typer.Exit(2)


@project_app.command("new")
def new_cmd(directory: Annotated[Path, typer.Argument(help="Project directory (created; must be empty).")],
            top: Annotated[str, typer.Option(help="Top module name.")] = "top",
            name: Annotated[str | None, typer.Option(help="Project name (default: the directory name).")] = None,
            example: Annotated[bool, typer.Option("--example/--no-example", help="Write a small top module.")] = True) -> None:
    """New project: project.yaml, filelists/rtl.f, rtl/, catalog/, ip/, README.md."""
    try:
        target = new_project(directory, name or directory.resolve().name, top, example)
    except ProjectError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"created {directory}\n  cd {directory} && socbuilder compile {target.name}")


@project_app.command("init")
def init_cmd(filelist: Annotated[Path, typer.Argument(help="An existing VCS/xrun filelist.")],
             top: Annotated[str, typer.Option(help="Top module name.")],
             name: Annotated[str | None, typer.Option(help="Project name (default: the directory name).")] = None,
             directory: Annotated[Path, typer.Option("--dir", help="Where to write project.yaml.")] = Path(".")) -> None:
    """Wrap an existing simulator filelist into a project.yaml (the filelist is referenced, not copied)."""
    try:
        target = init_project(directory, name or directory.resolve().name, top, filelist)
    except ProjectError as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"created {target}\n  socbuilder compile {target}")
