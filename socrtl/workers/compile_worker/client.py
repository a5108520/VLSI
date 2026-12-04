"""Run a frontend in a separate Python process (the compile worker) and read its answer.

Used for frontends that keep process-global compiler state (libghdl): every compile must start from a fresh process.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import socrtl
from socrtl.frontends.base import (
    CompileRequest,
    FileFacts,
    FrontendExport,
    FrontendNotImplementedError,
    FrontendUnavailableError,
)


class WorkerError(Exception):
    """The worker crashed, timed out or reported an unexpected failure."""


def _run(frontend: str, request: CompileRequest, timeout_s: int, facts: bool) -> dict:
    pkg_parent = str(Path(socrtl.__file__).resolve().parent.parent)
    with tempfile.TemporaryDirectory(prefix="socrtl-worker-") as tmp:
        req_f, out_f = Path(tmp, "request.json"), Path(tmp, "output.json")
        req_f.write_text(request.model_dump_json(), encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = pkg_parent + os.pathsep + env.get("PYTHONPATH", "")
        # SOCRTL_GHDL_WORKER_CMD: run the VHDL worker through another interpreter / a container, e.g.
        #   "apptainer exec --bind /design03 ghdl.sif /opt/venv/bin/python"   (the host then needs no libghdl at all)
        launcher = shlex.split(os.environ.get("SOCRTL_GHDL_WORKER_CMD", "")) if frontend == "ghdl" else []
        cmd = [*(launcher or [sys.executable]), "-m", "socrtl.workers.compile_worker", "--frontend", frontend,
               "--request", str(req_f), "--output", str(out_f)] + (["--facts"] if facts else [])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, env=env)
        except subprocess.TimeoutExpired as exc:
            raise WorkerError(f"compile worker timed out after {timeout_s}s") from exc
        if not out_f.is_file():
            raise WorkerError(f"compile worker died (exit {proc.returncode}) without output:\n{proc.stderr}")
        payload = json.loads(out_f.read_text("utf-8"))
    if not payload["ok"]:
        if payload["error_type"] == "FrontendNotImplementedError":
            raise FrontendNotImplementedError(payload["error"])
        if payload["error_type"] == "FrontendUnavailableError":
            raise FrontendUnavailableError(payload["error"])
        raise WorkerError(f"compile worker failed: {payload['error']}")
    return payload


def run_in_worker(frontend: str, request: CompileRequest, timeout_s: int = 900) -> FrontendExport:
    return FrontendExport.model_validate(_run(frontend, request, timeout_s, False)["export"])


def facts_in_worker(frontend: str, request: CompileRequest, timeout_s: int = 900) -> list[FileFacts]:
    return [FileFacts.model_validate(f) for f in _run(frontend, request, timeout_s, True)["facts"]]
