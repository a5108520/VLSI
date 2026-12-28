"""Time each step of "preview and validate" for a flatten. Plans and validates in a temporary copy; RTL is not changed.

    python tools/time_preview.py <project.yaml> <design.db> <instance path>
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from socrtl.services.export_service import load_context  # noqa: E402
from socrtl.services.project_service import load_project  # noqa: E402
from socrtl.services.transformation_service import FlattenInstance, TransformationEngine  # noqa: E402
from socrtl.services.validation_service import validate_plan  # noqa: E402


def main() -> None:
    project_file, db, instance = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3]
    start = last = time.perf_counter()

    def say(line: str) -> None:   # each progress line with the seconds since the previous one
        nonlocal last
        now = time.perf_counter()
        print(f"+{now - last:7.1f}s  {line[:150]}", flush=True)
        last = now

    project = load_project(project_file)
    model, _graph = load_context(db, None, project_file)
    say("RESULT loaded the design")
    plan = TransformationEngine(model, project.root_dir, project).plan([FlattenInstance(instance=instance)])
    say(f"RESULT planned: {plan.status}")
    if plan.status == "PLANNED":
        res = validate_plan(plan, model, project, progress=say)
        say(f"RESULT validated: passed={res.passed} scope={res.validation_scope}")
    print(f"RESULT total: {time.perf_counter() - start:.1f} s")


if __name__ == "__main__":
    main()