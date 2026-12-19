"""Virtual system: several instances (any modules, anywhere in the design) placed in a virtual hierarchy of your own.

The RTL is not changed. A virtual system is a tree of levels (each with a kind: none / ordinary / repeated / multi /
layout / custom, as in an IO Studio structure) whose leaves are real instances (``members``)::

    name: sys1
    kind: vsys
    rulesets: [{builtin: baseline.yaml}]        # optional, for every module
    root:
      name: SYS
      kind: ordinary
      children:
        - {name: CPU_SS, kind: ordinary, members: [soc_top.u_cpu, soc_top.u_dma]}
        - {name: GPU_GRP, kind: repeated, copies: [g0, g1, g2, g3], members: [soc_top.u_cluster.u_accel.u_gpu.g_gpc[0].u_gpc]}

The connections between the members are those of the real design: each port of a member is traced outward
(studio.port_links); it meets another member where that member's own trace reaches the same instance port. ``derive``
then builds one IO Studio state per module: its structure is its chain of virtual levels (innermost first), and for each
signal that meets another member the lowest virtual level holding both gives its reach (UPTO / HIUPTO / '-' for HI* of
boundaries not reached / TOP records, as Set reach does), NET / HINET / HIHINET = the RTL net name (proposed, for review).
IO boundaries in a virtual system: the level that directly holds an instance (its first hierarchy level), and every
*layout*, *repeated* and *multi* level; the other levels (none / ordinary / custom above the first) are hierarchy only. In the
module's IO Studio structure the first level becomes the ordinary IO boundary (a repeated / multi one stays repeated / multi), a layout
level above it an IO boundary of its own (kind custom, shown with its name), the others kind none.
Signals that only meet instances outside the system keep the current approach: the RTL net is proposed, the reach is
yours to set. Instances of one module must sit in identically shaped chains (one .io has one structure): otherwise that
module is refused, with the reason. Nothing is guessed: open / tied / through-logic ports are marked as such.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from socrtl.iostudio import iofile as F
from socrtl.iostudio import studio as S

_NAME = re.compile(r"^[A-Za-z_][\w$\[\].]*$")
KNOWN = {"name", "kind", "description", "rulesets", "root", "created", "saved"}
NODE_KEYS = {"name", "kind", "copies", "members", "children", "ips", "clones", "opts"}


class VsysError(ValueError):
    pass


_IDENT = re.compile(r"^[A-Za-z_]\w*$")
_EXTRA_KEYS = {"ip", "version", "of", "name", "params", "params_mode", "connect", "connections"}


def _extra(where: str, x: Any, kind: str, paths: dict[str, Any], taken: set[str]) -> dict[str, Any]:
    """A catalog IP (``ips``) or a clone of a design instance (``clones``) placed in a level of the system.
    connect: ``now`` (``connections``: port -> net name or constant) | ``later`` (every port left open).
    params: overrides; a clone starts from the original's parameter values (params_mode inherit) or the module's defaults."""
    if not isinstance(x, dict):
        raise VsysError(f"{where}: a mapping is expected")
    bad = set(x) - _EXTRA_KEYS
    if bad:
        raise VsysError(f"{where}: unknown key(s) {sorted(bad)}")
    nm = str(x.get("name") or "").strip()
    if not _IDENT.match(nm):
        raise VsysError(f"{where}: 'name' is the instance name (a plain identifier)")
    if nm in taken:
        raise VsysError(f"{where}: instance name {nm} is used twice")
    taken.add(nm)
    out: dict[str, Any] = {"name": nm}
    if kind == "ip":
        ip = str(x.get("ip") or "").strip()
        if not ip:
            raise VsysError(f"{where}: 'ip' is the catalog IP name")
        out.update(ip=ip, version=(str(x["version"]) if x.get("version") else None))
    else:
        of = str(x.get("of") or "").strip()
        if of not in paths:
            raise VsysError(f"{where}: 'of' {of!r} is not an instance of this design")
        pm = x.get("params_mode", "inherit")
        if pm not in ("inherit", "default"):
            raise VsysError(f"{where}: params_mode is inherit or default")
        out.update(of=of, params_mode=pm)
    conn = x.get("connect", "later")
    if conn not in ("now", "later"):
        raise VsysError(f"{where}: connect is now or later")
    for key in ("params", "connections"):
        if x.get(key) is not None and not isinstance(x[key], dict):
            raise VsysError(f"{where}: '{key}' is a mapping")
    out.update(connect=conn, params={str(k): str(v) for k, v in (x.get("params") or {}).items()},
               connections={str(k): str(v) for k, v in (x.get("connections") or {}).items()})
    return out


def _member_opts(nm: str, raw: Any, members: list[str]) -> dict[str, Any]:
    """Per real member of a level: connect inherit (as in the design) | later (ports left open); params inherit (the
    instance's values) | default (the module's), ``set`` overrides."""
    if not isinstance(raw, dict):
        raise VsysError(f"level {nm}: 'opts' is a mapping (instance path -> options)")
    out: dict[str, Any] = {}
    for m, o in raw.items():
        if m not in members:
            raise VsysError(f"level {nm}: options for {m}, which is not an instance placed in this level")
        if not isinstance(o, dict) or set(o) - {"connect", "params", "set"}:
            raise VsysError(f"level {nm}: options of {m}: connect / params / set")
        c, p, st = o.get("connect", "inherit"), o.get("params", "inherit"), o.get("set") or {}
        if c not in ("inherit", "later") or p not in ("inherit", "default") or not isinstance(st, dict):
            raise VsysError(f"level {nm}: options of {m}: connect inherit|later, params inherit|default, set a mapping")
        out[m] = {"connect": c, "params": p, "set": {str(k): str(v) for k, v in st.items()}}
    return out


# ------------------------------------------------------------------------------------------------ the tree
def check(model: Any, spec: Any) -> dict[str, Any]:
    """A cleaned copy of ``spec`` (or VsysError naming what is wrong): names, kinds, copies, members (real instances,
    each once)."""
    if not isinstance(spec, dict):
        raise VsysError("a virtual system is a mapping (name, root)")
    if spec.get("kind", "vsys") != "vsys":
        raise VsysError("not a virtual system (kind: vsys)")
    name = str(spec.get("name") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
        raise VsysError("'name': letters, digits, _ . - (at most 64)")
    extra = set(spec) - KNOWN
    if extra:
        raise VsysError(f"unknown key(s) {sorted(extra)}")
    if not isinstance(spec.get("root"), dict):
        raise VsysError("'root': the outermost level (name, kind, children, members)")
    paths = {i.path: i for i in model.instances}
    seen_names: set[str] = set()
    seen_members: dict[str, str] = {}
    taken: set[str] = set()      # instance names of IP / clone members: unique in the system
    n_extra = [0]

    def node(n: Any, where: str) -> dict[str, Any]:
        if not isinstance(n, dict):
            raise VsysError(f"{where}: a level is a mapping (name, kind, ...)")
        bad = set(n) - NODE_KEYS
        if bad:
            raise VsysError(f"{where}: unknown key(s) {sorted(bad)}")
        nm = str(n.get("name") or "").strip()
        if not _NAME.match(nm):
            raise VsysError(f"{where}: '{nm}' is not a valid level name (letters, digits, _ [ ] .)")
        if nm in seen_names:
            raise VsysError(f"level name {nm} is used twice (level names are unique in a virtual system)")
        seen_names.add(nm)
        kind = n.get("kind") or "none"
        if kind not in S.LEVEL_KINDS:
            raise VsysError(f"level {nm}: kind is one of {', '.join(S.LEVEL_KINDS)}")
        copies = [str(c).strip() for c in (n.get("copies") or []) if str(c).strip()]
        if kind in S.COPY_KINDS:
            if not copies:
                raise VsysError(f"level {nm}: a {kind} level needs its copies / instance names (e.g. g0 g1 g2 g3)")
            try:
                copies = S._names(copies, f"level {nm}: copy names")
            except S.StudioError as exc:
                raise VsysError(str(exc)) from None
        else:
            copies = []
        members = []
        for m in n.get("members") or []:
            m = str(m).strip()
            if m not in paths:
                raise VsysError(f"level {nm}: {m} is not an instance of this design")
            if m in seen_members:
                raise VsysError(f"{m} is placed twice ({seen_members[m]} and {nm})")
            seen_members[m] = nm
            members.append(m)
        kids = n.get("children") or []
        if not isinstance(kids, list):
            raise VsysError(f"level {nm}: 'children' is a list")
        ips = [_extra(f"level {nm} > ip {i + 1}", x, "ip", paths, taken) for i, x in enumerate(n.get("ips") or [])]
        clones = [_extra(f"level {nm} > clone {i + 1}", x, "clone", paths, taken) for i, x in enumerate(n.get("clones") or [])]
        opts = _member_opts(nm, n.get("opts") or {}, members)
        n_extra[0] += len(ips) + len(clones)
        return {"name": nm, "kind": kind, "copies": copies, "members": members, "ips": ips, "clones": clones, "opts": opts,
                "children": [node(k, f"level {nm} > child {i + 1}") for i, k in enumerate(kids)]}

    root = node(spec["root"], "root")
    if not seen_members and not n_extra[0]:
        raise VsysError("place at least one instance (members) in the virtual system")
    rs = spec.get("rulesets")
    if rs is not None and not isinstance(rs, list):
        raise VsysError("'rulesets' is a list")
    return {"name": name, "kind": "vsys", "description": str(spec.get("description") or ""),
            **({"rulesets": rs} if rs is not None else {}), "root": root}


def _walk(n: dict[str, Any], up: list[dict[str, Any]]):
    yield n, up
    for k in n["children"]:
        yield from _walk(k, [n] + up)


def chains(spec: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Per member: its virtual levels, innermost (the level it sits in) first, up to the root."""
    out = {}
    for n, up in _walk(spec["root"], []):
        for m in n["members"]:
            out[m] = [n] + up
    return out


def _shape(chain: list[dict[str, Any]]) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(n["name"], n["kind"], tuple(n["copies"])) for n in chain]


def modules(model: Any, spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Members by module, with the reason a module cannot get one .io (chains of different shapes / no IO boundary)."""
    by_path = {i.path: i for i in model.instances}
    ch = chains(spec)
    out: dict[str, dict[str, Any]] = {}
    for m, c in ch.items():
        mod = by_path[m].definition_name
        out.setdefault(mod, {"module": mod, "instances": [], "chain": [n["name"] for n in c], "error": None})
        out[mod]["instances"].append(m)
    for mod, g in out.items():
        shapes = {tuple(_shape(ch[i])) for i in g["instances"]}
        if len(shapes) > 1:
            g["error"] = (f"one .io describes one module with one structure, but the instances of {mod} sit in different "
                          "virtual chains: " + "; ".join(f"{i}: {' < '.join(n['name'] for n in ch[i])}"
                                                         for i in g["instances"])
                          + " - place them in the same level (or as copies of one repeated level)")
    return out


def is_io(chain: list[dict[str, Any]], j: int) -> bool:
    """Level j (0 = the one holding the instance) of a member's chain is an IO boundary: the first level, or a layout /
    repeated / multi one."""
    return j == 0 or chain[j]["kind"] in IO_LEVEL_KINDS


IO_LEVEL_KINDS = ("layout", "repeated", "multi")


def studio_levels(chain: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The member's chain as an IO Studio structure (see the module doc)."""
    out = []
    for j, n in enumerate(chain):
        if n["kind"] in S.COPY_KINDS:
            kind = n["kind"]
        elif j == 0:
            kind = "ordinary"
        elif n["kind"] == "layout":
            kind = "custom"
        else:
            kind = "none"
        out.append({"name": n["name"], "kind": kind, "copies": n["copies"] if kind in S.COPY_KINDS else []})
    return out


# ------------------------------------------------------------------------------------------------ connections
def links(model: Any, spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Per member, per port name: the real-design links (studio.port_links) and ``members``: the other members it
    meets [{member, port, net, scope, direct}]; ``outside``: instances met that are not members (or contain none)."""
    members = list(chains(spec))
    pl = {m: S.port_links(model, m) for m in members}
    reach: dict[tuple[str, str], list[tuple[str, str]]] = {}     # (instance, port) any member's trace passes -> member, port
    for m, recs in pl.items():
        for r in recs:
            for h in r.get("trace") or []:
                reach.setdefault((h["instance"], h["port"]), []).append((m, r["name"]))
    out: dict[str, dict[str, Any]] = {}
    for m, recs in pl.items():
        per: dict[str, Any] = {}
        for r in recs:
            met, outside = [], []
            for h in r.get("trace") or []:
                if h["level"] > 1 and h["instance"] in pl and h["instance"] != m:   # through a member that contains m
                    met.append({"member": h["instance"], "port": h["port"], "net": h.get("net"), "scope": h.get("scope"),
                                "direct": True, "level": h["level"]})
                for p in h.get("peers") or []:
                    hits = [(o, op) for o, op in reach.get((p["instance"], p["port"]), []) if o != m]
                    if hits:
                        for o, op in hits:
                            met.append({"member": o, "port": op, "net": h.get("net"), "scope": h.get("scope"),
                                        "direct": p.get("direct", True), "level": h["level"]})
                    else:
                        outside.append(f"{p['instance']}.{p['port']}")
            uniq = {(x["member"], x["port"]): x for x in met}
            per[r["name"]] = {**r, "members": list(uniq.values()), "outside": sorted(set(outside))}
        out[m] = per
    for m, per in out.items():          # both ends know: a member containing another one is met from inside only
        for pname, r in per.items():
            for x in r["members"]:
                back = out.get(x["member"], {}).get(x["port"])
                if back is not None and not any(y["member"] == m and y["port"] == pname for y in back["members"]):
                    back["members"].append({**x, "member": m, "port": pname})
    return out


def _reach(ci: list[dict[str, Any]], co: list[dict[str, Any]]) -> int:
    """Reach level of a signal of the member with chain ``ci`` meeting the member with chain ``co``: 1 + the IO
    boundaries of ``ci`` below the lowest level both are in."""
    names = {n["name"] for n in co}
    k = next((j for j, n in enumerate(ci) if n["name"] in names), len(ci))
    return 1 + sum(1 for j in range(k) if is_io(ci, j))


def connections(model: Any, spec: dict[str, Any], lk: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The connections kept between members (each once): a, a_port, b, b_port, net, inside (the lowest common virtual
    level), direct (False = through logic)."""
    lk = lk if lk is not None else links(model, spec)
    ch = chains(spec)
    seen, out = set(), []
    for m, per in lk.items():
        for pname, r in per.items():
            for x in r["members"]:
                key = tuple(sorted([(m, pname), (x["member"], x["port"])]))
                if key in seen:
                    continue
                seen.add(key)
                names = {n["name"] for n in ch[x["member"]]}
                inside = next((n["name"] for n in ch[m] if n["name"] in names), None)
                out.append({"a": m, "a_port": pname, "b": x["member"], "b_port": x["port"], "net": x["net"],
                            "scope": x["scope"], "inside": inside, "direct": x["direct"]})
    return out


def summary(model: Any, spec: Any, with_links: bool = True) -> dict[str, Any]:
    """Check a virtual system and say what derive would do: chains, modules (or why one is refused), connections."""
    s = check(model, spec)
    ch = chains(s)
    mods = modules(model, s)
    res: dict[str, Any] = {"spec": s, "chains": {m: [n["name"] for n in c] for m, c in ch.items()},
                           "modules": list(mods.values())}
    if with_links:
        res["connections"] = connections(model, s)
    return res


# ------------------------------------------------------------------------------------------------ derive
def _prop(row: dict[str, Any], col: str, val: Any, why: str, st: dict[str, Any]) -> None:
    if val:
        S._propose(row, col, str(val), why, st)


def _sfx_names(paths: list[str]) -> list[str]:
    out = []
    for x in S._suffixes(paths):
        n = re.sub(r"\W+", "_", x["suffix"]).strip("_") or "inst"
        out.append(n if not n[0].isdigit() else f"i{n}")
    return out


def derive_module(model: Any, spec: dict[str, Any], module: str, lk: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """One module's IO Studio state from the virtual system (see the module doc)."""
    g = modules(model, spec)[module]
    if g["error"]:
        raise VsysError(g["error"])
    ch = chains(spec)
    insts = g["instances"]
    chain = ch[insts[0]]
    st = S.generate(model, insts, spec.get("rulesets"))
    names = _sfx_names(insts)
    S.set_structure(st, {"mode": "virtual", "module_names": names,
                         "levels": studio_levels(chain)})
    real = dict(zip(names, insts))
    st["vsys"] = {"name": spec["name"], "real": real}
    multi = len(insts) > 1
    plan = S._bnd_plan(st)
    notes: list[str] = []
    by_level: dict[int, list[str]] = {}
    why: dict[str, str] = {}
    counts = {"reach": 0, "outside": 0, "open": 0, "tied": 0, "conflict": 0, "logic": 0}
    for row in st["rows"]:
        try:
            pname = F.PortSpec.parse(row["port"]).name
        except F.IoFormatError:
            continue
        ks: dict[str, int] = {}
        for nm, path in real.items():
            r = lk[path].get(pname)
            if r is None:
                continue
            ncol = f"NET_{nm}" if multi else "NET"
            st_ = r.get("status") or []
            if r["members"]:
                best = max(r["members"], key=lambda x: _reach(ch[path], ch[x["member"]]))
                k = _reach(ch[path], ch[best["member"]])
                ks[nm] = k
                peers = ", ".join(f"{x['member'].rsplit('.', 1)[-1]}.{x['port']}" for x in r["members"][:4])
                _prop(row, ncol, (r.get("net") or "").split(",")[0].strip() or best["net"],
                           f"virtual system {spec['name']}: RTL net {r.get('net')} - meets {peers}", st)
                _prop(row, "CONNECT", "-", "connected in the RTL", st)
                why[row["port"]] = f"meets {peers}; both inside {next(n['name'] for n in ch[path] if n['name'] in {c['name'] for c in ch[best['member']]})}"
                hi_net = best["net"] or r.get("net")
                for j, b in enumerate(plan):
                    if b["cols"] in ("HI", "HIHI") and j + 1 < k and hi_net:
                        for x in b["sfx"]:
                            _prop(row, f"{b['cols']}NET_{x}", hi_net.split(",")[0].strip(),
                                       f"RTL net {hi_net} (meets {peers})", st)
                if not all(x["direct"] for x in r["members"]):
                    counts["logic"] += 1
                    row["cells"].get(ncol, {}).update(note=(row["cells"].get(ncol) or {}).get("note", "")
                                                      + " (through logic: check)")
                if r["outside"]:
                    notes.append(f"{path}.{pname} also meets {', '.join(r['outside'][:3])} outside the system")
            elif "open" in st_ and not r.get("peers"):
                counts["open"] += 1
                if row["direction"] == "output":
                    _prop(row, "CONNECT", "FLT", "the output is not connected in the RTL (intentional floating?)", st)
                _prop(row, "UPTO", "1", "not connected outside the instance", st)
            elif r.get("tied") and not r["members"]:
                counts["tied"] += 1
                _prop(row, "CONNECT", r["tied"], f"tied to {r['tied']} in the RTL", st)
                _prop(row, "UPTO", "1", "tied inside the hierarchy", st)
            elif r.get("net") or r["outside"]:
                counts["outside"] += 1          # the current approach: the RTL net; the reach is yours to set
                if r.get("net"):
                    _prop(row, ncol, r["net"].split(",")[0].strip(),
                               f"RTL net {r['net']}; meets only instances outside the virtual system"
                               + (f" ({', '.join(r['outside'][:3])})" if r["outside"] else "") + ": set the reach", st)
        vals = set(ks.values())
        if len(vals) == 1 and len(ks) == len(real):
            by_level.setdefault(vals.pop(), []).append(row["port"])
        elif len(vals) > 1 or (ks and len(ks) != len(real)):
            counts["conflict"] += 1
            if "UPTO" in st["columns"]:
                row["cells"]["UPTO"] = S._cell(None, "connectivity", "conflict",
                                               note="the instances reach differently: choose one (" +
                                               ", ".join(f"{n}: level {k}" for n, k in ks.items()) + ")")
    tag = "vsys"
    for k, ports in sorted(by_level.items()):
        S.set_reach(st, ports, k, tag=tag)
        counts["reach"] += len(ports)
    for row in st["rows"]:                       # what set_reach decided: proposals for review, with the reason
        for c in row["cells"].values():
            if c.get("op") == tag:
                c.pop("op")
                c["source"], c["status"] = "connectivity", "proposed"
                c["note"] = f"virtual system {spec['name']}: {c['note']} ({why.get(row['port'], '')})"
    for h in st.get("handoff") or []:
        if h.get("WHY", "").startswith("set by you"):
            h["WHY"] = f"virtual system {spec['name']}: " + h["WHY"][len("set by you: "):]
    return {"state": st, "module": module, "instances": insts, "counts": counts, "notes": notes[:50]}


def derive(model: Any, spec: Any, only: list[str] | None = None) -> dict[str, Any]:
    """Every module of the virtual system (``only``: these modules): its state, or the reason it is refused."""
    s = check(model, spec)
    lk = links(model, s)
    out = []
    for mod, g in modules(model, s).items():
        if only and mod not in only:
            continue
        if g["error"]:
            out.append({"module": mod, "instances": g["instances"], "error": g["error"]})
            continue
        try:
            out.append(derive_module(model, s, mod, lk))
        except (VsysError, S.StudioError) as exc:
            out.append({"module": mod, "instances": g["instances"], "error": str(exc)})
    return {"spec": s, "modules": out, "connections": connections(model, s, lk)}


def blank(name: str, instances: list[str]) -> dict[str, Any]:
    """A first virtual system: one ordinary level holding the instances."""
    return {"name": name, "kind": "vsys", "root": {"name": "SYS", "kind": "ordinary", "copies": [],
                                                   "members": list(instances), "children": []}}


def clone(spec: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(spec)
