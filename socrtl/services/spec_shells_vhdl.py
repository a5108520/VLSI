"""The module shells of a draft written as VHDL, translated from the checked SystemVerilog ones.

Only the shapes ``spec_shells`` writes are read: port declarations, ``logic`` nets, port-to-port ``assign``, instances
with named connections. An output port of the top is never read back, so the files are VHDL-93 as well as 2008."""

from __future__ import annotations

import re

from socrtl.services.spec_service import SpecError

_RESERVED = set("""abs access after alias all and architecture array assert attribute begin block body buffer bus case
component configuration constant disconnect downto else elsif end entity exit file for function generate generic group
guarded if impure in inertial inout is label library linkage literal loop map mod nand new next nor not null of on open
or others out package port postponed procedure process pure range record register reject rem report return rol ror
select severity signal shared sla sll sra srl subtype then to transport type unaffected units until use variable wait
when while with xnor xor context default force release""".split())
_DIR = {"input": "in", "output": "out", "inout": "inout"}
_HEAD = "library ieee;\nuse ieee.std_logic_1164.all;\n\n"


def _check(name: str) -> str:
    if name.lower() in _RESERVED or "$" in name or "__" in name or name.startswith("_") or name.endswith("_"):
        raise SpecError(f"'{name}' is not a VHDL name (reserved word, $, leading / trailing / double underscore)")
    return name


def _type(msb: str | None) -> str:
    return f"std_logic_vector({msb} downto 0)" if msb else "std_logic"


def _ports(text: str) -> list[tuple[str, str, str | None]]:
    return [(m[3], m[1], m[2]) for m in re.finditer(r"^    (input|output|inout)\s+logic(?: \[(\d+):0\])? (\w+),?$", text, re.M)]


def _entity(name: str, ports: list[tuple[str, str, str | None]]) -> str:
    body = ";\n".join(f"        {_check(n)} : {_DIR[d]} {_type(w)}" for n, d, w in ports)
    return f"entity {name} is\n" + (f"    port (\n{body}\n    );\n" if ports else "") + f"end entity {name};\n\n"


def to_vhdl(files: dict[str, str]) -> dict[str, str]:
    """{file.vhd: text} and the file list, from the ``.sv`` files of ``build_shells`` (top last)."""
    modules = [(name[:-3], text) for name, text in files.items() if name.endswith(".sv")]
    lower = [n.lower() for n, _t in modules]
    if len(set(lower)) != len(lower):
        raise SpecError("two modules differ only in upper / lower case: VHDL does not tell them apart")
    out: dict[str, str] = {}
    for name, text in modules:
        _check(name)
        ports = _ports(text)
        if len({p[0].lower() for p in ports}) != len(ports):
            raise SpecError(f"{name}: two ports differ only in upper / lower case")
        nets = re.findall(r"^    logic(?: \[(\d+):0\])? (\w+);$", text, re.M)
        assigns = re.findall(r"^    assign (\w+) = (\w+);$", text, re.M)
        notes = re.findall(r"^    // (TODO.*)$", text, re.M)
        lines = [f"    -- {n}" for n in notes] + [f"    {b} <= {a};" for b, a in assigns]
        for module, instance, conn in re.findall(r"^    (\w+) (\w+) \((.*?)\);$", text, re.M | re.S):
            pairs = [f"{pin} => {net or 'open'}" for pin, net in re.findall(r"\.(\w+)\((\w*)\)", conn)]
            label = _check(instance)
            mapping = " port map (\n            " + ",\n            ".join(pairs) + "\n        )" if pairs else ""
            lines.append(f"    {label} : entity work.{module}{mapping};")
        signals = "".join(f"    signal {_check(n)} : {_type(w)};\n" for w, n in nets)
        out[f"{name}.vhd"] = (f"-- {name}: generated from the draft specification; fill in the logic.\n" + _HEAD + _entity(name, ports)
                              + f"architecture rtl of {name} is\n{signals}begin\n" + "".join(x + "\n" for x in lines)
                              + "end architecture rtl;\n")
    listed = [x for x in files if x.endswith(".f")]
    out.update({x: files[x].replace(".sv\n", ".vhd\n") for x in listed})
    return out