"""Empty SystemVerilog modules from a draft spec: the top with its ports, one shell per block, and the wiring.

Written to ``spec/<name>/rtl/`` only: they join the project when the engineer adds them. A block is instantiated once
under its own name, so ``spec check`` can match it after ``instance:`` is set in spec.yaml.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from socrtl.services.spec_service import SpecError

_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


def _name(value: Any, what: str) -> str:
    s = str(value)
    if not _ID.fullmatch(s):
        raise SpecError(f"{what} '{s}' is not a Verilog identifier")
    return s


def _width(value: Any, what: str) -> int:
    s = str(value if value not in (None, "") else 1)
    if not s.isdigit() or int(s) < 1:
        raise SpecError(f"{what}: width '{s}' must be a number (parameters are not supported yet)")
    return int(s)


def _decl(direction: str, width: int, name: str) -> str:
    rng = f" [{width - 1}:0]" if width > 1 else ""
    return f"    {direction:<6} logic{rng} {name}"


def _module(name: str, ports: list[str], body: list[str], note: str) -> str:
    head = f"module {name} (\n" + ",\n".join(ports) + "\n);\n" if ports else f"module {name};\n"
    return f"// {note}\n// Generated from the draft specification; fill in the logic.\n{head}" + "".join(f"{x}\n" for x in body) + "endmodule\n"


def build_shells(data: dict[str, Any], prefix: str = "") -> dict[str, str]:
    """{file name: text}. SpecError when the lists cannot be turned into legal modules."""
    top = _name(data.get("module"), "module")
    ports = {_name(p.get("name"), "port"): (str(p.get("direction") or "input"), _width(p.get("width"), f"port {p.get('name')}"))
             for p in data.get("ports") or []}
    blocks = {_name(b.get("name"), "block"): b for b in data.get("blocks") or []}
    modules = {n: _name(b.get("module") or n, "module of block") for n, b in blocks.items()}
    if top in modules.values() or len(set(modules.values())) != len(modules):
        raise SpecError("each block needs its own module name, different from the top")
    if set(ports) & set(blocks):
        raise SpecError("a port and a block share a name")
    pins: dict[str, dict[str, tuple[str, int, str]]] = {n: {} for n in blocks}   # block -> pin -> (direction, width, net)
    nets: dict[str, int] = {}
    assigns: list[str] = []
    driven: set[tuple[str, str]] = set()
    for c in data.get("connections") or []:
        a, b = str(c.get("from")), str(c.get("to"))
        label = f"connection {a} -> {b}"
        if a not in ports and a not in blocks or b not in ports and b not in blocks:
            raise SpecError(f"{label}: unknown port or block")
        if a in ports and ports[a][0] == "output" or b in ports and ports[b][0] == "input":
            raise SpecError(f"{label}: goes from an output port or into an input port")
        width = ports[a][1] if a in ports else ports[b][1] if b in ports else _width(c.get("signals"), label)
        if a in ports and b in ports:
            if ports[a][1] != ports[b][1]:
                raise SpecError(f"{label}: the two ports have different widths")
            assigns.append(f"    assign {b} = {a};")
            net = a
        else:
            net = a if a in ports else b if b in ports else f"{a}_to_{b}"
            if a in blocks and b in blocks:
                if net in ports or net in blocks:
                    raise SpecError(f"{label}: the net name {net} is already used")
                nets[net] = width
        if b in ports:
            if (top, b) in driven:
                raise SpecError(f"{label}: {b} already has a driver")
            driven.add((top, b))
        for block, direction in ((a, "output"), (b, "input")):
            if block in blocks:
                if net in pins[block]:
                    raise SpecError(f"{label}: {block} would get the pin {net} twice (one net per block output)")
                pins[block][net] = (direction, width, net)
    body = [f"    logic{f' [{w - 1}:0]' if w > 1 else ''} {n};" for n, w in nets.items()] + assigns
    for name, block in blocks.items():
        copies = int(block.get("copies") or 1)
        if copies > 1:
            body.append(f"    // TODO: the spec plans {copies} copies of {name}; one is instantiated, wire the others")
        conn = ",\n".join(f"        .{p}({net})" for p, (_d, _w, net) in pins[name].items())
        body.append(f"    {modules[name]} {name} (\n{conn}\n    );" if conn else f"    {modules[name]} {name} ();")
    files = {f"{modules[n]}.sv": _module(modules[n], [_decl(d, w, p) for p, (d, w, _n) in pins[n].items()], [],
                                         f"Block {n} of {top}") for n in blocks}
    files[f"{top}.sv"] = _module(top, [_decl(d, w, n) for n, (d, w) in ports.items()], body, f"Top of {top}")
    files[f"{top}.f"] = "".join(f"{prefix}{modules[n]}.sv\n" for n in blocks) + f"{prefix}{top}.sv\n"
    return files


def write_shells(root: Path, ip: str) -> Path:
    """Write the shells of spec/<ip>/ into spec/<ip>/rtl/. Nothing is written when a file already exists."""
    folder = root / "spec" / ip
    try:
        data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as exc:
        raise SpecError(f"cannot read {folder / 'spec.yaml'}: {exc}") from exc
    if not isinstance(data, dict) or not data.get("draft"):
        raise SpecError(f"{ip} is not a draft spec")
    files = build_shells(data, f"spec/{ip}/rtl/")   # filelist paths are read from the project folder
    out = folder / "rtl"
    existing = [n for n in files if (out / n).exists()]
    if existing:
        raise SpecError(f"{out}: {', '.join(existing[:5])} already exist(s): nothing written")
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    return out