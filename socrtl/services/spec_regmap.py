"""Register tables of a spec: import from CSV, IP-XACT or SystemRDL, and a bit-field picture per register.

SystemRDL: only ``reg { field {...} name[msb:lsb] = reset; ... } NAME @ offset;`` written in place. Anything else that
holds registers (named reg types, arrays, regfiles) is refused, so nothing is silently left out."""

from __future__ import annotations

import csv
import html
import io
import re
import xml.etree.ElementTree as ET

HEAD = ("Offset", "Name", "Bits", "Access", "Reset", "Description")


class RegError(ValueError):
    pass


def _number(text: str) -> int | None:
    t = (text or "").strip().replace("_", "")
    m = re.fullmatch(r"(?:\d*'([hdbHDB])|(0[xX])|(#))?([0-9a-fA-F]+)", t)
    if not m:
        return None
    base = 16 if m[2] or m[3] else {"h": 16, "b": 2}.get((m[1] or "d").lower(), 10)
    try:
        return int(m[4], base)
    except ValueError:
        return None


def from_csv(text: str) -> list[list[str]]:
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows:
        raise RegError("the file is empty")
    head = [c.strip().lower() for c in rows[0]]
    if "name" not in head or "offset" not in head:
        raise RegError("the first line must name the columns, at least Offset and Name")
    at = [head.index(h.lower()) if h.lower() in head else None for h in HEAD]
    return [[r[i].strip() if i is not None and i < len(r) else "" for i in at] for r in rows[1:] if any(c.strip() for c in r)]


def from_ipxact(text: str) -> list[list[str]]:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise RegError("XML with a DOCTYPE is not read")
    try:
        root = ET.fromstring(text.lstrip("\ufeff"))
    except ET.ParseError as exc:
        raise RegError(f"not XML: {exc}") from exc
    tag = lambda e: e.tag.rsplit("}", 1)[-1]   # noqa: E731 - any IP-XACT version
    child = lambda e, n: next((c for c in e if tag(c) == n), None)   # noqa: E731

    def value(e: ET.Element | None, name: str) -> str:
        found = child(e, name) if e is not None else None
        return (found.text or "").strip() if found is not None else ""

    access = {"read-write": "RW", "read-only": "RO", "write-only": "WO"}
    if any(tag(e) == "registerFile" for e in root.iter()):
        raise RegError("register files are not read: export a flat register list")
    out = []
    for reg in (e for e in root.iter() if tag(e) == "register"):
        offset, name = _number(value(reg, "addressOffset")), value(reg, "name")
        if offset is None or child(reg, "dim") is not None:
            raise RegError(f"register '{name}': a numeric addressOffset and no arrays are needed")
        fields = [e for e in reg if tag(e) == "field"]
        for f in fields or [reg]:
            lsb, width = _number(value(f, "bitOffset") or "0"), _number(value(f, "bitWidth") or value(reg, "size") or "32")
            if lsb is None or not width:
                raise RegError(f"register '{name}': bitOffset and bitWidth must be numbers")
            reset = value(child(child(f, "resets"), "reset") if child(f, "resets") is not None else child(f, "reset"), "value")
            mode = value(f, "access") or value(reg, "access")
            if value(f, "modifiedWriteValue") == "oneToClear":
                mode = "W1C"
            about = value(f, "description")
            if f is not reg:
                about = f"{value(f, 'name')}: {about}" if about else value(f, "name")
            out.append([f"0x{offset:02X}", name, f"{lsb + width - 1}:{lsb}" if width > 1 else str(lsb),
                        access.get(mode, mode), reset, about])
    return out


def from_systemrdl(text: str) -> list[list[str]]:
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    block = re.compile(r"\breg\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*([A-Za-z_]\w*)\s*@\s*(0[xX][0-9a-fA-F_]+|\d+)\s*;", re.S)
    field = re.compile(r"\bfield\s*\{([^{}]*)\}\s*([A-Za-z_]\w*)\s*(?:\[\s*(\d+)\s*(?::\s*(\d+)\s*)?\])?\s*(?:=\s*([\w']+))?\s*;", re.S)
    regs = list(block.finditer(text))
    if len(re.findall(r"\breg\b", text)) != len(regs) or re.search(r"\bregfile\b", text):
        raise RegError("only reg { ... } NAME @ offset; written in place is read (no reg types, arrays or regfiles)")
    out = []
    for m in regs:
        fields = list(field.finditer(m[1]))
        if len(re.findall(r"\bfield\b", m[1])) != len(fields):
            raise RegError(f"register '{m[2]}': a field could not be read")
        next_bit = 0
        for f in fields:
            props = dict(re.findall(r"\b(\w+)\s*=\s*(\"[^\"]*\"|\w+)", f[1]))
            if f[3] is None:
                msb = lsb = next_bit
            elif f[4] is None:   # [width]
                lsb, msb = next_bit, next_bit + int(f[3]) - 1
            else:
                msb, lsb = max(int(f[3]), int(f[4])), min(int(f[3]), int(f[4]))
            next_bit = msb + 1
            sw, onwrite = props.get("sw", "rw"), props.get("onwrite", "")
            mode = "W1C" if onwrite == "woclr" or "woclr" in f[1].split() else {"rw": "RW", "r": "RO", "w": "WO"}.get(sw, sw)
            about = props.get("desc", "").strip('"')
            out.append([f"0x{_number(m[3]):02X}", m[2], f"{msb}:{lsb}" if msb != lsb else str(lsb), mode, f[5] or "",
                        f"{f[2]}: {about}" if about else f[2]])
    return out


def import_rows(name: str, text: str) -> list[list[str]]:
    kind = name.lower().rsplit(".", 1)[-1]
    reader = {"csv": from_csv, "xml": from_ipxact, "rdl": from_systemrdl}.get(kind)
    if reader is None:
        raise RegError("choose a .csv, IP-XACT .xml or SystemRDL .rdl file")
    rows = reader(text)
    if not rows:
        raise RegError("no register found in the file")
    return rows


def table(rows: list[list[str]]) -> str:
    cell = lambda v: re.sub(r"\s+", " ", v).replace("|", "/")   # noqa: E731
    return "\n".join(["| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD)]
                     + ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows])


def registers(markdown_text: str) -> dict[tuple[str, str], list[tuple[int, int, str, str]]]:
    """{(offset, name): [(msb, lsb, field, access)]} of the register tables in ``markdown_text``."""
    regs: dict[tuple[str, str], list[tuple[int, int, str, str]]] = {}
    columns: list[str] = []
    above = ("", "")   # offset and name of the row above: a blank or "^" cell continues it
    for line in re.sub(r"(?ms)^[ \t]*(`{3,}).*?^[ \t]*\1`*[ \t]*$", "", markdown_text).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.strip().startswith("|") else []
        if not cells:
            columns, above = [], ("", "")
            continue
        if {"Offset", "Name", "Bits"} <= set(cells):
            columns = cells
            continue
        row = dict(zip(columns, cells))
        if columns and row.get("Bits"):
            for key, was in zip(("Offset", "Name"), above):
                if row.get(key, "") in ("", "^"):
                    row[key] = was
            above = (row.get("Offset", ""), row.get("Name", ""))
        bits = re.fullmatch(r"\[?\s*(\d+)\s*(?::\s*(\d+))?\s*\]?", row.get("Bits", ""))
        if bits and row.get("Name"):
            msb, lsb = int(bits[1]), int(bits[2] if bits[2] is not None else bits[1])
            if 0 <= lsb <= msb < 128:
                label = row.get("Description", "").split(":")[0]
                label = label if re.fullmatch(r"[A-Za-z_]\w*", label) else ""
                regs.setdefault((row.get("Offset", ""), row["Name"]), []).append((msb, lsb, label, row.get("Access", "")))
    return regs


def problems(markdown_text: str) -> list[str]:
    """Registers sharing an address, fields sharing bits, and offsets that are not a multiple of 4."""
    out, at = [], {}
    for (offset, name), fields in registers(markdown_text).items():
        address = _number(offset)
        if address is None:
            out.append(f"register {name}: offset '{offset}' is not a number")
            continue
        if address % 4:
            out.append(f"register {name}: offset {offset} is not a multiple of 4")
        if address in at and at[address] != name:
            out.append(f"registers {at[address]} and {name}: same offset {offset}")
        at.setdefault(address, name)
        used = 0
        for msb, lsb, _label, _mode in fields:
            bits = ((1 << (msb - lsb + 1)) - 1) << lsb
            if used & bits:
                out.append(f"register {name}: bits [{msb}:{lsb}] are used twice")
            used |= bits
    return out


def bitfields(markdown_text: str) -> str:
    """One 32-bit (or wider) picture per register of the register tables in ``markdown_text``."""
    regs = registers(markdown_text)
    out = []
    for (offset, name), fields in regs.items():
        width = 32 if max(f[0] for f in fields) < 32 else 64 if max(f[0] for f in fields) < 64 else 128
        step = 640 / width
        parts = [f'<rect x="1" y="16" width="640" height="34" fill="#f1f5f9" stroke="#475569"/>']
        for msb, lsb, label, mode in fields:
            x, w = 1 + (width - 1 - msb) * step, (msb - lsb + 1) * step
            text = html.escape(" ".join(t for t in (label, mode) if t))
            if len(label + mode) * 6 > w:
                text = html.escape(mode) if len(mode) * 6 <= w else ""
            parts.append(f'<rect x="{x:.1f}" y="16" width="{w:.1f}" height="34" fill="#d8e8fb" stroke="#475569"><title>'
                         f"{html.escape(f'{label} [{msb}:{lsb}] {mode}')}</title></rect>"
                         f'<text x="{x + w / 2:.1f}" y="37" font-size="10" text-anchor="middle">{text}</text>')
            parts.append(f'<text x="{x + 1:.1f}" y="12" font-size="9">{msb}</text>')
            if msb != lsb:
                parts.append(f'<text x="{x + w - 1:.1f}" y="12" font-size="9" text-anchor="end">{lsb}</text>')
        out.append(f"<h4>{html.escape(name)} <code>{html.escape(offset)}</code></h4>"
                   f'<div style="overflow-x:auto"><svg viewBox="0 0 642 52" width="642" style="max-width:100%;height:auto" '
                   f'role="img" aria-label="Bit fields of {html.escape(name)}">{"".join(parts)}</svg></div>')
    return "".join(out)