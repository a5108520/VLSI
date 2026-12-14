"""Fresh, writable copy of the regression SoC + its database for the editing e2e test.

    python prepare_connect_db.py <target-dir> [design]   ->  <target-dir>/<design>/ and <target-dir>/design.db
                                                            (design: a regression / language-corpus design, default soc_v1)

The editing test APPLIES a change set, so it must never run against the repository's own files.
"""
import shutil
import sys
from pathlib import Path

from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import load_project

target = Path(sys.argv[1]).resolve()
name = sys.argv[2] if len(sys.argv) > 2 else "soc_v1"
tests = Path(__file__).resolve().parents[2] / "socrtl" / "tests"
src = tests / "regression_designs" / name
if not src.is_dir():   # a language-corpus design (unknown_module: a build that fails)
    src = tests / "language_corpus" / name
if target.exists():
    shutil.rmtree(target)
shutil.copytree(src, target / name, ignore=shutil.ignore_patterns("__pycache__", ".socrtl"))
with SnapshotStore(target / "design.db") as store:
    CompilationManager(store).compile_project(load_project(target / name / "project.yaml"))
print(target / "design.db")
