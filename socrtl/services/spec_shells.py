"""Empty SystemVerilog modules from a draft spec: the top with its ports, one shell per block, and the wiring.

Written to a new run folder ``out/out_<name>-shells_<date>/rtl/``, never into ``spec/``: they join the project when the engineer adds them. A block is instantiated once
under its own name, so ``spec check`` can match it after ``instance:`` is set in spec.yaml.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from socrtl.services import outputs as OUT
from socrtl.services import spec_interfaces
from socrtl.services.spec_service import SpecError
from socrtl.services.spec_shells_vhdl import to_vhdl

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
    data, bus_pins, found = spec_interfaces.expand(data)
    if found:
        raise SpecError(found[0])
    top = _name(data.get("module"), "module")
    ports = {_name(p.get("name"), "port"): (str(p.get("direction") or "input"), _width(p.get("width"), f"port {p.get('name')}"))
             for p in data.get("ports") or []}
    blocks = {_name(b.get("name"), "block"): b for b in data.get("blocks") or []}
    modules = {n: _name(b.get("module") or n, "module of block") for n, b in blocks.items()}
    real = {n: {str(p["name"]): p for p in b.get("pins") or []} for n, b in blocks.items() if b.get("source") == "rtl"}
    new = [m for n, m in modules.items() if n not in real]   # only these get a shell
    if top in modules.values() or len(set(new)) != len(new) or set(new) & {modules[n] for n in real}:
        raise SpecError("each block needs its own module name, different from the top")
    if set(ports) & set(blocks):
        raise SpecError("a port and a block share a name")
    pins: dict[str, dict[str, tuple[str, int, str]]] = {n: {} for n in blocks}   # block -> pin -> (direction, width, net)
    nets: dict[str, int] = {}
    assigns: list[str] = []
    driven: set[tuple[str, str]] = set()
    for c in data.get("connections") or []:
        label = f"connection {c.get('from')} -> {c.get('to')}"
        (a, adot, apin), (b, bdot, bpin) = (str(c.get(k)).partition(".") for k in ("from", "to"))
        if adot and a not in blocks or bdot and b not in blocks:
            raise SpecError(f"{label}: only a block has pins")
        apin, bpin = (_name(p, "pin") if dot else "" for p, dot in ((apin, adot), (bpin, bdot)))
        if a not in ports and a not in blocks or b not in ports and b not in blocks:
            raise SpecError(f"{label}: unknown port or block")
        if a in ports and ports[a][0] == "output" or b in ports and ports[b][0] == "input":
            raise SpecError(f"{label}: goes from an output port or into an input port")
        apin, bpin = apin or (b if b in ports else ""), bpin or (a if a in ports else "")
        widths = []
        for block, pin, direction in ((a, apin, "output"), (b, bpin, "input")):
            if block in real:
                have = real[block].get(pin)
                if have is None:
                    raise SpecError(f"{label}: {modules[block]} has no pin '{pin}'")
                if have.get("direction") not in (direction, "inout"):
                    raise SpecError(f"{label}: {block}.{pin} is an {have.get('direction')}")
                widths.append(_width(have.get("width"), f"pin {block}.{pin}"))
        widths += [ports[x][1] for x in (a, b) if x in ports]
        if len(set(widths)) > 1:
            raise SpecError(f"{label}: widths differ ({', '.join(map(str, widths))})")
        width = widths[0] if widths else _width(c.get("signals"), label)
        if a in ports and b in ports:
            if ports[a][1] != ports[b][1]:
                raise SpecError(f"{label}: the two ports have different widths")
            assigns.append(f"    assign {b} = {a};")
            net = a
        else:
            net = a if a in ports else b if b in ports else f"{a}_{apin}" if apin else f"{a}_to_{b}"
            if a in blocks and b in blocks:
                if net in ports or net in blocks:
                    raise SpecError(f"{label}: the net name {net} is already used")
                nets[net] = width
        if b in ports:
            if (top, b) in driven:
                raise SpecError(f"{label}: {b} already has a driver")
            driven.add((top, b))
        for block, pin, direction in ((a, apin, "output"), (b, bpin, "input")):
            if block in blocks:
                pin = pin or net
                new = (direction, width, net)
                old = pins[block].get(pin)
                if old and (old != new or direction == "input"):   # one output may feed several places
                    raise SpecError(f"{label}: the pin {block}.{pin} is already connected differently")
                pins[block][pin] = new
    for block, wanted in bus_pins.items():   # every interface signal is a pin, connected or not
        for pin, (direction, width) in wanted.items():
            pins[block].setdefault(pin, (direction, width, ""))
    for name, block in blocks.items():   # pins typed for a planned block exist even while nothing is connected
        for p in (block.get("pins") or []) if name not in real else []:
            pin = _name(p.get("name"), f"pin of {name}")
            direction, width = str(p.get("direction") or "input"), _width(p.get("width"), f"pin {name}.{pin}")
            have = pins[name].setdefault(pin, (direction, width, ""))
            if have[:2] != (direction, width):
                raise SpecError(f"pin {name}.{pin}: typed as {direction} {width} bit, connected as {have[0]} {have[1]} bit")
    body = [f"    logic{f' [{w - 1}:0]' if w > 1 else ''} {n};" for n, w in nets.items()] + assigns
    for name, block in blocks.items():
        copies = int(block.get("copies") or 1)
        if copies > 1:
            body.append(f"    // TODO: the spec plans {copies} copies of {name}; one is instantiated, wire the others")
        conn = ",\n".join(f"        .{p}({net})" for p, (_d, _w, net) in pins[name].items())
        body.append(f"    {modules[name]} {name} (\n{conn}\n    );" if conn else f"    {modules[name]} {name} ();")
    files = {f"{modules[n]}.sv": _module(modules[n], [_decl(d, w, p) for p, (d, w, _n) in pins[n].items()], [],
                                         f"Block {n} of {top}") for n in blocks if n not in real}
    files[f"{top}.sv"] = _module(top, [_decl(d, w, n) for n, (d, w) in ports.items()], body, f"Top of {top}")
    files[f"{top}.f"] = "".join(f"{prefix}{modules[n]}.sv\n" for n in blocks if n not in real) + f"{prefix}{top}.sv\n"
    return files


def write_shells(root: Path, ip: str, vhdl: bool = False) -> Path:
    """Write the shells of spec/<ip>/ into a new run folder; returns its rtl/ folder. Nothing is written for a bad draft."""
    folder = root / "spec" / ip
    try:
        data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as exc:
        raise SpecError(f"cannot read {folder / 'spec.yaml'}: {exc}") from exc
    if not isinstance(data, dict) or not data.get("draft"):
        raise SpecError(f"{ip} is not a draft spec")
    files = build_shells(data)   # fail before a run folder is created
    if vhdl:
        to_vhdl(files)
    manifest = root / "project.yaml"
    project = yaml.safe_load(manifest.read_text(encoding="utf-8-sig")) if manifest.is_file() else {}
    run = OUT.new_run(root, f"{ip}-shells", output_dir=(project or {}).get("output_dir"), scope=ip)
    out = OUT.part(run, "rtl")
    try:
        prefix = out.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:   # output_dir outside the project
        prefix = out.resolve().as_posix()
    out.mkdir(parents=True)
    for name, text in (to_vhdl(build_shells(data, f"{prefix}/")) if vhdl else build_shells(data, f"{prefix}/")).items():   # filelist paths are read from the project folder
        (out / name).write_text(text, encoding="utf-8")
    OUT.record(run, "rtl", out, f"module shells of {ip}")
    return out