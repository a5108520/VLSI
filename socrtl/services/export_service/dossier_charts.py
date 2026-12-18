"""Dashboard row of the design dossier (inline SVG / CSS only, so the page still works offline): a navy overview card
with the rule-clean ring, the design size by block as columns, the findings donut, the numbered change rank, the
boundary I/O profile and the findings by check. KPI icons for the header cards live here too."""

from __future__ import annotations

from typing import Any

# (label, tone) -> icon of the KPI card
KICON = {("Instances", ""): "\u25a3", ("Boundary I/O", ""): "\u21c4",
         ("Compile errors", "ok"): "\u2713", ("Compile errors", "bad"): "\u2717",
         ("Check errors", "ok"): "\u2713", ("Check errors", "bad"): "\u26a0",
         ("Changed files", ""): "\u270e", ("Changed files", "warn"): "\u270e"}

PAL = ["#13235b", "#2156d9", "#2156d9", "#60a5fa", "#60a5fa", "#14b8a6"]
KIND_COL = {"clock": "#2156d9", "reset": "#13235b", "dft": "#8b5cf6", "interrupt": "#e39a2b", "bus": "#14b8a6",
            "signal": "#5b8def"}

CHART_CSS = """
.kpi{display:flex;justify-content:space-between;align-items:center;gap:8px}
.kpi.bad{background:#fffafa;border-color:#fecaca}
.ki{width:32px;height:32px;border-radius:8px;display:grid;place-items:center;border:1px solid var(--line);background:#fff;
color:var(--ink2);font-size:14px;flex:none}
.kpi.ok .ki{background:#ecfdf5;border-color:#bbf7d0;color:var(--ok)}.kpi.warn .ki{background:#fffbeb;border-color:#fde68a;color:var(--warn)}
.kpi.bad .ki{background:#fef2f2;border-color:#fecaca;color:var(--err)}
.hero{display:grid;grid-template-columns:340px 1fr;gap:12px;margin-bottom:12px}
.grid3{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;margin-bottom:12px}
@media(max-width:960px){.hero{grid-template-columns:1fr}}
.navy{background:linear-gradient(145deg,#13235b,#1c2f75);color:#fff;border-radius:14px;padding:18px 20px;
box-shadow:0 8px 24px rgba(20,34,87,.22);display:flex;flex-direction:column;justify-content:space-between;gap:14px}
.navy .sub{color:#a5b4fc;font-size:12px}.navy .big{font-size:32px;font-weight:700;line-height:1.2;margin:4px 0 2px}
.navy .big span{font-size:15px;font-weight:500;color:#cbd5e1}
.navy .ringrow{display:flex;align-items:center;gap:16px}.navy .rl{font-size:13px;color:#cbd5e1}.navy .rl b{font-size:18px;color:#fff}
.navy .foot{display:flex;justify-content:space-between;font-size:11.5px;color:#cbd5e1;border-top:1px solid rgba(255,255,255,.12);padding-top:10px}
.navy .foot .w{color:#fbbf24}.navy .foot .e{color:#fda4af}
.rank{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.rk{width:26px;height:26px;border-radius:7px;color:#fff;font-weight:700;font-size:12px;display:grid;place-items:center;flex:none}
.rkb{flex:1;min-width:0}.rkt{display:flex;justify-content:space-between;gap:8px;font-size:12px;margin-bottom:3px}
.rkt span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.rkt span:last-child{color:var(--mut);white-space:nowrap}
.io-prop{border-bottom:1px dotted #2156d9;cursor:help}
"""


def _vbars(rows: list[tuple[str, int, str]]) -> str:
    """Vertical columns with a value above and a name below each (the 'design size' chart of an EDA dashboard)."""
    from .dossier import _esc

    if not rows:
        return '<div class="empty">Nothing to show.</div>'
    w, base, area, left, right = 640, 125, 105, 40, 620
    top = max(v for _, v, _ in rows) or 1
    step = (right - left) / len(rows)
    bw = min(40.0, step * 0.55)
    grid = ""
    for k in range(4):
        y = base - area * k / 3
        grid += (f'<line x1="{left}" y1="{y:.0f}" x2="{right}" y2="{y:.0f}" stroke="#eef2f7"/>'
                 f'<text x="{left - 8}" y="{y + 3:.0f}" text-anchor="end" fill="#94a3b8" font-size="10">{round(top * k / 3)}</text>')
    bars = ""
    for i, (lb, v, col) in enumerate(rows):
        cx = left + step * (i + 0.5)
        bh = max(3.0, area * v / top)
        bars += (f'<rect x="{cx - bw / 2:.0f}" y="{base - bh:.0f}" width="{bw:.0f}" height="{bh:.0f}" rx="4" fill="{col}"/>'
                 f'<text x="{cx:.0f}" y="{base - bh - 5:.0f}" text-anchor="middle" fill="#0f172a" font-size="10" font-weight="600">{v}</text>'
                 f'<text x="{cx:.0f}" y="{base + 16}" text-anchor="middle" fill="#64748b" font-size="11">{_esc(lb[:14])}</text>')
    return (f'<svg viewBox="0 0 {w} 150" width="100%" height="150" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="Segoe UI, Inter, Roboto, Arial, sans-serif">{grid}{bars}</svg>')


def _ring(pct: int) -> str:
    circ = 2 * 3.14159265 * 31
    return ('<svg width="78" height="78" viewBox="0 0 78 78"><circle cx="39" cy="39" r="31" fill="none" '
            'stroke="rgba(255,255,255,.16)" stroke-width="7"/>'
            f'<circle cx="39" cy="39" r="31" fill="none" stroke="#60a5fa" stroke-width="7" stroke-linecap="round" '
            f'stroke-dasharray="{circ * pct / 100:.1f} {circ:.1f}" transform="rotate(-90 39 39)"/>'
            f'<text x="39" y="43" text-anchor="middle" fill="#fff" font-size="14" font-weight="700">{pct}%</text></svg>')


def dash(model: Any, insts: list[Any], root: Any, fs: list[Any], review: dict[str, Any] | None) -> str:
    """The analytics rows below the header: overview + size by block, then severity / change rank / I/O / checks."""
    from .dossier import _BAR, _KINDS, _SEV_COL, _donut, _esc, _guess_kind, _hbars, _v

    sev = {"error": 0, "warning": 0, "note": 0}
    by_chk: dict[str, list[int]] = {}
    bad: set[str] = set()
    touched: set[str] = set()
    for f in fs:
        s = _v(f.severity)
        s = "error" if s == "fatal" else s if s in sev else "note"
        sev[s] += 1
        by_chk.setdefault(f.check_id, [0, 0, 0])[("error", "warning", "note").index(s)] += 1
        if f.instance_path:
            touched.add(f.instance_path)
            if s == "error":
                bad.add(f.instance_path)
    n = len(insts)
    mods = len({i.definition_id for i in insts})
    n_bad = sum(1 for i in insts if i.path in bad)
    n_clean = n - sum(1 for i in insts if i.path in touched)
    clean = round(100 * (n - n_bad) / n) if n else 100
    comp_err = sum(1 for d in model.diagnostics if _v(d.severity) in ("error", "fatal"))

    sizes: dict[str, int] = {}
    if root is not None:
        pre = root.path + "."
        for i in insts:
            if i.path.startswith(pre):
                h = i.path[len(pre):].split(".", 1)[0]
                sizes[h] = sizes.get(h, 0) + 1
    srt = sorted(sizes.items(), key=lambda kv: (-kv[1], kv[0]))
    size_rows = [(k, v, PAL[min(i, len(PAL) - 1)]) for i, (k, v) in enumerate(srt[:7])]
    if len(srt) > 7:
        size_rows.append((f"{len(srt) - 7} others", sum(v for _, v in srt[7:]), "#94a3b8"))

    kinds: dict[str, int] = {}
    if root is not None:
        names = dict(_KINDS)
        km = {m.endpoint_id: (g.kind if g.kind in names else "bus")
              for g in model.interface_groups if g.instance_id == root.id for m in g.members}
        for e in model.endpoints:
            if e.instance_id == root.id and _v(e.kind) == "port":
                k = km.get(e.id) or _guess_kind(e.name)
                kinds[k] = kinds.get(k, 0) + 1
    n_io = sum(kinds.values())
    io_rows = [(lbl, kinds[k], KIND_COL.get(k, "#2156d9")) for k, lbl in _KINDS if kinds.get(k)]

    files = [f for f in ((review or {}).get("files") or []) if isinstance(f, dict)]
    files.sort(key=lambda f: -((f.get("added") or 0) + (f.get("removed") or 0)))

    def card(title: str, sub: str, body: str) -> str:
        return f'<div class="ch"><div class="ch-h"><h3>{_esc(title)}</h3><span>{_esc(sub)}</span></div>{body}</div>'

    navy = (f'<div class="navy"><div><div class="sub">Design overview &amp; signoff</div>'
            f'<div class="big">{n} <span>instances</span></div>'
            f'<div class="sub">{mods} unique modules \u00b7 {n_io} boundary I/O \u00b7 {len(sizes)} sub-block(s)</div></div>'
            f'<div class="ringrow">{_ring(clean)}<div><div class="rl"><b>{clean}%</b> rule-clean</div>'
            f'<div class="sub">{comp_err} compile errors \u00b7 {len(files)} file(s) changed</div></div></div>'
            f'<div class="foot"><span>{n_clean} clean instances</span><span class="w">{sev["warning"]} warnings</span>'
            f'<span class="e">{sev["error"]} errors</span></div></div>')
    size = card("Design size by block", f"instances under each block of the scope ({n} total)", _vbars(size_rows))

    if review is None or review.get("error"):
        rank_body = '<div class="empty">The change report is not included.</div>'
    elif not files:
        rank_body = '<div class="empty ok">No changed files.</div>'
    else:
        tot = sum((f.get("added") or 0) + (f.get("removed") or 0) for f in files) or 1
        rank_body = ""
        for i, f in enumerate(files[:5]):
            a, r = f.get("added") or 0, f.get("removed") or 0
            pc = round(100 * (a + r) / tot)
            rank_body += (f'<div class="rank"><div class="rk" style="background:{PAL[min(i, len(PAL) - 1)]}">{i + 1}</div>'
                          f'<div class="rkb"><div class="rkt"><span class="nm">{_esc(f.get("path", ""))}</span>'
                          f'<span>+{a} \u2212{r} \u00b7 {pc}%</span></div>'
                          f'<div class="hb-k"><div style="width:{max(2, pc)}%;background:{_BAR}"></div></div></div></div>')
    chk = sorted(by_chk.items(), key=lambda kv: (-sum(kv[1]), kv[0]))[:8]
    chk_rows = [(k, sum(c), _SEV_COL["error" if c[0] else "warning" if c[1] else "note"],
                 f"{c[0]} err \u00b7 {c[1]} warn \u00b7 {c[2]} note") for k, c in chk]
    cards = [
        card("Findings by severity", f"{len(fs)} total",
             _donut([("Error", sev["error"], _SEV_COL["error"]), ("Warning", sev["warning"], _SEV_COL["warning"]),
                     ("Note", sev["note"], _SEV_COL["note"])], str(len(fs)), "findings")),
        card("Change rank", f"{len(files)} changed file(s), by lines", rank_body),
        card("Boundary I/O profile", f"{n_io} port(s) by kind", _vbars(io_rows)),
        card("Findings by check", "top checks, coloured by worst severity", _hbars(chk_rows)),
    ]
    return f'<div class="hero">{navy}{size}</div><div class="grid3">{"".join(cards)}</div>'