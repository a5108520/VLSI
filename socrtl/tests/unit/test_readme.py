"""The README is part of the product: it must mention every command and option the CLI offers.

If this fails you added or renamed a command/option: update README.md (and docs/SOC_BUILDER.md) in the
same change.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import typer

from socrtl.apps.cli.main import app

README = (Path(__file__).parents[3] / "README.md").read_text(encoding="utf-8")
DOCS = (Path(__file__).parents[3] / "docs" / "SOC_BUILDER.md").read_text(encoding="utf-8")


def commands(group, prefix: str = ""):  # typer vendors click: duck-type the groups
    for name, cmd in sorted(group.commands.items()):
        yield f"{prefix}{name}", cmd
        if hasattr(cmd, "commands"):
            yield from commands(cmd, f"{prefix}{name} ")


CLI = typer.main.get_command(app)
ALL = list(commands(CLI))
assert any(p.startswith("edit ") for p, _ in ALL), "the sub-commands were not discovered"


@pytest.mark.parametrize("path, cmd", ALL, ids=[p for p, _ in ALL])
def test_every_command_is_in_the_readme(path, cmd):
    if hasattr(cmd, "commands"):
        return  # groups are covered by their subcommands
    leaf = path.split()[-1]
    group = path.split()[0] if " " in path else ""
    lines = README.splitlines()
    if group:
        # a table row / line that starts the group (`edit add-port`, ...) and names the command in backticks
        ok = any(f"`{group} " in ln and re.search(rf"`[^`]*{re.escape(leaf)}[^`]*`", ln) for ln in lines)
        assert ok, f"README does not list `{path}` (expected a line with `{group} ...` naming `{leaf}`)"
    else:
        assert any(re.search(rf"`{re.escape(leaf)}[ `]", ln) for ln in lines), f"README does not list `{path}`"


def test_key_options_are_documented():
    for opt in ("--db", "--dry-run", "--promote", "--yes", "--catalog", "--project", "--out", "--json"):
        assert opt in README, f"README does not mention {opt}"
    for env in ("SOCBUILDER_DB", "SOCBUILDER_IP_PATH"):
        assert env in README
    for f in ("activate.sh", "activate.csh", "install.sh", "bin/socbuilder"):
        assert f in README


def test_rest_endpoints_are_listed():
    from socrtl.apps.api import create_app

    paths = {p for p in create_app("x.db").openapi()["paths"] if p.startswith("/api/")}
    missing = sorted(p for p in paths if p.replace("/api/", "").split("/")[0] not in README
                     and p.replace("/api/", "") not in README)
    assert not missing, f"README does not mention these REST endpoints: {missing}"


def test_not_implemented_list_exists_in_both_documents():
    assert "NOT IMPLEMENTED" in README and "NOT IMPLEMENTED" in DOCS
