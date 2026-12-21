"""FilelistPlanner and serializers.

    selection -> closure -> top strategy (existing parent / generated wrapper / none)
              -> compilation units in a safe order -> FilelistPlan (reviewable) -> serializer (F_FILELIST / YAML)

Order is NOT arbitrary: the units keep the project's own compile order (packages before their users, original
compilation-unit boundaries), a generated wrapper goes last. Paths can be written relative (portable),
logical (`${VAR}/...` exactly as the project wrote it) or absolute.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from socrtl.model.schema import DesignModel
from socrtl.services.build_service import BuildGraph, BuildSource

from .boundary import build_wrapper, extract_boundary, summarize, wrapper_name_for
from .closure import resolve_closure
from .models import (
    BoundaryAction,
    ClosureMode,
    CompilationClosure,
    CompilationUnit,
    DesignSelection,
    FilelistPlan,
    FilelistRequest,
    InclusionReason,
    PathStyle,
    TopStrategy,
)
from .selection import select_instances


def _common_parent(model: DesignModel, paths: list[str]) -> str | None:
    parts = [p.split(".") for p in paths]
    n = 0
    for cols in zip(*parts, strict=False):
        if len(set(cols)) != 1:
            break
        n += 1
    return ".".join(parts[0][:n]) if n else None


def plan_filelist(model: DesignModel, graph: BuildGraph, selection: DesignSelection,
                  request: FilelistRequest) -> tuple[FilelistPlan, CompilationClosure]:
    mode = request.closure_mode
    insts = {i.path: i for i in model.instances}
    roots = [insts[p] for p in selection.object_paths if p in insts]
    warnings: list[str] = []
    blockers: list[str] = []
    wrapper = None
    boundary_items: list = []
    strategy = request.top_strategy
    sel = selection

    if len(roots) > 1 and strategy == TopStrategy.EXISTING_COMMON_PARENT:
        cp = _common_parent(model, [r.path for r in roots])
        if cp and cp in insts and cp not in {r.path for r in roots}:
            sel = select_instances(model, selection.name + "@parent", paths=[cp])
            others = [i.path for i in model.instances if i.parent_id == insts[cp].id and i.path not in {r.path for r in roots}]
            warnings.append(f"the closest existing top for {', '.join(r.path for r in roots)} is {cp}, which also contains "
                            f"{len(others)} other instance(s): {', '.join(others[:4])}{' ...' if len(others) > 4 else ''}")
        else:
            blockers.append("the selected instances have no common parent module to use as a top: use GENERATED_WRAPPER")
    closure = resolve_closure(model, graph, sel, mode, include_binds=request.include_verification_binds)
    src_by_id = {s.source_id: s for s in graph.sources}

    effective_top: str | None = None
    params: dict[str, str] = {}
    if strategy == TopStrategy.NO_TOP:
        effective_top = None
    elif strategy == TopStrategy.GENERATED_WRAPPER:
        b = extract_boundary(model, roots, {**request.boundary_actions})
        boundary_items = b.items
        blockers += b.blockers
        warnings += b.warnings
        name = request.wrapper_name or wrapper_name_for(roots)
        effective_top = name
        if not b.blockers:
            wrapper, probs = build_wrapper(model, b, name, f"rtl/generated/{name}.sv")
            blockers += probs
        if not request.boundary_reviewed:
            blockers.append("the external boundary must be reviewed before a wrapper is generated: "
                            + (", ".join(f"{k}={v}" for k, v in sorted(summarize(b.items).items())) or "no external nets")
                            + " (set boundary_reviewed once you accept it, or decide per net)")
        if any(i.action == BoundaryAction.EXPOSE_AS_PORT and i.direction == "INBOUND" for i in b.items):
            warnings.append("external inputs are exposed as wrapper ports; none was tied automatically")
    else:
        if len(roots) == 1 or sel is not selection:
            r = roots[0] if sel is selection else insts[sel.object_paths[0]]
            effective_top = r.definition_name
            sx = next((s for s in model.instance_syntax if s.instance_id == r.id), None)
            names = [p.name for p in (sx.param_items if sx else ()) if p.name]
            params = {n: r.parameter_values[n] for n in names if n in r.parameter_values}
        elif strategy == TopStrategy.EXISTING_COMMON_PARENT:
            effective_top = None

    if mode == ClosureMode.STANDALONE and closure.unresolved:
        blockers.append(f"{len(closure.unresolved)} required dependenc(y/ies) are unresolved: a STANDALONE result cannot be "
                        "claimed independently compilable")
    if not request.include_packages:
        warnings.append("packages were not requested: the result will not compile unless they are provided elsewhere")
    langs = {src_by_id[c.source_id].language == "vhdl" for c in closure.sources}
    if langs == {True, False}:
        warnings.append("mixed-language selection: a single .f is not universal for VHDL + SystemVerilog; library-aware build steps are listed in the YAML form")

    units: list[CompilationUnit] = []
    for c in closure.sources:
        s = src_by_id[c.source_id]
        if c.reason == InclusionReason.PACKAGE_REQUIRED and not request.include_packages:
            continue
        if c.reason == InclusionReason.INTERFACE_REQUIRED and not request.include_interfaces:
            continue
        units.append(CompilationUnit(unit_id=f"cu:{s.source_id}", order=len(units), source_id=s.source_id, language=s.language,
                                     library=s.library, dependency_ids=[f"cu:{d}" for d in c.depends_on],
                                     inclusion_reason=c.reason, path=s.path.logical))
    if wrapper is not None:
        units.append(CompilationUnit(unit_id=f"cu:{wrapper.generated_id}", order=len(units), source_id=wrapper.generated_id,
                                     language="systemverilog", library="work", inclusion_reason=InclusionReason.GENERATED_WRAPPER,
                                     path=wrapper.rel_path, generated=True,
                                     dependency_ids=[u.unit_id for u in units]))
    env_req: dict[str, str] = {}
    for u in units:
        s = src_by_id.get(u.source_id)
        if s is not None:
            env_req.update(s.path.variables)
    plan = FilelistPlan(
        plan_id="", request=request, closure_id=closure.closure_id, effective_top=effective_top, generated_wrapper=wrapper,
        boundary=boundary_items, compilation_units=units, include_dirs=list(closure.include_dirs) if request.include_headers else [],
        defines=dict(closure.defines) if request.include_defines else {}, libraries=closure.libraries,
        environment_requirements=env_req, parameters=params, warnings=warnings, blockers=blockers)
    plan.status = "BLOCKED" if blockers else "READY_WITH_WARNINGS" if warnings else "READY"
    plan.reproducibility_hash = hashlib.sha256(json.dumps({
        "top": effective_top, "units": [(u.path, u.library, u.language) for u in units],
        "wrapper": wrapper.content_hash if wrapper else None, "inc": plan.include_dirs,
        "defines": sorted((k, v) for k, v in plan.defines.items()), "params": sorted(params.items()),
        "config": closure.configuration_hash}, sort_keys=True, default=str).encode()).hexdigest()
    plan.plan_id = "flp-" + plan.reproducibility_hash[:12]
    return plan, closure


# ------------------------------------------------------------------------------------ serializers
def render_path(src: BuildSource | None, logical: str, style: PathStyle, base: Path | None, resolved: str | None = None,
                variables: dict[str, Path] | None = None) -> str:
    """One path as the output file should write it."""
    res = resolved or (src.path.resolved if src else logical)
    if style == PathStyle.VARIABLE and variables:
        from socrtl.services.project_service.models import norm_path
        from socrtl.services.project_service.pathmap import variable_forms

        forms = variable_forms(norm_path(res), variables)
        if forms:
            return forms[0].text  # the deepest variable that contains the file; none: relative, below
    if style == PathStyle.ABSOLUTE:
        return res
    if style == PathStyle.LOGICAL or base is None:
        return logical if src is None or src.path.variables or not Path(logical).is_absolute() else logical
    try:
        return Path(os.path.relpath(res, base)).as_posix()
    except ValueError:  # different drive / mount: no relative path exists
        return res


def serialize_f(plan: FilelistPlan, paths: Callable[[CompilationUnit], str], incs: Callable[[str], str]) -> str:
    out = [f"// Generated by SoC Builder (plan {plan.plan_id}, reproducibility {plan.reproducibility_hash[:12]})",
           f"// top: {plan.effective_top or '(none)'}   units: {len(plan.compilation_units)}"]
    if plan.parameters:
        out.append("// top-level parameter overrides (not expressible in a .f): " +
                   ", ".join(f"{k}={v}" for k, v in sorted(plan.parameters.items())))
    for w in plan.warnings:
        out.append(f"// WARNING: {w}")
    for d in plan.include_dirs:
        out.append(f"+incdir+{incs(d)}")
    for k, v in sorted(plan.defines.items()):
        out.append(f"+define+{k}" + (f"={v}" if v is not None else ""))
    open_lib: str | None = None
    for u in plan.compilation_units:
        if u.library != open_lib:
            if open_lib is not None:
                out.append("-endlib")
            open_lib = u.library if u.library != "work" else None
            if open_lib is not None:
                out.append(f"-makelib {open_lib}")
        if u.language == "vhdl":
            out.append("// VHDL: needs a library-aware analysis step in your tool")
        out.append(paths(u))
    if open_lib is not None:
        out.append("-endlib")
    return "\n".join(out) + "\n"


def serialize_yaml(plan: FilelistPlan, paths: Callable[[CompilationUnit], str], incs: Callable[[str], str],
                   project_name: str = "export") -> str:
    groups: list[dict[str, Any]] = []
    for u in plan.compilation_units:
        key = (u.language or "systemverilog", u.library)
        if groups and (groups[-1]["language"], groups[-1].get("library", "work")) == key:
            groups[-1]["files"].append(paths(u))
        else:
            g: dict[str, Any] = {"language": key[0], "files": [paths(u)]}
            if key[1] != "work":
                g["library"] = key[1]
            groups.append(g)
    doc: dict[str, Any] = {"schema_version": "1.0", "project": {"name": project_name, "top": plan.effective_top or ""},
                           "sources": groups}
    if plan.include_dirs:
        doc["include_dirs"] = [incs(d) for d in plan.include_dirs]
    if plan.defines:
        doc["defines"] = {k: ("" if v is None else v) for k, v in sorted(plan.defines.items())}
    if plan.parameters:
        doc["parameters"] = dict(sorted(plan.parameters.items()))
    header = f"# Generated by SoC Builder (plan {plan.plan_id}, reproducibility {plan.reproducibility_hash[:12]})\n"
    return header + yaml.safe_dump(doc, sort_keys=False)


SERIALIZERS: dict[str, Callable[..., str]] = {"F_FILELIST": serialize_f, "YAML": serialize_yaml}
# later: TCL, JSON, CMAKE, FUSESOC, CUSTOM
