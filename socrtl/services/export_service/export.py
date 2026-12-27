"""ExportPlanner, Materializer and Validator.

    ExportRequest -> ExportPlan (reviewable, nothing written)
                  -> materialize into  <out>/../.out.tmp.<id>   (COPY / SYMLINK / HYBRID)
                  -> validate (files, hashes, generated build description compiles, effective top elaborates,
                               the selected hierarchy is preserved, no unresolved dependency)
                  -> atomic rename to <out>        (a failed export is kept as <out>.failed with its validation.json)

Nothing in the original project is ever modified. A `standalone` claim is made only after validation passed.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

import socrtl
from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel
from socrtl.services.build_service import BuildGraph, BuildSource
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.project_service import ProjectError, load_project

from .closure import resolve_closure
from .filelist import SERIALIZERS, plan_filelist, render_path
from .models import (
    ClosureMode,
    CompilationClosure,
    CompilationUnit,
    DesignSelection,
    ExportAction,
    ExportItem,
    ExportItemKind,
    ExportMode,
    ExportPlan,
    ExportProvenance,
    ExportRequest,
    ExportValidation,
    FilelistPlan,
    FilelistRequest,
    Materialization,
    PathStyle,
    TopStrategy,
)
from .selection import select_design


class ExportError(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fsha(p: Path) -> str:
    return _sha(p.read_bytes())


def out_rel(src: BuildSource, root: Path, preserve: bool, taken: dict[str, str]) -> str:
    """Where a source lands in the output tree."""
    res = Path(src.path.resolved)
    if preserve:
        try:
            return res.relative_to(root.resolve()).as_posix()
        except ValueError:
            safe = res.as_posix().replace(":", "").strip("/").replace("/", "__")
            return f"external/{safe}"
    name = res.name
    base = f"rtl/{name}" if src.role == "source" else f"include/{name}"
    k = base
    n = 1
    while k in taken and taken[k] != src.path.resolved:
        n += 1
        k = f"{Path(base).parent.as_posix()}/{Path(name).stem}_{n}{Path(name).suffix}"
    taken[k] = src.path.resolved
    return k


@dataclass
class Planned:
    plan: ExportPlan
    closure: CompilationClosure | None
    filelist: FilelistPlan | None
    contents: dict[str, str]  # generated text files: output_path -> text
    baseline_notes: list[str]


def plan_export(model: DesignModel, graph: BuildGraph, request: ExportRequest, selection: DesignSelection | None = None,
                baseline: DesignModel | None = None, *, path_style: PathStyle | str | None = None,
                new_variables: dict[str, str] | None = None, apply_variables: bool = False,
                db_path: Path | None = None) -> Planned:
    root = Path(graph.root_dir)
    src_by_id = {s.source_id: s for s in graph.sources}
    req = request.model_copy()
    pstyle = PathStyle(str(path_style)) if path_style is not None else PathStyle(str(getattr(req, "path_style", PathStyle.RELATIVE)))
    var_map: dict[str, str] = {}
    if pstyle == PathStyle.VARIABLE:
        manifest_p = Path(model.project.manifest_path) if getattr(model.project, "manifest_path", None) else (root / "project.yaml")
        if manifest_p.is_file():
            from .pathvars import path_variables
            var_map, _ = path_variables(manifest_p, PathStyle.VARIABLE, new_variables, apply=apply_variables)
        elif new_variables:
            for k, v in new_variables.items():
                vp = Path(v)
                var_map[k] = (vp if vp.is_absolute() else (root / vp)).resolve().as_posix()
    warnings: list[str] = []
    blockers: list[str] = []
    items: list[ExportItem] = []
    contents: dict[str, str] = {}
    mode = req.mode
    taken: dict[str, str] = {}
    closure: CompilationClosure | None = None
    fplan: FilelistPlan | None = None
    notes: list[str] = []
    link = req.materialization == Materialization.LINK
    if link and baseline is None:
        blockers.append("LINK needs a baseline (it copies only what differs from it): choose the design version to compare with")

    def prov(src: BuildSource | None, sel: DesignSelection | None, plan_id: str | None = None) -> ExportProvenance:
        return ExportProvenance(
            original_snapshot_id=model.snapshot_id, original_source_id=src.source_id if src else None,
            original_path=src.path.resolved if src else None, original_hash=src.content_hash if src else None,
            source_template_id=(sel.source_template_ids[0] if sel and sel.source_template_ids else None),
            semantic_object_ids=list(sel.object_ids) if sel else [], transformation_plan_id=plan_id)

    changed_status: dict[str, str] = {}
    base_files = {f.rel_path: f.sha256 for f in baseline.files} if baseline is not None else {}
    all_sources: list[BuildSource] = list(graph.sources)

    def add_source(src: BuildSource, reason: str, sel: DesignSelection | None) -> None:
        rel = out_rel(src, root, req.preserve_directory_structure, taken)
        kind = ExportItemKind.HEADER if src.role == "header" else ExportItemKind.RTL
        if kind == ExportItemKind.HEADER and not req.include_headers:
            return
        if src.ownership.value == "VENDOR" and not req.include_vendor_sources:
            warnings.append(f"vendor source {src.path.logical} is NOT copied (include_vendor_sources is off): the result is not self-contained")
            return
        if not Path(src.path.resolved).is_file():
            blockers.append(f"{src.path.logical} does not exist on disk")
            return
        _k = Path(src.path.resolved).relative_to(root.resolve()).as_posix() if _inside(Path(src.path.resolved), root) else src.path.resolved
        changed = baseline is not None and base_files.get(_k) != src.content_hash
        tag = None if baseline is None else ("A" if _k not in base_files else ("M" if changed else "O"))   # O original / M modified / A new
        action = ExportAction.COPY
        if req.materialization == Materialization.SYMLINK:
            action = ExportAction.SYMLINK
        elif req.materialization == Materialization.HYBRID:
            action = ExportAction.COPY if (changed or baseline is None and False) else ExportAction.SYMLINK
        elif link:
            action = ExportAction.COPY if changed else ExportAction.SKIP     # unchanged: written nowhere, listed by its original path
        items.append(ExportItem(export_item_id=f"item:{rel}", kind=kind, source_path=src.path.resolved, output_path=rel,
                                action=action, source_hash=src.content_hash, expected_output_hash=src.content_hash,
                                source_id=src.source_id, reason=reason, ownership=src.ownership.value, status=tag,
                                provenance=prov(src, sel) if req.include_provenance else None))

    effective_top: str | None = None
    if mode == ExportMode.CHANGED:
        if baseline is None:
            raise ExportError("CHANGED export needs a baseline snapshot to compare with")
        gen_build = req.generate_filelist
        for s in sorted(all_sources, key=lambda x: (x.role, x.order_index)):
            rel_key = Path(s.path.resolved).relative_to(root.resolve()).as_posix() if _inside(Path(s.path.resolved), root) else s.path.resolved
            old = base_files.get(rel_key)
            if old is None:
                changed_status[rel_key] = "A"
            elif old != s.content_hash:
                changed_status[rel_key] = "M"
            else:
                continue
            rel = out_rel(s, root, True, taken)
            items.append(ExportItem(export_item_id=f"item:{rel}", kind=ExportItemKind.HEADER if s.role == "header" else ExportItemKind.RTL,
                                    source_path=s.path.resolved, output_path=rel,
                                    action=ExportAction.SYMLINK if req.materialization == Materialization.SYMLINK else ExportAction.COPY,
                                    source_hash=s.content_hash, expected_output_hash=s.content_hash, source_id=s.source_id,
                                    reason=f"{changed_status[rel_key]}: differs from baseline {baseline.snapshot_id}",
                                    ownership=s.ownership.value, status=changed_status[rel_key],
                                    provenance=prov(s, None) if req.include_provenance else None))
        for m in graph.manifests:
            mp = Path(m.path.resolved)
            if not _inside(mp, root):
                continue
            rel = mp.relative_to(root.resolve()).as_posix()
            if gen_build and rel in ("project.yaml", "filelists/export.f"):
                notes.append(f"{rel}: not copied, the export writes its own build description")
                continue
            old_text = None
            if req.baseline_directory and (Path(req.baseline_directory) / rel).is_file():
                old_text = (Path(req.baseline_directory) / rel).read_bytes()
            if old_text is None:
                notes.append(f"manifest {rel}: no baseline tree given, cannot tell whether it changed")
            elif _sha(old_text) != m.content_hash:
                changed_status[rel] = "M"
                items.append(ExportItem(export_item_id=f"item:{rel}", kind=ExportItemKind.FILELIST if rel.endswith(".f") else ExportItemKind.MANIFEST,
                                        source_path=m.path.resolved, output_path=rel, action=ExportAction.COPY, source_hash=m.content_hash,
                                        expected_output_hash=m.content_hash, reason="M: build description differs from the baseline",
                                        ownership=m.ownership.value, status="M"))
        if not items:
            warnings.append("nothing changed against the baseline")
        warnings.append(f"a CHANGED export depends on baseline {baseline.snapshot_id} and is NOT standalone")
        if gen_build:   # project.yaml + filelists/export.f over the WHOLE design: changed files at their new path, the rest at the original
            sel_all = select_design(model)
            flreq = FilelistRequest(snapshot_id=model.snapshot_id, selection_id=sel_all.selection_id, closure_mode=ClosureMode.COMPILATION,
                                    top_strategy=TopStrategy.EXISTING_COMMON_PARENT, include_headers=req.include_headers, path_style=PathStyle.RELATIVE)
            fplan, closure = plan_filelist(model, graph, sel_all, flreq)
            blockers += fplan.blockers
            warnings += fplan.warnings
            fplan = fplan.model_copy(update={
                "compilation_units": [CompilationUnit(unit_id=f"cu:{s.source_id}", order=i, source_id=s.source_id, language=s.language,
                                                      library=s.library, inclusion_reason=_reason("SELECTED"), path=s.path.logical)
                                      for i, s in enumerate(sorted((x for x in all_sources if x.role == "source"), key=lambda x: x.order_index))],
                "include_dirs": [p.logical for p in graph.include_dirs], "defines": dict(graph.defines), "effective_top": graph.top})
            effective_top = graph.top
            emit_build_files(model, graph, fplan, items, contents, req, src_by_id, root, taken, keep_original=True,
                             path_style=pstyle, variables=var_map)
            warnings.append("files that did not change are listed with their ORIGINAL path: the result needs the original tree")
        if req.include_patch:
            if req.baseline_directory:
                patch = _patch(items, Path(req.baseline_directory), root)
                contents["changes.patch"] = patch
                items.append(ExportItem(export_item_id="item:changes.patch", kind=ExportItemKind.PATCH, output_path="changes.patch",
                                        action=ExportAction.GENERATE, expected_output_hash=_sha(patch.encode()), reason="unified diff against the baseline tree"))
            else:
                patch, missing_before = _patch_from_history(items, base_files, root, db_path)
                if patch is not None:
                    contents["changes.patch"] = patch
                    items.append(ExportItem(export_item_id="item:changes.patch", kind=ExportItemKind.PATCH, output_path="changes.patch",
                                            action=ExportAction.GENERATE, expected_output_hash=_sha(patch.encode()),
                                            reason="unified diff against baseline snapshot (from kept sources / git history)"))
                    if missing_before:
                        warnings.append(f"changes.patch omitted {len(missing_before)} file(s) with no earlier copy: {', '.join(missing_before[:5])}")
                else:
                    warnings.append("no baseline_directory (and no earlier copies in git / kept sources): changes.patch is not generated")
        selection = selection or None
    else:
        sel = selection if (selection is not None and mode != ExportMode.FULL) else select_design(model)
        cmode = req.closure_mode or (ClosureMode.STANDALONE if mode == ExportMode.STANDALONE else ClosureMode.COMPILATION)
        if mode == ExportMode.FULL:
            cmode = ClosureMode.COMPILATION
        flreq = FilelistRequest(
            snapshot_id=model.snapshot_id, selection_id=sel.selection_id, closure_mode=cmode,
            top_strategy=req.wrapper_strategy if mode == ExportMode.STANDALONE else TopStrategy.EXISTING_COMMON_PARENT,
            include_headers=req.include_headers, path_style=PathStyle.RELATIVE, wrapper_name=req.wrapper_name,
            boundary_actions=req.boundary_actions, boundary_reviewed=req.boundary_reviewed,
            include_verification_binds=req.include_verification)
        fplan, closure = plan_filelist(model, graph, sel, flreq)
        selection = sel
        blockers += fplan.blockers
        warnings += fplan.warnings
        effective_top = fplan.effective_top
        if mode == ExportMode.FULL:
            for s in sorted((x for x in all_sources if x.role == "source"), key=lambda x: x.order_index):
                add_source(s, "part of the complete design", sel)
            for h in (x for x in all_sources if x.role == "header"):
                add_source(h, "included header", sel)
            # the plan for the generated build description lists EVERY source of the design, in the project's order
            fplan = fplan.model_copy(update={
                "compilation_units": [CompilationUnit(unit_id=f"cu:{s.source_id}", order=i, source_id=s.source_id, language=s.language,
                                                      library=s.library, inclusion_reason=_reason("SELECTED"), path=s.path.logical)
                                      for i, s in enumerate(sorted((x for x in all_sources if x.role == "source"), key=lambda x: x.order_index))],
                "include_dirs": [p.logical for p in graph.include_dirs], "defines": dict(graph.defines),
                "effective_top": graph.top})
            effective_top = graph.top
        else:
            by_unit = {c.source_id: c for c in closure.sources}
            for u in fplan.compilation_units:
                if u.generated:
                    continue
                add_source(src_by_id[u.source_id], f"{by_unit[u.source_id].reason.value}: {' -> '.join(by_unit[u.source_id].chain[-3:])}", sel)
            for h in closure.headers:
                add_source(src_by_id[h.source_id], f"{h.reason.value}: {h.chain[-2]}", sel)
        if fplan.generated_wrapper is not None:
            g = fplan.generated_wrapper
            contents[g.rel_path] = g.content
            items.append(ExportItem(export_item_id=f"item:{g.rel_path}", kind=ExportItemKind.GENERATED_WRAPPER, output_path=g.rel_path,
                                    action=ExportAction.GENERATE, expected_output_hash=g.content_hash,
                                    reason="generated wrapper around the selected instances (boundary derived from the connectivity cut)",
                                    provenance=prov(None, sel, None) if req.include_provenance else None))
        # the generated build description: project.yaml (explicit sources) + a .f
        if req.generate_filelist or mode in (ExportMode.STANDALONE, ExportMode.FULL, ExportMode.SELECTION):
            emit_build_files(model, graph, fplan, items, contents, req, src_by_id, root, taken, keep_original=link,
                             path_style=pstyle, variables=var_map)
        if mode == ExportMode.SELECTION and closure.unresolved:
            warnings.append(f"{len(closure.unresolved)} dependenc(y/ies) are unresolved")
        if mode in (ExportMode.STANDALONE,) and closure is not None and closure.unresolved:
            blockers.append("unresolved dependencies remain: the export cannot be STANDALONE")

    # ---- provenance, manifest, lockfile are generated last (they describe the items above)
    plan = ExportPlan(export_id="", request=req, base_snapshot_id=model.snapshot_id, selection=selection,
                      closure_id=closure.closure_id if closure else None, items=items,
                      generated_sources=[fplan.generated_wrapper] if fplan and fplan.generated_wrapper else [],
                      generated_filelists=[i.output_path for i in items if i.kind == ExportItemKind.FILELIST],
                      boundary=fplan.boundary if fplan else [], effective_top=effective_top, warnings=warnings, blockers=blockers)
    if req.materialization == Materialization.LINK:
        plan.warnings.append("LINK output needs the original tree: unchanged files are not copied, the filelist points to their original path")
    elif req.materialization != Materialization.COPY:
        plan.warnings.append(f"{req.materialization.value} output is not portable: files that stay symlinks point into the original tree")
    out = Path(req.output_directory) if req.output_directory else None
    if out is not None and out.exists() and any(out.iterdir()) and req.overwrite_policy == "FAIL":
        plan.blockers.append(f"{out} already exists and is not empty (overwrite_policy FAIL)")
    plan.reproducibility_hash = _sha(json.dumps({
        "mode": mode.value, "top": effective_top, "mat": req.materialization.value,
        "items": [(i.output_path, i.action.value, i.source_hash, i.expected_output_hash) for i in sorted(items, key=lambda i: i.output_path)],
        "config": graph.configuration_hash}, sort_keys=True).encode())
    plan.export_id = "exp-" + plan.reproducibility_hash[:12]
    # manifest + lock are part of the plan (their content is finalised after validation)
    if req.generate_manifest:
        plan.items.append(ExportItem(export_item_id="item:export.yaml", kind=ExportItemKind.MANIFEST, output_path="export.yaml",
                                     action=ExportAction.GENERATE, reason="human-readable description of this export"))
    if req.generate_lockfile:
        plan.items.append(ExportItem(export_item_id="item:export.lock.json", kind=ExportItemKind.LOCKFILE, output_path="export.lock.json",
                                     action=ExportAction.GENERATE, reason="machine-readable record: every file, hash and origin"))
    plan.estimated_file_count = len(plan.items)
    plan.estimated_copy_bytes = sum(Path(i.source_path).stat().st_size for i in plan.items
                                    if i.action == ExportAction.COPY and i.source_path and Path(i.source_path).is_file())
    plan.estimated_symlink_count = sum(1 for i in plan.items if i.action == ExportAction.SYMLINK)
    plan.status = "BLOCKED" if plan.blockers else "READY_WITH_WARNINGS" if plan.warnings else "READY"
    return Planned(plan, closure, fplan, contents, notes)


def _reason(name: str):
    from .models import InclusionReason
    return InclusionReason(name)


def _inside(p: Path, root: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _patch(items: list[ExportItem], base_dir: Path, root: Path) -> str:
    out = []
    for it in sorted(items, key=lambda i: i.output_path):
        if it.status not in ("M", "A") or not it.source_path:
            continue
        new = Path(it.source_path).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        old_p = base_dir / it.output_path
        old = old_p.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if old_p.is_file() else []
        out.append("".join(difflib.unified_diff(old, new, "/dev/null" if not old and it.status == "A" else f"a/{it.output_path}",
                                                f"b/{it.output_path}")))
    return "".join(out)


def _patch_from_history(items: list[ExportItem], base_files: dict[str, str], root: Path,
                        db_path: Path | None = None) -> tuple[str | None, list[str]]:
    """Build a unified diff for M/A items without baseline_directory, using kept sources or git history."""
    from socrtl.services import review_service as RV

    out: list[str] = []
    missing: list[str] = []
    any_found = False
    for it in sorted(items, key=lambda i: i.output_path):
        if it.status not in ("M", "A") or not it.source_path:
            continue
        new = Path(it.source_path).read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        if it.status == "A":
            any_found = True
            out.append("".join(difflib.unified_diff([], new, "/dev/null", f"b/{it.output_path}")))
            continue
        src_p = Path(it.source_path)
        rel_key = src_p.resolve().relative_to(root.resolve()).as_posix() if _inside(src_p, root) else it.source_path
        old_sha = base_files.get(rel_key)
        old_bytes = None
        if old_sha:
            if db_path is not None:
                old_bytes = RV.kept(db_path, old_sha)
            if old_bytes is None:
                old_bytes = RV._git_find(src_p, old_sha)
        if old_bytes is None:
            missing.append(it.output_path)
            continue
        any_found = True
        old = old_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
        out.append("".join(difflib.unified_diff(old, new, f"a/{it.output_path}", f"b/{it.output_path}")))
    return ("".join(out) if any_found else None), missing


def emit_build_files(model: DesignModel, graph: BuildGraph, fplan: FilelistPlan, items: list[ExportItem],
                     contents: dict[str, str], req: ExportRequest, src_by_id: dict[str, BuildSource], root: Path,
                     taken: dict[str, str], keep_original: bool = False, *,
                     path_style: PathStyle | str = PathStyle.RELATIVE,
                     variables: dict[str, str] | None = None) -> None:
    """filelists/export.f and project.yaml for the export tree.
    ``path_style`` controls how ``filelists/export.f`` formats paths (RELATIVE, ABSOLUTE, or VARIABLE using
    ``variables``); ``project.yaml`` stays relative to the export folder so validation always compiles standalone."""
    pstyle = PathStyle(str(path_style))
    var_paths = {k: Path(v) for k, v in (variables or {}).items()}
    out_root = Path(req.output_directory).resolve() if req.output_directory else None
    placed = {i.source_id: i.output_path for i in items if i.source_id and i.action != ExportAction.SKIP}
    res_to_out = {Path(i.source_path).resolve().as_posix(): i.output_path for i in items if i.source_path and i.action != ExportAction.SKIP}
    orig_inc = {p.logical: Path(p.resolved).resolve().as_posix() for p in graph.include_dirs}

    def _apply_style(path_str: str, is_abs: bool, abs_candidate: Path | None) -> str:
        if pstyle == PathStyle.RELATIVE:
            return path_str
        if pstyle == PathStyle.VARIABLE and var_paths and abs_candidate is not None:
            from socrtl.services.project_service.models import norm_path
            from socrtl.services.project_service.pathmap import variable_forms
            forms = variable_forms(norm_path(abs_candidate), var_paths)
            if forms:
                return forms[0].text
        if pstyle == PathStyle.ABSOLUTE and abs_candidate is not None:
            return abs_candidate.as_posix()
        return path_str

    def unit_path(base: str, styled: bool = False):
        def f(u: CompilationUnit) -> str:
            if keep_original and not u.generated and u.source_id not in placed and u.source_id in src_by_id:
                orig = Path(src_by_id[u.source_id].path.resolved)
                return _apply_style(orig.as_posix(), True, orig) if styled else orig.as_posix()
            outp = u.path if u.generated else placed.get(u.source_id) or u.path
            rel_s = Path(os.path.relpath(outp, base)).as_posix() if base else outp
            if not styled or pstyle == PathStyle.RELATIVE:
                return rel_s
            cand = (out_root / outp) if out_root is not None else (Path(src_by_id[u.source_id].path.resolved) if u.source_id in src_by_id else None)
            if pstyle == PathStyle.VARIABLE and not u.generated and u.source_id in src_by_id:
                # Try output location first, then original source location (e.g. when variable points to project/IP root)
                for c in (cand, Path(src_by_id[u.source_id].path.resolved)):
                    s = _apply_style(rel_s, False, c)
                    if s != rel_s:
                        return s
                return rel_s
            return _apply_style(rel_s, False, cand)
        return f

    def inc_path(base: str, styled: bool = False):
        logical_to_res = orig_inc

        def f(d: str) -> str:
            if d.startswith("@orig:"):      # the original directory, kept after the output one for the files that were not copied
                res_s = logical_to_res.get(d[6:], d[6:])
                return _apply_style(res_s, True, Path(res_s)) if styled else res_s
            res = logical_to_res.get(d, d)
            for rp, outp in res_to_out.items():
                if rp.startswith(res.rstrip("/") + "/"):  # the directory is where some copied header lives
                    sub = rp[len(res.rstrip("/")) + 1:]
                    outd = outp[: -len(sub) - 1] if outp.endswith(sub) else str(Path(outp).parent)
                    rel_s = Path(os.path.relpath(outd, base)).as_posix() if base else outd
                    if not styled or pstyle == PathStyle.RELATIVE:
                        return rel_s
                    cand = (out_root / outd) if out_root is not None else Path(res)
                    return _apply_style(rel_s, False, cand)
            if styled and pstyle != PathStyle.RELATIVE:
                return _apply_style(res if keep_original else d, keep_original, Path(res))
            return res if keep_original else d
        return f

    if keep_original:   # a directory where a header was copied also stays on the path in its original place (the unchanged headers)
        f0 = inc_path("")
        dirs: list[str] = []
        for d in fplan.include_dirs:
            dirs.append(d)
            if f0(d) != orig_inc.get(d, d):
                dirs.append("@orig:" + d)
        fplan = fplan.model_copy(update={"include_dirs": dirs})

    ser_f = SERIALIZERS["F_FILELIST"]
    flist = ser_f(fplan, unit_path("filelists", styled=True), inc_path("filelists", styled=True))
    contents["filelists/export.f"] = flist
    items.append(ExportItem(export_item_id="item:filelists/export.f", kind=ExportItemKind.FILELIST, output_path="filelists/export.f",
                            action=ExportAction.GENERATE, expected_output_hash=_sha(flist.encode()),
                            reason=f"compilation filelist of the export (path style: {pstyle.value})"))
    yml = SERIALIZERS["YAML"](fplan, unit_path(""), inc_path(""), project_name=f"{graph.project_name}_export")
    contents["project.yaml"] = yml
    items.append(ExportItem(export_item_id="item:project.yaml", kind=ExportItemKind.MANIFEST, output_path="project.yaml",
                            action=ExportAction.GENERATE, expected_output_hash=_sha(yml.encode()),
                            reason="project manifest of the export: `socbuilder compile project.yaml` rebuilds it"))


# --------------------------------------------------------------------------------- materialization
def materialize(planned: Planned, model: DesignModel, graph: BuildGraph, tmp: Path) -> None:
    plan = planned.plan
    tmp.mkdir(parents=True)
    for it in plan.items:
        if it.action == ExportAction.SKIP:     # LINK: not written, the filelist points to the original
            continue
        dest = tmp / it.output_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if it.action == ExportAction.COPY:
            shutil.copy2(it.source_path, dest)  # type: ignore[arg-type]
        elif it.action == ExportAction.SYMLINK:
            try:
                os.symlink(Path(it.source_path).resolve(), dest)  # type: ignore[arg-type]
            except (OSError, NotImplementedError) as exc:
                raise ExportError(f"cannot create a symlink for {it.output_path}: {exc}") from exc
        elif it.action == ExportAction.GENERATE and it.output_path in planned.contents:
            dest.write_bytes(planned.contents[it.output_path].encode("utf-8"))
    # manifest + lockfile describe the final state
    if plan.request.generate_lockfile:
        (tmp / "export.lock.json").write_bytes(json.dumps(lockfile(plan, model, graph), indent=2, sort_keys=True).encode())
    if plan.request.generate_manifest:
        (tmp / "export.yaml").write_bytes(yaml.safe_dump(manifest(plan, model, graph, None), sort_keys=False).encode())


def lockfile(plan: ExportPlan, model: DesignModel, graph: BuildGraph) -> dict:
    return {
        "format_version": 1, "source_project": graph.project_name, "source_snapshot": model.snapshot_id,
        "tool_version": socrtl.__version__, "frontends": dict(model.compilation.frontends),
        "configuration_hash": graph.configuration_hash, "mode": plan.request.mode.value,
        "selection": plan.selection.object_paths if plan.selection else [],
        "closure_mode": plan.request.closure_mode.value if plan.request.closure_mode else None,
        "effective_top": plan.effective_top, "defines": dict(graph.defines),
        "include_dirs": [p.logical for p in graph.include_dirs],
        "libraries": {k: len(v) for k, v in graph.libraries.items()},
        "materialization": plan.request.materialization.value,
        "files": [{"output_path": i.output_path, "kind": i.kind.value, "action": i.action.value,
                   "origin": i.provenance.original_path if i.provenance else i.source_path, "source_hash": i.source_hash,
                   "output_hash": i.expected_output_hash}
                  for i in sorted(plan.items, key=lambda i: i.output_path) if i.output_path not in ("export.yaml", "export.lock.json")],
        "generated_sources": [{"module": g.module, "path": g.rel_path, "hash": g.content_hash} for g in plan.generated_sources],
        "baseline_snapshot": plan.request.baseline_snapshot_id,
        "depends_on_baseline": plan.request.mode == ExportMode.CHANGED,
        "reproducibility_hash": plan.reproducibility_hash,
    }


def manifest(plan: ExportPlan, model: DesignModel, graph: BuildGraph, validation: ExportValidation | None) -> dict:
    r = plan.request
    kinds: dict[str, int] = {}
    for i in plan.items:
        kinds[i.kind.value] = kinds.get(i.kind.value, 0) + 1
    return {
        "schema_version": "1.0",
        "export": {"id": plan.export_id, "mode": r.mode.value, "materialization": r.materialization.value,
                   "status": plan.status, "standalone": plan.standalone,
                   "depends_on_baseline": r.mode == ExportMode.CHANGED},
        "source": {"project": graph.project_name, "snapshot": model.snapshot_id, "configuration_hash": graph.configuration_hash},
        "selection": {"roots": plan.selection.object_paths if plan.selection else [], "kind": plan.selection.selection_kind.value if plan.selection else None},
        "top": plan.effective_top, "files": kinds,
        "filelist": plan.generated_filelists[0] if plan.generated_filelists else None,
        "boundary": [{"net": b.net, "direction": b.direction, "action": b.action.value} for b in plan.boundary],
        "warnings": plan.warnings,
        "validation": None if validation is None else {
            "passed": validation.passed, "compile": validation.compile_status, "elaborate": validation.elaborate_status,
            "selected_hierarchy_preserved": validation.selected_hierarchy_preserved,
            "unresolved_dependencies": validation.unresolved_dependencies},
    }


# ------------------------------------------------------------------------------------- validation
def _subtree(model: DesignModel, root_path: str, skip_defs: frozenset[str] = frozenset()) -> dict[str, str]:
    """Relative instance path -> definition below a root. `skip_defs`: bound checkers that were deliberately left out."""
    out = {}
    for i in model.instances:
        if (i.path == root_path or i.path.startswith(root_path + ".")) and i.definition_name not in skip_defs:
            out[i.path[len(root_path):]] = i.definition_name
    return out


def validate_export(planned: Planned, model: DesignModel, tmp: Path, graph: BuildGraph) -> ExportValidation:
    plan = planned.plan
    v = ExportValidation(export_id=plan.export_id, configuration_hash=graph.configuration_hash)
    missing, bad = [], []
    for it in plan.items:
        if it.action == ExportAction.SKIP:
            continue
        p = tmp / it.output_path
        if not (p.exists() or p.is_symlink()):
            missing.append(it.output_path)
            continue
        if it.expected_output_hash and it.output_path not in ("export.yaml", "export.lock.json"):
            try:
                if _fsha(p) != it.expected_output_hash:
                    bad.append(it.output_path)
            except OSError:
                bad.append(it.output_path)
    v.all_files_present = not missing
    v.hashes_match = not bad
    if missing:
        v.diagnostics.append(f"missing: {', '.join(missing[:5])}")
    if bad:
        v.diagnostics.append(f"hash mismatch: {', '.join(bad[:5])}")
    v.unresolved_dependencies = 0
    if plan.request.mode == ExportMode.CHANGED and not (tmp / "project.yaml").is_file():
        v.compile_status = v.elaborate_status = "NOT_APPLICABLE"
        v.passed = v.all_files_present and v.hashes_match
        v.detail["note"] = "a CHANGED export is validated for files and hashes only: it needs its baseline to compile"
        return v
    if planned.closure is not None:
        v.unresolved_dependencies = len(planned.closure.unresolved)
    proj_path = tmp / "project.yaml"
    try:
        project = load_project(proj_path)
        v.filelist_valid = True
    except ProjectError as exc:
        v.filelist_valid = False
        v.diagnostics.append(f"the generated project.yaml does not load: {exc}")
        return v
    with SnapshotStore(":memory:") as st:
        m2 = CompilationManager(st).compile_project(project).model
    errors = [d.message for d in m2.diagnostics if d.severity.value in ("error", "fatal")]
    v.compile_status = "OK" if m2.compilation.status.value == "ok" else "FAILED"
    v.elaborate_status = "OK" if m2.compilation.status.value == "ok" and not errors else "FAILED"
    v.diagnostics += errors[:10]
    if m2.compilation.status.value != "ok":
        return v
    top = plan.effective_top
    if plan.request.mode in (ExportMode.FULL, ExportMode.CHANGED):
        orig = {i.path: i.definition_name for i in model.instances}
        new = {i.path: i.definition_name for i in m2.instances}
        v.selected_hierarchy_preserved = orig == new
    else:
        ok = True
        skip = frozenset() if plan.request.include_verification else frozenset(
            d.evidence.rsplit("checker ", 1)[1] for d in graph.dependencies if d.kind.value == "BINDS" and "checker " in d.evidence)
        roots = plan.selection.object_paths if plan.selection else []
        insts = {i.path: i for i in model.instances}
        wrapped = plan.generated_sources != []
        if not roots:
            ok = False
        for rp in roots:
            if wrapped:
                new_root = f"{top}.{insts[rp].name}"
            elif len(roots) >= 1:
                new_root = top or ""
            if _subtree(model, rp, skip) != _subtree(m2, new_root, skip):
                ok = False
                v.diagnostics.append(f"the hierarchy below {rp} differs in the exported design")
        v.selected_hierarchy_preserved = ok
    v.passed = (v.all_files_present and v.hashes_match and bool(v.filelist_valid) and v.compile_status == "OK"
                and v.elaborate_status == "OK" and bool(v.selected_hierarchy_preserved) and v.unresolved_dependencies == 0)
    return v


# ------------------------------------------------------------------------------------------ runner
def run_export(model: DesignModel, graph: BuildGraph, request: ExportRequest, selection: DesignSelection | None = None,
               baseline: DesignModel | None = None, *, path_style: PathStyle | str | None = None,
               new_variables: dict[str, str] | None = None, apply_variables: bool = False,
               db_path: Path | None = None) -> tuple[ExportPlan, ExportValidation | None]:
    planned = plan_export(model, graph, request, selection, baseline, path_style=path_style,
                          new_variables=new_variables, apply_variables=apply_variables, db_path=db_path)
    plan = planned.plan
    if plan.status == "BLOCKED":
        return plan, None
    if not request.output_directory:
        raise ExportError("output_directory is required")
    out = Path(request.output_directory).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / f".out.tmp.{plan.export_id}"
    if tmp.exists():
        shutil.rmtree(tmp)
    plan.status = "MATERIALIZING"
    try:
        materialize(planned, model, graph, tmp)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        plan.status = "FAILED"
        raise
    plan.status = "VALIDATING"
    v = validate_export(planned, model, tmp, graph)
    if v.passed and request.mode in (ExportMode.STANDALONE, ExportMode.FULL, ExportMode.SELECTION) and request.materialization != Materialization.LINK:
        plan.standalone = True
    if request.generate_manifest:
        (tmp / "export.yaml").write_bytes(yaml.safe_dump(manifest(plan, model, graph, v), sort_keys=False).encode())
    (tmp / "validation.json").write_bytes(v.model_dump_json(indent=2).encode())
    if v.passed:
        plan.status = "COMPLETE"
        (tmp / "export.yaml").write_bytes(yaml.safe_dump(manifest(plan, model, graph, v), sort_keys=False).encode()) if request.generate_manifest else None
        if out.exists():
            if request.overwrite_policy == "REPLACE":
                shutil.rmtree(out)
            elif any(out.iterdir()):
                shutil.rmtree(tmp, ignore_errors=True)
                raise ExportError(f"{out} appeared while exporting and is not empty")
            else:
                out.rmdir()
        os.replace(tmp, out)  # atomic on one filesystem: the output is either absent or complete
    else:
        plan.status = "FAILED"
        failed = out.parent / f"{out.name}.failed"
        if failed.exists():
            shutil.rmtree(failed)
        os.replace(tmp, failed)  # kept for inspection, with validation.json; never published as the output
    return plan, v
