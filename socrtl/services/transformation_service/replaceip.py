"""replace_ip / change_ip_version: swap the IP behind one instance, migrating its connections.

The result is a normal plan (reviewed, validated, applied by the engineer): it is the *migration
plan*. Before any text is produced an interface-migration analysis maps every port of the old IP:

  same name              carried over (direction must match; a width change needs review -> REJECTED)
  renamed                from the new manifest's ``migrations`` (matching the installed version) or
                         from the request's ``port_map``
  dropped                only if the migration/request says so (an output that still has loads, or
                         anything else without a counterpart, is REQUIRES_REVIEW -> REJECTED)
  new in the new IP      must be connected explicitly, tied to the manifest's declared constant, or
                         (outputs) left open - never guessed; clocks/resets are always explicit

Parameter overrides are carried over (renamed / dropped per the migration) and re-checked against
the new IP's declared ranges. If both IPs define the same module name the old files are unlisted
from project.yaml (two definitions would clash); that is only possible when this is the only
instance of the old module and its files define nothing else that is still needed.
"""

from __future__ import annotations

import re
from pathlib import Path

from socrtl.services.ip_service.manifest import IPError, LoadedManifest, _escapes, version_matches
from socrtl.source.patch_engine import sha256_bytes

from .addip import _catalog, _check_param, _param_text, eval_width, ip_ports
from .context import PlanContext, Reject
from .models import ChangeIPVersion, ReplaceIP
from .operations import _CONST
from .projectfile import (
    ProjectFileError,
    ip_manifest_edit,
    remove_manifest_edits,
    remove_sources_edits,
    sources_group_edit,
)
from .removeip import module_usage
from .textutil import indent_of, unit_indent

_SIMPLE = re.compile(r"^\s*([A-Za-z_][\w$]*)\s*(?:\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\])?\s*$")


def _apply_spans(text: str, spans: list[tuple[int, int]]) -> str:
    for a, b in sorted(set(spans), reverse=True):
        text = text[:a] + text[b:]
    return text


def _installed(ctx: PlanContext, module: str) -> LoadedManifest | None:
    """The registered manifest (project.yaml ip.manifests) that provides ``module``."""
    from socrtl.services.ip_service.manifest import load_manifest
    for path, _ in getattr(ctx.project, "ip_manifests", ()) or ():
        try:
            lm = load_manifest(path, check_files=False)
        except IPError:
            continue
        if lm.manifest.module == module:
            return lm
    return None


def plan_change_ip_version(ctx: PlanContext, op: ChangeIPVersion) -> None:
    plan_replace_ip(ctx, ReplaceIP(instance=op.instance, ip=None, version=op.version, parameters=op.parameters,
                                   connections=op.connections, port_map=op.port_map, drop_ports=op.drop_ports,
                                   drop_parameters=op.drop_parameters,
                                   destination=op.destination))


def plan_replace_ip(ctx: PlanContext, op: ReplaceIP) -> None:
    inst = ctx.inst_by_path.get(op.instance)
    ctx.check("instance-exists", f"instance '{op.instance}' exists", inst is not None,
              f"unknown instance '{op.instance}'.{ctx.suggest(op.instance, sorted(ctx.inst_by_path))}")
    assert inst is not None
    ctx.check("instance-not-top", f"{op.instance} is instantiated by another module", inst.parent_id is not None,
              "the top module cannot be replaced")
    ctx.check("instance-plain", f"{op.instance} is not in a generate/array scope", "[" not in op.instance,
              "instances inside generate blocks or arrays cannot be replaced")
    parent = ctx.inst_by_id[inst.parent_id]  # type: ignore[index]
    pdef = ctx.definition(ctx.def_by_id[parent.definition_id].name)
    n = len(ctx.instances_of(pdef))
    ctx.check("parent-single-instance", f"module '{pdef.name}' of {parent.path} has one instance", n == 1,
              f"module '{pdef.name}' is instantiated {n} times: the change would apply to all of them")
    ctx.editable(pdef.id, f"module '{pdef.name}'")
    sx = ctx.instance_syntax(inst)
    ctx.editable(inst.id, f"instance '{op.instance}'")
    ctx.check("one-instance-per-statement", f"{op.instance} has its own instantiation statement",
              sx.instances_in_statement == 1, "the statement declares several instances")
    ctx.check("named-connections", f"{op.instance} uses named port connections only",
              all(i.kind in ("named", "implicit_named") for i in sx.items),
              "ordered connections and `.*` cannot be migrated: convert to explicit named connections first (convert_named)")
    ctx.check("named-overrides", f"{op.instance} uses named parameter overrides only",
              all(i.kind == "named" for i in sx.param_items), "ordered parameter overrides cannot be migrated")

    old_def = ctx.def_by_id[inst.definition_id]
    old_lm = _installed(ctx, old_def.name)
    old_ports = {p.name: p for p in ctx.model.ports if p.definition_id == old_def.id}

    # ---- the new IP
    cat = _catalog(ctx)
    ip_name = op.ip or (old_lm.manifest.ip.name if old_lm else None)
    ctx.check("ip-known", "the IP to switch to is known", ip_name is not None,
              f"{op.instance} is not an IP registered in project.yaml (ip.manifests): say which IP to use")
    assert ip_name is not None
    try:
        new_lm = cat.get(ip_name, op.version)
    except IPError as exc:
        ctx.check("ip-exists", f"IP '{ip_name}' is in the catalog", False, str(exc))
        raise  # pragma: no cover
    m = new_lm.manifest
    ctx.check("ip-changes", f"{m.key} differs from what {op.instance} runs now",
              old_lm is None or old_lm.manifest.key != m.key,
              f"{op.instance} already is {m.key}: nothing to change")
    ctx.check("ip-no-includes", "the IP needs no include dirs / defines", not m.include_dirs and not m.defines,
              "IPs with include_dirs or defines are not supported yet")
    old_version = old_lm.manifest.ip.version if old_lm else None
    mig = next((x for x in m.migrations if old_version and version_matches(x.from_version, old_version)), None)

    # ---- which instances/files are involved
    under = lambda path: path == inst.path or path.startswith(inst.path + ".")  # noqa: E731
    sub = [i for i in ctx.model.instances if under(i.path)]
    sub_ids = {i.id for i in sub}
    gone_defs, removable_files, usage = module_usage(ctx, sub, sub_ids)
    same_module = m.module == old_def.name
    others = [i for i in ctx.instances_of(old_def) if i.id != inst.id]
    if same_module:
        ctx.check("module-clash", f"module '{m.module}' of the old and new IP can be swapped",
                  not others and old_def.name in gone_defs,
                  f"module '{m.module}' is used by {len(others)} other instance(s): the old and the new IP define "
                  "the same module name, so all instances would have to move together (not supported)")

    # ---- parameters
    carried: dict[str, str] = {}
    dropped_params: list[str] = []
    renames = {**(mig.parameter_renames if mig else {})}
    for it in sx.param_items:
        ctx.editable(it.item_region_id, f"the '.{it.name}(...)' override")
        rel, _, oe = ctx.span(it.open_region_id, "the override")
        _, cs, _ = ctx.span(it.close_region_id, "the override")
        val = ctx.read(rel)[oe:cs].decode("utf-8", "replace").strip()
        newname = renames.get(it.name or "", it.name or "")
        if (mig and it.name in mig.removed_parameters) or it.name in op.drop_parameters:
            dropped_params.append(it.name or "")
        elif any(q.name == newname for q in m.parameters) or not m.parameters and not m.ports:
            carried[newname] = val
        else:
            raise Reject(f"parameter override '{it.name}' of {op.instance} has no counterpart in {m.key} "
                         "(rename it in the manifest migration or remove the override first)")
    for k, v in op.parameters.items():
        _check_param(ctx, m, k, v)
        carried[k] = _param_text(v) if isinstance(v, str) else str(v)
    for k, v in carried.items():
        q = next((x for x in m.parameters if x.name == k), None)
        if q is not None and re.fullmatch(r"-?\d+", v):
            iv = int(v)
            ctx.check("ip-parameter-range", f"{k}={iv} fits {m.key}",
                      (q.min is None or iv >= q.min) and (q.max is None or iv <= q.max),
                      f"{k}={iv} is outside the range [{q.min}, {q.max}] of {m.key}")
    pvals = {p.name: int(p.default) for p in m.parameters if isinstance(p.default, int)}
    pvals.update({k: int(v) for k, v in carried.items() if re.fullmatch(r"-?\d+", v)})

    # ---- ports: the interface migration analysis
    ports = ip_ports(new_lm)
    new_by = {p[0]: p for p in ports}
    pmap = {**(mig.port_renames if mig else {}), **op.port_map}
    drops = set(mig.removed_ports if mig else []) | set(op.drop_ports)
    for k in op.port_map:
        ctx.check("port-map-known", f"'{k}' is a port of the old module", k in old_ports,
                  f"unknown old port '{k}'.{ctx.suggest(k, sorted(old_ports))}")
    for k, v in pmap.items():
        if k in op.port_map:
            ctx.check("port-map-target", f"'{v}' is a port of {m.key}", v in new_by,
                      f"unknown new port '{v}'.{ctx.suggest(v, list(new_by))}")
    hedges = [e for e in ctx.model.edges if e.layer.value == "HIERARCHICAL"]
    eps = ctx.ep_by_id
    steps: list[str] = []
    carried_ports: dict[str, tuple[str, str]] = {}  # new port -> (old port, expression text)
    dropped_ports: list[str] = []
    for oname, op_ in sorted(old_ports.items()):
        conn = ctx.conn.get(f"{inst.id}/conn:{oname}")
        text = ctx.expr[conn.expression_id].text.strip() if conn and conn.expression_id else ""
        target = pmap.get(oname, oname)
        if not text and oname not in pmap:
            continue  # unconnected and not mapped: nothing to carry
        if target in new_by and oname not in drops:
            _, ndir, nwidth = new_by[target]
            ctx.check("port-direction", f"'{oname}' -> '{target}' keeps its direction",
                      ndir == op_.direction.value,
                      f"{oname} is {op_.direction.value} but {m.key}.{target} is {ndir}")
            nw = eval_width(nwidth, pvals)
            ctx.check("port-width", f"'{oname}' -> '{target}' keeps its width ({op_.width})",
                      nw is None or op_.width is None or nw == op_.width,
                      f"{oname} is {op_.width} bit(s) but {m.key}.{target} is {nw}: review the connection "
                      f"'{text}' and reconnect it explicitly")
            if text:
                carried_ports[target] = (oname, text)
                steps.append(f"carry .{oname}({text})" + (f" -> .{target}" if target != oname else ""))
        elif oname in drops or (target not in new_by and not text):
            if text and op_.direction.value == "output":
                ep = ctx.ep_by_path.get(f"{inst.path}.{oname}")
                loads = []
                if ep:
                    for e in hedges:
                        if e.source_id == ep.id:
                            loads += [eps[x.target_id].path for x in hedges if x.source_id == e.target_id]
                ctx.check("dropped-output-unused", f"dropped output '{oname}' has no loads", not loads,
                          f"REQUIRES_REVIEW: {m.key} has no {oname}, but it still feeds {', '.join(sorted(set(loads))[:3])}")
            if text:
                dropped_ports.append(oname)
                steps.append(f"drop .{oname}({text}): not in {m.key}")
        else:
            if text:
                raise Reject(f"REQUIRES_REVIEW: port '{oname}' ({text}) has no counterpart in {m.key}: "
                             "map it with port_map, or say it is dropped (drop_ports)")

    # ---- new ports need explicit wiring
    req = {r.port: r for r in m.required_connections}
    pinst = parent
    items: list[tuple[str, str]] = []
    ties: dict[str, str] = {}
    missing: list[str] = []
    expects: list[dict] = []
    for name, direction, width in ports:
        w = eval_width(width, pvals)
        if name in carried_ports and name not in op.connections:
            text = carried_ports[name][1]
            items.append((name, text))
            sm = _SIMPLE.match(text)
            src = ctx.ep_by_path.get(f"{parent.path}.{sm.group(1)}") if sm else None
            expects.append({"port": name, "direction": direction, "text": text,
                            "source": src.path if (src and direction == "input" and not sm.group(2)) else None,
                            "target": src.path if (src and direction == "output" and not sm.group(2)) else None})
            continue
        raw = op.connections.get(name)
        if raw is None:
            if direction == "input":
                r = req.get(name)
                if r is not None and r.tie is not None and r.kind not in ("clock", "reset"):
                    ctx.check("ip-tie-constant", f"tie value {r.tie} of '{name}' is a constant", bool(_CONST.match(r.tie)),
                              f"the manifest's tie value {r.tie!r} is not a constant")
                    ties[name] = r.tie
                    items.append((name, r.tie))
                    steps.append(f"tie new input .{name}({r.tie}) (manifest default)")
                    continue
                missing.append(f"{name} ({r.kind if r else 'input'})")
                continue
            items.append((name, ""))
            continue
        ctx.check("ip-port-known", f"'{name}' is a port of {m.key}", name in new_by, f"unknown port '{name}'")
        sm = _SIMPLE.match(raw)
        if not sm and not _CONST.match(raw.strip()):
            raise Reject(f"connection for '{name}': '{raw}' must be a signal of {parent.path}, a bit select or a constant")
        src = ctx.ep_by_path.get(f"{parent.path}.{sm.group(1)}") if sm else None
        if sm:
            ctx.check("ip-source-exists", f"'{sm.group(1)}' exists in {parent.path}", src is not None,
                      f"unknown signal '{sm.group(1)}' in {parent.path}")
        items.append((name, raw.strip()))
        steps.append(f"connect new/changed .{name}({raw.strip()})")
        expects.append({"port": name, "direction": direction, "text": raw.strip(),
                        "source": src.path if (src and direction == "input" and not sm.group(2)) else None,
                        "target": src.path if (src and direction == "output" and not sm.group(2)) else None})
    if missing:
        raise Reject(f"{m.key}: new input(s) without a connection: {', '.join(missing)}. Connect them via "
                     "`connections`, or (non-clock/reset) add a `tie` constant to the IP manifest")
    for name, tie in ties.items():
        w = eval_width(new_by[name][2], pvals)
        mm = re.match(r"^(\d+)'", tie)
        if mm and w is not None:
            ctx.check("ip-tie-width", f"tie {tie} fits input '{name}' ({w} bit(s))", int(mm.group(1)) == w,
                      f"the manifest ties {name} to {tie} but the port is {w} bit(s)")

    # ---- interface groups: roles/protocols that change while linked need review
    from socrtl.services.interface_service import find_links
    old_groups = [g for g in ctx.model.interface_groups if g.instance_id == inst.id]
    linked = {x for l in find_links(ctx.model) for x in (l.a.id, l.b.id)}
    iface_report = []
    for g in old_groups:
        ni = next((i for i in m.interfaces if i.name == g.name), None)
        if ni is None:
            status = "removed"
        elif (ni.protocol or ni.kind) != g.protocol or (ni.role and g.role and ni.role != g.role):
            status = "changed"
        else:
            status = "same"
        iface_report.append({"name": g.name, "old": f"{g.protocol}/{g.role}", "status": status,
                             "new": f"{(ni.protocol or ni.kind)}/{ni.role}" if ni else None, "linked": g.id in linked})
        if status in ("changed", "removed") and g.id in linked:
            raise Reject(f"REQUIRES_REVIEW: interface '{g.name}' ({g.protocol}/{g.role}) of {op.instance} is connected to "
                         f"another interface and {m.key} {'drops' if status == 'removed' else 'changes'} it")
    for ni in m.interfaces:
        if not any(g.name == ni.name for g in old_groups):
            iface_report.append({"name": ni.name, "old": None, "status": "added",
                                 "new": f"{(ni.protocol or ni.kind)}/{ni.role}", "linked": False})

    # ---- vendor the new files / swap sources in project.yaml
    dest = op.destination or f"ip/{m.ip.name}/{m.ip.version}"
    ctx.check("ip-destination", f"destination '{dest}' is inside the project", not _escapes(dest),
              "the destination must be a relative path inside the project")
    existing = ctx.def_by_name.get(m.module)
    vendored = [(f, new_lm.root / f) for f in m.files] + [("ip.yaml", new_lm.path)]
    created: list[str] = []
    new_files = False
    if existing is not None and not same_module:
        same = all(ctx.tree_path(f"{dest}/{f}").is_file()
                   and ctx.tree_path(f"{dest}/{f}").read_bytes() == s.read_bytes() for f, s in vendored)
        ctx.check("ip-module-free", f"module '{m.module}' is free or already this IP", same,
                  f"module '{m.module}' already exists in the design and is not the {m.key} files under {dest}")
    elif existing is None or same_module:
        for f, s in vendored:
            rel = f"{dest}/{f}"
            ctx.check("ip-file-free", f"{rel} does not exist yet", not ctx.exists(rel),
                      f"{rel} already exists in the project: choose another destination")
            try:
                ctx.add_create(rel, s.read_bytes().decode("utf-8"), f"vendor {m.key}: {f}")
            except UnicodeDecodeError:
                raise Reject(f"{f} of {m.key} is not UTF-8 text; it cannot be vendored") from None
            created.append(rel)
        new_files = True

    removed_sources: list[str] = []
    removed_manifests: list[str] = []
    mrel = None
    if new_files or same_module:
        mp = getattr(ctx.project, "manifest_path", None)
        ctx.check("project-known", "the project manifest is available", mp is not None,
                  "replace_ip needs the project (manifest and catalogs)")
        assert mp is not None
        root = ctx.tree_path("").resolve()
        try:
            mrel = Path(mp).resolve().relative_to(root).as_posix()
        except ValueError:
            raise Reject("project.yaml is outside the project root: it cannot be edited") from None
        ctx.check("project-manifest-fresh", "project.yaml is unchanged since the compile",
                  sha256_bytes(ctx.read(mrel)) == ctx.model.project.manifest_sha256,
                  "project.yaml changed after the last compile: recompile first")
        text0 = ctx.read(mrel).decode("utf-8")
        text = text0
        try:
            if same_module:  # the old definition must leave the compile
                ctx.check("old-files-removable", "the old IP's files can be unlisted", bool(removable_files),
                          f"the files of the old {old_def.name} also define modules that are still needed")
                want = {(root / f).resolve() for f in removable_files}

                def is_old(v: str) -> bool:
                    q = Path(v)
                    return (q if q.is_absolute() else root / q).resolve() in want

                spans = remove_sources_edits(text, is_old)
                ctx.check("old-files-listed", "the old files are listed literally in project.yaml", bool(spans),
                          "they come from a filelist or an unusual layout: unlist them by hand")
                text = _apply_spans(text, spans)
                removed_sources = list(removable_files)
                if old_lm is not None:
                    oman = old_lm.path.resolve()

                    def is_old_manifest(v: str) -> bool:
                        q = Path(v)
                        q = (q if q.is_absolute() else root / q).resolve()
                        return (q / "ip.yaml" if q.is_dir() else q) == oman

                    ms = remove_manifest_edits(text, is_old_manifest)
                    if ms:
                        text = _apply_spans(text, ms)
                        removed_manifests = [oman.relative_to(root).as_posix()] if root in oman.parents else []
            if new_files:
                a, b, t = sources_group_edit(text, [f"{dest}/{f}" for f in m.files], m.ip.library)
                text = text[:a] + t + text[b:]
                e = ip_manifest_edit(text, f"{dest}/ip.yaml")
                if e is not None:
                    text = text[:e[0]] + e[2] + text[e[1]:]
        except ProjectFileError as exc:
            raise Reject(f"project.yaml cannot be edited safely: {exc}") from None
        ctx.replace_file_text(mrel, text0, text, f"swap the sources of {op.instance}: {old_def.name} -> {m.module}")

    # ---- the new instantiation text, in place of the old statement
    ctx.editable(sx.statement_region_id, f"the instantiation of {op.instance}")
    rel, s, e = ctx.span(sx.statement_region_id, "the instantiation statement")
    data = ctx.read(rel)
    unit = unit_indent(data).decode()
    ind = indent_of(data, s).decode()
    pr = ""
    if carried:
        pr = " #(" + ", ".join(f".{k}({v})" for k, v in carried.items()) + ")"
    head = f"{m.module}{pr} {inst.name}"
    if b"\n" in data[s:e]:
        body = ",\n".join(f"{ind}{unit}.{n}({t})" for n, t in items)
        new_text = f"{head} (\n{body}\n{ind});"
    else:
        new_text = f"{head} (" + ", ".join(f".{n}({t})" for n, t in items) + ");"
    ctx.add_edit(rel, s, e, new_text, f"replace {old_def.name} by {m.key} at {op.instance}")

    old_key = old_lm.manifest.key if old_lm else f"module {old_def.name}"
    new_defs: list[str] = []
    if new_files:
        from socrtl.services.ip_service.verify import compile_ip
        new_defs = sorted({d.name for d in compile_ip(new_lm).definitions})
    ctx.expectations.append({
        "kind": "ip_replaced", "parent": parent.path, "instance": op.instance, "module": m.module, "ip": m.key,
        "parameters": {k: v for k, v in carried.items() if re.fullmatch(r"-?\d+", v)}, "connections": expects,
        "ties": ties, "definitions": new_defs, "files": [f"{dest}/{f}" for f in m.files] if new_files else [],
        "manifest": f"{dest}/ip.yaml" if new_files else None,
        "inputs": [n for n, d, _ in ports if d == "input"], "old_definitions": gone_defs,
        "sources_removed": removed_sources, "manifests_removed": removed_manifests})
    ctx.affected += [inst.id, parent.id]
    ctx.notes.append(f"replace {old_key} by {m.key} at {op.instance}"
                     + (f" ({len(created)} file(s) vendored under {dest})" if created else ""))
    ctx.report_extra.setdefault("migration", []).append({
        "instance": op.instance, "from": old_key, "to": m.key, "steps": steps,
        "port_renames": {k: v for k, v in pmap.items() if k in old_ports}, "dropped_ports": dropped_ports,
        "new_ports_tied": ties, "parameters": carried, "dropped_parameters": dropped_params,
        "interfaces": iface_report, "classification": usage, "files_created": created,
        "sources_unlisted": removed_sources})
