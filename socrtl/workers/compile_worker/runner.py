"""The compile pipeline shared by in-process execution and the isolated worker."""

from __future__ import annotations

import os

from socrtl.frontends.base import CompileRequest, FrontendExport
from socrtl.frontends.registry import create_frontend


def run_frontend(frontend: str, request: CompileRequest) -> FrontendExport:
    if frontend == "ghdl" and not os.environ.get("SOCRTL_WORKER"):
        # libghdl keeps process-global state: every VHDL compile gets its own process
        from .client import run_in_worker

        out = run_in_worker(frontend, request)
        plan = _take_compat_plan(out)
        if plan:   # compat rewrite the designer agreed to: compile again with it, in a fresh process
            out = run_in_worker(frontend, request.model_copy(update={"options": {**request.options, "compat_edits": plan}}))
        return out
    fe = create_frontend(frontend)
    compiled = fe.compile(request)
    elaborated = fe.elaborate(compiled)
    return fe.export_model(elaborated)


def _take_compat_plan(out: FrontendExport) -> dict | None:
    """The GHDL compile's compat-rewrite plan (a note with code ghdl-compat-plan), removed from the diagnostics."""
    import json

    for d in list(out.diagnostics):
        if d.code == "ghdl-compat-plan":
            out.diagnostics.remove(d)
            try:
                return json.loads(d.message)
            except ValueError:
                return None
    return None
