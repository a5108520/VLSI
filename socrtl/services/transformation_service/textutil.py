"""Source-text helpers for turning a semantic change into *minimal* edits.

Pure functions over bytes (no HDL parsing): where does the line end, is there a trailing
comment, where is the comma that follows a list item, how is the surrounding code indented.
They exist so an insertion respects the author's layout and never moves or swallows comments.
"""

from __future__ import annotations

import re

_WS = b" \t"


def line_start(data: bytes, pos: int) -> int:
    return data.rfind(b"\n", 0, pos) + 1


def line_end(data: bytes, pos: int) -> int:
    """Offset of the line terminator (before '\\r\\n' or '\\n') of the line containing ``pos``."""
    i = data.find(b"\n", pos)
    if i < 0:
        return len(data)
    return i - 1 if i > 0 and data[i - 1:i] == b"\r" else i


def indent_of(data: bytes, pos: int) -> bytes:
    ls = line_start(data, pos)
    j = ls
    while j < len(data) and data[j:j + 1] in (b" ", b"\t"):
        j += 1
    return data[ls:j]


def only_ws_before(data: bytes, pos: int) -> bool:
    """True if everything between the start of pos's line and pos is blank."""
    return data[line_start(data, pos):pos].strip(b" \t") == b""


def rest_of_line_is_trivia(data: bytes, pos: int, vhdl: bool = False) -> bool:
    """True if after ``pos`` the line holds only blanks and/or one comment (``vhdl``: `--` comments too)."""
    rest = data[pos:line_end(data, pos)].lstrip(_WS)
    return (rest == b"" or rest.startswith(b"//") or (rest.startswith(b"/*") and rest.rstrip().endswith(b"*/"))
            or (vhdl and rest.startswith(b"--")))


def skip_trivia(data: bytes, pos: int, vhdl: bool = False) -> int:
    """Skip whitespace (incl. newlines) and comments forward from ``pos`` (``vhdl``: `--` comments too)."""
    n = len(data)
    while pos < n:
        c = data[pos:pos + 1]
        if c in (b" ", b"\t", b"\r", b"\n"):
            pos += 1
        elif data.startswith(b"//", pos) or (vhdl and data.startswith(b"--", pos)):
            j = data.find(b"\n", pos)
            pos = n if j < 0 else j + 1
        elif data.startswith(b"/*", pos):
            j = data.find(b"*/", pos + 2)
            pos = n if j < 0 else j + 2
        else:
            break
    return pos


def comma_after(data: bytes, end: int, sep: bytes = b",", vhdl: bool = False) -> int | None:
    """Offset of the separator (',', or ';' between VHDL port declarations) that follows a list item ending at ``end``
    (comments skipped), else None."""
    p = skip_trivia(data, end, vhdl)
    return p if data[p:p + 1] == sep else None


def unit_indent(data: bytes, fallback: bytes = b"    ") -> bytes:
    """Indentation unit used by the file: the first indented line wins (tabs stay tabs)."""
    m = re.search(rb"^([ \t]+)\S", data, re.M)
    return m.group(1) if m else fallback


def removal_span_for_list_item(data: bytes, items: list[tuple[int, int]], index: int, sep: bytes = b",",
                               vhdl: bool = False) -> list[tuple[int, int]]:
    """Byte spans to delete so that ``items[index]`` vanishes from a comma separated list.

    ``items`` are the (start, end) spans of every item in order. Layout is preserved:
    * an item that owns its line(s) is removed together with those lines;
    * otherwise the item and exactly one adjacent comma (and the blanks next to it) go;
    * removing the last item takes the comma that *precedes* it.
    Returns one or two disjoint spans (never overlapping), sorted.
    """
    s, e = items[index]
    last = index == len(items) - 1
    comma = comma_after(data, e, sep, vhdl)
    own_line = only_ws_before(data, s) and rest_of_line_is_trivia(data, comma + 1 if comma is not None else e, vhdl)
    spans: list[tuple[int, int]] = []
    if own_line:
        ls = line_start(data, s)
        le = line_end(data, comma + 1 if comma is not None else e)
        nl = le + (2 if data[le:le + 2] == b"\r\n" else 1 if data[le:le + 1] == b"\n" else 0)
        spans.append((ls, nl))
        if last and index > 0:
            pe = items[index - 1][1]
            pc = comma_after(data, pe, sep, vhdl)
            if pc is not None and pc < s:
                spans.append((pc, pc + 1))
    else:
        if comma is not None and not last:
            k = comma + 1
            while k < len(data) and data[k:k + 1] in (b" ", b"\t"):
                k += 1
            spans.append((s, k))
        elif last and index > 0:
            pe = items[index - 1][1]
            pc = comma_after(data, pe, sep, vhdl)
            if pc is not None and pc < s:
                spans.append((pc, e))
            else:
                spans.append((s, e))
        else:
            spans.append((s, e))
    return sorted(spans)


def item_append_edits(data: bytes, last_item_end: int, close_paren_start: int, text: str,
                      indent: bytes, sep: str = ",") -> list[tuple[int, int, str]]:
    """Edits (start, end, replacement) that add ``text`` as a new comma-separated item after the
    last one, in the author's layout:

    * list spread over lines: ``,`` right after the last item, the new item on its own line
      *after* any trailing comment of that line (so comments are never separated from their item);
    * ``)`` on the same line as the last item: ``, text`` inline.
    """
    if line_start(data, close_paren_start) == line_start(data, last_item_end):
        return [(last_item_end, last_item_end, f"{sep} {text}")]
    eol = line_end(data, last_item_end)
    return [(last_item_end, last_item_end, sep),
            (eol, eol, "\n" + indent.decode() + text)]
