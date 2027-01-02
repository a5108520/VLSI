"""Reuse between specs and ECRs: tables, figures, code and subsections that carry an anchor ({#id}).

    {{include: spec/dma#tbl-prio}}        embedded when the page is made: edit once, always in step
    [@ecr:ECR0001#fig-qch]                the title of that item and where it is
    copy_item(...)                        the Markdown itself (with its pictures), to edit on its own
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from socrtl.services.spec_format import ANCHOR

OWNER = r"(spec|ecr)/([A-Za-z0-9_-]+)"
INCLUDE = re.compile(rf"(?m)^[ \t]*\{{\{{include:\s*{OWNER}#({ANCHOR})\s*\}}\}}[ \t]*$")
LINK = re.compile(rf"\[@(spec|ecr):([A-Za-z0-9_-]+)#({ANCHOR})\]")


FENCED = re.compile(r"(?ms)(^[ \t]*(?P<f>`{3,})[^\n]*\n.*?(?:^[ \t]*(?P=f)`*[ \t]*$|\Z))")


class ReuseError(Exception):
    pass


def folder_of(spec_dir: Path, kind: str, name: str) -> Path:
    if kind not in ("spec", "ecr") or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ReuseError(f"'{kind}/{name}' is not a spec or an ECR")
    return spec_dir / "ecr" / name if kind == "ecr" else spec_dir / name


def _texts(folder: Path, kind: str) -> list[str]:
    files = [folder / "rationale.md"] if kind == "ecr" else sorted((folder / "sections").glob("*.md"))
    return [f.read_text(encoding="utf-8-sig") for f in files if f.is_file()]


def _items(text: str) -> dict[str, tuple[str, str, str]]:
    """{anchor: (kind, title, Markdown)} of one file."""
    lines, out, fence = text.split("\n"), {}, ""
    inside = []   # is the line inside a fenced block
    for line in lines:
        mark = re.match(r"\s*(`{3,})", line)
        inside.append(bool(fence))
        if mark and not fence:
            fence = mark[1]
        elif mark and mark[1].startswith(fence):
            fence = ""

    def end_of_fence(at: int) -> int:
        n = at + 1
        while n < len(lines) and inside[n]:
            n += 1
        return n

    for n, line in enumerate(lines):
        if inside[n]:
            continue
        head = re.match(rf"(#{{1,4}})\s+(.*?)\s*\{{#({ANCHOR})\}}\s*$", line)
        cap = re.match(rf"(?:Table|Listing):\s*(.*?)\s*\{{#({ANCHOR})\}}\s*$", line)
        fig = re.search(rf"!\[([^\]]*)\]\(images/[^)\s]+\)\{{#({ANCHOR})\}}", line)
        if head:
            stop = n + 1
            while stop < len(lines) and (inside[stop] or not re.match(rf"#{{1,{len(head[1])}}}\s", lines[stop])):
                stop += 1
            out[head[3]] = ("Section", head[2], "\n".join(lines[n:stop]).rstrip())
        elif cap:
            start = n + 1
            while start < len(lines) and not lines[start].strip():
                start += 1
            stop = start
            if start < len(lines) and re.match(r"\s*```", lines[start]):
                stop, kind = end_of_fence(start), "Code / diagram"
            else:
                kind = "Table"
                while stop < len(lines) and (lines[stop].lstrip().startswith("|") or lines[stop].strip() == "{merge}"):
                    stop += 1
            out[cap[2]] = (kind, cap[1], "\n".join(lines[n:stop]).rstrip())
        elif fig:
            out[fig[2]] = ("Figure", fig[1], fig[0])
    return out


def items(spec_dir: Path, kind: str, name: str) -> dict[str, tuple[str, str, str]]:
    folder = folder_of(spec_dir, kind, name)
    if not folder.is_dir():
        raise ReuseError(f"no {kind} '{name}'")
    out: dict[str, tuple[str, str, str]] = {}
    for text in _texts(folder, kind):
        out.update(_items(text.replace("\r\n", "\n")))
    return out


def expand(text: str, spec_dir: Path, seen: tuple[str, ...] = ()) -> str:
    """Includes and cross-document links written out. What cannot be found is said in the page."""
    def find(kind: str, name: str, anchor: str) -> tuple[str, str, str] | None:
        try:
            return items(spec_dir, kind, name).get(anchor)
        except (ReuseError, OSError, UnicodeError):
            return None

    def include(m: re.Match) -> str:
        kind, name, anchor = m.groups()
        key = f"{kind}/{name}#{anchor}"
        found = find(kind, name, anchor)
        if found is None or key in seen or len(seen) > 3:
            return f"{{red:[cannot include {key}]}}"
        body = found[2].replace("](images/", f"](images/~{kind}~{name}~")
        return f"{expand(body, spec_dir, (*seen, key))}\n\n*from {name}*"

    def link(m: re.Match) -> str:
        found = find(*m.groups())
        return f"*{found[1]}* ({m[2]})" if found else f"{{red:[missing reference: {m[2]}#{m[3]}]}}"

    out, at = "", 0   # code stays as typed
    for code in FENCED.finditer(text):
        out += LINK.sub(link, INCLUDE.sub(include, text[at:code.start()])) + code[0]
        at = code.end()
    return out + LINK.sub(link, INCLUDE.sub(include, text[at:]))


def copy_item(spec_dir: Path, kind: str, name: str, anchor: str, to_kind: str, to_name: str) -> str:
    """The Markdown of one item, its pictures copied beside the destination (an existing file is not overwritten)."""
    found = items(spec_dir, kind, name).get(anchor)
    if found is None:
        raise ReuseError(f"{kind}/{name} has no item '{anchor}'")
    source, target = folder_of(spec_dir, kind, name), folder_of(spec_dir, to_kind, to_name)
    if not target.is_dir():
        raise ReuseError(f"no {to_kind} '{to_name}'")
    text = found[2]
    for file in dict.fromkeys(re.findall(r"\]\(images/([A-Za-z0-9_.-]+)\)", text)):
        data = source / "images" / file
        if not data.is_file():
            continue
        stem, dot, ext = file.rpartition(".")
        out, n = target / "images" / file, 2
        while out.exists() and out.read_bytes() != data.read_bytes():
            out, n = target / "images" / f"{stem}_{n}{dot}{ext}", n + 1
        out.parent.mkdir(exist_ok=True)
        shutil.copyfile(data, out)
        text = text.replace(f"](images/{file})", f"](images/{out.name})")
    return text
