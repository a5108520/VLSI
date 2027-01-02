"""A Markdown table of a section to HTML.

    |:--- |:---:| ---:|     the separator row sets the alignment of each column; rows above it are header rows
    {bg:green} text         shades the cell (green, red, yellow, blue, gray)
    first\\second          two lines in one cell
    {merge}                 a line of its own above the table: a cell ">" joins the cell on its left, "^" the cell above
Without {merge} the cells ">" and "^" stay as typed."""

from __future__ import annotations

import re

from socrtl.services import spec_format as F

_BG = {"green": "#dcefd9", "red": "#fbdcdc", "yellow": "#fff3b0", "blue": "#d8e8fb", "gray": "#e5e7eb"}
_SEPARATOR = re.compile(r":?-+:?")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _cell(tag: str, text: str, align: str, cols: int, rows: int) -> str:
    style = [f"text-align:{align}"] if align else []
    shade = re.match(r"\{bg:(\w+)\}\s*", text)
    if shade and shade[1] in _BG:
        text = text[shade.end():]
        style.append(f"background:{_BG[shade[1]]}")
    body = "<br>".join(F.inline(x.strip()) for x in text.split("\\\\"))
    extra = (f' colspan="{cols}"' if cols > 1 else "") + (f' rowspan="{rows}"' if rows > 1 else "") + (
        f' style="{";".join(style)}"' if style else "")
    return f"<{tag}{extra}>{body}</{tag}>"


def table(lines: list[str], merge: bool = False) -> str:
    rows = [_cells(x) for x in lines]
    at = next((n for n, r in enumerate(rows) if n and all(_SEPARATOR.fullmatch(c) for c in r)), None)
    align: list[str] = []
    if at is not None:
        align = ["center" if c.startswith(":") and c.endswith(":") else "right" if c.endswith(":") else
                 "left" if c.startswith(":") else "" for c in rows[at]]
    head = at if at is not None else 1
    body = [r for n, r in enumerate(rows) if n != at and not (at is None and all(_SEPARATOR.fullmatch(c) for c in r))]
    spans: dict[tuple[int, int], list[int]] = {(i, j): [1, 1] for i, r in enumerate(body) for j in range(len(r))}
    if merge:
        headings = min(head, len(body))
        owner: dict[tuple[int, int], tuple[int, int]] = {}
        for i, r in enumerate(body):
            for j, c in enumerate(r):
                source = (i, j - 1) if c == ">" and j else (i - 1, j) if c == "^" and i else None
                if source not in spans and source not in owner:
                    continue
                first = owner.get(source, source)
                if (first[0] < headings) != (i < headings):   # never from the heading into the body
                    continue
                cols, high = spans[first]
                # only a merge that stays a rectangle: one step wider on the first row, or one step lower under its width
                if i == first[0] and j == first[1] + cols and high == 1:
                    cols += 1
                elif first[1] <= j < first[1] + cols and i in (first[0] + high - 1, first[0] + high):
                    if i == first[0] + high:
                        if not all(x < len(body[i]) and body[i][x] in (">", "^") for x in range(first[1], first[1] + cols)):
                            continue
                        high += 1
                else:
                    continue
                spans[first] = [cols, high]
                for y in range(first[0], first[0] + high):
                    for x in range(first[1], first[1] + cols):
                        if (y, x) != first and y <= i:
                            owner[(y, x)] = first
                            spans.pop((y, x), None)

    def row(i: int, tag: str) -> str:
        return "<tr>" + "".join(_cell(tag, c, align[j] if j < len(align) else "", *spans[(i, j)])
                                for j, c in enumerate(body[i]) if (i, j) in spans) + "</tr>"

    top = "".join(row(i, "th") for i in range(min(head, len(body))))
    rest = "".join(row(i, "td") for i in range(min(head, len(body)), len(body)))
    return f'<div class="tw"><table class="grid"><thead>{top}</thead><tbody>{rest}</tbody></table></div>'
