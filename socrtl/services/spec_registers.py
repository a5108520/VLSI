"""Registers suggested from RTL: the items of a ``case`` on an address that write or read a signal.

Only a decode that can be read is reported (SystemVerilog / Verilog / VHDL); plain flip-flops are not called registers.
The result is a starting point for the hand-edited table of the spec."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_CONST = r"(?:\d*'[sS]?[hdbo][0-9a-fA-F_xXzZ]+|\d+|'[01])"
_CASE = re.compile(r"\bcase[xz]?\s*\(([^;]*?addr[^;]*?)\)(.*?)\bendcase\b", re.S | re.I)
_ITEM = re.compile(rf"(?m)(?:^|;|\bbegin\b|\bend\b)\s*({_CONST}|[A-Z_][A-Z0-9_]*)\s*:(?!:)")


def _module_text(model: Any, module: str) -> str:
    for f in model.files:
        if not f.path.lower().endswith((".sv", ".v", ".svh")):
            continue
        try:
            text = _COMMENT.sub(" ", Path(f.path).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        found = re.search(rf"\bmodule\s+{re.escape(module)}\b.*?\bendmodule\b", text, re.S)
        if found:
            return found[0]
    return ""


def module_registers(text: str) -> list[dict[str, str]]:
    """offset / name / bits / access / reset of one module's source."""
    params = dict(re.findall(rf"\b(?:localparam|parameter)\b[^=;,()]*?\b([A-Z_][A-Z0-9_]*)\s*=\s*({_CONST})", text))
    found: dict[str, dict[str, str]] = {}
    for _select, body in _CASE.findall(text):
        items = list(_ITEM.finditer(body))
        for i, item in enumerate(items):
            part = body[item.end(): items[i + 1].start() + 1 if i + 1 < len(items) else len(body)]
            offset = params.get(item[1], item[1])
            written = re.findall(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*<?=\s*[^;]*wdata", part, re.I)
            read = re.findall(r"\b\w*rdata\w*\s*<?=\s*(?:\{[^}]*?,\s*)?([A-Za-z_]\w*)", part, re.I)
            for name, access in [(n, "RW") for n in written] + [(n, "RO") for n in read]:
                if re.search(r"rdata|wdata", name, re.I) or name in params:
                    continue
                row = found.setdefault(name, {"offset": offset, "name": name, "access": access})
                if access == "RW":
                    row.update(access="RW", offset=offset)
    for name, row in found.items():
        width = re.search(rf"\b(?:logic|reg|wire|bit)\b\s*(?:signed\s*)?(?:\[([^\]]+):([^\]]+)\])?[^;()]*?\b{name}\b", text)
        row["bits"] = f"{width[1].strip()}:{width[2].strip()}" if width and width[1] else "0" if width else ""
        reset = re.search(rf"\b{name}\s*<=\s*({_CONST})\s*;", text)
        row["reset"] = reset[1] if reset else ""
    return sorted(found.values(), key=lambda r: (r["offset"], r["name"]))


_VCONST = r'(?:[xXbBoO]?"[0-9a-fA-F_]*"|\d+|\'[01]\')'
_VCASE = re.compile(r"\bcase\b([^;]*?addr[^;]*?)\bis\b(.*?)\bend\s+case\b", re.S | re.I)
_VITEM = re.compile(rf"\bwhen\s+({_VCONST}|[A-Za-z]\w*)\s*=>", re.I)


def vhdl_registers(text: str) -> list[dict[str, str]]:
    """offset / name / bits / access / reset of one VHDL architecture (with its entity)."""
    text = re.sub(r"--[^\n]*", " ", text)
    params = {k.lower(): v for k, v in re.findall(rf"\bconstant\s+(\w+)\s*:[^;:]*?:=\s*({_VCONST})", text, re.I)}
    found: dict[str, dict[str, str]] = {}
    for _select, body in _VCASE.findall(text):
        items = list(_VITEM.finditer(body))
        for i, item in enumerate(items):
            end = items[i + 1].start() if i + 1 < len(items) else len(body)
            part = re.split(r"\bwhen\s+others\b", body[item.end():end], flags=re.I)[0]
            if item[1].lower() == "others":
                continue
            offset = params.get(item[1].lower(), item[1])
            written = re.findall(r"\b([A-Za-z]\w*)\s*(?:\([^)]*\))?\s*<=\s*[^;]*wdata", part, re.I)
            read = re.findall(r"\b\w*rdata\w*\s*(?:\([^)]*\))?\s*<=\s*(?:(?:std_logic_vector|resize|unsigned)\s*\(\s*)*([A-Za-z]\w*)", part, re.I)
            for name, access in [(n, "RW") for n in written] + [(n, "RO") for n in read]:
                if re.search(r"rdata|wdata", name, re.I) or name.lower() in params or name.lower() == "others":
                    continue
                row = found.setdefault(name.lower(), {"offset": offset, "name": name, "access": access})
                if access == "RW":
                    row.update(access="RW", offset=offset)
    for row in found.values():
        name = re.escape(row["name"])
        kind = re.search(rf"\b{name}\b[^;:()]*:\s*(?:in\s+|out\s+|inout\s+)?\w+\s*(?:\(\s*(\w+)\s+(?:downto|to)\s+(\w+)\s*\))?", text, re.I)
        row["bits"] = f"{kind[1]}:{kind[2]}" if kind and kind[1] else "0" if kind else ""
        reset = re.search(rf"\b{name}\s*<=\s*(\(\s*others\s*=>\s*'[01]'\s*\)|{_VCONST})\s*;", text, re.I)
        row["reset"] = reset[1] if reset else ""
    return sorted(found.values(), key=lambda r: (r["offset"], r["name"]))


def _vhdl_text(model: Any, module: str) -> str:
    name = re.escape(module.split(".")[-1].split("(")[0])
    out = []
    for f in model.files:
        if not f.path.lower().endswith((".vhd", ".vhdl")):
            continue
        try:
            text = re.sub(r"--[^\n]*", " ", Path(f.path).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        out += [m[0] for m in re.finditer(rf"\bentity\s+{name}\s+is\b.*?\bend\b[^;]*;", text, re.S | re.I)]
        found = re.search(rf"\barchitecture\s+\w+\s+of\s+{name}\s+is\b", text, re.I)
        if found:   # up to the next design unit of the file
            rest = text[found.start():]
            stop = re.search(r"(?m)^\s*(entity|architecture|package|configuration)\s", rest[10:], re.I)
            out.append(rest[: stop.start() + 10] if stop else rest)
    return "\n".join(out)


def suggest_registers(model: Any, instance: str) -> list[dict[str, str]]:
    """The registers of ``instance`` and of EVERY instance below it; ``offset`` is inside its own block."""
    known: dict[str, list[dict[str, str]]] = {}   # module -> rows, so each source is read once
    out = []
    for inst in sorted((i for i in model.instances if i.path == instance or i.path.startswith(instance + ".")),
                       key=lambda i: (i.path.count("."), i.path)):
        module = inst.definition_name
        if module not in known:
            known[module] = (module_registers(_module_text(model, module)) or vhdl_registers(_vhdl_text(model, module)))
        out += [{**r, "block": inst.path[len(instance) + 1:]} for r in known[module]]
    return out
