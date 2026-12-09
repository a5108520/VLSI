"""add_ip: vendor a catalog IP into the project and instantiate it.

One atomic plan:
  1. the IP files (and its ip.yaml) are CREATED under ``ip/<name>/<version>/`` in the project;
  2. project.yaml gets a new source group and an ``ip.manifests`` entry (text edits);
  3. one instance is inserted before ``endmodule`` of the parent module, with explicit named
     connections for every port, in the IP's port order.

Connections are never guessed. Every input must be given in ``connections`` or tied to a constant
the IP manifest itself declares (``tie``); clocks and resets must always be explicit. Outputs not
mentioned are left open (``.irq()``). A name match is never used.
"""

from __future__ import annotations

import ast
import math
import re

from socrtl.model.schema import EndpointKind, PortDirection
from socrtl.services.ip_service.catalog import IPCatalog
from socrtl.services.ip_service.manifest import IPError, LoadedManifest, _escapes

from .context import PlanContext, Reject
from .models import AddIP
from .operations import _CONST, _resolve_source, _taken_names
from .projectfile import ProjectFileError, ip_manifest_edit, sources_group_edit
from .textutil import line_start, only_ws_before, unit_indent

_SEL = re.compile(r"^\s*([A-Za-z_][\w$]*)\s*(?:\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\])?\s*$")


def eval_width(expr: int | str, params: dict[str, int]) -> int | None:
    """Port width as an int: an int, or a small constant expression over parameters (+ - * / ** $clog2)."""
    if isinstance(expr, int):
        return expr
    text = re.sub(r"\$clog2", "_clog2", expr)

    def ev(n: ast.AST) -> int:
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.Name) and n.id in params:
            return params[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b,
                   ast.FloorDiv: lambda: a // b, ast.Div: lambda: a // b, ast.Pow: lambda: a ** b}
            if type(n.op) in ops:
                return ops[type(n.op)]()
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_clog2" and len(n.args) == 1:
            v = ev(n.args[0])
            return max(1, math.ceil(math.log2(v))) if v > 1 else 0
        raise ValueError(expr)

    try:
        return ev(ast.parse(text, mode="eval").body)
    except (ValueError, SyntaxError, ZeroDivisionError):
        return None


def ip_ports(lm: LoadedManifest) -> list[tuple[str, str, int | str]]:
    """(name, direction, width) in port order: from the manifest, else from the compiled RTL."""
    if lm.manifest.ports:
        return [(p.name, p.direction, p.width) for p in lm.manifest.ports]
    from socrtl.services.ip_service.verify import compile_ip
    model = compile_ip(lm)
    d = next(x for x in model.definitions if x.name == lm.manifest.module)
    return [(p.name, p.direction.value, p.width or 1) for p in sorted(
        (p for p in model.ports if p.definition_id == d.id), key=lambda p: p.index)]


def _catalog(ctx: PlanContext) -> IPCatalog:
    if ctx.catalog is not None:
        return ctx.catalog  # type: ignore[return-value]
    roots = list(getattr(ctx.project, "ip_catalogs", ()) or ())
    ctx.check("ip-catalog", "an IP catalog is configured", bool(roots),
              "no IP catalog: add `ip: {catalogs: [...]}` to project.yaml or pass --catalog")
    return IPCatalog.scan(roots)


def _check_param(ctx: PlanContext, m, name: str, value: int | str) -> None:
    decl = next((p for p in m.parameters if p.name == name), None)
    ctx.check("ip-parameter-known", f"'{name}' is a parameter of {m.key}", decl is not None,
              f"unknown parameter '{name}'.{ctx.suggest(name, [p.name for p in m.parameters])}")
    assert decl is not None
    if decl.type == "int":
        ctx.check("ip-parameter-type", f"{name} is an integer", isinstance(value, int) and not isinstance(value, bool),
                  f"{name}={value!r}: this parameter is an int")
        v = int(value)
        ctx.check("ip-parameter-range", f"{name}={v} lies in [{decl.min}, {decl.max}]",
                  (decl.min is None or v >= decl.min) and (decl.max is None or v <= decl.max),
                  f"{name}={v} is outside the allowed range [{decl.min}, {decl.max}]")
    if decl.allowed is not None:
        ctx.check("ip-parameter-allowed", f"{name} is one of {decl.allowed}", value in decl.allowed,
                  f"{name}={value!r} is not one of {decl.allowed}")


def _param_text(v: int | str) -> str:
    return str(v) if isinstance(v, int) else (v if re.fullmatch(r"[A-Za-z_][\w$]*|\d+|\"[^\"]*\"", v) else f'"{v}"')


def plan_add_ip(ctx: PlanContext, op: AddIP) -> None:
    project = ctx.project
    ctx.check("project-known", "the project manifest is available", project is not None,
              "add_ip needs the project (manifest and catalogs): pass project= to the engine")
    cat = _catalog(ctx)
    try:
        lm = cat.get(op.ip, op.version)
    except IPError as exc:
        ctx.check("ip-exists", f"IP '{op.ip}' is in the catalog", False, str(exc))
        raise  # pragma: no cover - check() raised
    m = lm.manifest
    ctx.check("ip-no-includes", "the IP needs no include dirs / defines",
              not m.include_dirs and not m.defines,
              "IPs with include_dirs or defines are not supported by add_ip yet")

    # ---- parent module
    pinst = ctx.inst_by_path.get(op.parent)
    ctx.check("parent-exists", f"parent instance '{op.parent}' exists", pinst is not None,
              f"unknown instance '{op.parent}'.{ctx.suggest(op.parent, sorted(ctx.inst_by_path))}")
    assert pinst is not None
    pdef = ctx.definition(ctx.def_by_id[pinst.definition_id].name)
    n = len(ctx.instances_of(pdef))
    ctx.check("parent-single-instance", f"module '{pdef.name}' of {op.parent} has one instance", n == 1,
              f"module '{pdef.name}' is instantiated {n} times: the new instance would appear in all of them")
    ctx.check("parent-plain", f"{op.parent} is not inside a generate/array scope", "[" not in op.parent,
              "instances cannot be added inside generate scopes")
    ctx.editable(pdef.id, f"module '{pdef.name}'")
    pds = ctx.def_syntax(pdef)
    ctx.valid_new_name(op.instance_name, _taken_names(ctx, pdef), "instance")
    ctx.pending_names.setdefault(pdef.id, set()).add(op.instance_name)

    # ---- parameters
    for k, v in op.parameters.items():
        _check_param(ctx, m, k, v)
    pvals = {p.name: int(p.default) for p in m.parameters if isinstance(p.default, int)}
    pvals.update({k: int(v) for k, v in op.parameters.items() if isinstance(v, int)})

    # ---- ports and connections
    ports = ip_ports(lm)
    pname = {p[0]: p for p in ports}
    for c in op.connections:
        ctx.check("ip-port-known", f"'{c}' is a port of {m.key}", c in pname,
                  f"unknown port '{c}'.{ctx.suggest(c, list(pname))}")
    req = {r.port: r for r in m.required_connections}
    items: list[tuple[str, str]] = []
    ties: dict[str, str] = {}
    missing: list[str] = []
    left_open: list[str] = []
    expects: list[dict] = []
    driven_now = ctx.driven_pending
    for name, direction, width in ports:
        w = eval_width(width, pvals)
        raw = op.connections.get(name)
        if raw is None:
            if direction == "input":
                r = req.get(name)
                if r is not None and r.tie is not None and r.kind not in ("clock", "reset"):
                    ctx.check("ip-tie-constant", f"tie value {r.tie} of '{name}' is a constant",
                              bool(_CONST.match(r.tie)), f"the manifest's tie value {r.tie!r} is not a constant")
                    ties[name] = r.tie
                    items.append((name, r.tie))
                    continue
                if op.leave_open:
                    left_open.append(name)
                    items.append((name, ""))
                    continue
                missing.append(f"{name} ({r.kind if r else 'input'}{', optional: declares no tie' if r and r.optional else ''})")
                continue
            items.append((name, ""))
            continue
        if direction == "inout":
            raise Reject(f"port '{name}' is inout: inout connections are not supported by add_ip")
        m_ = _SEL.match(raw)
        src_name, bits = (m_.group(1), None) if m_ else (raw.strip(), None)
        if m_ and m_.group(2) is not None:
            bits = f"{m_.group(2)}:{m_.group(3)}" if m_.group(3) is not None else m_.group(2)
        src = _resolve_source(ctx, src_name, bits, pinst)
        if direction == "input":
            if w is not None and src.width is not None:
                ctx.check("ip-width", f"{raw} ({src.width} bit(s)) matches input '{name}' ({w})", src.width == w,
                          f"{raw} is {src.width} bit(s) but {m.ip.name}.{name} is {w}: select the right bits")
            expects.append({"port": name, "direction": "input", "text": src.text,
                            "source": src.endpoint.path if src.endpoint else None,
                            "constant": src.text if src.constant else None})
        else:
            ctx.check("ip-output-target", f"'{raw}' can receive output '{name}'",
                      src.endpoint is not None and (
                          src.endpoint.kind in (EndpointKind.NET, EndpointKind.VARIABLE)
                          or (src.endpoint.kind == EndpointKind.PORT
                              and src.endpoint.direction in (PortDirection.OUTPUT, PortDirection.INOUT))),
                      f"output '{name}' can only drive a net, variable or output port of {op.parent}, not {raw!r}")
            assert src.endpoint is not None
            s = ctx.summary.get(src.endpoint.id)
            ctx.check("ip-no-multiple-drivers", f"'{src.endpoint.path}' has no other driver",
                      not (s and s.in_edges) and src.endpoint.id not in driven_now,
                      f"'{src.endpoint.path}' is already driven: connecting {name} would create multiple drivers")
            driven_now.add(src.endpoint.id)
            if w is not None and src.width is not None:
                ctx.check("ip-width", f"output '{name}' ({w} bit(s)) matches {raw} ({src.width})", src.width == w,
                          f"{raw} is {src.width} bit(s) but {m.ip.name}.{name} is {w}")
            expects.append({"port": name, "direction": "output", "text": src.text, "target": src.endpoint.path})
        items.append((name, src.text))
    if missing:
        raise Reject(f"{m.key}: input(s) without a connection: {', '.join(missing)}. Connect them, "
                     "or (for non-clock/reset inputs) add a `tie` constant to the IP manifest, or leave them open "
                     "(leave_open: connect them next)")
    for name, tie in ties.items():
        w = eval_width(pname[name][2], pvals)
        mm = re.match(r"^(\d+)'", tie)
        if mm and w is not None:
            ctx.check("ip-tie-width", f"tie {tie} fits input '{name}' ({w} bit(s))", int(mm.group(1)) == w,
                      f"the manifest ties {name} to {tie} ({mm.group(1)} bit(s)) but the port is {w} bit(s)")

    # ---- the module: vendored files (or an identical copy already in the design)
    dest = op.destination or f"ip/{m.ip.name}/{m.ip.version}"
    ctx.check("ip-destination", f"destination '{dest}' is inside the project", not _escapes(dest),
              "the destination must be a relative path inside the project")
    existing = ctx.def_by_name.get(m.module)
    vendored = [(f, lm.root / f) for f in m.files] + [("ip.yaml", lm.path)]
    created: list[str] = []
    registered_sources = False
    if existing is not None:
        same = all(ctx.tree_path(f"{dest}/{f}").is_file()
                   and ctx.tree_path(f"{dest}/{f}").read_bytes() == src.read_bytes() for f, src in vendored)
        ctx.check("ip-module-free", f"module '{m.module}' is free or already this IP", same,
                  f"module '{m.module}' already exists in the design and is not the {m.key} files under {dest}: "
                  "a different module with that name would clash")
    else:
        for f, src in vendored:
            rel = f"{dest}/{f}"
            ctx.check("ip-file-free", f"{rel} does not exist yet", not ctx.exists(rel),
                      f"{rel} already exists in the project: choose another destination")
            try:
                text = src.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                raise Reject(f"{f} of {m.key} is not UTF-8 text; it cannot be vendored") from None
            ctx.add_create(rel, text, f"vendor {m.key}: {f}")
            created.append(rel)
        registered_sources = True

    mrel = None
    if registered_sources:
        ctx.check("one-new-ip-per-plan", "no other add_ip of this plan edits project.yaml", not ctx.project_edited,
                  "two add_ip operations that both register new sources in project.yaml cannot share one plan: plan them one after the other")
        ctx.project_edited = True
        mp = getattr(project, "manifest_path", None)
        ctx.check("project-manifest", "project.yaml is inside the project", mp is not None, "no project manifest")
        assert mp is not None
        try:
            mrel = mp.resolve().relative_to(ctx.tree_path("").resolve()).as_posix()
        except ValueError:
            raise Reject("project.yaml is outside the project root: it cannot be edited") from None
        text = ctx.read(mrel).decode("utf-8")
        from socrtl.source.patch_engine import sha256_bytes
        ctx.check("project-manifest-fresh", "project.yaml is unchanged since the compile",
                  sha256_bytes(ctx.read(mrel)) == ctx.model.project.manifest_sha256,
                  "project.yaml changed after the last compile: recompile first")
        try:
            files = [f"{dest}/{f}" for f in m.files]
            a, b, t = sources_group_edit(text, files, m.ip.library)
            ctx.add_edit(mrel, a, b, t, f"add the {m.key} sources")
            e = ip_manifest_edit(text, f"{dest}/ip.yaml")
            if e is not None:
                ctx.add_edit(mrel, e[0], e[1], e[2], f"register {m.key} manifest")
        except ProjectFileError as exc:
            raise Reject(f"project.yaml cannot be edited safely: {exc}") from None

    # ---- the instance, before the parent's endmodule
    ctx.editable(pds.endmodule_region_id, f"the end of module '{pdef.name}'")
    rel, s, _ = ctx.span(pds.endmodule_region_id, "the parent's endmodule")
    data = ctx.read(rel)
    unit = unit_indent(data).decode()
    pr = ""
    if op.parameters:
        pr = " #(" + ", ".join(f".{k}({_param_text(v)})" for k, v in op.parameters.items()) + ")"
    head = f"{m.module}{pr} {op.instance_name}"
    if only_ws_before(data, s):
        at = line_start(data, s)
        prev_blank = at == 0 or data[:at].rstrip(b" \t").endswith((b"\n\n", b"\r\n\r\n")) or data[:at].strip() == b""
        body = ",\n".join(f"{unit}{unit}.{n}({t})" for n, t in items)
        text_i = f"{'' if prev_blank else chr(10)}{unit}{head} (\n{body}\n{unit});\n"
    else:
        at = s
        text_i = f"{head} (" + ", ".join(f".{n}({t})" for n, t in items) + "); "
    ctx.add_edit(rel, at, at, text_i, f"instantiate {m.key} as {op.instance_name}")

    # ---- expectations and report
    inst_path = f"{op.parent}.{op.instance_name}"
    defs: list[str] = []
    if created:
        from socrtl.services.ip_service.verify import compile_ip
        im = compile_ip(lm)
        defs = sorted({d.name for d in im.definitions})
    ctx.expectations.append({
        "kind": "ip_added", "parent": op.parent, "instance": inst_path, "module": m.module, "ip": m.key,
        "parameters": {k: str(v) for k, v in op.parameters.items()}, "connections": expects,
        "ties": ties, "definitions": defs, "files": [f"{dest}/{f}" for f in m.files] if created else [],
        "manifest": f"{dest}/ip.yaml" if registered_sources else None,
        "inputs": [n for n, d, _ in ports if d == "input" and n not in left_open], "open": left_open})
    ctx.affected += [pinst.id, pdef.id]
    note = f"add {m.key} as {inst_path} ({len(created)} file(s) vendored under {dest})" if created else \
        f"add {m.key} as {inst_path} (module {m.module} already in the design)"
    if left_open:
        note += f"; left open (connect next): {', '.join(left_open)}"
    ctx.notes.append(note)
    ctx.report_extra.setdefault("ips_added", []).append({
        "ip": m.key, "instance": inst_path, "module": m.module, "files_created": created, "destination": dest,
        "connections": {n: t for n, t in items if t}, "tied_to_manifest_defaults": ties,
        "unconnected_outputs": [n for n, t in items if not t and n not in left_open], "open_inputs": left_open,
        "project_yaml": mrel, "parameters": dict(op.parameters)})
