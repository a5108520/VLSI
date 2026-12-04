"""Findings report: one self-contained file to read, filter, share and archive (HTML), or to process (CSV / JSON).

Content: snapshot / project header, totals (active, waived, by severity), a summary per check with its explanation, then
every finding with its location, the RTL lines around it (marked if the file changed since the compile), evidence,
suggested actions and - when waived - the waiver and its reason; stale / expired waivers are listed at the end.
"""

from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import html
import io
import json
from pathlib import Path
from typing import Any

from socrtl.model.schema import DesignModel
from socrtl.services.check_service import sort_for_display
from socrtl.services.check_service.explain import about
from socrtl.services.waiver_service import Applied

_SEV_ORDER = {"fatal": 0, "error": 1, "warning": 2, "note": 3}


def excerpt(model: DesignModel, rel_path: str | None, line: int | None, context: int = 2) -> dict[str, Any] | None:
    """The RTL lines around ``line`` as compiled; ``stale`` if the file changed (or vanished) since the snapshot."""
    if not rel_path or not line:
        return None
    sf = next((f for f in model.files if f.rel_path == rel_path), None)
    if sf is None:
        return None
    p = Path(sf.path)
    if not p.is_file():
        return {"stale": True, "lines": [], "first": line}
    data = p.read_bytes()
    lines = data.decode("utf-8", "replace").splitlines()
    lo, hi = max(1, line - context), min(len(lines), line + context)
    return {"stale": hashlib.sha256(data).hexdigest() != sf.sha256, "first": lo,
            "lines": [(n, lines[n - 1], n == line) for n in range(lo, hi + 1)]}


def build(model: DesignModel, applied: Applied, waivers_file: str | None = None) -> dict[str, Any]:
    order = {id(f): i for i, f in enumerate(sort_for_display([f for f, _ in applied.rows]))}
    rows = sorted(applied.rows, key=lambda r: order[id(r[0])])
    by_check: dict[str, dict[str, Any]] = {}
    for f, w in rows:
        c = by_check.setdefault(f.check_id, {**about(f.check_id), "active": 0, "waived": 0, "severity": f.severity.value})
        c["waived" if w else "active"] += 1
        if _SEV_ORDER[f.severity.value] < _SEV_ORDER[c["severity"]]:
            c["severity"] = f.severity.value
    sev: dict[str, int] = {}
    for f, w in rows:
        if w is None:
            sev[f.severity.value] = sev.get(f.severity.value, 0) + 1
    return {
        "snapshot": model.compilation.snapshot_id, "project": model.project.name, "top": model.project.top,
        "compiled_at": model.compilation.created_at, "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "waivers_file": waivers_file,
        "totals": {"findings": len(rows), "active": len(applied.active), "waived": len(applied.waived), "by_severity": sev},
        "checks": sorted(by_check.values(), key=lambda c: (_SEV_ORDER[c["severity"]], c["check"])),
        "findings": [{**f.model_dump(mode="json"), "waived": w is not None, "waiver": w.as_dict() if w else None,
                      "excerpt": excerpt(model, f.file, f.line)} for f, w in rows],
        "stale_waivers": [w.as_dict() for w in applied.stale],
        "expired_waivers": [w.as_dict() for w in applied.expired],
    }


def render_json(rep: dict[str, Any]) -> str:
    return json.dumps(rep, indent=2)


CSV_COLUMNS = ("severity", "check_id", "title", "instance_path", "endpoint_path", "message", "file", "line", "column",
               "suggested_actions", "waived", "waiver_reason", "fingerprint")


def render_csv(rep: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for f in rep["findings"]:
        w.writerow([f["severity"], f["check_id"], f["title"], f["instance_path"] or "", f["endpoint_path"] or "",
                    f["message"], f["file"] or "", f["line"] or "", f["column"] or "", " | ".join(f["suggested_actions"]),
                    "yes" if f["waived"] else "no", (f["waiver"] or {}).get("reason", ""), f["fingerprint"]])
    return out.getvalue()


def render_text(rep: dict[str, Any], show_waived: bool = False, explain: bool = False) -> str:
    L: list[str] = []
    shown_checks = set()
    for f in rep["findings"]:
        if f["waived"] and not show_waived:
            continue
        L.append(f"{f['check_id']} {f['severity'].upper()}  {f['title']}" + ("   [WAIVED]" if f["waived"] else ""))
        if explain and f["check_id"] not in shown_checks:
            shown_checks.add(f["check_id"])
            a = about(f["check_id"])
            for k in ("what", "why", "fix"):
                if a[k]:
                    L.append(f"  {k:9}: {a[k]}")
        if f["instance_path"]:
            L.append(f"  instance : {f['instance_path']}")
        if f["endpoint_path"]:
            L.append(f"  endpoint : {f['endpoint_path']}")
        L.append(f"  {f['message']}")
        L.append(f"  RTL      : {f['file']}:{f['line']}:{f['column']}" if f["file"] else "  RTL      : <no location>")
        for a in f["suggested_actions"]:
            L.append(f"  suggest  : {a}")
        if f["waived"]:
            L.append(f"  waived   : {f['waiver']['reason']}")
        L.append(f"  id       : {f['fingerprint']}")
        L.append("")
    return "\n".join(L)


def render_summary(rep: dict[str, Any]) -> str:
    L = [f"{'check':8} {'severity':8} {'active':>6} {'waived':>6}  title"]
    for c in rep["checks"]:
        L.append(f"{c['check']:8} {c['severity']:8} {c['active']:>6} {c['waived']:>6}  {c['title']}")
    return "\n".join(L)


def footer(rep: dict[str, Any]) -> str:
    t = rep["totals"]
    sev = ", ".join(f"{n} {s}" for s, n in sorted(t["by_severity"].items(), key=lambda kv: _SEV_ORDER[kv[0]])) or "none"
    s = f"{t['active']} finding(s): {sev}"
    if t["waived"]:
        s += f"; {t['waived']} waived"
    if rep["stale_waivers"]:
        s += f"; {len(rep['stale_waivers'])} stale waiver(s) match nothing: " + "; ".join(
            f"{w['check']}{' @ ' + w['where'] if w.get('where') else ''}" for w in rep["stale_waivers"])
    if rep["expired_waivers"]:
        s += f"; {len(rep['expired_waivers'])} expired waiver(s) not applied"
    return s


_CSS = """
body{font:13px/1.45 system-ui,Segoe UI,sans-serif;margin:0;background:#f6f7f9;color:#1f2328}
header{background:#1f2430;color:#e6e6e6;padding:14px 22px}header h1{margin:0 0 4px;font-size:18px}header .m{opacity:.75}
main{padding:16px 22px;max-width:1300px}
.tiles{display:flex;gap:10px;margin:0 0 14px}.tile{background:#fff;border:1px solid #d8dde3;border-radius:6px;padding:8px 14px;min-width:90px}
.tile b{display:block;font-size:20px}.error b,.fatal b{color:#c62828}.warning b{color:#b26a00}.note b{color:#1565c0}.waived b{color:#6a737d}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #d8dde3}th,td{padding:5px 8px;border-bottom:1px solid #eceff2;text-align:left;vertical-align:top}
th{background:#f0f2f5;font-weight:600}td.n{text-align:right}
.sev{font-weight:600;font-size:11px;padding:1px 6px;border-radius:3px;color:#fff}.sev.error,.sev.fatal{background:#c62828}.sev.warning{background:#b26a00}.sev.note{background:#1565c0}
.bar{display:flex;gap:10px;align-items:center;margin:18px 0 8px}.bar input{flex:1;padding:6px 8px;border:1px solid #c6ccd3;border-radius:4px}
.f{background:#fff;border:1px solid #d8dde3;border-left:4px solid #999;border-radius:4px;margin:0 0 8px;padding:8px 12px}
.f.error,.f.fatal{border-left-color:#c62828}.f.warning{border-left-color:#b26a00}.f.note{border-left-color:#1565c0}.f.w{opacity:.6}
.f h3{margin:0 0 4px;font-size:13px}.f .k{color:#57606a;display:inline-block;min-width:70px}
pre{background:#f6f8fa;border:1px solid #e1e4e8;border-radius:4px;padding:6px 8px;margin:6px 0;overflow:auto;font:12px/1.4 Consolas,monospace}
pre .hl{background:#fff3c4;display:block}.stale{color:#b26a00}.tag{background:#6a737d;color:#fff;border-radius:3px;padding:0 5px;font-size:11px}
code{font:12px Consolas,monospace}.help{color:#57606a;font-size:12px}
"""

_JS = """
const q=document.getElementById('q'),sw=document.getElementById('sw'),cnt=document.getElementById('cnt');
function run(){let re=null,t=q.value.trim().toLowerCase();if(t.startsWith('re:')){try{re=new RegExp(t.slice(3),'i')}catch(e){}}
let n=0;document.querySelectorAll('.f').forEach(e=>{const s=e.dataset.s;const ok=(!t||(re?re.test(s):s.includes(t)))&&(sw.checked||e.dataset.w!=='1');
e.style.display=ok?'':'none';if(ok)n++});cnt.textContent=n+' shown';}
q.oninput=run;sw.onchange=run;document.querySelectorAll('[data-c]').forEach(a=>a.onclick=()=>{q.value=a.dataset.c;run()});run();
"""


def render_html(rep: dict[str, Any]) -> str:
    e = html.escape
    t = rep["totals"]
    tiles = [("active", t["active"], "")] + [(s, t["by_severity"].get(s, 0), s) for s in ("error", "warning", "note")] + \
            [("waived", t["waived"], "waived")]
    H = [f"<!doctype html><html><head><meta charset='utf-8'><title>Findings - {e(rep['project'])}</title><style>{_CSS}</style>"
         "</head><body>",
         f"<header><h1>Findings report - {e(rep['project'])} (top {e(rep['top'])})</h1><div class='m'>snapshot "
         f"{e(rep['snapshot'])} &middot; compiled {e(rep['compiled_at'])} &middot; generated {e(rep['generated_at'])}"
         + (f" &middot; waivers {e(rep['waivers_file'])}" if rep.get("waivers_file") else "") + "</div></header><main>",
         "<div class='tiles'>" + "".join(f"<div class='tile {c}'><b>{n}</b>{e(k)}</div>" for k, n, c in tiles) + "</div>",
         "<h2>Summary by check</h2><table><tr><th>check</th><th>severity</th><th>active</th><th>waived</th><th>title</th>"
         "<th>why it matters / how to fix</th></tr>"]
    for c in rep["checks"]:
        H.append(f"<tr><td><a href='#' data-c='{e(c['check'])}'><code>{e(c['check'])}</code></a></td>"
                 f"<td><span class='sev {e(c['severity'])}'>{e(c['severity'])}</span></td><td class='n'>{c['active']}</td>"
                 f"<td class='n'>{c['waived']}</td><td>{e(c['title'])}</td><td class='help'>{e(c['why'])} <b>Fix:</b> "
                 f"{e(c['fix'])}</td></tr>")
    H.append("</table>")
    H.append("<div class='bar'><input id='q' placeholder='Filter: text in check, message, instance, file (re:... for a regex)'>"
             "<label><input type='checkbox' id='sw'> show waived</label><span id='cnt'></span></div>")
    for f in rep["findings"]:
        sev = f["severity"]
        search = " ".join(str(x or "") for x in (f["check_id"], f["title"], f["message"], f["instance_path"],
                                                 f["endpoint_path"], f["file"])).lower()
        H.append(f"<div class='f {e(sev)}{' w' if f['waived'] else ''}' data-w='{1 if f['waived'] else 0}' "
                 f"data-s='{e(search)}'><h3><span class='sev {e(sev)}'>{e(sev)}</span> <code>{e(f['check_id'])}</code> "
                 f"{e(f['title'])}" + (" <span class='tag'>waived</span>" if f["waived"] else "") + "</h3>")
        H.append(f"<div>{e(f['message'])}</div>")
        for k in ("instance_path", "endpoint_path"):
            if f[k]:
                H.append(f"<div><span class='k'>{k.split('_')[0]}</span><code>{e(f[k])}</code></div>")
        if f["file"]:
            H.append(f"<div><span class='k'>RTL</span><code>{e(f['file'])}:{f['line']}:{f['column']}</code></div>")
        x = f.get("excerpt")
        if x:
            if x["stale"]:
                H.append("<div class='stale'>the file changed since this snapshot: recompile for exact lines</div>")
            if x["lines"]:
                H.append("<pre>" + "".join(
                    f"<span class='{'hl' if hl else ''}'>{n:5} | {e(txt)}</span>" + ("" if hl else "\n")
                    for n, txt, hl in x["lines"]) + "</pre>")
        for a in f["suggested_actions"]:
            H.append(f"<div><span class='k'>suggest</span>{e(a)}</div>")
        if f["evidence"]:
            H.append(f"<details><summary class='help'>evidence</summary><pre>{e(json.dumps(f['evidence'], indent=1))}</pre>"
                     "</details>")
        if f["waived"]:
            w = f["waiver"]
            H.append(f"<div><span class='k'>waived</span>{e(w['reason'])}" + (f" ({e(w['by'])})" if w.get("by") else "")
                     + (f", until {e(w['until'])}" if w.get("until") else "") + "</div>")
        H.append(f"<div class='help'>id {e(f['fingerprint'])}</div></div>")
    if rep["stale_waivers"] or rep["expired_waivers"]:
        H.append("<h2>Waivers to clean up</h2><ul>")
        for label, ws in (("matches nothing (stale)", rep["stale_waivers"]), ("expired, not applied", rep["expired_waivers"])):
            for w in ws:
                H.append(f"<li><code>{e(w['check'])}</code> {e(w.get('where') or '')} - {e(w['reason'])} <i>{label}</i></li>")
        H.append("</ul>")
    H.append(f"</main><script>{_JS}</script></body></html>")
    return "\n".join(H)
