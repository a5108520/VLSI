"""Why would validating a flatten compile the full chip? Plans only: no validation compile, nothing written.

    python tools/why_full_validation.py <project.yaml> <design.db> <instance path>
"""

from __future__ import annotations

import linecache
import sys
from pathlib import Path


def _find_code() -> None:
    """Put the folder holding socrtl/ on the path: the source tree, or anywhere inside an installed release."""
    root = Path(__file__).resolve().parents[1]
    if (root / "socrtl" / "__init__.py").is_file():
        sys.path.insert(0, str(root))
        return
    found = sorted(root.rglob("socrtl/__init__.py"), key=lambda p: p.stat().st_mtime)
    if found:   # several installed versions: the newest
        print(f"using the code in {found[-1].parent.parent}")
        sys.path.insert(0, str(found[-1].parent.parent))


_find_code()

from socrtl.services.export_service import load_context  # noqa: E402
from socrtl.services.project_service import load_project  # noqa: E402
from socrtl.services.transformation_service import FlattenInstance, TransformationEngine  # noqa: E402
from socrtl.services.validation_service.scoped import select_validation_scope  # noqa: E402


def main() -> None:
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    project_file, db, instance = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3]
    if not db.is_file():
        sys.exit(f"database not found: {db}")
    project = load_project(project_file)
    model, _graph = load_context(db, None, project_file)
    # planned the way the app does it: with the project's settings (black boxes, env)
    plan = TransformationEngine(model, project.root_dir, project).plan([FlattenInstance(instance=instance)])
    if plan.status != "PLANNED":
        print(f"RESULT: the flatten could not be planned (status {plan.status})")
        for f in plan.failures():
            print(f"    {f.id}: {f.detail}")
        sys.exit(1)
    code = select_validation_scope.__code__
    at: list[int] = []   # the line that returned (works on any release, also without reason reporting)

    def local(frame, event, arg):
        if event == "return" and arg is None:
            at.append(frame.f_lineno)
        return local

    sys.settrace(lambda frame, event, arg: local if frame.f_code is code else None)
    try:
        sel = select_validation_scope(plan, model, project)
    finally:
        sys.settrace(None)
    if sel is None:
        line = at[-1] if at else 0
        print(f"RESULT: full-chip validation, rejected at scoped.py line {line}:")
        for n in range(max(1, line - 5), line + 1):
            print("    " + linecache.getline(code.co_filename, n).rstrip())
    else:
        print(f"RESULT: scoped check chosen: {len(sel.real_files)} real file(s), {len(sel.package_files)} package file(s), "
              f"{len(sel.stub_def_ids)} stub(s). If it is still slow, it fell back after compiling.")


if __name__ == "__main__":
    main()