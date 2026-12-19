"""Virtual system -> real SystemVerilog wrapper modules (one .sv per virtual level).

Each live level (one that holds at least one instance, directly or below) becomes a module that instantiates the members it
holds and the modules of its child levels::

    SYS                    module <prefix>SYS  : instantiates u_LEFT (<prefix>LEFT) and u_RIGHT (<prefix>RIGHT)
      LEFT   [u_a]         module <prefix>LEFT : instantiates a u_a
      RIGHT  [u_b]         module <prefix>RIGHT: instantiates b u_b

The connections are those of the real design (``vsystem.connections``): ports of members that are DIRECTLY connected share one
signal, declared in the lowest level holding all of them and passed through a port of every level below it. Everything else
is exposed as a port of every level up to the root (named ``<instance>_<port>``): inputs nobody inside drives, outputs (all of
them by default: ``expose_outputs``), ports with other peers outside the system. Tied inputs keep their constant, open
ports stay open. Level kinds repeated / multi / layout only matter for IO; here every level is one module.

Refused, with the reason: a member that contains another member, interface / unknown-width ports, a module name that already
exists in the design. Connections through logic are not merged (both ports are exposed), and a group whose widths differ
(a slice of a bus) is split the same way - with a warning. The text is plain SystemVerilog (``logic`` vectors); the
validation of the change set (a recompile) is what proves it.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import Any

from socrtl.iostudio import vsystem as V


class WrapError(ValueError):
    pass


def _ident(s: str) -> str:
    n = re.sub(r"\W+", "_", s).strip("_") or "x"
    return n if not n[0].isdigit() else f"i{n}"


def _decl(width: int) -> str:
    return f"logic [{width - 1}:0]" if width > 1 else "logic"


_CONST = re.compile(r"^\d*'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+$|^'[01xXzZ]$|^\d+$")


def _width(w: Any, params: dict[str, str], where: str) -> int:
    if isinstance(w, int):
        return w
    t = str(w).strip()
    if t.isdigit():
        return int(t)
    e = re.sub(r"[A-Za-z_]\w*", lambda m: str(params[m.group(0)]) if m.group(0) in params else m.group(0), t)
    if not re.fullmatch(r"[0-9+\-*/() ]+", e):
        raise WrapError(f"{where}: the width '{t}' cannot be evaluated (parameters known: {sorted(params)})")
    try:
        return max(1, int(eval(e, {"__builtins__": {}}, {})))   # digits and + - * / ( ) only
    except Exception:
        raise WrapError(f"{where}: the width '{t}' cannot be evaluated") from None


_LANG = {".sv": "systemverilog", ".v": "systemverilog", ".vhd": "vhdl", ".vhdl": "vhdl"}   # file extension -> language of an IP file


def _read(p: Path, where: str) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise WrapError(f"{where}: {p.name} is not UTF-8 text") from None


def _rtlf_extras(res: dict[str, Any]) -> str:
    b = res.get("ip_build") or {}
    out = [f"+incdir+{d}\n" for d in b.get("include_dirs", [])]
    out += [f"+define+{k}" + (f"={v}" if v else "") + "\n" for k, v in b.get("defines", {}).items()]
    return "".join(out)


def _resolve_extras(model: Any, nodes: dict[str, Any], by_path: dict[str, Any], ep: dict[str, Any],
                    ports_of: dict[str, list[str]], catalog: Any, defs: set[str], warnings: list[str]):
    """Ports and parameters of every IP / clone member, and the IP files to add to the project (once per IP)."""
    ex: dict[str, dict[str, Any]] = {}
    files: list[dict[str, Any]] = []
    seen_ip: set[tuple[str, str]] = set()
    build: dict[str, Any] = {"include_dirs": [], "defines": {}}
    for nd in nodes.values():
        for x in nd.get("ips") or []:
            if catalog is None:
                raise WrapError(f"{x['name']}: no IP catalog (ip.catalogs of project.yaml, or $SOCBUILDER_IP_PATH)")
            try:
                lm = catalog.get(x["ip"], x["version"])
            except Exception as exc:  # noqa: BLE001 - IPError: unknown IP / version, with the known ones
                raise WrapError(f"{x['name']}: {exc}") from None
            m = lm.manifest
            where = f"IP {m.ip.name} ({x['name']})"
            unknown = set(x["params"]) - {p.name for p in m.parameters}
            if unknown:
                raise WrapError(f"{where}: unknown parameter(s) {sorted(unknown)}")
            params = {p.name: str(p.default) for p in m.parameters if p.default is not None}
            params.update(x["params"])
            if not m.ports:
                raise WrapError(f"{where}: the manifest lists no ports: they are needed to wire it")
            ex[x["name"]] = {"module": m.module, "params": dict(x["params"]),
                             "ports": [(p.name, p.direction, _width(p.width, params, where)) for p in m.ports]}
            key = (m.ip.name, m.ip.version)
            if key in seen_ip:
                continue
            seen_ip.add(key)
            if m.module in defs:
                warnings.append(f"{where}: module {m.module} is already in the design: its files are not added again")
                continue
            if m.include_dirs or m.defines:     # a new project gets them in project.yaml; a change set has no operation for them yet
                warnings.append(f"{where}: its include dirs / defines are NOT added to project.yaml: check them")
            base = f"ip/{m.ip.name}/{m.ip.version}"
            for rel in m.files:
                src = Path(lm.root) / rel
                if not src.is_file():
                    raise WrapError(f"{where}: file {rel} not found in the catalog")
                lang = _LANG.get(Path(rel).suffix.lower())       # None: not a source (a header listed with the files)
                files.append({"path": f"{base}/{rel}", "text": _read(src, where), "source": lang is not None,
                              "language": lang or "systemverilog", "library": (m.ip.library or "work") if lang == "vhdl" else "work"})
            for d in m.include_dirs:        # the files of an include dir travel with the IP; project.yaml gets the new place
                dd = Path(lm.root) / d
                if not dd.is_dir():
                    raise WrapError(f"{where}: include dir {d} not found in the catalog")
                for f_ in sorted(p_ for p_ in dd.rglob("*") if p_.is_file()):
                    rp = f"{base}/{f_.relative_to(Path(lm.root)).as_posix()}"
                    if rp not in {x_["path"] for x_ in files}:
                        files.append({"path": rp, "text": _read(f_, where), "source": False})
                build["include_dirs"].append(posixpath.normpath(f"{base}/{d}"))
            for k_, v_ in m.defines.items():
                if build["defines"].get(k_, v_) != v_:
                    raise WrapError(f"{where}: define {k_}={v_} conflicts with another IP's {k_}={build['defines'][k_]}")
                build["defines"][k_] = v_
        for x in nd.get("clones") or []:
            inst = by_path[x["of"]]
            names = [p.name for p in model.parameters if p.definition_id == inst.definition_id and not p.is_local]
            unknown = set(x["params"]) - set(names)
            if unknown:
                raise WrapError(f"clone {x['name']}: unknown parameter(s) {sorted(unknown)} of {inst.definition_name}")
            vals = {k: v for k, v in inst.parameter_values.items() if k in names} if x["params_mode"] == "inherit" else {}
            vals.update(x["params"])
            if x["params"]:
                warnings.append(f"clone {x['name']}: port widths come from the original; check them against the new parameters")
            ports = []
            for pn in ports_of.get(inst.definition_id, []):
                e = ep.get(f"{x['of']}.{pn}")
                if e is None or e.width is None:
                    raise WrapError(f"clone {x['name']}: {x['of']}.{pn}: the width is unknown")
                d = e.direction.value if e.direction is not None else "inout"
                if d not in ("input", "output", "inout"):
                    raise WrapError(f"clone {x['name']}: {x['of']}.{pn} is a {d} port: NOT IMPLEMENTED in wrappers")
                ports.append((pn, d, e.width))
            ex[x["name"]] = {"module": inst.definition_name, "params": vals, "ports": ports}
    return ex, files, build


def generate(model: Any, spec: Any, prefix: str | None = None, directory: str | None = None,
             expose_outputs: bool = True, catalog: Any = None) -> dict[str, Any]:
    """The wrapper files of a virtual system: {name, root, directory, files: [{path, module, level, ports, text}], warnings}."""
    s = V.check(model, spec)
    name = s["name"]
    prefix = f"{_ident(name)}_" if prefix is None else prefix
    if prefix and not re.fullmatch(r"[A-Za-z_]\w*", prefix):
        raise WrapError(f"prefix '{prefix}' is not a valid identifier start")
    directory = (directory if directory is not None else f"rtl/vsys_{_ident(name)}").strip().strip("/\\")
    ch = V.chains(s)
    members = sorted(ch)
    for a in members:
        for b in members:
            if a != b and b.startswith(a + "."):
                raise WrapError(f"{a} contains {b}: place only one of them (a wrapper cannot instantiate both)")
    by_path = {i.path: i for i in model.instances}
    ep = {e.path: e for e in model.endpoints}
    ports_of: dict[str, list[str]] = {}
    for p in sorted(model.ports, key=lambda p: (p.definition_id, p.index)):
        ports_of.setdefault(p.definition_id, []).append(p.name)
    warnings: list[str] = []

    # ---- the levels
    nodes: dict[str, dict[str, Any]] = {}
    for n, _up in V._walk(s["root"], []):
        nodes[n["name"]] = n
    sub: dict[str, set[str]] = {}
    for m, c in ch.items():
        for n in c:
            sub.setdefault(n["name"], set()).add(m)
    for n_, up_ in V._walk(s["root"], []):     # a level holding only IP / clone members is live too, with its ancestors
        if n_.get("ips") or n_.get("clones"):
            for x_ in [n_, *up_]:
                sub.setdefault(x_["name"], set()).add("<extra>")
    live = [n for n in nodes if n in sub]
    defs = {d.name for d in model.definitions}
    used: set[str] = set(defs)
    modname: dict[str, str] = {}
    for n in live:
        mn = prefix + _ident(n)
        if mn in used:
            raise WrapError(f"module name '{mn}' (level {n}) already exists in the design or twice in the system: use another prefix")
        used.add(mn)
        modname[n] = mn

    # ---- instance names (module scope names are shared with nets: everything unique)
    inst_name: dict[str, str] = {}
    for m in members:
        segs = [x for x in re.split(r"\.", m)]
        cand = [_ident(segs[-1])] + [_ident("_".join(segs[-k:])) for k in range(2, len(segs) + 1)]
        nm = next((c for c in cand if c not in used), None)
        k = 2
        while nm is None:
            nm = f"{cand[0]}_{k}" if f"{cand[0]}_{k}" not in used else None
            k += 1
        used.add(nm)
        inst_name[m] = nm
    child_inst: dict[str, str] = {}
    for n in live:
        nm = f"u_{_ident(n)}"
        k = 2
        while nm in used:
            nm = f"u_{_ident(n)}_{k}"
            k += 1
        used.add(nm)
        child_inst[n] = nm

    # ---- IP / clone members: names, ports, parameters (a port with no connection is left open, never guessed)
    mopts: dict[str, dict[str, Any]] = {}
    for nd in nodes.values():
        mopts.update(nd.get("opts") or {})
        for x in [*(nd.get("ips") or []), *(nd.get("clones") or [])]:
            if x["name"] in used:
                raise WrapError(f"instance name '{x['name']}' (level {nd['name']}) is already used in the design or the system")
            used.add(x["name"])
    ex, ip_files, ip_build = _resolve_extras(model, nodes, by_path, ep, ports_of, catalog, defs, warnings)

    # ---- the ports of every member and their groups
    lk = V.links(model, s)
    cons = V.connections(model, s, lk)
    info: dict[tuple[str, str], tuple[str, int]] = {}
    uf: dict[tuple[str, str], tuple[str, str]] = {}
    for m in members:
        inst = by_path[m]
        if mopts.get(m, {}).get("connect") == "later":
            warnings.append(f"{m}: connect later - its ports are left open")
            continue
        for pn in ports_of.get(inst.definition_id, []):
            e = ep.get(f"{m}.{pn}")
            if e is None or e.width is None:
                raise WrapError(f"{m}.{pn}: the width is unknown")
            d = e.direction.value if e.direction is not None else "inout"
            if d not in ("input", "output", "inout"):
                raise WrapError(f"{m}.{pn} is a {d} port: NOT IMPLEMENTED in wrappers")
            info[(m, pn)] = (d, e.width)
            uf[(m, pn)] = (m, pn)

    def find(x: tuple[str, str]) -> tuple[str, str]:
        while uf[x] != x:
            uf[x] = uf[uf[x]]
            x = uf[x]
        return x
    for c in cons:
        a, b = (c["a"], c["a_port"]), (c["b"], c["b_port"])
        if c["direct"] and a in uf and b in uf:
            uf[find(a)] = find(b)
        elif not c["direct"] and a in uf and b in uf:
            warnings.append(f"{a[0]}.{a[1]} - {b[0]}.{b[1]}: connected through logic, not merged (both ports are exposed)")
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for k in info:
        groups.setdefault(find(k), []).append(k)

    const: dict[tuple[str, str], str] = {}
    opened: set[tuple[str, str]] = set()
    sigs: list[dict[str, Any]] = []
    for g in sorted(groups.values()):
        g = sorted(g)
        parts = [g]
        if len(g) > 1 and len({info[k][1] for k in g}) > 1:
            warnings.append("ports of different widths are connected (a slice of a bus): not merged, each is exposed: "
                            + ", ".join(f"{k[0]}.{k[1]}" for k in g[:4]))
            parts = [[k] for k in g]
        for part in parts:
            outside = False
            if len(part) == 1:
                k = part[0]
                r = lk.get(k[0], {}).get(k[1]) or {}
                if info[k][0] == "input" and r.get("tied"):
                    const[k] = str(r["tied"])
                    continue
                if "open" in (r.get("status") or []) and not r.get("peers"):
                    opened.add(k)
                    continue
            for k in part:
                if (lk.get(k[0], {}).get(k[1]) or {}).get("outside"):
                    outside = True
            has_out = any(info[k][0] == "output" for k in part)
            drv = next((k for k in part if info[k][0] == "output"), part[0])
            exposed = len(part) == 1 or not has_out or outside or expose_outputs
            base = f"{inst_name[drv[0]]}_{drv[1]}"
            nm, i = base, 2
            while nm in used:
                nm = f"{base}_{i}"
                i += 1
            used.add(nm)
            mem_s = sorted({k[0] for k in part})
            cs = [[n["name"] for n in ch[m]] for m in mem_s]
            top = next(n for n in cs[0] if all(n in c for c in cs))
            lv: dict[str, str] = {}
            for c in cs:
                for n in c[:len(c) if exposed else c.index(top) + 1]:
                    ds = [info[k][0] for k in part if n in {x["name"] for x in ch[k[0]]}]
                    lv[n] = "inout" if "inout" in ds else "output" if "output" in ds else "input"
            sigs.append({"name": nm, "width": info[part[0]][1], "keys": part, "exposed": exposed, "decl": top, "levels": lv})
    sig_of = {k: sg for sg in sigs for k in sg["keys"]}

    anc = {nd_["name"]: [nd_["name"]] + [u_["name"] for u_ in up_] for nd_, up_ in V._walk(s["root"], [])}
    sig_names = {sg["name"] for sg in sigs}
    xuse: dict[str, dict[str, Any]] = {}
    for nd_ in nodes.values():
        for x_ in [*nd_["ips"], *nd_["clones"]]:
            if x_["connect"] != "now":
                continue
            for pn_, d_, w_ in ex[x_["name"]]["ports"]:
                v_ = x_["connections"].get(pn_, "").strip()
                if not v_ or _CONST.match(v_) or not re.fullmatch(r"[A-Za-z_]\w*", v_) or v_ in sig_names:
                    continue
                if v_ in used:
                    raise WrapError(f"{x_['name']}.{pn_}: '{v_}' is already an instance / module name")
                u_ = xuse.setdefault(v_, {"width": w_, "levels": set(), "drv": set()})
                u_["levels"].add(nd_["name"])
                if d_ != "input":
                    u_["drv"].add(nd_["name"])
    xin: dict[str, dict[str, Any]] = {}      # nets only IP / clone inputs use: input ports of their level and every level above
    for v_, u_ in xuse.items():
        if u_["drv"]:
            if len(u_["levels"]) > 1:
                raise WrapError(f"net '{v_}' is driven in level {sorted(u_['drv'])[0]} and used in {sorted(u_['levels'] - u_['drv'])[:2]}: "
                                "routing a driven net across levels is not supported yet (connect it inside one level)")
            continue
        lv_: set[str] = set()
        for l_ in u_["levels"]:
            lv_ |= set(anc[l_])
        xin[v_] = {"width": u_["width"], "levels": lv_}

    def xports(n_: str) -> list[dict[str, Any]]:
        return [{"name": v_, "width": e_["width"]} for v_, e_ in xin.items() if n_ in e_["levels"]]

    # ---- the text of every live level
    def order(n: str) -> list[str]:
        out: list[str] = []
        for k in nodes[n]["children"]:
            if k["name"] in sub:
                out += order(k["name"])
        return out + [n]
    files: list[dict[str, Any]] = []
    for n in order(s["root"]["name"]):
        node = nodes[n]
        pl = [(sg, sg["levels"][n]) for sg in sigs if n in sg["levels"] and (sg["exposed"] or sg["decl"] != n)] + [(x_, "input") for x_ in xports(n)]
        decls = [sg for sg in sigs if not sg["exposed"] and sg["decl"] == n]
        sigw = {sg["name"]: sg["width"] for sg, _d in pl} | {sg["name"]: sg["width"] for sg in decls}
        instn = ({inst_name[m] for m in node["members"]} | {child_inst[k["name"]] for k in node["children"] if k["name"] in sub}
                 | {x["name"] for x in [*node["ips"], *node["clones"]]})
        loc: dict[str, int] = {}        # nets named by IP / clone connections that no other member of the level drives
        xl: list[str] = []
        for x in [*node["ips"], *node["clones"]]:
            e = ex[x["name"]]
            bad = set(x["connections"]) - {p[0] for p in e["ports"]}
            if bad:
                raise WrapError(f"{x['name']}: no such port(s) {sorted(bad)} of {e['module']}")
            cl = []
            for pn_, _d, w_ in e["ports"]:
                v = x["connections"].get(pn_, "").strip() if x["connect"] == "now" else ""
                if v and not _CONST.match(v) and re.fullmatch(r"[A-Za-z_]\w*", v):
                    if v in instn:
                        raise WrapError(f"{x['name']}.{pn_}: '{v}' is an instance name in level {n}")
                    w0 = sigw.get(v, loc.get(v))
                    if w0 is None:
                        loc[v] = w_
                    elif w0 != w_:
                        warnings.append(f"{x['name']}.{pn_} ({w_} bit(s)) is connected to {v} ({w0} bit(s))")
                cl.append(f".{pn_}({v})")
            pvx = [f".{k}({val})" for k, val in e["params"].items()]
            xl.append(f"    {e['module']}" + (f" #({', '.join(pvx)})" if pvx else "") + f" {x['name']} (")
            xl += [f"        {c_}" + ("," if i < len(cl) - 1 else "") for i, c_ in enumerate(cl)]
            xl.append("    );")
        lines = [f"// Generated by SoC Builder from virtual system '{name}' (level {n}). Connections follow the real design.",
                 "module " + modname[n] + (" (" if pl else " ();")]
        for i, (sg, d) in enumerate(pl):
            lines.append(f"    {d:<6} {_decl(sg['width'])} {sg['name']}" + ("," if i < len(pl) - 1 else ""))
        if pl:
            lines.append(");")
        for sg in decls:
            lines.append(f"    {_decl(sg['width'])} {sg['name']};")
        for v_, w_ in loc.items():
            lines.append(f"    {_decl(w_)} {v_};")
        for m in node["members"]:
            inst = by_path[m]
            mo = mopts.get(m, {})
            pvm = dict(inst.parameter_values) if mo.get("params", "inherit") == "inherit" else {}
            pvm.update(mo.get("set", {}))
            pnames = [p.name for p in model.parameters if p.definition_id == inst.definition_id and not p.is_local]
            if set(mo.get("set", {})) - set(pnames):
                raise WrapError(f"{m}: unknown parameter(s) {sorted(set(mo['set']) - set(pnames))} of {inst.definition_name}")
            pv = [f".{pn_}({pvm[pn_]})" for pn_ in pnames if pn_ in pvm]
            conns = []
            for pn in ports_of.get(inst.definition_id, []):
                k = (m, pn)
                conns.append(f".{pn}({const[k] if k in const else '' if (k in opened or k not in sig_of) else sig_of[k]['name']})")
            lines.append(f"    {inst.definition_name}" + (f" #({', '.join(pv)})" if pv else "") + f" {inst_name[m]} (")
            lines += [f"        {c}" + ("," if i < len(conns) - 1 else "") for i, c in enumerate(conns)]
            lines.append("    );")
        lines += xl
        for k in node["children"]:
            c = k["name"]
            if c not in sub:
                continue
            cp = [sg for sg in sigs if c in sg["levels"] and (sg["exposed"] or sg["decl"] != c)] + xports(c)
            lines.append(f"    {modname[c]} {child_inst[c]} (")
            lines += [f"        .{sg['name']}({sg['name']})" + ("," if i < len(cp) - 1 else "") for i, sg in enumerate(cp)]
            lines.append("    );")
        lines.append("endmodule")
        files.append({"path": f"{directory}/{modname[n]}.sv" if directory else f"{modname[n]}.sv", "module": modname[n], "level": n,
                      "ports": [{"name": sg["name"], "direction": d, "width": sg["width"]} for sg, d in pl],
                      "text": "\n".join(lines) + "\n"})
    return {"name": name, "root": modname[s["root"]["name"]], "directory": directory, "files": files, "ip_files": ip_files, "ip_build": ip_build, "warnings": warnings,
            "signals": [{"name": sg["name"], "width": sg["width"], "exposed": sg["exposed"], "level": sg["decl"],
                         "ports": [f"{k[0]}.{k[1]}" for k in sg["keys"]]} for sg in sigs]}


def write_run(res: dict[str, Any], folder: Any) -> str:
    """Write the wrappers into an output run folder (<project>/out/out_<what>_<date_time>/rtl/): the .sv files and
    rtl.f (compile order: children before the root). Nothing of the project is touched."""
    from pathlib import Path

    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    names = []
    for f in res.get("ip_files", []):
        p = d / f["path"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f["text"], encoding="utf-8")
        if f["source"]:
            names.append(f["path"])
    for f in res["files"]:
        n = Path(f["path"]).name
        (d / n).write_text(f["text"], encoding="utf-8")
        names.append(n)
    (d / "rtl.f").write_text("// wrapper modules of virtual system '" + res["name"] + "' (top: " + res["root"] + ")\n"
                                 + _rtlf_extras(res) + "".join(f"{n}\n" for n in names), encoding="utf-8")
    return d.as_posix()


def operations(res: dict[str, Any]) -> list[dict[str, Any]]:
    """The change-set operations that put the wrappers into the project: new files + their listing in project.yaml."""
    allf = [*res.get("ip_files", []), *res["files"]]      # IP files first: compile order
    ops: list[dict[str, Any]] = [{"operation": "create_file", "file": f["path"], "text": f["text"]} for f in allf]
    srcs = [f["path"] for f in allf if f.get("source", True)]
    op: dict[str, Any] = {"operation": "add_sources", "files": srcs, "language": "systemverilog"}
    langs = {f["path"]: f["language"] for f in allf if f.get("source", True) and f.get("language", "systemverilog") != "systemverilog"}
    libs = {f["path"]: f["library"] for f in allf if f.get("source", True) and f.get("library", "work") != "work"}
    if langs:
        op["languages"] = langs        # VHDL IP files: listed as VHDL, in the library of their IP
    if libs:
        op["libraries"] = libs
    ops.append(op)
    return ops