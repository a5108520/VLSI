"""Bus interfaces of a draft spec: one row (block, name, protocol, role, widths) stands for all its signals.

    interfaces:  - {block: gpc, name: m_axi, protocol: AXI3, role: master, addr: 40, data: 128, id: 4}
    connections: - {from: gpc.m_axi, to: msys.s_axi}      From = the master side, To = the slave side

``block`` empty = an interface of the specified module itself (there a slave is in From, a master in To).
Extra signals go in ``sideband``: "awuser:8, ruser:4:s2m" (name:width, s2m = slave to master; else master to slave).
USER signals are only there when listed so; AHB is the point-to-point (AHB-Lite) set, without HSEL / HREADYOUT.
"""

from __future__ import annotations

import re
from typing import Any

from socrtl.services.query_service.schematic import model_index

ROLES = ("master", "slave")


def _sig(spec: str, flow: str) -> list[tuple[str, str, str]]:
    """"name:width" words; a width is a number or ADDR, DATA, STRB, ID."""
    return [(name, width or "1", flow) for name, _, width in (w.partition(":") for w in spec.split())]


def _axi_address(ch: str, length: str, lock: str, extra: str) -> list[tuple[str, str, str]]:
    return (_sig(f"{ch}id:ID {ch}addr:ADDR {ch}len:{length} {ch}size:3 {ch}burst:2 {ch}lock:{lock} {ch}cache:4 "
                 f"{ch}prot:3 {extra} {ch}valid", "m2s") + _sig(f"{ch}ready", "s2m"))


def _axi(length: str, lock: str, wid: str, qos: str) -> list[tuple[str, str, str]]:
    return (_axi_address("aw", length, lock, qos.format("aw"))
            + _sig(f"{wid} wdata:DATA wstrb:STRB wlast wvalid", "m2s") + _sig("wready", "s2m")
            + _sig("bid:ID bresp:2 bvalid", "s2m") + _sig("bready", "m2s")
            + _axi_address("ar", length, lock, qos.format("ar"))
            + _sig("rid:ID rdata:DATA rresp:2 rlast rvalid", "s2m") + _sig("rready", "m2s"))


PROTOCOLS: dict[str, list[tuple[str, str, str]]] = {
    "AXI3": _axi("4", "2", "wid:ID", ""),
    "AXI4": _axi("8", "1", "", "{0}qos:4 {0}region:4"),
    "AXI4-Lite": (_sig("awaddr:ADDR awprot:3 awvalid", "m2s") + _sig("awready", "s2m")
                  + _sig("wdata:DATA wstrb:STRB wvalid", "m2s") + _sig("wready", "s2m")
                  + _sig("bresp:2 bvalid", "s2m") + _sig("bready", "m2s")
                  + _sig("araddr:ADDR arprot:3 arvalid", "m2s") + _sig("arready", "s2m")
                  + _sig("rdata:DATA rresp:2 rvalid", "s2m") + _sig("rready", "m2s")),
    "AHB": (_sig("haddr:ADDR htrans:2 hwrite hsize:3 hburst:3 hprot:4 hmastlock hwdata:DATA", "m2s")
            + _sig("hrdata:DATA hready hresp", "s2m")),
    "AXI4-Stream": (_sig("tdata:DATA tstrb:STRB tkeep:STRB tlast tid:ID tdest:4 tvalid", "m2s") + _sig("tready", "s2m")),
    "APB": (_sig("psel penable pwrite paddr:ADDR pwdata:DATA pstrb:STRB pprot:3", "m2s")
            + _sig("prdata:DATA pready pslverr", "s2m")),
}
DEFAULTS = {"addr": 32, "data": 32, "id": 4}


def _number(row: dict[str, Any], key: str) -> int | None:
    text = str(row.get(key) or "").strip() or str(DEFAULTS[key])
    return int(text) if text.isdigit() and int(text) > 0 else None


def sidebands(row: dict[str, Any]) -> list[tuple[str, int, str]] | None:
    """(name, width, flow) of the ``sideband`` text, sorted by name; None when it cannot be read."""
    out: dict[str, tuple[str, int, str]] = {}
    used = {n for n, _w, _f in PROTOCOLS[row["protocol"]]}
    for word in filter(None, (w.strip() for w in str(row.get("sideband") or "").split(","))):
        m = re.fullmatch(r"([A-Za-z_]\w*)(?:\s*:\s*([1-9]\d*))?(?:\s*:\s*(m2s|s2m))?", word)
        if not m or m[1] in used or m[1] in out:
            return None
        out[m[1]] = (m[1], int(m[2] or 1), m[3] or "m2s")
    return [out[n] for n in sorted(out)]


def prefix_of(row: dict[str, Any]) -> str:
    """What stands before every signal name: the typed prefix, else "<name>_"."""
    return str(row.get("prefix") or "").strip() or f"{row['name']}_"


def signals(row: dict[str, Any]) -> list[tuple[str, int, str]]:
    """(signal name with the interface prefix, width, flow) of one valid interface row."""
    addr, data, ident = (_number(row, k) for k in ("addr", "data", "id"))
    widths = {"ADDR": addr, "DATA": data, "STRB": data // 8, "ID": ident}
    start = prefix_of(row)
    return [(f"{start}{n}", widths.get(w) or int(w), flow) for n, w, flow in PROTOCOLS[row["protocol"]]] + [
        (f"{start}{n}", w, flow) for n, w, flow in sidebands(row) or []]


def rtl_buses(model: Any, module: str, path: str | None = None) -> list[dict[str, Any]]:
    """The AXI / AHB / APB interfaces detected on ``module`` (the instance at ``path``, else the first), with the real port of each signal."""
    ix = model_index(model)
    if path is None:
        inst = min((i for i in model.instances if i.definition_name == module), key=lambda i: i.path, default=None)
    else:
        inst = ix.inst.get(path)
        inst = inst if inst is not None and inst.definition_name == module else None
    if inst is None:
        return []
    mine = ix.eps_of.get(inst.id, ())
    widths = {e.id: e.width or 1 for e in mine}
    ports = {e.name: e.width or 1 for e in mine}
    out = []
    for g in ix.bus_by_inst.get(inst.id, ()):
        if g.protocol not in PROTOCOLS or g.role not in ROLES:
            continue
        members = {m.name: [m.port_name, widths.get(m.endpoint_id, 1)] for m in g.members}
        protocol, wid = g.protocol, f"{g.prefix or ''}wid"
        if protocol == "AXI4" and wid in ports:   # WID exists in AXI3 only
            protocol, members["wid"] = "AXI3", [wid, ports[wid]]
        row = {"name": g.name, "protocol": protocol, "role": g.role, "members": members}
        for key, param in (("addr", "ADDR_WIDTH"), ("data", "DATA_WIDTH"), ("id", "ID_WIDTH")):
            if g.parameters.get(param):
                row[key] = g.parameters[param]
        out.append(row)
    return out


def all_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The typed interface rows and the interfaces of the blocks taken from RTL."""
    return list(data.get("interfaces") or []) + [{**r, "block": str(b.get("name"))}
                                                for b in data.get("blocks") or [] for r in b.get("bus") or []]


def _by_member(row: dict[str, Any]) -> dict[str, tuple[str, int, str]]:
    """{standard signal name: (pin, width, flow)}."""
    if "members" in row:
        flows = {n: f for n, _w, f in PROTOCOLS[row["protocol"]]}
        return {m: (pin, int(width), flows[m]) for m, (pin, width) in row["members"].items() if m in flows}
    return {pin[len(prefix_of(row)):]: (pin, width, flow) for pin, width, flow in signals(row)}


def expand(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, tuple[str, int]]], list[str]]:
    """(data with every interface written out as ports and connections,
    {block: {pin: (direction, width)}} of all interface pins, problems)."""
    rows = all_rows(data)
    if not rows:
        return data, {}, []
    problems: list[str] = []
    blocks = {str(b.get("name")): b for b in data.get("blocks") or []}
    found: dict[str, dict[str, Any]] = {}
    pins: dict[str, dict[str, tuple[str, int]]] = {}
    ports = list(data.get("ports") or [])
    for row in rows:
        block, name = str(row.get("block") or ""), str(row.get("name") or "")
        end = f"{block}.{name}" if block else name
        bad = (not name and "no name" or row.get("protocol") not in PROTOCOLS and f"unknown protocol {row.get('protocol')}"
               or row.get("role") not in ROLES and "role must be master or slave"
               or block and block not in blocks and f"no block named {block}"
               or block and blocks[block].get("source") == "rtl" and "members" not in row and "a block from RTL has its own interfaces"
               or any(_number(row, k) is None for k in DEFAULTS) and "addr, data and id must be numbers"
               or row.get("prefix") and not re.fullmatch(r"[A-Za-z_]\w*", str(row["prefix"]).strip()) and "prefix: letters, digits and _ only"
               or _number(row, "data") % 8 and "data width must be a multiple of 8"
               or sidebands(row) is None and "sideband is a list of name:width or name:width:s2m, with names not used by the protocol" or end in found and "defined twice")
        if bad:
            problems.append(f"interface {end}: {bad}")
            continue
        found[end] = row
        if "members" in row:   # real pins of an RTL module
            continue
        for signal, width, flow in signals(row):
            direction = "output" if (flow == "m2s") == (row["role"] == "master") else "input"
            if block:
                pins.setdefault(block, {})[signal] = (direction, width)
            else:
                ports.append({"name": signal, "direction": direction, "width": str(width)})
    connections: list[dict[str, Any]] = []
    for c in data.get("connections") or []:
        a, b = str(c.get("from")), str(c.get("to"))
        if a not in found and b not in found:
            connections.append(c)
            continue
        label = f"connection {a} -> {b}"
        if a not in found or b not in found:
            problems.append(f"{label}: an interface connects to an interface only")
            continue
        x, y = found[a], found[b]
        # inside the module, its own slave interface drives like a master
        drives = lambda r: r["role"] == ("master" if r.get("block") else "slave")   # noqa: E731
        differ = [k for k in (("data",) if x["protocol"] == "AXI4-Stream" else ("data", "addr")) if _number(x, k) != _number(y, k)]
        if not drives(x) or drives(y):
            problems.append(f"{label}: From must be the master side and To the slave side")
        elif x["protocol"] != y["protocol"]:
            problems.append(f"{label}: protocols differ ({x['protocol']}, {y['protocol']}): a bridge is needed")
        elif differ:
            problems.append(f"{label}: {' and '.join(differ)} width differ: a converter is needed")
        elif x["protocol"] in ("AXI3", "AXI4") and _number(x, "id") != _number(y, "id"):
            problems.append(f"{label}: id widths differ ({_number(x, 'id')}, {_number(y, 'id')})")
        elif sidebands(x) != sidebands(y):
            problems.append(f"{label}: sideband signals differ: both ends need the same names, widths and directions")
        else:
            left, right = _by_member(x), _by_member(y)
            for member in (m for m in left if m in right):
                (sa, width, flow), (sb, other, _f) = left[member], right[member]
                if width != other:
                    problems.append(f"{label}: {member} is {width} bit(s) on one side and {other} on the other")
                    continue
                ea = f"{x['block']}.{sa}" if x.get("block") else sa
                eb = f"{y['block']}.{sb}" if y.get("block") else sb
                source, target = (ea, eb) if flow == "m2s" else (eb, ea)
                connections.append({"from": source, "to": target, "signals": width})
    return {**data, "ports": ports, "connections": connections}, pins, problems