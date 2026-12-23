"""The VARIABLE path style of a filelist: which project.yaml ``env:`` variables apply, which files none contains, and what
a new variable could be. The decision is the caller's (GUI dialog / CLI flags): nothing here asks, and project.yaml is
written only when ``apply`` is true.
"""

from __future__ import annotations

from pathlib import Path

from socrtl.services.project_service.models import ProjectError, norm_path
from socrtl.services.project_service.pathmap import (
    add_env_variables,
    declared_variables,
    suggest_variable,
    variable_forms,
)

from .export import ExportError
from .models import FilelistPlan, PathStyle


def path_variables(manifest: Path, style: PathStyle | str, new_variables: dict[str, str] | None = None,
                   apply: bool = False, env: dict[str, str] | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """(variables name -> absolute folder, written to project.yaml name -> value text).

    Only for the VARIABLE style. ``new_variables`` (name -> folder) are used for the preview; they are written to
    project.yaml ``env:`` only when ``apply`` is true. A name that already has another value is an error."""
    if str(style) != PathStyle.VARIABLE.value:
        return {}, {}
    new: dict[str, Path] = {}
    for n, f in (new_variables or {}).items():
        if not str(f).strip():
            raise ExportError(f"variable {n}: give the folder it stands for")
        q = Path(str(f).strip())
        new[n] = q if q.is_absolute() else Path(manifest).parent / q   # a relative folder is relative to the project folder
    try:
        written = add_env_variables(manifest, new) if (new and apply) else {}
        have = declared_variables(manifest, env)
        for n, f in new.items():
            if n in have and have[n] != norm_path(f):
                raise ProjectError(f"project.yaml env: already defines {n} as {have[n].as_posix()} (not changed); pick another name")
            have.setdefault(n, norm_path(f))
    except ProjectError as exc:
        raise ExportError(str(exc)) from exc
    return {k: v.as_posix() for k, v in have.items()}, written


def unmapped_sources(plan: FilelistPlan, resolved_by_source: dict[str, str], variables: dict[str, str]) -> list[str]:
    """The files of the plan that no variable contains (they are written relative instead)."""
    vs = {k: Path(v) for k, v in variables.items()}
    out: list[str] = []
    for u in plan.compilation_units:
        res = resolved_by_source.get(u.source_id)
        if u.generated or res is None:
            continue
        p = norm_path(res)
        if not variable_forms(p, vs):
            out.append(p.as_posix())
    return out


def suggestion(unmapped: list[str], variables: dict[str, str]) -> dict[str, str] | None:
    """A new variable that would contain every unmapped file, or None when there is nothing to map / no common folder."""
    if not unmapped:
        return None
    try:
        name, folder = suggest_variable([Path(p) for p in unmapped], set(variables))
    except ProjectError:
        return None
    return {"name": name, "folder": folder.as_posix()}


def path_report(manifest: Path, plan: FilelistPlan, graph, style: PathStyle | str,
                new_variables: dict[str, str] | None = None, apply: bool = False) -> dict:
    """What the GUI / CLI needs to ask about paths: the variables in play (project.yaml env: plus the new ones being
    proposed), the files no variable contains, a suggested new variable for them, and what was written to project.yaml.
    project.yaml is written only for the VARIABLE style, with ``apply``, and when the plan has no blockers."""
    style_s = str(style)
    allv, _ = path_variables(manifest, PathStyle.VARIABLE, new_variables)
    resolved = {s.source_id: s.path.resolved for s in graph.sources}
    unm = unmapped_sources(plan, resolved, allv)
    written: dict[str, str] = {}
    if apply and new_variables and style_s == PathStyle.VARIABLE.value and not plan.blockers:
        _, written = path_variables(manifest, PathStyle.VARIABLE, new_variables, apply=True)
    return {"style": style_s, "variables": allv, "unmapped": unm, "suggestion": suggestion(unm, allv),
            "written_variables": written}
