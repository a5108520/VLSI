"""ClosureResolver: selection -> everything that must be compiled, and WHY each file is in.

    selected instance -> its definition -> the elaborated hierarchy below it (definitions)
        -> packages imported by the included files (transitively)
        -> headers included by the included files (transitively) and the include dirs that provide them
        -> defines, libraries, blackboxes, unresolved dependencies

Granularity is the FILE: a file that defines several modules is included whole (its other modules are
reported in the closure notes). Sources stay in the project's own compile order, so package-before-use
ordering and compilation-unit boundaries are exactly what the original build had.
"""

from __future__ import annotations

import hashlib
from collections import deque
from pathlib import Path

from socrtl.model.schema import DefinitionKind, DesignModel
from socrtl.services.build_service import BuildGraph, BuildSource, DependencyKind, Editability, Ownership

from .models import (
    ClosureMode,
    ClosureSource,
    CompilationClosure,
    DesignSelection,
    InclusionReason,
    SelectionKind,
    UnresolvedDependency,
    UnresolvedReason,
)


def definition_sources(model: DesignModel, graph: BuildGraph) -> dict[str, str]:
    """definition id -> the BuildSource id of the file that defines it."""
    by_resolved = {Path(s.path.resolved).as_posix(): s.source_id for s in graph.sources if s.role == "source"}
    regions = {r.id: r for r in model.regions}
    files = {f.id: f for f in model.files}
    out: dict[str, str] = {}
    for d in model.definitions:
        r = regions.get(d.region_id) if d.region_id else None
        if r is None:
            continue
        sid = by_resolved.get(Path(files[r.file_id].path).resolve().as_posix())
        if sid:
            out[d.id] = sid
    return out


def _name(s: BuildSource) -> str:
    return Path(s.path.logical).name


def resolve_closure(model: DesignModel, graph: BuildGraph, selection: DesignSelection,
                    mode: ClosureMode = ClosureMode.COMPILATION, include_binds: bool = False) -> CompilationClosure:
    if selection.snapshot_id != model.snapshot_id or graph.snapshot_id != model.snapshot_id:
        raise ValueError("the selection, the build graph and the snapshot must all belong to the same snapshot")
    src_by_id = {s.source_id: s for s in graph.sources}
    def_src = definition_sources(model, graph)
    defs = {d.id: d for d in model.definitions}
    insts = {i.id: i for i in model.instances}
    by_parent: dict[str, list] = {}
    for i in model.instances:
        if i.parent_id:
            by_parent.setdefault(i.parent_id, []).append(i)

    # ---- the roots: instances (or, for a definition selection, one instance of each definition)
    roots = []
    if selection.selection_kind == SelectionKind.DEFINITION:
        for did in selection.object_ids:
            first = next((i for i in sorted(model.instances, key=lambda x: x.path) if i.definition_id == did), None)
            if first is not None:
                roots.append(first)
    else:
        roots = [insts[o] for o in selection.object_ids if o in insts]

    included: dict[str, ClosureSource] = {}
    order: list[str] = []
    elaborated_defs: list[str] = []
    blackboxes: list[str] = []
    unresolved: list[UnresolvedDependency] = []
    notes: list[str] = []

    def put(sid: str, reason: InclusionReason, chain: list[str], depends_on: str | None = None) -> None:
        if sid not in included:
            included[sid] = ClosureSource(source_id=sid, reason=reason, chain=chain,
                                          depends_on=[depends_on] if depends_on else [])
            order.append(sid)
        elif depends_on and depends_on not in included[sid].depends_on:
            included[sid].depends_on.append(depends_on)

    # ---- hierarchy walk (breadth first: the shortest explanation wins)
    seen_defs: set[str] = set()
    for root in roots:
        rdef = defs[root.definition_id]
        q: deque[tuple[object, list[str]]] = deque([(root, [f"selected {root.path}", f"{rdef.name} is its definition"])])
        while q:
            inst, chain = q.popleft()
            d = defs[inst.definition_id]  # type: ignore[attr-defined]
            if d.kind == DefinitionKind.BLACKBOX:
                blackboxes.append(d.name)
            if d.id not in seen_defs:
                seen_defs.add(d.id)
                elaborated_defs.append(d.name)
            sid = def_src.get(d.id)
            if sid is None:
                if d.kind != DefinitionKind.BLACKBOX:
                    unresolved.append(UnresolvedDependency(
                        reason=UnresolvedReason.MISSING_DEFINITION, name=d.name, needed_by=inst.path,  # type: ignore[attr-defined]
                        detail="no compiled source defines it"))
            else:
                where = Path(src_by_id[sid].path.logical).as_posix()
                reason = InclusionReason.SELECTED if inst is root else InclusionReason.INSTANTIATED
                put(sid, reason, [*chain, f"{d.name} is defined in {where}"])
            if mode == ClosureMode.DEFINITION:
                continue
            for ch in sorted(by_parent.get(inst.id, []), key=lambda x: x.path):  # type: ignore[attr-defined]
                cd = defs[ch.definition_id]
                q.append((ch, [*chain, f"{d.name} instantiates {cd.name} as {ch.name}"]))

    # ---- bind files: a bind targets a module in the closure but is not instantiated by it
    bind_deps: dict[str, list] = {}
    for dp in graph.dependencies:
        if dp.kind == DependencyKind.BINDS and dp.evidence.split(": ")[-1].startswith("target "):
            bind_deps.setdefault(dp.source_id, []).append(dp)
    for bsid, dps in sorted(bind_deps.items()):
        hit = next((dp for dp in dps if dp.target_id in included), None)
        if hit is None or bsid in included:
            continue
        bname = _name(src_by_id[bsid])
        if include_binds:
            put(bsid, InclusionReason.BIND_REQUIRED,
                [f"{hit.evidence}", f"{bname} is the bind file ({src_by_id[bsid].path.logical})"], hit.target_id)
            for dp in graph.dependencies:  # the bound checker and what it needs
                if dp.source_id == bsid and dp.kind == DependencyKind.BINDS and dp.target_id not in included:
                    put(dp.target_id, InclusionReason.BIND_REQUIRED, [dp.evidence, f"it is defined in {src_by_id[dp.target_id].path.logical}"], bsid)
        else:
            notes.append(f"{src_by_id[bsid].path.logical} binds into the selection ({hit.evidence}); it is NOT included (enable verification binds)")

    # ---- packages / headers: whatever the included files need (transitively)
    headers: dict[str, ClosureSource] = {}
    if mode in (ClosureMode.COMPILATION, ClosureMode.STANDALONE):
        deps_of: dict[str, list] = {}
        for dp in graph.dependencies:
            deps_of.setdefault(dp.source_id, []).append(dp)
        work = deque(order)
        while work:
            sid = work.popleft()
            for dp in sorted(deps_of.get(sid, []), key=lambda x: x.dependency_id):
                tgt = src_by_id.get(dp.target_id)
                if tgt is None:
                    continue
                parent_chain = included[sid].chain if sid in included else headers[sid].chain
                if dp.kind == DependencyKind.IMPORTS_PACKAGE:
                    if dp.target_id not in included:
                        put(dp.target_id, InclusionReason.PACKAGE_REQUIRED,
                            [*parent_chain[:-1], f"{_name(src_by_id[sid])} {dp.evidence}", f"it is defined in {tgt.path.logical}"], sid)
                        work.append(dp.target_id)
                    else:
                        included[dp.target_id].depends_on = sorted({*included[dp.target_id].depends_on, sid})
                elif dp.kind == DependencyKind.INCLUDES_HEADER:
                    if dp.target_id not in headers and dp.target_id not in included:
                        headers[dp.target_id] = ClosureSource(
                            source_id=dp.target_id, reason=InclusionReason.INCLUDE_REQUIRED,
                            chain=[*parent_chain[:-1], f"{_name(src_by_id[sid])} {dp.evidence}", f"it is {tgt.path.logical}"],
                            depends_on=[sid])
                        work.append(dp.target_id)
                elif dp.kind == DependencyKind.USES_INTERFACE and dp.target_id not in included:
                    put(dp.target_id, InclusionReason.INTERFACE_REQUIRED,
                        [*parent_chain[:-1], f"{_name(src_by_id[sid])} {dp.evidence}", f"it is defined in {tgt.path.logical}"], sid)
                    work.append(dp.target_id)

    # ---- sources in the project's compile order
    ordered = sorted(included.values(), key=lambda c: src_by_id[c.source_id].order_index)
    pkg_ids, if_ids = [], []
    kind_of = {}
    for d in model.definitions:
        sid = def_src.get(d.id)
        if sid:
            kind_of.setdefault(sid, set()).add(d.kind)
    for c in ordered:
        ks = kind_of.get(c.source_id, set())
        if ks and ks <= {DefinitionKind.SV_PACKAGE}:
            pkg_ids.append(c.source_id)
        if DefinitionKind.SV_INTERFACE in ks:
            if_ids.append(c.source_id)
        s = src_by_id[c.source_id]
        extra = sorted(set(s.defines) - set(elaborated_defs) - {d.name for d in model.definitions if d.kind == DefinitionKind.SV_PACKAGE})
        if extra and c.reason in (InclusionReason.SELECTED, InclusionReason.INSTANTIATED):
            notes.append(f"{s.path.logical} is included whole; it also defines {', '.join(extra)}, which are not part of the selection")

    # ---- include dirs, libraries, unresolved
    inc_dirs: list[str] = []
    inc_resolved = [(Path(p.resolved), p.logical) for p in graph.include_dirs]
    for h in headers:
        hp = Path(src_by_id[h].path.resolved)
        for d, logical in inc_resolved:
            try:
                hp.relative_to(d)
                if logical not in inc_dirs:
                    inc_dirs.append(logical)
                break
            except ValueError:
                continue
    libs: dict[str, list[str]] = {}
    for c in ordered:
        libs.setdefault(src_by_id[c.source_id].library, []).append(c.source_id)
    names = {c.source_id: src_by_id[c.source_id].path.logical for c in ordered}
    for u in graph.unresolved:
        owner = next((sid for sid, lp in names.items() if u.startswith(lp + ":")), None)
        if owner:
            reason = UnresolvedReason.MISSING_HEADER if "include" in u else UnresolvedReason.MISSING_PACKAGE
            unresolved.append(UnresolvedDependency(reason=reason, name=u.split("'")[1] if "'" in u else u, needed_by=owner, detail=u))
    for c in ordered:
        s = src_by_id[c.source_id]
        if s.ownership == Ownership.VENDOR and s.editability == Editability.UNKNOWN:
            unresolved.append(UnresolvedDependency(reason=UnresolvedReason.VENDOR_SOURCE_UNAVAILABLE, name=s.path.logical,
                                                   needed_by=c.source_id, detail="vendor source is not present on disk"))
        elif s.editability == Editability.UNKNOWN:
            unresolved.append(UnresolvedDependency(reason=UnresolvedReason.MISSING_DEFINITION, name=s.path.logical,
                                                   needed_by=c.source_id, detail="the source file does not exist"))
        if s.language == "vhdl":  # dependencies come from the analysed tree (packages, entities); order = dependency order
            notes.append(f"{s.path.logical} is VHDL (library {s.library}): ordered by its analysed dependencies")

    cid = "clos-" + hashlib.sha256(f"{selection.selection_id}|{mode.value}|{[c.source_id for c in ordered]}".encode()).hexdigest()[:12]
    return CompilationClosure(
        closure_id=cid, snapshot_id=model.snapshot_id, selection_id=selection.selection_id, mode=mode,
        root_objects=list(selection.object_paths), definitions=sorted(set(elaborated_defs)), sources=ordered,
        packages=pkg_ids, interfaces=if_ids, headers=sorted(headers.values(), key=lambda h: h.source_id),
        include_dirs=inc_dirs, defines=dict(graph.defines), libraries=libs, blackboxes=sorted(set(blackboxes)),
        unresolved=unresolved, notes=sorted(set(notes)), compilation_units=len(ordered),
        configuration_hash=graph.configuration_hash)


def explain_closure_source(closure: CompilationClosure, source_id: str) -> list[str]:
    """Why is this file in the closure? The chain from the selected object to the file."""
    for c in [*closure.sources, *closure.headers]:
        if c.source_id == source_id:
            return list(c.chain)
    raise KeyError(f"{source_id} is not part of closure {closure.closure_id}")
