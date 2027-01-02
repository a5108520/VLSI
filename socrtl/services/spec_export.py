"""`spec export`: one self-contained HTML from the section template, spec.yaml and sections/*.md."""

from __future__ import annotations

import re
import shutil
import tempfile
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Any

import yaml

from socrtl.model.schema import DesignModel
from socrtl.services import outputs as OUT
from socrtl.services import spec_code as CODE
from socrtl.services import spec_format as F
from socrtl.services.export_service import dossier as D
from socrtl.services.export_service.dossier_io import io_section
from socrtl.services.export_service.doc_layout import LAYOUT_CSS, LAYOUT_JS
from socrtl.services.spec_diagram import architecture, diagrams, module_details
from socrtl.services.spec_draft import draft_diagram
from socrtl.services.spec_regmap import bitfields
from socrtl.services.spec_reuse import expand
from socrtl.services.spec_context import context_diagram
from socrtl.services.spec_figures import KINDS, figure
from socrtl.services.spec_service import TEMPLATE_FILE, SpecError, new_spec, spec_sections


SPEC_DIR: ContextVar[Path | None] = ContextVar("spec_dir", default=None)   # where {{include: ...}} looks


def markdown(text: str) -> str:
    """The Markdown the section files use: headings, tables, lists, fenced code, paragraphs. Comments are dropped."""
    spec_dir = SPEC_DIR.get()
    if spec_dir is not None:
        text = expand(text, spec_dir)
    out: list[str] = []
    block: list[str] = []
    kind = ""
    code: list[str] | None = None
    lang = ""
    fence = 0

    def flush() -> None:
        nonlocal kind
        if kind == "table":
            rows = [[c.strip() for c in x.strip().strip("|").split("|")] for x in block]
            rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            head = "".join(f"<th>{F.inline(c)}</th>" for c in rows[0]) if rows else ""
            body = "".join("<tr>" + "".join(f"<td>{F.inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            out.append(f'<div class="tw"><table class="grid"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')
        elif kind == "list":
            out.append("<ul>" + "".join(f"<li>{F.inline(x.lstrip()[2:])}</li>" for x in block) + "</ul>")
        elif kind == "numbers":
            start = int(re.match(r"\s*(\d+)", block[0])[1])
            out.append(f'<ol start="{start}">' + "".join(f"<li>{F.inline(re.sub(r'^\s*\d+[.)]\s+', '', x))}</li>" for x in block) + "</ol>")
        elif kind == "note":
            label, rest = block[0].split(":", 1)
            body = " ".join(x.strip() for x in [rest, *block[1:]]).strip()
            out.append(f'<div class="callout {label.strip().lower()}"><b>{label.strip()}:</b> {F.inline(body)}</div>')
        elif kind == "p":
            out.append(f"<p>{F.inline(' '.join(x.strip() for x in block))}</p>")
        block.clear()
        kind = ""

    for line in re.sub(r"<!--.*?-->", "", text, flags=re.S).splitlines():
        mark = re.match(r"\s*(`{3,})(.*)", line)
        if mark and (code is None or (len(mark[1]) >= fence and not mark[2].strip())):
            if code is None:
                flush()
                code = []
                fence, lang = len(mark[1]), mark[2].strip().lower()
            else:
                source = chr(10).join(code)
                out.append(figure(lang, source) if lang in KINDS else CODE.block(lang, source))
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
                out.append(F.heading(level, head.group(2)))
            continue
        cap = F.caption(line)
        if cap:
            flush()
            out.append(cap)
            continue
        if re.fullmatch(r"\s*---+\s*", line):
            flush()
            out.append("<hr>")
            continue
        now = ("table" if line.lstrip().startswith("|") else "list" if line.lstrip().startswith(("- ", "* "))
               else "numbers" if re.match(r"\s*\d+[.)]\s", line) else "note" if re.match(r"(Note|Warning|Important):\s", line) else "p")
        if now == "p" and kind in ("note", "numbers"):   # a following line continues it
            if kind == "numbers":
                block[-1] += " " + line.strip()
            else:
                block.append(line)
            continue
        if kind and (now != kind or now == "note"):
            flush()
        kind = now
        block.append(line)
    flush()
    if code is not None:
        out.append(CODE.block(lang, chr(10).join(code)))
    return "".join(out)


# reference-manual look, applied over the dossier's base style
_DOC_CSS = CODE.CSS + """
.savebtn{font-size:11px;margin:0 4px 2px 0;color:#555}@media print{.savebtn{display:none}}
body{background:#fff;color:#1a1a1a;font:14px/1.6 "Segoe UI",Arial,sans-serif}
.wrap{max-width:980px;padding:32px 40px 60px}
.cover{border-top:8px solid #0b2a4a;padding:28px 0 18px;margin-bottom:28px}
.cover h1{font-size:30px;font-weight:600;color:#0b2a4a;margin:0 0 4px}.cover .kind{font-size:16px;color:#555;margin-bottom:22px}
.cover table{border-collapse:collapse;font-size:13px}.cover td{padding:3px 22px 3px 0;border-bottom:1px solid #ddd}
.toc{margin-bottom:36px}.toc h2{border:0}.toc ol{columns:2;padding-left:22px}.toc a{color:#0b2a4a;text-decoration:none}
section.ch1{margin-bottom:34px;counter-reset:h2}
h2{font-size:21px;color:#0b2a4a;border-bottom:2px solid #0b2a4a;padding-bottom:4px;margin:0 0 14px}
h2 .no{display:inline-block;min-width:38px}
section.ch1 h3{counter-increment:h2;counter-reset:h3;font-size:16px;color:#0b2a4a;margin:22px 0 8px}
section.ch1 h3::before{content:attr(data-ch) counter(h2) "  "}
section.ch1 h4{font-size:14px;margin:16px 0 4px}
.tw{border:0;border-radius:0;max-height:none}
.tw{overflow:visible}table.grid thead th{position:static}
table.grid{border-collapse:collapse;border-top:2px solid #0b2a4a;border-bottom:2px solid #0b2a4a}
table.grid th{position:static;background:#e9eef4;color:#0b2a4a;text-transform:none;letter-spacing:0;font-size:12.5px}
table.grid th,table.grid td{border:1px solid #c9d1dc}
table.grid tbody tr:nth-child(even) td{background:#fff}
.sch{border-radius:0;max-height:none}
table.grid .nm{font-family:inherit;font-size:inherit}
table.grid td.io-open{color:#b42318}
@media print{.wrap{max-width:none;padding:0}section.ch1{break-before:page}h2,h3,h4{break-after:avoid}tr{break-inside:avoid}}
"""


def _chapter(sid: str, no: int, title: str, body: str) -> str:
    body = re.sub(r"<h3(?=[ >])", f'<h3 data-ch="{no}."', body)
    return f'<section class="ch1" id="{D._esc(sid)}"><h2><span class="no">{no}</span>{D._esc(title)}</h2>{body}</section>'


def _table(head: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return '<div class="empty">None.</div>'
    th = "".join(f"<th>{D._esc(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{D._esc(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table class="grid"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _io_table(model: DesignModel, root: Any, ports: list[dict[str, Any]]) -> str:
    """The dossier's .io table (IO Studio columns), with the description of each port from spec.yaml."""
    html = io_section(model, root) or D._top_io(model, root)[1]
    table = re.search(r'<table class="grid" id="io">.*?</table>', html, re.S)
    if not table:
        return html
    text = {D._esc(p.get("name", "")): D._esc(p.get("description", "")) for p in ports}
    heads = re.findall(r"<th[^>]*>(.*?)</th>", table.group(0))
    at = next((i for i, h in enumerate(heads) if h in ("PORT", "Port")), 0)

    def add(row: re.Match) -> str:
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row.group(0))
        if len(cells) != len(heads):   # a group title
            return row.group(0).replace(f'colspan="{len(heads)}"', f'colspan="{len(heads) + 1}"')
        return f'{row.group(0)[:-5]}<td>{text.get(cells[at], "")}</td></tr>'

    out = re.sub(r"<tr[ >].*?</tr>", add, table.group(0), flags=re.S)
    return f'<div class="tw">{out.replace("</tr></thead>", "<th>Description</th></tr></thead>")}</div>'


def _block_notes(path: Path) -> dict[str, str]:
    """The "## name (module)" parts of the detailed design, by module, to show under the module's diagrams."""
    if not path.is_file():
        return {}
    text = re.sub(r"\A\s*# .*\n", "", path.read_text(encoding="utf-8-sig"))
    out: dict[str, str] = {}
    for part in re.split(r"(?m)^(?=## )", text):
        head = re.match(r"## .*?\(([^()]+)\)\s*\n", part)
        key = head.group(1) if head else ""
        body = markdown(part[head.end():] if head else part)
        if body:
            out[key] = out.get(key, "") + body
    return out


def _generated(source: str, model: DesignModel | None, data: dict[str, Any], schematic: dict[str, Any] | None = None,
               detailed: bool = True) -> str:
    root = D._root(model, data.get("instance")) if model is not None else None
    ports = data.get("ports") or []

    def port_table(rows: list[dict[str, Any]]) -> str:
        return _table(["Port", "Direction", "Width", "Description"],
                      [[p.get("name", ""), p.get("direction", ""), p.get("width", ""), p.get("description", "")] for p in rows])

    if source == "interfaces":
        if model is not None:
            return _io_table(model, root, ports)
        buses = data.get("interfaces") or []
        keys = ("block", "name", "protocol", "role", "addr", "data", "id", "sideband")
        return port_table(ports) + (("<h3>Bus interfaces</h3>" + _table(["Block", "Interface", "Protocol", "Role", "Address", "Data", "ID", "Sideband"],
                                    [[x.get(k, "") for k in keys] for x in buses])) if buses else "")
    if source == "clocks_resets":   # recognised by port name
        return port_table([p for p in ports if D._guess_kind(str(p.get("name", ""))) in ("clock", "reset")])
    if source == "parameters":
        if model is not None:
            return D._params_v2(model, data.get("instance"))
        by: dict[str, list[list[Any]]] = {}
        for p in data.get("parameters") or []:
            by.setdefault(str(p.get("block") or data.get("module")), []).append(
                [p.get("name", ""), p.get("type", ""), p.get("value", ""), p.get("description", "")])
        return "".join(f"<h4>{D._esc(k)}</h4>" + _table(["Parameter", "Type", "Value", "Description"], v)
                       for k, v in by.items()) or '<div class="empty">No parameters.</div>'
    if source == "schematic":   # drawn from the design (or the typed lists), so it needs no open GUI view
        scope = None if model is None else data.get("instance") or model.project.top
        picture = draft_diagram(data) if model is None else (architecture if detailed else diagrams)(model, scope)
        blocks = [[x.get("name"), x.get("module"), x.get("state")] for x in data.get("blocks") or []]
        return picture + (_table(["Block", "Module", "State"], blocks) if blocks else "")
    return f'<div class="empty">No generator for "{D._esc(source)}".</div>'


def _scope_names(model: DesignModel | None, scope: str | None, ip: str, data: dict[str, Any]) -> dict[str, str]:
    """{lower-case name an ECR may list: what it is here}: the block itself, then everything inside it."""
    names: dict[str, str] = {}
    for b in data.get("blocks") or []:
        for x in (b.get("name"), b.get("module")):
            if x:
                names[str(x).lower()] = f"Sub-block {b.get('name')}"
    if model is not None:
        for i in D._scope_instances(model, scope):
            for x in (i.name, i.definition_name):
                names.setdefault(x.lower(), f"Sub-block {i.name}")
    for x in (ip, data.get("module"), data.get("instance"), scope):
        if x:
            for name in (str(x), str(x).rsplit(".", 1)[-1]):
                names[name.lower()] = "This block"
    return names


def _applied_in(model: DesignModel | None, scope: str | None, review: dict[str, Any] | None) -> set[str]:
    """The ECRs whose applied changes wrote a source file of a module in the scope."""
    if model is None or not review:
        return set()
    used = {i.definition_id for i in D._scope_instances(model, scope)}
    regions = {r.id: r.file_id for r in model.regions}
    files = {f.id: f.rel_path for f in model.files}
    mine = {files.get(regions.get(d.region_id or "", "")) for d in model.definitions if d.id in used}
    rows = (review.get("record") or {}).get("by_ref") or []
    return {str(g.get("ref")) for g in rows if mine & set(g.get("files") or [])}


def _only_ecrs(report: str | None, ecrs: list[str]) -> str | None:
    """The change report opened with its ECR filter on the ECRs of the scope ("all" shows the rest)."""
    if not report or not ecrs:
        return report
    wanted = ",".join(f"'{x}'" for x in ecrs if re.fullmatch(r"[A-Z0-9_-]+", x))
    script = (f"<script>[{wanted}].forEach(function(k){{var b=document.querySelector('.chip[data-f=\"'+k+'\"]');"
              "if(b)b.click();});</script>")
    head, mark, tail = report.rpartition("</body>")
    return head + script + mark + tail if mark else report + script


def _resets_spec_dir(render):
    """{{include: ...}} looks in the folder of this call only."""
    @wraps(render)
    def run(*args: Any, **kwargs: Any) -> str:
        before = SPEC_DIR.set(None)
        try:
            return render(*args, **kwargs)
        finally:
            SPEC_DIR.reset(before)
    return run


_SAVE_JS = """<script>addEventListener('DOMContentLoaded',function(){
function add(before,label,run){var b=document.createElement('button');b.type='button';b.className='savebtn';b.textContent=label;b.onclick=run;before.parentNode.insertBefore(b,before);}
function save(name,url){var a=document.createElement('a');a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();}
document.querySelectorAll('section.ch1 svg[role=img]').forEach(function(s,i){
var text=function(){var c=s.cloneNode(true);c.setAttribute('xmlns','http://www.w3.org/2000/svg');return new XMLSerializer().serializeToString(c);};
var box=s.viewBox.baseVal,w=box.width||s.clientWidth,h=box.height||s.clientHeight;
add(s,'SVG',function(){save('figure'+(i+1)+'.svg','data:image/svg+xml;charset=utf-8,'+encodeURIComponent(text()));});
add(s,'PNG',function(){var img=new Image();img.onload=function(){var c=document.createElement('canvas');c.width=w*2;c.height=h*2;var g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(img,0,0,c.width,c.height);save('figure'+(i+1)+'.png',c.toDataURL('image/png'));};img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(text());});});
document.querySelectorAll('section.ch1 table.grid').forEach(function(t,i){add(t.parentNode,'copy CSV',function(){
navigator.clipboard.writeText(Array.prototype.map.call(t.rows,function(r){return Array.prototype.map.call(r.cells,function(c){return '"'+c.textContent.replace(/"/g,'""')+'"';}).join(',');}).join('\\n'));});});});</script>"""

_DIFF_LINK_JS = """<script>function dxEcr(k){var f=document.querySelector('iframe.report');if(!f)return true;
var d=f.contentDocument;if(d){var all=d.getElementById('chip-all');if(all)all.click();
var c=d.querySelector('.chip[data-f="'+k+'"]');if(c)c.click();}f.scrollIntoView();return false;}</script>"""


@_resets_spec_dir
def render_spec(model: DesignModel | None, root: Path, ip: str, schematic: dict[str, Any] | None = None,
                dossier: dict[str, Any] | None = None, records_root: Path | None = None) -> str:
    """``dossier``: add findings, changes, hierarchy and filelist chapters (keys: filelist, review, report)."""
    folder = root / "spec" / ip
    SPEC_DIR.set((records_root or root) / "spec")
    try:
        data = yaml.safe_load((folder / "spec.yaml").read_text(encoding="utf-8-sig")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise SpecError(f"cannot read {folder / 'spec.yaml'}: {exc}") from exc
    sections = spec_sections(root, data)
    scope = None if model is None else data.get("instance") or model.project.top
    charts = hierarchy = ""
    if dossier is not None:
        if model is None:
            raise SpecError("a draft has no design to make a dossier from: export the spec only")
        found = [f for f in model.check_findings if D._in(scope, f.instance_path or f.endpoint_path)]
        charts = ('<div id="sec-stats"><h3>Design statistics</h3>'
                  + D._dash(model, D._scope_instances(model, scope), D._root(model, scope), found, dossier.get("review")) + "</div>")
        hierarchy = '<div id="sec-hier"><h3>Hierarchy</h3>' + D._hier_v2(model, scope) + "</div>"
    detailed = any(s["id"] in ("design", "blocks") for s in sections)
    body = []
    refs: dict[str, str] = {}
    for no, s in enumerate(sections, 1):
        sid = s["id"]
        written = folder / "sections" / f"{sid}.md"
        text = ""
        if written.is_file():
            text = markdown(re.sub(r"\A\s*# .*\n", "", written.read_text(encoding="utf-8-sig")))   # the title is the section's
        registers = ""
        if sid == "registers" and written.is_file():   # a picture of the bit fields under the tables
            registers = bitfields(written.read_text(encoding="utf-8-sig"))
        if s["type"] == "generated":
            html = _generated(str(s.get("source", "")), model, data, schematic, detailed) + text
            if s.get("source") in ("diagram", "architecture", "schematic"):
                html = context_diagram(data) + html
        elif sid == "design":   # block-level text (and that of the former sections), then each module
            old = [folder / "sections" / f"{x}.md" for x in ("function", "operation", "blocks") if x not in {s["id"] for s in sections}]
            former = ""
            for path in (p for p in old if p.stem != "blocks"):
                if path.is_file():
                    former += markdown(re.sub(r"\A\s*# .*\n", "", path.read_text(encoding="utf-8-sig")))
            notes = {}
            for path in [*(p for p in old if p.stem == "blocks"), written]:
                for name, part in _block_notes(path).items():
                    notes[name] = notes.get(name, "") + part
            if model is None:   # a draft: the written file as it is, with its block headings
                for path in [*(p for p in old if p.stem == "blocks"), written]:
                    if path.is_file():
                        former += markdown(re.sub(r"\A\s*# .*\n", "", path.read_text(encoding="utf-8-sig")))
                notes, text = {}, ""
            general = notes.pop("", "")
            html = former + general + (module_details(model, scope, notes) if model is not None else "")
        elif sid == "blocks" and model is not None:   # a project template that keeps its own detailed design
            html = module_details(model, scope, _block_notes(written))
        else:
            html = text
        html += registers
        if sid == "overview":
            html += charts
        if s.get("source") == "schematic":
            html += hierarchy
        refs[f"sec-{sid}"] = f"Chapter {no}"
        body.append(F.number(no, _chapter(f"sec-{sid}", no, str(s.get("title") or sid), html or '<div class="empty">Not written.</div>'), refs))
    history = data.get("history") or []
    if history:
        rows = [[h.get("rev"), h.get("ecr"), ", ".join(h.get("blocks") or []), h.get("summary")] for h in history]
        body.append(_chapter("sec-history", len(body) + 1, "Revision history", _table(["Rev", "ECR", "Blocks", "Summary"], rows)))
    from socrtl.services.ecr_service import records_table, scoped_records   # here: ecr_service imports this module

    names, applied = _scope_names(model, scope, ip, data), set()
    if dossier is not None:
        applied = _applied_in(model, scope, dossier.get("review"))
    ecrs = scoped_records(records_root or root, names, applied)
    if ecrs:
        body.append(_chapter("sec-ecr", len(body) + 1, "ECR history", records_table(ecrs)))
    extra: list[tuple[str, str, str]] = []
    if dossier is not None:
        filelist = dossier.get("filelist")
        extra = [("sec-chk", "Errors and findings", D._findings_v2(model, scope)),
                 ("sec-chg", "Changes and review", D._changes_v2(dossier.get("review"), _only_ecrs(dossier.get("report"), sorted({r["id"] for r in ecrs} | applied)), records_root or root)),
                 ("sec-fl", "Filelist", f'<pre class="code">{D._esc(filelist)}</pre>' if filelist
                  else '<div class="empty">Not included.</div>')]
        for letter, (sid, title, html) in zip("ABC", extra):
            body.append(_chapter(sid, letter, f"Appendix: {title}", html))
    used = {s["id"] for s in sections}
    if "design" in used:
        used |= {"function", "operation", "blocks"}
    unused = sorted(p.name for p in (folder / "sections").glob("*.md") if p.stem not in used)
    note = f'<div class="note warn">Not in the template, so not shown: {D._esc(", ".join(unused))}</div>' if unused else ""
    title = f"{ip} · implementation specification"
    info = (("Module", data.get("module")), ("Instance", data.get("instance")), ("Status", data.get("status")),
            ("Revision", history[-1].get("rev") if history else "-"), ("Design snapshot", model.snapshot_id if model is not None else "none (draft, no RTL)"))
    titles = [str(s.get("title") or s["id"]) for s in sections] + (["Revision history"] if history else []) + (["ECR history"] if ecrs else [])
    ids = [f"sec-{s['id']}" for s in sections] + (["sec-history"] if history else []) + (["sec-ecr"] if ecrs else [])
    toc = "".join(f'<li><a href="#{D._esc(i)}">{D._esc(t)}</a></li>' for i, t in zip(ids, titles))
    toc += "".join(f'<li style="list-style:none"><a href="#{i}">Appendix {c}: {D._esc(t)}</a></li>' for c, (i, t, _h) in zip("ABC", extra))
    head = (f'<header class="cover"><h1>{D._esc(ip)}</h1><div class="kind">Implementation Specification</div><table>'
            + "".join(f"<tr><td>{D._esc(k)}</td><td>{D._esc(v)}</td></tr>" for k, v in info)
            + f'</table></header><nav class="toc"><h2>Contents</h2><ol>{toc}</ol></nav>')
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{D._esc(title)}</title>'
            f'<style>{D._PRO_CSS}{D.CHART_CSS if dossier is not None else ""}{_DOC_CSS}{F.CSS}{LAYOUT_CSS}</style><script>{D._PRO_JS if dossier is not None else ""}{LAYOUT_JS}</script>{_DIFF_LINK_JS if dossier is not None else ""}{_SAVE_JS}</head>'
            f'<body><div class="wrap">{head}{note}{"".join(body)}</div></body></html>')
    return F.finish(page, refs, folder)


@_resets_spec_dir
def preview_section(root: Path, ip: str, sid: str, text: str) -> str:
    """One section as it will look, from text that is not saved yet. Numbers follow the section order."""
    SPEC_DIR.set(root / "spec")
    if ip.startswith("ecr/"):   # the rationale of an ECR: no template, no numbering by chapter
        refs: dict[str, str] = {}
        body = F.number(1, markdown(re.sub(r"\A\s*# .*\n", "", text)), refs)
        return F.finish(f'<!doctype html><html><head><meta charset="utf-8"><style>{D._PRO_CSS}{_DOC_CSS}{F.CSS}</style></head>'
                        f'<body><div class="wrap">{body}</div></body></html>', refs, root / "spec" / ip)
    data = yaml.safe_load((root / "spec" / ip / "spec.yaml").read_text(encoding="utf-8-sig")) or {}
    sections = spec_sections(root, data)
    at = next(((n, s) for n, s in enumerate(sections, 1) if s["id"] == sid), None)
    if at is None:
        raise SpecError(f"no section '{sid}'")
    refs: dict[str, str] = {}
    body = F.number(at[0], _chapter(f"sec-{sid}", at[0], str(at[1].get("title") or sid),
                                    markdown(re.sub(r"\A\s*# .*\n", "", text))), refs)
    page = f'<!doctype html><html><head><meta charset="utf-8"><style>{D._PRO_CSS}{_DOC_CSS}{F.CSS}</style></head><body><div class="wrap">{body}</div></body></html>'
    return F.finish(page, refs, root / "spec" / ip)


def export_spec(model: DesignModel | None, root: Path, ip: str, out: Path | None = None,
                schematic: dict[str, Any] | None = None, dossier: dict[str, Any] | None = None) -> Path:
    """Write the HTML to ``out``, or into a new run folder ``out/out_<ip>_<date>/spec/``. Never overwrites."""
    html = render_spec(model, root, ip, schematic, dossier)
    run = None
    if out is None:
        project = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8-sig")) if (root / "project.yaml").is_file() else {}
        run = OUT.new_run(root, ip, output_dir=(project or {}).get("output_dir"), snapshot=model.snapshot_id if model is not None else None, scope=ip)
        out = OUT.part(run, "spec") / f"spec_{ip}.html"
    if out.exists():
        raise SpecError(f"{out} already exists: nothing written")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    if run:
        OUT.record(run, "spec", out, ip)
        _review_pages(root, run, out.parent, html)
    return out


def _review_pages(root: Path, run: Path, folder: Path, html: str) -> None:
    """The review page of every ECR the spec lists, beside it, so it can be read without the project."""
    from socrtl.services import ecr_service as ECR   # here: ecr_service imports this module

    chapter = html.partition('id="sec-ecr"')[2].partition("</section>")[0]
    for name in dict.fromkeys(re.findall(r"<tr><td>(?:<a [^>]*>)?([A-Z][A-Z0-9_-]*\d)<", chapter)):
        try:
            page = folder / f"{name}_review.html"
            page.write_text(ECR.render_ecr(root, name, root / "changes"), encoding="utf-8")
        except (ECR.EcrError, OSError):
            continue
        OUT.record(run, "spec", page, name)

def design_dossier(model: DesignModel, scope: str | None, *, filelist: str | None = None, review: dict[str, Any] | None = None,
                   report: str | None = None, schematic: dict[str, Any] | None = None) -> str | None:
    """The dossier in the spec layout: the written spec of ``scope`` when there is one, else an empty spec made in a
    temporary folder (nothing is written to the project). None when the scope is not an elaborated instance."""
    path = scope or model.project.top
    if not any(i.path == path for i in model.instances):
        return None
    extra = {"filelist": filelist, "review": review, "report": report}
    root = Path(model.project.root_dir)
    for f in sorted((root / "spec").glob("*/spec.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8-sig")) or {}
        except (OSError, yaml.YAMLError):
            continue
        if (data.get("instance") or (None if data.get("draft") else model.project.top)) == path:
            return render_spec(model, root, f.parent.name, schematic, extra)
    ip = re.sub(r"[^A-Za-z0-9_-]+", "_", path)
    with tempfile.TemporaryDirectory() as tmp:
        template = root / "spec" / TEMPLATE_FILE
        if template.is_file():
            (Path(tmp) / "spec").mkdir()
            shutil.copy(template, Path(tmp) / "spec" / TEMPLATE_FILE)
        for text in (new_spec(model, Path(tmp), ip, path) / "sections").glob("*.md"):
            text.unlink()   # unwritten sections say so, without TODO skeletons
        return render_spec(model, Path(tmp), ip, schematic, extra, records_root=root)
