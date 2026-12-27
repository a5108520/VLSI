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


def default_timeout_s() -> int:
    """Compile worker timeout in seconds: ``$SOCBUILDER_COMPILE_TIMEOUT`` (positive int), else 900s."""
    raw = os.environ.get("SOCBUILDER_COMPILE_TIMEOUT", "").strip()
    if raw:
        try:
            val = int(raw)
            if val > 0:
                return val
        except ValueError:
            pass
    return 900


def _run(frontend: str, request: CompileRequest, timeout_s: int, facts: bool) -> dict:
    pkg_parent = str(Path(socrtl.__file__).resolve().parent.parent)
    # SOCRTL_WORKER_TMP: a folder the launcher's side sees under the SAME path (needed when the worker runs on another host
    # through ssh, or in a container that binds only some folders). Default: the local temp folder.
    shared = os.environ.get("SOCRTL_WORKER_TMP") or None
    if shared:
        Path(shared).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="socrtl-worker-", dir=shared) as tmp:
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
        except OSError as exc:  # the launcher program does not exist / is not executable
            raise WorkerError(f"cannot start the compile worker `{' '.join(cmd[:len(launcher) or 1])}`: {exc}") from exc
        if not out_f.is_file():
            hint = ("" if not launcher else
                    f"\n(launcher: {' '.join(launcher)}; the worker must see {tmp} under the same path - set "
                    "SOCRTL_WORKER_TMP to a shared folder; `socbuilder doctor` runs a test compile)")
            raise WorkerError(f"compile worker died (exit {proc.returncode}) without output:\n{proc.stderr}{hint}")
        payload = json.loads(out_f.read_text("utf-8"))
        # libghdl prints the construct it could not handle on the worker's output: put it into that error
        said = [ln.strip() for ln in f"{proc.stdout}\n{proc.stderr}".splitlines() if ln.strip()][-6:]
        for d in ((payload.get("export") or {}).get("diagnostics") or []) if said else []:
            if d.get("code") == "ghdl-internal-error":
                d["message"] += "\nGHDL said: " + " | ".join(said)
    if not payload["ok"]:
        if payload["error_type"] == "FrontendNotImplementedError":
            raise FrontendNotImplementedError(payload["error"])
        if payload["error_type"] == "FrontendUnavailableError":
            raise FrontendUnavailableError(payload["error"])
        raise WorkerError(f"compile worker failed: {payload['error']}")
    return payload


def run_in_worker(frontend: str, request: CompileRequest, timeout_s: int | None = None) -> FrontendExport:
    t = default_timeout_s() if timeout_s is None else timeout_s
    return FrontendExport.model_validate(_run(frontend, request, t, False)["export"])


def facts_in_worker(frontend: str, request: CompileRequest, timeout_s: int | None = None) -> list[FileFacts]:
    t = default_timeout_s() if timeout_s is None else timeout_s
    return [FileFacts.model_validate(f) for f in _run(frontend, request, t, True)["facts"]]
