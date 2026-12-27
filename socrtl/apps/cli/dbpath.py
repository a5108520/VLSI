"""Which database a command uses.

Order (first that applies):
  1. --db FILE on the command itself
  2. the file the last `compile --db FILE` of this workspace used (recorded in ./.socrtl/last_db)
  3. $SOCBUILDER_DB
  4. ./db/design.db next to ./project.yaml (the desktop app's database), when present and at least as recent as ./.socrtl/design.db
  5. ./.socrtl/design.db   (the current directory)

`compile` WITHOUT --db clears the record, so a workspace that stops using --db falls back to 3 / 4 / 5.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_DB = Path(".socrtl") / "design.db"
APP_DB = Path("db") / "design.db"
POINTER = Path(".socrtl") / "last_db"


def remembered() -> Path | None:
    try:
        text = POINTER.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(text) if text else None


def resolve_db(explicit: Path | None) -> Path:
    if explicit:
        return Path(explicit)
    last = remembered()
    if last is not None:
        return last
    env = os.environ.get("SOCBUILDER_DB")
    if env:
        return Path(env)
    if (Path("project.yaml").is_file() or Path("project.yml").is_file()) and APP_DB.is_file():
        if not DEFAULT_DB.is_file():
            return APP_DB
        try:
            if APP_DB.stat().st_mtime_ns >= DEFAULT_DB.stat().st_mtime_ns:
                return APP_DB
        except OSError:
            return APP_DB
    return DEFAULT_DB


def record_compile(explicit: Path | None) -> None:
    """Called by `compile`: remember an explicit --db for the other commands, forget it otherwise."""
    if explicit:
        POINTER.parent.mkdir(parents=True, exist_ok=True)
        POINTER.write_text(str(Path(explicit).resolve()) + "\n", encoding="utf-8")
    else:
        try:
            POINTER.unlink()
        except OSError:
            pass
