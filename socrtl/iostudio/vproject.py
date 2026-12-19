"""Virtual Design Studio -> a NEW project folder: the wrappers, the real modules they instantiate (with everything they need
to compile), the catalog IP files, a filelist and a project.yaml whose top is the outermost wrapper.

Nothing of the current project is touched: a folder that already holds a project.yaml, or the current project folder itself,
is refused. The result is compiled once (in memory) so the report says whether it builds.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml

from socrtl.iostudio import vsystem as V
from socrtl.iostudio.vwrap import WrapError


def _rel(p: Path, root: Path) -> str:
    try:
        return p.resolve().relative_to(root).as_posix()
    except ValueError:
        return "ext/" + p.name


def write_project(model: Any, graph: Any, spec: Any, res: dict[str, Any], folder: Any, validate: bool = True, inherit: bool = False) -> dict[str, Any]:
    """Write the new project into ``folder``; ``res`` is the result of vwrap.generate for the same spec."""
    from socrtl.services.export_service import ClosureMode, resolve_closure, select_instances

    dest = Path(folder).expanduser().resolve()
    root = Path(model.project.root_dir).resolve()
    if dest == root:
        raise WrapError("the folder is the current project: choose another folder")
    if (dest / "project.yaml").exists():
        raise WrapError(f"{dest / 'project.yaml'} exists: a new project never overwrites one (choose another folder)")
    s = V.check(model, spec)
    real = sorted({*V.chains(s), *(x["of"] for n, _ in V._walk(s["root"], []) for x in n.get("clones", []))})
    by = {x.source_id: x for x in graph.sources}
    warnings: list[str] = list(res.get("warnings", []))
    copied: list[tuple[str, str, str]] = []                 # (relative path in the new project, language, role)
    incdirs: list[str] = []
    if real or inherit:
        if inherit:     # start from the whole current design (its files as they are now, applied changes included)
            srcs = sorted((x for x in graph.sources if x.role != "header"), key=lambda x: x.order_index)
            hdrs = sorted((x for x in graph.sources if x.role == "header"), key=lambda x: x.order_index)
            if any(getattr(x, "library", "work") not in ("work", None) for x in srcs):
                warnings.append("some sources use a library other than work: the new project.yaml lists them in work")
        else:
            sel = select_instances(model, "vsys", paths=real)
            clo = resolve_closure(model, graph, sel, ClosureMode.COMPILATION)
            for u in clo.unresolved:
                warnings.append(f"not found, not copied: {getattr(u, 'name', u)}")
            srcs = sorted({c.source_id: by[c.source_id] for c in clo.sources if c.source_id in by}.values(), key=lambda x: x.order_index)
            hdrs = sorted({c.source_id: by[c.source_id] for c in clo.headers if c.source_id in by}.values(), key=lambda x: x.order_index)
        for b_ in [*srcs, *hdrs]:
            rel = "src/" + _rel(Path(b_.path.resolved), root)
            tgt = dest / rel
            tgt.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(b_.path.resolved, tgt)
            if b_.role == "header":
                incdirs.append(Path(rel).parent.as_posix())
            else:
                copied.append((rel, str(getattr(b_.language, "value", b_.language)), "source"))
    for f in res.get("ip_files", []):
        tgt = dest / f["path"]
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tgt.write_text(f["text"], encoding="utf-8")
        if f["source"]:
            copied.append((f["path"], "systemverilog", "source"))
    for f in res["files"]:
        rel = "rtl/" + Path(f["path"]).name
        (dest / "rtl").mkdir(parents=True, exist_ok=True)
        (dest / rel).write_text(f["text"], encoding="utf-8")
        copied.append((rel, "systemverilog", "source"))
    groups: list[dict[str, Any]] = []
    for rel, lang, _ in copied:
        if groups and groups[-1]["language"] == lang:
            groups[-1]["files"].append(rel)
        else:
            groups.append({"language": lang, "files": [rel]})
    doc: dict[str, Any] = {"schema_version": "1.0", "project": {"name": s["name"], "top": res["root"]}, "sources": groups}
    if incdirs:
        doc["include_dirs"] = sorted(set(incdirs))
    if getattr(graph, "defines", None):
        doc["defines"] = {k: ("" if v is None else str(v)) for k, v in graph.defines.items()}
    (dest / "project.yaml").write_text("# New project made by SoC Builder (Virtual Design Studio '" + s["name"] + "'); the source design is unchanged.\n"
                                       + yaml.safe_dump(doc, sort_keys=False, width=120), encoding="utf-8")
    (dest / "filelists").mkdir(exist_ok=True)
    lines = [f"// filelist of the new project {s['name']} (top {res['root']}); paths relative to this file"]
    lines += [f"+incdir+../{d}" for d in sorted(set(incdirs))]
    lines += [f"+define+{k}" + (f"={v}" if v else "") for k, v in doc.get("defines", {}).items()]
    lines += [f"../{rel}" for rel, _, _ in copied]
    (dest / "filelists" / "new.f").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out: dict[str, Any] = {"folder": dest.as_posix(), "top": res["root"], "files": [c[0] for c in copied], "warnings": warnings,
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
