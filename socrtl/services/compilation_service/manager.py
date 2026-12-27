"""Compilation Manager: project -> frontend(s) -> normalizer -> immutable snapshot."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

import socrtl
from socrtl.buildinfo import code_fingerprint
from socrtl.frontends.base import (
    CompileRequest,
    FrontendExport,
    FrontendNotImplementedError,
    FrontendUnavailableError,
    SourceSpec,
)
from socrtl.frontends.registry import create_frontend, frontend_name_for
from socrtl.model.normalizer import ModelNormalizer, NormalizationContext
from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel, Diagnostic, DiagnosticStage, Severity, SnapshotStatus
from socrtl.services.check_service import run_checks
from socrtl.services.compilation_service.inputs import InputCheck, cache_get, cache_put, check, run_key
from socrtl.services.compilation_service.inputs import record as record_inputs
from socrtl.services.interface_service import build_interface_groups
from socrtl.services.project_service import ResolvedProject
from socrtl.workers.compile_worker.client import WorkerError, default_timeout_s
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
    timings: tuple[tuple[str, float], ...] = field(default=())   # (stage, seconds), for the compile log


class CompilationManager:
    def __init__(self, store: SnapshotStore | None = None, isolation: Isolation = "inprocess",
                 worker_timeout_s: int | None = None) -> None:
        self.store = store
        self.isolation = isolation
        self.worker_timeout_s = default_timeout_s() if worker_timeout_s is None else worker_timeout_s
        self._say: Callable[[str], None] = lambda _m: None
        self._notice: Callable[[str, dict[str, Any]], None] = lambda _k, _d: None
        self._timings: list[tuple[str, float]] = []
        self._use_cache = False

    def compile_project(self, project: ResolvedProject, progress: Callable[[str], None] | None = None,
                        force: bool = False,
                        notice: Callable[[str, dict[str, Any]], None] | None = None,
                        persist: bool = True,
                        source_root: Path | None = None,
                        for_validation: bool = False,
                        need_instance_syntax: bool = False,
                        run_interfaces: bool = True) -> CompilationOutcome:
        """See :meth:`_compile_project`. The garbage collector is paused meanwhile: a compile makes millions of objects
        and no garbage cycles worth collecting; the collector rescanning them made it about 30% slower (same peak memory)."""
        from socrtl.model.gc_pause import paused

        with paused():
            return self._compile_project(project, progress, force, notice,
                                         persist=persist, source_root=source_root,
                                         for_validation=for_validation,
                                         need_instance_syntax=need_instance_syntax,
                                         run_interfaces=run_interfaces)

    def _compile_project(self, project: ResolvedProject, progress: Callable[[str], None] | None = None,
                         force: bool = False,
                         notice: Callable[[str, dict[str, Any]], None] | None = None,
                         persist: bool = True,
                         source_root: Path | None = None,
                         for_validation: bool = False,
                         need_instance_syntax: bool = False,
                         run_interfaces: bool = True) -> CompilationOutcome:
        """``progress`` (optional) receives one human-readable line per stage (frontend runs, normalize, checks, save).
        ``notice`` (optional) gets ``(kind, data)`` as soon as something needs the designer, while the compile goes on:
        ``("compat", {case_statements, suggestions})`` when the VHDL step reports case statements GHDL rejects.

        When no input changed since the latest snapshot (see :mod:`.inputs`: configuration, compiler and SoC Builder
        versions, the content of every file the compilers read, the folders they are in), compiling again would give the
        same snapshot: it is returned without compiling (``created`` False). ``force`` compiles anyway.
        When ``persist`` is False (or ``store`` is None), the compiled :class:`DesignModel` is returned in memory
        without writing to SQLite or recording build-input artifacts."""
        self._say = progress or (lambda _m: None)
        self._notice = notice or (lambda _k, _d: None)
        self._timings = []
        do_persist = persist and self.store is not None
        # reuse unchanged compiler runs (not with force or for_validation: light exports omit syntax/refs/process_trees)
        self._use_cache = (
            not force
            and not for_validation
            and not os.environ.get("SOCRTL_NO_RUN_CACHE")
            and self.store is not None
            and str(self.store.path) != ":memory:"
        )
        try:
            if not force and do_persist:
                assert self.store is not None
                sid = self.store.latest_snapshot_id()
                if sid is not None:
                    t0 = time.monotonic()
                    chk = self.check_inputs(project, sid)
                    self._timings.append(("check inputs for changes", time.monotonic() - t0))
                    if chk.up_to_date:
                        self._say(f"up to date: no input changed since {sid} (checked in {time.monotonic() - t0:.1f}s); "
                                  "compile skipped")
                        t1 = time.monotonic()
                        model = self.store.load(sid)
                        self._timings.append(("load the snapshot", time.monotonic() - t1))
                        return self._keep(project, CompilationOutcome(model=model, created=False,
                                                                      timings=tuple(self._timings)))
                    self._say(f"compiling: {chk.reason}")
                    for c in chk.changed[:10]:
                        self._say(f"  changed: {c}")
                    if len(chk.changed) > 10:
                        self._say(f"  ... and {len(chk.changed) - 10} more")
            out = self._compile(project, persist=do_persist, source_root=source_root,
                                for_validation=for_validation,
                                need_instance_syntax=need_instance_syntax,
                                run_interfaces=run_interfaces)
            return self._keep(project, out) if do_persist else out
        finally:
            self._say = lambda _m: None
            self._notice = lambda _k, _d: None

    def _keep(self, project: ResolvedProject, out: CompilationOutcome) -> CompilationOutcome:
        """project.yaml ``review.keep_sources``: keep a compressed copy of each compiled file version (review reports)."""
        if not getattr(project, "keep_sources", False) or self.store is None or str(self.store.path) == ":memory:":
            return out
        from socrtl.services.review_service import keep_sources

        t0 = time.monotonic()
        try:   # a side job of the compile: it never makes the compile fail
            n = keep_sources(self.store.path, [(f.path, f.sha256) for f in out.model.files])
        except Exception as exc:  # noqa: BLE001
            self._say(f"warning: source copies for review reports were not kept (review.keep_sources): {exc}")
            n = 0
        if n:
            self._say(f"kept a copy of {n} new source file version(s) for review reports (review.keep_sources)")
        return CompilationOutcome(model=out.model, created=out.created,
                                  timings=(*out.timings, ("keep source copies", time.monotonic() - t0)))

    def check_inputs(self, project: ResolvedProject, snapshot_id: str | None = None) -> InputCheck:
        """Did any input of ``snapshot_id`` (default: the latest) change? Exact, without compiling."""
        if self.store is None:
            return InputCheck(False, "no snapshot store")
        sid = snapshot_id or self.store.latest_snapshot_id()
        if sid is None:
            return InputCheck(False, "no snapshot yet")
        rec = self.store.get_artifact("build", sid)
        fes = ((rec or {}).get("inputs") or {}).get("frontends", {})
        versions = {}
        for fe in fes:
            try:
                versions[fe] = create_frontend(fe).version()
            except Exception:  # noqa: BLE001 - a compiler that does not load: not the same compiler
                versions[fe] = "unavailable"
        return check(rec, project, code_fingerprint(), versions)

    def _compile(self, project: ResolvedProject, *, persist: bool = True,
                 source_root: Path | None = None,
                 for_validation: bool = False,
                 need_instance_syntax: bool = False,
                 run_interfaces: bool = True) -> CompilationOutcome:
        say = self._say
        started_ns = time.time_ns()
        groups: dict[str, list[SourceSpec]] = {}
        for s in project.sources:
            groups.setdefault(frontend_name_for(s.language), []).append(
                SourceSpec(path=s.path.as_posix(), language=s.language, library=s.library))   # already absolute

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
                options={**dict(project.compiler.get(fe_name, {})),
                         **({"blackbox_modules": list(project.blackbox_modules)}
                            if fe_name == "slang" and project.blackbox_modules else {}),
                         **({"case_select_rewrite": True}
                            if fe_name == "ghdl" and (project.compat or {}).get("vhdl_case_select_rewrite") else {})},
                for_validation=for_validation,
                need_instance_syntax=need_instance_syntax,
            )

        say(f"{len(project.sources)} source file(s): " + ", ".join(f"{fe} {len(groups[fe])}" for fe in sorted(groups))
            + f"; top {project.top}")
        exports: list[FrontendExport] = []
        if "ghdl" in requests and "slang" in requests:
            exports = self._run_mixed(requests)
        else:
            exports = [self._run(fe, requests[fe]) for fe in sorted(requests)]

        # When compiling a temporary validation workspace whose untouched files or directories are
        # symlinked / junctioned to the original project root, frontends that canonicalize paths
        # (e.g. Slang) report the original root path; map those back to the workspace root so
        # rel_path, source_origins, and snapshot_id stay identical to a real-tree compile.
        alias_root = source_root if source_root is not None else getattr(project, "source_root", None)
        if alias_root is not None:
            _remap_export_paths(exports, alias_root, project.root_dir)

        ctx = NormalizationContext(
            project_name=project.name,
            top=project.top,
            root_dir=project.root_dir.as_posix(),
            manifest_sha256=project.manifest_sha256,
            config=project.canonical_config(),
            source_origins={s.path.as_posix(): s.origin for s in project.sources},
            source_languages={s.path.as_posix(): s.language for s in project.sources},
            tool_version=socrtl.__version__,
            code=code_fingerprint(),
        )
        say("normalizing the design model ...")
        t0 = time.monotonic()
        model = ModelNormalizer().normalize(exports, ctx)
        self._timings.append(("normalize", time.monotonic() - t0))
        say(f"normalized in {time.monotonic() - t0:.1f}s: {len(model.instances)} instance(s), "
            f"{model.error_count} compile error(s)")
        if model.compilation.status == SnapshotStatus.OK:
            # logical interfaces first (checks read them), then findings; both are pure functions
            # of the snapshot, so they are stored *inside* it
            t_chk = time.monotonic()
            if run_interfaces:
                from socrtl.services.ip_service.manifest import load_manifest

                say("interfaces and design checks ...")
                manifest_decls = [d for p, _ in project.ip_manifests for d in load_manifest(p, check_files=False).interface_declarations()]
                groups, notes = build_interface_groups(model, list(project.interfaces), manifest_decls)
                diags = [*model.diagnostics, *(
                    Diagnostic(id=f"diag:{len(model.diagnostics) + i}", severity=Severity.WARNING,
                               stage=DiagnosticStage.NORMALIZE, code="interface-declaration", message=n)
                    for i, n in enumerate(notes))]
                model = model.model_copy(update={"interface_groups": groups, "diagnostics": tuple(diags)})
            else:
                say("design checks ...")
            model = model.model_copy(update={"check_findings": run_checks(model)})
            self._timings.append(("interfaces + design checks" if run_interfaces else "design checks",
                                  time.monotonic() - t_chk))
        if not persist or self.store is None:
            return CompilationOutcome(model=model, created=True, timings=tuple(self._timings))
        say("saving the snapshot ...")
        t_save = time.monotonic()
        saved = self.store.save(model)
        # which code built it (an app opening a database built by older code rebuilds it). A reused snapshot has the same
        # id, and the id includes the code fingerprint, so it was made by this code too
        # its inputs too, for the next up-to-date check (refreshed by every compile that gives this snapshot)
        if not saved.created:
            model = self.store.load(saved.snapshot_id)
        self.store.put_artifact("build", saved.snapshot_id, {"code": code_fingerprint(), "version": socrtl.__version__,
                                                              "inputs": record_inputs(model, project, started_ns)},
                                saved.snapshot_id)
        self._timings.append(("save the snapshot", time.monotonic() - t_save))
        return CompilationOutcome(model=model, created=saved.created, timings=tuple(self._timings))

    # ------------------------------------------------------------ mixed language
    def _run_mixed(self, requests: dict[str, CompileRequest]) -> list[FrontendExport]:
        """VHDL + SystemVerilog in one project.

        * SystemVerilog top: the SV compiler sees each VHDL entity as a ports-only declaration (generated from GHDL's
          analysed entities). Then GHDL elaborates every VHDL entity that an SV instance uses AT THAT INSTANCE'S PATH, with
          the instance's generics, and its whole VHDL hierarchy (signals, processes, sub-entities) is merged under the
          SV instance: one elaborated design across the language boundary. An entity GHDL cannot elaborate stays a
          BLACKBOX (ports only) and a warning says why.
        * VHDL top: the VHDL hierarchy is elaborated by GHDL; then Slang elaborates every SystemVerilog module that a
          VHDL instance uses, as a top with that instance's generics as parameter overrides, and the result is re-rooted
          at the VHDL instance's path. A module Slang cannot elaborate stays a BLACKBOX and a warning says why.
        """
        from socrtl.frontends.base import RawDiagnostic
        from socrtl.frontends.ghdl import blackbox_stubs

        g_req = requests["ghdl"].model_copy(update={"options": {**requests["ghdl"].options, "mixed": True}})
        g_exp = self._run("ghdl", g_req)
        if g_exp.top_paths:
            if g_exp.succeeded:
                self._graft_sv(requests["slang"], g_exp)
            return [g_exp]
        s_req = requests["slang"]
        stubs = blackbox_stubs(g_exp)
        s_req = s_req.model_copy(update={"options": {**s_req.options, "vhdl_blackboxes": stubs}})
        s_exp = self._run("slang", s_req)
        used = {i.definition_name for i in s_exp.instances}
        for st in stubs:   # ports the SV declaration of an instantiated entity could not size per instance
            for n in st.get("notes") or ():
                if st["name"] in used:
                    s_exp.diagnostics.append(RawDiagnostic(
                        severity="warning", stage="elaborate", code="mixed-port-width",
                        message=f"VHDL entity '{st['name']}' seen from SystemVerilog: {n}"))
        if s_exp.succeeded:
            self._graft_vhdl(requests["ghdl"], g_exp, s_exp)
        seen = {d.name for d in s_exp.definitions if d.language.value == "vhdl"}
        g_exp.definitions = [d for d in g_exp.definitions if d.name not in seen]
        return [g_exp, s_exp]

    def _graft_vhdl(self, g_base: CompileRequest, g_exp: FrontendExport, s_exp: FrontendExport) -> None:
        """Elaborate the VHDL entities under the SV instances that use them and merge them into ``s_exp`` (in place)."""
        from socrtl.frontends.base import RawDiagnostic

        boxes = {d.name for d in s_exp.definitions if d.kind == "blackbox" and d.language.value == "vhdl"}
        graft = [{"entity": i.definition_name, "path": i.path, "generics": dict(i.parameter_values)}
                 for i in s_exp.instances if i.definition_name in boxes]
        if not graft:
            return
        req = g_base.model_copy(update={"options": {**g_base.options, "mixed": True, "graft": graft}})
        try:
            v = self._run("ghdl", req)
        except CompilationError as exc:
            v = None
            why = str(exc)
        else:
            why = "; ".join(d.message for d in v.diagnostics if d.severity in ("error", "fatal"))[:400]
        if v is None or not v.succeeded:
            s_exp.diagnostics.append(RawDiagnostic(
                severity="warning", stage="elaborate", code="mixed-vhdl-not-elaborated",
                message=f"the VHDL entities under the SystemVerilog top are ports only (black boxes): GHDL could not "
                        f"elaborate them: {why or 'no reason given'}"))
            return
        roots = {g["path"] for g in graft}
        mine = {i.path: i for i in v.instances}
        for inst in s_exp.instances:
            got = mine.get(inst.path)
            if inst.path not in roots or got is None:
                continue
            # the SV side keeps the instance itself (name, place, syntax, connections); the VHDL side gives its insides
            inst.endpoints = got.endpoints
            # VHDL names are case-insensitive: `.ADDR(a)` of the SV instance is the VHDL port `addr`
            vports = {e.name.lower(): e.name for e in got.endpoints if e.kind == "port"}
            for c in inst.connections:
                if c.port_name not in vports.values() and c.port_name.lower() in vports:
                    c.port_name = vports[c.port_name.lower()]
            inst.assignments = got.assignments
            inst.process_trees = got.process_trees   # they index into the assignments
            inst.n_procedures = got.n_procedures
            inst.parameter_values = {**inst.parameter_values, **got.parameter_values}
        s_exp.instances.extend(i for i in v.instances
                               if i.path not in roots and any(i.path.startswith(r + ".") for r in roots))
        full = {d.name: d for d in v.definitions if d.elaborated}
        names = {d.name for d in s_exp.definitions}
        s_exp.definitions = [full.get(d.name, d) if d.name in boxes else d for d in s_exp.definitions]
        s_exp.definitions.extend(d for n, d in sorted(full.items()) if n not in names)
        known = {(d.code, d.message) for d in (*g_exp.diagnostics, *s_exp.diagnostics)}
        s_exp.diagnostics.extend(d for d in v.diagnostics if (d.code, d.message) not in known)

    def _graft_sv(self, s_base: CompileRequest, g_exp: FrontendExport) -> None:
        """VHDL top: elaborate the SV modules under the VHDL instances that use them and merge them into ``g_exp``."""
        from socrtl.frontends.base import RawDiagnostic
        from socrtl.frontends.ghdl import blackbox_stubs

        boxes = {d.name for d in g_exp.definitions if d.kind == "blackbox" and d.language.value == "systemverilog"}
        users = [i for i in g_exp.instances if i.definition_name in boxes]
        if not users:
            return
        stubs = blackbox_stubs(g_exp)
        runs: dict[tuple[str, tuple[tuple[str, str], ...]], FrontendExport | str] = {}
        full: dict[str, Any] = {}
        roots: set[str] = set()
        added: list[Any] = []
        for inst in users:
            params = tuple(sorted((k, _sv_param(v)) for k, v in inst.parameter_values.items() if _sv_param(v) is not None))
            key = (inst.definition_name, params)
            if key not in runs:
                req = s_base.model_copy(update={"top": inst.definition_name, "parameters": dict(params),
                                                "options": {**s_base.options, "vhdl_blackboxes": stubs}})
                try:
                    out = self._run("slang", req)
                    runs[key] = out if out.succeeded else "; ".join(
                        d.message for d in out.diagnostics if d.severity in ("error", "fatal"))[:400]
                except CompilationError as exc:
                    runs[key] = str(exc)
            got = runs[key]
            if isinstance(got, str):
                g_exp.diagnostics.append(RawDiagnostic(
                    severity="warning", stage="elaborate", code="mixed-sv-not-elaborated",
                    message=f"SystemVerilog module '{inst.definition_name}' under {inst.path} is ports only (a black box): "
                            f"Slang could not elaborate it: {got or 'no reason given'}"))
                continue
            top = got.top_paths[0] if got.top_paths else inst.definition_name
            moved = [_reroot(i.model_copy(deep=True), top, inst.path) for i in got.instances]
            head = next((i for i in moved if i.path == inst.path), None)
            if head is None:
                continue
            inst.endpoints, inst.assignments, inst.n_procedures = head.endpoints, head.assignments, head.n_procedures
            inst.process_trees = head.process_trees   # they index into the assignments
            inst.parameter_values = {**inst.parameter_values, **head.parameter_values}
            added.extend(i for i in moved if i.path != inst.path)
            roots.add(inst.path)
            for d in got.definitions:
                if d.elaborated and d.language.value == "systemverilog" and d.name not in full:
                    full[d.name] = _reroot(d.model_copy(deep=True), top, inst.path)
            have = {f.path for f in g_exp.files}
            g_exp.files.extend(f for f in got.files if f.path not in have)
            known = {(x.code, x.message) for x in g_exp.diagnostics}
            g_exp.diagnostics.extend(x for x in got.diagnostics if (x.code, x.message) not in known)
        g_exp.instances.extend(added)
        # GHDL said "a black box" for these instances before Slang elaborated them: no longer true
        g_exp.diagnostics = [x for x in g_exp.diagnostics if not (x.code == "ghdl-unbound" and any(
            f"instantiates '{n}'" in x.message for n in full))]
        names = {d.name for d in g_exp.definitions}
        g_exp.definitions = [full.get(d.name, d) if d.name in boxes else d for d in g_exp.definitions]
        g_exp.definitions.extend(d for n, d in sorted(full.items()) if n not in names)

    # ---------------------------------------------------------------- execution
    def _run(self, frontend: str, request: CompileRequest) -> FrontendExport:
        tool = {"slang": "SystemVerilog (slang)", "ghdl": "VHDL (GHDL)"}.get(frontend, frontend)
        what = f" top {request.top}" if request.top else ""
        t0 = time.monotonic()
        key = cache_dir = None
        if self._use_cache and self.store is not None:
            try:
                version = create_frontend(frontend).version()
            except Exception:  # noqa: BLE001 - not loadable: run it (and report that)
                version = None
            if version and version != "unavailable":
                cache_dir = self.store.path.parent / f"{self.store.path.name}.fecache"
                key = run_key(frontend, version, code_fingerprint(), request.model_dump_json())
                hit = cache_get(cache_dir, key)
                if hit is not None:
                    out = FrontendExport.model_validate(hit)
                    self._timings.append((f"{tool}{what} (reused)", time.monotonic() - t0))
                    self._say(f"{tool}: {len(request.sources)} file(s){what}: reused, its inputs are unchanged "
                              f"({time.monotonic() - t0:.1f}s)")
                    return out
        self._say(f"{tool}: {len(request.sources)} file(s){what} ...")
        started_ns = time.time_ns()
        try:
            if self.isolation == "inprocess":
                out = run_frontend(frontend, request)
            else:
                out = self._run_in_worker(frontend, request)
        except FrontendNotImplementedError as exc:
            raise UnsupportedProjectError(str(exc)) from exc
        except FrontendUnavailableError as exc:
            raise CompilationError(f"frontend '{frontend}' unavailable: {exc}") from exc
        except WorkerError as exc:
            raise CompilationError(str(exc)) from exc
        errs = [d for d in out.diagnostics if d.severity in ("error", "fatal")]
        if key and cache_dir and out.succeeded and not errs:
            cache_put(cache_dir, key, out, (*request.include_dirs, *request.library_dirs), started_ns)
        self._timings.append((f"{tool}{what}", time.monotonic() - t0))
        self._say(f"{tool}: done in {time.monotonic() - t0:.1f}s ({len(out.definitions)} definition(s), "
                  f"{len(errs)} error(s))")
        for d in errs[:20]:
            at = f"{d.location.file}:{d.location.start_line}: " if d.location is not None else ""
            self._say(f"  {d.severity}: {at}{d.message}")
        # how to fix them, right away (the full text of each is also in the diagnostics at the end of the log)
        hints = [d for d in out.diagnostics if d.code in ("ghdl-option-hint", "ghdl-rewrite-hint")]
        for d in hints[:21]:
            first, *rest = d.message.splitlines()
            self._say(f"  fix: {first}")
            for line in rest[:6]:
                self._say(f"       {line}")
        if len(hints) > 21:
            self._say(f"  fix: ... {len(hints) - 21} more suggestion(s) in the diagnostics at the end of the log")
        cands = compat_from_diagnostics(out.diagnostics, request.root_dir)
        if cands:
            try:
                self._notice("compat", cands)    # ask the designer now, not after the rest of a long compile
            except Exception:  # noqa: BLE001 - informational: the compile goes on
                pass
        return out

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


_PATH_FIELDS = ("path", "parent_path", "endpoint", "endpoint_path", "alias_of", "representative_instance", "iface_instance")
_PATH_LIST_FIELDS = ("refs",)   # lists of plain path strings (RawStmt.refs)


def compat_from_diagnostics(diags: Any, root_dir: str | None = None) -> dict[str, Any] | None:
    """The VHDL-93 case statements GHDL rejects ("choice subtype is not locally static"), from a frontend's diagnostics:
    ``{case_statements: ["rel/file.vhd:LINE", ...], suggestions: [...]}`` (what File > Open Project asks about), or None."""
    hints = [d for d in diags if d.code == "ghdl-rewrite-hint"]
    if not hints:
        return None
    root = Path(root_dir) if root_dir else None
    where = []
    for d in hints:
        loc = d.location
        if loc is None:
            where.append("?")
            continue
        f = Path(loc.file)
        try:
            rel = f.relative_to(root).as_posix() if root is not None else f.as_posix()
        except ValueError:
            rel = f.as_posix()
        where.append(f"{rel}:{loc.start_line}")
    return {"case_statements": where, "suggestions": [d.message for d in hints[:50]]}


def _reroot(obj: Any, old: str, new: str) -> Any:
    """Every hierarchical path in a frontend object (in place): ``old`` / ``old.x`` -> ``new`` / ``new.x``."""
    from pydantic import BaseModel

    if isinstance(obj, list):
        for x in obj:
            _reroot(x, old, new)
        return obj
    if not isinstance(obj, BaseModel):
        return obj
    for name in type(obj).model_fields:
        v = getattr(obj, name)
        if isinstance(v, str) and name in _PATH_FIELDS and (v == old or v.startswith(old + ".")):
            setattr(obj, name, new + v[len(old):])
        elif isinstance(v, list) and name in _PATH_LIST_FIELDS:
            setattr(obj, name, [new + x[len(old):] if isinstance(x, str) and (x == old or x.startswith(old + ".")) else x for x in v])
        elif isinstance(v, (list, BaseModel)):
            _reroot(v, old, new)
    return obj


def _sv_param(v: Any) -> str | None:
    """A VHDL generic value as a SystemVerilog parameter override (integers and booleans; others are not handed over)."""
    t = str(v).strip().lower()
    if t in ("true", "false"):
        return "1" if t == "true" else "0"
    try:
        return str(int(t, 0))
    except ValueError:
        return None


def _remap_export_paths(exports: list[FrontendExport], source_root: Path, ws_root: Path) -> None:
    """Rewrite file paths inside ``exports`` that resolved through symlinks/junctions back into
    ``source_root`` so they sit under ``ws_root`` (in place).

    No-op in O(num_files) when no exported file resolved to ``source_root``. Paths already under
    ``ws_root`` (e.g. when the workspace lives at ``<source_root>/.socrtl/validate/...``) and paths
    outside ``source_root`` are left untouched.
    """
    src_prefix = source_root.resolve().as_posix().rstrip("/") + "/"
    ws_prefix = ws_root.resolve().as_posix().rstrip("/") + "/"
    if src_prefix == ws_prefix:
        return
    has_alias = False
    for exp in exports:
        for rf in exp.files:
            p = rf.path
            if not p.startswith(ws_prefix) and p.startswith(src_prefix):
                has_alias = True
                break
        if has_alias:
            break
    if not has_alias:
        return

    src_len = len(src_prefix)

    def fix_loc(loc: Any) -> None:
        if loc is not None:
            p = loc.file
            if not p.startswith(ws_prefix) and p.startswith(src_prefix):
                loc.file = ws_prefix + p[src_len:]

    def fix_expr(expr: Any) -> None:
        if expr is None:
            return
        stack = [expr]
        while stack:
            e = stack.pop()
            if e.location is not None:
                fix_loc(e.location)
            if e.operands:
                stack.extend(e.operands)

    def fix_stmt(stmt: Any) -> None:
        if stmt is None:
            return
        stack = [stmt]
        while stack:
            s = stack.pop()
            if s.location is not None:
                fix_loc(s.location)
            if s.cond is not None:
                fix_expr(s.cond)
            if s.children:
                stack.extend(s.children)
            if s.then_ is not None:
                stack.append(s.then_)
            if s.else_ is not None:
                stack.append(s.else_)
            if s.default_ is not None:
                stack.append(s.default_)
            for it in s.items:
                for lb in it.labels:
                    fix_expr(lb)
                if it.body is not None:
                    stack.append(it.body)

    for exp in exports:
        for rf in exp.files:
            p = rf.path
            if not p.startswith(ws_prefix) and p.startswith(src_prefix):
                rf.path = ws_prefix + p[src_len:]
        for d in exp.diagnostics:
            fix_loc(d.location)
        for rd in exp.definitions:
            fix_loc(rd.location)
            for p_ in rd.ports:
                fix_loc(p_.location)
            for p_ in rd.parameters:
                fix_loc(p_.location)
            for s_ in rd.signals:
                fix_loc(s_.location)
            for pr in rd.processes:
                fix_loc(pr.location)
            for ref in rd.references:
                fix_loc(ref.location)
            sx = rd.syntax
            if sx is not None:
                fix_loc(sx.header)
                fix_loc(sx.name)
                fix_loc(sx.open_paren)
                fix_loc(sx.close_paren)
                fix_loc(sx.semi)
                fix_loc(sx.endmodule)
                fix_loc(sx.begin)
                fix_loc(sx.context_at)
                for pi in sx.port_items:
                    fix_loc(pi.item)
                    fix_loc(pi.declarator)
                    fix_loc(pi.comma_after)
                for dc in sx.declarations:
                    fix_loc(dc.statement)
                    for dl in dc.declarators:
                        fix_loc(dl.location)
        for ri in exp.instances:
            fix_loc(ri.location)
            isx = ri.syntax
            if isx is not None:
                fix_loc(isx.statement)
                fix_loc(isx.module_name)
                fix_loc(isx.name)
                fix_loc(isx.open_paren)
                fix_loc(isx.close_paren)
                fix_loc(isx.param_block)
                for pm in isx.param_items:
                    fix_loc(pm.item)
                    fix_loc(pm.open_paren)
                    fix_loc(pm.close_paren)
                for it in isx.items:
                    fix_loc(it.item)
                    fix_loc(it.open_paren)
                    fix_loc(it.close_paren)
            for rc in ri.connections:
                fix_loc(rc.location)
                fix_expr(rc.expr)
            for ep in ri.endpoints:
                fix_loc(ep.location)
            for ra in ri.assignments:
                fix_loc(ra.location)
                fix_expr(ra.target)
                fix_expr(ra.source)
            for pt in ri.process_trees:
                fix_loc(pt.location)
                for ev in pt.events:
                    fix_expr(ev.expr)
                    fix_expr(ev.iff)
                fix_stmt(pt.body)
