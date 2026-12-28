"""Model Normalizer: ``FrontendExport`` (raw, compiler-observed) -> ``DesignModel``.

Responsibilities that live here and *not* in the frontends:
  * assigning deterministic stable object IDs,
  * deduplicating source regions and attaching file hashes,
  * applying the source-origin policy (manifest-declared GENERATED / VENDOR
    sources, INCLUDED vs DIRECT, macro expansion),
  * referential-integrity checks (a violation is a bug, not user error),
  * deriving the snapshot ID from the compilation inputs.

Endpoints, range-based connectivity edges and per-endpoint summaries are built by
``socrtl.model.connectivity`` (Phase A).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, TypeVar

from socrtl.frontends.base.export import (
    FrontendExport,
    RawDefinition,
    RawDiagnostic,
    RawLocation,
)
from socrtl.model.connectivity import (
    ConnectivityError,
    build_resolved_edges,
    build_edges,
    build_endpoints,
    build_expressions,
    summarize,
)
from socrtl.model.schema import ids
from socrtl.model.schema.design_model import DesignModel
from socrtl.model.schema.entities import (
    Compilation,
    Definition,
    Diagnostic,
    Expression,
    DeclarationSyntax,
    DeclaratorSyntax,
    DefinitionSyntax,
    Instance,
    InstanceParameter,
    InstanceSyntax,
    PortSyntaxItem,
    Reference,
    ParamSyntaxItem,
    SyntaxItem,
    Parameter,
    Port,
    PortConnection,
    Process,
    Project,
    Signal,
    SourceFile,
    SourceRegion,
)
from socrtl.model.schema.enums import (
    DefinitionKind,
    DiagnosticStage,
    Language,
    PortDirection,
    ProcessKind,
    Severity,
    SignalKind,
    SnapshotStatus,
    SourceOrigin,
)

T = TypeVar("T")

_DEF_KIND = {
    "module": DefinitionKind.SV_MODULE,
    "interface": DefinitionKind.SV_INTERFACE,
    "package": DefinitionKind.SV_PACKAGE,
    "blackbox": DefinitionKind.BLACKBOX,
}


class ModelIntegrityError(Exception):
    """The frontend export violates a model invariant (adapter bug)."""


@dataclass(frozen=True)
class NormalizationContext:
    project_name: str
    top: str
    root_dir: str  # absolute posix
    manifest_sha256: str
    config: dict[str, Any]  # ResolvedProject.canonical_config()
    source_origins: dict[str, SourceOrigin] = field(default_factory=dict)  # abs posix path ->
    source_languages: dict[str, Language] = field(default_factory=dict)
    tool_version: str = "0"
    created_at: str | None = None
    code: str = ""  # socrtl.buildinfo.code_fingerprint(): a code change (same version) is a new snapshot


def _unique(store: dict[str, T], key: str, value: T, what: str) -> None:
    if key in store:
        raise ModelIntegrityError(f"duplicate {what} id: {key}")
    store[key] = value


class ModelNormalizer:
    def normalize(self, exports: list[FrontendExport], ctx: NormalizationContext) -> DesignModel:
        files = self._files(exports, ctx)
        regions: dict[str, SourceRegion] = {}

        def region_of(loc: RawLocation | None) -> str | None:
            if loc is None:
                return None
            f = files_by_path.get(loc.file)
            if f is None:
                return None
            rid = ids.region_id(f.id, loc.start_byte, loc.end_byte)
            if rid not in regions:
                if loc.origin == "macro":
                    origin = SourceOrigin.MACRO_EXPANSION
                elif loc.origin == "included" or f.origin == SourceOrigin.INCLUDED_SOURCE:
                    origin = SourceOrigin.INCLUDED_SOURCE
                else:
                    origin = f.origin  # DIRECT / GENERATED / VENDOR from the manifest
                regions[rid] = SourceRegion.model_construct(
                    id=rid, file_id=f.id, start_byte=loc.start_byte, end_byte=loc.end_byte,
                    start_line=loc.start_line, start_col=loc.start_col,
                    end_line=loc.end_line, end_col=loc.end_col, origin=origin,
                    source_sha256=f.sha256, macro_name=loc.macro_name)
            return rid

        files_by_path = {f.path: f for f in files}

        defs: dict[str, Definition] = {}
        ports: dict[str, Port] = {}
        params: dict[str, Parameter] = {}
        signals: dict[str, Signal] = {}
        procs: dict[str, Process] = {}
        insts: dict[str, Instance] = {}
        exprs: dict[str, Expression] = {}
        conns: dict[str, PortConnection] = {}
        iparams: dict[str, InstanceParameter] = {}
        def_by_name: dict[str, str] = {}

        all_ok = all(e.succeeded for e in exports)
        for exp in exports:
            for rd in exp.definitions:
                self._definition(rd, defs, ports, params, signals, procs, def_by_name, region_of)
        for exp in exports:
            for ri in exp.instances:
                did = def_by_name.get(ri.definition_name)
                if did is None:
                    raise ModelIntegrityError(
                        f"instance {ri.path} references unknown definition {ri.definition_name}")
                iid = ids.instance_id(ri.path)
                _unique(insts, iid, Instance.model_construct(
                    id=iid, path=ri.path, name=ri.name,
                    parent_id=ids.instance_id(ri.parent_path) if ri.parent_path else None,
                    definition_id=did, definition_name=ri.definition_name,
                    parameter_values=dict(sorted(ri.parameter_values.items())),
                    is_top=ri.path in exp.top_paths, region_id=region_of(ri.location)), "instance")
                for pname, pval in sorted(ri.parameter_values.items()):
                    ipid = ids.instance_param_id(iid, pname)
                    _unique(iparams, ipid, InstanceParameter.model_construct(
                        id=ipid, instance_id=iid, name=pname, value=pval), "instance parameter")
        for iid, inst in insts.items():
            if inst.parent_id is not None and inst.parent_id not in insts:
                raise ModelIntegrityError(f"instance {iid} has missing parent {inst.parent_id}")

        # Endpoints must exist before connections (which reference them) and edges.
        try:
            eps = build_endpoints(exports, insts, ports, region_of)
        except ConnectivityError as exc:
            raise ModelIntegrityError(str(exc)) from exc

        for exp in exports:
            for ri in exp.instances:
                iid = ids.instance_id(ri.path)
                did = insts[iid].definition_id
                for rc in ri.connections:
                    cid = ids.connection_id(iid, rc.port_name)
                    pid = ids.port_id(did, rc.port_name)
                    port = ports.get(pid)
                    eid = None
                    if rc.expr is not None:
                        eid = ids.expression_id(cid)  # the tree root; built below
                    elif rc.expression_text is not None:  # interface bindings carry no tree
                        eid = ids.expression_id(cid)
                        _unique(exprs, eid, Expression.model_construct(
                            id=eid, kind="INTERFACE_REFERENCE", text=rc.expression_text,
                            region_id=region_of(rc.location), owner_id=cid, role="connection",
                            width=None, signed=False, op=None, const=None, endpoint_id=None,
                            index_lo=None, sel_width=None, count=None, implicit=False,
                            dependencies=()),
                            "expression")
                    pep = ids.endpoint_id(f"{ri.path}.{rc.port_name}")
                    _unique(conns, cid, PortConnection.model_construct(
                        id=cid, instance_id=iid, port_name=rc.port_name,
                        port_id=pid if port else None,
                        direction=port.direction if port else None,
                        port_endpoint_id=pep if pep in eps.endpoints else None,
                        expression_id=eid, implicit=bool(rc.implicit),
                        region_id=region_of(rc.location)), "port connection")

        try:
            ptrees: dict = {}
            tree_exprs, tree_ops = build_expressions(exports, eps, region_of, ptrees)
        except ConnectivityError as exc:
            raise ModelIntegrityError(str(exc)) from exc
        for k_, v_ in tree_exprs.items():
            _unique(exprs, k_, v_, "expression")
        isyntax: dict[str, InstanceSyntax] = {}
        for exp in exports:
            for ri in exp.instances:
                if ri.syntax is None:
                    continue
                iid = ids.instance_id(ri.path)
                sx = ri.syntax
                isyntax[iid] = InstanceSyntax(
                    id=iid, instance_id=iid, statement_region_id=region_of(sx.statement),
                    instances_in_statement=sx.instances_in_statement,
                    module_name_region_id=region_of(sx.module_name),
                    name_region_id=region_of(sx.name),
                    open_paren_region_id=region_of(sx.open_paren),
                    close_paren_region_id=region_of(sx.close_paren),
                    param_block_region_id=region_of(sx.param_block),
                    param_items=tuple(ParamSyntaxItem(
                        kind=p.kind, name=p.name, ordinal=p.ordinal,
                        item_region_id=region_of(p.item), open_region_id=region_of(p.open_paren),
                        close_region_id=region_of(p.close_paren)) for p in sx.param_items),
                    items=tuple(SyntaxItem(
                        kind=i_.kind, name=i_.name, ordinal=i_.ordinal,
                        item_region_id=region_of(i_.item), open_region_id=region_of(i_.open_paren),
                        close_region_id=region_of(i_.close_paren)) for i_ in sx.items))
        dsyntax: dict[str, DefinitionSyntax] = {}
        refs: dict[str, Reference] = {}
        ep_def = {e.path: (insts[e.instance_id].definition_id, e.name) for e in eps.endpoints.values()}
        for exp in exports:
            for rd in exp.definitions:
                did = def_by_name[rd.name]
                if rd.syntax is not None:
                    sx = rd.syntax
                    dsyntax[did] = DefinitionSyntax(
                        id=did, definition_id=did, header_region_id=region_of(sx.header),
                        name_region_id=region_of(sx.name), ports_style=sx.ports_style,
                        open_paren_region_id=region_of(sx.open_paren),
                        close_paren_region_id=region_of(sx.close_paren),
                        semi_region_id=region_of(sx.semi), endmodule_region_id=region_of(sx.endmodule),
                        begin_region_id=region_of(sx.begin), context=tuple(sx.context),
                        context_region_id=region_of(sx.context_at),
                        port_items=tuple(PortSyntaxItem(
                            name=p.name, ordinal=p.ordinal, item_region_id=region_of(p.item),
                            declarator_region_id=region_of(p.declarator),
                            comma_region_id=region_of(p.comma_after)) for p in sx.port_items),
                        declarations=tuple(DeclarationSyntax(
                            kind=d.kind, statement_region_id=region_of(d.statement),
                            declarators=tuple(DeclaratorSyntax(
                                name=x.name, region_id=region_of(x.location),
                                has_initializer=x.has_initializer) for x in d.declarators))
                            for d in sx.declarations),
                        has_uninstantiated_generate=sx.has_uninstantiated_generate)
                seen_ref: set[tuple[str, str | None]] = set()
                for n, r in enumerate(rd.references):
                    rid = region_of(r.location)
                    tgt = ep_def.get(r.endpoint_path)
                    if tgt is None and r.endpoint_path != "<unvisitable>":
                        continue  # a block-local variable: not an endpoint, never renamed/removed
                    if (r.endpoint_path, rid) in seen_ref:
                        continue
                    seen_ref.add((r.endpoint_path, rid))
                    key = f"ref:{did}/{len(seen_ref)}"
                    refs[key] = Reference.model_construct(
                        id=key, definition_id=did,
                        target_definition_id=tgt[0] if tgt else None,
                        target_name=tgt[1] if tgt else None, endpoint_path=r.endpoint_path,
                        region_id=rid, hierarchical=bool(tgt and tgt[0] != did))
        edges, const_eps, notes = build_edges(exports, eps, insts, region_of)
        all_eps = {**eps.endpoints, **const_eps}
        summaries = summarize(all_eps, edges)
        resolved = build_resolved_edges(all_eps, edges)

        diags = self._diagnostics(exports, region_of, files_by_path)
        for n in notes:
            diags.append(Diagnostic(
                id=ids.diagnostic_id(len(diags)), severity=Severity.NOTE,
                stage=DiagnosticStage.NORMALIZE, code=n.code, message=n.message,
                region_id=n.region_id))

        input_hash = hashlib.sha256(json.dumps({
            "tool": ctx.tool_version,
            **({"code": ctx.code} if ctx.code else {}),
            "frontends": {e.frontend: e.frontend_version for e in exports},
            "config": ctx.config,
            "files": sorted((f.rel_path, f.sha256) for f in files),
        }, sort_keys=True).encode()).hexdigest()

        compilation = Compilation(
            snapshot_id=f"snap-{input_hash[:16]}",
            status=SnapshotStatus.OK if all_ok else SnapshotStatus.FAILED,
            tool_version=ctx.tool_version,
            frontends={e.frontend: e.frontend_version for e in exports},
            input_hash=input_hash,
            created_at=ctx.created_at or datetime.now(UTC).isoformat(timespec="seconds"))
        project = Project(name=ctx.project_name, top=ctx.top, root_dir=ctx.root_dir,
                          manifest_sha256=ctx.manifest_sha256, config=ctx.config)

        def srt(d: dict[str, T]) -> tuple[T, ...]:
            return tuple(d[k] for k in sorted(d))

        return DesignModel(
            project=project, compilation=compilation,
            files=tuple(sorted(files, key=lambda f: f.id)), regions=srt(regions),
            definitions=srt(defs), ports=srt(ports), parameters=srt(params),
            instance_syntax=srt(isyntax), definition_syntax=srt(dsyntax), references=srt(refs),
            signals=srt(signals), processes=srt(procs), instances=srt(insts),
            expressions=srt(exprs), expression_operands=srt(tree_ops), process_trees=srt(ptrees),
            port_connections=srt(conns),
            data_types=srt(eps.data_types), instance_parameters=srt(iparams),
            endpoints=srt(all_eps), edges=tuple(edges), resolved_edges=tuple(resolved),
            endpoint_summaries=tuple(summaries),
            diagnostics=tuple(diags))

    # ------------------------------------------------------------------ pieces
    def _files(self, exports: list[FrontendExport], ctx: NormalizationContext) -> list[SourceFile]:
        out: dict[str, SourceFile] = {}
        root = ctx.root_dir.rstrip("/") + "/"
        for exp in exports:
            for rf in exp.files:
                if rf.path in out:
                    continue
                rel = rf.path[len(root):] if rf.path.startswith(root) else rf.path
                declared = rf.path in ctx.source_origins
                origin = (ctx.source_origins[rf.path] if declared
                          else SourceOrigin.INCLUDED_SOURCE)
                out[rf.path] = SourceFile(
                    id=ids.file_id(rel), path=rf.path, rel_path=rel,
                    language=ctx.source_languages.get(rf.path), sha256=rf.sha256,
                    size_bytes=rf.size_bytes, origin=origin,
                    writable=os.access(rf.path, os.W_OK),
                    bytes_match_compiler_text=rf.bytes_match_compiler_text)
        return list(out.values())

    def _definition(self, rd: RawDefinition, defs, ports, params, signals, procs, def_by_name,
                    region_of) -> None:
        did = ids.definition_id(rd.language.value, rd.library, rd.name)
        _unique(defs, did, Definition(
            id=did, name=rd.name, kind=(DefinitionKind.VHDL_ENTITY if rd.language == Language.VHDL and rd.kind == "module" else _DEF_KIND[rd.kind]), language=rd.language,
            library=rd.library, region_id=region_of(rd.location), elaborated=rd.elaborated,
            representative_instance=rd.representative_instance), "definition")
        def_by_name[rd.name] = did

        sig_names = {s.name for s in rd.signals}
        port_names = {p.name for p in rd.ports}
        for i, p in enumerate(rd.ports):
            pid = ids.port_id(did, p.name)
            _unique(ports, pid, Port(
                id=pid, definition_id=did, name=p.name, direction=PortDirection(p.direction),
                type_text=p.type_text, width=p.width, index=i,
                signal_id=ids.signal_id(did, p.signal_name)
                if p.signal_name and p.signal_name in sig_names else None,
                region_id=region_of(p.location)), "port")
        for p in rd.parameters:
            pid = ids.parameter_id(did, p.name)
            _unique(params, pid, Parameter(
                id=pid, definition_id=did, name=p.name, type_text=p.type_text, value=p.value,
                is_local=p.is_local, is_port=p.is_port, region_id=region_of(p.location)),
                "parameter")
        for s in rd.signals:
            sid = ids.signal_id(did, s.name)
            _unique(signals, sid, Signal(
                id=sid, definition_id=did, name=s.name, kind=SignalKind(s.kind),
                type_text=s.type_text, width=s.width,
                port_id=ids.port_id(did, s.port_name)
                if s.port_name and s.port_name in port_names else None,
                region_id=region_of(s.location)), "signal")
        for i, pr in enumerate(rd.processes):
            prid = ids.process_id(did, i)
            _unique(procs, prid, Process(
                id=prid, definition_id=did, kind=ProcessKind(pr.kind), index=i,
                region_id=region_of(pr.location)), "process")

    def _diagnostics(self, exports, region_of, files_by_path) -> list[Diagnostic]:
        out: list[Diagnostic] = []
        raw: list[RawDiagnostic] = [d for e in exports for d in e.diagnostics]
        for i, d in enumerate(raw):
            loc = d.location
            rid = region_of(loc)
            text = None
            if loc is not None and rid is None:
                text = f"{loc.file}:{loc.start_line}:{loc.start_col}"
            out.append(Diagnostic(
                id=ids.diagnostic_id(i), severity=Severity(d.severity),
                stage=DiagnosticStage(d.stage), code=d.code, message=d.message,
                region_id=rid, location_text=text))
        return out
