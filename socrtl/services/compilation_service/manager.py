"""Compilation Manager: project -> frontend(s) -> normalizer -> immutable snapshot."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import socrtl
from socrtl.frontends.base import (
    CompileRequest,
    FrontendExport,
    FrontendNotImplementedError,
    FrontendUnavailableError,
    SourceSpec,
)
from socrtl.frontends.registry import frontend_name_for
from socrtl.model.normalizer import ModelNormalizer, NormalizationContext
from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel, Diagnostic, DiagnosticStage, Severity, SnapshotStatus
from socrtl.services.check_service import run_checks
from socrtl.services.interface_service import build_interface_groups
from socrtl.services.project_service import ResolvedProject
from socrtl.workers.compile_worker.client import WorkerError
from socrtl.workers.compile_worker.runner import run_frontend

Isolation = Literal["inprocess", "subprocess"]


class CompilationError(Exception):
    """The compilation could not be attempted or the worker crashed."""


class UnsupportedProjectError(CompilationError):
    """The project needs functionality that is NOT IMPLEMENTED in this milestone."""


@dataclass(frozen=True)
class CompilationOutcome:
    model: DesignModel
    created: bool  # False => identical inputs were already compiled; stored snapshot reused


class CompilationManager:
    def __init__(self, store: SnapshotStore, isolation: Isolation = "inprocess",
                 worker_timeout_s: int = 900) -> None:
        self.store = store
        self.isolation = isolation
        self.worker_timeout_s = worker_timeout_s

    def compile_project(self, project: ResolvedProject) -> CompilationOutcome:
        groups: dict[str, list[SourceSpec]] = {}
        for s in project.sources:
            groups.setdefault(frontend_name_for(s.language), []).append(
                SourceSpec(path=s.path.resolve().as_posix(), language=s.language, library=s.library))

        requests: dict[str, CompileRequest] = {}
        for fe_name in sorted(groups):  # deterministic order
            requests[fe_name] = CompileRequest(
                root_dir=project.root_dir.as_posix(),
                top=project.top,
                sources=tuple(groups[fe_name]),
                include_dirs=tuple(p.as_posix() for p in project.include_dirs),
                library_dirs=tuple(p.as_posix() for p in project.library_dirs),
                library_files=tuple(p.as_posix() for p in project.library_files),
                library_exts=tuple(project.library_exts),
                defines=dict(project.defines),
                parameters=dict(project.parameters),
                options=dict(project.compiler.get(fe_name, {})),
            )

        exports: list[FrontendExport] = []
        if "ghdl" in requests and "slang" in requests:
            exports = self._run_mixed(requests)
        else:
            exports = [self._run(fe, requests[fe]) for fe in sorted(requests)]

        ctx = NormalizationContext(
            project_name=project.name,
            top=project.top,
            root_dir=project.root_dir.as_posix(),
            manifest_sha256=project.manifest_sha256,
            config=project.canonical_config(),
            source_origins={s.path.resolve().as_posix(): s.origin for s in project.sources},
            source_languages={s.path.resolve().as_posix(): s.language for s in project.sources},
            tool_version=socrtl.__version__,
        )
        model = ModelNormalizer().normalize(exports, ctx)
        if model.compilation.status == SnapshotStatus.OK:
            # logical interfaces first (checks read them), then findings; both are pure functions
            # of the snapshot, so they are stored *inside* it
            from socrtl.services.ip_service.manifest import load_manifest

            manifest_decls = [d for p, _ in project.ip_manifests for d in load_manifest(p, check_files=False).interface_declarations()]
            groups, notes = build_interface_groups(model, list(project.interfaces), manifest_decls)
            diags = [*model.diagnostics, *(
                Diagnostic(id=f"diag:{len(model.diagnostics) + i}", severity=Severity.WARNING,
                           stage=DiagnosticStage.NORMALIZE, code="interface-declaration", message=n)
                for i, n in enumerate(notes))]
            model = model.model_copy(update={"interface_groups": groups, "diagnostics": tuple(diags)})
            model = model.model_copy(update={"check_findings": run_checks(model)})
        saved = self.store.save(model)
        if not saved.created:
            model = self.store.load(saved.snapshot_id)
        return CompilationOutcome(model=model, created=saved.created)

    # ------------------------------------------------------------ mixed language
    def _run_mixed(self, requests: dict[str, CompileRequest]) -> list[FrontendExport]:
        """VHDL + SystemVerilog in one project.

        * SystemVerilog top: the VHDL entities are handed to the SV compiler as ports-only black boxes (generated from
          GHDL's analysed entities) and appear in the model as BLACKBOX definitions of language vhdl: their ports and
          the connections to them are real, their internals are NOT elaborated into the SV hierarchy.
        * VHDL top: the VHDL hierarchy is elaborated; the SystemVerilog sources are NOT elaborated under it (NOT IMPLEMENTED),
          so instances of SV modules are black boxes. A warning says so.
        """
        from socrtl.frontends.base import RawDiagnostic
        from socrtl.frontends.ghdl import blackbox_stubs

        g_req = requests["ghdl"].model_copy(update={"options": {**requests["ghdl"].options, "mixed": True}})
        g_exp = self._run("ghdl", g_req)
        if g_exp.top_paths:
            g_exp.diagnostics.append(RawDiagnostic(
                severity="warning", stage="elaborate", code="mixed-vhdl-top",
                message="mixed-language design with a VHDL top: the SystemVerilog sources are NOT elaborated under it "
                        "(NOT IMPLEMENTED); instances of SystemVerilog modules are black boxes"))
            return [g_exp]
        s_req = requests["slang"]
        s_req = s_req.model_copy(update={"options": {**s_req.options, "vhdl_blackboxes": blackbox_stubs(g_exp)}})
        s_exp = self._run("slang", s_req)
        seen = {d.name for d in s_exp.definitions if d.language.value == "vhdl"}
        g_exp.definitions = [d for d in g_exp.definitions if d.name not in seen]
        return [g_exp, s_exp]

    # ---------------------------------------------------------------- execution
    def _run(self, frontend: str, request: CompileRequest) -> FrontendExport:
        try:
            if self.isolation == "inprocess":
                return run_frontend(frontend, request)
            return self._run_in_worker(frontend, request)
        except FrontendNotImplementedError as exc:
            raise UnsupportedProjectError(str(exc)) from exc
        except FrontendUnavailableError as exc:
            raise CompilationError(f"frontend '{frontend}' unavailable: {exc}") from exc
        except WorkerError as exc:
            raise CompilationError(str(exc)) from exc

    def _run_in_worker(self, frontend: str, request: CompileRequest) -> FrontendExport:
        pkg_parent = str(Path(socrtl.__file__).resolve().parent.parent)
        with tempfile.TemporaryDirectory(prefix="socrtl-worker-") as tmp:
            req_f, out_f = Path(tmp, "request.json"), Path(tmp, "output.json")
            req_f.write_text(request.model_dump_json(), encoding="utf-8")
            env = dict(os.environ)
            env["PYTHONPATH"] = pkg_parent + os.pathsep + env.get("PYTHONPATH", "")
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "socrtl.workers.compile_worker", "--frontend", frontend,
                     "--request", str(req_f), "--output", str(out_f)],
                    capture_output=True, text=True, timeout=self.worker_timeout_s, env=env)
            except subprocess.TimeoutExpired as exc:
                raise CompilationError(f"compile worker timed out after {self.worker_timeout_s}s") from exc
            if not out_f.is_file():
                raise CompilationError(
                    f"compile worker died (exit {proc.returncode}) without output:\n{proc.stderr}")
            payload = json.loads(out_f.read_text("utf-8"))
        if payload["ok"]:
            return FrontendExport.model_validate(payload["export"])
        if payload["error_type"] == "FrontendNotImplementedError":
            raise FrontendNotImplementedError(payload["error"])
        if payload["error_type"] == "FrontendUnavailableError":
            raise FrontendUnavailableError(payload["error"])
        raise CompilationError(f"compile worker failed: {payload['error']}")
