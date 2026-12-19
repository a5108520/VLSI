"""Virtual Design Studio -> a NEW project folder, made with the export engine.

The real modules the wrappers instantiate (only what the draft uses, or the whole current design) are planned by the export
engine (``plan_export``): the same closure, copy modes (COPY / SYMLINK / HYBRID), paths kept as in the original tree, include dirs,
defines and library names as every other export. The wrappers and the catalog IP files (with the files of their include dirs and
their include dirs / defines) are added to that plan, and ``project.yaml`` + ``filelists/new.f`` are written for the new top.

Nothing of the current project is touched: a folder that already holds a project.yaml, the current project folder itself and any
file that would be overwritten are refused. The result is compiled once (in memory) so the report says whether it builds.
"""

from __future__ import annotations

import os
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from socrtl.iostudio import vsystem as V
from socrtl.iostudio.vwrap import WrapError


def write_project(model: Any, graph: Any, spec: Any, res: dict[str, Any], folder: Any, validate: bool = True, inherit: bool = False,
                  materialization: str = "COPY", baseline: Any = None) -> dict[str, Any]:
    """Write the new project into ``folder``; ``res`` is the result of vwrap.generate for the same spec.

    ``materialization``: COPY (default), SYMLINK, HYBRID (copy what differs from ``baseline``, symlink the rest) or LINK (copy what
    differs, the filelist points to the original path of the rest; needs ``baseline``)."""
    from socrtl.services.export_service.export import ExportError, emit_build_files, plan_export
    from socrtl.services.export_service.models import (
        ClosureMode, CompilationUnit, ExportAction, ExportItemKind, ExportMode, ExportRequest, FilelistPlan, FilelistRequest,
        InclusionReason, Materialization, TopStrategy)
    from socrtl.services.export_service.selection import select_instances

    dest = Path(folder).expanduser().resolve()
    root = Path(model.project.root_dir).resolve()
    if dest == root:
        raise WrapError("the folder is the current project: choose another folder")
    if (dest / "project.yaml").exists():
        raise WrapError(f"{dest / 'project.yaml'} exists: a new project never overwrites one (choose another folder)")
    try:
        mat = Materialization(str(materialization).upper())
    except ValueError:
        raise WrapError(f"unknown materialization {materialization!r}: COPY, SYMLINK or HYBRID") from None
    s = V.check(model, spec)
    real = sorted({*V.chains(s), *(x["of"] for n, _ in V._walk(s["root"], []) for x in n.get("clones", []))})
    warnings: list[str] = [w for w in res.get("warnings", []) if "NOT added to project.yaml" not in w]   # handled below
    req = ExportRequest(snapshot_id=model.snapshot_id, mode=ExportMode.FULL if inherit else ExportMode.STANDALONE, output_directory="",
                        materialization=mat, closure_mode=ClosureMode.COMPILATION, wrapper_strategy=TopStrategy.NO_TOP,
                        generate_manifest=False, generate_lockfile=False, include_patch=False, include_provenance=False)
    items: list[Any] = []
    fl = FilelistPlan(plan_id="", request=FilelistRequest(), closure_id="", effective_top=None)
    if real or inherit:     # the real modules: the whole current design (as it is now), or exactly what the draft uses
        sel = None if inherit else select_instances(model, "vsys", paths=real)
        try:
            pl = plan_export(model, graph, req, sel, baseline)
        except ExportError as exc:
            raise WrapError(str(exc)) from exc
        hard = [b for b in pl.plan.blockers if not b.startswith("unresolved dependencies remain")]
        if hard:
            raise WrapError("the real modules cannot be exported: " + "; ".join(hard[:3]))
        items = [i for i in pl.plan.items if i.kind in (ExportItemKind.RTL, ExportItemKind.HEADER)]
        fl = pl.filelist
        warnings += [w for w in pl.plan.warnings if w not in warnings]
        for u in (pl.closure.unresolved if pl.closure is not None else []):
            warnings.append(f"not found, not copied: {getattr(u, 'name', u)}")

    # the wrappers and the catalog IP join the plan: units after the real files (IP first, children before the root)
    units = list(fl.compilation_units)
    for f in res.get("ip_files", []):
        if f["source"]:
            units.append(CompilationUnit(unit_id=f"cu:gen:{f['path']}", order=len(units), source_id=f"gen:{f['path']}", language=f.get("language", "systemverilog"), library=f.get("library", "work"),
                                         inclusion_reason=InclusionReason.GENERATED_WRAPPER, path=f["path"], generated=True))
    wrap_paths = ["rtl/" + Path(f["path"]).name for f in res["files"]]
    for p in wrap_paths:
        units.append(CompilationUnit(unit_id=f"cu:gen:{p}", order=len(units), source_id=f"gen:{p}", language="systemverilog",
                                     inclusion_reason=InclusionReason.GENERATED_WRAPPER, path=p, generated=True))
    build = res.get("ip_build") or {}
    defs = dict(fl.defines)
    for k, v in build.get("defines", {}).items():
        if k in defs and (defs[k] or "") != (v or ""):
            raise WrapError(f"define {k}: the design has {defs[k]!r} and an IP needs {v!r}: they cannot share one project")
        defs[k] = v or None
    fl2 = fl.model_copy(update={"compilation_units": units, "defines": defs, "parameters": {}, "effective_top": res["root"],
                                "include_dirs": list(dict.fromkeys([*fl.include_dirs, *build.get("include_dirs", [])]))})
    out_items = list(items)
    contents: dict[str, str] = {}
    emit_build_files(model, graph, fl2, out_items, contents, req, {x.source_id: x for x in graph.sources}, Path(graph.root_dir), {},
                     keep_original=mat == Materialization.LINK)
    doc = yaml.safe_load(contents["project.yaml"])
    doc["project"]["name"] = s["name"]
    ytext = ("# New project made by SoC Builder (Virtual Design Studio '" + s["name"] + "'); the source design is unchanged.\n"
             + yaml.safe_dump(doc, sort_keys=False, width=120))
    ftext = contents["filelists/export.f"]
    for d_ in build.get("include_dirs", []):      # the IP's dirs are project-relative: the filelist sits one level down
        ftext = ftext.replace(f"+incdir+{d_}\n", f"+incdir+../{d_}\n")


    # nothing is written before every target is known to be free
    targets = [i.output_path for i in items if i.action != ExportAction.SKIP] + [f["path"] for f in res.get("ip_files", [])] + wrap_paths + ["project.yaml", "filelists/new.f"]
    dup = sorted(t for t, n in Counter(targets).items() if n > 1)
    if dup:
        raise WrapError(f"two files would land on the same path: {', '.join(dup[:3])}")
    busy = [t for t in targets if (dest / t).exists() or (dest / t).is_symlink()]
    if busy:
        raise WrapError(f"{dest / busy[0]} exists: a new project never overwrites a file (choose another folder)")

    for it in items:
        if it.action == ExportAction.SKIP:      # LINK: the filelist points to the original
            continue
        tgt = dest / it.output_path
        tgt.parent.mkdir(parents=True, exist_ok=True)
        if it.action == ExportAction.SYMLINK:
            try:
                os.symlink(Path(it.source_path).resolve(), tgt)
            except (OSError, NotImplementedError) as exc:
                raise WrapError(f"cannot link {it.output_path}: {exc} (use COPY)") from exc
        else:
            shutil.copy2(it.source_path, tgt)
    for f in res.get("ip_files", []):
        tgt = dest / f["path"]
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tgt.write_text(f["text"], encoding="utf-8")
    for f, p in zip(res["files"], wrap_paths):
        (dest / p).parent.mkdir(parents=True, exist_ok=True)
        (dest / p).write_text(f["text"], encoding="utf-8")
    (dest / "filelists").mkdir(exist_ok=True)
    (dest / "filelists" / "new.f").write_text(ftext, encoding="utf-8")
    (dest / "project.yaml").write_text(ytext, encoding="utf-8")
    design = [i.output_path for i in items if i.kind == ExportItemKind.RTL]
    srcs = [*design, *(f["path"] for f in res.get("ip_files", []) if f["source"]), *wrap_paths]
    out: dict[str, Any] = {"folder": dest.as_posix(), "top": res["root"], "files": srcs, "design_files": design, "warnings": warnings,
                           "materialization": mat.value, "include_dirs": doc.get("include_dirs", []), "defines": doc.get("defines", {}),
                           "project": (dest / "project.yaml").as_posix(), "filelist": (dest / "filelists" / "new.f").as_posix()}
    if validate:
        from socrtl.model.persistence import SnapshotStore
        from socrtl.services.compilation_service import CompilationManager
        from socrtl.services.project_service import load_project

        try:
            m = CompilationManager(SnapshotStore(":memory:")).compile_project(load_project(dest / "project.yaml")).model
            out["validation"] = {"status": m.compilation.status.value,
                                 "errors": [d.message for d in m.diagnostics if d.severity.value == "error"][:8]}
        except Exception as exc:  # noqa: BLE001 - reported, the files stay for inspection
            out["validation"] = {"status": "failed", "errors": [str(exc)]}
    return out
