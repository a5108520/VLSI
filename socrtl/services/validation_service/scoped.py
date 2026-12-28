"""Sound local-scope fast validation for large SystemVerilog designs.

When a transformation edits only module(s) strictly inside a single non-top scope
instance ``S`` (e.g. ``flatten u_top.u_rogue.u_spu`` -> ``S = u_top.u_rogue``) with
no cross-boundary hierarchical references, validating the entire SoC (50k-200k+
instances) is redundant: nothing outside ``S`` or inside untouched child subtrees of
``S`` can change.

This module:
1. Proves whether local-scope validation is sound for ``(plan, base, project)``.
2. Generates exact port-interface SV stubs for untouched child modules directly
   instantiated under ``S`` (preferring the module's verbatim ANSI header from disk
   so parameterized widths, typedefs, and ranges stay 100% exact, with a synthesized
   port stub fallback for simple integral-port modules).
3. Compiles ONLY ``S``'s real files + package/interface files + the tiny stub file
   with ``--top <S.definition_name>`` and ``-G`` parameter overrides (``for_validation=True``).
4. Automatically falls back cleanly to full-chip validation if Slang reports any
   error that could be caused by scoping/stubbing (missing package/type/module/macro
   or error inside the stub file) so scoped validation NEVER produces a false failure.
5. Remaps the scoped ``DesignModel`` from ``<S.definition_name>...`` back to
   ``<S.path>...`` and projects ``base`` onto the exact same scope and stub boundary
   so ``verify``, ``diff_snapshots``, ``unexpected_changes``, and ``run_checks`` run
   with full soundness.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from socrtl.model.connectivity import build_resolved_edges, summarize
from socrtl.model.schema import (
    CheckFinding,
    Definition,
    DefinitionKind,
    DesignModel,
    EdgeKind,
    Endpoint,
    EndpointKind,
    Instance,
    Language,
    PortDirection,
    Severity,
    SnapshotStatus,
    SourceOrigin,
)
from socrtl.services.check_service import run_checks
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.interface_service import build_interface_groups
from socrtl.services.project_service import ResolvedProject
from socrtl.services.project_service.models import ResolvedSource
from socrtl.services.transformation_service.models import TransformationPlan

_STUB_FILENAME = "__socrtl_scoped_stubs__.sv"
_SV_LANGS = frozenset({Language.SYSTEMVERILOG, Language.VERILOG})
_MAX_REAL_FILES = 24

_LOCAL_EXPECTATIONS = frozenset({
    "hierarchy_flattened",
    "hierarchy_moved",
    "hierarchy_extracted",
    "connected",
    "disconnected",
    "reachable",
    "signal_added",
    "signal_removed",
    "signal_renamed",
    "port_added",
    "port_removed",
    "instance_added",
    "parameter_set",
    "connections_named",
    "free_edit",
})

# Expectations that may alter the edited module's external port list or instance interface,
# requiring the enclosing parent instance to be included in the validation scope.
_PORT_CHANGING_EXPECTATIONS = frozenset({
    "port_added",
    "port_removed",
    "free_edit",
    "hierarchy_moved",
    "parameter_set",
})

# Diagnostic codes / substrings that indicate a missing external symbol/file/package
# (potential scoping or stubbing artifact -> trigger clean fallback to full-chip compile).
_FALLBACK_DIAG_TOKENS = (
    "UnknownModule",
    "UnknownPackage",
    "UnknownClassOrPackage",
    "UndeclaredIdentifier",
    "UnknownSystemName",
    "NotAType",
    "CouldNotResolve",
    "MissingInclude",
    "UnknownMacro",
    "NoSuchFile",
    "CannotOpenFile",
    "DuplicateDefinition",
    "Redefinition",
    "InvalidParamOverride",
    "UnknownParam",
    "unknown module",
    "unknown package",
    "use of undeclared",
    "could not find",
    "cannot open include",
)

# Check IDs that inspect the internals of a module body (excluded for stubbed child instances).
_STUB_INTERNAL_CHECKS = frozenset({"CONN003", "CONN004", "CONN006", "CONN012"})

_SIMPLE_PARAM_VAL = re.compile(
    r"""^\s*(?:-?\d+|(?:\d+)?'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+|"[ -~]*")\s*$"""
)


@dataclass(frozen=True)
class ScopeSelection:
    scope_instance: Instance
    scope_def: Definition
    real_def_ids: frozenset[str]
    real_files: tuple[str, ...]        # rel_paths of real source files (in project order)
    created_files: tuple[str, ...]     # rel_paths of newly created SV files (extract_hierarchy)
    package_files: tuple[str, ...]     # rel_paths of SV package/interface files (in project order)
    stub_def_ids: frozenset[str]
    stub_def_names: frozenset[str]
    stub_texts: dict[str, str]         # def_name -> SV stub text
    param_overrides: dict[str, str]
    skipped_instances: int
    edited_rels: frozenset[str]
    flattened_inst_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ScopedCompileOutcome:
    """Result of attempting scoped validation compilation.

    ``fallback_reason`` is non-None when scoped compile could not prove soundness and the
    pipeline must fall back cleanly to full-chip validation.
    """

    fallback_reason: str | None = None
    base_scoped: DesignModel | None = None
    after_scoped: DesignModel | None = None
    raw_model: DesignModel | None = None
    elapsed_s: float = 0.0


def _sv_param_override(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or not _SIMPLE_PARAM_VAL.match(s):
        return None
    return s


def _file_id_of_def(d: Definition, regions: dict[str, Any]) -> str | None:
    if d.region_id is None:
        return None
    r = regions.get(d.region_id)
    return r.file_id if r is not None else None


def _ancestors(inst: Instance, inst_by_id: dict[str, Instance]) -> list[Instance]:
    chain: list[Instance] = []
    cur: Instance | None = inst
    while cur is not None:
        chain.append(cur)
        cur = inst_by_id.get(cur.parent_id) if cur.parent_id else None
    chain.reverse()
    return chain


def _lca(insts: list[Instance], inst_by_id: dict[str, Instance]) -> Instance | None:
    if not insts:
        return None
    chains = [_ancestors(i, inst_by_id) for i in insts]
    best: Instance | None = None
    for level in zip(*chains, strict=False):
        first = level[0]
        if all(x.id == first.id for x in level[1:]):
            best = first
        else:
            break
    return best


def _resolve_inst_from_path(path: str, inst_by_path: dict[str, Instance]) -> Instance | None:
    cur = path
    while cur:
        hit = inst_by_path.get(cur)
        if hit is not None:
            return hit
        if "." not in cur:
            break
        cur = cur.rsplit(".", 1)[0]
    return None


def _is_sv_source_rel(rel: str) -> bool:
    low = rel.lower()
    return low.endswith((".sv", ".v"))


def _build_stub_text(
    d: Definition,
    base: DesignModel,
    project: ResolvedProject,
    dsyntax_by_def: dict[str, Any],
    regions: dict[str, Any],
    files_by_id: dict[str, Any],
    ports_by_def: dict[str, list[Any]],
    params_by_def: dict[str, list[Any]],
    sub_insts_of_def: list[Instance],
    ep_by_path: dict[str, Endpoint],
) -> str | None:
    """Build an exact port-interface SV stub for untouched child module ``d``.

    Returns ``None`` if ``d`` cannot be stubbed soundly (e.g. interface ports, unpacked
    non-integral ports, macro-dependent header, or varying parameter-dependent port widths
    without a clean ANSI header).
    """
    d_ports = ports_by_def.get(d.id, [])
    # Never stub a module with interface ports (modports/members need the real interface binding)
    if any(p.direction == PortDirection.INTERFACE for p in d_ports):
        return None

    # Verify all port endpoints on instances under S are flat integral (not unpacked arrays/structs)
    # and check whether all instances under S share identical port widths/ranges.
    dt_by_id = {dt.id: dt for dt in base.data_types}
    uniform = True
    ref_sig: dict[str, tuple[str, int | None, int | None, int | None, bool]] = {}
    for inst in sub_insts_of_def:
        for p in d_ports:
            ep = ep_by_path.get(f"{inst.path}.{p.name}")
            if ep is None:
                return None
            if ep.unpacked:
                return None
            dt = dt_by_id.get(ep.data_type_id) if ep.data_type_id else None
            signed = bool(dt.signed) if dt is not None else False
            sig = (p.direction.value, ep.width, ep.msb, ep.lsb, signed)
            prev = ref_sig.get(p.name)
            if prev is None:
                ref_sig[p.name] = sig
            elif prev != sig:
                uniform = False

    out_assigns = [f"    assign {p.name} = '0;" for p in d_ports if p.direction == PortDirection.OUTPUT]
    body = ("\n" + "\n".join(out_assigns) + "\n") if out_assigns else "\n"

    # Method 1 (preferred): exact ANSI module header from original source file.
    # Preserves parameterized widths (`[W-1:0]`, `[N*W-1:0]`), package types, defaults, signedness.
    macro_stub: str | None = None   # header with macros: last resort, widths are verified after the compile
    ds = dsyntax_by_def.get(d.id)
    if (ds is not None and ds.ports_style == "ansi"
            and ds.header_region_id is not None and ds.semi_region_id is not None):
        hr = regions.get(ds.header_region_id)
        sr = regions.get(ds.semi_region_id)
        if hr is not None and sr is not None and hr.file_id == sr.file_id:
            sf = files_by_id.get(hr.file_id)
            if sf is not None and sf.origin != SourceOrigin.INCLUDED_SOURCE:
                p = Path(sf.rel_path)
                fpath = p if p.is_absolute() else project.root_dir.resolve() / sf.rel_path
                try:
                    raw = fpath.read_bytes()
                    header = raw[hr.start_byte:sr.end_byte].decode("utf-8", "replace").strip()
                except OSError:
                    header = ""
                if header and header.endswith(";"):
                    if "`" not in header:
                        return f"{header}{body}endmodule\n"
                    macro_stub = f"{header}{body}endmodule\n"

    # Method 2 (fallback): synthesize port stub when widths are uniform across all instances in S
    if not uniform:
        return macro_stub
    d_params = [p for p in params_by_def.get(d.id, []) if not p.is_local]
    param_decls: list[str] = []
    for p in d_params:
        if p.type_text == "type":
            return macro_stub
        val = _sv_param_override(p.value)
        if val is None:
            return macro_stub
        param_decls.append(f"parameter {p.name} = {val}")

    port_decls: list[str] = []
    for p in d_ports:
        direction, width, msb, lsb, signed = ref_sig[p.name]
        if width is None:
            return macro_stub
        sign_kw = " signed" if signed else ""
        if width > 1:
            if msb is not None and lsb is not None:
                rng = f" [{msb}:{lsb}]"
            else:
                rng = f" [{width - 1}:0]"
        else:
            rng = ""
        port_decls.append(f"    {direction} logic{sign_kw}{rng} {p.name}")

    p_hdr = f" #({', '.join(param_decls)})" if param_decls else ""
    if port_decls:
        ports_str = "(\n" + ",\n".join(port_decls) + "\n)"
    else:
        ports_str = "()"
    return f"module {d.name}{p_hdr} {ports_str};{body}endmodule\n"


def select_validation_scope(
    plan: TransformationPlan,
    base: DesignModel,
    project: ResolvedProject,
    *,
    min_instances: int = 50,
    why: list[str] | None = None,
) -> ScopeSelection | None:
    """Return a sound ``ScopeSelection`` for ``plan``, or ``None`` if full-chip validation is needed."""

    def no(reason: str) -> None:
        if why is not None:
            why.append(reason)

    if len(base.instances) < min_instances:
        return no("design has fewer than 50 instances")
    if not plan.expectations:
        return no("plan has nothing to verify")
    exp_kinds = {e["kind"] for e in plan.expectations}
    if not exp_kinds <= _LOCAL_EXPECTATIONS:
        return no("this kind of change needs the whole design")

    files_by_id = {f.id: f for f in base.files}
    files_by_rel = {f.rel_path: f for f in base.files}
    regions = {r.id: r for r in base.regions}
    defs_by_id = {d.id: d for d in base.definitions}
    defs_by_file: dict[str, list[Definition]] = {}
    for d in base.definitions:
        fid = _file_id_of_def(d, regions)
        if fid is not None:
            defs_by_file.setdefault(fid, []).append(d)

    created_rels = tuple(sorted({c.file for c in plan.creates}))
    created_set = set(created_rels)
    is_extract_only = exp_kinds == {"hierarchy_extracted"}

    manifest_rel: str | None = None
    try:
        manifest_rel = project.manifest_path.resolve().relative_to(project.root_dir.resolve()).as_posix()
    except ValueError:
        manifest_rel = None

    edited_rtl_rels: list[str] = []
    for rel in plan.files_affected:
        if rel in created_set:
            if not is_extract_only or not _is_sv_source_rel(rel):
                return no("a new file is created")
            continue
        if rel not in files_by_rel:
            # Allow project.yaml / filelist edits ONLY for hierarchy_extracted registering the created module
            if is_extract_only and (rel == manifest_rel or rel.endswith((".f", ".vf", ".list"))):
                continue
            return no("a changed file is not part of the compiled sources")
        sf = files_by_rel[rel]
        if sf.language not in _SV_LANGS or sf.origin == SourceOrigin.INCLUDED_SOURCE:
            return no("a changed file is VHDL or an included file")
        fdefs = defs_by_file.get(sf.id, [])
        if not fdefs:
            return no("a changed file defines no module")
        # Editing a package, interface, VHDL unit, or unelaborated definition requires full-chip validation
        if any(d.kind != DefinitionKind.SV_MODULE or not d.elaborated or d.language not in _SV_LANGS for d in fdefs):
            return no("a package, interface, VHDL or unelaborated unit changes")
        edited_rtl_rels.append(rel)

    if not edited_rtl_rels:
        return no("no RTL file changes")

    edited_defs: list[Definition] = []
    for rel in edited_rtl_rels:
        edited_defs.extend(defs_by_file[files_by_rel[rel].id])
    edited_def_ids = {d.id for d in edited_defs}

    inst_by_id = {i.id: i for i in base.instances}
    inst_by_path = {i.path: i for i in base.instances}
    by_def: dict[str, list[Instance]] = {}
    by_parent: dict[str | None, list[Instance]] = {}
    for i in base.instances:
        by_def.setdefault(i.definition_id, []).append(i)
        by_parent.setdefault(i.parent_id, []).append(i)

    # Determine all instances that MUST be inside scope S
    req_insts: list[Instance] = []
    port_changing = bool(exp_kinds & _PORT_CHANGING_EXPECTATIONS)
    port_changed_mods: set[str] = set()
    for e in plan.expectations:
        k = e["kind"]
        if k in ("port_added", "port_removed"):
            port_changed_mods.add(e["module"])
        elif k == "free_edit":
            port_changed_mods.update(d.name for d in edited_defs)

    for d in edited_defs:
        d_insts = by_def.get(d.id, [])
        if not d_insts:
            return no("an edited module has no instance")
        need_parent = d.name in port_changed_mods or ("hierarchy_moved" in exp_kinds and port_changing)
        for inst in d_insts:
            if need_parent:
                if inst.parent_id is None:
                    return no("the ports of the top module change")
                req_insts.append(inst_by_id[inst.parent_id])
            else:
                req_insts.append(inst)

    flattened_inst_ids: set[str] = set()
    param_set_inst_ids: set[str] = set()
    for e in plan.expectations:
        k = e["kind"]
        if k == "hierarchy_flattened":
            inst = inst_by_path.get(e["instance"])
            if inst is None or inst.parent_id is None:
                return no("the flattened instance is the top or unknown")
            flattened_inst_ids.add(inst.id)
            req_insts.append(inst_by_id[inst.parent_id])
        elif k == "parameter_set":
            inst = inst_by_path.get(e["instance"])
            if inst is None or inst.parent_id is None:
                return no("the parameterised instance is the top or unknown")
            param_set_inst_ids.add(inst.id)
            req_insts.append(inst_by_id[inst.parent_id])
        elif k == "hierarchy_moved":
            for fld in ("parent", "into"):
                inst = inst_by_path.get(e.get(fld, ""))
                if inst is not None:
                    req_insts.append(inst)
        elif k == "hierarchy_extracted":
            inst = inst_by_path.get(e.get("parent", ""))
            if inst is not None:
                req_insts.append(inst)
        elif k in ("connected", "disconnected"):
            inst = inst_by_path.get(e.get("instance", ""))
            if inst is not None and inst.parent_id is not None:
                req_insts.append(inst_by_id[inst.parent_id])
        elif k == "reachable":
            for fld in ("source", "destination"):
                inst = _resolve_inst_from_path(e.get(fld, ""), inst_by_path)
                if inst is not None:
                    req_insts.append(inst)
        elif k == "connections_named":
            for p in e.get("instances", ()):
                inst = inst_by_path.get(p)
                if inst is not None and inst.parent_id is not None:
                    req_insts.append(inst_by_id[inst.parent_id])

    S = _lca(req_insts, inst_by_id)
    if S is None or S.parent_id is None:
        # S IS the top module -> full-chip validation is already the minimal scope
        return no("the smallest common scope is the top module")
    s_def = defs_by_id.get(S.definition_id)
    if s_def is None or s_def.kind != DefinitionKind.SV_MODULE or s_def.language not in _SV_LANGS:
        return no("the scope is not a SystemVerilog module")
    # S's module must have a single instance (otherwise editing inside S affects siblings outside S)
    if len(by_def.get(S.definition_id, ())) != 1:
        return no("the scope module is instantiated more than once")

    s_prefix = S.path + "."

    def under_s(path: str) -> bool:
        return path == S.path or path.startswith(s_prefix)

    # Every instance of every edited module must be under S
    for did in edited_def_ids:
        if any(not under_s(i.path) for i in by_def.get(did, ())):
            return no("an edited module is also instantiated outside the scope")

    # Gather all instances strictly under S (and S itself)
    sub_insts: list[Instance] = []
    stack = [S]
    while stack:
        cur = stack.pop()
        sub_insts.append(cur)
        stack.extend(by_parent.get(cur.id, ()))
    sub_inst_ids = {i.id for i in sub_insts}
    sub_def_ids = {i.definition_id for i in sub_insts}

    # Soundness: no hierarchical references crossing S's boundary (nor unvisitable refs inside S)
    for r in base.references:
        if r.endpoint_path == "<unvisitable>" and r.definition_id in sub_def_ids:
            return no("a reference in the scope cannot be followed")
        if r.hierarchical:
            src_in = r.definition_id in sub_def_ids
            dst_in = under_s(r.endpoint_path)
            if src_in != dst_in:
                return no("a hierarchical reference crosses the scope boundary")

    # Extract -G parameter overrides for S's top elaboration (only for definitions inside S)
    params_by_def: dict[str, list[Any]] = {}
    for p in base.parameters:
        did = p.definition_id
        if did in sub_def_ids:
            lst = params_by_def.get(did)
            if lst is None:
                params_by_def[did] = [p]
            else:
                lst.append(p)
    param_overrides: dict[str, str] = {}
    for p in params_by_def.get(S.definition_id, ()):
        if p.is_local:
            continue
        if p.type_text == "type":
            if p.name in S.parameter_values and S.parameter_values[p.name] != p.value:
                return no("a type parameter of the scope is overridden")
            continue
        if p.name in S.parameter_values:
            val = _sv_param_override(S.parameter_values[p.name])
            if val is None:
                return no("a parameter value of the scope is not a simple literal")
            param_overrides[p.name] = val

    # Identify definitions inside S that MUST be compiled from real source:
    # 1. S itself, all edited definitions, and every container ancestor between them and S
    real_def_ids: set[str] = {S.definition_id, *edited_def_ids}
    for inst in req_insts:
        cur: Instance | None = inst
        while cur is not None and cur.id != S.id:
            real_def_ids.add(cur.definition_id)
            cur = inst_by_id.get(cur.parent_id) if cur.parent_id else None
    for did in list(edited_def_ids):
        for inst in by_def.get(did, ()):
            cur = inst
            while cur is not None and cur.id != S.id:
                real_def_ids.add(cur.definition_id)
                cur = inst_by_id.get(cur.parent_id) if cur.parent_id else None
    # For parameter_set, the target instance's definition must be compiled from real source
    for iid in param_set_inst_ids:
        real_def_ids.add(inst_by_id[iid].definition_id)

    # Also keep real any definition sharing a source file with a real definition
    def absorb_same_file_defs() -> set[str]:
        fids: set[str] = set()
        for did in list(real_def_ids):
            fid = _file_id_of_def(defs_by_id[did], regions)
            if fid is not None:
                fids.add(fid)
                for other in defs_by_file.get(fid, ()):
                    real_def_ids.add(other.id)
        return fids

    real_file_ids = absorb_same_file_defs()

    # Package files (always included so types/enums/functions/constants resolve)
    pkg_file_ids: set[str] = set()
    for d in base.definitions:
        if d.kind == DefinitionKind.SV_PACKAGE:
            fid = _file_id_of_def(d, regions)
            if fid is not None:
                pkg_file_ids.add(fid)
    # Any module sharing a file with a package is already compiled from that file
    for fid in pkg_file_ids:
        for other in defs_by_file.get(fid, ()):
            real_def_ids.add(other.id)

    ports_by_def: dict[str, list[Any]] = {}
    for p in base.ports:
        did = p.definition_id
        if did in sub_def_ids:
            lst = ports_by_def.get(did)
            if lst is None:
                ports_by_def[did] = [p]
            else:
                lst.append(p)
    dsyntax_by_def = {ds.definition_id: ds for ds in base.definition_syntax if ds.definition_id in sub_def_ids}
    ep_by_path: dict[str, Endpoint] = {}
    for e in base.endpoints:
        if e.instance_id in sub_inst_ids and e.kind != EndpointKind.CONSTANT:
            ep_by_path[e.path] = e
    bbox_names = set(project.blackbox_modules)

    # Iteratively discover boundary children of real instances and build stubs (or promote to real if unstubbable)
    stub_texts: dict[str, str] = {}
    stub_def_ids: set[str] = set()
    for _ in range(16):
        boundary_by_def: dict[str, list[Instance]] = {}
        kept_count = 0
        walk = [S]
        while walk:
            cur = walk.pop()
            kept_count += 1
            if cur.id in flattened_inst_ids:
                # Flattened instance X disappears; X's children become direct children of X's parent
                walk.extend(by_parent.get(cur.id, ()))
                continue
            if cur.definition_id in real_def_ids:
                for ch in by_parent.get(cur.id, ()):
                    walk.append(ch)
                continue
            # Boundary child instance!
            cd = defs_by_id.get(cur.definition_id)
            if cd is None:
                return no("a child module definition is unknown")
            if cd.kind == DefinitionKind.BLACKBOX and cd.name in bbox_names:
                continue  # Slang handles project.blackbox_modules natively
            if cd.language not in _SV_LANGS:
                return no("a child module is not SystemVerilog")  # mixed-language VHDL under S -> fall back to full
            if cd.kind == DefinitionKind.SV_INTERFACE:
                # Interfaces are never stubbed: promote to real
                real_def_ids.add(cd.id)
                real_file_ids = absorb_same_file_defs()
                boundary_by_def = {}
                break
            if cd.kind != DefinitionKind.SV_MODULE:
                return no("a child is not a plain module")
            boundary_by_def.setdefault(cd.id, []).append(cur)
        else:
            # Check all boundary defs for stubbing
            promoted = False
            stub_texts.clear()
            stub_def_ids.clear()
            for cdid, cinsts in sorted(boundary_by_def.items()):
                cd = defs_by_id[cdid]
                stext = _build_stub_text(
                    cd, base, project, dsyntax_by_def, regions, files_by_id,
                    ports_by_def, params_by_def, cinsts, ep_by_path,
                )
                if stext is not None:
                    stub_texts[cd.name] = stext
                    stub_def_ids.add(cdid)
                else:
                    # Cannot stub this child soundly -> promote it to real (within file budget)
                    real_def_ids.add(cdid)
                    real_file_ids = absorb_same_file_defs()
                    if len(real_file_ids) > _MAX_REAL_FILES:
                        return no("more than 24 source files would be needed (child modules cannot be stubbed)")
                    promoted = True
            if not promoted:
                break
            continue
        if len(real_file_ids) > _MAX_REAL_FILES:
            return no("more than 24 source files would be needed")
    else:
        return no("child stubs did not settle")

    # Verify all real definitions have SV source files and no VHDL crept in
    for did in real_def_ids:
        d = defs_by_id[did]
        if d.language not in _SV_LANGS:
            return no("a required definition is not SystemVerilog")

    skipped_instances = len(base.instances) - kept_count
    if skipped_instances < 10:
        return no("fewer than 10 instances would be skipped")

    # Order package files and real files in the exact order of project.sources
    real_rel_set = {files_by_id[fid].rel_path for fid in real_file_ids if fid in files_by_id}
    pkg_rel_set = {files_by_id[fid].rel_path for fid in pkg_file_ids if fid in files_by_id} - real_rel_set
    # Ensure every edited RTL file is included
    real_rel_set.update(edited_rtl_rels)

    ordered_pkg: list[str] = []
    ordered_real: list[str] = []
    seen_rels: set[str] = set()
    for s in project.sources:
        rel = project.rel(s.path)
        if rel in seen_rels:
            continue
        if rel in pkg_rel_set:
            ordered_pkg.append(rel)
            seen_rels.add(rel)
        elif rel in real_rel_set:
            ordered_real.append(rel)
            seen_rels.add(rel)
    for rel in sorted(real_rel_set - seen_rels):
        ordered_real.append(rel)

    return ScopeSelection(
        scope_instance=S,
        scope_def=s_def,
        real_def_ids=frozenset(real_def_ids),
        real_files=tuple(ordered_real),
        created_files=created_rels,
        package_files=tuple(ordered_pkg),
        stub_def_ids=frozenset(stub_def_ids),
        stub_def_names=frozenset(stub_texts),
        stub_texts=stub_texts,
        param_overrides=param_overrides,
        skipped_instances=skipped_instances,
        edited_rels=frozenset(edited_rtl_rels) | created_set,
        flattened_inst_ids=frozenset(flattened_inst_ids),
    )


def _should_fallback_on_diags(model: DesignModel, sel: ScopeSelection, stub_rel: str) -> str | None:
    """Return a fallback reason if any compile/elaborate error could be a scoping/stubbing artifact."""
    files_by_id = {f.id: f.rel_path for f in model.files}
    regions = {r.id: r for r in model.regions}
    errs = [d for d in model.diagnostics if d.severity in (Severity.ERROR, Severity.FATAL)]
    if not errs:
        return "scoped elaboration failed without error diagnostics"
    for d in errs:
        loc_rel = None
        if d.region_id is not None and d.region_id in regions:
            loc_rel = files_by_id.get(regions[d.region_id].file_id)
        if loc_rel == stub_rel:
            return f"error inside generated stub ({d.message[:120]})"
        if loc_rel is not None and loc_rel not in sel.edited_rels:
            return f"error in unedited file {loc_rel} ({d.message[:120]})"
        code = d.code or ""
        msg = d.message or ""
        for tok in _FALLBACK_DIAG_TOKENS:
            if tok in code or tok in msg:
                return f"missing external symbol/type/dependency ({code}: {msg[:120]})"
    return None


def _stub_mismatch(raw: DesignModel, base: DesignModel, stub_names: frozenset[str]) -> str | None:
    """A reason when a stubbed module got a port shape that the full design does not have."""
    def shapes(m: DesignModel) -> dict[tuple[str, str], set[tuple[Any, ...]]]:
        name = {d.id: d.name for d in m.definitions}
        of_inst = {i.id: name.get(i.definition_id) for i in m.instances}
        out: dict[tuple[str, str], set[tuple[Any, ...]]] = {}
        for e in m.endpoints:
            mod = of_inst.get(e.instance_id)
            if mod in stub_names and e.kind == EndpointKind.PORT:
                out.setdefault((mod, e.name), set()).add((e.direction, e.width, e.msb, e.lsb))
        return out

    full = shapes(base)
    for (mod, port), got in shapes(raw).items():
        if not got <= full.get((mod, port), set()):
            return f"stub of {mod} does not match the design at port {port}"
    return None


# ------------------------------------------------------------------ model remapping & projection
def _remap_path(p: str, old: str, new: str) -> str:
    if p == old:
        return new
    if p.startswith(old + "."):
        return new + p[len(old):]
    return p


def _remap_id(oid: str, old: str, new: str) -> str:
    for pfx in ("ep:const:inst:", "inst:", "ep:"):
        if oid.startswith(pfx):
            rest = oid[len(pfx):]
            if rest == old or rest.startswith(old + ".") or rest.startswith(old + "/"):
                return pfx + new + rest[len(old):]
            return oid
    return oid


def _remap_opt_id(oid: str | None, old: str, new: str) -> str | None:
    return None if oid is None else _remap_id(oid, old, new)


def _remap_scoped_model(
    m: DesignModel,
    old_root: str,
    new_root: str,
    stub_def_names: frozenset[str],
    stub_rel: str,
    project: ResolvedProject,
    expect_modules: set[str],
) -> DesignModel:
    """Remap a scoped compile model from ``old_root`` to ``new_root``, run checks with the
    remapped hierarchical paths (so finding fingerprints match ``base``), and strip internal
    stub bodies so ``a_scoped`` and ``b_scoped`` share an exact boundary."""
    insts = tuple(
        i.model_copy(update={
            "id": _remap_id(i.id, old_root, new_root),
            "path": _remap_path(i.path, old_root, new_root),
            "parent_id": _remap_opt_id(i.parent_id, old_root, new_root),
            "is_top": _remap_path(i.path, old_root, new_root) == new_root,
        })
        for i in m.instances
    )
    inst_by_id = {i.id: i for i in insts}
    stub_inst_ids = {i.id for i in insts if i.definition_name in stub_def_names}
    stub_inst_paths = {i.path for i in insts if i.id in stub_inst_ids}

    iparams = tuple(
        ip.model_copy(update={
            "id": _remap_id(ip.id, old_root, new_root),
            "instance_id": _remap_id(ip.instance_id, old_root, new_root),
        })
        for ip in m.instance_parameters
    )
    isyntax = tuple(
        sx.model_copy(update={
            "id": _remap_id(sx.id, old_root, new_root),
            "instance_id": _remap_id(sx.instance_id, old_root, new_root),
        })
        for sx in m.instance_syntax
    )
    eps_all = tuple(
        e.model_copy(update={
            "id": _remap_id(e.id, old_root, new_root),
            "instance_id": _remap_id(e.instance_id, old_root, new_root),
            "path": _remap_path(e.path, old_root, new_root) if e.kind != EndpointKind.CONSTANT else e.path,
        })
        for e in m.endpoints
    )
    conns = tuple(
        c.model_copy(update={
            "id": _remap_id(c.id, old_root, new_root),
            "instance_id": _remap_id(c.instance_id, old_root, new_root),
            "port_endpoint_id": _remap_opt_id(c.port_endpoint_id, old_root, new_root),
            "expression_id": _remap_opt_id(c.expression_id, old_root, new_root),
        })
        for c in m.port_connections
    )
    exprs = tuple(
        x.model_copy(update={
            "id": _remap_id(x.id, old_root, new_root),
            "owner_id": _remap_opt_id(x.owner_id, old_root, new_root),
            "endpoint_id": _remap_opt_id(x.endpoint_id, old_root, new_root),
        })
        for x in m.expressions
    )
    expr_ops = tuple(
        o.model_copy(update={
            "id": _remap_id(o.id, old_root, new_root),
            "expression_id": _remap_id(o.expression_id, old_root, new_root),
            "operand_id": _remap_id(o.operand_id, old_root, new_root),
        })
        for o in m.expression_operands
    )
    edges_all = tuple(
        e.model_copy(update={
            "source_id": _remap_id(e.source_id, old_root, new_root),
            "target_id": _remap_id(e.target_id, old_root, new_root),
            "binding_id": _remap_opt_id(e.binding_id, old_root, new_root),
        })
        for e in m.edges
    )

    ep_dict_full = {e.id: e for e in eps_all}
    summaries_full = tuple(summarize(ep_dict_full, list(edges_all)))
    resolved_full = tuple(build_resolved_edges(ep_dict_full, list(edges_all)))

    # Run interfaces + design checks on the remapped model BEFORE stripping stub output drivers
    # so CONN003 does not fire on stubbed outputs and all finding fingerprints use full SoC paths.
    remapped_for_checks = m.model_copy(update={
        "instances": insts,
        "instance_parameters": iparams,
        "instance_syntax": isyntax,
        "endpoints": eps_all,
        "port_connections": conns,
        "expressions": exprs,
        "expression_operands": expr_ops,
        "edges": edges_all,
        "resolved_edges": resolved_full,
        "endpoint_summaries": summaries_full,
    })
    from socrtl.services.ip_service.manifest import load_manifest

    manifest_decls = [
        d for p, _ in project.ip_manifests
        for d in load_manifest(p, check_files=False).interface_declarations()
    ]
    igroups, _ = build_interface_groups(remapped_for_checks, list(project.interfaces), manifest_decls)
    remapped_for_checks = remapped_for_checks.model_copy(update={"interface_groups": igroups})
    raw_findings = run_checks(remapped_for_checks)
    kept_findings = tuple(
        f for f in raw_findings
        if not (f.check_id in _STUB_INTERNAL_CHECKS and f.instance_path in stub_inst_paths)
        and not (f.check_id.startswith("IF") and f.instance_path == new_root)
    )

    # Strip internal endpoints/edges of stubbed child instances so they match base projection
    # (keep PORT endpoints and external port-connection CONSTANT endpoints, drop internal stub nets/assign constants)
    def _is_stub_internal_ep(e: Endpoint) -> bool:
        if e.instance_id not in stub_inst_ids:
            return False
        if e.kind == EndpointKind.PORT:
            return False
        if e.kind == EndpointKind.CONSTANT and "/conn:" in e.id:
            return False
        return True

    kept_eps = tuple(e for e in eps_all if not _is_stub_internal_ep(e))
    kept_ep_dict = {e.id: e for e in kept_eps}

    def _is_stub_internal_edge(e) -> bool:
        s_ep = kept_ep_dict.get(e.source_id)
        t_ep = kept_ep_dict.get(e.target_id)
        if s_ep is None or t_ep is None:
            return True
        if s_ep.instance_id in stub_inst_ids or t_ep.instance_id in stub_inst_ids:
            # Keep only external port-connection edges (PORT_BINDING or CONSTANT_DRIVE via /conn:)
            if e.binding_id and "/conn:" in e.binding_id:
                owner = e.binding_id.split("/")[0]
                if owner in stub_inst_ids:
                    return False
            return True
        return False

    kept_edges = tuple(e for e in edges_all if not _is_stub_internal_edge(e))
    kept_summaries = tuple(summarize(kept_ep_dict, list(kept_edges)))
    kept_resolved = tuple(build_resolved_edges(kept_ep_dict, list(kept_edges)))

    # Keep only instantiated definitions (plus any expectation-referenced module), strip stub signals/params
    inst_def_ids = {i.definition_id for i in insts}
    kept_defs = tuple(
        d for d in m.definitions
        if d.id in inst_def_ids or d.name in expect_modules
    )
    kept_def_ids = {d.id for d in kept_defs}
    stub_def_ids = {d.id for d in kept_defs if d.name in stub_def_names}

    kept_ports = tuple(p for p in m.ports if p.definition_id in kept_def_ids)
    kept_signals = tuple(
        s for s in m.signals
        if s.definition_id in kept_def_ids and s.definition_id not in stub_def_ids
    )
    kept_params = tuple(
        p for p in m.parameters
        if p.definition_id in kept_def_ids and p.definition_id not in stub_def_ids
    )
    kept_files = tuple(f for f in m.files if f.rel_path != stub_rel)

    # For stubbed instances, normalize parameter_values empty (untouched boundary children)
    final_insts = tuple(
        i.model_copy(update={"parameter_values": {}}) if i.id in stub_inst_ids else i
        for i in insts
    )
    del inst_by_id
    return remapped_for_checks.model_copy(update={
        "files": kept_files,
        "definitions": kept_defs,
        "ports": kept_ports,
        "signals": kept_signals,
        "parameters": kept_params,
        "instances": final_insts,
        "endpoints": kept_eps,
        "edges": kept_edges,
        "resolved_edges": kept_resolved,
        "endpoint_summaries": kept_summaries,
        "check_findings": kept_findings,
    })


def _project_base_model(
    base: DesignModel,
    sel: ScopeSelection,
    b_scoped: DesignModel,
    plan: TransformationPlan,
    expect_modules: set[str],
) -> DesignModel:
    """Project ``base`` onto the exact same scope ``S`` and stub boundary as ``b_scoped``."""
    S = sel.scope_instance
    by_parent: dict[str | None, list[Instance]] = {}
    for i in base.instances:
        by_parent.setdefault(i.parent_id, []).append(i)

    # Walk from S down to (and including) stubbed boundary children; drop descendants of stubbed children
    kept_insts: list[Instance] = []
    stub_inst_ids: set[str] = set()
    walk = [S]
    while walk:
        cur = walk.pop()
        if cur.id == S.id:
            kept_insts.append(cur.model_copy(update={"parent_id": None, "is_top": True}))
            walk.extend(by_parent.get(cur.id, ()))
        elif cur.id in sel.flattened_inst_ids:
            kept_insts.append(cur)
            walk.extend(by_parent.get(cur.id, ()))
        elif cur.definition_name in sel.stub_def_names:
            stub_inst_ids.add(cur.id)
            kept_insts.append(cur.model_copy(update={"parameter_values": {}}))
            # Do NOT descend inside stubbed child
        else:
            kept_insts.append(cur)
            walk.extend(by_parent.get(cur.id, ()))

    kept_insts.sort(key=lambda i: i.id)
    kept_inst_ids = {i.id for i in kept_insts}
    kept_inst_paths = {i.path for i in kept_insts}
    stub_inst_paths = {i.path for i in kept_insts if i.id in stub_inst_ids}

    # Endpoints: keep endpoints of kept instances, except internal non-port endpoints of stubbed children
    kept_eps = tuple(
        e for e in base.endpoints
        if e.instance_id in kept_inst_ids
        and not (
            e.instance_id in stub_inst_ids
            and e.kind != EndpointKind.PORT
            and not (e.kind == EndpointKind.CONSTANT and "/conn:" in e.id)
        )
    )
    kept_ep_dict = {e.id: e for e in kept_eps}

    # Port connections: only for strict descendants of S (S itself is top in scoped compile)
    kept_conns = tuple(
        c for c in base.port_connections
        if c.instance_id in kept_inst_ids and c.instance_id != S.id
    )
    needed_expr_ids = {c.expression_id for c in kept_conns if c.expression_id}
    kept_exprs = tuple(x for x in base.expressions if x.id in needed_expr_ids)

    # Edges: keep edges whose endpoints are in kept_ep_dict, excluding stub-internal edges
    def _keep_edge(e) -> bool:
        s_ep = kept_ep_dict.get(e.source_id)
        t_ep = kept_ep_dict.get(e.target_id)
        if s_ep is None or t_ep is None:
            return False
        if s_ep.instance_id in stub_inst_ids or t_ep.instance_id in stub_inst_ids:
            if e.binding_id and "/conn:" in e.binding_id:
                owner = e.binding_id.split("/")[0]
                if owner in stub_inst_ids:
                    return True
            return False
        return True

    kept_edges = tuple(e for e in base.edges if _keep_edge(e))
    kept_summaries = tuple(summarize(kept_ep_dict, list(kept_edges)))
    kept_resolved = tuple(build_resolved_edges(kept_ep_dict, list(kept_edges)))

    # Definitions / ports / signals / parameters matching b_scoped's boundary rules
    inst_def_ids = {i.definition_id for i in kept_insts}
    kept_defs = tuple(
        d for d in base.definitions
        if d.id in inst_def_ids or d.name in expect_modules
    )
    kept_def_ids = {d.id for d in kept_defs}
    stub_def_ids = {d.id for d in kept_defs if d.name in sel.stub_def_names}

    kept_ports = tuple(p for p in base.ports if p.definition_id in kept_def_ids)
    kept_signals = tuple(
        s for s in base.signals
        if s.definition_id in kept_def_ids and s.definition_id not in stub_def_ids
    )
    kept_params = tuple(
        p for p in base.parameters
        if p.definition_id in kept_def_ids and p.definition_id not in stub_def_ids
    )

    # Files: match the real files present in b_scoped (plus any edited files)
    b_rels = {f.rel_path for f in b_scoped.files} | set(plan.files_affected)
    kept_files = tuple(f for f in base.files if f.rel_path in b_rels)

    # Findings: keep findings belonging to kept instances, excluding:
    # - findings strictly inside stubbed child bodies
    # - parent-side port-binding findings on S itself (S has no parent in scoped compile)
    # - IF findings anchored to S itself (boundary links to S's parent are outside scope)
    s_parent_conn_checks = frozenset({"CONN001", "CONN002", "CONN005", "CONN006", "CONN007", "CONN008", "CONN011"})
    kept_findings: list[CheckFinding] = []
    for f in base.check_findings:
        ip = f.instance_path
        if ip is None or ip not in kept_inst_paths:
            continue
        if f.check_id in _STUB_INTERNAL_CHECKS and ip in stub_inst_paths:
            continue
        if ip == S.path and (f.check_id in s_parent_conn_checks or f.check_id.startswith("IF")):
            continue
        kept_findings.append(f)

    return base.model_copy(update={
        "files": kept_files,
        "definitions": kept_defs,
        "ports": kept_ports,
        "signals": kept_signals,
        "parameters": kept_params,
        "instances": tuple(kept_insts),
        "endpoints": kept_eps,
        "port_connections": kept_conns,
        "expressions": kept_exprs,
        "edges": kept_edges,
        "resolved_edges": kept_resolved,
        "endpoint_summaries": kept_summaries,
        "check_findings": tuple(kept_findings),
    })


def run_scoped_compile(
    sel: ScopeSelection,
    plan: TransformationPlan,
    base: DesignModel,
    ws_project: ResolvedProject,
    ws_root: Path,
    source_root: Path | None,
    *,
    need_instance_syntax: bool = False,
    progress=None,
) -> ScopedCompileOutcome:
    """Compile and remap the local scope ``sel``. Returns ``fallback_reason`` if fallback is needed."""
    say = progress or (lambda _m: None)
    t0 = time.perf_counter()

    # Write synthetic stub file inside the temporary workspace directory (never touches original repo)
    stub_path = ws_root / _STUB_FILENAME
    stub_body = (
        "// Auto-generated by SoC Builder fast local-scope validation (untouched child interfaces).\n"
        + "\n".join(sel.stub_texts[k] for k in sorted(sel.stub_texts))
    )
    stub_path.write_text(stub_body, encoding="utf-8", newline="\n")

    try:
        # Build minimal source list: packages + real files + newly created files + stubs
        ws_by_rel = {ws_project.rel(s.path): s for s in ws_project.sources}
        scoped_sources: list[ResolvedSource] = []
        added_rels: set[str] = set()
        for rel in (*sel.package_files, *sel.real_files, *sel.created_files):
            if rel in added_rels:
                continue
            added_rels.add(rel)
            if rel in ws_by_rel:
                scoped_sources.append(ws_by_rel[rel])
            else:
                lang = Language.VERILOG if rel.lower().endswith(".v") else Language.SYSTEMVERILOG
                scoped_sources.append(ResolvedSource(path=ws_root / rel, language=lang))
        if sel.stub_texts:
            scoped_sources.append(ResolvedSource(path=stub_path, language=Language.SYSTEMVERILOG))

        data = {name: getattr(ws_project, name) for name in type(ws_project).model_fields}
        data.update({
            "top": sel.scope_def.name,
            "sources": tuple(scoped_sources),
            "parameters": dict(sel.param_overrides),
        })
        scoped_proj = type(ws_project).model_construct(**data)

        say(f"fast local-scope compile of {sel.scope_instance.path} ({sel.scope_def.name}): "
            f"{len(scoped_sources)} file(s), {len(sel.stub_texts)} child stub(s), "
            f"skipping {sel.skipped_instances} untouched instance(s) ...")
        outcome = CompilationManager(None).compile_project(
            scoped_proj,
            progress=say,
            persist=False,
            source_root=source_root,
            for_validation=True,
            need_instance_syntax=need_instance_syntax,
            run_interfaces=False,  # re-run after path remapping so fingerprints match full SoC paths
        )
        raw_model = outcome.model
        if raw_model.compilation.status != SnapshotStatus.OK:
            reason = _should_fallback_on_diags(raw_model, sel, _STUB_FILENAME)
            if reason is not None:
                return ScopedCompileOutcome(fallback_reason=reason, elapsed_s=time.perf_counter() - t0)
            return ScopedCompileOutcome(raw_model=raw_model, elapsed_s=time.perf_counter() - t0)

        mismatch = _stub_mismatch(raw_model, base, sel.stub_def_names)
        if mismatch is not None:
            return ScopedCompileOutcome(fallback_reason=mismatch, elapsed_s=time.perf_counter() - t0)

        expect_modules = {
            str(e[k]) for e in plan.expectations for k in ("module",) if e.get(k)
        }
        b_scoped = _remap_scoped_model(
            raw_model,
            old_root=sel.scope_def.name,
            new_root=sel.scope_instance.path,
            stub_def_names=sel.stub_def_names,
            stub_rel=_STUB_FILENAME,
            project=ws_project,
            expect_modules=expect_modules,
        )
        a_scoped = _project_base_model(base, sel, b_scoped, plan, expect_modules)
        return ScopedCompileOutcome(
            base_scoped=a_scoped,
            after_scoped=b_scoped,
            raw_model=raw_model,
            elapsed_s=time.perf_counter() - t0,
        )
    finally:
        try:
            stub_path.unlink(missing_ok=True)
        except OSError:
            pass
