"""The design dossier: one self-contained, nicely styled HTML with as much of a (scoped) design as is available -
structure (an inline schematic of the selected scope), hierarchy, per-module parameters, interfaces, errors and
findings, the filelist, and the change / review record merged in.

Scope is whatever is selected (the real top, a drilled-in instance, or a virtual / wrapper structure). Sections that
need the compiled model and have nothing for this scope say so instead of failing. No network, no fonts, no scripts
except a few lines to toggle the collapsible sections.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from socrtl.model.schema import DesignModel

from .schematic_svg import from_payload, render_svg
from .doc_layout import LAYOUT_CSS, LAYOUT_JS
from .dossier_charts import CHART_CSS, KICON
from .dossier_charts import dash as _dash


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


def _ecr_records(review: dict[str, Any] | None, root: Any) -> str:
    """The spec/ecr/ records of the ECRs named in the review (the change report, when built, has its own)."""
    if not review or root is None:
        return ""
    from socrtl.services.ecr_service import record, records_table   # here: ecr_service imports this module

    rows = [*(review.get("by_ref") or []), *((review.get("record") or {}).get("by_ref") or [])]
    refs = [g.get("ref") for g in rows if isinstance(g, dict)]
    for c in review.get("change_sets") or review.get("changes") or []:
        if isinstance(c, dict) and isinstance(c.get("refs"), list):
            refs += c["refs"]
    found = [r for r in (record(Path(root), str(x)) for x in dict.fromkeys(refs) if x) if r]
    return f"<h4>ECR records</h4>{records_table(found)}" if found else ""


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


def _render_dossier_v1(model: DesignModel, scope: str | None = None, *, scope_kind: str = "real",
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


# ================================================================================ dossier v2 (the one in use)
# _render_dossier_v1 above with its _CSS / _JS is the previous look, kept only until the new one has been reviewed.
_DIR = {"input": "IN", "in": "IN", "output": "OUT", "out": "OUT", "inout": "INOUT", "ref": "REF"}
_KINDS = [("clock", "Clock"), ("reset", "Reset"), ("dft", "DFT / test"), ("interrupt", "Interrupt"),
          ("bus", "Bus interface"), ("signal", "Data / control")]
_REP = re.compile(r"\[\d+\]")
_NUM = re.compile(r"(?<=[A-Za-z_])\d+$")


def _v(x: Any) -> str:
    return str(getattr(x, "value", x) or "").lower()


def _in(scope: str | None, path: str | None) -> bool:
    return not scope or not path or path == scope or path.startswith(scope + ".")


def _rel(path: str, base: str | None) -> str:
    return path[len(base) + 1:] if base and path.startswith(base + ".") else path


def _guess_kind(name: str) -> str:
    n = name.lower()
    if re.search(r"clk|clock", n):
        return "clock"
    if re.search(r"(^|_)a?(rst|reset)", n):
        return "reset"
    if re.search(r"scan|dft|bist|test|(^|_)tm(_|$)", n):
        return "dft"
    if re.search(r"(^|_)(irq|intr?|interrupt)(_|$|[0-9])", n):
        return "interrupt"
    return "signal"


def _root(model: DesignModel, scope: str | None) -> Any:
    if scope:
        return next((i for i in model.instances if i.path == scope), None)
    return (next((i for i in model.instances if i.is_top), None)
            or next((i for i in model.instances if i.path == model.project.top), None))


def _chips(tid: str, items: list[tuple[str, str]]) -> str:
    return "".join(f'<button class="chip{" on" if not f else ""}" data-for="{tid}" data-f="{_esc(f)}">{_esc(t)}</button>'
                   for f, t in items)


def _toolbar(tid: str, placeholder: str, extra: str = "") -> str:
    return (f'<div class="tb"><input class="q" data-for="{tid}" placeholder="{_esc(placeholder)}">{extra}'
            f'<span class="cnt" id="{tid}-n"></span></div>')


def _sec(sid: str, no: int, title: str, body: str, sub: str = "", open_: bool = True) -> str:
    return (f'<details class="sec" id="{sid}"{" open" if open_ else ""}><summary><span class="no">{no:02d}</span>'
            f'{_esc(title)}<span class="sub">{_esc(sub)}</span></summary><div class="sb">{body}</div></details>')


def _kpi(label: str, value: Any, sub: str = "", tone: str = "") -> str:
    ic = KICON.get((label, tone), "")
    chip = f'<div class="ki">{ic}</div>' if ic else ""
    return (f'<div class="kpi {tone}"><div><div class="kl">{_esc(label)}</div><div class="kv2">{_esc(value)}</div>'
            f'<div class="ks">{_esc(sub)}</div></div>{chip}</div>')


def _top_io(model: DesignModel, root: Any) -> tuple[dict[str, int], str]:
    """The ports of the scope instance only (its boundary), I/O-spec style: grouped by kind, each with what it connects
    to inside the scope. Submodule pins are not listed."""
    n = {"IN": 0, "OUT": 0, "INOUT": 0}
    if root is None:
        return n, '<div class="empty">The scope is not an elaborated instance: it has no ports to list.</div>'
    ports = [e for e in model.endpoints if e.instance_id == root.id and _v(e.kind) == "port"]
    if not ports:
        return n, '<div class="empty">This scope has no ports.</div>'
    pdef = {p.id: p for p in getattr(model, "ports", [])}
    ids = {e.id for e in ports}
    peer: dict[str, list[str]] = {i: [] for i in ids}
    for ed in model.edges:
        if _v(ed.layer) != "hierarchical":   # the RESOLVED layer repeats paths across the whole hierarchy
            continue
        if ed.source_id in ids:
            peer[ed.source_id].append(ed.target_id)
        if ed.target_id in ids:
            peer[ed.target_id].append(ed.source_id)
    need = {x for v in peer.values() for x in v}
    ep = {e.id: e for e in model.endpoints if e.id in need}
    kinds = dict(_KINDS)
    kind_of: dict[str, str] = {}
    bus_of: dict[str, str] = {}
    for g in model.interface_groups:
        if g.instance_id != root.id:
            continue
        for m in g.members:
            kind_of[m.endpoint_id] = g.kind if g.kind in kinds else "bus"
            bus_of[m.endpoint_id] = f"{g.name} · {g.protocol}" + (f" {g.role}" if g.role else "")
    groups: dict[str, list[str]] = {k: [] for k, _ in _KINDS}
    for e in sorted(ports, key=lambda e: (getattr(pdef.get(e.port_id or ""), "index", 1 << 30), e.name)):
        k = kind_of.get(e.id) or _guess_kind(e.name)
        d = _DIR.get(_v(e.direction), _v(e.direction).upper() or "?")
        n[d] = n.get(d, 0) + 1
        w = e.width or 1
        rng = f"[{e.msb}:{e.lsb}]" if e.msb is not None and e.lsb is not None else (f"[{w - 1}:0]" if w > 1 else "")
        p = pdef.get(e.port_id or "")
        typ = (p.type_text if p else "") or ""
        bus = bus_of.get(e.id, "")
        to: list[str] = []
        for pid in dict.fromkeys(peer[e.id]):
            x = ep.get(pid)
            if x is not None and (_v(x.kind) == "constant" or x.path.startswith(root.path + ".")):
                to.append(f"const {x.constant_value}" if _v(x.kind) == "constant" else _rel(x.path, root.path))
        conn = "".join(f'<span class="pin">{_esc(t)}</span>' for t in to[:4])
        if len(to) > 4:
            conn += f'<span class="more">+{len(to) - 4} more</span>'
        conn = conn or '<span class="tag t-err">open</span>'
        text = _esc(" ".join([e.name, d, typ, bus, *to]).lower())
        groups[k].append(
            f'<tr data-f="{d} {k}" data-t="{text}"><td class="nm b">{_esc(e.name)}</td>'
            f'<td><span class="dir d-{d.lower()}">{d}</span></td><td class="num">{w}</td>'
            f'<td class="nm mut">{_esc(rng)}</td><td class="nm mut">{_esc(typ)}</td><td>{_esc(bus)}</td>'
            f'<td class="conn">{conn}</td></tr>')
    body = "".join(f'<tr class="grp"><td colspan="7">{_esc(lbl)}<span>{len(groups[k])}</span></td></tr>'
                   + "".join(groups[k]) for k, lbl in _KINDS if groups[k])
    chips = _chips("io", [("", f"All {len(ports)}"), ("IN", f"In {n['IN']}"), ("OUT", f"Out {n['OUT']}")]
                   + ([("INOUT", f"Inout {n['INOUT']}")] if n["INOUT"] else [])
                   + [(k, lbl) for k, lbl in _KINDS if groups[k] and k != "signal"])
    return n, (_toolbar("io", "Filter ports, interfaces, connections…", chips)
               + '<div class="tw"><table class="grid" id="io"><thead><tr><th>Port</th><th>Dir</th>'
               '<th class="num">Width</th><th>Range</th><th>Type</th><th>Interface</th>'
               f'<th>Connects to (inside <span class="nm">{_esc(root.name)}</span>)</th></tr></thead>'
               f'<tbody>{body}</tbody></table></div>')


def _top_interfaces(model: DesignModel, root: Any) -> str:
    if root is None:
        return '<div class="empty">No elaborated scope.</div>'
    gs = sorted((g for g in model.interface_groups if g.instance_id == root.id), key=lambda g: (g.kind, g.name))
    if not gs:
        return '<div class="empty">No logical interfaces on the boundary of this scope.</div>'
    rows = []
    for g in gs:
        prm = "".join(f'<span class="kv">{_esc(k)}={_esc(v)}</span>' for k, v in g.parameters.items())
        miss = "".join(f'<span class="tag t-err">{_esc(m)}</span> ' for m in g.missing_required)
        state = miss or '<span class="tag t-ok">complete</span>'
        rows.append(f'<tr><td class="nm b">{_esc(g.name)}</td><td>{_esc(g.protocol)}</td><td>{_esc(g.kind)}</td>'
                    f'<td>{_esc(g.role or "—")}</td><td class="num">{len(g.members)}</td><td>{prm}</td>'
                    f'<td>{state}</td><td class="mut">{_esc(g.source)}</td></tr>')
    return ('<div class="tw"><table class="grid"><thead><tr><th>Interface</th><th>Protocol</th><th>Kind</th><th>Role</th>'
            '<th class="num">Signals</th><th>Parameters</th><th>Required members</th><th>Source</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _findings_v2(model: DesignModel, scope: str | None) -> str:
    rows = []
    if not scope:   # compile diagnostics are design-wide
        for d in model.diagnostics:
            s = _v(d.severity)
            if s in ("fatal", "error", "warning"):
                rows.append((s, "Compile", d.code, d.message[:400], "", d.location_text or ""))
    for f in model.check_findings:
        if _in(scope, f.instance_path or f.endpoint_path):
            rows.append((_v(f.severity), "Check", f.check_id, f.title, f.endpoint_path or f.instance_path or "",
                         f"{f.file}:{f.line}" if f.file and f.line else (f.file or "")))
    if not rows:
        return '<div class="empty ok">✓ No errors or findings in this scope.</div>'
    order = {"fatal": 0, "error": 1, "warning": 2, "note": 3, "info": 4}
    rows.sort(key=lambda r: (order.get(r[0], 9), r[2], r[4]))
    norm = {"fatal": "error", "info": "note"}
    cnt: dict[str, int] = {}
    body = []
    for s, src, code, title, obj, loc in rows:
        k = norm.get(s, s)
        cnt[k] = cnt.get(k, 0) + 1
        if len(body) < 2000:
            tag = {"error": "t-err", "warning": "t-warn"}.get(k, "t-note")
            text = _esc(" ".join([code, title, obj, loc]).lower())
            body.append(f'<tr data-f="{k} {src.lower()}" data-t="{text}"><td><span class="tag {tag}">{_esc(s)}</span></td>'
                        f'<td>{src}</td><td class="nm b">{_esc(code)}</td><td>{_esc(title)}</td>'
                        f'<td class="nm">{_esc(_rel(obj, scope))}</td><td class="nm mut">{_esc(loc)}</td></tr>')
    more = f'<div class="empty">… {len(rows) - 2000} more (all in the Findings panel)</div>' if len(rows) > 2000 else ""
    chips = _chips("chk", [("", f"All {len(rows)}")]
                   + [(k, f"{k.title()} {cnt[k]}") for k in ("error", "warning", "note") if cnt.get(k)])
    return (_toolbar("chk", "Filter check, rule, object, file…", chips)
            + '<div class="tw"><table class="grid" id="chk"><thead><tr><th>Severity</th><th>Source</th><th>Check</th>'
            '<th>Rule</th><th>Object</th><th>Location</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>{more}')


def _changes_v2(review: dict[str, Any] | None, report_html: str | None, root: Any = None) -> str:
    if report_html:
        s = (review or {}).get("summary") or {}
        frm = ((review or {}).get("compared") or {}).get("from") or {}
        outside = s.get("outside_socbuilder", 0)
        pills = (f'<div class="tb"><span class="pill">{s.get("files", 0)} file(s)</span>'
                 f'<span class="pill ok">{s.get("by_socbuilder", 0)} by SoC Builder</span>'
                 f'<span class="pill{" bad" if outside else ""}">{outside} outside SoC Builder</span>'
                 f'<span class="pill nm">+{s.get("added_lines", 0)} / −{s.get("removed_lines", 0)}</span>'
                 f'<span class="cnt">compared with {_esc(frm.get("what") or "")} {_esc(frm.get("snapshot") or "")}</span></div>')
        return pills + f'<iframe class="report" title="Change report" srcdoc="{_esc(report_html)}" onload="dxFit(this)"></iframe>'
    if review and review.get("error"):
        return f'<div class="note warn">The change report could not be built: {_esc(review["error"])}</div>'
    return _change_record(review) + _ecr_records(review, root)


def _hier_v2(model: DesignModel, scope: str | None) -> str:
    insts = _scope_instances(model, scope)
    if not insts:
        return '<div class="empty">No elaborated instances in this scope.</div>'
    base = scope.count(".") if scope else -1

    def row(i: Any, name: str, copies: int) -> str:
        pad = 12 + max(0, i.path.count(".") - base - 1) * 16
        prm = "".join(f'<span class="kv">{_esc(k)}={_esc(v)}</span>' for k, v in list(i.parameter_values.items())[:8])
        rep = f'<span class="tag t-note">×{copies}</span> ' if copies > 1 else ""
        text = _esc(f"{i.path} {i.definition_name}".lower())
        return (f'<tr data-f="" data-t="{text}"><td style="padding-left:{pad}px"><span class="nm b">{_esc(name)}</span> '
                f'{rep}<span class="nm mut">{_esc(i.definition_name)}</span></td><td>{prm}</td></tr>')

    keys = [".".join(_NUM.sub("#", _REP.sub("[*]", s)) for s in i.path.split(".")) for i in insts]
    copies: dict[str, int] = {}
    for k in keys:
        copies[k] = copies.get(k, 0) + 1
    seen: set[str] = set()
    short = []
    for i, k in zip(insts, keys):
        if k not in seen:
            seen.add(k)
            short.append(row(i, k.rsplit(".", 1)[-1], copies[k]))
    full = [row(i, i.name, 1) for i in insts[:5000]]
    more = f'<div class="empty">… {len(insts) - 5000} more instances not listed</div>' if len(insts) > 5000 else ""
    th = "<thead><tr><th>Instance · module</th><th>Parameters</th></tr></thead>"
    return (_toolbar("hier", "Search instance or module…",
                     '<label class="pill"><input type="checkbox" checked onchange="dxCollapse(this.checked)"> '
                     'Collapse repeated copies (g[0..n], u_x0..u_xN)</label>')
            + f'<div class="tw"><table class="grid" id="hier-c" data-q="hier">{th}<tbody>{"".join(short[:5000])}</tbody></table>'
            f'<table class="grid" id="hier" style="display:none">{th}<tbody>{"".join(full)}</tbody></table></div>{more}')


def _params_v2(model: DesignModel, scope: str | None) -> str:
    defs = {i.definition_id for i in _scope_instances(model, scope)}
    name = {d.id: d.name for d in model.definitions}
    by: dict[str, list[Any]] = {}
    local = 0
    for p in model.parameters:
        if p.definition_id in defs:
            if p.is_local:
                local += 1
            else:
                by.setdefault(p.definition_id, []).append(p)
    if not by:
        return '<div class="empty">No parameters for the modules in this scope.</div>'
    out = []
    for did in sorted(by, key=lambda d: name.get(d, d)):
        rows = "".join(f'<tr><td class="nm">{_esc(p.name)}</td><td>{_esc(p.type_text)}</td><td class="nm">{_esc(p.value)}</td></tr>'
                       for p in sorted(by[did], key=lambda x: x.name))
        out.append(f'<h4 class="nm">{_esc(name.get(did, did))}</h4><div class="tw"><table class="grid"><thead><tr><th>Parameter</th>'
                   f'<th>Type</th><th>Value</th></tr></thead><tbody>{rows}</tbody></table></div>')
    note = f'<div class="empty">{local} localparam(s) not shown.</div>' if local else ""
    return "".join(out) + note


def _filelist_v2(text: str | None) -> str:
    if not text:
        return '<div class="empty">No filelist for this scope (a virtual structure has no compiled sources yet).</div>'
    if text.startswith("(filelist not available"):
        return f'<div class="note warn">{_esc(text)}</div>'
    lines = text.splitlines()
    src = sum(1 for x in lines if x.strip() and not x.lstrip().startswith(("//", "#", "+", "-")))
    return (f'<div class="tb"><span class="pill">{src} source file(s)</span><span class="pill">{len(lines)} line(s)</span>'
            f'<span class="cnt"></span><button class="btn" data-copy="fl">Copy</button></div>'
            f'<pre class="code" id="fl">{_esc(text)}</pre>')


_PRO_CSS = """
:root{--bg:#f2f5f9;--card:#fff;--sub:#f8fafc;--ink:#0b1324;--ink2:#334155;--mut:#64748b;--line:#e3e8ef;--line2:#cfd7e3;
--navy:#13235b;--acc:#2156d9;--accb:#eaf0fd;--ok:#157347;--okb:#e6f5ec;--warn:#a85b06;--warnb:#fff3e0;--err:#b42318;--errb:#fdecec;
--sans:"Segoe UI Variable Text","Segoe UI",Inter,Roboto,"Helvetica Neue",Arial,sans-serif;
--mono:"JetBrains Mono","Cascadia Code","Cascadia Mono","SF Mono",Menlo,Consolas,"Liberation Mono",monospace;
--sh:0 1px 2px rgba(15,23,42,.04),0 6px 18px rgba(15,23,42,.05)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:13.5px/1.55 var(--sans);font-variant-numeric:tabular-nums;
-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
.nm,code,pre{font-family:var(--mono);font-size:12px;font-variant-ligatures:none}
.b{font-weight:600}.mut{color:var(--mut)}.num{text-align:right}
.wrap{max-width:1320px;margin:0 auto;padding:20px 24px 40px}
.hub{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh);padding:16px 20px;margin-bottom:14px}
.hub-top{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin-bottom:14px}
.logo{width:40px;height:40px;border-radius:10px;background:linear-gradient(145deg,var(--navy),var(--acc));color:#fff;
display:grid;place-items:center;font-weight:700;font-size:17px;flex:none}
h1{margin:0;font-size:19px;font-weight:650;letter-spacing:-.2px}h1 span{font-weight:400;color:var(--mut)}
.meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:5px}
.pill{display:inline-flex;gap:6px;align-items:center;padding:2px 10px;border-radius:999px;background:var(--sub);
border:1px solid var(--line);color:var(--ink2);font-size:12px}
.pill.virt{background:var(--warnb);border-color:#f3cf94;color:var(--warn)}
.pill.ok{background:var(--okb);border-color:#b6e0c4;color:var(--ok)}.pill.bad{background:var(--errb);border-color:#f2b8b5;color:var(--err)}
.act{margin-left:auto;display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.act a,.btn,.chip{font:500 12px var(--sans);color:var(--ink2);background:var(--card);border:1px solid var(--line2);
border-radius:999px;padding:4px 11px;cursor:pointer;text-decoration:none;white-space:nowrap}
.act a:hover,.btn:hover,.chip:hover{border-color:var(--acc);color:var(--acc)}
.chip.on{background:var(--acc);border-color:var(--acc);color:#fff}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
.kpi{background:var(--sub);border:1px solid var(--line);border-top:3px solid var(--line2);border-radius:11px;padding:10px 14px}
.kpi.ok{border-top-color:#3aa76d}.kpi.warn{border-top-color:#e39a2b}.kpi.bad{border-top-color:#d64545}
.kl{font-size:10.5px;font-weight:650;text-transform:uppercase;letter-spacing:.6px;color:var(--mut)}
.kv2{font-size:24px;font-weight:650;line-height:1.2;margin-top:2px}
.kpi.ok .kv2{color:var(--ok)}.kpi.warn .kv2{color:var(--warn)}.kpi.bad .kv2{color:var(--err)}
.ks{font-size:11.5px;color:var(--mut)}
.sec{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh);margin-bottom:12px;overflow:hidden}
.sec>summary{list-style:none;cursor:pointer;user-select:none;display:flex;align-items:baseline;gap:10px;padding:12px 20px;
font-size:14px;font-weight:650}
.sec>summary::-webkit-details-marker{display:none}
.sec>summary::before{content:"▸";color:var(--mut);font-size:11px;transition:transform .15s}
.sec[open]>summary::before{transform:rotate(90deg)}
.sec[open]>summary{border-bottom:1px solid var(--line)}
.sec .no{color:var(--acc);font-family:var(--mono);font-size:12px}
.sec .sub{margin-left:auto;font-weight:400;font-size:12px;color:var(--mut)}
.sb{padding:14px 20px 18px}
.tb{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:10px}
.q{font:12.5px var(--sans);min-width:260px;padding:6px 10px;border:1px solid var(--line2);border-radius:8px;background:var(--sub);color:var(--ink)}
.q:focus{outline:none;border-color:var(--acc);background:#fff;box-shadow:0 0 0 3px var(--accb)}
.cnt{margin-left:auto;color:var(--mut);font-size:12px}
.tw{border:1px solid var(--line);border-radius:10px;overflow:auto;max-height:520px}
table.grid{width:100%;border-collapse:separate;border-spacing:0;font-size:12.5px}
table.grid th{position:sticky;top:0;z-index:1;background:#f4f7fb;text-align:left;font-size:10.5px;font-weight:650;
letter-spacing:.5px;text-transform:uppercase;color:var(--ink2);padding:8px 12px;border-bottom:1px solid var(--line2);white-space:nowrap}
table.grid td{padding:6px 12px;border-bottom:1px solid var(--line);vertical-align:middle}
table.grid tbody tr:nth-child(even) td{background:#fcfdfe}
table.grid tbody tr:hover td{background:#f1f5fd}
table.grid tr.grp td{background:#eef2f8;color:var(--navy);font-size:11px;font-weight:700;letter-spacing:.4px;
text-transform:uppercase;padding:5px 12px}
tr.grp td span{color:var(--mut);font-weight:500;margin-left:6px}
.dir{display:inline-block;min-width:46px;text-align:center;font:600 10.5px var(--mono);padding:1px 6px;border-radius:5px}
.d-in{background:#e3f1fd;color:#0b5c99}.d-out{background:#e6f5ec;color:#157347}.d-inout{background:#f1e8fd;color:#6b2fb3}
.d-ref{background:var(--sub);color:var(--mut)}
.pin{display:inline-block;font:11.5px var(--mono);background:var(--sub);border:1px solid var(--line);border-radius:5px;
padding:0 6px;margin:1px 4px 1px 0}
.more{font-size:11.5px;color:var(--acc);font-weight:600}
.tag{display:inline-block;font-size:10.5px;font-weight:650;letter-spacing:.3px;text-transform:uppercase;padding:1px 7px;border-radius:5px}
.t-err{background:var(--errb);color:var(--err)}.t-warn{background:var(--warnb);color:var(--warn)}
.t-note{background:var(--sub);color:var(--mut);border:1px solid var(--line)}.t-ok{background:var(--okb);color:var(--ok)}
.kv{display:inline-block;font:11px var(--mono);background:var(--accb);color:#1d3f99;border-radius:5px;padding:0 6px;margin:1px 4px 1px 0}
.pg{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
.pc{border:1px solid var(--line);border-radius:10px;background:var(--sub);padding:10px 12px}
.pc h4{margin:0 0 6px;padding-bottom:5px;border-bottom:1px solid var(--line);color:var(--acc);font-size:12.5px}
.pr{display:grid;grid-template-columns:1fr auto auto;gap:8px;font-size:12px;padding:1px 0}
.sch{border:1px solid var(--line);border-radius:10px;overflow:auto;max-height:640px;background:#ffffff;padding:8px}
pre.code{margin:0;background:#0f172a;color:#e2e8f0;border-radius:10px;padding:12px 14px;overflow:auto;max-height:460px;
font-size:11.5px;line-height:1.6}
iframe.report{width:100%;min-height:640px;border:1px solid var(--line);border-radius:10px;background:#f4f6f9}
.empty{color:var(--mut);padding:6px 0}.empty.ok{color:var(--ok);font-weight:600}
.note{padding:9px 13px;border-radius:9px;font-size:12.5px;margin-bottom:10px}.note.warn{background:var(--warnb);border:1px solid #f3cf94}
footer{text-align:center;color:var(--mut);font-size:11.5px;padding:18px}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;margin-bottom:12px}
.ch{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh);padding:14px 18px}
.ch-h{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:10px}
.ch-h h3{margin:0;font-size:13.5px;font-weight:650}.ch-h span{font-size:11.5px;color:var(--mut)}
.dn{display:flex;align-items:center;gap:16px}.lgs{flex:1;font-size:12px}
.lg{display:flex;align-items:center;gap:8px;padding:2px 0}.lg i{width:9px;height:9px;border-radius:3px;display:inline-block}
.lg b{margin-left:auto;font-variant-numeric:tabular-nums}
.hb{margin-bottom:8px}.hb-t{display:flex;justify-content:space-between;gap:8px;font-size:12px;margin-bottom:3px}
.hb-t span:last-child{color:var(--mut);white-space:nowrap}
.hb-k{height:7px;border-radius:999px;background:#e8edf4;overflow:hidden}.hb-k div{height:100%;border-radius:999px}
@media print{body{background:#fff}.act,.tb{display:none}.sec{box-shadow:none;break-inside:avoid-page}.tw{max-height:none}}
"""

# reference-manual look (same colours and tables as the spec export), applied over _PRO_CSS
_MANUAL_CSS = """
body{background:#fff;color:#1a1a1a}
.hub{border:0;border-top:8px solid #0b2a4a;border-radius:0;box-shadow:none;padding:20px 0}
.logo{display:none}h1{font-size:26px;color:#0b2a4a}
.sec{border:0;border-radius:0;box-shadow:none;overflow:visible;margin-bottom:22px}
.sec>summary{font-size:19px;color:#0b2a4a;border-bottom:2px solid #0b2a4a;padding:8px 0}
.sec[open]>summary{border-bottom:2px solid #0b2a4a}.sec .no{font-size:19px;color:#0b2a4a}.sb{padding:14px 0}
.tw{border:0;border-radius:0}
table.grid{border-collapse:collapse;border-top:2px solid #0b2a4a;border-bottom:2px solid #0b2a4a}
table.grid th{background:#e9eef4;color:#0b2a4a;text-transform:none;letter-spacing:0;font-size:12.5px}
table.grid th,table.grid td{border:1px solid #c9d1dc}
"""

_PRO_JS = """
function dxAll(o){document.querySelectorAll('details.sec').forEach(function(d){d.open=o;});}
function dxFilter(id){
  var inp=document.querySelector('.q[data-for="'+id+'"]');var q=inp?inp.value.toLowerCase():'';
  var c=document.querySelector('.chip.on[data-for="'+id+'"]');var f=c?c.getAttribute('data-f'):'';var n=0;
  document.querySelectorAll('#'+id+',table[data-q="'+id+'"]').forEach(function(t){
    var vis=t.style.display!=='none',g=null,gv=false;
    Array.prototype.forEach.call(t.tBodies[0].rows,function(r){
      if(r.classList.contains('grp')){if(g)g.style.display=gv?'':'none';g=r;gv=false;return;}
      var ok=(!f||(' '+r.getAttribute('data-f')+' ').indexOf(' '+f+' ')>=0)&&(!q||(r.getAttribute('data-t')||'').indexOf(q)>=0);
      r.style.display=ok?'':'none';if(ok){gv=true;if(vis)n++;}
    });
    if(g)g.style.display=gv?'':'none';
  });
  var s=document.getElementById(id+'-n');if(s)s.textContent=(q||f)?n+' shown':'';
}
document.addEventListener('click',function(e){
  var c=e.target.closest('.chip[data-for]');
  if(c){var id=c.getAttribute('data-for');document.querySelectorAll('.chip[data-for="'+id+'"]').forEach(function(x){x.classList.remove('on');});
    c.classList.add('on');dxFilter(id);return;}
  var k=e.target.closest('[data-copy]');
  if(k){var t=document.getElementById(k.getAttribute('data-copy'));if(t&&navigator.clipboard){navigator.clipboard.writeText(t.textContent);k.textContent='Copied';}}
});
document.addEventListener('input',function(e){if(e.target.classList.contains('q'))dxFilter(e.target.getAttribute('data-for'));});
function dxZoom(k,b){var s=document.querySelector('#sch svg');if(!s)return;
  var w=s.viewBox&&s.viewBox.baseVal&&s.viewBox.baseVal.width?s.viewBox.baseVal.width:s.getBoundingClientRect().width;
  if(!k){s.style.width='';s.style.maxWidth='100%';}else{s.style.maxWidth='none';s.style.width=Math.round(w*k)+'px';}
  document.querySelectorAll('.zb').forEach(function(x){x.classList.toggle('on',x===b);});}
function dxCollapse(on){document.getElementById('hier-c').style.display=on?'':'none';
  document.getElementById('hier').style.display=on?'none':'';dxFilter('hier');}
function dxFit(f){function h(){try{f.style.height=(f.contentDocument.documentElement.scrollHeight+4)+'px';}catch(e){}}
  h();try{new ResizeObserver(h).observe(f.contentDocument.body);}catch(e){}}
"""


_SEV_COL = {"error": "#d64545", "warning": "#e39a2b", "note": "#94a3b8"}
_BAR = "linear-gradient(90deg,#2156d9,#14b8a6)"


def _hbars(rows: list[tuple[str, int, str, str]]) -> str:
    """Horizontal bars: (label, value, colour, extra text)."""
    if not rows:
        return '<div class="empty">Nothing to show.</div>'
    top = max(v for _, v, _, _ in rows) or 1
    return "".join(
        f'<div class="hb"><div class="hb-t"><span class="nm">{_esc(lb)}</span>'
        f'<span>{v}{(" · " + _esc(x)) if x else ""}</span></div>'
        f'<div class="hb-k"><div style="width:{max(2, round(100 * v / top))}%;background:{c}"></div></div></div>'
        for lb, v, c, x in rows)


def _donut(parts: list[tuple[str, int, str]], center: str, sub: str) -> str:
    tot = sum(v for _, v, _ in parts)
    r = 44
    circ = 2 * 3.14159265 * r
    segs, off = [], 0.0
    for _, v, col in parts:
        if v <= 0 or not tot:
            continue
        ln = circ * v / tot
        segs.append(f'<circle cx="60" cy="60" r="{r}" fill="none" stroke="{col}" stroke-width="14" '
                    f'stroke-dasharray="{ln:.1f} {circ:.1f}" stroke-dashoffset="{-off:.1f}" transform="rotate(-90 60 60)"/>')
        off += ln
    leg = "".join(f'<div class="lg"><i style="background:{col}"></i>{_esc(lb)}<b>{v}</b></div>' for lb, v, col in parts)
    return (f'<div class="dn"><svg width="120" height="120" viewBox="0 0 120 120">'
            f'<circle cx="60" cy="60" r="{r}" fill="none" stroke="#e3e8ef" stroke-width="14"/>{"".join(segs)}'
            f'<text x="60" y="58" text-anchor="middle" font-size="19" font-weight="700" fill="#0b1324">{_esc(center)}</text>'
            f'<text x="60" y="74" text-anchor="middle" font-size="10" fill="#64748b">{_esc(sub)}</text></svg>'
            f'<div class="lgs">{leg}</div></div>')


# ---- section providers: each returns (body, subtitle, open) from the render context. A template picks them by name.
def _p_io(c: dict[str, Any]) -> tuple[str, str, bool]:
    return c["io_html"], f"{c['label']} ports only · {c['n_io']} port(s) · submodule pins not listed", True


def _p_interfaces(c: dict[str, Any]) -> tuple[str, str, bool]:
    return _top_interfaces(c["model"], c["root"]), "", False


def _p_schematic(c: dict[str, Any]) -> tuple[str, str, bool]:
    if c["schematic"]:
        zoom = "".join(f'<button class="chip zb{" on" if k == "0" else ""}" onclick="dxZoom({k},this)">{t}</button>'
                       for k, t in (("0", "Fit"), ("0.5", "50%"), ("1", "100%"), ("1.5", "150%"), ("2", "200%")))
        schem = f'<div class="tb">{zoom}</div><div class="sch" id="sch">{render_svg(from_payload(c["schematic"]))}</div>'
    else:
        schem = ('<div class="empty">No schematic picture: open this scope in the schematic view, then make the dossier '
                 'from there.</div>')
    return schem, c["label"], True


def _p_findings(c: dict[str, Any]) -> tuple[str, str, bool]:
    return _findings_v2(c["model"], c["scope"]), c["chk_sub"], True


def _p_changes(c: dict[str, Any]) -> tuple[str, str, bool]:
    report = c["change_report_html"]
    return _changes_v2(c["review"], report, c["model"].project.root_dir), "same as the change report" if report else "", bool(report)


def _p_hierarchy(c: dict[str, Any]) -> tuple[str, str, bool]:
    return _hier_v2(c["model"], c["scope"]), f"{len(c['insts'])} instance(s)", False


def _p_parameters(c: dict[str, Any]) -> tuple[str, str, bool]:
    return _params_v2(c["model"], c["scope"]), "", False


def _p_filelist(c: dict[str, Any]) -> tuple[str, str, bool]:
    return _filelist_v2(c["filelist_text"]), "compile closure (.f)", False


SECTION_PROVIDERS = {"io": _p_io, "interfaces": _p_interfaces, "schematic": _p_schematic, "findings": _p_findings,
                     "changes": _p_changes, "hierarchy": _p_hierarchy, "parameters": _p_parameters,
                     "filelist": _p_filelist}

# (html id, provider name, title), in page order
DOSSIER_SECTIONS = (("sec-io", "io", "Boundary I/O"), ("sec-if", "interfaces", "Interfaces on the boundary"),
                    ("sec-sch", "schematic", "Block diagram"), ("sec-chk", "findings", "Errors & findings"),
                    ("sec-chg", "changes", "Change & review report"), ("sec-hier", "hierarchy", "Elaborated hierarchy"),
                    ("sec-par", "parameters", "Module parameters"), ("sec-fl", "filelist", "Filelist"))


def _render_sections(sections: tuple[tuple[str, str, str], ...], ctx: dict[str, Any]) -> str:
    out = []
    for no, (sid, source, title) in enumerate(sections, 1):
        body, sub, open_ = SECTION_PROVIDERS[source](ctx)
        out.append(_sec(sid, no, title, body, sub, open_=open_))
    return "".join(out)


def render_dossier(
        model: DesignModel, scope: str | None = None, *, scope_kind: str = "real",
        schematic: dict[str, Any] | None = None, filelist_text: str | None = None,
        review: dict[str, Any] | None = None, change_report_html: str | None = None, tool_version: str = "") -> str:
    """The complete dossier HTML for ``scope`` (None = the design top): the scope's own I/O (its boundary only), its
    interfaces, the schematic, findings, the change report (``change_report_html``: the change report page itself; else
    the plain record in ``review``), hierarchy, parameters and filelist. Light, print-friendly, fully offline."""
    insts = _scope_instances(model, scope)
    root = _root(model, scope)
    comp = model.compilation
    label = scope or model.project.top or model.project.name
    virt = scope_kind != "real"
    io_n, io_html = _top_io(model, root)
    from .dossier_io import io_section
    io_html = io_section(model, root) or io_html   # the .io format; the plain table if IO Studio cannot
    n_io = sum(io_n.values())
    comp_err = sum(1 for d in model.diagnostics if _v(d.severity) in ("error", "fatal"))
    comp_warn = sum(1 for d in model.diagnostics if _v(d.severity) == "warning")
    fs = [f for f in model.check_findings if _in(scope, f.instance_path or f.endpoint_path)]
    chk_err = sum(1 for f in fs if _v(f.severity) in ("error", "fatal"))
    chk_warn = sum(1 for f in fs if _v(f.severity) == "warning")
    chk_note = len(fs) - chk_err - chk_warn
    ok = _v(comp.status) == "ok"
    when = str(comp.created_at or "")[:16].replace("T", " ")
    rs = (review or {}).get("summary") or {}
    if review and not review.get("error"):
        chg = _kpi("Changed files", rs.get("files", 0),
                   f"{rs.get('by_socbuilder', 0)} by SoC Builder · {rs.get('outside_socbuilder', 0)} outside",
                   "warn" if rs.get("outside_socbuilder") else "")
    else:
        chg = _kpi("Changed files", "—", "change report not included")
    nav = "".join(f'<a href="#{i}">{t}</a>' for i, t in (("sec-io", "I/O"), ("sec-sch", "Schematic"),
                                                         ("sec-chk", "Findings"), ("sec-chg", "Changes"),
                                                         ("sec-hier", "Hierarchy"), ("sec-fl", "Filelist")))
    io_sub = f"{io_n['IN']} in · {io_n['OUT']} out" + (f" · {io_n['INOUT']} inout" if io_n["INOUT"] else "")
    head = (f'<header class="hub"><div class="hub-top"><div class="logo">{_esc((model.project.name or "S")[:1].upper())}</div>'
            f'<div><h1>{_esc(model.project.name)} <span>· Design dossier</span></h1><div class="meta">'
            f'<span class="pill{" virt" if virt else ""}">{"Virtual / wrapper" if virt else "Scope"} <b class="nm">{_esc(label)}</b></span>'
            f'<span class="pill">Top <b class="nm">{_esc(model.project.top)}</b></span>'
            f'<span class="pill">Snapshot <span class="nm">{_esc(model.snapshot_id)}</span></span>'
            f'<span class="pill">Built {_esc(when)}</span>'
            f'<span class="pill {"ok" if ok else "bad"}">Compile {_esc(_v(comp.status) or "?")}</span></div></div>'
            f'<nav class="act">{nav}<button class="btn" onclick="dxAll(true)">Expand all</button>'
            '<button class="btn" onclick="dxAll(false)">Collapse all</button></nav></div><div class="kpis">'
            + _kpi("Instances", len(insts), f"{len({i.definition_id for i in insts})} unique modules")
            + _kpi("Boundary I/O", n_io, io_sub)
            + _kpi("Compile errors", comp_err, f"{comp_warn} warning(s) · design-wide", "bad" if comp_err else "ok")
            + _kpi("Check errors", chk_err, f"{chk_warn} warning(s) · {chk_note} note(s)", "bad" if chk_err else "ok")
            + chg + "</div></header>")
    body = _render_sections(DOSSIER_SECTIONS, {
        "model": model, "scope": scope, "root": root, "label": label, "insts": insts, "io_html": io_html, "n_io": n_io,
        "chk_sub": f"{chk_err} error(s) · {chk_warn} warning(s) · {chk_note} note(s)", "schematic": schematic,
        "review": review, "change_report_html": change_report_html, "filelist_text": filelist_text})
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_esc(model.project.name)} · {_esc(label)} · design dossier</title>'
            f'<style>{_PRO_CSS}{CHART_CSS}{_MANUAL_CSS}{LAYOUT_CSS}.io-open{{color:#b42318;background:#fdecec}}</style><script>{_PRO_JS}{LAYOUT_JS}</script></head>'
            f'<body><div class="wrap">{head}{_dash(model, insts, root, fs, review)}{body}<footer>Generated by SoC Builder {_esc(comp.tool_version or tool_version)} · '
            f'{datetime.now():%Y-%m-%d %H:%M} · self-contained, works offline · snapshot {_esc(model.snapshot_id)}</footer>'
            '</div></body></html>')
