"""Validation pipeline.

    plan -> patch consistency -> temp workspace -> parse -> compile -> elaborate -> new snapshot
         -> verify the requested semantic change -> check unexpected changes -> diagnostics
         -> PASS / FAIL

Compilation success alone is NOT a pass: the requested change must be observable in the new
snapshot, and nothing else may have changed.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Literal

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel, Severity
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import ResolvedProject
from socrtl.services.transformation_service.models import Stage, TransformationPlan, ValidationResult
from socrtl.source.patch_engine import PatchError, apply_edits, apply_patch, sha256_bytes

from .diff import diff_snapshots
from .scoped import run_scoped_compile, select_validation_scope
from .verify import allowed_new_findings, unexpected_changes, verify, verify_build
from .workspace import create_workspace


def validate_plan(plan: TransformationPlan, base: DesignModel, project: ResolvedProject,
                  store: SnapshotStore | None = None, work_parent: Path | None = None,
                  keep_workspace: bool = False, accept_new_findings: bool = False,
                  progress=None, scope: Literal["auto", "full"] = "auto") -> ValidationResult:
    """``accept_new_findings``: the engineer explicitly accepts new error findings (e.g. a net left floating on purpose);
    they are reported in ``accepted_findings`` instead of failing the diagnostics stage. Every other stage still applies.
    ``scope``: ``"auto"`` (default) uses sound local-scope validation on large SystemVerilog designs when safe, falling
    back cleanly to full-chip validation whenever needed; ``"full"`` always validates the entire chip."""
    t_start = time.perf_counter()
    res = ValidationResult(passed=False)
    stages = res.stages
    say = progress or (lambda _m: None)   # one line per stage (the Change set panel shows it while this runs)

    def stage(name: str, ok: bool, detail: str = "") -> bool:
        stages.append(Stage(name=name, status="PASS" if ok else "FAIL", detail=detail))
        return ok

    def skip(*names: str) -> None:
        stages.extend(Stage(name=n, status="SKIPPED") for n in names)

    if plan.status != "PLANNED":
        stage("plan", False, f"plan is {plan.status}, only a PLANNED plan can be validated")
        return res

    # 1. patch consistency: edits, patch text and recorded hashes all agree --------------------
    root = project.root_dir.resolve()
    files = {f.rel_path: (Path(f.rel_path) if Path(f.rel_path).is_absolute() else root / f.rel_path)
             for f in base.files}
    def read(rel: str) -> bytes:
        return (files[rel] if rel in files else root / rel).read_bytes()  # project.yaml etc. are not compiled files

    try:
        new = apply_edits(plan.edits, read, plan.creates, lambda rel: (root / rel).exists())
        replay = apply_patch(plan.patch, read)
    except (PatchError, KeyError) as exc:
        stage("patch_consistency", False, str(exc))
        skip("workspace", "parse", "compile", "elaborate", "snapshot", "semantic", "unexpected_changes",
             "diagnostics")
        return res
    problems = []
    if replay != new:
        problems.append("the unified diff does not reproduce the edited files")
    if {r: sha256_bytes(b) for r, b in new.items()} != plan.result_hashes:
        problems.append("result hashes differ from the plan")
    if set(new) != set(plan.files_affected):
        problems.append("the set of changed files differs from files_affected")
    if not stage("patch_consistency", not problems, "; ".join(problems)):
        skip("workspace", "parse", "compile", "elaborate", "snapshot", "semantic", "unexpected_changes",
             "diagnostics")
        return res

    # 2. temporary workspace ---------------------------------------------------------------------
    added = tuple(f for e in plan.expectations if e["kind"] == "sources_changed" for f in e.get("added", []))
    say("preparing the temporary copy (unchanged files are hard-linked) ...")
    try:
        ws = create_workspace(project, base, new, work_parent, also_copy=added)
    except Exception as exc:  # noqa: BLE001 - e.g. the edited project.yaml names a missing file: a FAILED stage, not a crash
        stage("workspace", False, f"the temporary copy cannot be built: {exc}")
        skip("parse", "compile", "elaborate", "snapshot", "semantic", "unexpected_changes", "diagnostics")
        return res
    try:
        stage("workspace", True, f"{len(new)} file(s) modified in a temporary copy; original untouched")

        need_inst_syntax = any(e["kind"] == "connections_named" for e in plan.expectations)
        compare_base: DesignModel = base
        b: DesignModel | None = None
        scoped_detail: str | None = None

        # 3a. Sound local-scope fast validation (when scope="auto" and store is None) -------
        why: list[str] = []
        sel = (
            select_validation_scope(plan, base, project, why=why)
            if scope == "auto" and store is None
            else None
        )
        if sel is None:
            say(f"full-chip validation: {why[0] if why else 'scoped validation is off for this run'} ...")
        if sel is not None:
            sc = run_scoped_compile(
                sel, plan, base, ws.project, ws.root, ws.source_root,
                need_instance_syntax=need_inst_syntax, progress=say,
            )
            if sc.fallback_reason is not None:
                say(f"local-scope fallback ({sc.fallback_reason}); compiling full chip ...")
            elif sc.after_scoped is not None and sc.base_scoped is not None:
                compare_base = sc.base_scoped
                b = sc.after_scoped
                res.validation_scope = f"scoped:{sel.scope_instance.path}"
                scoped_detail = (
                    f"fast local scope {sel.scope_instance.path} "
                    f"({sc.elapsed_s:.2f}s; skipped {sel.skipped_instances} untouched instance(s) outside scope)"
                )
            elif sc.raw_model is not None:
                b = sc.raw_model
                res.validation_scope = f"scoped:{sel.scope_instance.path}"
                scoped_detail = (
                    f"fast local scope {sel.scope_instance.path} "
                    f"({sc.elapsed_s:.2f}s; skipped {sel.skipped_instances} untouched instance(s) outside scope)"
                )

        # 3b. Full-chip parse / compile / elaborate / snapshot ------------------------------
        # When no store is provided, compile purely in memory (persist=False, for_validation=True)
        # so we skip serializing into SQLite and skip process_trees/def_syntax/references/inst_syntax.
        if b is None:
            res.validation_scope = "full"
            say("compiling the edited copy ...")
            if store is not None:
                outcome = CompilationManager(store).compile_project(
                    ws.project, progress=say, source_root=ws.source_root)
            else:
                outcome = CompilationManager(None).compile_project(
                    ws.project, progress=say, persist=False, source_root=ws.source_root,
                    for_validation=True, need_instance_syntax=need_inst_syntax)
            b = outcome.model

        res.result_snapshot = b.snapshot_id
        by_stage = {"parse": [], "elaborate": []}
        for d in b.diagnostics:
            if d.severity in (Severity.ERROR, Severity.FATAL) and d.stage.value in by_stage:
                by_stage[d.stage.value].append(d)
        stage("parse", not by_stage["parse"], "; ".join(d.message for d in by_stage["parse"][:3]))
        compiled = b.compilation.status.value == "ok"
        stage("compile", compiled, f"{b.error_count} error(s)" if not compiled else (scoped_detail or ""))
        stage("elaborate", compiled and not by_stage["elaborate"],
              "; ".join(d.message for d in by_stage["elaborate"][:3]))
        stage("snapshot", True, f"new immutable snapshot {b.snapshot_id}")
        if not compiled:
            res.new_errors = [d.message for d in b.diagnostics
                              if d.severity in (Severity.ERROR, Severity.FATAL)][:10]
            skip("semantic", "unexpected_changes", "diagnostics")
            res.validation_seconds = round(time.perf_counter() - t_start, 4)
            return res

        # 4. requested semantic change actually happened -----------------------------------
        res.semantic_failures = verify(plan.expectations, compare_base, b) + verify_build(plan.expectations, project, ws.project)
        stage("semantic", not res.semantic_failures, "; ".join(res.semantic_failures[:3]))

        # 5. nothing else changed ---------------------------------------------------------
        say("comparing with the current design ...")
        diff = diff_snapshots(compare_base, b)
        res.unexpected_changes = unexpected_changes(plan.expectations, compare_base, b, diff, plan.files_affected)
        stage("unexpected_changes", not res.unexpected_changes, "; ".join(res.unexpected_changes[:3]))

        # 6. diagnostics / findings: new errors must be the expected consequence --------------
        allowed = allowed_new_findings(plan.expectations, b)
        free = any(e["kind"] in ("free_edit", "hierarchy_extracted", "hierarchy_flattened", "hierarchy_moved", "sources_changed", "workspace_changed", "instance_added", "top_changed") for e in plan.expectations)  # text edit: new findings are reported, not blocking
        bad = [] if free else [f"{v[0]} {v[1]}" for v in diff.findings_added.values()
                               if v[2] in ("error", "fatal") and (v[0], v[1]) not in allowed]
        if bad and accept_new_findings:
            res.accepted_findings = bad
            stage("diagnostics", True, "accepted new error finding(s): " + ", ".join(bad[:3]))
        else:
            res.new_errors = bad
            stage("diagnostics", not bad, "new error finding(s): " + ", ".join(bad[:3]) if bad else "")
        res.delta = {
            **diff.summary(),
            "hierarchy": {"instances_added": sorted(diff.instances_added)[:100],
                          "instances_removed": sorted(diff.instances_removed)[:100]},
            "connectivity": {"edges_added": len(diff.edges_added), "edges_removed": len(diff.edges_removed),
                             "connections_changed": sorted(diff.connections_changed)[:100]},
            "endpoint_changes": [
                {"endpoint": p, "before": dict(zip(("kind", "direction", "width"), v[0], strict=True)),
                 "after": dict(zip(("kind", "direction", "width"), v[1], strict=True))}
                for p, v in sorted(diff.endpoints_changed.items())[:100]],
            "findings_added": sorted(f"{v[0]} {v[1]} ({v[2]})" for v in diff.findings_added.values()),
            "findings_resolved": sorted(f"{v[0]} {v[1]} ({v[2]})" for v in diff.findings_removed.values()),
            "findings_before": len(compare_base.check_findings), "findings_after": len(b.check_findings),
            "warnings_before": compare_base.warning_count, "warnings_after": b.warning_count,
        }
        res.passed = all(s.status == "PASS" for s in stages)
        res.validation_seconds = round(time.perf_counter() - t_start, 4)
        return res
    finally:
        if not keep_workspace:
            ws.cleanup()
