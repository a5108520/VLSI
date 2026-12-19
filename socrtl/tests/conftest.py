"""Shared fixtures. Designs are copied to tmp_path before use so tests never
touch the checked-in RTL and databases always live on a local disk."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager, CompilationOutcome
from socrtl.services.project_service import load_project

TESTS = Path(__file__).parent
DESIGNS = {
    p.name: p
    for base in (TESTS / "regression_designs", TESTS / "language_corpus")
    for p in base.iterdir()
    if p.is_dir() and (p / "project.yaml").exists()
}


# files an applied edit leaves in a design folder: the checked-in regression designs must never contain them
_EDIT_LEFTOVERS = ("ip", ".socrtl", "waivers.yaml", "waivers", "changes")


def _check_pristine(name: str, src: Path) -> None:
    left = [x for x in _EDIT_LEFTOVERS if (src / x).exists()]
    if left:
        pytest.fail(f"the checked-in design '{name}' was modified in place ({', '.join(left)} in {src}): an edit / IP was "
                    "applied to the repository copy instead of a working copy. Restore it (delete those entries and restore "
                    "project.yaml / rtl/ from your backup or a fresh HDL_BOX), then work on a copy: "
                    f"cp -r {src} ./{name}", pytrace=False)


@pytest.fixture
def design(tmp_path):
    """design('name') -> Path of a writable copy of that design directory."""

    count: dict[str, int] = {}

    def _copy(name: str) -> Path:
        n = count[name] = count.get(name, 0) + 1
        dst = tmp_path / (name if n == 1 else f"{name}_{n}")
        _check_pristine(name, DESIGNS[name])
        shutil.copytree(DESIGNS[name], dst, ignore=shutil.ignore_patterns("__pycache__", ".socrtl"))
        return dst

    return _copy


@pytest.fixture
def store(tmp_path):
    s = SnapshotStore(tmp_path / "design.db")
    yield s
    s.close()


@pytest.fixture
def compile_design(design, store):
    def _compile(name: str, isolation: str = "inprocess") -> tuple[Path, CompilationOutcome]:
        root = design(name)
        proj = load_project(root / "project.yaml")
        return root, CompilationManager(store, isolation=isolation).compile_project(proj)

    return _compile
