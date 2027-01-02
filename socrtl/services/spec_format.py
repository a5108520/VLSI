"""Formatting of the section text beyond plain Markdown: colour, highlight, links, images, captions and references.

    **bold**  *italic*  ==highlight==  {red:text}  [label](https://...)
    ## Title {#sec-arb}                 a heading that can be referred to
    Table: Channel priorities {#tbl-prio}     on the line above a table
    ![Request path](images/path.png){#fig-path}   a figure from spec/<ip>/images/
    see [@tbl-prio]                     becomes "Table 3-1" with a link
"""

from __future__ import annotations

import base64
import html
import re
from pathlib import Path

COLORS = {"red": "#b42318", "green": "#15803d", "blue": "#1d4ed8", "orange": "#b45309", "purple": "#6d28d9", "gray": "#64748b"}
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml"}
MAX_IMAGE = 5_000_000
ANCHOR = r"[A-Za-z][A-Za-z0-9_-]*"

CSS = """
mark{background:#fff3a3;padding:0 2px}.cap{font-weight:600;color:#0b2a4a;margin:12px 0 4px;font-size:13px}
figure{margin:14px 0;text-align:center}figure img{max-width:100%;height:auto}figcaption{font-weight:600;color:#0b2a4a;font-size:13px}
a.xref{color:#1d4ed8;text-decoration:none}.badref{color:#b42318}
.nbar{text-decoration:overline}.sz-small{font-size:.85em}.sz-large{font-size:1.25em}hr{border:0;border-top:1px solid #cbd5e1;margin:16px 0}
.callout{border-left:4px solid #1d4ed8;background:#eff6ff;padding:8px 12px;margin:10px 0;border-radius:0 4px 4px 0}
.callout.warning{border-color:#b45309;background:#fff7ed}.callout.important{border-color:#b42318;background:#fef2f2}
"""


def inline(text: str) -> str:
    """One line of text to HTML. Everything is escaped first; only the marks above become tags."""
    codes: list[str] = []

    def keep(m: re.Match) -> str:
        codes.append(f"<code>{m.group(1)}</code>")
        return f"\x00{len(codes) - 1}\x00"

    s = re.sub(r"`([^`]+)`", keep, html.escape(text, quote=True))   # marks inside code stay as typed
    s = re.sub(rf"!\[([^\]]*)\]\((images/[^)\s]+)\)(?:\{{#({ANCHOR})\}})?",
               lambda m: f'<figure id="{m.group(3) or ""}" data-fig><img data-src="{m.group(2)}" alt="{m.group(1)}">'
                         f"<figcaption>{m.group(1)}</figcaption></figure>", s)
    s = re.sub(r"\[([^\]@]+)\]\(((?:https?://|mailto:|#)[^)\s]*)\)", r'<a href="\2" rel="noreferrer">\1</a>', s)
    s = re.sub(rf"\[@({ANCHOR})\]", r'<a class="xref" data-ref="\1"></a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<i>\1</i>", s)
    s = re.sub(r"==([^=]+)==", r"<mark>\1</mark>", s)
    # stricter than plain Markdown, so RTL expressions (!a && !b, a ^ b, ~req) stay as typed
    s = re.sub(r"(?<![\w~])~~(?=\S)([^~]+?)(?<=\S)~~(?![\w~])", r"<s>\1</s>", s)
    s = re.sub(r"(?<![\w!])!([A-Za-z_]\w*)!(?![\w!=])", r'<span class="nbar">\1</span>', s)
    s = re.sub(r"(?<=\w)~([\w+-]{1,12})~(?![\w~])", r"<sub>\1</sub>", s)
    s = re.sub(r"(?<=\w)\^([\w+-]{1,12})\^(?![\w^])", r"<sup>\1</sup>", s)
    s = re.sub(r"\{(small|large):([^{}]+)\}", r'<span class="sz-\1">\2</span>', s)
    s = re.sub(r"\{(" + "|".join(COLORS) + r"):([^{}]+)\}",
               lambda m: f'<span style="color:{COLORS[m.group(1)]}">{m.group(2)}</span>', s)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)


def heading(level: int, text: str) -> str:
    m = re.fullmatch(rf"(.*?)\s*\{{#({ANCHOR})\}}", text.strip())
    title, anchor = (m.group(1), m.group(2)) if m else (text, "")
    mark = f' id="{anchor}"' if anchor else ""
    return f"<h{level}{mark}>{inline(title)}</h{level}>"


def caption(line: str) -> str | None:
    """The HTML of a "Table: title {#id}" line, else None."""
    m = re.fullmatch(rf"(Table|Listing):\s*(.*?)\s*(?:\{{#({ANCHOR})\}})?", line.strip())
    if not m or not m.group(2):
        return None
    return f'<div class="cap" id="{m.group(3) or ""}" data-{"tbl" if m.group(1) == "Table" else "code"}>{inline(m.group(2))}</div>'


def number(chapter: int | str, body: str, refs: dict[str, str]) -> str:
    """Number the tables and figures of one chapter ("Table 3-1") and note what each anchor is called in ``refs``."""
    counts = {"Table": 0, "Figure": 0, "Section": 0, "Listing": 0}

    def one(m: re.Match) -> str:
        tag = m.group(0)
        if tag.startswith("<h3"):
            kind = "Section"
        else:
            kind = "Table" if "data-tbl" in tag else "Listing" if "data-code" in tag else "Figure"
        counts[kind] += 1
        label = f"{kind} {chapter}.{counts[kind]}" if kind == "Section" else f"{kind} {chapter}-{counts[kind]}"
        anchor = re.search(r'\bid="([^"]+)"', tag)
        if anchor:
            refs[anchor.group(1)] = label
        return tag

    body = re.sub(r'<h3\b[^>]*>|<div class="cap"[^>]*>|<figure [^>]*>', one, body)
    seen = {"tbl": 0, "code": 0, "fig": 0}

    def label(m: re.Match) -> str:
        key, kind = ("fig", "Figure") if not m.group(1).startswith("<div") else ("code", "Listing") if "data-code" in m.group(1) else ("tbl", "Table")
        seen[key] += 1
        return f"{m.group(1)}{kind} {chapter}-{seen[key]}. "

    return re.sub(r'(<div class="cap"[^>]*>|<figcaption>)', label, body)


def finish(page: str, refs: dict[str, str], folder: Path) -> str:
    """Fill in the references and put the images into the page (one self-contained file)."""
    def ref(m: re.Match) -> str:
        key = m.group(1)
        if key in refs:
            return f'<a class="xref" href="#{key}">{refs[key]}</a>'
        return f'<span class="badref">[missing reference: {key}]</span>'

    def image(m: re.Match) -> str:
        name = html.unescape(m.group(1))
        path, root = (folder / name).resolve(), (folder / "images").resolve()
        other = re.fullmatch(r"images/~(spec|ecr)~([A-Za-z0-9_-]+)~([A-Za-z0-9_.-]+)", name)
        spec_dir = next((p for p in (folder, *folder.parents) if p.name == "spec"), None)
        if other and spec_dir:
            root = (spec_dir / ("ecr" if other[1] == "ecr" else "") / other[2] / "images").resolve()
            path = (root / other[3]).resolve()
        kind = IMAGE_TYPES.get(path.suffix.lower())
        if kind and path.is_relative_to(root) and path.is_file() and path.stat().st_size <= MAX_IMAGE:
            return f'src="data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"'
        return f'src="" data-missing="{m.group(1)}"'

    page = re.sub(rf'<a class="xref" data-ref="({ANCHOR})"></a>', ref, page)
    return re.sub(r'data-src="([^"]+)"', image, page)