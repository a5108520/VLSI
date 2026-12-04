"""Build the BuildGraph of a compiled project: manifests, sources, headers, dependencies, configuration hash."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from socrtl.frontends.base import CompileRequest, FrontendError, FrontendNotImplementedError, SourceSpec
from socrtl.workers.compile_worker.client import WorkerError, facts_in_worker
from socrtl.frontends.registry import create_frontend
from socrtl.model.schema import DefinitionKind, DesignModel
from socrtl.model.schema.enums import Language
from socrtl.services.project_service import ResolvedProject

from .manifest_parse import classify, make_path, read_manifests, sha
from .models import (
    BuildDependency,
    BuildGraph,
    BuildPath,
    BuildSource,
    DependencyKind,
    EntryKind,
)


def _file_ids(model: DesignModel) -> dict[str, str]:
    return {Path(f.path).resolve().as_posix(): f.id for f in model.files}


def _rel_id(path: Path, root: Path) -> str:
    try:
        return f"file:{path.resolve().relative_to(root.resolve()).as_posix()}"
    except ValueError:
        return f"file:{path.resolve().as_posix()}"


def build_graph(project: ResolvedProject, model: DesignModel, env: dict[str, str] | None = None) -> BuildGraph:
    env = dict(os.environ) if env is None else env
    root = project.root_dir
    ip_dirs = [Path(p).parent for p, _ in project.ip_manifests]
    manifests, order, notes = read_manifests(project, env, ip_dirs)
    notes = [*project.notes] if not notes else notes
    fid = _file_ids(model)
    origin_of = {Path(s.path).resolve().as_posix(): s.origin.value for s in project.sources}

    # ---- sources, in the order the project compiles them (the resolved project is authoritative)
    entry_of: dict[str, tuple[str, str, str | None]] = {}  # resolved -> (manifest id, entry id, library)
    for p, lib, e in order:
        entry_of.setdefault(p.resolve().as_posix(), (e.manifest_id, e.entry_id, lib))
    parents = {m.manifest_id: m.parent_manifest_ids for m in manifests}

    def chain(mid: str) -> list[str]:
        out = [mid]
        while parents.get(out[-1]):
            out.append(parents[out[-1]][0])
        return out

    sources: list[BuildSource] = []
    by_resolved: dict[str, BuildSource] = {}
    for idx, rs in enumerate(project.sources):
        rp = Path(rs.path).resolve()
        key = rp.as_posix()
        mid, eid, _lib = entry_of.get(key, (None, None, None))
        ent = None
        if mid:
            ent = next(e for m in manifests if m.manifest_id == mid for e in m.entries if e.entry_id == eid)
        own, ed = classify(rp, root, ip_dirs, origin_of.get(key, "DIRECT_SOURCE"))
        bp = ent.path if ent is not None and ent.path is not None else make_path(str(rp), rp, root, env)
        s = BuildSource(
            source_id=fid.get(key, _rel_id(rp, root)), path=bp, language=rs.language.value, library=rs.library,
            owning_manifest_id=mid, content_hash=sha(rp), ownership=own, editability=ed, order_index=idx,
            provenance={"manifest_chain": chain(mid) if mid else [], "entry_id": eid, "origin": origin_of.get(key)})
        sources.append(s)
        by_resolved[key] = s

    # ---- compiler facts per file: includes, packages, defined modules
    facts_by_path: dict[str, object] = {}
    sv = [s for s in project.sources if s.language in (Language.SYSTEMVERILOG, Language.VERILOG)]
    if sv:
        req = CompileRequest(root_dir=root.as_posix(), top=project.top,
                             sources=tuple(SourceSpec(path=Path(s.path).as_posix(), language=s.language, library=s.library) for s in sv),
                             include_dirs=tuple(p.as_posix() for p in project.include_dirs),
                             defines=dict(project.defines))
        try:
            for f in create_frontend("slang").file_facts(req):
                facts_by_path[Path(f.path).resolve().as_posix()] = f
        except FrontendNotImplementedError as exc:  # pragma: no cover
            notes.append(str(exc))
    vh = [s for s in project.sources if s.language == Language.VHDL]
    if vh:
        vreq = CompileRequest(root_dir=root.as_posix(), top=project.top,
                              sources=tuple(SourceSpec(path=Path(s.path).as_posix(), language=s.language, library=s.library) for s in vh))
        try:
            for f in facts_in_worker("ghdl", vreq):  # libghdl is process-global: its own process
                facts_by_path[Path(f.path).resolve().as_posix()] = f
        except (FrontendError, WorkerError) as exc:  # no pyGHDL: the VHDL dependency facts are missing, and we say so
            notes.append(f"VHDL files: dependency facts are unavailable ({exc})")

    # ---- headers (included files)
    headers: dict[str, BuildSource] = {}
    for key, f in facts_by_path.items():
        for inc in f.includes:  # type: ignore[attr-defined]
            ip = Path(inc).resolve()
            k = ip.as_posix()
            if k in headers or k in by_resolved:
                continue
            own, ed = classify(ip, root, ip_dirs)
            headers[k] = BuildSource(source_id=fid.get(k, _rel_id(ip, root)), path=make_path(str(ip), ip, root, env),
                                     role="header", ownership=own, editability=ed, content_hash=sha(ip),
                                     provenance={"included_by": []})
    for s in sources:
        f = facts_by_path.get(Path(s.path.resolved).as_posix())
        if f is not None:
            s.defines = list(f.modules)  # type: ignore[attr-defined]

    # ---- dependencies
    regions = {r.id: r for r in model.regions}
    files_by_id = {f.id: f for f in model.files}
    def_file: dict[str, str] = {}
    pkg_file: dict[str, str] = {}
    for d in model.definitions:
        r = regions.get(d.region_id) if d.region_id else None
        if r is None:
            continue
        fp = Path(files_by_id[r.file_id].path).resolve().as_posix()
        if fp in by_resolved:
            def_file[d.id] = by_resolved[fp].source_id
            if d.kind == DefinitionKind.SV_PACKAGE:
                pkg_file[d.name] = by_resolved[fp].source_id
    for key, f in facts_by_path.items():  # VHDL packages are not definitions of the model: they come from the facts
        for pn in getattr(f, "defines_packages", ()):
            pkg_file[pn] = by_resolved[key].source_id
    def_by_id = {d.id: d for d in model.definitions}
    def_file_by_name = {d.name: def_file[d.id] for d in model.definitions if d.id in def_file}
    inst_by_id = {i.id: i for i in model.instances}
    deps: dict[str, BuildDependency] = {}

    def dep(src: str, tgt: str, kind: DependencyKind, evidence: str) -> None:
        if src == tgt:
            return
        did = f"dep:{kind.value}:{src}->{tgt}"
        if did not in deps:
            deps[did] = BuildDependency(dependency_id=did, source_id=src, target_id=tgt, kind=kind, evidence=evidence)

    for i in model.instances:
        if i.parent_id is None:
            continue
        parent = inst_by_id[i.parent_id]
        a, b = def_file.get(parent.definition_id), def_file.get(i.definition_id)
        if a and b:
            kind = DependencyKind.USES_INTERFACE if def_by_id[i.definition_id].kind == DefinitionKind.SV_INTERFACE \
                else DependencyKind.INSTANTIATES
            dep(a, b, kind, f"{parent.definition_name} instantiates {i.definition_name} as {i.name}")
    unresolved: list[str] = []
    for key, f in facts_by_path.items():
        s = by_resolved[key]
        for pkg in f.packages:  # type: ignore[attr-defined]
            tgt = pkg_file.get(pkg)
            if tgt:
                dep(s.source_id, tgt, DependencyKind.IMPORTS_PACKAGE, f"imports package {pkg}")
            elif pkg != "std":
                unresolved.append(f"{s.path.logical}: package '{pkg}' is not defined by any compiled source")
        for en in getattr(f, "entities_of", ()):  # VHDL: an architecture needs its entity (possibly in another file)
            tgt = def_file_by_name.get(en)
            if tgt:
                dep(s.source_id, tgt, DependencyKind.VHDL_ENTITY, f"architecture of entity {en}")
        for inc in f.includes:  # type: ignore[attr-defined]
            h = headers.get(Path(inc).resolve().as_posix())
            tgt_id = h.source_id if h else by_resolved[Path(inc).resolve().as_posix()].source_id if Path(inc).resolve().as_posix() in by_resolved else None
            if tgt_id:
                dep(s.source_id, tgt_id, DependencyKind.INCLUDES_HEADER, f"includes {Path(inc).name}")
                if h is not None:
                    h.provenance["included_by"].append(s.source_id)
        for b in f.binds:  # type: ignore[attr-defined]
            target, _, checker = b.partition("|")
            head = target.split(".")[0]  # `bind m chk ...` names a module; `bind top.u chk ...` starts at a module/instance
            for what, nm in (("target", head), ("checker", checker)):
                tgt = def_file_by_name.get(nm)
                if tgt:
                    dep(s.source_id, tgt, DependencyKind.BINDS, f"bind {target} {checker}: {what} {nm}")
        for u in f.unresolved_includes:  # type: ignore[attr-defined]
            unresolved.append(f"{s.path.logical}: include '{u}' was not found in the include directories")

    # ---- configuration
    inc_paths: list[BuildPath] = []
    seen_inc: set[str] = set()
    inc_entries = {e.resolved_value: e.path for m in manifests for e in m.entries
                   if e.kind == EntryKind.INCLUDE_DIR and e.path is not None}
    for d in project.include_dirs:
        k = d.resolve().as_posix()
        if k not in seen_inc:
            seen_inc.add(k)
            inc_paths.append(inc_entries.get(k) or make_path(str(d), d, root, env))
    lib_entries = {e.resolved_value: e.path for m in manifests for e in m.entries
                   if e.kind == EntryKind.LIBRARY and e.path is not None}
    lib_dirs = [lib_entries.get(d.resolve().as_posix()) or make_path(str(d), d, root, env) for d in project.library_dirs]
    libs: dict[str, list[str]] = {}
    for s in sorted(sources, key=lambda x: x.order_index):
        libs.setdefault(s.library, []).append(s.source_id)
    used_vars: dict[str, str] = {}
    for m in manifests:
        used_vars.update(m.path.variables)
        for e in m.entries:
            if e.path is not None:
                used_vars.update(e.path.variables)
    g = BuildGraph(
        build_graph_id="", snapshot_id=model.snapshot_id, project_name=project.name, top=project.top,
        root_dir=root.as_posix(), sources=sources + list(headers.values()), manifests=manifests,
        include_dirs=inc_paths, defines=dict(project.defines), libraries=libs, library_dirs=lib_dirs,
        parameters=dict(project.parameters),
        language_config={"compiler": project.compiler, "library_exts": list(project.library_exts)},
        environment_variables=used_vars, dependencies=sorted(deps.values(), key=lambda d: d.dependency_id),
        unresolved=sorted(set(unresolved)), notes=sorted(set(notes)))
    g.configuration_hash = configuration_hash(g)
    g.build_graph_id = "build-" + hashlib.sha256(
        (g.snapshot_id + g.configuration_hash + "".join(m.content_hash for m in manifests)).encode()).hexdigest()[:16]
    return g


def configuration_hash(g: BuildGraph) -> str:
    """Hash of the EFFECTIVE configuration only: what is compiled, in which library and order, with which
    include dirs / defines / parameters / top. Path independent (logical paths), content independent."""
    cfg = {
        "top": g.top,
        "sources": [(s.path.logical, s.library, s.language) for s in sorted(
            (x for x in g.sources if x.role == "source"), key=lambda x: x.order_index)],
        "include_dirs": [p.logical for p in g.include_dirs],
        "library_dirs": [p.logical for p in g.library_dirs],
        "defines": sorted((k, v) for k, v in g.defines.items()),
        "parameters": sorted(g.parameters.items()),
        "language": g.language_config,
    }
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()
