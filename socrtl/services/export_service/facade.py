"""One entry point for the CLI, the REST API and tests: db + snapshot + project.yaml -> (model, BuildGraph)."""

from __future__ import annotations

import os
from pathlib import Path

from socrtl.model.persistence import SnapshotStore
from socrtl.model.schema import DesignModel
from socrtl.services.build_service import BuildGraph, build_graph
from socrtl.services.project_service import ProjectError, load_project

from .models import ClosureMode, DesignSelection, ExportRequest, FilelistPlan, FilelistRequest, PathStyle, TopStrategy
from .export import ExportError, Planned, plan_export
from .filelist import SERIALIZERS, plan_filelist, render_path
from .selection import select_design, select_instances


def load_context(db: Path, snapshot: str | None, project_file: Path | None) -> tuple[DesignModel, BuildGraph]:
    with SnapshotStore(db) as st:
        sid = snapshot or st.latest_snapshot_id()
        if sid is None:
            raise ExportError("no snapshots in the database")
        model = st.load(sid)
    cand = project_file or (Path(model.project.root_dir) / "project.yaml")
    if not Path(cand).is_file():
        raise ExportError(f"cannot find project.yaml ({cand}); pass --project")
    try:
        project = load_project(cand)
    except ProjectError as exc:
        raise ExportError(str(exc)) from exc
    return model, build_graph(project, model, _project_env(project))


def load_baseline(db: Path, snapshot_id: str) -> DesignModel:
    with SnapshotStore(db) as st:
        return st.load(snapshot_id)


def selection_from(model: DesignModel, paths: list[str], whole: bool = False) -> DesignSelection:
    if whole or not paths:
        return select_design(model)
    from .sets import resolve_entries
    return resolve_entries(model, paths, "+".join(p.rsplit(".", 1)[-1] for p in paths)[:60])


def filelist_text(model: DesignModel, graph: BuildGraph, sel: DesignSelection, request: FilelistRequest,
                  base_dir: Path | None = None, return_closure: bool = False):
    plan, closure = plan_filelist(model, graph, sel, request)
    if plan.blockers:
        return (plan, "", closure) if return_closure else (plan, "")
    ser = SERIALIZERS.get(request.output_format)
    if ser is None:
        raise ExportError(f"unknown filelist format {request.output_format!r}: supported {sorted(SERIALIZERS)}")
    by = {s.source_id: s for s in graph.sources}
    root = Path(graph.root_dir)
    variables = {k: Path(v) for k, v in request.variables.items()}   # PathStyle.VARIABLE only

    def up(u):
        if u.generated:
            return u.path
        p = by[u.source_id].path
        return render_path(by[u.source_id], p.logical, request.path_style, base_dir or root, p.resolved, variables)

    def ip(d):
        return d
    text = ser(plan, up, ip) if request.output_format == "F_FILELIST" else ser(plan, up, ip, project_name=graph.project_name)
    return (plan, text, closure) if return_closure else (plan, text)


def find_source(graph: BuildGraph, text: str):
    """A source by path suffix (`rtl/gpu_top.sv`), file name, or module-style stem (`gpu_top`)."""
    for s in graph.sources:
        p = Path(s.path.resolved)
        if s.path.resolved.endswith(text) or s.path.logical.endswith(text) or p.stem == text:
            return s
    return None

def _project_env(project) -> dict[str, str]:
    """Environment + project.yaml env: defaults (as load_project), for re-reading the filelists."""
    from socrtl.services.project_service.loader import manifest_env

    return manifest_env(project)

