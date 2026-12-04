"""The compile pipeline shared by in-process execution and the isolated worker."""

from __future__ import annotations

import os

from socrtl.frontends.base import CompileRequest, FrontendExport
from socrtl.frontends.registry import create_frontend


def run_frontend(frontend: str, request: CompileRequest) -> FrontendExport:
    if frontend == "ghdl" and not os.environ.get("SOCRTL_WORKER"):
        # libghdl keeps process-global state: every VHDL compile gets its own process
        from .client import run_in_worker

        return run_in_worker(frontend, request)
    fe = create_frontend(frontend)
    compiled = fe.compile(request)
    elaborated = fe.elaborate(compiled)
    return fe.export_model(elaborated)
