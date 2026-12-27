"""`spec export`: one self-contained HTML from the section template, spec.yaml and sections/*.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from socrtl.model.schema import DesignModel
from socrtl.services import outputs as OUT
from socrtl.services.export_service import dossier as D
from socrtl.services.spec_service import SpecError, load_template


def _inline(text: str) -> str:
    s = D._esc(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)


def markdown(text: str) -> str:
    """The Markdown the section files use: headings, tables, lists, fenced code, paragraphs. Comments are dropped."""
    out: list[str] = []
    block: list[str] = []
    kind = ""
    code: list[str] | None = None

    def flush() -> None:
        nonlocal kind
        if kind == "table":
            rows = [[c.strip() for c in x.strip().strip("|").split("|")] for x in block]
            rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            head = "".join(f"<th>{_inline(c)}</th>" for c in rows[0]) if rows else ""
            body = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            out.append(f'<div class="tw"><table class="grid"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
        elif kind == "list":
            out.append("<ul>" + "".join(f"<li>{_inline(x.lstrip()[2:])}</li>" for x in block) + "</ul>")
        elif kind == "p":
            out.append(f"<p>{_inline(' '.join(x.strip() for x in block))}</p>")
        block.clear()
        kind = ""

    for line in re.sub(r"<!--.*?-->", "", text, flags=re.S).splitlines():
        if line.lstrip().startswith("```"):
            if code is None:
                flush()
                code = []
            else:
                out.append(f'<pre class="code">{D._esc(chr(10).join(code))}</pre>')
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        head = re.match(r"(#{1,4})\s+(.*)", line)
        if head or not line.strip():
            flush()
            if head:
                level = len(head.group(1)) + 1
                out.append(f"<h{level}>{_inline(head.group(2))}</h{level}>")
            continue
        now = "table" if line.lstrip().startswith("|") else "list" if line.lstrip().startswith(("- ", "* ")) else "p"
        if kind and now != kind:
            flush()
        kind = now
        block.append(line)
    flush()
    if code is not None:
        out.append(f'<pre class="code">{D._esc(chr(10).join(code))}</pre>')
    return "".join(out)


def _table(head: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return '<div class="empty">None.</div>'
    th = "".join(f"<th>{D._esc(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{D._esc(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table class="grid"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _generated(source: str, model: DesignModel, data: dict[str, Any], schematic: dict[str, Any] | None = None) -> str:
    root = D._root(model, data.get("instance"))
    ports = data.get("ports") or []

    def port_table(rows: list[dict[str, Any]]) -> str:
        return _table(["Port", "Direction", "Width", "Description"],
                      [[p.get("name", ""), p.get("direction", ""), p.get("width", ""), p.get("description", "")] for p in rows])

    if source == "interfaces":
        return D._top_interfaces(model, root) + "<h3>Ports</h3>" + port_table(ports)
    if source == "clocks_resets":   # recognised by port name
        return port_table([p for p in ports if D._guess_kind(str(p.get("name", ""))) in ("clock", "reset")])
    if source == "parameters":
        return D._params_v2(model, data.get("instance"))
    if source == "schematic":   # the diagram layout only exists in the GUI
        picture = (f'<div class="sch">{D.render_svg(D.from_payload(schematic))}</div>' if schematic else
                   '<div class="empty">No diagram: export from the GUI with this block open in the schematic.</div>')
        return (picture
                + _table(["Block", "Module", "State"], [[b.get("name"), b.get("module"), b.get("state")]
                                                        for b in data.get("blocks") or []]))
    return f'<div class="empty">No generator for "{D._esc(source)}".</div>'


def render_spec(model: DesignModel, root: Path, ip: str, schematic: dict[str, Any] | None = None) -> str:
    folder = root / "spec" / ip
    try:
        data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise SpecError(f"cannot read {folder / 'spec.yaml'}: {exc}") from exc
    _version, sections = load_template(root)
    body = []
    for no, s in enumerate(sections, 1):
        sid = s["id"]
        written = folder / "sections" / f"{sid}.md"
        html = _generated(str(s.get("source", "")), model, data, schematic) if s["type"] == "generated" else ""
        if written.is_file():
            text = re.sub(r"\A\s*# .*\n", "", written.read_text(encoding="utf-8-sig"))   # the title is the section's
            html += markdown(text)
        body.append(D._sec(f"sec-{sid}", no, str(s.get("title") or sid), html or '<div class="empty">Not written.</div>'))
    history = data.get("history") or []
    if history:
        rows = [[h.get("rev"), h.get("ecr"), ", ".join(h.get("blocks") or []), h.get("summary")] for h in history]
        body.append(D._sec("sec-history", len(body) + 1, "Revision history", _table(["Rev", "ECR", "Blocks", "Summary"], rows)))
    used = {s["id"] for s in sections}
    unused = sorted(p.name for p in (folder / "sections").glob("*.md") if p.stem not in used)
    note = f'<div class="note warn">Not in the template, so not shown: {D._esc(", ".join(unused))}</div>' if unused else ""
    title = f"{ip} · implementation specification"
    head = (f'<header class="hub"><h1>{D._esc(ip)} <span>· Implementation specification</span></h1><div class="meta">'
            f'<span class="pill">Module <b class="nm">{D._esc(data.get("module"))}</b></span>'
            f'<span class="pill">Status {D._esc(data.get("status"))}</span>'
            f'<span class="pill">Snapshot <span class="nm">{D._esc(model.snapshot_id)}</span></span></div></header>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{D._esc(title)}</title>'
            f'<style>{D._PRO_CSS}</style><script>{D._PRO_JS}</script></head>'
            f'<body><div class="wrap">{head}{note}{"".join(body)}</div></body></html>')


def export_spec(model: DesignModel, root: Path, ip: str, out: Path | None = None,
                schematic: dict[str, Any] | None = None) -> Path:
    """Write the HTML to ``out``, or into a new run folder ``out/out_<ip>_<date>/spec/``. Never overwrites."""
    html = render_spec(model, root, ip, schematic)
    run = None
    if out is None:
        project = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8")) if (root / "project.yaml").is_file() else {}
        run = OUT.new_run(root, ip, output_dir=(project or {}).get("output_dir"), snapshot=model.snapshot_id, scope=ip)
        out = OUT.part(run, "spec") / f"spec_{ip}.html"
    if out.exists():
        raise SpecError(f"{out} already exists: nothing written")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    if run:
        OUT.record(run, "spec", out, ip)
    return out