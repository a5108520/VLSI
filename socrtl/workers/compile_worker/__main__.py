"""Worker entry point:

    python -m socrtl.workers.compile_worker --frontend slang --request req.json --output out.json

Reads a CompileRequest (JSON), runs the frontend pipeline, writes
``{"ok": true, "export": {...}}`` or ``{"ok": false, "error_type": ..., "error": ...}``.
This is the unit that runs inside the compiler container (see containers/).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

from socrtl.frontends.base import CompileRequest, FrontendNotImplementedError, FrontendUnavailableError

from .runner import run_frontend


def main(argv: list[str] | None = None) -> int:
    os.environ["SOCRTL_WORKER"] = "1"
    ap = argparse.ArgumentParser(prog="socrtl-compile-worker")
    ap.add_argument("--frontend", required=True)
    ap.add_argument("--request", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--facts", action="store_true", help="print the per-file dependency facts instead of the model")
    args = ap.parse_args(argv)

    try:
        request = CompileRequest.model_validate_json(args.request.read_text("utf-8"))
        if args.facts:
            from socrtl.frontends.registry import create_frontend

            facts = create_frontend(args.frontend).file_facts(request)
            payload = {"ok": True, "facts": [json.loads(f.model_dump_json()) for f in facts]}
        else:
            export = run_frontend(args.frontend, request)
            payload = {"ok": True, "export": json.loads(export.model_dump_json())}
        code = 0
    except (FrontendNotImplementedError, FrontendUnavailableError) as exc:
        payload = {"ok": False, "error_type": type(exc).__name__, "error": str(exc)}
        code = 3
    except Exception as exc:  # noqa: BLE001 - report everything to the parent
        payload = {"ok": False, "error_type": type(exc).__name__,
                   "error": f"{exc}\n{traceback.format_exc()}"}
        code = 1
    args.output.write_text(json.dumps(payload), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
