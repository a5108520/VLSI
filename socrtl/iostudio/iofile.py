"""Read / write Renesas ``.io`` files without losing anything.

* The title line starts with ``!`` and names the columns in order (F02); columns are always resolved by NAME (F08) - Gen4,
  Gen5 and project headers differ (instance-suffixed ``NET_<inst>``, ``HINET_<inst>``..., unknown ones such as ``COMM``).
* Fields are separated by spaces / tabs, one port record per line (F03). Full-line ``#`` / ``//`` comments and blank lines
  are kept in place (F04; inline comments depend on the format profile and are NOT interpreted: such a token stays a field).
* ``PORT`` may be a scalar, an indexed bit or a range: ``data``, ``data[7]``, ``data[7:0]``, ``data[0:0]`` (F06/F07);
  ``sig[0:0]``, ``sig[0]`` and ``sig`` are kept exactly as written (not interchangeable in every downstream flow).
* Writing: a record that was not changed is written back byte for byte; changed / new records are re-aligned to the
  column widths. A file opened and saved without edits is identical.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PORT_RE = re.compile(r"^(?P<name>[A-Za-z_][\w$]*)(?:\[(?P<msb>-?\d+)(?::(?P<lsb>-?\d+))?\])?$")


class IoFormatError(ValueError):
    pass


@dataclass(frozen=True)
class PortSpec:
    """A PORT field: ``name`` + optional ``[msb]`` / ``[msb:lsb]`` exactly as written."""

    name: str
    msb: int | None = None
    lsb: int | None = None
    form: str = "scalar"          # scalar | bit | range

    @staticmethod
    def parse(text: str) -> "PortSpec":
        m = PORT_RE.match(text.strip())
        if not m:
            raise IoFormatError(f"PORT '{text}': expected name, name[i] or name[msb:lsb]")
        if m.group("msb") is None:
            return PortSpec(m.group("name"))
        msb = int(m.group("msb"))
        if m.group("lsb") is None:
            return PortSpec(m.group("name"), msb, msb, "bit")
        return PortSpec(m.group("name"), msb, int(m.group("lsb")), "range")

    def text(self) -> str:
        if self.form == "scalar":
            return self.name
        if self.form == "bit":
            return f"{self.name}[{self.msb}]"
        return f"{self.name}[{self.msb}:{self.lsb}]"

    def bits(self, default_lsb: int = 0) -> set[int]:
        """Bit indices covered (a scalar covers the whole port: an empty set means 'whole', see ``covers_whole``)."""
        if self.form == "scalar":
            return set()
        lo, hi = sorted((self.msb, self.lsb))
        return set(range(lo, hi + 1))

    @property
    def width(self) -> int | None:
        return None if self.form == "scalar" else abs(self.msb - self.lsb) + 1


@dataclass
class IoRecord:
    cells: dict[str, str]                 # column -> value as written
    line_no: int | None = None            # 1-based line in the loaded file
    raw: str | None = None                # the original line (written back when unchanged)
    extra: list[str] = field(default_factory=list)   # fields beyond the header (reported, kept)

    def port(self) -> PortSpec:
        return PortSpec.parse(self.cells.get("PORT", ""))


@dataclass
class IoDocument:
    columns: list[str]
    records: list[IoRecord]
    title_raw: str = ""
    # every line of the file in order: ("title", text) | ("comment", text) | ("blank", text) | ("record", index)
    layout: list[tuple[str, object]] = field(default_factory=list)
    newline: str = "\n"
    problems: list[str] = field(default_factory=list)   # format problems found while reading (never fatal)

    def column_index(self) -> dict[str, int]:
        return {c: i for i, c in enumerate(self.columns)}


def _is_comment(s: str) -> bool:
    t = s.lstrip()
    return t.startswith("#") or t.startswith("//")


def parse(text: str) -> IoDocument:
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    lines = [ln[:-1] if ln.endswith("\r") else ln for ln in lines]
    doc = IoDocument(columns=[], records=[], newline=newline)
    for no, ln in enumerate(lines, 1):
        if not ln.strip():
            doc.layout.append(("blank", ln))
        elif not doc.columns and ln.lstrip().startswith("!"):
            doc.title_raw = ln
            doc.columns = ln.lstrip()[1:].split()
            if not doc.columns:
                raise IoFormatError(f"line {no}: the title line names no columns")
            dup = sorted({c for c in doc.columns if doc.columns.count(c) > 1})
            if dup:
                doc.problems.append(f"line {no}: duplicate column(s) {', '.join(dup)}")
            doc.layout.append(("title", ln))
        elif _is_comment(ln):
            doc.layout.append(("comment", ln))
        elif not doc.columns:
            raise IoFormatError(f"line {no}: a record before the '!' title line (the title names the columns)")
        else:
            fields = ln.split()
            cells = dict(zip(doc.columns, fields))
            rec = IoRecord(cells=cells, line_no=no, raw=ln, extra=fields[len(doc.columns):])
            if len(fields) < len(doc.columns):
                doc.problems.append(f"line {no}: {len(fields)} fields for {len(doc.columns)} columns "
                                    f"(missing: {', '.join(doc.columns[len(fields):])})")
            if rec.extra:
                doc.problems.append(f"line {no}: {len(rec.extra)} field(s) beyond the {len(doc.columns)} columns: "
                                    f"{' '.join(rec.extra)}")
            if "PORT" in cells:
                try:
                    PortSpec.parse(cells["PORT"])
                except IoFormatError as exc:
                    doc.problems.append(f"line {no}: {exc}")
            doc.layout.append(("record", len(doc.records)))
            doc.records.append(rec)
    if not doc.columns:
        raise IoFormatError("no '!' title line: not an .io file")
    for need in ("ATTR", "PORT"):
        if need not in doc.columns:
            doc.problems.append(f"the title has no {need} column")
    return doc


def _format_record(columns: list[str], cells: dict[str, str], widths: list[int], extra: list[str]) -> str:
    empty = [c for c in columns if not cells.get(c)]
    if empty:     # never invent a value ('-' included): the caller resolves or fills the column explicitly
        raise IoFormatError(f"PORT {cells.get('PORT', '?')}: no value for {', '.join(empty)}")
    vals = [cells[c] for c in columns] + list(extra)
    return " ".join(v.ljust(widths[i]) if i < len(widths) else v for i, v in enumerate(vals)).rstrip()


def title_line(columns: list[str], widths: list[int]) -> str:
    out = ["!" + columns[0].ljust(max(0, widths[0] - 1))] + [c.ljust(widths[i]) for i, c in enumerate(columns) if i]
    return " ".join(out).rstrip()


def widths_for(columns: list[str], rows: list[dict[str, str]]) -> list[int]:
    w = [len(c) + (1 if i == 0 else 0) for i, c in enumerate(columns)]
    for r in rows:
        for i, c in enumerate(columns):
            w[i] = max(w[i], len(r.get(c, "") or ""))
    return w


def write(doc: IoDocument, records: list[IoRecord] | None = None, columns: list[str] | None = None) -> str:
    """The document as text. ``records`` / ``columns`` replace the loaded ones (same IoRecord objects = unchanged lines
    stay byte-identical; a record whose ``raw`` is None is formatted). Records that are new are appended after the last
    record; removed ones disappear with their line."""
    cols = columns or doc.columns
    recs = doc.records if records is None else records
    same_cols = cols == doc.columns
    widths = widths_for(cols, [r.cells for r in recs])
    out: list[str] = []
    placed: set[int] = set()
    by_id = {id(r): r for r in recs}
    for kind, val in doc.layout:
        if kind == "title":
            out.append(doc.title_raw if same_cols else title_line(cols, widths))
        elif kind in ("comment", "blank"):
            out.append(str(val))
        else:
            orig = doc.records[int(val)]
            if id(orig) in by_id:
                placed.add(id(orig))
                out.append(orig.raw if (orig.raw is not None and same_cols) else
                           _format_record(cols, orig.cells, widths, orig.extra))
    if not doc.layout:
        out.append(title_line(cols, widths))
    out.extend(_format_record(cols, r.cells, widths, r.extra) for r in recs if id(r) not in placed)   # new records: at the end
    return doc.newline.join(out) + doc.newline


def new_document(columns: list[str], rows: list[dict[str, str]], header_comment: str | None = None) -> str:
    widths = widths_for(columns, rows)
    out = []
    if header_comment:
        out += [f"# {ln}" if ln else "#" for ln in header_comment.splitlines()]
    out.append(title_line(columns, widths))
    out += [_format_record(columns, r, widths, []) for r in rows]
    return "\n".join(out) + "\n"
