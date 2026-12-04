"""remove_ip: delete one instance (and its subtree) after a dependency analysis.

Every object the removal touches is classified:

  REQUIRES_REVIEW  something outside still depends on it (loads of its outputs, a parent output
                   port it drives, a hierarchical reference into it): the plan is REJECTED and
                   the dependents are listed - nothing is guessed or silently cut
  SAFE_TO_REMOVE   nothing else uses it (a net that only fed this instance, a module / source
                   file no other instance needs)
  KEEP             still used elsewhere

Only the instance statement is deleted by default. With ``remove_sources`` the source files that
become unused (SAFE_TO_REMOVE) are also unlisted from project.yaml; files are never deleted
from disk, and a file that still defines a needed module is never unlisted.
"""

from __future__ import annotations

from pathlib import Path

from socrtl.model.schema import EdgeLayer, EndpointKind, PortDirection

from .context import PlanContext
from .models import RemoveIP
from .projectfile import ProjectFileError, remove_manifest_edits, remove_sources_edits
from .textutil import line_end, line_start, only_ws_before, rest_of_line_is_trivia


def _classify(ctx: PlanContext, inst, sub_ids: set[str], under) -> tuple[list[dict], list[str]]:
    """-> (classification entries, REQUIRES_REVIEW messages)."""
    eps = ctx.ep_by_id
    hedges = [e for e in ctx.model.edges if e.layer == EdgeLayer.HIERARCHICAL]
    entries: list[dict] = []
    review: list[str] = []

    def inside(ep_id: str) -> bool:
        return under(eps[ep_id].path)

    # ---- what the subtree drives outside it
    driven = {}
    for e in hedges:
        if inside(e.source_id) and not inside(e.target_id):
            driven.setdefault(e.target_id, []).append(eps[e.source_id].path)
    for tid, srcs in sorted(driven.items(), key=lambda kv: eps[kv[0]].path):
        t = eps[tid]
        loads = sorted({eps[e.target_id].path for e in hedges if e.source_id == tid and not inside(e.target_id)})
        if t.kind == EndpointKind.PORT and t.direction in (PortDirection.OUTPUT, PortDirection.INOUT):
            msg = f"{t.path} is an output port of its module and is driven by {', '.join(sorted(set(srcs)))}"
            entries.append({"object": t.path, "classification": "REQUIRES_REVIEW", "reason": msg})
            review.append(msg)
        elif loads:
            msg = f"{t.path} (driven by {', '.join(sorted(set(srcs)))}) still feeds {', '.join(loads[:4])}"
            entries.append({"object": t.path, "classification": "REQUIRES_REVIEW", "reason": msg})
            review.append(msg)
        else:
            entries.append({"object": t.path, "classification": "SAFE_TO_REMOVE",
                            "reason": "driven only by the removed instance and read by nothing"})
    # ---- what feeds the subtree from outside
    fed: dict[str, int] = {}
    for e in hedges:
        if inside(e.target_id) and not inside(e.source_id):
            fed[e.source_id] = fed.get(e.source_id, 0) + 1
    for sid in sorted(fed, key=lambda i: eps[i].path):
        s = eps[sid]
        if s.kind == EndpointKind.CONSTANT:
            continue
        other = [e for e in hedges if e.source_id == sid and not inside(e.target_id)]
        if s.kind == EndpointKind.PORT or other:
            entries.append({"object": s.path, "classification": "KEEP",
                            "reason": "a port of its module" if s.kind == EndpointKind.PORT else
                            f"still read by {len(other)} other load(s)"})
        else:
            entries.append({"object": s.path, "classification": "SAFE_TO_REMOVE",
                            "reason": "only fed the removed instance: it becomes unused (left in place; "
                                      "remove it with remove_signal if you want)"})
    # ---- references from outside into the subtree
    defs_in = {i.definition_id for i in ctx.model.instances if i.id in sub_ids}
    for r in ctx.model.references:
        if r.hierarchical and under(r.endpoint_path) and r.definition_id not in defs_in:
            msg = f"{r.endpoint_path} is referenced hierarchically from module {ctx.def_by_id[r.definition_id].name}"
            entries.append({"object": r.endpoint_path, "classification": "REQUIRES_REVIEW", "reason": msg})
            review.append(msg)
    return entries, review


def _def_files(ctx: PlanContext, def_id: str) -> str | None:
    ds = ctx.dsyntax.get(def_id)
    rid = ds.header_region_id if ds else None
    if rid is None:
        return None
    return ctx.files[ctx.regions[rid].file_id].rel_path


def module_usage(ctx: PlanContext, sub, sub_ids: set[str]) -> tuple[list[str], list[str], list[dict]]:
    """Modules that no instance outside ``sub`` needs, the source files that define ONLY such modules,
    and the classification entries describing both."""
    entries: list[dict] = []
    gone_defs: list[str] = []
    unused_files: dict[str, list[str]] = {}
    for did in sorted({i.definition_id for i in sub}):
        d = ctx.def_by_id[did]
        remaining = [i for i in ctx.model.instances if i.definition_id == did and i.id not in sub_ids]
        if remaining:
            entries.append({"object": d.name, "classification": "KEEP",
                            "reason": f"still instantiated {len(remaining)} time(s) elsewhere"})
        else:
            gone_defs.append(d.name)
            f = _def_files(ctx, did)
            entries.append({"object": d.name, "classification": "SAFE_TO_REMOVE",
                            "reason": "no other instance remains: the module becomes unused"})
            if f:
                unused_files.setdefault(f, []).append(d.name)
    # a file is unused only if EVERY elaborated module defined in it becomes unused
    defs_in_file: dict[str, set[str]] = {}
    for d in ctx.model.definitions:
        f = _def_files(ctx, d.id)
        if f and d.elaborated:
            defs_in_file.setdefault(f, set()).add(d.name)
    removable_files = sorted(f for f, names in unused_files.items() if defs_in_file.get(f, set()) <= set(gone_defs))
    for f in sorted(unused_files):
        ok = f in removable_files
        entries.append({"object": f, "classification": "SAFE_TO_REMOVE" if ok else "KEEP",
                        "reason": "defines only modules that become unused" if ok
                        else "also defines modules that are still needed"})

    return gone_defs, removable_files, entries


def plan_remove_ip(ctx: PlanContext, op: RemoveIP) -> None:
    inst = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", inst is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert inst is not None
    ctx.check("instance-not-top", f"{op.instance} is not the top", inst.parent_id is not None,
              "the top module cannot be removed")
    ctx.check("instance-plain", f"{op.instance} is not in a generate/array scope", "[" not in op.instance,
              "instances inside generate blocks or arrays cannot be removed")
    parent = ctx.inst_by_id[inst.parent_id]  # type: ignore[index]
    pdef = ctx.definition(ctx.def_by_id[parent.definition_id].name)
    n = len(ctx.instances_of(pdef))
    ctx.check("parent-single-instance", f"module '{pdef.name}' of {parent.path} has one instance", n == 1,
              f"module '{pdef.name}' is instantiated {n} times: the removal would apply to all of them")
    ctx.editable(pdef.id, f"module '{pdef.name}'")
    sx = ctx.instance_syntax(inst)
    ctx.check("one-instance-per-statement", f"{op.instance} has its own instantiation statement",
              sx.instances_in_statement == 1,
              "the statement declares several instances (`m a(), b();`): splitting it is not supported")
    ctx.editable(inst.id, f"instance '{op.instance}'")

    prefix = inst.path

    def under(path: str) -> bool:
        if path.startswith("const["):
            path = path.rsplit("@", 1)[-1]
        return path == prefix or path.startswith(prefix + ".")

    sub = [i for i in ctx.model.instances if under(i.path)]
    sub_ids = {i.id for i in sub}
    entries, review = _classify(ctx, inst, sub_ids, under)
    if review:
        ctx.check("no-dependents", "nothing outside depends on the instance", False,
                  "REQUIRES_REVIEW: " + "; ".join(review[:4]) + (f" (+{len(review) - 4} more)" if len(review) > 4 else ""))

    gone_defs, removable_files, usage = module_usage(ctx, sub, sub_ids)
    entries.extend(usage)

    # ---- the instance statement
    ctx.editable(sx.statement_region_id, f"the instantiation of {op.instance}")
    rel, s, e = ctx.span(sx.statement_region_id, "the instantiation statement")
    data = ctx.read(rel)
    if only_ws_before(data, s) and rest_of_line_is_trivia(data, e):
        a, b = line_start(data, s), line_end(data, e)
        b = b + (2 if data[b:b + 2] == b"\r\n" else 1 if data[b:b + 1] == b"\n" else 0)
        # a blank line that only separated this instance from the code below (or from `endmodule`) goes with it,
        # so that removing what add_ip inserted restores the file exactly
        if a > 0:
            pa = line_start(data, a - 1)
            nxt = data[b:].lstrip(b" \t")
            if data[pa:a].strip() == b"" and (not nxt or nxt.startswith((b"\r", b"\n", b"endmodule"))):
                a = pa
    else:
        a, b = s, e + (1 if data[e:e + 1] == b" " else 0)
    ctx.add_edit(rel, a, b, "", f"remove instance {op.instance}")

    # ---- unlist sources (optional)
    removed_sources: list[str] = []
    removed_manifests: list[str] = []
    if op.remove_sources:
        ctx.check("sources-removable", "some source files become unused", bool(removable_files),
                  "no source file becomes unused (other modules in the files are still needed)")
        mp = getattr(ctx.project, "manifest_path", None)
        ctx.check("project-known", "the project manifest is available", mp is not None,
                  "remove_sources needs the project: pass project= to the engine")
        assert mp is not None
        root = ctx.tree_path("").resolve()
        try:
            mrel = Path(mp).resolve().relative_to(root).as_posix()
        except ValueError:
            mrel = None
        ctx.check("project-inside", "project.yaml is inside the project root", mrel is not None, "it cannot be edited")
        assert mrel is not None
        text = ctx.read(mrel).decode("utf-8")
        from socrtl.source.patch_engine import sha256_bytes
        ctx.check("project-manifest-fresh", "project.yaml is unchanged since the compile",
                  sha256_bytes(ctx.read(mrel)) == ctx.model.project.manifest_sha256,
                  "project.yaml changed after the last compile: recompile first")
        want = {(root / f).resolve() for f in removable_files}

        def is_removed(v: str) -> bool:
            p = Path(v)
            return (p if p.is_absolute() else root / p).resolve() in want

        try:
            spans = remove_sources_edits(text, is_removed)
            mods = [(p, h) for p, h in getattr(ctx.project, "ip_manifests", ())]
            from socrtl.services.ip_service.manifest import load_manifest
            gone_manifest_paths = set()
            for p, _ in mods:
                try:
                    if load_manifest(p, check_files=False).manifest.module in gone_defs:
                        gone_manifest_paths.add(Path(p).resolve())
                except Exception:  # noqa: BLE001 - an unreadable manifest is simply not touched
                    continue

            def is_gone_manifest(v: str) -> bool:
                p = Path(v)
                q = (p if p.is_absolute() else root / p).resolve()
                if q.is_dir():
                    q = q / "ip.yaml"
                return q in gone_manifest_paths

            spans += remove_manifest_edits(text, is_gone_manifest)
        except ProjectFileError as exc:
            from .context import Reject
            raise Reject(f"project.yaml cannot be edited safely: {exc}") from None
        ctx.check("sources-listed", "the unused files are listed literally in project.yaml", bool(spans),
                  "the files come from a filelist or an unusual layout: unlist them by hand")
        for a2, b2 in sorted(set(spans)):
            ctx.add_edit(mrel, a2, b2, "", f"unlist the sources of {op.instance}")
        removed_sources = removable_files
        removed_manifests = sorted(str(p.relative_to(root)).replace("\\", "/") for p in gone_manifest_paths
                                   if root in p.parents)

    ctx.expectations.append({
        "kind": "instance_removed", "instance": op.instance, "definitions": gone_defs,
        "subtree": sorted(i.path for i in sub), "sources_removed": removed_sources,
        "manifests_removed": removed_manifests})
    ctx.affected += [inst.id, parent.id]
    ctx.notes.append(f"remove {op.instance} ({len(sub)} instance(s) in its subtree)"
                     + (f"; unlist {', '.join(removed_sources)}" if removed_sources else ""))
    ctx.report_extra.setdefault("dependencies", []).append({"instance": op.instance, "classification": entries})
