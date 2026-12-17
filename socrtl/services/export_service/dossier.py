"""The design dossier: one self-contained, nicely styled HTML with as much of a (scoped) design as is available -
structure (an inline schematic of the selected scope), hierarchy, per-module parameters, interfaces, errors and
findings, the filelist, and the change / review record merged in.

Scope is whatever is selected (the real top, a drilled-in instance, or a virtual / wrapper structure). Sections that
need the compiled model and have nothing for this scope say so instead of failing. No network, no fonts, no scripts
except a few lines to toggle the collapsible sections.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from socrtl.model.schema import DesignModel

from .schematic_svg import from_payload, render_svg


def _esc(s: Any) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def _scope_instances(model: DesignModel, scope: str | None) -> list[Any]:
    """Instances in the selected subtree (scope itself and everything below), or all of them when scope is None/top."""
    insts = sorted(model.instances, key=lambda i: i.path)
    if not scope:
        return insts
    return [i for i in insts if i.path == scope or i.path.startswith(scope + ".")]


def _card(label: str, value: Any, sub: str = "", tone: str = "") -> str:
    cls = f"card {tone}".strip()
    sub_html = f'<div class="card-sub">{_esc(sub)}</div>' if sub else ""
    return (f'<div class="{cls}"><div class="card-label">{_esc(label)}</div>'
            f'<div class="card-val">{_esc(value)}</div>{sub_html}</div>')


def _section(sid: str, title: str, body: str, count: str = "", open_: bool = True) -> str:
    cnt = f'<span class="sec-count">{_esc(count)}</span>' if count else ""
    op = " open" if open_ else ""
    return (f'<details class="sec" id="{_esc(sid)}"{op}><summary>{_esc(title)}{cnt}</summary>'
            f'<div class="sec-body">{body}</div></details>')


def _hierarchy(model: DesignModel, scope: str | None) -> str:
    insts = _scope_instances(model, scope)
    if not insts:
        return '<div class="empty">No elaborated instances in this scope.</div>'
    base_depth = scope.count(".") if scope else -1
    rows = []
    for i in insts[:5000]:
        depth = i.path.count(".") - base_depth - 1
        pad = max(0, depth) * 18
        params = "".join(f'<span class="kv">{_esc(k)}={_esc(v)}</span>' for k, v in list(i.parameter_values.items())[:6])
        rows.append(f'<tr><td style="padding-left:{pad}px"><span class="nm">{_esc(i.name)}</span> '
                    f'<span class="mod">{_esc(i.definition_name)}</span></td><td>{params}</td></tr>')
    more = f'<div class="empty">\u2026 {len(insts) - 5000} more</div>' if len(insts) > 5000 else ""
    return (f'<table class="grid"><thead><tr><th>Instance \u00b7 module</th><th>Parameters</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>{more}')


def _parameters(model: DesignModel, scope: str | None) -> str:
    defs_in_scope = {i.definition_id for i in _scope_instances(model, scope)}
    by_def: dict[str, list[Any]] = {}
    for p in model.parameters:
        if p.definition_id in defs_in_scope:
            by_def.setdefault(p.definition_id, []).append(p)
    if not by_def:
        return '<div class="empty">No parameters for the modules in this scope.</div>'
    name_of = {d.id: d.name for d in model.definitions}
    blocks = []
    for did in sorted(by_def, key=lambda d: name_of.get(d, d)):
        rows = "".join(
            f'<tr><td class="nm">{_esc(p.name)}</td><td>{_esc(p.type_text)}</td><td>{_esc(p.value)}</td>'
            f'<td>{"local" if p.is_local else ""}{" port" if p.is_port else ""}</td></tr>'
            for p in sorted(by_def[did], key=lambda x: x.name))
        blocks.append(f'<div class="param-mod"><h4>{_esc(name_of.get(did, did))}</h4>'
                      f'<table class="grid"><thead><tr><th>Parameter</th><th>Type</th><th>Value</th><th></th></tr></thead>'
                      f'<tbody>{rows}</tbody></table></div>')
    return "".join(blocks)


def _interfaces(model: DesignModel, scope: str | None) -> str:
    ids = {i.id for i in _scope_instances(model, scope)}
    path_of = {i.id: i.path for i in model.instances}
    groups = [g for g in model.interface_groups if g.instance_id in ids]
    if not groups:
        return '<div class="empty">No logical interfaces detected in this scope.</div>'
    rows = []
    for g in sorted(groups, key=lambda x: (path_of.get(x.instance_id, ""), x.name)):
        rows.append(f'<tr><td class="nm">{_esc(path_of.get(g.instance_id, ""))}.{_esc(g.name)}</td>'
                    f'<td>{_esc(g.protocol)}</td><td>{_esc(g.kind)}</td><td>{_esc(g.role or "")}</td>'
                    f'<td>{len(g.members)}</td><td class="mut">{_esc(g.source)}</td></tr>')
    return (f'<table class="grid"><thead><tr><th>Interface</th><th>Protocol</th><th>Kind</th><th>Role</th>'
            f'<th>Signals</th><th>Source</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')


def _findings(model: DesignModel, scope: str | None) -> str:
    def in_scope(path: str | None) -> bool:
        return not scope or not path or path == scope or path.startswith(scope + ".")

    sev_order = {"fatal": 0, "error": 1, "warning": 2, "note": 3, "info": 4}
    items = [f for f in model.check_findings if in_scope(f.instance_path or f.endpoint_path)]
    diags = [d for d in model.diagnostics if str(d.severity).lower() in ("error", "fatal")]
    parts = []
    if diags and not scope:   # compile diagnostics are design-wide
        rows = "".join(f'<tr><td class="sev {str(d.severity).lower()}">{_esc(str(d.severity))}</td>'
                       f'<td>{_esc(d.code)}</td><td>{_esc(d.message[:300])}</td>'
                       f'<td class="mut">{_esc(d.location_text or "")}</td></tr>'
                       for d in diags[:300])
        parts.append('<h4>Compile diagnostics</h4><table class="grid"><thead><tr><th>Severity</th><th>Code</th>'
                     f'<th>Message</th><th>Where</th></tr></thead><tbody>{rows}</tbody></table>')
    if items:
        items.sort(key=lambda f: (sev_order.get(str(f.severity).lower(), 9), f.check_id))
        rows = "".join(
            f'<tr><td class="sev {str(f.severity).lower()}">{_esc(str(f.severity))}</td>'
            f'<td>{_esc(f.check_id)}</td><td>{_esc(f.title)}</td>'
            f'<td>{_esc(f.instance_path or f.endpoint_path or "")}</td>'
            f'<td class="mut">{_esc((f.file + ":" + str(f.line)) if f.file and f.line else "")}</td></tr>'
            for f in items[:1000])
        parts.append('<h4>Check findings</h4><table class="grid"><thead><tr><th>Severity</th><th>Check</th>'
                     f'<th>Title</th><th>Object</th><th>Where</th></tr></thead><tbody>{rows}</tbody></table>')
    return "".join(parts) or '<div class="empty ok">No errors or findings in this scope.</div>'


def _filelist(filelist_text: str | None) -> str:
    if not filelist_text:
        return '<div class="empty">No filelist for this scope (a virtual structure has no compiled sources yet).</div>'
    return f'<pre class="filelist">{_esc(filelist_text)}</pre>'


def _change_record(review: dict[str, Any] | None) -> str:
    if not review:
        return '<div class="empty">No change / review record (nothing applied, or not requested).</div>'
    files = review.get("files") or []
    sets = review.get("change_sets") or review.get("changes") or []
    rows = "".join(f'<tr><td class="nm">{_esc(f.get("rel") or f.get("path") or f)}</td>'
                   f'<td>{_esc(f.get("added", ""))}</td><td>{_esc(f.get("removed", ""))}</td></tr>'
                   for f in files[:500] if isinstance(f, dict)) if files else ""
    ftable = (f'<h4>Changed files</h4><table class="grid"><thead><tr><th>File</th><th>+</th><th>\u2212</th></tr></thead>'
              f'<tbody>{rows}</tbody></table>') if rows else ""
    csrows = "".join(f'<tr><td>{_esc(c.get("what") or c.get("title") or "")}</td>'
                     f'<td class="mut">{_esc(c.get("when") or c.get("created") or "")}</td>'
                     f'<td>{_esc(" ".join(c.get("refs", [])) if isinstance(c.get("refs"), list) else c.get("refs", ""))}</td></tr>'
                     for c in sets[:500] if isinstance(c, dict)) if sets else ""
    cstable = (f'<h4>Change sets</h4><table class="grid"><thead><tr><th>Change</th><th>When</th><th>ECR</th></tr></thead>'
               f'<tbody>{csrows}</tbody></table>') if csrows else ""
    return (ftable + cstable) or '<div class="empty">No applied changes recorded.</div>'


_CSS = """
:root{--bg:#0f1422;--panel:#161c2b;--card:#1b2335;--line:#222b3f;--bd:#33405a;--ink:#dbe3f0;--ink2:#a6b3c9;
--muted:#7e8ca6;--accent:#74b4ff;--ok:#4fd1a5;--warn:#f0b955;--err:#ff7a85;}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font-family:"Segoe UI",system-ui,-apple-system,sans-serif;font-size:13px;line-height:1.5}
.wrap{max-width:1180px;margin:0 auto;padding:22px}
.hdr{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px 22px;margin-bottom:16px;
display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.hdr h1{font-size:20px;margin:0 14px 0 0}.hdr .meta{color:var(--muted);font-size:12px}
.badge{font-size:11px;font-weight:600;padding:2px 10px;border-radius:10px;border:1px solid var(--bd);color:var(--ink2)}
.badge.virtual{color:var(--warn);border-color:var(--warn)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.card-label{color:var(--muted);text-transform:uppercase;font-size:10.5px;letter-spacing:.5px}
.card-val{font-size:24px;font-weight:600;margin-top:4px}.card-sub{color:var(--muted);font-size:11px;margin-top:2px}
.card.bad .card-val{color:var(--err)}.card.good .card-val{color:var(--ok)}.card.warn .card-val{color:var(--warn)}
.sec{background:var(--panel);border:1px solid var(--line);border-radius:12px;margin-bottom:12px;overflow:hidden}
.sec>summary{cursor:pointer;padding:12px 18px;font-size:14px;font-weight:600;list-style:none;user-select:none}
.sec>summary::-webkit-details-marker{display:none}
.sec>summary::before{content:"\25b8";color:var(--muted);margin-right:8px;display:inline-block;transition:.15s}
.sec[open]>summary::before{transform:rotate(90deg)}
.sec-count{color:var(--muted);font-weight:400;font-size:12px;margin-left:8px}
.sec-body{padding:6px 18px 18px}
table.grid{border-collapse:collapse;width:100%;font-size:12px}
table.grid th{text-align:left;color:var(--muted);font-weight:600;text-transform:uppercase;font-size:10px;
letter-spacing:.4px;padding:6px 10px;border-bottom:1px solid var(--line)}
table.grid td{padding:4px 10px;border-bottom:1px solid var(--line);vertical-align:top}
.nm{font-family:"Cascadia Code",Consolas,monospace}.mod,.mut{color:var(--muted)}
.kv{display:inline-block;background:var(--card);border:1px solid var(--line);border-radius:6px;
padding:0 6px;margin:1px 3px 1px 0;font-family:Consolas,monospace;font-size:11px}
.param-mod{margin:10px 0}.param-mod h4,.sec-body>h4{margin:12px 0 6px;font-size:12px;color:var(--ink2)}
.sev{font-weight:600}.sev.error,.sev.fatal{color:var(--err)}.sev.warning{color:var(--warn)}.sev.note,.sev.info{color:var(--muted)}
.empty{color:var(--muted);padding:8px 0}.empty.ok{color:var(--ok)}
pre.filelist{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px;
overflow:auto;font-size:11.5px;max-height:420px}
.dossier-empty{color:var(--muted);padding:10px}
footer{color:var(--muted);font-size:11px;text-align:center;padding:16px}
"""

_JS = "function dxAll(o){document.querySelectorAll('details.sec').forEach(function(d){d.open=o;});}"


def render_dossier(model: DesignModel, scope: str | None = None, *, scope_kind: str = "real",
                   schematic: dict[str, Any] | None = None, filelist_text: str | None = None,
                   review: dict[str, Any] | None = None, tool_version: str = "") -> str:
    """The complete dossier HTML for ``scope`` (None = the whole design)."""
    insts = _scope_instances(model, scope)
    defs_in_scope = {i.definition_id for i in insts}
    errors = sum(1 for d in model.diagnostics if str(d.severity).lower() in ("error", "fatal")) if not scope else 0
    findings = sum(1 for f in model.check_findings
                   if not scope or (f.instance_path or "").startswith((scope + ".", scope)))
    comp = model.compilation
    scope_label = scope or model.project.top or model.project.name
    virt = scope_kind != "real"

    svg = render_svg(from_payload(schematic)) if schematic else \
        '<div class="dossier-empty">No schematic was supplied for this scope. Open it in the schematic and export again.</div>'

    head = (f'<div class="hdr"><h1>{_esc(model.project.name)}</h1>'
            f'<span class="badge{" virtual" if virt else ""}">{_esc("virtual / wrapper" if virt else "scope")}: '
            f'{_esc(scope_label)}</span>'
            f'<span class="meta">top {_esc(model.project.top)} \u00b7 snapshot {_esc(model.snapshot_id)} \u00b7 '
            f'{_esc(comp.tool_version or tool_version)} \u00b7 {datetime.now():%Y-%m-%d %H:%M}</span>'
            f'<span style="margin-left:auto"><a href="#" onclick="dxAll(true);return false">Expand all</a> \u00b7 '
            f'<a href="#" onclick="dxAll(false);return false">Collapse all</a></span></div>')

    cards = ('<div class="cards">'
             + _card("Instances", len(insts))
             + _card("Modules", len(defs_in_scope))
             + _card("Interfaces", sum(1 for g in model.interface_groups if g.instance_id in {i.id for i in insts}))
             + _card("Errors", errors, tone="bad" if errors else "good")
             + _card("Findings", findings, tone="warn" if findings else "good")
             + _card("Status", str(comp.status), tone="good" if str(comp.status) == "ok" else "bad")
             + "</div>")

    body = "".join([
        _section("structure", "Structure", f'<div class="sec-note mut">Scope: <span class="nm">{_esc(scope_label)}</span></div>{svg}'),
        _section("hierarchy", "Hierarchy & parameters", _hierarchy(model, scope), count=f"{len(insts)} instances"),
        _section("params", "Module parameters", _parameters(model, scope), open_=False),
        _section("interfaces", "Interfaces", _interfaces(model, scope), open_=False),
        _section("findings", "Errors & findings", _findings(model, scope),
                 count=(f"{errors} error(s)" if errors else "") or (f"{findings} finding(s)" if findings else "clean")),
        _section("filelist", "Filelist", _filelist(filelist_text), open_=False),
        _section("changes", "Change & review record", _change_record(review), open_=False),
    ])

    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_esc(model.project.name)} - design dossier</title><style>{_CSS}</style></head>'
            f'<body><div class="wrap">{head}{cards}{body}'
            f'<footer>Generated by SoC Builder \u00b7 self-contained, offline</footer></div>'
            f'<script>{_JS}</script></body></html>')
