'use strict';
// Skill dashboard frontend (phase 1, read-only). No framework, no CDN.
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const S = { year: null, as: localStorage.getItem('sd_as') || '', authMode: 'password', exp: new Set(), skExp: new Set(), showGoal: true, showProg: true, heatMode: 'level', heatSpot: null, editGoals: false, adminEditField: 'goal', adminApproveOnSave: false, goalDraft: new Map(), formAdminAll: false, sort: { k: 'avg', dir: 1 }, flt: { section: 'All', department: 'All', manager: 'All', status: 'All', goal: 'All', lte: '', expMin: '', q: '' } };
let M = null;
const qAs = new URLSearchParams(location.search).get('as'); if (qAs) S.as = qAs;
const LC = { 1: '#fecdd3', 2: '#fed7aa', 3: '#fef08a', 4: '#bbf7d0', 5: '#34d399' };
const STAT = { Draft: 'Not started', GoalsReview: 'Goals in review', GoalsSet: 'Goals confirmed', SelfEvaluated: 'Self-eval.', Reviewed: 'Reviewed', Approved: 'Approved' };
const SCOL = { Draft: '#94a3b8', GoalsReview: '#f59e0b', GoalsSet: '#14b8a6', SelfEvaluated: '#38bdf8', Reviewed: '#7c3aed', Approved: '#059669' };
const ORDER = ['Draft', 'SelfEvaluated', 'Reviewed', 'Approved'];
const DORDER = ['Draft', 'GoalsReview', 'GoalsSet', 'SelfEvaluated', 'Reviewed', 'Approved'];   // display states: Draft = Not started, GoalsReview = goals in review, GoalsSet = goals confirmed
const QF = { selfDone: e => e.status !== 'Draft', reviewDone: e => ORDER.indexOf(e.status) >= 2, approved: e => e.status === 'Approved', overdue: e => !!e.overdue, dueSoon: e => !!e.dueSoon };
const QL = { selfDone: 'Self-evaluation submitted', reviewDone: 'Review done', approved: 'Approved (final level set)', overdue: 'Overdue: past the deadline of their current stage', dueSoon: 'Due in the next 3 days' };
const DUEWHAT = { Draft: 'self-evaluation', SelfEvaluated: 'review', Reviewed: 'final approval' };
const dueNote = e => ((e.overdue || e.dueSoon) && e.due ? '<div class="duen ' + (e.overdue ? 'od' : 'ds') + '">' + (e.overdue ? 'overdue since ' : 'due ') + esc(e.due) + ' (' + (e.dstatus === 'GoalsReview' ? 'goal confirmation' : e.goalStage ? 'personal goals' : (DUEWHAT[e.status] || '')) + ')</div>' : '');

const fmt = v => (v == null ? '-' : (Math.round(v * 10) / 10).toFixed(1));
const lvCls = v => (v == null ? 'nv' : 'l' + Math.min(5, Math.max(1, Math.round(v))));
const cell = v => (v == null ? '<td class="nv">-</td>' : '<td class="c"><span class="htile ' + lvCls(v) + '">' + v + '</span></td>');
const acell = v => (v == null ? '<td class="nv">-</td>' : '<td class="c"><span class="htile ' + lvCls(v) + '">' + fmt(v) + '</span></td>');
const STATTIP = { Draft: 'Waiting for the engineer: personal goals and L&D plan', GoalsReview: 'Personal goals submitted: waiting for the reviewer to confirm', GoalsSet: 'Personal goals confirmed: waiting for the self-evaluation of the engineer', SelfEvaluated: 'Waiting for the reviewer', Reviewed: 'Waiting for the approver: final approval', Approved: 'Approved: the final levels are official' };
const pill = (s, e) => '<span class="badge st-' + esc(s) + '" style="background:' + SCOL[s] + '" title="' + esc(s === 'Draft' && e && e.goalStage ? 'Waiting for the engineer: personal goals' : STATTIP[s] || '') + '">' + STAT[s] + '</span>';
const AV_COLS = ['#2563eb', '#0891b2', '#7c3aed', '#059669', '#d97706', '#e11d48'];
const engAv = nm => {
  const s = String(nm || '?').trim();
  const ini = s.split(/\s+/).map(p => p[0]).slice(0, 2).join('').toUpperCase();
  let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return '<span class="eng-av" style="background:' + AV_COLS[Math.abs(h) % AV_COLS.length] + '">' + esc(ini) + '</span>';
};
const secAv = (label, kind) => {
  const s = String(label || '?').trim();
  if (kind === 'tot') return '<span class="eng-av sec-av" style="background:linear-gradient(135deg,#2563eb,#7c3aed)">ALL</span>';
  if (kind === 'dept') {
    const dm = s.match(/\d{1,2}$/);
    const ini = dm ? (s.charAt(0) + dm[0].slice(-1)).toUpperCase() : s.slice(0, 2).toUpperCase();
    return '<span class="eng-av sec-av" style="background:linear-gradient(135deg,#00b4c6,#2563eb)">' + esc(ini) + '</span>';
  }
  const m2 = s.match(/(\d{2})$/);
  const m1 = s.match(/(\d)$/);
  const ini = m2 ? m2[1] : m1 ? (s.charAt(0) + m1[1]).toUpperCase() : s.replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || '?';
  let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return '<span class="eng-av sec-av" style="background:' + AV_COLS[Math.abs(h) % AV_COLS.length] + '">' + esc(ini) + '</span>';
};
const expBadge = (val, tip) => {
  if (val == null || val === '') return '-';
  const n = Number(val);
  const cls = n < 3 ? 'exp-jr' : n < 7 ? 'exp-mid' : n < 12 ? 'exp-sr' : 'exp-vet';
  return '<span class="exp-pill ' + cls + '"' + (tip ? ' data-tip="' + esc(tip) + '"' : '') + '>' + esc(val) + '</span>';
};
const delta = v => (v == null ? '-' : '<span class="' + (v > 0 ? 'up' : v < 0 ? 'down' : '') + '">' + (v > 0 ? '+' : '') + fmt(v) + '</span>');
const pctCls = p => (p >= 60 ? 'hi' : p >= 35 ? 'mid' : 'lo');

async function api(p) {
  const u = new URL(p, location.origin);
  if (S.year) u.searchParams.set('year', S.year);
  if (S.authMode === 'email' && S.as) u.searchParams.set('as', S.as);
  const r = await fetch(u);
  if (!r.ok) {
    let m = r.status; try { m = (await r.json()).error || m; } catch (e) { }
    if (r.status === 401 && M && M.me && M.me.role !== 'Guest' && S.authMode === 'password') { M = null; showLogin(typeof m === 'string' ? m : 'Your session expired. Please sign in again.'); }
    const er = new Error(m); er.status = r.status; throw er;
  }
  return r.json();
}

// ---------- tooltip ----------
let tipEl = null, tipTxt = '';
document.addEventListener('mousemove', e => {
  const t = $('#tip'), el = e.target.closest && e.target.closest('[data-tip],[data-go]');
  if (!el) { if (tipEl) { t.style.display = 'none'; tipEl = null; tipTxt = ''; } return; }
  const raw = el.getAttribute('data-tip') || 'Click to open';
  if (el !== tipEl || raw !== tipTxt) {
    const parts = raw.split('|');
    t.innerHTML = '<b>' + esc(parts[0]) + '</b>' + parts.slice(1).map(esc).join('<br>');
    tipEl = el; tipTxt = raw;
  }
  t.style.display = 'block';
  t.style.left = Math.min(e.clientX + 14, innerWidth - 300) + 'px';
  t.style.top = (e.clientY + 14) + 'px';
});

// ---------- theme helpers ----------
const VALID_THEMES = ['canva', 'navy', 'dark', 'classic'];
function curTheme() {
  const t = document.documentElement.dataset.theme || 'canva';
  return VALID_THEMES.includes(t) ? t : 'canva';
}
function themeChartColors() {
  const t = curTheme();
  if (t === 'navy') return {
    target: '#06b6d4', finalStart: '#2563eb', finalEnd: '#16256b',
    stack: ['#67e8f9', '#06b6d4', '#3b82f6', '#1d4ed8', '#16256b'],
    skillCols: ['#06b6d4', '#0284c7', '#2563eb', '#1d4ed8', '#16256b', '#0891b2'],
    statusCols: { Draft: '#94a3b8', GoalsReview: '#f59e0b', GoalsSet: '#06b6d4', SelfEvaluated: '#3b82f6', Reviewed: '#1d4ed8', Approved: '#059669' },
    grid: '#e3eaf4', axis: '#5c6d8e', text: '#0f1c4d',
    radarFillA: '#06b6d4', radarFillB: '#16256b', radarStroke: '#1d4ed8', radarTarget: '#d97706',
    sparkLine: '#67e8f9', sparkAreaTop: 'rgba(103,232,249,.34)', sparkAreaBot: 'rgba(103,232,249,.02)', modern: true,
  };
  if (t === 'dark') return {
    target: '#2dd4bf', finalStart: '#38bdf8', finalEnd: '#818cf8',
    stack: ['#5eead4', '#2dd4bf', '#38bdf8', '#60a5fa', '#a78bfa'],
    skillCols: ['#2dd4bf', '#38bdf8', '#60a5fa', '#818cf8', '#a78bfa', '#5eead4'],
    statusCols: { Draft: '#475569', GoalsReview: '#a78bfa', GoalsSet: '#5eead4', SelfEvaluated: '#38bdf8', Reviewed: '#60a5fa', Approved: '#2dd4bf' },
    grid: '#253452', axis: '#93a4c0', text: '#e6edf7',
    radarFillA: '#2dd4bf', radarFillB: '#a78bfa', radarStroke: '#38bdf8', radarTarget: '#fb923c',
    sparkLine: '#5eead4', sparkAreaTop: 'rgba(94,234,212,.32)', sparkAreaBot: 'rgba(94,234,212,.02)', modern: true,
  };
  if (t === 'classic') return {
    target: '#7cc4f5', finalStart: '#16256b', finalEnd: '#16256b',
    stack: ['#f4a6a0', '#fbd4d0', '#fff0c2', '#c4ebd0', '#8ccb9f'],
    skillCols: null,
    statusCols: null,
    grid: '#dbe3f1', axis: '#7b88a6', text: '#16256b',
    radarFillA: '#3d7bea', radarFillB: '#26b5cf', radarStroke: '#16256b', radarTarget: '#d97706',
    sparkLine: '#7dd3fc', sparkAreaTop: null, sparkAreaBot: null, modern: false,
  };
  return {
    target: '#22b8cf', finalStart: '#2563eb', finalEnd: '#7c3aed',
    stack: ['#64e8de', '#22b8cf', '#0ea5e9', '#1d4ed8', '#7c3aed'],
    skillCols: ['#00b4c6', '#0ea5e9', '#2563eb', '#6366f1', '#7c3aed', '#22b8cf'],
    statusCols: { Draft: '#cbd5e1', GoalsReview: '#ff6b1a', GoalsSet: '#64e8de', SelfEvaluated: '#2563eb', Reviewed: '#7c3aed', Approved: '#00b4c6' },
    grid: '#e6eff6', axis: '#64748b', text: '#0f172a',
    radarFillA: '#00c4cc', radarFillB: '#7c3aed', radarStroke: '#2563eb', radarTarget: '#ff6b1a',
    sparkLine: '#00c4cc', sparkAreaTop: 'rgba(0,196,204,.35)', sparkAreaBot: 'rgba(124,58,237,.02)', modern: true,
  };
}

// ---------- charts ----------
function donut(parts, center, sub) {
  const tc = themeChartColors();
  const nonZero = parts.filter(p => p.v > 0);
  const tot = parts.reduce((a, p) => a + p.v, 0) || 1;
  const R = 48, C = 2 * Math.PI * R, gap = nonZero.length > 1 ? 2.2 : 0;
  let off = 0;
  const track = '<circle cx="70" cy="70" r="' + R + '" fill="none" stroke="' + tc.grid + '" stroke-width="20"/>';
  const arcs = nonZero.map(p => {
    const len = C * p.v / tot;
    const drawLen = Math.max(0.5, len - gap);
    const pct = Math.round(100 * p.v / tot);
    const s = '<circle class="sl" cx="70" cy="70" r="' + R + '" fill="none" stroke="' + p.c + '" stroke-width="20" stroke-dasharray="' + drawLen + ' ' + (C - drawLen) + '" stroke-dashoffset="' + (-off) + '" transform="rotate(-90 70 70)" data-tip="' + esc(p.l + '|' + p.v + ' engineers (' + pct + '%)') + '"/>';
    off += len; return s;
  }).join('');
  return '<svg width="148" height="148" viewBox="0 0 140 140">' + track + arcs + '<text class="dn" x="70" y="68" text-anchor="middle">' + esc(center) + '</text><text class="dn2" x="70" y="85" text-anchor="middle">' + esc(sub) + '</text></svg>';
}
function barChart(pts, target, scopeLabel) {
  const tc = themeChartColors();
  const W = 760, H = 210, pl = 30, pr = 8, pt = 22, pb = 26, n = Math.max(1, pts.length);
  const y = v => pt + (5 - v) * (H - pt - pb) / 5, band = (W - pl - pr) / n, bw = Math.min(30, band * 0.4), gap = 4;
  const bar = (x, v, fill, tip) => {
    const t = y(v), b = y(0), rr = Math.max(0, Math.min(tc.modern ? 7 : 5, (b - t) / 2));
    return '<path class="yb" d="M' + x + ',' + b + ' V' + (t + rr) + ' Q' + x + ',' + t + ' ' + (x + rr) + ',' + t + ' H' + (x + bw - rr) + ' Q' + (x + bw) + ',' + t + ' ' + (x + bw) + ',' + (t + rr) + ' V' + b + ' Z" fill="' + fill + '" data-tip="' + esc(tip) + '"/>';
  };
  const defs = tc.modern
    ? '<defs><linearGradient id="bcFinalGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + tc.finalStart + '"/><stop offset="100%" stop-color="' + tc.finalEnd + '"/></linearGradient></defs>'
    : '';
  const finalFill = tc.modern ? 'url(#bcFinalGrad)' : tc.finalEnd;
  let s = '<svg class="bchart" viewBox="0 0 ' + W + ' ' + H + '" width="100%">' + defs;
  for (let l = 0; l <= 5; l++) s += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + y(l) + '" y2="' + y(l) + '" stroke="' + tc.grid + '"/><text x="' + (pl - 6) + '" y="' + (y(l) + 4) + '" text-anchor="end" font-size="10" fill="' + tc.axis + '">' + l + '</text>';
  pts.forEach((p, i) => {
    const t = p.target != null ? p.target : target, x0 = pl + band * i + (band - 2 * bw - gap) / 2, last = i === pts.length - 1;
    s += bar(x0, t, tc.target, p.year + '|Target ' + t + '|' + (scopeLabel || 'Department') + ' target (set in Admin > Targets)') +
      '<text x="' + (x0 + bw / 2) + '" y="' + (y(t) - 4) + '" text-anchor="middle" font-size="10" fill="' + tc.axis + '">' + t + '</text>';
    if (p.avg != null) s += bar(x0 + bw + gap, p.avg, finalFill, p.year + '|Final ' + fmt(p.avg) + ' (target ' + t + ')|' + p.n + ' approved engineers') +
      '<text x="' + (x0 + bw + gap + bw / 2) + '" y="' + (y(p.avg) - 4) + '" text-anchor="middle" font-size="10" font-weight="700" fill="' + tc.text + '">' + fmt(p.avg) + '</text>';
    else s += '<text x="' + (x0 + bw + gap + bw / 2) + '" y="' + (y(0) - 4) + '" text-anchor="middle" font-size="10" fill="' + tc.axis + '" data-tip="' + esc(p.year + '|No approved final levels yet') + '">-</text>';
    s += '<text x="' + (pl + band * i + band / 2) + '" y="' + (H - 7) + '" text-anchor="middle" font-size="10" fill="' + tc.axis + '" font-weight="' + (last ? 700 : 500) + '">' + p.year + '</text>';
  });
  const legFinalBg = tc.modern ? ('linear-gradient(135deg,' + tc.finalStart + ',' + tc.finalEnd + ')') : tc.finalEnd;
  return s + '</svg><div class="legend"><span><i style="background:' + tc.target + '"></i>Target</span><span><i style="background:' + legFinalBg + '"></i>Final (average of approved engineers)</span></div>';
}
function stackedLevelBarChart(pts) {
  const tc = themeChartColors();
  const lvNames = ['L1 Novice', 'L2 Basic', 'L3 Ready', 'L4 Lead', 'L5 Expert'];
  const W = 760, H = 215, pl = 34, pr = 12, pt = 22, pb = 26, n = Math.max(1, pts.length);
  const totals = pts.map(p => (p.levels || []).reduce((a, b) => a + b, 0));
  const rawMax = Math.max(4, ...totals);
  const maxTot = Math.ceil(rawMax / 4) * 4;
  const band = (W - pl - pr) / n, bw = Math.min(54, band * 0.62);
  const baseY = H - pb, chH = baseY - pt;
  const roundedTop = (x, yTop, h, fill, tip) => {
    const rr = Math.max(0, Math.min(7, bw / 2, h / 2));
    return '<path class="yb" d="M' + x + ',' + (yTop + h) + ' V' + (yTop + rr) + ' Q' + x + ',' + yTop + ' ' + (x + rr) + ',' + yTop + ' H' + (x + bw - rr) + ' Q' + (x + bw) + ',' + yTop + ' ' + (x + bw) + ',' + (yTop + rr) + ' V' + (yTop + h) + ' Z" fill="' + fill + '" data-tip="' + esc(tip) + '"/>';
  };
  let s = '<svg class="bchart" viewBox="0 0 ' + W + ' ' + H + '" width="100%">';
  for (let i = 0; i <= 4; i++) {
    const v = Math.round((maxTot * i) / 4);
    const yy = baseY - (v / maxTot) * chH;
    s += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + yy + '" y2="' + yy + '" stroke="' + tc.grid + '"/>' +
      '<text x="' + (pl - 6) + '" y="' + (yy + 4) + '" text-anchor="end" font-size="10" fill="' + tc.axis + '">' + v + '</text>';
  }
  pts.forEach((p, idx) => {
    const lvs = Array.isArray(p.levels) ? p.levels : [0, 0, 0, 0, 0];
    const tot = totals[idx];
    const x = pl + band * idx + (band - bw) / 2;
    const last = idx === pts.length - 1;
    let topIdx = -1;
    for (let k = 4; k >= 0; k--) { if (lvs[k] > 0) { topIdx = k; break; } }
    if (tot === 0 || topIdx < 0) {
      s += '<text x="' + (x + bw / 2) + '" y="' + (baseY - 4) + '" text-anchor="middle" font-size="10" fill="' + tc.axis + '" data-tip="' + esc(p.year + '|No approved final levels yet') + '">-</text>';
    } else {
      let curY = baseY;
      for (let k = 0; k < 5; k++) {
        const val = lvs[k] || 0;
        if (!val) continue;
        const h = (val / maxTot) * chH;
        const yTop = curY - h;
        const pct = Math.round((100 * val) / tot);
        const tip = p.year + ' \u00b7 ' + lvNames[k] + '|' + val + ' engineers (' + pct + '%)|Total approved: ' + tot;
        if (k === topIdx) s += roundedTop(x, yTop, h, tc.stack[k], tip);
        else s += '<rect class="yb" x="' + x + '" y="' + yTop + '" width="' + bw + '" height="' + Math.max(0.5, h - 0.8) + '" fill="' + tc.stack[k] + '" data-tip="' + esc(tip) + '"/>';
        curY = yTop;
      }
      s += '<text x="' + (x + bw / 2) + '" y="' + (curY - 5) + '" text-anchor="middle" font-size="10" font-weight="700" fill="' + tc.text + '">' + tot + '</text>';
    }
    s += '<text x="' + (x + bw / 2) + '" y="' + (H - 7) + '" text-anchor="middle" font-size="10" fill="' + tc.axis + '" font-weight="' + (last ? 700 : 500) + '">' + p.year + '</text>';
  });
  return s + '</svg><div class="legend">' + lvNames.map((lb, k) => '<span><i style="background:' + tc.stack[k] + '"></i>' + lb + '</span>').join('') + '</div>';
}
function lineChart(pts, target) {
  const tc = themeChartColors();
  const W = 460, H = 190, pl = 34, pr = 16, pt = 16, pb = 28, n = pts.length;
  const x = i => pl + (n < 2 ? (W - pl - pr) / 2 : i * (W - pl - pr) / (n - 1));
  const y = v => pt + (5 - v) * (H - pt - pb) / 4;
  let g = '';
  for (let l = 1; l <= 5; l++) g += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + y(l) + '" y2="' + y(l) + '" stroke="' + tc.grid + '"/><text x="' + (pl - 8) + '" y="' + (y(l) + 4) + '" text-anchor="end" font-size="10" fill="' + tc.axis + '">' + l + '</text>';
  g += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + y(target) + '" y2="' + y(target) + '" stroke="' + tc.radarTarget + '" stroke-dasharray="5 4"/><text x="' + (W - pr) + '" y="' + (y(target) - 4) + '" text-anchor="end" font-size="10" fill="' + tc.radarTarget + '">target ' + target + '</text>';
  const ok = pts.map((p, i) => ({ p, i })).filter(o => o.p.avg != null);
  const path = ok.map((o, k) => (k ? 'L' : 'M') + x(o.i) + ' ' + y(o.p.avg)).join(' ');
  let area = '', defs = '';
  if (tc.modern && ok.length > 1) {
    const bY = y(1);
    defs = '<defs><linearGradient id="lcAreaGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + tc.radarFillA + '" stop-opacity="0.28"/><stop offset="100%" stop-color="' + tc.radarFillB + '" stop-opacity="0.02"/></linearGradient></defs>';
    area = '<path d="' + path + ' L' + x(ok[ok.length - 1].i) + ' ' + bY + ' L' + x(ok[0].i) + ' ' + bY + ' Z" fill="url(#lcAreaGrad)"/>';
  }
  let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" height="190">' + defs + g + area + '<path d="' + path + '" fill="none" stroke="' + tc.radarStroke + '" stroke-width="2.5"/>';
  pts.forEach((p, i) => {
    s += '<text x="' + x(i) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="11" fill="' + tc.axis + '">' + p.year + '</text>';
    if (p.avg != null) s += '<circle cx="' + x(i) + '" cy="' + y(p.avg) + '" r="5" fill="' + tc.radarStroke + '" stroke="#fff" stroke-width="1.5" data-tip="' + esc(p.year + '|Avg final ' + fmt(p.avg) + '|' + p.n + ' approved engineers') + '"/><text x="' + x(i) + '" y="' + (y(p.avg) - 10) + '" text-anchor="middle" font-size="11" font-weight="700" fill="' + tc.text + '">' + fmt(p.avg) + '</text>';
  });
  return s + '</svg>';
}
function skillRadarChart(skills, shortScope, showSubs, focusSkill) {
  const list = Array.isArray(skills) ? skills : [];
  const tc = themeChartColors();
  const clip = (s, n) => { s = String(s || '').trim(); return s.length > n ? s.slice(0, n - 1) + '\u2026' : s; };
  const withSubs = list.filter(sk => sk.subs && sk.subs.length > 0);
  const validFocus = focusSkill && focusSkill !== 'All' && list.some(sk => sk.code === focusSkill) ? focusSkill : 'All';
  let fltHtml = '';
  let axes = [];
  if (!showSubs) {
    axes = list.map(sk => ({ label: sk.code, full: sk.name, avg: sk.avg, target: sk.target || 0, sub: false }));
  } else {
    if (withSubs.length >= 2) {
      fltHtml = '<div class="skradar-flt">' +
        '<button type="button" class="' + (validFocus === 'All' ? 'on' : '') + '" data-hrsk="All">All sub-skills</button>' +
        withSubs.map(sk => '<button type="button" class="' + (validFocus === sk.code ? 'on' : '') + '" data-hrsk="' + esc(sk.code) + '">' + esc(sk.code) + ' (' + sk.subs.length + ')</button>').join('') +
        '</div>';
    }
    const src = validFocus === 'All' ? list : list.filter(sk => sk.code === validFocus);
    const totalCount = src.reduce((acc, sk) => acc + ((sk.subs && sk.subs.length) ? sk.subs.length : 1), 0);
    for (const sk of src) {
      if (sk.subs && sk.subs.length) {
        for (const b of sk.subs) {
          const lbl = validFocus !== 'All' ? clip(b.name, 16) : (totalCount <= 12 ? (sk.code + ':' + clip(b.name, 8)) : clip(b.name, 9));
          axes.push({ label: lbl, full: sk.name + ' \u203a ' + b.name, avg: b.avg, target: sk.target || 0, sub: true });
        }
      } else {
        axes.push({ label: sk.code, full: sk.name, avg: sk.avg, target: sk.target || 0, sub: false });
      }
    }
  }
  if (axes.length < 3) {
    return fltHtml + '<p class="none" style="padding:20px 6px;text-align:center">Radar chart needs at least 3 axes; pick <b>All sub-skills</b> or switch to <b>Bars</b>.</p>';
  }
  const cx = 190, cy = 140, R = axes.length > 10 ? 84 : 92, n = axes.length;
  const pt = (idx, val) => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI / n);
    const rr = Math.max(0, Math.min(5, val || 0)) / 5 * R;
    return [cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr];
  };
  const poly = vals => vals.map((v, i) => pt(i, v).map(c => c.toFixed(1)).join(',')).join(' ');
  const webs = [1, 2, 3, 4, 5].map(lv => '<polygon points="' + poly(axes.map(() => lv)) + '" fill="none" stroke="' + tc.grid + '" stroke-width="' + (lv === 5 ? 1.4 : 1) + '"/>').join('');
  const lblFs = n > 12 ? 8.5 : n > 8 ? 9.5 : 11;
  const lblRad = n > 10 ? 6.15 : 6.0;
  const spokes = axes.map((ax, i) => {
    const [x2, y2] = pt(i, 5);
    const [lx, ly] = pt(i, lblRad);
    const anchor = Math.abs(lx - cx) < 12 ? 'middle' : (lx > cx ? 'start' : 'end');
    const tip = ax.full + '|Actual: ' + fmt(ax.avg) + ' / 5|Target: ' + ax.target;
    return '<line x1="' + cx + '" y1="' + cy + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '" stroke="' + tc.grid + '"/>' +
      '<text x="' + lx.toFixed(1) + '" y="' + (ly + 3.5).toFixed(1) + '" text-anchor="' + anchor + '" font-size="' + lblFs + '" font-weight="700" fill="' + tc.text + '" data-tip="' + esc(tip) + '">' + esc(ax.label) + '</text>';
  }).join('');
  const tgtPoly = '<polygon points="' + poly(axes.map(ax => ax.target || 0)) + '" fill="none" stroke="' + tc.radarTarget + '" stroke-width="2" stroke-dasharray="5 4"/>';
  const actPoly = '<polygon points="' + poly(axes.map(ax => ax.avg || 0)) + '" fill="url(#skRadarFill)" stroke="' + tc.radarStroke + '" stroke-width="2.4"/>';
  const dots = axes.map((ax, i) => {
    const [x, y] = pt(i, ax.avg || 0);
    const diff = ax.avg == null ? null : Math.round((ax.avg - (ax.target || 0)) * 10) / 10;
    const gapTxt = diff == null ? 'No approved ratings yet' : ('Gap: ' + (diff >= 0 ? '+' : '') + fmt(diff));
    const tip = ax.full + '|Actual: ' + fmt(ax.avg) + ' / 5|Target: ' + ax.target + '|' + gapTxt + '|Click to open By skill';
    return '<circle class="sl" cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (n > 12 ? 3.8 : 4.8) + '" fill="' + tc.radarStroke + '" stroke="#fff" stroke-width="1.5" style="cursor:pointer" data-go="#sections/skill" data-tip="' + esc(tip) + '"/>';
  }).join('');
  return fltHtml + '<div class="skradar">' +
    '<svg viewBox="0 0 380 280" width="100%">' +
    '<defs><linearGradient id="skRadarFill" x1="0" y1="0" x2="1" y2="1">' +
    '<stop offset="0%" stop-color="' + tc.radarFillA + '" stop-opacity="0.38"/>' +
    '<stop offset="100%" stop-color="' + tc.radarFillB + '" stop-opacity="0.28"/>' +
    '</linearGradient></defs>' +
    webs + spokes + tgtPoly + actPoly + dots +
    '</svg>' +
    '<div class="legend" style="justify-content:center;margin-top:4px">' +
    '<span><i style="background:' + tc.radarStroke + '"></i>Actual (' + esc(shortScope || 'Scope') + (showSubs ? ' \u00b7 ' + n + ' sub-skills' : '') + ')</span>' +
    '<span><i style="background:' + tc.radarTarget + '"></i>Target</span>' +
    '</div></div>';
}
function sectionRadarChart(secs, skills, focusKey, showSubs, focusSkill) {
  const skList = Array.isArray(skills) ? skills : [];
  if (skList.length < 3) {
    return '<p class="none" style="padding:20px 6px;text-align:center">Radar view needs at least 3 skills.</p>';
  }
  const tc = themeChartColors();
  const clip = (s, n) => { s = String(s || '').trim(); return s.length > n ? s.slice(0, n - 1) + '\u2026' : s; };
  const palette = tc.skillCols || ['#2563eb', '#0891b2', '#7c3aed', '#059669', '#d97706', '#e11d48'];
  const allRows = Array.isArray(secs) ? secs : [];
  const secOnly = allRows.filter(s => !s.dept);
  const items = secOnly.length > 0 ? secOnly : allRows;
  if (!items.length) return '<p class="none" style="padding:20px 6px;text-align:center">No sections to display.</p>';
  const labelOf = s => s.allDepts ? 'All depts' : s.dept ? s.dname : (s.name || s.section);
  const titleOf = s => s.allDepts ? 'All departments' : s.dept ? 'Department ' + s.dname : 'Section ' + (s.name || s.section);
  const destOf = s => s.dept || M.me.role === 'Guest' ? '#sections/section' : '#heatmap/' + esc(s.section);
  const tgtOfAx = (s, ax) => (s.skillTargets && s.skillTargets[ax.code] != null ? s.skillTargets[ax.code] : (ax.target != null ? ax.target : s.target)) || 0;
  const valOfAx = (s, ax) => ax.isSub ? (s.subSkills || {})[ax.id] : (s.skills || {})[ax.code];

  let validFocus;
  if (items.length === 1) validFocus = items[0].key;
  else if (focusKey === 'All') validFocus = 'All';
  else if (focusKey && items.some(s => s.key === focusKey)) validFocus = focusKey;
  else validFocus = items.length <= 4 ? 'All' : items[0].key;

  const fltHtml = items.length > 1
    ? '<div class="skradar-flt">' +
      '<button type="button" class="' + (validFocus === 'All' ? 'on' : '') + '" data-hsecr="All">Compare all</button>' +
      items.map(s => '<button type="button" class="' + (validFocus === s.key ? 'on' : '') + '" data-hsecr="' + esc(s.key) + '">' + esc(labelOf(s)) + '</button>').join('') +
      '</div>'
    : '';

  let subFltHtml = '';
  let axes = [];
  if (!showSubs) {
    axes = skList.map(sk => ({ code: sk.code, label: sk.code, full: sk.name, target: sk.target || 0, isSub: false }));
  } else {
    const withSubs = skList.filter(sk => sk.subs && sk.subs.length > 0);
    const validSk = focusSkill && focusSkill !== 'All' && skList.some(sk => sk.code === focusSkill) ? focusSkill : 'All';
    if (withSubs.length >= 2) {
      subFltHtml = '<div class="skradar-flt">' +
        '<button type="button" class="' + (validSk === 'All' ? 'on' : '') + '" data-hsecrsk="All">All sub-skills</button>' +
        withSubs.map(sk => '<button type="button" class="' + (validSk === sk.code ? 'on' : '') + '" data-hsecrsk="' + esc(sk.code) + '">' + esc(sk.code) + ' (' + sk.subs.length + ')</button>').join('') +
        '</div>';
    }
    const src = validSk === 'All' ? skList : skList.filter(sk => sk.code === validSk);
    const totalCount = src.reduce((acc, sk) => acc + ((sk.subs && sk.subs.length) ? sk.subs.length : 1), 0);
    for (const sk of src) {
      if (sk.subs && sk.subs.length) {
        for (const b of sk.subs) {
          const lbl = validSk !== 'All' ? clip(b.name, 16) : (totalCount <= 12 ? (sk.code + ':' + clip(b.name, 8)) : clip(b.name, 9));
          axes.push({ id: b.id, code: sk.code, label: lbl, full: sk.name + ' \u203a ' + b.name, target: sk.target || 0, isSub: true });
        }
      } else {
        axes.push({ code: sk.code, label: sk.code, full: sk.name, target: sk.target || 0, isSub: false });
      }
    }
  }
  if (axes.length < 3) {
    return fltHtml + subFltHtml + '<p class="none" style="padding:20px 6px;text-align:center">Radar view needs at least 3 axes; pick <b>All sub-skills</b> or switch to <b>By skill</b>.</p>';
  }

  const cx = 190, cy = 132, R = axes.length > 10 ? 80 : 86, n = axes.length;
  const pt = (idx, val) => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI / n);
    const rr = Math.max(0, Math.min(5, val || 0)) / 5 * R;
    return [cx + Math.cos(ang) * rr, cy + Math.sin(ang) * rr];
  };
  const poly = vals => vals.map((v, i) => pt(i, v).map(c => c.toFixed(1)).join(',')).join(' ');
  const webs = [1, 2, 3, 4, 5].map(lv => '<polygon points="' + poly(axes.map(() => lv)) + '" fill="none" stroke="' + tc.grid + '" stroke-width="' + (lv === 5 ? 1.4 : 1) + '"/>').join('');
  const lblFs = n > 12 ? 8.5 : n > 8 ? 9.5 : 11;
  const lblRad = n > 10 ? 6.15 : 6.0;
  const spokes = axes.map((ax, i) => {
    const [x2, y2] = pt(i, 5);
    const [lx, ly] = pt(i, lblRad);
    const anchor = Math.abs(lx - cx) < 12 ? 'middle' : (lx > cx ? 'start' : 'end');
    const tip = ax.full + '|Target: ' + (ax.target || 0) + ' / 5';
    return '<line x1="' + cx + '" y1="' + cy + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '" stroke="' + tc.grid + '"/>' +
      '<text x="' + lx.toFixed(1) + '" y="' + (ly + 3.5).toFixed(1) + '" text-anchor="' + anchor + '" font-size="' + lblFs + '" font-weight="700" fill="' + tc.text + '" data-tip="' + esc(tip) + '">' + esc(ax.label) + '</text>';
  }).join('');

  let defs = '', shapes = '', leg = '';
  if (validFocus === 'All') {
    shapes = items.map((s, si) => {
      const col = palette[si % palette.length];
      const vals = axes.map(ax => valOfAx(s, ax) || 0);
      const pg = '<polygon points="' + poly(vals) + '" fill="' + col + '" fill-opacity="0.08" stroke="' + col + '" stroke-width="2"/>';
      const dots = axes.map((ax, i) => {
        const v = valOfAx(s, ax);
        const t = tgtOfAx(s, ax);
        const [x, y] = pt(i, v || 0);
        const tip = titleOf(s) + ' \u00b7 ' + ax.full + '|Avg: ' + fmt(v) + ' / 5|Target: ' + t + (M.me.role === 'Guest' ? '' : '|Click to open');
        return '<circle class="sl" cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (n > 12 ? 3.0 : 3.6) + '" fill="' + col + '" stroke="#fff" stroke-width="1.2" style="cursor:pointer" data-go="' + destOf(s) + '" data-tip="' + esc(tip) + '"/>';
      }).join('');
      return pg + dots;
    }).join('');
    leg = '<div class="legend" style="justify-content:center;margin-top:4px">' +
      items.map((s, si) => '<span><i style="background:' + palette[si % palette.length] + '"></i>' + esc(labelOf(s)) + ' (' + s.total + ')</span>').join('') +
      '</div>';
  } else {
    const s = items.find(x => x.key === validFocus) || items[0];
    const tVals = axes.map(ax => tgtOfAx(s, ax));
    const aVals = axes.map(ax => valOfAx(s, ax) || 0);
    defs = '<defs><linearGradient id="secRadarFill" x1="0" y1="0" x2="1" y2="1">' +
      '<stop offset="0%" stop-color="' + tc.radarFillA + '" stop-opacity="0.34"/>' +
      '<stop offset="100%" stop-color="' + tc.radarFillB + '" stop-opacity="0.24"/>' +
      '</linearGradient></defs>';
    const tgtPoly = '<polygon points="' + poly(tVals) + '" fill="none" stroke="' + tc.radarTarget + '" stroke-width="2" stroke-dasharray="5 4"/>';
    const actPoly = '<polygon points="' + poly(aVals) + '" fill="url(#secRadarFill)" stroke="' + tc.radarStroke + '" stroke-width="2.2"/>';
    const dots = axes.map((ax, i) => {
      const v = valOfAx(s, ax);
      const t = tVals[i];
      const diff = v == null ? null : Math.round((v - t) * 10) / 10;
      const gapTxt = diff == null ? 'No approved ratings yet' : ('Gap: ' + (diff >= 0 ? '+' : '') + fmt(diff));
      const [x, y] = pt(i, v || 0);
      const tip = titleOf(s) + ' \u00b7 ' + ax.full + '|Avg: ' + fmt(v) + ' / 5|Target: ' + t + '|' + gapTxt + (M.me.role === 'Guest' ? '' : '|Click to open');
      return '<circle class="sl" cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (n > 12 ? 3.6 : 4.5) + '" fill="' + tc.radarStroke + '" stroke="#fff" stroke-width="1.5" style="cursor:pointer" data-go="' + destOf(s) + '" data-tip="' + esc(tip) + '"/>';
    }).join('');
    shapes = tgtPoly + actPoly + dots;
    leg = '<div class="legend" style="justify-content:center;margin-top:4px">' +
      '<span><i style="background:' + tc.radarStroke + '"></i>Actual (' + esc(labelOf(s)) + (showSubs ? ' \u00b7 ' + n + ' sub-skills' : '') + ')</span>' +
      '<span><i style="background:' + tc.radarTarget + '"></i>Target</span>' +
      '</div>';
  }
  return fltHtml + subFltHtml + '<div class="skradar"><svg viewBox="0 0 380 268" width="100%">' + defs + webs + spokes + shapes + '</svg>' + leg + '</div>';
}
const statusLegend = () => '<div class="legend">' + DORDER.map(s => '<span><i style="background:' + SCOL[s] + '"></i>' + STAT[s] + '</span>').join('') + '</div>';
function levelDefSummary(skillCode, subId, lv) {
  const n = Number(lv);
  if (!n || !M) return null;
  const sc = (M.scale || []).find(x => x.level === n) || null;
  const defs = M.levelDefs || [];
  let hit = null;
  if (skillCode && subId != null) hit = defs.find(d => d.skill === skillCode && d.subId != null && String(d.subId) === String(subId) && d.level === n);
  if (!hit && skillCode) hit = defs.find(d => d.skill === skillCode && d.subId == null && d.level === n);
  if (!hit) hit = defs.find(d => !d.skill && d.level === n);
  if (hit) {
    return { title: (hit.title || '').trim() || (sc ? sc.name : ''), body: hit.body || '', evidence: null, source: hit.skill ? (hit.sub ? hit.skill + ' \u203a ' + hit.sub : hit.skill) : 'All skills' };
  }
  if (sc) return { title: sc.name || '', body: sc.descriptor || '', evidence: sc.evidence || '', source: 'Default scale' };
  return null;
}
const levelDefs = skillCodes => {
  const defs = M.levelDefs || [];
  const scale = (M.scale || []).slice().sort((a, b) => a.level - b.level);
  if (!defs.length && !scale.length) return '';
  const LEVELS = [1, 2, 3, 4, 5];
  const groups = [];
  const customCodes = new Set(defs.filter(d => d.skill).map(d => d.skill));
  const defaultSkills = (skillCodes || []).filter(c => !customCodes.has(c));
  const allList = defs.filter(d => !d.skill);
  if (scale.length) {
    groups.push({
      key: '__scale__',
      tab: 'Default scale',
      title: 'Default scale' + (defaultSkills.length ? ' (' + defaultSkills.join(', ') + ')' : ' (all skills)'),
      isScale: true,
      scale,
      countLabel: defaultSkills.length ? (defaultSkills.length === 1 ? '1 skill' : defaultSkills.length + ' skills') : scale.length + ' levels',
    });
  }
  if (allList.length) groups.push({ key: '__all__', tab: 'All skills', title: 'All skills', skill: null, list: allList });
  (skillCodes || []).forEach(c => {
    const list = defs.filter(d => d.skill === c);
    if (!list.length) return;
    const k = (M.skills || []).find(x => x.code === c);
    const title = !k || !k.name || k.name.trim().toLowerCase() === c.trim().toLowerCase() ? c : c + ' — ' + k.name;
    groups.push({ key: c, tab: c, title, skill: k || null, list });
  });
  if (!groups.length) return '';
  const renderGroup = g => {
    if (g.isScale) {
      const byLv = Object.fromEntries(g.scale.map(x => [x.level, x]));
      const hasEv = g.scale.some(x => x.evidence && String(x.evidence).trim());
      const thead = '<thead><tr><th class="ldm-sub">Criteria</th>' +
        LEVELS.map(lv => {
          const sc = byLv[lv];
          return '<th class="ldm-lv ldm-l' + lv + '"><div class="ldm-lh"><span class="ldm-badge l' + lv + '">L' + lv + '</span>' + (sc && sc.name ? '<span class="ldm-ltitle">' + esc(sc.name) + '</span>' : '') + '</div></th>';
        }).join('') + '</tr></thead>';
      const descRow = '<tr><td class="ldm-sub"><span class="ldm-sname">Description</span></td>' +
        LEVELS.map(lv => { const sc = byLv[lv]; return sc && sc.descriptor ? '<td><div class="ldm-cb">' + esc(sc.descriptor) + '</div></td>' : '<td class="ldm-empty">&ndash;</td>'; }).join('') + '</tr>';
      const evRow = hasEv ? '<tr><td class="ldm-sub"><span class="ldm-sname">Expected evidence</span></td>' +
        LEVELS.map(lv => { const sc = byLv[lv]; return sc && sc.evidence ? '<td><div class="ldm-cb">' + esc(sc.evidence) + '</div></td>' : '<td class="ldm-empty">&ndash;</td>'; }).join('') + '</tr>' : '';
      return '<details class="ldef-sec" data-ldsec="' + esc(g.key) + '" open><summary class="ldef-sum"><span class="ldef-name">' + esc(g.title) + '</span><small class="ldef-cnt">' + esc(g.countLabel) + '</small></summary><div class="ldm-wrap"><table class="ldm">' + thead + '<tbody>' + descRow + evRow + '</tbody></table></div></details>';
    }
    const shared = {}, hTitle = {};
    LEVELS.forEach(lv => {
      const items = g.list.filter(d => d.level === lv);
      const titles = [...new Set(items.map(d => (d.title || '').trim()).filter(Boolean))];
      if (items.length && items.every(d => (d.title || '').trim() === titles[0]) && titles.length === 1) {
        shared[lv] = titles[0]; hTitle[lv] = titles[0];
      } else {
        shared[lv] = null;
        const sc = (M.scale || []).find(x => x.level === lv);
        hTitle[lv] = sc ? sc.name : '';
      }
    });
    const map = new Map();
    g.list.forEach(d => {
      const rk = d.subId != null ? 'id:' + d.subId : (d.sub ? 'nm:' + d.sub : 'gen');
      if (!map.has(rk)) map.set(rk, { key: rk, label: d.sub || '', share: null, byLv: { 1: [], 2: [], 3: [], 4: [], 5: [] } });
      const row = map.get(rk);
      if (row.byLv[d.level]) row.byLv[d.level].push(d);
    });
    const hasSub = [...map.keys()].some(rk => rk !== 'gen');
    const rows = [], used = new Set();
    if (map.has('gen')) {
      const r = map.get('gen'); r.label = hasSub ? 'General' : g.title;
      rows.push(r); used.add('gen');
    }
    ((g.skill && g.skill.subs) || []).forEach(b => {
      const rk = map.has('id:' + b.id) ? 'id:' + b.id : (map.has('nm:' + b.name) ? 'nm:' + b.name : null);
      if (rk && !used.has(rk)) {
        const r = map.get(rk); r.label = r.label || b.name; r.share = b.share;
        rows.push(r); used.add(rk);
      }
    });
    map.forEach((r, rk) => { if (!used.has(rk)) rows.push(r); });
    const countLabel = hasSub
      ? (rows.filter(r => r.key !== 'gen').length === 1 ? '1 sub-skill' : rows.filter(r => r.key !== 'gen').length + ' sub-skills')
      : (g.list.length === 1 ? '1 item' : g.list.length + ' items');
    const thead = '<thead><tr><th class="ldm-sub">' + (hasSub ? 'Sub-skill' : 'Scope') + '</th>' +
      LEVELS.map(lv => '<th class="ldm-lv ldm-l' + lv + '"><div class="ldm-lh"><span class="ldm-badge l' + lv + '">L' + lv + '</span>' + (hTitle[lv] ? '<span class="ldm-ltitle">' + esc(hTitle[lv]) + '</span>' : '') + '</div></th>').join('') +
      '</tr></thead>';
    const tbody = '<tbody>' + rows.map(r => '<tr><td class="ldm-sub"><span class="ldm-sname">' + esc(r.label) + '</span>' + (r.share != null ? '<small class="ldm-sh">' + esc(r.share) + '%</small>' : '') + '</td>' +
      LEVELS.map(lv => {
        const entries = r.byLv[lv] || [];
        if (!entries.length) return '<td class="ldm-empty">&ndash;</td>';
        return '<td>' + entries.map(d => {
          const t = (d.title || '').trim();
          const showT = t && t !== shared[lv];
          return '<div class="ldm-item">' + (showT ? '<div class="ldm-ct">' + esc(t) + '</div>' : '') + '<div class="ldm-cb">' + esc(d.body).replace(/\n/g, '<br>') + '</div></div>';
        }).join('') + '</td>';
      }).join('') + '</tr>').join('') + '</tbody>';
    return '<details class="ldef-sec" data-ldsec="' + esc(g.key) + '" open><summary class="ldef-sum"><span class="ldef-name">' + esc(g.title) + '</span><small class="ldef-cnt">' + esc(countLabel) + '</small></summary><div class="ldm-wrap"><table class="ldm">' + thead + tbody + '</table></div></details>';
  };
  const tabs = groups.length > 1
    ? '<span class="ldm-tabs"><button type="button" class="ldm-tab on" data-ldtab="all">All</button>' + groups.map(g => '<button type="button" class="ldm-tab" data-ldtab="' + esc(g.key) + '">' + esc(g.tab) + '</button>').join('') + '</span>'
    : '';
  return '<div class="card ldefs"><h3>Level definitions' + tabs + '</h3>' + groups.map(renderGroup).join('') + '</div>';
};
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-ldtab]'); if (!b) return;
  const card = b.closest('.ldefs'); if (!card) return;
  const key = b.dataset.ldtab;
  card.querySelectorAll('.ldm-tab').forEach(t => t.classList.toggle('on', t === b));
  card.querySelectorAll('.ldef-sec').forEach(sec => {
    const show = key === 'all' || sec.dataset.ldsec === key;
    sec.hidden = !show;
    if (show) sec.open = true;
  });
});
const levelLegend = () => '<div class="legend">' + [5, 4, 3, 2, 1].map(l => {
  const sc = (M.scale || []).find(x => x.level === l) || {};
  const tip = 'Level ' + l + (sc.name ? ' \u2014 ' + sc.name : '') + (sc.descriptor ? '|' + sc.descriptor : '') + (sc.evidence ? '|Evidence: ' + sc.evidence : '');
  return '<span style="cursor:help" data-tip="' + esc(tip) + '"><i style="background:' + LC[l] + '"></i>' + l + ' ' + esc(sc.name || '') + '</span>';
}).join('') + '</div>';

// ---------- export ----------
let engExportCtx = null;
const exportBar = () => '<span class="sp"></span><button class="btn" data-exp="copy">Copy</button><button class="btn" data-exp="csv">CSV</button><button class="btn" data-exp="xlsx">Excel</button><button class="btn" data-exp="print">PDF / Print</button>';
function cleanCellText(el) {
  const c = el.cloneNode(true);
  c.querySelectorAll('.fl, .cx, .gmk, .tg, .ptag, .eng-av, .htgt, .yd').forEach(x => x.remove());
  let s = (c.textContent || '').replace(/\s+/g, ' ').trim();
  if (el.tagName === 'TH') s = s.replace(/\s*[\u25B8\u25BE\u2191\u2193]+$/, '').trim();
  return s;
}
function tableRows() {
  const t = $('#view .tblw table'); if (!t) return [];
  return [...t.querySelectorAll('tr')].filter(tr => tr.style.display !== 'none' && !tr.classList.contains('fltrow')).map(tr => [...tr.children].map(cleanCellText));
}
function dlBlob(blob, filename) {
  const a = document.createElement('a');
  const u = URL.createObjectURL(blob);
  a.href = u; a.download = filename; a.click();
  setTimeout(() => URL.revokeObjectURL(u), 2000);
}
function toCsv(rows) {
  return rows.map(r => r.map(v => '"' + String(v == null ? '' : v).replace(/"/g, '""') + '"').join(',')).join('\r\n');
}
function vsGoalText(v, g) {
  if (v == null || g == null) return '';
  const diff = v - g;
  return diff < 0 ? 'Below (' + diff + ')' : diff > 0 ? 'Above (+' + diff + ')' : 'Met';
}
function buildEngineersExport(ctx) {
  const { d, pass, engGoalStats, sk, sm } = ctx;
  const list = d.sections.flatMap(s => s.engineers).filter(pass);
  const stName = gs => gs.src === 'final' ? 'Final' : gs.src === 'draft_final' ? 'Draft Final (unapproved)' : gs.src === 'reviewer' ? 'Reviewer (provisional)' : gs.src === 'self' ? 'Self (provisional)' : 'Not rated';
  const sumHdr = ['Code', 'Name', 'Email', 'Department', 'Section', 'Manager', 'Exp (yrs)', 'Status', 'Rating Stage', 'Avg', 'vs Goal'];
  sk.forEach(c => { sumHdr.push(c, c + ' Goal', c + ' vs Goal'); });
  const sumRows = [sumHdr];
  list.forEach(e => {
    const gs = engGoalStats(e);
    const lvs = gs.src === 'final' ? (e.levels || {}) : gs.src ? (e.provisional.levels || {}) : {};
    const avg = gs.src === 'final' ? e.avg : (gs.src && e.provisional ? e.provisional.avg : null);
    const gSum = !gs.withGoal ? '' : !gs.compared ? 'Goals set' : gs.below > 0 ? (gs.below + ' below') : (gs.met + gs.above) + '/' + gs.compared + ' met';
    const row = [e.code, e.name, e.email || '', e.department || '', e.section, e.manager || '', e.exp == null ? '' : e.exp, STAT[e.dstatus || e.status] || e.status, stName(gs), avg == null ? '' : avg, gSum];
    sk.forEach(c => {
      const v = lvs[c] != null ? lvs[c] : null;
      const g = e.goals && e.goals[c] != null ? e.goals[c] : null;
      row.push(v == null ? '' : v, g == null ? '' : g, vsGoalText(v, g));
    });
    sumRows.push(row);
  });
  const expSub = 'Cycle ' + S.year + '  |  Exported ' + new Date().toLocaleString() + '  |  ' + list.length + ' engineer(s)';
  const sheets = [{ name: 'Summary', title: 'Engineers — Skill Levels (' + S.year + ')', subtitle: expSub, rows: sumRows }];
  const hasSubs = sk.some(c => (sm[c] || []).length > 0);
  if (hasSubs) {
    const subRows = [['Code', 'Name', 'Department', 'Section', 'Status', 'Rating Stage', 'Skill', 'Sub-skill', 'Share %', 'Level', 'Personal Goal', 'vs Goal']];
    list.forEach(e => {
      const gs = engGoalStats(e);
      const slvs = gs.src === 'final' ? (e.subLevels || {}) : gs.src ? (e.provisional.subLevels || {}) : {};
      sk.forEach(c => {
        (sm[c] || []).forEach(b => {
          const v = slvs[b.id] != null ? slvs[b.id] : null;
          const g = e.subGoals && e.subGoals[b.id] != null ? e.subGoals[b.id] : null;
          subRows.push([e.code, e.name, e.department || '', e.section, STAT[e.dstatus || e.status] || e.status, stName(gs), c, b.name, b.share, v == null ? '' : v, g == null ? '' : g, vsGoalText(v, g)]);
        });
      });
    });
    sheets.push({ name: 'Sub-skills', title: 'Sub-skill Breakdown (' + S.year + ')', subtitle: expSub, rows: subRows });
  }
  const ldRows = [['Code', 'Name', 'Department', 'Section', 'Skill', 'Sub-skill', 'L&D Plan', 'L&D Actual']];
  list.forEach(e => {
    sk.forEach(c => {
      const ldx = e.ldBySkill && e.ldBySkill[c];
      if (ldx) ldRows.push([e.code, e.name, e.department || '', e.section, c, '', ldx.plan || '', ldx.actual || '']);
      (sm[c] || []).forEach(b => {
        const sld = e.subLd && e.subLd[b.id];
        if (sld) ldRows.push([e.code, e.name, e.department || '', e.section, c, b.name, sld.plan || '', sld.actual || '']);
      });
    });
  });
  sheets.push({ name: 'L&D', title: 'L&D Plan & Actual (' + S.year + ')', subtitle: expSub, rows: ldRows });
  return sheets;
}
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-exp]');
  if (b) {
    const k = b.dataset.exp;
    if (k === 'print') return window.print();
    if (engExportCtx) {
      const sheets = buildEngineersExport(engExportCtx);
      if (k === 'xlsx') { dlBlob(XL.blobSheets(sheets), 'skills_engineers_' + S.year + '.xlsx'); return; }
      const rows = sheets[0].rows;
      if (k === 'copy') { await navigator.clipboard.writeText(rows.map(r => r.join('\t')).join('\n')); b.textContent = 'Copied'; setTimeout(() => (b.textContent = 'Copy'), 1200); return; }
      dlBlob(new Blob(['\ufeff' + toCsv(rows)], { type: 'text/csv' }), 'skills_engineers_' + S.year + '.csv');
      return;
    }
    const rows = tableRows();
    if (k === 'xlsx') { dlBlob(XL.blob(rows, 'Skill ' + S.year), 'skill_' + S.year + '.xlsx'); return; }
    if (k === 'copy') { await navigator.clipboard.writeText(rows.map(r => r.join('\t')).join('\n')); b.textContent = 'Copied'; setTimeout(() => (b.textContent = 'Copy'), 1200); return; }
    dlBlob(new Blob(['\ufeff' + toCsv(rows)], { type: 'text/csv' }), 'skill_' + S.year + '.csv'); return;
  }
  const g = e.target.closest('[data-go]');
  if (g && !e.target.closest('[data-tog]')) {
    if (g.dataset.st) S.flt = { section: 'All', department: g.dataset.dept || 'All', manager: 'All', status: g.dataset.st, goal: 'All', lte: '', expMin: '', q: '' };
    else if (g.dataset.q) S.flt = { section: 'All', department: 'All', manager: 'All', status: 'All', goal: 'All', lte: '', expMin: '', q: g.dataset.q };
    else S.flt.q = '';
    const same = location.hash === g.dataset.go; location.hash = g.dataset.go; if (same) route();
  }
});

// ---------- pages ----------
// ---------- home page (layout of deck slide 5) ----------
const SKC = { RTL: '#2563eb', SYN: '#7c3aed', VER: '#0891b2', AI: '#f59e0b', SCR: '#64748b', COL: '#059669' };
const skc = (c, i) => SKC[c] || ['#e11d48', '#14b8a6', '#a855f7', '#84cc16'][i % 4];
S.homeView = new URLSearchParams(location.search).get('hview') || 'skill';
S.homeSkillChart = null;
S.homeTrendChart = null;
S.homeRadarSkill = 'All';
S.homeSecRadar = null;
S.homeSecSubs = false;
S.homeSecRadarSkill = 'All';
S.homeDept = 'All';
S.homePlanQ = 0;
S.homePlanView = 'skill';
const effSkillChart = () => S.homeSkillChart || 'radar';
const effTrendChart = () => S.homeTrendChart || 'stack';
S.secExp = new Set();
let homeCache = null;
const homeCacheValid = () => homeCache && homeCache.year === S.year && homeCache.dept === (S.homeDept || 'All');
const redrawHomeLocal = listScroll => {
  if (!homeCacheValid()) return pageHome();
  const st = [window.scrollX, window.scrollY, listScroll];
  renderHome(homeCache.data, homeCache.plan);
  const l2 = document.querySelector('.seclist'); if (l2 && st[2] != null) l2.scrollTop = st[2];
  window.scrollTo(st[0], st[1]);
};
document.addEventListener('click', e => { const b = e.target.closest('[data-hdept]'); if (b) { S.homeDept = b.dataset.hdept; homeCache = null; route(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hview]'); if (b) { S.homeView = b.dataset.hview; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hpq]'); if (b) { S.homePlanQ = Number(b.dataset.hpq) || 0; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hpview]'); if (b) { S.homePlanView = b.dataset.hpview; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hskchart]'); if (b) { S.homeSkillChart = b.dataset.hskchart; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-htrend]'); if (b) { S.homeTrendChart = b.dataset.htrend; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hrsk]'); if (b) { S.homeRadarSkill = b.dataset.hrsk; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hsecr]'); if (b) { S.homeSecRadar = b.dataset.hsecr; redrawHomeLocal(); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-hsecrsk]'); if (b) { S.homeSecRadarSkill = b.dataset.hsecrsk; redrawHomeLocal(); } });
document.addEventListener('click', e => {
  const b = e.target.closest('[data-hsecsub]');
  if (!b) return;
  S.homeSecSubs = !S.homeSecSubs;
  if (S.homeSecSubs && S.homeView === 'skill' && S.secExp.size === 0 && homeCacheValid()) {
    const hd = homeCache.data;
    const keys = (hd.departments || []).length > 1
      ? hd.departments.map(dp => 'dept:' + dp.department).concat(hd.sections.map(s => 'sec:' + s.department + '/' + s.name))
      : hd.sections.map(s => 'sec:' + s.department + '/' + s.name);
    if (keys.length <= 4) keys.forEach(k => S.secExp.add(k));
    else if (keys.length) S.secExp.add(keys[0]);
  }
  redrawHomeLocal();
});
document.addEventListener('click', e => {
  const b = e.target.closest('[data-secexp]');
  if (!b || e.target.closest('[data-go]')) return;
  const k = b.dataset.secexp, list = document.querySelector('.seclist');
  const lTop = list ? list.scrollTop : 0;
  if (S.secExp.has(k)) S.secExp.delete(k); else S.secExp.add(k);
  redrawHomeLocal(lTop);
});
document.addEventListener('click', e => {
  const b = e.target.closest('[data-secexp-all]');
  if (!b) return;
  const list = document.querySelector('.seclist');
  const lTop = list ? list.scrollTop : 0;
  const keys = b.dataset.keys ? b.dataset.keys.split('|').filter(Boolean) : [...document.querySelectorAll('.sexprow[data-secexp]')].map(el => el.dataset.secexp);
  const allOpen = keys.length > 0 && keys.every(k => S.secExp.has(k));
  if (allOpen) keys.forEach(k => S.secExp.delete(k)); else keys.forEach(k => S.secExp.add(k));
  redrawHomeLocal(lTop);
});

function heroTrend(h) {
  const tc = themeChartColors();
  const sp = h.spark || [], py = h.ptsYoY, pw = h.ptsWeek, pyr = h.prevYear;
  const fmtP = p => (p > 0 ? '&#9650; +' : p < 0 ? '&#9660; ' : '') + p;
  let s = '';
  if (sp.length > 1) {
    const hasP = sp.some(x => x.pp != null);
    const W = 340, H = 84, pl = 28, pr = 8, pt = 8, pb = 10;
    const mx = Math.max(10, ...sp.map(x => x.pct), ...(hasP ? sp.map(x => x.pp || 0) : [0]));
    const X = i => pl + i * (W - pl - pr) / (sp.length - 1);
    const Y = v => H - pb - (v / mx) * (H - pt - pb);
    const ptsStr = key => sp.map((x, i) => X(i).toFixed(1) + ',' + Y(x[key] || 0).toFixed(1)).join(' ');
    const grid = [0, 0.5, 1].map(f => {
      const gv = Math.round(mx * f), gy = Y(gv);
      return '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + gy.toFixed(1) + '" y2="' + gy.toFixed(1) + '" stroke="' + tc.grid + '" stroke-dasharray="3 3"/>' +
        '<text x="' + (pl - 5) + '" y="' + (gy + 3.5).toFixed(1) + '" text-anchor="end" font-size="9.5" fill="' + tc.axis + '">' + gv + '%</text>';
    }).join('');
    const defs = '<defs>' +
      '<linearGradient id="spLineGrad" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="' + tc.radarFillA + '"/><stop offset="100%" stop-color="' + tc.radarFillB + '"/></linearGradient>' +
      '<linearGradient id="spAreaGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + tc.radarFillB + '" stop-opacity="0.22"/><stop offset="100%" stop-color="' + tc.radarFillA + '" stop-opacity="0.02"/></linearGradient>' +
      '</defs>';
    const area = '<polygon points="' + X(0).toFixed(1) + ',' + (H - pb) + ' ' + ptsStr('pct') + ' ' + X(sp.length - 1).toFixed(1) + ',' + (H - pb) + '" fill="url(#spAreaGrad)"/>';
    const prev = hasP ? '<polyline points="' + ptsStr('pp') + '" fill="none" stroke="' + tc.axis + '" stroke-opacity="0.7" stroke-width="1.8" stroke-dasharray="4 3"/>' : '';
    const cur = '<polyline points="' + ptsStr('pct') + '" fill="none" stroke="url(#spLineGrad)" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>';
    s = '<svg class="spark" viewBox="0 0 ' + W + ' ' + H + '" width="100%" height="84">' + defs + grid + area + prev + cur + '</svg>' +
      '<div class="herot-s">' + esc(sp[0].d.slice(5)) + ' to ' + esc(sp[sp.length - 1].d.slice(5)) + ' &middot; % of engineers approved' + (hasP ? ' &middot; solid = this year, dashed = ' + esc(pyr) : '') + '</div>';
  } else {
    s = '<div class="herot-s" style="margin-top:8px">Daily cumulative approval curve will appear once multiple daily snapshots exist.</div>';
  }
  const main = py != null ? '<span class="pts ' + (py > 0 ? 'pu' : py < 0 ? 'pd' : '') + '">' + fmtP(py) + ' pts vs same day ' + esc(pyr) + '</span>' : '';
  const wk = pw == null ? '' : '<span class="pts2 ' + (pw > 0 ? 'pu' : pw < 0 ? 'pd' : '') + '">' + fmtP(pw) + ' pts vs 7 days ago</span>';
  return '<div class="herot">' + main + wk + s + '</div>';
}

function workflowGraph(h) {
  const k = h.kpi, tot = k.engineers || 0, cy = h.cycle || null, smAll = h.stageMeta || {};
  const isGuest = M.me.role === 'Guest';
  const selDept = S.homeDept && S.homeDept !== 'All' ? S.homeDept : '';
  const cntOf = st => (smAll[st] ? smAll[st].count : (h.statusCounts[st] || 0));
  const furthestIdx = tot ? DORDER.reduce((acc, st, i) => (cntOf(st) > 0 ? i : acc), -1) : -1;
  let activeStage = null;
  if (tot > 0) {
    if (k.approved === tot) activeStage = 'Approved';
    else {
      let best = -1;
      for (const st of DORDER.slice(0, 5)) {
        const c = cntOf(st);
        if (c > best) { best = c; activeStage = st; }
      }
    }
  }
  const cyState = cy ? cy.state : 'Planned';
  const cyCls = cyState === 'Open' ? 'open' : cyState === 'Closed' ? 'closed' : 'planned';
  const summaryTxt = tot === 0
    ? 'No engineers in cycle'
    : activeStage === 'Approved'
      ? 'All ' + tot + ' approved'
      : 'Current: ' + STAT[activeStage] + ' (' + cntOf(activeStage) + ')';
  const mySt = h.myStage ? h.myStage.status : null;
  const crCount = h.pendingCR || 0;
  const tc = themeChartColors();
  const stCol = st => (tc.statusCols && tc.statusCols[st]) || SCOL[st];

  const xs = [100, 300, 500, 700, 900, 1100];
  const yMain = 44, yBack = 9, yCr = 67;
  const backDefs = [
    { from: 1, to: 0, left: '16.667%', color: stCol('GoalsReview'), label: 'Goals in review \u21a9 Not started (send back or reopen)' },
    { from: 3, to: 2, left: '50%', color: stCol('SelfEvaluated'), label: 'Self-eval. \u21a9 Goals confirmed (send back)' },
    { from: 4, to: 3, left: '66.667%', color: stCol('Reviewed'), label: 'Reviewed \u21a9 Self-eval. (send back)' },
  ];
  const backPaths = backDefs.map(b => {
    const x1 = xs[b.from], x2 = xs[b.to];
    const d = 'M ' + x1 + ' ' + (yMain - 8) + ' C ' + x1 + ' ' + yBack + ', ' + x2 + ' ' + yBack + ', ' + x2 + ' ' + (yMain - 8);
    return '<path d="' + d + '" fill="none" stroke="' + b.color + '" stroke-width="1.8" stroke-opacity="0.72" stroke-dasharray="4 3" vector-effect="non-scaling-stroke"/>';
  }).join('');
  const rails = DORDER.slice(0, 5).map((_, i) => {
    const done = i < furthestIdx;
    const stroke = done ? stCol(DORDER[i + 1]) : tc.grid;
    return '<line x1="' + xs[i] + '" y1="' + yMain + '" x2="' + xs[i + 1] + '" y2="' + yMain + '" stroke="' + stroke + '" stroke-width="' + (done ? 3.5 : 2.5) + '"' + (done ? '' : ' stroke-dasharray="5 5"') + ' stroke-linecap="round" vector-effect="non-scaling-stroke"/>';
  }).join('');
  const crActive = crCount > 0;
  const crColor = crActive ? '#2563eb' : '#94a3b8';
  const crPath = 'M ' + xs[5] + ' ' + (yMain + 8) + ' C ' + xs[5] + ' ' + yCr + ', ' + (xs[5] - 34) + ' ' + yCr + ', 970 ' + yCr;
  const crLine = '<path d="' + crPath + '" fill="none" stroke="' + crColor + '" stroke-width="' + (crActive ? 2.2 : 1.6) + '" stroke-opacity="' + (crActive ? 0.92 : 0.6) + '" vector-effect="non-scaling-stroke"/>';
  const svg = '<svg class="wfsvg" viewBox="0 0 1200 74" preserveAspectRatio="none" aria-label="Assessment workflow graph">' +
    backPaths + rails + crLine + '</svg>';

  const backBadges = backDefs.map(b => {
    const tip = 'Send-back / Reopen|' + b.label + '|Reviewer or Approver can return an assessment with a reason.';
    return '<span class="wfn-back" style="left:' + b.left + ';top:14px;color:' + b.color + ';border-color:' + b.color + '" data-tip="' + esc(tip) + '">&#8249;</span>';
  }).join('');
  const trackDots = DORDER.map((st, i) => {
    const c = cntOf(st), active = st === activeStage, isMine = st === mySt;
    const col = stCol(st);
    const leftPct = ((i + 0.5) * 100 / 6).toFixed(3) + '%';
    const cls = 'wfn-dot' + (c > 0 ? ' has' : '') + (active ? ' is-active' : '') + (isMine ? ' is-you' : '');
    const style = 'left:' + leftPct + ';border-color:' + col + (c > 0 ? ';background:' + col : '') + ';--wf-col:' + col;
    return '<span class="wfn-stem" style="left:' + leftPct + '"></span>' +
      '<span class="' + cls + '" style="' + style + '">' + (c > 0 ? '<i></i>' : '') + '</span>';
  }).join('');
  const crTip = 'Change requests (post-approval)|' + (crCount ? crCount + ' pending change request(s) in this scope.' : 'Approved records are locked \u2014 post-approval edits go through Requests (audited).') + (isGuest ? '' : '|Click to open Requests');
  const crTag = isGuest
    ? '<span class="wfn-cr' + (crCount ? ' has' : '') + '" data-tip="' + esc(crTip) + '">change-req' + (crCount ? ' <b>' + crCount + '</b>' : '') + '</span>'
    : '<a class="wfn-cr' + (crCount ? ' has' : '') + '" href="#requests" data-tip="' + esc(crTip) + '">change-req' + (crCount ? ' <b>' + crCount + '</b>' : '') + ' &rarr;</a>';

  const nodes = DORDER.map(st => {
    const m = smAll[st] || { count: cntOf(st), overdue: 0, dueSoon: 0, due: null };
    const pct = tot ? Math.round(100 * m.count / tot) : 0;
    const active = st === activeStage, isMine = st === mySt;
    const badges = (active ? '<span class="wfpill ' + (st === 'Approved' ? 'done' : 'head') + '">' + (st === 'Approved' ? 'DONE' : 'NOW') + '</span>' : '') +
      (isMine ? '<span class="wfpill you">YOU</span>' : '');
    let dueHtml = '<span class="wfdue plain">&ndash;</span>';
    if (m.overdue > 0) dueHtml = '<span class="wfdue od">' + m.overdue + ' overdue' + (m.due ? ' &middot; ' + esc(m.due) : '') + '</span>';
    else if (m.dueSoon > 0) dueHtml = '<span class="wfdue ds">' + m.dueSoon + ' due &le;3d' + (m.due ? ' &middot; ' + esc(m.due) : '') + '</span>';
    else if (m.due) dueHtml = '<span class="wfdue">due ' + esc(m.due) + '</span>';
    else if (st === 'Approved') dueHtml = '<span class="wfdue ok">' + (cyState === 'Closed' ? 'Closed' : 'Published') + '</span>';
    else if ((st === 'GoalsReview' || st === 'GoalsSet') && cy && !cy.goalDue) dueHtml = '<span class="wfdue plain">no goal due</span>';
    const tipParts = [STAT[st], STATTIP[st] || '', m.count + ' of ' + tot + ' engineers (' + pct + '%)'];
    if (m.due) tipParts.push('Deadline: ' + m.due + (m.overdue ? ' (' + m.overdue + ' overdue)' : m.dueSoon ? ' (' + m.dueSoon + ' due within 3 days)' : ''));
    if (isMine) tipParts.push('Your current stage in this cycle');
    if (!isGuest) tipParts.push('Click to list engineers in this stage');
    const cls = 'wfnode' + (active ? ' is-active' : '') + (isMine ? ' is-you' : '') + (m.count === 0 ? ' is-empty' : '') + (isGuest ? '' : ' clk');
    const attrs = isGuest
      ? ' data-tip="' + esc(tipParts.join('|')) + '"'
      : ' data-go="#sections/flat" data-st="' + esc(st) + '"' + (selDept ? ' data-dept="' + esc(selDept) + '"' : '') + ' data-tip="' + esc(tipParts.join('|')) + '"';
    return '<div class="' + cls + '"' + attrs + '>' +
      '<div class="wfntop"><span class="wftitle"><i class="wfd" style="background:' + stCol(st) + '"></i><span>' + esc(STAT[st]) + '</span></span>' + (badges ? '<span class="wfbads">' + badges + '</span>' : '') + '</div>' +
      '<div class="wfcnt"><b>' + m.count + '</b><span>' + pct + '%</span></div>' +
      dueHtml + '</div>';
  }).join('');

  return '<div class="card wfcard">' +
    '<div class="wfhead">' +
    '<div class="wfhead-l"><h3>Workflow pipeline</h3>' +
    '<span class="wfpill ' + cyCls + '">Cycle ' + esc(h.year) + ' &middot; ' + esc(cyState) + '</span>' +
    '<span class="wfpill sum">' + esc(summaryTxt) + '</span>' +
    (mySt ? '<span class="wfpill you">Your stage: ' + esc(STAT[mySt]) + '</span>' : '') +
    '</div>' +
    '<div class="wfmeta">' +
    '<span><i class="wfsw main"></i>main</span>' +
    '<span><i class="wfsw back"></i>send-back</span>' +
    '<span' + (isGuest ? '' : ' class="clk" data-go="#requests" data-tip="Change requests|Click to view post-approval change requests"') + '><i class="wfsw cr"></i>change-req' + (crCount ? ' (' + crCount + ')' : '') + '</span>' +
    '<span class="wfhelp-pill" data-tip="Workflow rules|Send-back: Reviewer or Approver can return Goals in review, Self-eval., or Reviewed to the previous stage with a reason.|After Approved (locked): Click any cell on Engineers -&gt; Propose changes (reason &amp; evidence) -&gt; Approver decides on Requests (audited).">? Rules</span>' +
    '</div>' +
    '</div>' +
    '<div class="wfscroll"><div class="wfinner">' +
    '<div class="wftrack">' + svg + backBadges + trackDots + crTag + '</div>' +
    '<div class="wfnodes">' + nodes + '</div>' +
    '</div></div>' +
    '</div>';
}

function homePlanningPalette() {
  const t = curTheme();
  if (t === 'navy') return { actual: '#1d4ed8', plan: '#06b6d4', free: '#e2e8f0', ok: '#059669', warn: '#d97706', bad: '#e11d48' };
  if (t === 'dark') return { actual: '#38bdf8', plan: '#a78bfa', free: '#253452', ok: '#2dd4bf', warn: '#fbbf24', bad: '#fb7185' };
  if (t === 'classic') return { actual: '#16256b', plan: '#3d7bea', free: '#dbe3f1', ok: '#15803d', warn: '#b45309', bad: '#be123c' };
  return { actual: '#2563eb', plan: '#7c3aed', free: '#e2e8f0', ok: '#059669', warn: '#d97706', bad: '#e11d48' };
}

function homePlanningSection(hp, homeSkills, colFn) {
  if (!hp || hp.hidden) return '';
  const pal = homePlanningPalette();
  const tc = themeChartColors();
  const freeCls = pct => (pct >= 30 ? 'ok' : pct >= 10 ? 'warn' : 'bad');
  const utilCls = (u, d) => (!d ? 'zero' : u > 100 ? 'bad' : u >= 80 ? 'warn' : 'ok');
  const utilCol = (u, d) => (!d ? pal.free : u > 100 ? pal.bad : u >= 80 ? pal.warn : pal.ok);

  if (hp.selfOnly) {
    const o = hp.own;
    if (!o) {
      return '<div class="card hplan-self"><h3>My resource allocation <span class="skctl"><span class="hplan-qtag">' + esc(hp.period) + '</span><a class="linkbtn" href="#planning/allocations">Open My Allocation &rarr;</a></span></h3>' +
        '<div class="none">No employee record linked to your account.</div></div>';
    }
    const actPct = Math.max(0, o.actualAllocPct || 0);
    const planPct = Math.max(0, o.planAllocPct || 0);
    const freePct = Math.max(0, o.freePct || 0);
    const denom = Math.max(100, actPct + planPct + freePct);
    const bar = '<div class="hplan-stbar">' +
      (actPct > 0 ? '<i style="width:' + (actPct / denom * 100).toFixed(1) + '%;background:' + pal.actual + '" data-tip="' + esc('Actual booked|' + actPct + '%') + '"></i>' : '') +
      (planPct > 0 ? '<i style="width:' + (planPct / denom * 100).toFixed(1) + '%;background:' + pal.plan + '" data-tip="' + esc('Saved plans|' + planPct + '%') + '"></i>' : '') +
      (freePct > 0 ? '<i style="width:' + (freePct / denom * 100).toFixed(1) + '%;background:' + pal.free + '" data-tip="' + esc('Free capacity|' + freePct + '%') + '"></i>' : '') +
      '</div>';
    const actChips = (o.allocations || []).map(a =>
      '<span class="pl-chip is-actual"><span class="pl-src src-act">Actual</span>' + esc(a.project) + ' <b>' + a.pct + '%</b></span>'
    );
    const planChips = (o.planAllocations || []).map(p =>
      '<span class="pl-chip is-plan' + (p.status === 'Draft' ? ' is-draft' : '') + '"><span class="pl-src ' + (p.status === 'Draft' ? 'src-draft' : 'src-plan') + '">' + (p.status === 'Draft' ? 'Plan · Draft' : 'Plan · Active') + '</span>' + esc(p.project) + ' <b>' + p.pct + '%</b></span>'
    );
    const chipsHtml = (actChips.length || planChips.length)
      ? actChips.concat(planChips).join('')
      : '<span class="hplan-lbl">No assignments in ' + esc(hp.period) + '.</span>';
    const qPills = (hp.assignedPeriods || []).length
      ? '<div class="hplan-self-qs"><span class="hplan-lbl">Assigned quarters:</span>' +
          hp.assignedPeriods.map(p =>
            '<a class="pl-qpill' + (p.isCurrent ? ' cur' : p.isUpcoming ? ' up' : '') + '" href="#planning/allocations/' + esc(p.period) + '">' +
              esc(p.period) + ' <b>' + p.totalPct + '%</b></a>'
          ).join('') +
        '</div>'
      : '';
    return '<div class="card hplan-self">' +
      '<h3>My resource allocation <span class="skctl"><span class="hplan-qtag">' + esc(hp.period) + '</span><a class="linkbtn" href="#planning/allocations/' + esc(hp.period) + '">Open My Allocation &rarr;</a></span></h3>' +
      '<div class="hplan-sum">' +
        '<div class="hplan-sum-l"><span class="hplan-upill ' + freeCls(freePct) + '">' + freePct + '% free</span>' +
        '<span class="hplan-lbl">Actual <b>' + actPct + '%</b> &middot; Saved plans <b>' + planPct + '%</b></span></div>' +
        '<div class="legend"><span><i style="background:' + pal.actual + '"></i>Actual</span><span><i style="background:' + pal.plan + '"></i>Saved plans</span><span><i style="background:' + pal.free + '"></i>Free</span></div>' +
      '</div>' +
      bar +
      '<div class="hplan-self-chips">' + chipsHtml + '</div>' +
      qPills +
    '</div>';
  }

  const qs = hp.quarters || [];
  if (!qs.length) return '';
  const qi = Math.min(qs.length - 1, Math.max(0, S.homePlanQ || 0));
  const q = qs[qi];

  // Left card: 4-quarter SVG stacked forecast bar chart
  const W = 460, H = 176, pl = 34, pr = 14, pt = 22, pb = 28;
  const ch = H - pt - pb;
  const maxTot = Math.max(1, ...qs.map(x => x.total || 0));
  const y = v => pt + ch - (v / maxTot) * ch;
  const band = (W - pl - pr) / qs.length;
  const bw = Math.min(54, band * 0.56);

  const gridLines = [0, 0.5, 1].map(f => {
    const gv = Math.round(maxTot * f * 10) / 10;
    const gy = y(maxTot * f);
    return '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + gy.toFixed(1) + '" y2="' + gy.toFixed(1) + '" stroke="' + tc.grid + '" stroke-dasharray="3 3"/>' +
      '<text x="' + (pl - 6) + '" y="' + (gy + 3.5).toFixed(1) + '" text-anchor="end" font-size="10" fill="' + tc.axis + '">' + (Number.isInteger(gv) ? gv : gv.toFixed(1)) + '</text>';
  }).join('');

  const clips = [];
  const bars = qs.map((x, i) => {
    const cx = pl + band * i + band / 2;
    const bx = cx - bw / 2;
    const tot = x.total || 0;
    const actV = Math.min(tot, Math.max(0, x.actualFte || 0));
    const planV = Math.min(Math.max(0, tot - actV), Math.max(0, x.planFte || 0));
    const freeV = Math.max(0, tot - actV - planV);
    const y0 = y(0);
    const yAct = y(actV);
    const yPlan = y(actV + planV);
    const yTot = y(tot);
    const barH = Math.max(0, y0 - yTot);
    const clipId = 'hpClip' + i;
    clips.push('<clipPath id="' + clipId + '"><rect x="' + bx.toFixed(1) + '" y="' + yTot.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + barH.toFixed(1) + '" rx="7" ry="7"/></clipPath>');
    const sel = i === qi;
    const tip = x.period + '|Free: ' + x.freeFte + ' / ' + tot + ' FTE (' + x.freePct + '%)|Actual booked: ' + x.actualFte + ' FTE|Saved plans: ' + x.planFte + ' FTE (' + x.planCount + ' plans)' + (x.overbooked ? '|Overbooked: ' + x.overbooked + ' engineer(s)' : '') + '|Click to inspect in Capacity & load';
    const segs = tot > 0
      ? '<g clip-path="url(#' + clipId + ')">' +
          (freeV > 0 ? '<rect x="' + bx.toFixed(1) + '" y="' + yTot.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(0, yPlan - yTot).toFixed(1) + '" fill="' + pal.free + '"/>' : '') +
          (planV > 0 ? '<rect x="' + bx.toFixed(1) + '" y="' + yPlan.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(0, yAct - yPlan).toFixed(1) + '" fill="' + pal.plan + '"/>' : '') +
          (actV > 0 ? '<rect x="' + bx.toFixed(1) + '" y="' + yAct.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(0, y0 - yAct).toFixed(1) + '" fill="' + pal.actual + '"/>' : '') +
        '</g>'
      : '<rect x="' + bx.toFixed(1) + '" y="' + (y0 - 4).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="4" rx="2" fill="' + pal.free + '"/>';
    const bg = sel
      ? '<rect class="hpbar-bg" x="' + (bx - 9).toFixed(1) + '" y="' + (pt - 18).toFixed(1) + '" width="' + (bw + 18).toFixed(1) + '" height="' + (H - pt + 14).toFixed(1) + '" rx="10"/>'
      : '<rect class="hpbar-hit" x="' + (bx - 9).toFixed(1) + '" y="' + (pt - 18).toFixed(1) + '" width="' + (bw + 18).toFixed(1) + '" height="' + (H - pt + 14).toFixed(1) + '" rx="10" fill="transparent"/>';
    return '<g class="hpbar' + (sel ? ' is-sel' : '') + '" data-hpq="' + i + '" data-tip="' + esc(tip) + '">' +
      bg + segs +
      '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, yTot - 6).toFixed(1) + '" text-anchor="middle" font-size="10.5" font-weight="' + (sel ? '700' : '600') + '" fill="' + (sel ? tc.text : tc.axis) + '">' + x.freePct + '% free</text>' +
      '<text x="' + cx.toFixed(1) + '" y="' + (H - 10).toFixed(1) + '" text-anchor="middle" font-size="11" font-weight="' + (sel ? '700' : '500') + '" fill="' + (sel ? tc.text : tc.axis) + '">' + esc(x.period) + '</text>' +
    '</g>';
  }).join('');

  const leftCard = '<div class="card hplan-card">' +
    '<h3>Quarterly resource forecast <span class="skctl"><a class="linkbtn" href="#planning/capacity">Open Planning &rarr;</a></span></h3>' +
    '<div class="hplan-sum">' +
      '<div class="hplan-sum-l"><span class="hplan-big">' + q.freeFte + ' / ' + q.total + ' FTE</span> <span class="hplan-lbl">free in ' + esc(q.period) + '</span> <span class="hplan-upill ' + freeCls(q.freePct) + '">' + q.freePct + '% free</span></div>' +
      '<div class="hplan-meta"><span class="hplan-qtag">' + q.planCount + ' plan' + (q.planCount === 1 ? '' : 's') + '</span>' + (q.overbooked > 0 ? '<span class="hplan-upill bad">' + q.overbooked + ' overbooked</span>' : '') + '</div>' +
    '</div>' +
    '<svg class="hplan-svg" viewBox="0 0 ' + W + ' ' + H + '" width="100%" height="' + H + '" aria-label="4-quarter resource forecast"><defs>' + clips.join('') + '</defs>' + gridLines + bars + '</svg>' +
    '<div class="hplan-foot">' +
      '<div class="legend"><span><i style="background:' + pal.actual + '"></i>Actual booked</span><span><i style="background:' + pal.plan + '"></i>Saved plans</span><span><i style="background:' + pal.free + '"></i>Free</span></div>' +
      '<a class="linkbtn" href="#planning/allocations/' + esc(q.period) + '">Open ' + esc(q.period) + ' allocations &rarr;</a>' +
    '</div>' +
  '</div>';

  // Right card: Capacity & load (By skill | By section)
  const viewMode = S.homePlanView === 'sec' ? 'sec' : 'skill';
  let rightBody = '', rightCap = '', rightLeg = '';
  if (viewMode === 'sec') {
    rightCap = 'Actual + saved plans load by section in ' + esc(q.period) + ' &middot; click a row for Allocations';
    const secs = q.sections || [];
    rightBody = secs.length
      ? '<div class="hplan-list">' + secs.map(s => {
          const a = Math.max(0, s.actualPct || 0);
          const p = Math.max(0, s.planPct || 0);
          const fr = Math.max(0, s.freePct || 0);
          const den = Math.max(100, a + p + fr);
          const tip = 'Section ' + s.name + ' (' + q.period + ')|' + s.total + ' engineers|Actual booked: ' + a + '%|Saved plans: ' + p + '%|Free: ' + fr + '% (' + s.freeFte + ' FTE)' + (s.overbooked ? '|Overbooked: ' + s.overbooked : '');
          return '<div class="hplan-secrow" data-go="#planning/allocations/' + esc(q.period) + '" data-tip="' + esc(tip) + '">' +
            '<span class="hplan-sname">' + secAv(s.name, 'sec') + '<span>Section ' + esc(s.name) + ' <small>(' + s.total + ')</small></span></span>' +
            '<div class="hplan-stbar">' +
              (a > 0 ? '<i style="width:' + (a / den * 100).toFixed(1) + '%;background:' + pal.actual + '"></i>' : '') +
              (p > 0 ? '<i style="width:' + (p / den * 100).toFixed(1) + '%;background:' + pal.plan + '"></i>' : '') +
              (fr > 0 ? '<i style="width:' + (fr / den * 100).toFixed(1) + '%;background:' + pal.free + '"></i>' : '') +
            '</div>' +
            '<span class="hplan-val">' + s.freeFte + ' / ' + s.total + ' FTE</span>' +
            '<span class="hplan-upill ' + freeCls(fr) + '">' + fr + '% free</span>' +
          '</div>';
        }).join('') + '</div>'
      : '<div class="none">No engineers in this scope.</div>';
    rightLeg = '<div class="legend"><span><i style="background:' + pal.actual + '"></i>Actual booked</span><span><i style="background:' + pal.plan + '"></i>Saved plans</span><span><i style="background:' + pal.free + '"></i>Free</span></div>';
  } else {
    rightCap = 'Quarterly Est. EM supply vs. public plan demand in ' + esc(q.period) + ' &middot; click a row for Capacity &amp; Risk';
    const sks = q.skills || [];
    const maxEm = Math.max(1, ...sks.map(s => Math.max(s.supplyEm || 0, s.demandEm || 0)));
    rightBody = sks.length
      ? '<div class="hplan-list">' + sks.map(s => {
          const supW = Math.min(100, Math.max(0, (s.supplyEm || 0) / maxEm * 100));
          const demW = Math.min(100, Math.max(0, (s.demandEm || 0) / maxEm * 100));
          const uCls = utilCls(s.utilPct || 0, s.demandEm || 0);
          const dCol = utilCol(s.utilPct || 0, s.demandEm || 0);
          const tip = s.name + ' (' + q.period + ')|Supply: ' + s.supplyEm + ' EM (Free: ' + s.freeEm + ' EM)|Public plan demand: ' + s.demandEm + ' EM|Utilization: ' + s.utilPct + '%';
          return '<div class="hplan-skrow" data-go="#planning/capacity" data-tip="' + esc(tip) + '">' +
            '<span class="hplan-sname" title="' + esc(s.name) + '"><i class="sdot" style="background:' + colFn(s.code) + '"></i><span class="sslabel">' + esc(s.code) + '</span></span>' +
            '<div class="hplan-bars">' +
              '<div class="hplan-trk">' + (supW > 0 ? '<i style="width:' + supW.toFixed(1) + '%;background:' + pal.actual + '"></i>' : '') + '</div>' +
              '<div class="hplan-trk">' + (demW > 0 ? '<i style="width:' + demW.toFixed(1) + '%;background:' + dCol + '"></i>' : '') + '</div>' +
            '</div>' +
            '<span class="hplan-val">' + s.demandEm + ' / ' + s.supplyEm + ' EM</span>' +
            '<span class="hplan-upill ' + uCls + '">' + (s.utilPct || 0) + '%</span>' +
          '</div>';
        }).join('') + '</div>'
      : '<div class="none">No skill capacity data.</div>';
    rightLeg = '<div class="legend"><span><i style="background:' + pal.actual + '"></i>Supply EM</span><span><i style="background:' + pal.ok + '"></i>Demand &lt;80%</span><span><i style="background:' + pal.warn + '"></i>80&ndash;100%</span><span><i style="background:' + pal.bad + '"></i>&gt;100%</span></div>';
  }

  const rightCard = '<div class="card hplan-card">' +
    '<h3>Capacity &amp; load <span class="skctl"><span class="hplan-qtag">' + esc(q.period) + '</span><span class="sg"><button class="' + (viewMode === 'skill' ? 'on' : '') + '" data-hpview="skill">By skill</button><button class="' + (viewMode === 'sec' ? 'on' : '') + '" data-hpview="sec">By section</button></span></span></h3>' +
    '<div class="cap">' + rightCap + '</div>' +
    rightBody + rightLeg +
  '</div>';

  return '<div class="hg2 hplan-row">' + leftCard + rightCard + '</div>';
}

async function pageHome() {
  const deptQ = S.homeDept && S.homeDept !== 'All' ? '?department=' + encodeURIComponent(S.homeDept) : '';
  const isGuest = M.me.role === 'Guest';
  let [h, hp] = await Promise.all([
    api('/api/home' + deptQ),
    isGuest ? Promise.resolve(null) : api('/api/planning/home' + deptQ).catch(() => null),
  ]);
  if (S.homeDept && S.homeDept !== 'All' && h.availableDepartments && h.availableDepartments.length && !h.availableDepartments.includes(S.homeDept)) {
    S.homeDept = 'All';
    [h, hp] = await Promise.all([
      api('/api/home'),
      isGuest ? Promise.resolve(null) : api('/api/planning/home').catch(() => null),
    ]);
  }
  homeCache = { year: S.year, dept: S.homeDept || 'All', data: h, plan: hp };
  renderHome(h, hp);
}
function renderHome(h, hp) {
  const k = h.kpi, v = $('#view');
  const availDepts = h.availableDepartments || (h.departments || []).map(d => d.department);
  const fullOrg = h.scope ? h.scope.fullOrg : true;
  const oneDept = h.scope && h.scope.department ? h.scope.department : (h.departments && h.departments.length === 1 ? h.departments[0].department : null);
  const scopeTitle = !fullOrg
    ? (h.sections.length === 1 ? 'Section ' + (h.sections[0].name || h.sections[0].section) + (oneDept ? ' (' + oneDept + ')' : '') : (oneDept ? 'Your view \u00b7 Department ' + oneDept : 'Your visible scope'))
    : oneDept
      ? 'Department ' + oneDept
      : (h.departments || []).length > 1
        ? 'All departments (' + h.departments.length + ')'
        : 'No engineers in cycle';
  const shortScope = !fullOrg
    ? (h.sections.length === 1 ? 'Section ' + (h.sections[0].name || h.sections[0].section) : 'your view')
    : (oneDept ? oneDept : 'All departments');
  const targetScopeLabel = !fullOrg ? shortScope : (oneDept ? 'Department ' + oneDept : 'All departments');
  const secWord = n => n === 1 ? 'section' : 'sections';
  const tc = themeChartColors();
  const stCol = st => (tc.statusCols && tc.statusCols[st]) || SCOL[st];
  const KIC = { Engineers: '&#128101;', 'Avg final level': '&#9733;', 'Self-eval done': '&#9998;', 'Review done': '&#10003;', 'Approved (final)': '&#10004;', Overdue: '&#9888;' };
  const kp = (l, big, sub, cls, go, q, tip, tag) => '<div class="kpi ' + (cls || '') + (go && M.me.role !== 'Guest' ? ' clk' : '') + '"' + (go && M.me.role !== 'Guest' ? ' data-go="' + go + '"' + (q ? ' data-q="' + q + '"' : '') + ' data-tip="' + esc(l + '|' + tip) + '"' : '') + '><div><small>' + l + '</small><b>' + big + (tag ? '<span class="ktag">' + esc(tag) + '</span>' : '') + '</b><em>' + sub + '</em></div><span class="kic">' + (KIC[l] || '&#9679;') + '</span></div>';
  const pc = (a, b) => (b ? Math.round(100 * a / b) : 0);
  const dl = k.delta == null ? 'no previous year' : (k.delta >= 0 ? '+' : '') + fmt(k.delta) + ' vs ' + (h.year - 1);
  const parts = DORDER.map(s => ({ l: STAT[s], v: h.statusCounts[s], c: stCol(s) }));
  const K = h.skills.length || 1, idx = {};
  h.skills.forEach((s, i) => { idx[s.code] = i; });
  const col = c => (tc.skillCols ? tc.skillCols[(idx[c] || 0) % tc.skillCols.length] : skc(c, idx[c] || 0));
  const stk = (segs, tgt) => '<div class="stw"><div class="stack">' + segs + '</div>' + (tgt == null ? '' : '<u class="tk" data-tip="' + esc('Target|Target ' + tgt + ' (set in Admin > Targets). A bar that reaches this line meets the target.') + '" style="left:' + tgt / 5 * 100 + '%"></u>') + '</div>';
  const rowTitle = s => s.allDepts ? 'All departments' : s.dept ? 'Department ' + s.dname : 'Section ' + (s.name || s.section);
  const rowDest = s => s.dept || M.me.role === 'Guest' ? '#sections/section' : '#heatmap/' + esc(s.section);
  const row = (s, inner, label) => '<div class="srow w' + (s.dept ? ' dept' : '') + '" data-go="' + rowDest(s) + '" style="cursor:pointer"><span>' + esc(rowTitle(s)) + ' (' + s.total + ')</span>' + inner + '<span class="v">' + label + '</span></div>';
  const multiD = (h.departments || []).length > 1;
  const base = (h.departments || []).length ? h.departments.flatMap(dp => [Object.assign({}, dp, { dept: true, dname: dp.department, section: dp.department, key: 'dept:' + dp.department })].concat(h.sections.filter(s => s.department === dp.department).map(s => Object.assign({}, s, { key: 'sec:' + s.department + '/' + s.name })))) : h.sections.map(s => Object.assign({}, s, { key: 'sec:' + s.department + '/' + s.name }));
  const secs = h.department && multiD ? base.concat([Object.assign({ dept: true, allDepts: true, dname: 'All departments', section: 'All', key: 'all' }, h.department)]) : base;
  let sec = '', cap = '', leg = '';
  if (S.homeView === 'radar') {
    cap = 'Avg final level across ' + (S.homeSecSubs ? 'sub-skills' : 'skills') + ' &middot; click a section pill to isolate vs. target';
    sec = sectionRadarChart(secs, h.skills, S.homeSecRadar, S.homeSecSubs, S.homeSecRadarSkill);
    leg = '';
  } else if (S.homeView === 'status') {
    cap = 'Engineers by status &middot; (n) = engineers in section';
    sec = secs.map(s => row(s, stk(DORDER.map(o => (s.status[o] ? '<i style="width:' + s.status[o] / s.total * 100 + '%;background:' + stCol(o) + '" data-tip="' + esc(rowTitle(s) + '|' + STAT[o] + ': ' + s.status[o]) + '"></i>' : '')).join('')), s.approved + ' / ' + s.total)).join('');
    leg = '<div class="legend">' + DORDER.map(s => '<span><i style="background:' + stCol(s) + '"></i>' + STAT[s] + '</span>').join('') + '</div>';
  } else if (S.homeView === 'level') {
    const lvCol = i => (tc.modern ? tc.stack[i] : LC[i + 1]);
    cap = 'Approved engineers by final level &middot; label = avg / target';
    sec = secs.map(s => { const n = s.levels.reduce((x, y) => x + y, 0); return row(s, stk(s.levels.map((c, i) => (c && n ? '<i style="width:' + c / n * 100 + '%;background:' + lvCol(i) + '" data-tip="' + esc(rowTitle(s) + '|Level ' + (i + 1) + ': ' + c + ' engineers') + '"></i>' : '')).join('')), fmt(s.avg) + ' / ' + s.target); }).join('');
    leg = tc.modern ? '<div class="legend">' + [1, 2, 3, 4, 5].map((l, i) => '<span><i style="background:' + lvCol(i) + '"></i>L' + l + '</span>').join('') + '</div>' : levelLegend();
  } else {
    const allKeys = secs.map(s => s.key);
    const allOpen = allKeys.length > 0 && allKeys.every(ky => S.secExp.has(ky));
    cap = '<span class="seccap"><span>Avg final level stacked by skill &middot; click a row to expand skills &amp; targets</span>' + (allKeys.length ? '<button type="button" class="linkbtn secexpall" data-secexp-all="1" data-keys="' + esc(allKeys.join('|')) + '">' + (allOpen ? 'Collapse all' : 'Expand all') + '</button>' : '') + '</span>';
    sec = secs.map(s => {
      const open = S.secExp.has(s.key);
      const title = rowTitle(s);
      const dest = rowDest(s);
      const bars = stk(h.skills.map(sk => { const a = (s.skills || {})[sk.code]; return a ? '<i style="width:' + a / (5 * K) * 100 + '%;background:' + col(sk.code) + '" data-tip="' + esc(title + '|' + sk.name + ': ' + fmt(a)) + '"></i>' : ''; }).join(''), s.target);
      const head = '<div class="srow w sexprow' + (s.dept ? ' dept' : '') + (open ? ' open' : '') + '" data-secexp="' + esc(s.key) + '"><span class="slabel" title="' + esc(title + ' (' + s.total + ')') + '"><i class="stog">' + (open ? '&#9662;' : '&#9656;') + '</i>' + esc(title) + ' (' + s.total + ')</span>' + bars + '<span class="v">' + fmt(s.avg) + ' / ' + s.target + '</span><button type="button" class="sgo" data-go="' + dest + '" data-tip="' + esc('Open ' + title + '|Click to view details') + '">&#8599;</button></div>';
      if (!open) return head;
      const details = h.skills.map(sk => {
        const avg = (s.skills || {})[sk.code];
        const tgt = s.skillTargets && s.skillTargets[sk.code] != null ? s.skillTargets[sk.code] : (sk.target != null ? sk.target : s.target);
        const diff = avg == null ? null : Math.round((avg - tgt) * 10) / 10;
        const diffTxt = diff == null ? 'No approved ratings yet' : (diff >= 0 ? '+' + fmt(diff) + ' (meets target)' : fmt(diff) + ' vs target');
        const met = avg != null && avg >= tgt;
        const parentRow = '<div class="ssrow"><span class="ssname" title="' + esc(sk.name) + '"><i class="sdot" style="background:' + col(sk.code) + '"></i><span class="sslabel">' + esc(sk.name) + '</span></span>' +
          '<div class="t"><i style="width:' + (avg == null ? 0 : avg / 5 * 100) + '%;background:' + col(sk.code) + '" data-tip="' + esc(title + ' \u00b7 ' + sk.name + '|Avg: ' + fmt(avg) + ' / 5 \u00b7 Target: ' + tgt + '|' + diffTxt) + '"></i>' +
          '<u class="tk" style="left:' + tgt / 5 * 100 + '%" data-tip="' + esc('Target|Target ' + tgt + ' for ' + sk.name + ' in ' + title + ' (set in Admin > Targets / Team targets).') + '"></u></div>' +
          '<span class="ssv' + (met ? ' met' : '') + '">' + fmt(avg) + ' / ' + tgt + '</span></div>';
        if (!S.homeSecSubs || !(sk.subs && sk.subs.length)) return parentRow;
        const subRows = sk.subs.map(b => {
          const ba = (s.subSkills || {})[b.id];
          const bDiff = ba == null ? null : Math.round((ba - tgt) * 10) / 10;
          const bDiffTxt = bDiff == null ? 'No approved ratings yet' : (bDiff >= 0 ? '+' + fmt(bDiff) + ' (meets target)' : fmt(bDiff) + ' vs target');
          const bMet = ba != null && ba >= tgt;
          return '<div class="ssrow is-sub"><span class="ssname" title="' + esc(sk.name + ' \u203a ' + b.name) + '"><i class="sdot" style="background:' + col(sk.code) + '"></i><span class="sslabel">' + esc(b.name) + '</span></span>' +
            '<div class="t"><i style="width:' + (ba == null ? 0 : ba / 5 * 100) + '%;background:' + col(sk.code) + '" data-tip="' + esc(title + ' \u00b7 ' + sk.name + ' \u203a ' + b.name + '|Avg: ' + fmt(ba) + ' / 5 \u00b7 Target: ' + tgt + '|' + bDiffTxt) + '"></i>' +
            '<u class="tk" style="left:' + tgt / 5 * 100 + '%"></u></div>' +
            '<span class="ssv' + (bMet ? ' met' : '') + '">' + fmt(ba) + ' / ' + tgt + '</span></div>';
        }).join('');
        return parentRow + subRows;
      }).join('');
      return head + '<div class="ssub">' + details + '</div>';
    }).join('');
    leg = '<div class="legend">' + h.skills.map(sk => '<span><i style="background:' + col(sk.code) + '"></i>' + esc(sk.code) + '</span>').join('') + '</div>';
  }
  const view = (id, l) => '<button class="' + (S.homeView === id ? 'on' : '') + '" data-hview="' + id + '">' + l + '</button>';
  const skillRows = h.skills.map(s => '<div class="brow" data-go="#sections/skill" style="cursor:pointer"><span><i class="chip" style="background:' + col(s.code) + '">' + esc(String(s.name).charAt(0).toUpperCase()) + '</i>' + esc(s.name) + '</span><div class="t"><i style="width:' + (s.avg == null ? 0 : s.avg / 5 * 100) + '%"></i><u data-tip="' + esc('Target|Target ' + s.target + ' for ' + s.name + ' (set in Admin > Targets). A bar that reaches this line meets the target.') + '" style="left:' + s.target / 5 * 100 + '%"></u></div><span class="v">' + fmt(s.avg) + '</span></div>' +
    (S.homeSubs ? (s.subs || []).map(b => bar(b, true, s.target)).join('') : '')).join('');
  const t0 = h.trend.length ? h.trend[0].year : h.year;
  const scopeSub = k.engineers === 0
    ? 'Cycle ' + h.year
    : (!fullOrg ? 'Filtered to your role\'s visibility \u00b7 ' : (availDepts.length > 1 ? 'Showing: ' + scopeTitle + ' \u00b7 ' : 'Single department \u00b7 ')) + k.sections + ' ' + secWord(k.sections) + ' \u00b7 ' + k.engineers + ' engineers';
  const scopeBar = availDepts.length > 1
    ? '<div class="scopebar"><span class="scopelbl">Overview scope</span><span class="sg"><button class="' + ((S.homeDept || 'All') === 'All' ? 'on' : '') + '" data-hdept="All">All departments (' + availDepts.length + ')</button>' + availDepts.map(dn => '<button class="' + ((S.homeDept || 'All') === dn ? 'on' : '') + '" data-hdept="' + esc(dn) + '">' + esc(dn) + '</button>').join('') + '</span><span class="scopesub">' + esc(scopeSub) + '</span></div>'
    : '<div class="scopebar"><span class="scopelbl">Overview scope</span><span class="scopepill">' + esc(scopeTitle) + '</span><span class="scopesub">' + esc(scopeSub) + '</span></div>';
  const statusChips = '<div class="chips2">' + [['', k.approved + ' approved', 'approved'], ['warn', k.dueSoon + ' due in 3 days', 'dueSoon'], ['bad', k.overdue + ' overdue', 'overdue']].map(c => M.me.role === 'Guest' ? '<span class="' + c[0] + '">' + c[1] + '</span>' : '<span class="clk ' + c[0] + '" data-go="#sections/flat" data-q="' + c[2] + '" data-tip="' + esc(c[1] + '|Click to list these engineers') + '">' + c[1] + '</span>').join('') + '</div>';
  const skillCard = '<div class="card"><h3>Final level by skill <span class="skctl"><span class="sg"><button class="' + (effSkillChart() !== 'radar' ? 'on' : '') + '" data-hskchart="bars">Bars</button><button class="' + (effSkillChart() === 'radar' ? 'on' : '') + '" data-hskchart="radar">Radar</button></span><button class="btn" data-hsub="1">' + (S.homeSubs ? 'Hide' : 'Show') + ' sub-skills</button></span></h3>' +
    (effSkillChart() === 'radar'
      ? '<p class="cap">' + esc(shortScope) + (S.homeSubs ? ' sub-skill' : ' skill') + ' avg vs. target (hover a point for details)</p>' + skillRadarChart(h.skills, shortScope, S.homeSubs, S.homeRadarSkill)
      : '<p class="cap">' + esc(shortScope) + ' avg / 5, red line = target (hover it for details)</p><div class="sklist">' + skillRows + '</div>') + '</div>';
  const secBody = S.homeView === 'radar' ? '<div class="secradar">' + sec + '</div>' : '<div class="seclist">' + sec + '</div>';
  const secSubBtn = (S.homeView === 'skill' || S.homeView === 'radar') ? '<button class="btn" data-hsecsub="1">' + (S.homeSecSubs ? 'Hide' : 'Show') + ' sub-skills</button>' : '';
  const secCard = '<div class="card"><h3>Section <span class="skctl"><span class="sg">' + view('skill', 'By skill') + view('status', 'By status') + view('level', 'By level') + view('radar', 'Radar') + '</span>' + secSubBtn + '</span></h3><div class="cap">' + cap + '</div>' + secBody + leg + '</div>';
  const homeGrid = '<div class="hg">' +
    '<div class="card span2"><h3>' + (effTrendChart() === 'stack' ? 'Skill maturity distribution (L1&ndash;L5)' : 'Average final level by year (approved)') +
    ' <span class="skctl"><span class="sg"><button class="' + (effTrendChart() === 'stack' ? 'on' : '') + '" data-htrend="stack">Stacked L1&ndash;L5</button><button class="' + (effTrendChart() === 'compare' ? 'on' : '') + '" data-htrend="compare">Target vs Final</button></span><span>' + esc(scopeTitle) + ' &middot; ' + t0 + '-' + h.year + '</span></span></h3>' +
    (effTrendChart() === 'stack' ? stackedLevelBarChart(h.trend, targetScopeLabel) : barChart(h.trend, k.target, targetScopeLabel)) + '</div>' +
    '<div class="card pacecard statuspace"><h3>Assessments &amp; completion pace</h3>' +
    '<div class="donut">' + donut(parts, pc(k.approved, k.engineers) + '%', 'approved') +
    '<div class="leg">' + parts.map(p => '<div><i class="dot" style="background:' + p.c + '"></i>' + p.l + '<b>' + p.v + '</b></div>').join('') + '</div></div>' +
    statusChips +
    '<div class="pace-div"></div>' +
    '<div class="pace-hdr"><span class="pace-hdr-t">Cycle completion pace</span><span class="pace-sum-inline"><span class="pace-big">' + k.approved + ' / ' + k.engineers + '</span> <span class="pace-sub">' + pc(k.approved, k.engineers) + '% approved' + (oneDept ? ' in ' + esc(oneDept) : '') + '</span></span></div>' +
    heroTrend(h) + '</div>' +
    '</div>' +
    '<div class="hg2">' + skillCard + secCard + '</div>' +
    homePlanningSection(hp, h.skills, col);
  v.innerHTML =
    scopeBar + '<div class="kpis">' +
    kp('Engineers', k.engineers, 'across ' + k.sections + ' ' + secWord(k.sections) + (oneDept ? ' in ' + esc(oneDept) : k.departments > 1 ? ' in ' + k.departments + ' departments' : ''), '', '#sections/section', '', 'Click to open the section table') +
    kp('Avg final level', fmt(k.avgFinal), dl + ' &middot; target ' + k.target, 'ok', '#sections/skill', '', 'Click to see the averages by skill') +
    kp('Self-eval done', k.selfDone + ' / ' + k.engineers, pc(k.selfDone, k.engineers) + '% submitted', '', '#sections/flat', 'selfDone', 'Click to list the ' + k.selfDone + ' engineers who submitted') +
    kp('Review done', k.reviewDone + ' / ' + k.engineers, pc(k.reviewDone, k.engineers) + '% reviewed', '', '#sections/flat', 'reviewDone', 'Click to list the ' + k.reviewDone + ' engineers whose review is done') +
    kp('Approved (final)', k.approved + ' / ' + k.engineers, pc(k.approved, k.engineers) + '% final level set', 'ok', '#sections/flat', 'approved', 'Click to list the ' + k.approved + ' approved engineers') +
    kp('Overdue', k.overdue, 'past cycle deadline &middot; ' + k.dueSoon + ' due in 3 days', k.overdue ? 'bad' : 'ok', '#sections/flat', 'overdue', 'Click to see which engineers are overdue, and the deadline they missed', k.overdue > 0 ? 'Overdue' : (k.dueSoon > 0 ? 'Due soon' : '')) + '</div>' +
    workflowGraph(h) +
    homeGrid;
}

function tabs(cur) {
  const t = (id, l) => '<a class="tab ' + (cur === id ? 'on' : '') + '" href="#sections/' + id + '">' + l + '</a>';
  return '<div class="tabs">' + t('section', 'By section') + t('skill', 'By skill (' + M.skills.length + ')') + (M.me.role === 'Guest' ? '' : t('flat', 'Flat list')) + exportBar() + '</div>';
}
async function pageSections(tab) {
  tab = tab || 'section';
  if (tab === 'skill') return pageBySkill();
  if (tab === 'engineer' || tab === 'flat') return pageEngineers('flat');
  if (M.me.role !== 'Guest') return pageEngineers('group');
  const guest = M.me.role === 'Guest';
  const [d, hm, hh] = await Promise.all([api('/api/sections'), guest ? null : api('/api/heatmap'), api('/api/home')]);
  const hs = {}; if (hm) hm.sections.forEach(s => { hs[s.section] = s; });
  const gm = d.sections.length > 0;
  const np = (v, cls) => '<td><span class="np ' + cls + '">' + v + '</span></td>';
  const mini = s => '<tr class="subrow"><td class="subcell" colspan="' + (10 + hh.skills.length) + '"><table class="mini"><thead><tr><th class="l">Engineer</th><th class="l">Manager</th><th>Exp</th><th class="l">Email</th><th>Avg</th><th>Status</th>' + hm.skills.map(c => '<th>' + esc(c) + '</th>').join('') + '<th class="l">L&amp;D plan</th><th class="l">L&amp;D actual</th></tr></thead><tbody>' +
    s.engineers.map(e => '<tr class="go" data-eng="' + esc(e.code) + '"><td class="l">' + engAv(e.name) + esc(e.name) + '</td><td class="l">' + esc(e.manager) + '</td><td>' + expBadge(e.exp) + '</td><td class="l">' + esc(e.email) + '</td>' + progCell(e.avg) + '<td>' + pill(e.dstatus || e.status, e) + '</td>' + hm.skills.map(c => cell(e.levels[c])).join('') + '<td class="wrap">' + esc(e.ldPlan || '-') + '</td><td class="wrap">' + esc(e.ldActual || '-') + '</td></tr>').join('') + '</tbody></table></td></tr>';

  const lvCells = (r, tot) => { const src = tot ? null : hh.sections.find(x => x.section === r.section); return progCell(tot ? hh.kpi.avgFinal : (src ? src.avg : null)) + hh.skills.map(k => acell(tot ? k.avg : (src ? src.skills[k.code] : null))).join(''); };
  const row = (r, tot) => {
    const p = Math.round(r.progress * 100), open = !tot && !guest && S.exp.has(r.section);
    return '<tr class="' + (tot ? 'tot' : guest ? '' : 'go') + '"' + (tot || guest ? '' : ' data-sx="' + esc(r.section) + '"') + '><td class="l">' +
      (tot ? secAv('ALL', 'tot') + '<b>ALL SECTIONS</b>' : '<span class="secpill">' + (guest ? '' : (open ? '&#9662; ' : '&#9656; ')) + secAv(r.section, 'sec') + 'Section ' + esc(r.section) + '</span>' + (r.manager ? '<div class="mgr">' + esc(r.manager) + '</div>' : '')) + '</td>' +
      '<td><div class="prg ' + (p >= 80 ? 'hi' : p >= 40 ? 'mid' : 'lo') + '"><b class="pctn">' + p + '%</b><div class="pb"><i style="width:' + p + '%"></i></div></div></td><td><b>' + r.total + '</b></td>' +
      np(r.approved, 'g') + np(r.inReview, 'a') + np(r.draft, 'gr') + np(r.overdue, r.overdue ? 'r' : 'w') + np(r.gaps, 'w') +
      lvCells(r, tot) + '</tr>' + (open && hs[r.section] ? mini(hs[r.section]) : '');
  };
  const draw = () => {
    $('#view').innerHTML = '<h2 class="pg">Section table - progress by section</h2><p class="lead">' + (guest ? 'Bars show the share of engineers with an approved final level.' : 'Click a section row to expand its engineers on this page, and an engineer to open the detail panel. Bars show the share of engineers with an approved final level.') + '</p>' + tabs('section') +
      (guest ? '' : '<div class="tabs"><button class="btn" id="coAll">Collapse all</button><button class="btn" id="exAll">Expand all</button></div>') +
      '<div class="tblw"><table><thead><tr><th class="l">Section</th><th>Progress</th><th>Total</th><th>Approved</th><th>In review</th><th>Not submitted</th><th>Overdue</th><th>Gaps &ge;1</th><th>Avg level / 5</th>' + hh.skills.map(k => '<th>' + esc(k.code) + '</th>').join('') + '</tr></thead><tbody>' +
      row(d.total, true) + d.sections.map((s, i) => (gm && (i === 0 || d.sections[i - 1].department !== s.department) ? '<tr class="dhead"><td class="l" colspan="' + (9 + hh.skills.length) + '"><b>Department ' + esc(s.department) + '</b>' + (() => { const x = (d.departments || []).find(z => z.department === s.department); return x ? ' &middot; ' + x.total + ' engineers, ' + x.approved + ' approved &middot; avg ' + fmt(x.avg) + ' / ' + x.target : ''; })() + '</td></tr>' : '') + row(s, false)).join('') + '</tbody></table></div>' +
      '<p class="lead" style="margin-top:10px">Each section has one manager. Gaps &ge;1 = engineers with at least one skill gap of 1 level or more.</p>';
    document.querySelectorAll('[data-sx]').forEach(el => el.addEventListener('click', () => { const s = el.dataset.sx, opening = !S.exp.has(s), out = opening ? null : sectionRows(el); S.exp.has(s) ? S.exp.delete(s) : S.exp.add(s); smoothDraw(draw, out, '[data-sx="' + s + '"]'); }));
    if ($('#exAll')) { $('#exAll').onclick = () => { d.sections.forEach(s => S.exp.add(s.section)); smoothDraw(draw, null, null, true); }; $('#coAll').onclick = () => { S.exp.clear(); smoothDraw(draw, [...document.querySelectorAll('.tblw tr.sub, .tblw tr.subrow')]); }; }
  };
  draw();
}

// ---------- sub-skill expansion (shared by tables) ----------
S.colExp = new Set(); S.homeSubs = false;
{ const q0 = new URLSearchParams(location.search).get('sx'); if (q0) q0.split(',').forEach(x => S.exp.add(x)); }
{ const q = new URLSearchParams(location.search); if (q.get('exp')) q.get('exp').split(',').forEach(c => { S.colExp.add(c); S.skExp.add(c); }); if (q.get('hsubs')) S.homeSubs = true; }
document.addEventListener('click', e => {
  const x = e.target.closest('[data-colx]');
  if (x) {
    e.stopPropagation(); const c = x.dataset.colx;
    // keep the view still: remember where the clicked header is inside its table and how far table and page are scrolled, restore after the rebuild
    const w0 = x.closest('.tblw'), th0 = x.closest('th');
    const off = w0 && th0 ? th0.getBoundingClientRect().left - w0.getBoundingClientRect().left : null;
    const st = [window.scrollX, window.scrollY, w0 ? w0.scrollTop : 0, w0 ? w0.scrollLeft : 0], opening = !S.colExp.has(c);
    const outMs = opening || !w0 ? 0 : colOut(w0, c);
    S.colExp.has(c) ? S.colExp.delete(c) : S.colExp.add(c);
    new Promise(rs => setTimeout(rs, outMs)).then(() => route()).then(() => {
      const w = document.querySelector('.tblw'); if (!w) return;
      w.scrollTop = st[2]; w.scrollLeft = st[3];
      const th = w.querySelector('th[data-esort="' + c + '"]');
      if (th && off != null) w.scrollLeft += th.getBoundingClientRect().left - w.getBoundingClientRect().left - off;
      window.scrollTo(st[0], st[1]);
      if (opening) { w.classList.add('colanim'); setTimeout(() => w.classList.remove('colanim'), 450); }
    });
    return;
  }
  const h = e.target.closest('[data-hsub]');
  if (h) { e.stopPropagation(); S.homeSubs = !S.homeSubs; if ((location.hash || '#home') === '#home' && homeCacheValid()) redrawHomeLocal(); else { const sy = [window.scrollX, window.scrollY]; Promise.resolve(route()).then(() => window.scrollTo(sy[0], sy[1])); } }
}, true);
// ---- smooth expand / collapse: fade rows and columns out before the rebuild, in after it, and keep the scroll positions ----
function sectionRows(tr) {
  const out = []; let n = tr.nextElementSibling;
  while (n && !/\b(sec|tot)\b/.test(n.className) && !n.hasAttribute('data-sx') && !n.hasAttribute('data-tog')) { out.push(n); n = n.nextElementSibling; }
  return out;
}
function smoothDraw(draw, out, sel, animAll) {
  const run = () => {
    const w0 = document.querySelector('.tblw'), st = w0 ? [w0.scrollTop, w0.scrollLeft] : [0, 0], pg = [window.scrollX, window.scrollY];
    draw();
    const w1 = document.querySelector('.tblw');
    if (w1) {
      w1.scrollTop = st[0]; w1.scrollLeft = st[1];
      let rows = [];
      if (sel) { const h = w1.querySelector(sel); if (h) rows = sectionRows(h); }
      else if (animAll) rows = [...w1.querySelectorAll('tr.sub, tr.subrow')];
      rows.forEach(r => r.classList.add('rowin'));
      setTimeout(() => rows.forEach(r => r.classList.remove('rowin')), 450);
    }
    window.scrollTo(pg[0], pg[1]);
  };
  if (out && out.length) { out.forEach(r => r.classList.add('rowout')); setTimeout(run, 170); } else run();
}
function colOut(w, c) {
  const t = w.querySelector('table'); if (!t || !t.tHead) return 0;
  const hr = t.tHead.rows[0], idx = [];
  [...hr.cells].forEach((th, i) => { if (th.classList.contains('subh') && (th.title || '').startsWith(c + ' > ')) idx.push(i); });
  if (!idx.length) return 0;
  [...t.rows].forEach(r => { if (r.cells.length === hr.cells.length) idx.forEach(i => r.cells[i].classList.add('colout')); });
  return 170;
}
function colList(codes, sm) {
  const cols = [];
  codes.forEach(c => { cols.push({ k: c, label: c, code: c }); if (S.colExp.has(c)) (sm[c] || []).forEach(b => cols.push({ k: 's:' + b.id, label: b.name, sub: true, id: b.id, code: c })); });
  return cols;
}
const cxBtn = (c, sm) => ((sm[c] || []).length ? ' <span class="cx" data-colx="' + esc(c) + '" title="Expand into sub-skills">' + (S.colExp.has(c) ? '&#9662;' : '&#9656;') + '</span>' : '');
const sbc = (h, c) => (c.sub ? h.replace('<td class="', '<td class="sbc ') : h);
const progCell = v => '<td><div class="prg ' + (v == null ? 'lo' : v >= 3 ? 'hi' : v >= 2 ? 'mid' : 'lo') + '"><b class="pctn">' + fmt(v) + '</b><div class="pb"><i style="width:' + (v == null ? 0 : v / 5 * 100) + '%"></i></div></div></td>';
function bar(s, sub, tgt) {
  const t = sub ? tgt : s.target;
  return '<div class="brow' + (sub ? ' subb' : '') + '" data-go="#sections/skill" style="cursor:pointer"><span>' + (sub ? '&nbsp;&nbsp;&nbsp;' : '') + esc(s.name) + '</span><div class="t"><i style="width:' + (s.avg == null ? 0 : s.avg / 5 * 100) + '%"></i><u data-tip="' + esc('Target|Target ' + t + ' for ' + s.name + ' (set in Admin > Targets). A bar that reaches this line meets the target.') + '" style="left:' + t / 5 * 100 + '%"></u></div><span class="v">' + fmt(s.avg) + '</span></div>';
}

async function pageBySkill() {
  const f = S.flt; S.skSort = S.skSort || 'high';
  const qs = []; if (f.section !== 'All') qs.push('section=' + encodeURIComponent(f.section)); if (f.department && f.department !== 'All') qs.push('department=' + encodeURIComponent(f.department)); if (f.manager !== 'All') qs.push('manager=' + encodeURIComponent(f.manager));
  const d = await api('/api/skills' + (qs.length ? '?' + qs.join('&') : ''));
  const skOrd = (x, y) => { if (S.skSort === 'name') return String(x.name).localeCompare(String(y.name)); const p = x.avg, q = y.avg; if (p == null && q == null) return 0; if (p == null) return 1; if (q == null) return -1; return S.skSort === 'low' ? p - q : q - p; };
  const opt = (id, arr, cur) => '<select id="' + id + '"><option>All</option>' + arr.map(v => '<option ' + (v === cur ? 'selected' : '') + '>' + esc(v) + '</option>').join('') + '</select>';
  const skFilters = () => '<div class="flt">' + (M.departments && M.departments.length > 1 ? '<label>Department ' + opt('skDept', M.departments, f.department) + '</label>' : '') + '<label>Section ' + opt('skSec', M.sections, f.section) + '</label>' + (M.me.role === 'Guest' ? '' : '<label>Manager ' + opt('skMgr', M.managers, f.manager) + '</label>') +
    '<label>Sort <select id="skSort"><option value="high"' + (S.skSort === 'high' ? ' selected' : '') + '>Avg level (high to low)</option><option value="low"' + (S.skSort === 'low' ? ' selected' : '') + '>Avg level (low to high)</option><option value="name"' + (S.skSort === 'name' ? ' selected' : '') + '>Name</option></select></label></div>';
  const r = (x, label, cls, attr) => {
    const n = x.n || 0;
    const mix = n ? '<div class="mix">' + x.mix.map((c, i) => c ? '<i style="width:' + c / n * 100 + '%;background:' + LC[i + 1] + '" data-tip="' + esc('Level ' + (i + 1) + '|' + c + ' engineers') + '"></i>' : '').join('') + '</div>' : '-';
    return '<tr class="' + cls + '"' + (attr || '') + '><td class="l">' + label + '</td><td><div class="prg ' + (x.avg == null ? 'lo' : x.avg >= 3 ? 'hi' : x.avg >= 2 ? 'mid' : 'lo') + '"><b class="pctn">' + fmt(x.avg) + '</b><div class="pb"><i style="width:' + (x.avg == null ? 0 : x.avg / 5 * 100) + '%"></i></div></div><div class="pbl">' + n + ' eng.</div></td><td>' + mix + '</td><td>' + delta(x.delta) + '</td><td>' + delta(x.vsTarget) + '</td><td class="' + (x.low ? 'gapc' : '') + '">' + (x.low || '-') + '</td></tr>';
  };
  let body = '';
  d.skills.slice().sort(skOrd).forEach(k => {
    const open = S.skExp.has(k.code);
    body += r(k, '<span class="tg">' + (open ? '&#9662;' : '&#9656;') + '</span>' + esc(k.name), 'sec', ' data-sk="' + esc(k.code) + '" style="cursor:pointer"');
    if (open) {
      (k.subs || []).forEach(b => { body += r(b, esc(b.name), 'sub', ''); });
      k.sections.forEach(s => { body += r(s, 'Section ' + esc(s.section), 'sub secrow', ''); });
    }
  });
  $('#view').innerHTML = '<h2 class="pg">Progress by skill</h2><p class="lead">Click a skill to expand its sub-skills and sections. Change compares with ' + (d.year - 1) + ' for the same engineers. Approved engineers only.</p>' + tabs('skill') + skFilters() +
    '<div class="tblw"><table><thead><tr><th class="l">Skill / sub-skill / section</th><th>Avg level / 5</th><th>Level mix (1-5)</th><th>&Delta; vs prev. year</th><th>vs target</th><th>Eng. &le; 2</th></tr></thead><tbody>' + body + '</tbody></table></div>' + levelLegend();
  ['skDept', 'skSec', 'skMgr', 'skSort'].forEach(id => { const el = document.getElementById(id); if (el) el.addEventListener('change', ev => { if (id === 'skDept') f.department = ev.target.value; else if (id === 'skSec') f.section = ev.target.value; else if (id === 'skMgr') f.manager = ev.target.value; else S.skSort = ev.target.value; pageBySkill(); }); });
  document.querySelectorAll('[data-sk]').forEach(el => el.addEventListener('click', () => { const c = el.dataset.sk; S.skExp.has(c) ? S.skExp.delete(c) : S.skExp.add(c); pageBySkill(); }));
}

// ---------- engineers: ONE list, grouped by section or flat (replaces the by-engineer table and the heatmap) ----------
const apprCell = (a, t) => { const p = t ? Math.round(100 * a / t) : 0; return '<td><div class="prg ' + (p >= 80 ? 'hi' : p >= 40 ? 'mid' : 'lo') + '"><b class="pctn">' + a + ' / ' + t + '</b><div class="pb"><i style="width:' + p + '%"></i></div></div></td>'; };
S.emode = 'group'; S.emodeHash = null; S.esort = { k: null, dir: 1 };
async function pageEngineers(mode, focus) {
  S.emode = mode;
  const d = await api('/api/heatmap'); const sk = d.skills, sm = d.subs || {}, cols = colList(sk, sm), f = S.flt;
  const expAvg = list => { const v = list.map(e => e.exp).filter(x => x != null); return v.length ? expBadge(Math.round(v.reduce((a, b) => a + b, 0) / v.length * 10) / 10, 'Average experience (years)') : '-'; };
  const chips = list => {
    let inReview = 0, draft = 0, overdue = 0, gaps = 0;
    for (let i = 0; i < list.length; i++) {
      const e = list[i];
      if (e.status === 'SelfEvaluated' || e.status === 'Reviewed') inReview++;
      else if (e.status === 'Draft') draft++;
      if (e.overdue) overdue++;
      if (e.gap) gaps++;
    }
    return '<span class="chipn ' + (inReview ? 'upd' : 'gr') + '" data-tip="Submitted or reviewed, not yet approved">' + inReview + ' in review</span> <span class="chipn gr">' + draft + ' not submitted</span> <span class="chipn ' + (overdue ? 'rd' : 'gr') + '">' + overdue + ' overdue</span> <span class="chipn ' + (gaps ? 'upd' : 'gr') + '" data-tip="Engineers with at least one skill gap of 1 level or more">' + gaps + ' gaps</span>';
  };
  { const hit = d.sections.find(s => s.section === focus) || d.sections.find(s => s.department + '/' + s.name === focus) || d.sections.find(s => s.name === focus); if (focus && hit) S.exp.add(hit.section); }
  const allEngineers = d.sections.flatMap(s => s.engineers);
  const total = allEngineers.length;
  let goalMemo = new Map();
  const engGoalStats = e => {
    const hit = goalMemo.get(e); if (hit) return hit;
    const src = e.status === 'Approved' ? 'final' : (S.showProg && e.provisional ? e.provisional.stage : null);
    const lvs = src === 'final' ? (e.levels || {}) : src ? (e.provisional.levels || {}) : {};
    const goals = e.goals || {};
    let withGoal = 0, compared = 0, below = 0, met = 0, above = 0;
    sk.forEach(c => {
      const g = goals[c], v = lvs[c];
      if (g != null) withGoal++;
      if (g != null && v != null) {
        compared++;
        if (v < g) below++;
        else if (v > g) above++;
        else met++;
      }
    });
    const out = { src, withGoal, compared, below, met, above };
    goalMemo.set(e, out);
    return out;
  };
  const goalSummaryTd = e => {
    const gs = engGoalStats(e);
    const tag = gs.src === 'draft_final' ? ' (Draft)' : gs.src === 'reviewer' ? ' (Rev.)' : gs.src === 'self' ? ' (Self)' : '';
    const stageLbl = gs.src === 'final' ? 'Final (official)' : gs.src === 'draft_final' ? 'Draft Final (unapproved)' : gs.src === 'reviewer' ? 'Reviewer (provisional)' : gs.src === 'self' ? 'Self-eval (provisional)' : 'Not yet rated';
    if (!gs.withGoal) return '<td class="nv" data-tip="' + esc(e.name + '|No personal goals set') + '">-</td>';
    if (!gs.compared) return '<td data-tip="' + esc(e.name + '|Personal goals set: ' + gs.withGoal + ' skills|Cannot compare until Self-eval / Review / Approval') + '"><span class="gsum gwait">Goals set</span></td>';
    const metOrAbove = gs.met + gs.above;
    const tip = e.name + ' \u00b7 ' + stageLbl + '|' + gs.below + ' below \u00b7 ' + gs.met + ' met \u00b7 ' + gs.above + ' above (of ' + gs.compared + ' rated with goal)';
    if (gs.below > 0) return '<td data-tip="' + esc(tip) + '"><span class="gsum gbelow">' + gs.below + ' below' + tag + '</span></td>';
    if (gs.above > 0) return '<td data-tip="' + esc(tip) + '"><span class="gsum gabove">' + metOrAbove + '/' + gs.compared + ' met \u25B2' + tag + '</span></td>';
    return '<td data-tip="' + esc(tip) + '"><span class="gsum gmet">' + metOrAbove + '/' + gs.compared + ' met' + tag + '</span></td>';
  };
  const groupGoalTd = list => {
    let engBelow = 0, engMet = 0, engCmp = 0;
    list.forEach(e => {
      const gs = engGoalStats(e);
      if (gs.compared > 0) { engCmp++; if (gs.below > 0) engBelow++; else engMet++; }
    });
    if (!engCmp) return '<td class="nv">-</td>';
    const tip = 'Group vs Personal goal|' + engBelow + ' engineer(s) below at least 1 goal|' + engMet + ' engineer(s) met or above all rated goals';
    return engBelow > 0
      ? '<td data-tip="' + esc(tip) + '"><span class="gsum gbelow">' + engBelow + ' below</span></td>'
      : '<td data-tip="' + esc(tip) + '"><span class="gsum gmet">All met</span></td>';
  };
  const pass = e => {
    const gs = engGoalStats(e);
    const gOk = !f.goal || f.goal === 'All' || (f.goal === 'below' ? gs.below > 0 : f.goal === 'met' ? (gs.compared > 0 && gs.below === 0) : gs.compared === 0);
    return (f.section === 'All' || e.section === f.section) && (!f.department || f.department === 'All' || e.department === f.department) && (f.manager === 'All' || e.manager === f.manager) && (f.status === 'All' || (e.dstatus || e.status) === f.status) &&
      gOk && (!f.q || !QF[f.q] || QF[f.q](e)) && (f.expMin === '' || (e.exp || 0) >= Number(f.expMin)) && (f.lte === '' || Object.values(e.levels).some(v => v <= Number(f.lte)));
  };
  const val = (e, k) => {
    if (k === 'avg') return e.avg;
    if (k === 'name') return e.name;
    if (k === 'sec') return e.section;
    if (k === 'mgr') return e.manager;
    if (k === 'exp') return e.exp;
    if (k === 'status') return DORDER.indexOf(e.dstatus || e.status);
    if (k === 'goal') { const gs = engGoalStats(e); return gs.compared ? (gs.below > 0 ? -gs.below : gs.above > 0 ? 1 + gs.above / 100 : 1) : null; }
    return k.startsWith('s:') ? (e.subLevels || {})[k.slice(2)] : e.levels[k];
  };
  const sorter = (k, dir) => (a, b) => { const x = val(a, k), y = val(b, k); if (x == null && y == null) return 0; if (x == null) return 1; if (y == null) return -1; return (x < y ? -1 : x > y ? 1 : String(x).localeCompare(String(y)) * 0) * dir; };
  const opt = (id, arr, cur) => '<select id="' + id + '"><option>All</option>' + arr.map(a => '<option ' + (a === cur ? 'selected' : '') + '>' + esc(a) + '</option>').join('') + '</select>';
  const arrow = k => (S.esort.k === k ? (S.esort.dir > 0 ? ' &uarr;' : ' &darr;') : '');
  const th = (label, k, cls) => '<th class="' + (cls || '') + '" data-esort="' + esc(k) + '">' + label + arrow(k) + '</th>';
  const heatTile = (v, numTxt, tgt, pv) => {
    const mode = S.heatMode || 'level';
    if (mode === 'target' && tgt != null) {
      const diff = Math.round((v - tgt) * 10) / 10;
      const cls = diff <= -1 ? 'ht-bad' : diff < 0 ? 'ht-warn' : diff === 0 ? 'ht-met' : 'ht-above';
      const hl = diff <= -1 ? 'bad' : diff < 0 ? 'warn' : diff === 0 ? 'met' : 'above';
      return { cls, hl, inner: numTxt, tipExtra: 'Target: ' + tgt + ' (' + (diff >= 0 ? '+' : '') + fmt(diff) + ')' };
    }
    if (mode === 'yoy') {
      if (pv == null) return { cls: 'ht-new', hl: 'new', inner: numTxt, tipExtra: 'No approved ' + (d.prevYear || (S.year - 1)) + ' score' };
      const dv = Math.round((v - pv) * 10) / 10;
      const cls = dv > 0 ? 'ht-up' : dv < 0 ? 'ht-down' : 'ht-flat';
      const hl = dv > 0 ? 'up' : dv < 0 ? 'down' : 'flat';
      const dvTxt = dv === 0 ? '' : ((dv > 0 ? '+' : '') + (Number.isInteger(dv) ? dv : fmt(dv)));
      return { cls, hl, inner: numTxt + (dvTxt ? '<sup class="yd">' + dvTxt + '</sup>' : ''), tipExtra: 'vs ' + (d.prevYear || (S.year - 1)) + ': ' + fmt(pv) + ' (' + (dv >= 0 ? '+' : '') + fmt(dv) + ')' };
    }
    const lv = Math.min(5, Math.max(1, Math.round(v)));
    return { cls: 'l' + lv, hl: String(lv), inner: numTxt, tipExtra: '' };
  };
  const hcell = c => {
    const tgt = !c.sub && d.targets && d.targets[c.code] != null ? d.targets[c.code] : null;
    const tgtSub = tgt != null ? '<small class="htgt">T ' + esc(tgt) + '</small>' : '';
    return '<th class="' + (c.sub ? 'subh' : (S.colExp.has(c.code) && (sm[c.code] || []).length ? 'skx' : '')) + '" data-esort="' + esc(c.k) + '"' + (c.sub ? ' title="' + esc(c.code + ' > ' + c.label) + '"' : '') + '>' + (c.sub ? '<small class="hsk">' + esc(c.code) + ' &rsaquo;</small>' + esc(c.label.slice(0, 16)) : esc(c.label)) + arrow(c.k) + (c.sub ? '' : cxBtn(c.code, sm)) + tgtSub + '</th>';
  };
  const avgCells = o => cols.map(c => {
    const v = c.sub ? (o.subs || {})[c.id] : (o.skills || {})[c.code];
    if (v == null) return '<td class="nv' + (c.sub ? ' sbc' : '') + '">-</td>';
    const tgt = (o.skillTargets && o.skillTargets[c.code] != null) ? o.skillTargets[c.code] : (d.targets && d.targets[c.code]);
    const pv = c.sub ? (o.prevSubs || {})[c.id] : (o.prevSkills || {})[c.code];
    const ht = heatTile(v, fmt(v), tgt, pv);
    const tip = (c.sub ? c.code + ' \u203a ' + c.label : c.code) + '|Avg: ' + fmt(v) + (ht.tipExtra ? '|' + ht.tipExtra : '');
    const spotCls = S.heatSpot != null && S.heatSpot === ht.hl ? ' spot-on' : '';
    return '<td class="c' + (c.sub ? ' sbc' : '') + '" data-tip="' + esc(tip) + '"><span class="htile ' + ht.cls + spotCls + '" data-hl="' + ht.hl + '">' + ht.inner + '</span></td>';
  }).join('');
  const isAdm = !!M && (M.me.roles || [M.me.role]).includes('Admin');
  const cyObj = M && M.years ? M.years.find(y => String(y.year) === String(S.year)) : null;
  const canEditGoals = isAdm && (!cyObj || cyObj.state !== 'Planned');
  const isEditing = () => canEditGoals && !!S.editGoals;
  const bcell = (v, c, e, secTargets) => {
    const fld = e && (c.sub ? 'final_sub:' + c.id : !(sm[c.code] || []).length ? 'final_level:' + c.code : null);   // a skill with sub-skills is calculated, so only sub-skills and skills without sub-skills are editable
    const lab = e ? e.name + ' / ' + c.code + (c.sub ? ' / ' + c.label : '') : '';
    const prov = v == null && e && S.showProg && e.provisional;
    const pVal = prov ? (c.sub ? (e.provisional.subLevels || {})[c.id] : (e.provisional.levels || {})[c.code]) : null;
    const valShown = v != null ? v : (pVal != null ? pVal : null);
    const isProv = v == null && pVal != null;
    const srcTag = isProv ? (e.provisional.stage === 'draft_final' ? 'F' : e.provisional.stage === 'reviewer' ? 'R' : 'S') : '';
    const srcLabel = isProv ? (e.provisional.stage === 'draft_final' ? 'Draft Final (unapproved — approve in Assessment form to make official)' : e.provisional.stage === 'reviewer' ? 'Reviewer (provisional)' : 'Self-eval (provisional)') : 'Final (official)';
    const g = e ? (c.sub ? (e.subGoals || {})[c.id] : (e.goals || {})[c.code]) : null;
    if (isEditing() && e) {
      const af = S.adminEditField || 'goal';
      const al = e.adminLevels || {};
      const afLabel = af === 'goal' ? 'Personal goal' : af === 'self' ? 'Self-eval' : af === 'reviewer' ? 'Reviewer' : 'Final';
      const selfV = c.sub ? (al.selfSub || {})[c.id] : (al.self || {})[c.code];
      const revV = c.sub ? (al.reviewerSub || {})[c.id] : (al.reviewer || {})[c.code];
      const finV = c.sub ? (al.finalSub || {})[c.id] : (al.final || {})[c.code];
      const curDbVal = af === 'goal' ? g : af === 'self' ? selfV : af === 'reviewer' ? revV : finV;
      const refBadge = af === 'goal' ? (valShown != null ? (isProv ? srcTag : 'F') + valShown : '')
        : af === 'self' ? (g != null ? 'G' + g : '')
          : af === 'reviewer' ? (selfV != null ? 'S' + selfV : (g != null ? 'G' + g : ''))
            : (revV != null ? 'R' + revV : (selfV != null ? 'S' + selfV : (g != null ? 'G' + g : '')));
      const refTitle = af === 'goal' ? (valShown != null ? 'Current ' + srcLabel : '')
        : af === 'self' ? 'Personal goal'
          : af === 'reviewer' ? (selfV != null ? 'Self-eval' : 'Personal goal')
            : (revV != null ? 'Reviewer' : (selfV != null ? 'Self-eval' : 'Personal goal'));
      const hasSub = !c.sub && (sm[c.code] || []).length > 0;
      if (hasSub) {
        return '<td class="c gedit-calc' + (curDbVal != null ? ' ' + lvCls(curDbVal) : ' nv') + '" data-tip="' + esc(lab + '|' + afLabel + ': ' + (curDbVal == null ? '-' : curDbVal) + ' (calculated from sub-skills)|Click the arrow on ' + c.code + ' column header to expand and edit sub-skills') + '">' + (curDbVal == null ? '-' : curDbVal) + '<small class="gref">calc</small></td>';
      }
      const fKey = c.sub ? (af + '_sub:' + c.id) : (af + '_level:' + c.code);
      const dk = e.code + '|' + fKey;
      const origStr = curDbVal == null ? '' : String(curDbVal);
      const curStr = S.goalDraft.has(dk) ? S.goalDraft.get(dk).val : origStr;
      const dirty = curStr !== origStr;
      const gTip = lab + '|' + afLabel + ': ' + (curStr || '-') + (origStr && dirty ? ' (was ' + origStr + ')' : '') + (refBadge ? '|' + refTitle + ': ' + refBadge.slice(1) : '');
      return '<td class="c gedit-cell ' + (curStr ? lvCls(Number(curStr)) : 'nv') + (c.sub ? ' sbc' : '') + (dirty ? ' gdirty' : '') + '" data-tip="' + esc(gTip) + '">' +
        '<select class="gedit-sel" data-ge-code="' + esc(e.code) + '" data-ge-f="' + esc(fKey) + '" data-ge-orig="' + origStr + '" aria-label="' + esc(afLabel + ' for ' + lab) + '">' +
        '<option value="">-</option>' + [1, 2, 3, 4, 5].map(n => '<option value="' + n + '"' + (curStr === String(n) ? ' selected' : '') + '>' + n + '</option>').join('') +
        '</select>' + (refBadge ? '<small class="gref" title="' + esc(refTitle) + '">' + esc(refBadge) + '</small>' : '') + '</td>';
    }
    const diff = valShown != null && g != null ? valShown - g : null;
    const gMark = S.showGoal && diff != null
      ? (diff < 0 ? ' <span class="gmk gb">\u25BC</span>' : diff > 0 ? ' <span class="gmk ga">\u25B2</span>' : ' <span class="gmk gm">\u2713</span>')
      : '';
    const tipParts = [lab];
    if (valShown != null) {
      const def = levelDefSummary(c.code, c.sub ? c.id : null, valShown);
      tipParts.push(srcLabel + ': ' + valShown + (def && def.title ? ' \u2014 ' + def.title : ''));
      if (def && def.body) tipParts.push(def.body + (def.source === 'Default scale' && def.evidence ? ' (Evidence: ' + def.evidence + ')' : ''));
    } else {
      tipParts.push('Not yet approved' + (e && e.provisional && !S.showProg ? ' (enable "Include Self / Rev." to preview)' : ''));
    }
    if (g != null) {
      tipParts.push('Personal goal: ' + g + (diff == null ? ' (not yet rated)' : diff < 0 ? ' (' + diff + ', below goal)' : diff > 0 ? ' (+' + diff + ', above goal)' : ' (met goal)'));
    }
    if (fld) tipParts.push('Click to view details & definitions or propose a change');
    const tip = tipParts.join('|');
    const attr = fld ? ceAttr(e.code, fld, lab, v == null ? '' : v, tip) : ' data-tip="' + esc(tip) + '"';
    if (valShown == null) {
      const inner = S.showGoal && g != null ? '<span class="gonly">G' + g + '</span>' : '-';
      return '<td class="nv' + (c.sub ? ' sbc' : '') + (fld ? ' ce' : '') + '"' + attr + '>' + inner + '</td>';
    }
    const tgt = (secTargets && secTargets[c.code] != null) ? secTargets[c.code] : (d.targets && d.targets[c.code]);
    const pv = e ? (c.sub ? (e.prevSubLevels || {})[c.id] : (e.prevLevels || {})[c.code]) : null;
    const ht = heatTile(valShown, String(valShown), tgt, pv);
    const tipFinal = ht.tipExtra && !tipParts.some(p => p.startsWith('Target:') || p.startsWith('vs ')) ? tipParts.concat([ht.tipExtra]).join('|') : tip;
    const attrFinal = fld ? ceAttr(e.code, fld, lab, v == null ? '' : v, tipFinal) : ' data-tip="' + esc(tipFinal) + '"';
    const spotCls = S.heatSpot != null && S.heatSpot === ht.hl ? ' spot-on' : '';
    const tileHtml = '<span class="htile ' + ht.cls + spotCls + '" data-hl="' + ht.hl + '">' + ht.inner + (srcTag ? '<sup class="ptag">' + srcTag + '</sup>' : '') + gMark + '</span>';
    return '<td class="c' + (isProv ? ' prov' : '') + (c.sub ? ' sbc' : '') + (fld ? ' ce' : '') + '"' + attrFinal + (!c.sub && f.lte !== '' && valShown <= Number(f.lte) ? ' style="outline:2px solid #e11d48;outline-offset:-2px"' : '') + '>' + tileHtml + '</td>';
  };
  const secTgtMap = Object.fromEntries(d.sections.map(s => [s.section, s.skillTargets || d.targets]));
  const engRow = (e, grp, secTargets) => '<tr class="go' + (grp ? ' sub' : '') + '" data-eng="' + esc(e.code) + '"><td class="l">' + engAv(e.name) + esc(e.name) + '</td><td>' + esc(e.section) + '</td><td class="l">' + esc(e.manager) + '</td><td class="ce"' + ceAttr(e.code, 'exp_years', e.name + ' / Experience (years)', e.exp == null ? '' : e.exp) + '>' + expBadge(e.exp) + '</td><td class="l">' + esc(e.email) + '</td>' + progCell(e.avg) + '<td>' + pill(e.dstatus || e.status, e) + dueNote(e) + '</td>' + goalSummaryTd(e) +
    cols.map(c => bcell(c.sub ? (e.subLevels || {})[c.id] : e.levels[c.code], c, e, secTargets || secTgtMap[e.section] || d.targets)).join('') + ldTd(e, 'plan', sk, sm) + ldTd(e, 'actual', sk, sm) + '</tr>';
  const draw = () => {
    const editingGoals = isEditing();
    goalMemo = new Map();
    const flat = S.emode === 'flat';
    let body = '', shown = 0;
    let lastDept = null;
    if (flat) {
      let list = allEngineers.filter(pass);
      const k = S.esort.k || 'avg', dir = S.esort.k ? S.esort.dir : 1;
      list = list.slice().sort(sorter(k, dir)); shown = list.length;
      body = list.map(e => engRow(e, false)).join('');
    } else {
      d.sections.forEach(s => {
        if (s.department !== lastDept) { lastDept = s.department; const ds = d.sections.filter(x => x.department === s.department); const dengs = ds.flatMap(x => x.engineers); const dx = (d.departments || []).find(z => z.department === s.department) || { total: 0, approved: 0, avg: null, skills: {}, subs: {} }; body += '<tr class="dhead"><td class="l">' + secAv(s.department, 'dept') + '<b>Department ' + esc(s.department) + '</b></td><td>' + ds.length + ' sec.</td><td></td><td>' + expAvg(dengs) + '</td><td class="l chipcell">' + chips(dengs) + '</td>' + progCell(dx.avg) + apprCell(dx.approved, dx.total) + groupGoalTd(dengs) + avgCells(dx) + '<td></td><td></td></tr>'; }
        const open = S.exp.has(s.section), list = (S.esort.k ? s.engineers.slice().sort(sorter(S.esort.k, S.esort.dir)) : s.engineers).filter(pass);
        body += '<tr class="sec" data-tog="' + esc(s.section) + '" style="cursor:pointer"><td class="l"><span class="tg">' + (open ? '&#9662;' : '&#9656;') + '</span>' + secAv(s.name || s.section, 'sec') + 'Section ' + esc(s.section) + '</td><td>' + esc(s.section) + '</td><td class="l">' + esc(s.manager) + '</td><td>' + expAvg(s.engineers) + '</td><td class="l chipcell">' + chips(s.engineers) + '</td>' + progCell(s.avg) + apprCell(s.approved, s.total) + groupGoalTd(s.engineers) + avgCells(s) + '<td></td><td></td></tr>';
        if (open) { list.forEach(e => { body += engRow(e, true, s.skillTargets); }); shown += list.length; }
      });
    }
    const dp = d.department;
    engExportCtx = { d, pass, engGoalStats, sk, sm };
    body += '<tr class="tot"><td class="l">' + secAv('ALL', 'tot') + 'DEPARTMENT</td><td>All</td><td></td><td>' + expAvg(allEngineers) + '</td><td class="l chipcell">' + chips(allEngineers) + '</td>' + progCell(dp.avg) + apprCell(dp.approved, dp.total) + groupGoalTd(allEngineers) + avgCells(dp) + '<td></td><td></td></tr>';
    const mode2 = (id, l) => '<button class="' + (S.emode === id ? 'on' : '') + '" data-emode="' + id + '">' + l + '</button>';
    const goalLeg = '<div class="legend gleg"><span><b class="gmk gb">\u25BC</b> Below personal goal</span><span><b class="gmk gm">\u2713</b> Met goal</span><span><b class="gmk ga">\u25B2</b> Above goal</span><span><span class="gonly">G3</span> Goal set (not yet rated)</span><span><span class="provtag-leg">3<sup>S</sup> / 3<sup>R</sup> / 3<sup>F</sup></span> Provisional Self / Reviewer / Draft Final (dashed, not yet approved)</span></div>';
    const skWithSubs = sk.filter(c => (sm[c] || []).length > 0);
    const allSubExp = skWithSubs.length > 0 && skWithSubs.every(c => S.colExp.has(c));
    $('#view').innerHTML = '<h2 class="pg">Engineers - skill levels</h2><p class="lead">One list of all engineers: group it by section (click a section to expand it on this page) or show it flat. Click an engineer to open the detail panel, a column to sort, and the arrow on a skill column to expand it into sub-skills. Hover any skill cell for its level definition and personal goal comparison. Showing ' + (flat ? shown + ' of ' + total + ' engineers' : shown + ' expanded engineers (' + total + ' in total)') + '.</p>' +
      tabs(flat ? 'flat' : 'section') + (f.q && QL[f.q] ? '<div class="qchip">Showing: <b>' + esc(QL[f.q]) + '</b> <button class="linkbtn" id="qClear">Clear</button></div>' : '') +
      '<div class="flt">' + (M.departments && M.departments.length > 1 ? '<label>Department ' + opt('eDept', M.departments, f.department) + '</label>' : '') + '<label>Section ' + opt('eSec', M.sections, f.section) + '</label><label>Manager ' + opt('eMgr', M.managers, f.manager) + '</label><label>Status <select id="eSt"><option value="All">All</option>' + DORDER.map(s => '<option value="' + s + '" ' + (f.status === s ? 'selected' : '') + '>' + STAT[s] + '</option>').join('') + '</select></label>' +
      '<label>vs Goal <select id="eGoal"><option value="All"' + (!f.goal || f.goal === 'All' ? ' selected' : '') + '>All</option><option value="below"' + (f.goal === 'below' ? ' selected' : '') + '>Any below goal</option><option value="met"' + (f.goal === 'met' ? ' selected' : '') + '>All met / above</option><option value="none"' + (f.goal === 'none' ? ' selected' : '') + '>No goal / not rated</option></select></label>' +
      '<label>Skill level &le; <input id="eLte" value="' + esc(f.lte) + '"></label><label>Experience &ge; <input id="eExp" value="' + esc(f.expMin) + '"></label></div>' +
      '<div class="tabs">' + (flat ? '' : '<button class="btn" id="coAll">Collapse all</button><button class="btn" id="exAll">Expand all</button>') +
      (skWithSubs.length ? '<button type="button" class="btn" id="btnToggleSubs">' + (allSubExp ? 'Hide' : 'Show') + ' sub-skills</button>' : '') +
      '<label class="togpill"><input type="checkbox" id="tShowGoal"' + (S.showGoal ? ' checked' : '') + '> vs Personal goal</label>' +
      '<label class="togpill"><input type="checkbox" id="tShowProg"' + (S.showProg ? ' checked' : '') + '> Include Self / Rev.</label>' +
      (canEditGoals ? '<button type="button" class="btn' + (editingGoals ? ' pri' : '') + '" id="btnEditGoals" title="Edit Personal goal, Self-eval, Reviewer, or Final inline in this table (Admin)">&#9998; ' + (editingGoals ? 'Editing (Admin)' : 'Admin edit') + '</button>' : '') +
      '<span class="sp"></span>' +
      '<span class="sg hmode" title="Heatmap cell color mode"><button type="button" class="' + ((S.heatMode || 'level') === 'level' ? 'on' : '') + '" data-hmode="level">Level</button><button type="button" class="' + (S.heatMode === 'target' ? 'on' : '') + '" data-hmode="target">vs Target</button><button type="button" class="' + (S.heatMode === 'yoy' ? 'on' : '') + '" data-hmode="yoy">YoY &Delta;</button></span>' +
      '<a class="btn blue" href="#requests">Request edit</a></div>' +
      (editingGoals ? '<div id="goalSaveBar" class="gedit-bar"></div>' : '') +
      '<div class="tblw"><table class="' + (S.heatSpot != null ? 'has-spot' : '') + '"><thead><tr>' + th('Name', 'name', 'l') + th('Sec.', 'sec') + th('Manager', 'mgr', 'l') + th('Exp', 'exp') + '<th class="l">Email</th>' + th('Avg', 'avg') + th('Status', 'status') + th('vs Goal', 'goal') + cols.map(hcell).join('') + '<th class="l">L&amp;D plan</th><th class="l">L&amp;D actual</th></tr></thead><tbody>' + body + '</tbody></table></div>' + (() => {
        const hm = S.heatMode || 'level';
        let items;
        if (hm === 'target') items = [['above', '#34d399', 'Above target'], ['met', '#bbf7d0', 'Met target'], ['warn', '#fed7aa', 'Slightly below'], ['bad', '#fecdd3', 'Gap \u2265 1']];
        else if (hm === 'yoy') items = [['up', '#bbf7d0', 'Improved (+)'], ['flat', '#e2e8f0', 'Unchanged (0)'], ['down', '#fecdd3', 'Decreased (-)'], ['new', '#e0f2fe', 'New / no prev']];
        else items = [5, 4, 3, 2, 1].map(l => { const sc = (M.scale || []).find(x => x.level === l) || {}; return [String(l), LC[l], l + ' ' + (sc.name || '')]; });
        return '<div class="legend hleg">' + items.map(([k, bg, lbl]) => '<button type="button" class="hleg-item' + (S.heatSpot === k ? ' on' : '') + '" data-hspot="' + esc(k) + '" title="Click to spotlight matching cells"><i style="background:' + bg + '"></i>' + esc(lbl) + '</button>').join('') +
          (S.heatSpot != null ? '<button type="button" class="linkbtn" data-hspot-clear="1">Reset highlight</button>' : '<small class="nv" style="margin-left:4px">Click a legend pill to spotlight</small>') + '</div>';
      })() + goalLeg;
    const bind = (id, key) => { const el = $(id); if (el) el.addEventListener('change', ev => { f[key] = ev.target.value.trim(); draw(); }); };
    bind('#eDept', 'department'); bind('#eSec', 'section'); bind('#eMgr', 'manager'); bind('#eSt', 'status'); bind('#eGoal', 'goal'); bind('#eLte', 'lte'); bind('#eExp', 'expMin');
    if ($('#tShowGoal')) $('#tShowGoal').addEventListener('change', ev => { S.showGoal = ev.target.checked; draw(); });
    if ($('#tShowProg')) $('#tShowProg').addEventListener('change', ev => { S.showProg = ev.target.checked; draw(); });
    const renderGoalBar = () => {
      const bar = $('#goalSaveBar'); if (!bar) return;
      const oldReasonEl = $('#goalBatchReason');
      const reasonVal = oldReasonEl ? oldReasonEl.value : (sessionStorage.getItem('sd_direct_reason') || 'Admin inline table edit');
      const AE_MODES = [
        { id: 'goal', label: 'Personal goal' },
        { id: 'self', label: 'Self-eval' },
        { id: 'reviewer', label: 'Reviewer' },
        { id: 'final', label: 'Final' },
      ];
      const cntByField = { goal: 0, self: 0, reviewer: 0, final: 0 };
      for (const x of S.goalDraft.values()) {
        const pfx = String(x.field || '').split('_')[0];
        if (pfx in cntByField) cntByField[pfx]++;
      }
      const modeSeg = '<span class="pl-seg soft">' + AE_MODES.map(m =>
        '<button type="button" data-aef="' + m.id + '" class="' + ((S.adminEditField || 'goal') === m.id ? 'on' : '') + '">' + m.label + (cntByField[m.id] ? ' (' + cntByField[m.id] + ')' : '') + '</button>'
      ).join('') + '</span>';
      const n = S.goalDraft.size;
      const hasFinalDraft = cntByField.final > 0;
      const showApproveChk = !!(cyObj && cyObj.state === 'Open' && ((S.adminEditField || 'goal') === 'final' || hasFinalDraft));
      const approveChk = showApproveChk
        ? '<label class="gedit-chk" title="When saving Final edits, automatically set those engineers to Approved so their ratings become official"><input type="checkbox" id="chkApproveEdited"' + (S.adminApproveOnSave ? ' checked' : '') + '> Also mark edited engineers Approved</label>'
        : '';
      if (!n) {
        bar.innerHTML = '<b>Admin edit:</b> ' + modeSeg + approveChk + '<span class="sp"></span><button type="button" class="btn" id="btnExitGoals">Done</button>';
      } else {
        bar.innerHTML = '<b>Admin edit:</b> ' + modeSeg + '<span><b>' + n + ' unsaved</b></span>' + approveChk + '<input type="text" id="goalBatchReason" class="gedit-reason" placeholder="Reason for audit log" value="' + esc(reasonVal) + '"><button type="button" class="btn pri" id="btnSaveGoals">Save ' + n + ' change' + (n > 1 ? 's' : '') + '</button><button type="button" class="btn" id="btnDiscardGoals">Discard</button><button type="button" class="btn" id="btnExitGoals">Done</button>';
      }
      bar.querySelectorAll('[data-aef]').forEach(b => {
        b.onclick = () => { S.adminEditField = b.dataset.aef; draw(); };
      });
      if ($('#chkApproveEdited')) $('#chkApproveEdited').onchange = ev => { S.adminApproveOnSave = ev.target.checked; };
      if ($('#btnExitGoals')) $('#btnExitGoals').onclick = async () => {
        if (S.goalDraft.size && !(await mConfirm('Discard unsaved edits?', 'You have ' + S.goalDraft.size + ' unsaved change(s). Discard them and exit edit mode?', 'Discard'))) return;
        S.goalDraft.clear(); S.editGoals = false; draw();
      };
      if ($('#btnDiscardGoals')) $('#btnDiscardGoals').onclick = () => { S.goalDraft.clear(); draw(); };
      if ($('#btnSaveGoals')) $('#btnSaveGoals').onclick = async () => {
        const rEl = $('#goalBatchReason');
        const reason = rEl ? rEl.value.trim() : '';
        if (!reason) { note('Please enter a reason for the audit log', false); if (rEl) rEl.focus(); return; }
        const btn = $('#btnSaveGoals'); btn.disabled = true; btn.textContent = 'Saving...';
        const edits = [...S.goalDraft.values()].map(x => ({ code: x.code, field: x.field, newValue: x.val === '' ? 0 : Number(x.val) }));
        const approveEdited = !!(cyObj && cyObj.state === 'Open' && S.adminApproveOnSave && hasFinalDraft);
        try {
          const res = await post('/api/admin/direct-edit-batch', { year: S.year, reason, edits, approveEdited });
          sessionStorage.setItem('sd_direct_reason', reason);
          S.goalDraft.clear();
          note('Saved ' + res.changed + ' change(s)' + (res.approved ? ', ' + res.approved + ' approved' : '') + (res.unchanged ? ', ' + res.unchanged + ' unchanged' : '') + (res.skipped && res.skipped.length ? ', ' + res.skipped.length + ' skipped' : ''), true);
          if (typeof reroute === 'function') await reroute(); else await pageEngineers(mode, focus);
        } catch (err) {
          btn.disabled = false; btn.textContent = 'Save ' + edits.length + ' change' + (edits.length > 1 ? 's' : '');
          note(err.message, false);
        }
      };
    };
    if ($('#btnToggleSubs')) $('#btnToggleSubs').onclick = () => {
      if (allSubExp) skWithSubs.forEach(c => S.colExp.delete(c));
      else skWithSubs.forEach(c => S.colExp.add(c));
      pageEngineers(mode, focus);
    };
    if ($('#btnEditGoals')) $('#btnEditGoals').onclick = async () => {
      if (S.editGoals && S.goalDraft.size && !(await mConfirm('Discard unsaved edits?', 'You have ' + S.goalDraft.size + ' unsaved change(s). Discard them and exit edit mode?', 'Discard'))) return;
      if (S.editGoals) S.goalDraft.clear();
      S.editGoals = !S.editGoals;
      draw();
    };
    if (editingGoals) {
      renderGoalBar();
      document.querySelectorAll('.gedit-cell, .gedit-calc').forEach(td => td.addEventListener('click', ev => ev.stopPropagation()));
      document.querySelectorAll('.gedit-sel').forEach(sel => sel.addEventListener('change', ev => {
        ev.stopPropagation();
        const code = sel.dataset.geCode, field = sel.dataset.geF, orig = sel.dataset.geOrig, val = sel.value;
        const dk = code + '|' + field;
        if (val === orig) S.goalDraft.delete(dk);
        else S.goalDraft.set(dk, { code, field, orig, val });
        const td = sel.closest('td');
        if (td) {
          td.classList.remove('l1', 'l2', 'l3', 'l4', 'l5', 'nv');
          td.classList.add(val ? lvCls(Number(val)) : 'nv');
          td.classList.toggle('gdirty', val !== orig);
        }
        renderGoalBar();
      }));
    }
    if ($('#qClear')) $('#qClear').onclick = () => { f.q = ''; draw(); };
    document.querySelectorAll('[data-hmode]').forEach(el => el.addEventListener('click', () => { S.heatMode = el.dataset.hmode; S.heatSpot = null; draw(); }));
    document.querySelectorAll('[data-hspot]').forEach(el => el.addEventListener('click', () => {
      const k = el.dataset.hspot;
      S.heatSpot = S.heatSpot === k ? null : k;
      draw();
    }));
    const clrSpot = document.querySelector('[data-hspot-clear]');
    if (clrSpot) clrSpot.onclick = () => { S.heatSpot = null; draw(); };
    // Row + column crosshair hover highlight
    const hTbl = document.querySelector('#view .tblw table');
    if (hTbl) {
      let curCol = -1;
      const clearCol = () => { if (curCol >= 0) { hTbl.querySelectorAll('.col-hl').forEach(x => x.classList.remove('col-hl')); curCol = -1; } };
      hTbl.addEventListener('mouseover', ev => {
        const td = ev.target.closest('td.c, td.nv');
        if (!td || !hTbl.contains(td)) { clearCol(); return; }
        const ci = td.cellIndex;
        if (ci === curCol) return;
        clearCol(); curCol = ci;
        const ths = hTbl.querySelectorAll('thead tr:first-child th');
        if (ths[ci]) ths[ci].classList.add('col-hl');
        hTbl.querySelectorAll('tbody tr').forEach(tr => { if (tr.children[ci]) tr.children[ci].classList.add('col-hl'); });
      });
      hTbl.addEventListener('mouseleave', clearCol);
    }
    document.querySelectorAll('[data-emode]').forEach(el => el.addEventListener('click', () => { S.emode = el.dataset.emode; draw(); }));
    document.querySelectorAll('[data-tog]').forEach(el => el.addEventListener('click', () => { const s = el.dataset.tog, opening = !S.exp.has(s), out = opening ? null : sectionRows(el); S.exp.has(s) ? S.exp.delete(s) : S.exp.add(s); smoothDraw(draw, out, '[data-tog="' + s + '"]'); }));
    document.querySelectorAll('th[data-esort]').forEach(el => el.addEventListener('click', ev => { if (ev.target.closest('.cx') || ev.target.closest('.fl')) return; const k = el.dataset.esort; S.esort = { k, dir: S.esort.k === k ? -S.esort.dir : 1 }; draw(); }));
    if ($('#exAll')) { $('#exAll').onclick = () => { d.sections.forEach(s => S.exp.add(s.section)); smoothDraw(draw, null, null, true); }; $('#coAll').onclick = () => { S.exp.clear(); smoothDraw(draw, [...document.querySelectorAll('.tblw tr.sub, .tblw tr.subrow')]); }; }
  };
  draw();
}
async function pageByEngineer() { return pageEngineers('flat'); }
async function pageHeatmap(focus) { return pageEngineers('group', focus); }

// ---------- engineer panel (side drawer): Detail and History tabs; replaces the engineer and history pages ----------
let drCode = null, drData = null, drHist = null, drView = 'detail';
S.dExp = new Set();
{ const q1 = new URLSearchParams(location.search).get('dx'); if (q1) q1.split(',').forEach(x => S.dExp.add(x)); }
function drDetailBody(d) {
  const e = d.engineer;
  const yrs = vs => vs.map((v, i) => '<span class="yc ' + lvCls(v) + '" data-tip="' + d.years[i] + '|' + (v == null ? 'not approved' : 'Final ' + v) + '">' + (v == null ? '-' : v) + '</span>').join('');
  const gapc = g => '<td class="' + (g != null && Math.abs(g) >= 1 ? 'gapc' : '') + '">' + (g == null ? '-' : (g > 0 ? '+' : '') + g) + '</td>';
  const drLvCell = (v, code, subId, stageLbl) => {
    if (v == null) return '<td class="nv">-</td>';
    const def = levelDefSummary(code, subId, v);
    const tip = stageLbl + ': ' + v + (def && def.title ? ' \u2014 ' + def.title : '') + (def && def.body ? '|' + def.body : '') + (def && def.source === 'Default scale' && def.evidence ? '|Evidence: ' + def.evidence : '');
    return '<td class="c ' + lvCls(v) + '" data-tip="' + esc(tip) + '">' + v + '</td>';
  };
  const vsGoalTd = (obj, goal) => {
    if (goal == null) return '<td class="nv">-</td>';
    const approved = e.status === 'Approved';
    let v = null, tag = '';
    if (approved && obj.final != null) { v = obj.final; }
    else if (!approved && obj.draftFinal != null) { v = obj.draftFinal; tag = ' (Draft)'; }
    else if (e.status === 'Reviewed' && obj.reviewer != null) { v = obj.reviewer; tag = ' (Rev.)'; }
    else if ((e.status === 'SelfEvaluated' || e.status === 'Reviewed') && obj.self != null) { v = obj.self; tag = ' (Self)'; }
    if (v == null) return '<td class="nv" data-tip="Goal set, waiting for rating">-</td>';
    const diff = v - goal;
    if (diff < 0) return '<td><span class="gsum gbelow">Below (' + diff + ')' + tag + '</span></td>';
    if (diff > 0) return '<td><span class="gsum gabove">Above (+' + diff + ')' + tag + '</span></td>';
    return '<td><span class="gsum gmet">Met' + tag + '</span></td>';
  };
  const isAdm = !!M && (M.me.roles || [M.me.role]).includes('Admin');
  const cyObj = M && M.years ? M.years.find(y => String(y.year) === String(d.year)) : null;
  const canAdmGoal = isAdm && (!cyObj || cyObj.state !== 'Planned');
  let body = '', ld = '';
  d.skills.forEach(s => {
    const subs = s.subs || [], open = S.dExp.has(s.code) && subs.length > 0;
    const noteLines = [
      s.reviewerNote ? ['Reviewer', s.reviewerNote] : null,
      s.finalNote ? ['Approver', s.finalNote] : null,
    ].filter(Boolean);
    const noteTip = noteLines.length ? noteLines.map(x => x[0] + ': ' + x[1]).join('|') : '';
    const noteMk = noteLines.length ? '<span class="notemk" data-tip="' + esc(s.name + ' \u2014 Reviewer / Approver notes|' + noteTip) + '" title="Has reviewer/approver comments">&#128221;</span>' : '';
    const finShown = s.final != null ? s.final : s.draftFinal;
    const finProv = s.final == null && s.draftFinal != null;
    const finDef = finShown != null ? levelDefSummary(s.code, null, finShown) : null;
    const finTip = finShown != null ? (e.name + ' / ' + s.name + '|' + (finProv ? 'Draft Final (unapproved): ' : 'Final: ') + finShown + (finDef && finDef.title ? ' \u2014 ' + finDef.title : '') + (finDef && finDef.body ? '|' + finDef.body : '') + (finProv ? '|Approve in Assessment form to make official' : '|Click to view definitions or propose a change')) : '';
    const finTd = subs.length
      ? (finProv
        ? '<td class="c ' + lvCls(finShown) + ' prov" data-tip="' + esc(finTip) + '">' + finShown + '<sup class="ptag">F</sup></td>'
        : drLvCell(s.final, s.code, null, 'Final'))
      : '<td class="' + (finShown == null ? 'nv' : 'c ' + lvCls(finShown) + (finProv ? ' prov' : '')) + ' ce"' + ceAttr(e.code, 'final_level:' + s.code, e.name + ' / ' + s.name, finShown == null ? '' : finShown, finTip || undefined) + '>' + (finShown == null ? '-' : finShown + (finProv ? '<sup class="ptag">F</sup>' : '')) + '</td>';
    const goalTd = !subs.length && canAdmGoal
      ? '<td class="c">' + (s.target == null ? '-' : s.target) + ' <button type="button" class="btn adg-btn" data-drg-code="' + esc(e.code) + '" data-drg-name="' + esc(e.name) + '" data-drg-year="' + esc(d.year) + '" data-drg-f="goal_level:' + esc(s.code) + '" data-drg-l="' + esc(s.name) + '" data-drg-v="' + (s.target == null ? '' : s.target) + '" data-drg-sk="' + esc(s.code) + '" title="Edit personal goal directly (Admin)">&#9998;</button></td>'
      : '<td' + (subs.length && canAdmGoal ? ' title="Calculated from sub-skills — click the arrow to expand and edit sub-skill goals"' : '') + '>' + (s.target == null ? '-' : s.target) + '</td>';
    body += '<tr class="dr-sk' + (open ? ' sec' : '') + '"><td class="l">' + (subs.length ? '<span class="tg" data-dx="' + esc(s.code) + '" style="cursor:pointer">' + (open ? '&#9662;' : '&#9656;') + '</span>' : '') + esc(s.name) + noteMk + '</td>' + drLvCell(s.self, s.code, null, 'Self') + drLvCell(s.reviewer, s.code, null, 'Reviewer') + finTd + gapc(s.gap) + goalTd + vsGoalTd(s, s.target) + '<td>' + yrs(s.byYear) + '</td></tr>';
    if (open) subs.forEach(b => {
      const g = b.self != null && b.reviewer != null ? b.reviewer - b.self : null;
      const bFinShown = b.final != null ? b.final : b.draftFinal;
      const bFinProv = b.final == null && b.draftFinal != null;
      const bFinDef = bFinShown != null ? levelDefSummary(s.code, b.id, bFinShown) : null;
      const bFinTip = bFinShown != null ? (e.name + ' / ' + s.name + ' / ' + b.name + '|' + (bFinProv ? 'Draft Final (unapproved): ' : 'Final: ') + bFinShown + (bFinDef && bFinDef.title ? ' \u2014 ' + bFinDef.title : '') + (bFinDef && bFinDef.body ? '|' + bFinDef.body : '') + (bFinProv ? '|Approve in Assessment form to make official' : '|Click to view definitions or propose a change')) : '';
      const bFinTd = '<td class="' + (bFinShown == null ? 'nv' : 'c ' + lvCls(bFinShown) + (bFinProv ? ' prov' : '')) + ' ce"' + ceAttr(e.code, 'final_sub:' + b.id, e.name + ' / ' + s.name + ' / ' + b.name, bFinShown == null ? '' : bFinShown, bFinTip || undefined) + '>' + (bFinShown == null ? '-' : bFinShown + (bFinProv ? '<sup class="ptag">F</sup>' : '')) + '</td>';
      const bGoalTd = canAdmGoal
        ? '<td class="c">' + (b.goal == null ? '-' : b.goal) + ' <button type="button" class="btn adg-btn" data-drg-code="' + esc(e.code) + '" data-drg-name="' + esc(e.name) + '" data-drg-year="' + esc(d.year) + '" data-drg-f="goal_sub:' + b.id + '" data-drg-l="' + esc(s.code + ' / ' + b.name) + '" data-drg-v="' + (b.goal == null ? '' : b.goal) + '" data-drg-sk="' + esc(s.code) + '" data-drg-subid="' + b.id + '" data-drg-subname="' + esc(b.name) + '" title="Edit personal goal directly (Admin)">&#9998;</button></td>'
        : '<td>' + (b.goal == null ? '-' : b.goal) + '</td>';
      body += '<tr class="sub"><td class="l">' + esc(b.name) + ' <small class="nv">' + b.share + '%</small></td>' + drLvCell(b.self, s.code, b.id, 'Self') + drLvCell(b.reviewer, s.code, b.id, 'Reviewer') + bFinTd + gapc(g) + bGoalTd + vsGoalTd(b, b.goal) + '<td>' + yrs(b.byYear) + '</td></tr>';
    });
    const subLds = subs.filter(b => (b.ldPlan && b.ldPlan.trim()) || (b.ldActual && b.ldActual.trim()));
    ld += '<div class="dr-ld"><b>' + esc(s.name) + '</b><div><span>Plan</span> ' + ldSpan(e.code, e.name, s, 'plan') + '</div><div><span>Actual</span> ' + ldSpan(e.code, e.name, s, 'actual') + '</div>' +
      noteLines.map(x => '<div class="dr-note"><span>' + esc(x[0]) + '</span> ' + esc(x[1]) + '</div>').join('') +
      subLds.map(b => '<div class="dr-subld"><b>' + esc(b.name) + '</b> Plan: ' + ldSubSpan(e.code, e.name, s.code, b, 'plan') + ' &middot; Actual: ' + ldSubSpan(e.code, e.name, s.code, b, 'actual') + '</div>').join('') +
      '</div>';
  });
  return '<p class="lead">Self and reviewer levels are shown here only; the official level is Final (approved). Hover any level for its definition. Click the arrow on a skill for its sub-skills.</p>' +
    '<div class="tblw dr-t2"><table><thead><tr><th class="l">Skill</th><th>Self</th><th>Rev.</th><th>Final</th><th>Gap</th><th>Personal goal</th><th>vs Goal</th><th>Final ' + d.years[0] + '-' + d.years[d.years.length - 1] + '</th></tr></thead><tbody>' + body + '</tbody></table></div>' + levelLegend() +
    '<h3 class="dr-h3">Reviewer / Approver notes &amp; L&amp;D</h3>' + ld;
}
S.hYear = 'all';
function drHistLd(h) {
  const ys = h.years.map(String), sel = ys.includes(String(S.hYear)) ? String(S.hYear) : 'all';
  const pick = sel === 'all' ? h.years.map((y, i) => i).reverse() : [ys.indexOf(sel)];
  const rows = h.skills.map(s => {
    const items = pick.map(i => {
      const x = (s.ld || [])[i];
      if (sel === 'all' && !(x && (x.plan || x.actual))) return '';
      return '<div class="hist-ld"><span class="yc">' + esc(h.years[i]) + '</span><div><span>Plan</span> ' + esc((x && x.plan) || '-') + '</div><div><span>Actual</span> ' + esc((x && x.actual) || '-') + '</div></div>';
    }).join('');
    return items ? '<div class="dr-ld"><b>' + esc(s.name) + '</b>' + items + '</div>' : '';
  }).join('');
  const opts = '<option value="all"' + (sel === 'all' ? ' selected' : '') + '>All years</option>' + h.years.slice().reverse().map(y => '<option value="' + y + '"' + (String(y) === sel ? ' selected' : '') + '>' + y + '</option>').join('');
  return '<h3 class="dr-h3">Learning &amp; development <select class="hyear" data-hyear="1" title="Show the L&amp;D of one year, or of all years">' + opts + '</select></h3>' + (rows || '<p class="lead">No L&amp;D recorded for ' + (sel === 'all' ? 'these years' : sel) + '.</p>');
} function drHistBody(h) {
  let body = '';
  h.skills.forEach(s => {
    const subs = s.subs || [], open = S.dExp.has(s.code) && subs.length > 0;
    body += '<tr class="hr-sk' + (open ? ' sec' : '') + '"><td class="l">' + (subs.length ? '<span class="tg" data-dx="' + esc(s.code) + '" style="cursor:pointer">' + (open ? '&#9662;' : '&#9656;') + '</span>' : '') + esc(s.name) + '</td>' + s.values.map(v => cell(v)).join('') + '<td>' + delta(s.change) + '</td></tr>';
    if (open) subs.forEach(b => { body += '<tr class="sub"><td class="l">' + esc(b.name) + '</td>' + b.values.map(v => cell(v)).join('') + '<td>' + delta(b.change) + '</td></tr>'; });
  });
  return '<p class="lead">Approved final levels for all years up to ' + esc(S.year) + '. Click the arrow on a skill to expand it into sub-skills; scroll sideways for more years.</p>' +
    '<div class="tblw dr-t2 dr-hist"><table><thead><tr><th class="l">Skill</th>' + h.years.map(y => '<th>' + y + '</th>').join('') + '<th>&Delta; last</th></tr></thead><tbody>' + body +
    '<tr class="tot"><td class="l">AVG</td>' + h.avg.map(v => acell(v)).join('') + '<td>' + delta(h.avgChange) + '</td></tr></tbody></table></div>' + levelLegend() + drHistLd(h);
}
function profileVsGoal(e, obj, goal) {
  if (goal == null) return '';
  let v = null, tag = '';
  if (e.status === 'Approved' && obj.final != null) v = obj.final;
  else if (e.status !== 'Approved' && obj.draftFinal != null) { v = obj.draftFinal; tag = ' (Draft)'; }
  else if (e.status === 'Reviewed' && obj.reviewer != null) { v = obj.reviewer; tag = ' (Rev.)'; }
  else if ((e.status === 'SelfEvaluated' || e.status === 'Reviewed') && obj.self != null) { v = obj.self; tag = ' (Self)'; }
  if (v == null) return '';
  return vsGoalText(v, goal) + tag;
}
function profileNotes(s) {
  return [
    s.reviewerNote ? 'Reviewer: ' + s.reviewerNote : '',
    s.finalNote ? 'Approver: ' + s.finalNote : '',
  ].filter(Boolean).join('; ');
}
async function exportProfile(kind) {
  if (!drData || !drCode) return;
  const d = drData, e = d.engineer;
  let h = drHist;
  if (!h) {
    try { h = await api('/api/history/' + encodeURIComponent(drCode)); drHist = h; }
    catch (err) { h = null; }
  }
  const safe = String(e.name || e.code).replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_|_$/g, '') || e.code;
  const stLabel = STAT[e.dstatus || e.status] || e.status;
  let gBelow = 0, gMet = 0, gAbove = 0;
  d.skills.forEach(s => {
    const t = profileVsGoal(e, s, s.target);
    if (t.startsWith('Below')) gBelow++;
    else if (t.startsWith('Above')) gAbove++;
    else if (t.startsWith('Met')) gMet++;
  });
  const gSum = (gBelow + gMet + gAbove) ? (gBelow + ' below, ' + gMet + ' met, ' + gAbove + ' above') : 'No rated goals';
  if (kind === 'print') {
    let el = document.getElementById('printProfile');
    if (el) el.remove();
    el = document.createElement('div'); el.id = 'printProfile'; el.className = 'print-profile';
    const curRows = [];
    d.skills.forEach(s => {
      const hasSubs = (s.subs || []).length > 0;
      const vg = profileVsGoal(e, s, s.target);
      const nt = profileNotes(s);
      curRows.push('<tr' + (hasSubs ? ' class="sec"' : '') + '><td class="l">' + esc(s.name) + '</td><td class="l">' + (hasSubs ? '(Skill total)' : '') + '</td><td>' + (hasSubs ? '100%' : '') + '</td>' +
        '<td>' + (s.self == null ? '-' : s.self) + '</td><td>' + (s.reviewer == null ? '-' : s.reviewer) + '</td><td><b>' + (s.final == null ? '-' : s.final) + '</b></td>' +
        '<td>' + (s.gap == null ? '-' : (s.gap > 0 ? '+' : '') + s.gap) + '</td><td>' + (s.target == null ? '-' : s.target) + '</td><td>' + esc(vg || '-') + '</td>' +
        '<td class="l">' + esc(nt || '-') + '</td><td class="l">' + esc(s.ldPlan || '-') + '</td><td class="l">' + esc(s.ldActual || '-') + '</td></tr>');
      (s.subs || []).forEach(b => {
        const g = b.self != null && b.reviewer != null ? b.reviewer - b.self : null;
        const bvg = profileVsGoal(e, b, b.goal);
        curRows.push('<tr class="sub"><td class="l"></td><td class="l">' + esc(b.name) + '</td><td>' + b.share + '%</td>' +
          '<td>' + (b.self == null ? '-' : b.self) + '</td><td>' + (b.reviewer == null ? '-' : b.reviewer) + '</td><td>' + (b.final == null ? '-' : b.final) + '</td>' +
          '<td>' + (g == null ? '-' : (g > 0 ? '+' : '') + g) + '</td><td>' + (b.goal == null ? '-' : b.goal) + '</td><td>' + esc(bvg || '-') + '</td>' +
          '<td class="l"></td><td class="l">' + esc(b.ldPlan || '-') + '</td><td class="l">' + esc(b.ldActual || '-') + '</td></tr>');
      });
    });
    let histHtml = '';
    if (h) {
      const hRows = [];
      h.skills.forEach(s => {
        hRows.push('<tr class="sec"><td class="l">' + esc(s.name) + '</td>' + s.values.map(v => '<td>' + (v == null ? '-' : v) + '</td>').join('') + '<td>' + (s.change == null ? '-' : (s.change > 0 ? '+' : '') + s.change) + '</td></tr>');
        (s.subs || []).forEach(b => {
          hRows.push('<tr class="sub"><td class="l">' + esc(b.name) + '</td>' + b.values.map(v => '<td>' + (v == null ? '-' : v) + '</td>').join('') + '<td>' + (b.change == null ? '-' : (b.change > 0 ? '+' : '') + b.change) + '</td></tr>');
        });
      });
      hRows.push('<tr class="tot"><td class="l">AVG</td>' + h.avg.map(v => '<td>' + (v == null ? '-' : fmt(v)) + '</td>').join('') + '<td>' + (h.avgChange == null ? '-' : (h.avgChange > 0 ? '+' : '') + fmt(h.avgChange)) + '</td></tr>');
      histHtml = '<div class="pp-sec"><h2>Multi-Year History (Approved Finals)</h2><table class="pp-tbl"><thead><tr><th class="l">Skill / Sub-skill</th>' + h.years.map(y => '<th>' + y + '</th>').join('') + '<th>&Delta; last</th></tr></thead><tbody>' + hRows.join('') + '</tbody></table></div>';
    }
    el.innerHTML =
      '<div class="pp-head"><div class="pp-title"><h1>Engineer Skill Profile &mdash; ' + esc(e.name) + ' (' + esc(d.year) + ')</h1><span class="badge" style="background:' + (SCOL[e.dstatus || e.status] || '#475569') + '">' + esc(stLabel) + '</span></div>' +
      '<div class="pp-meta">' +
      '<div><b>Code</b>' + esc(e.code) + '</div><div><b>Email</b>' + esc(e.email || '-') + '</div><div><b>Department</b>' + esc(e.department || '-') + '</div><div><b>Section</b>' + esc(e.section || '-') + '</div>' +
      '<div><b>Manager</b>' + esc(e.manager || '-') + '</div><div><b>Reviewer</b>' + esc(e.reviewer || '-') + '</div><div><b>Approver</b>' + esc(e.approver || '-') + '</div><div><b>Experience</b>' + (e.exp == null ? '-' : e.exp + ' yrs') + '</div>' +
      '<div><b>Avg Final</b>' + fmt(d.avg) + ' / 5</div><div><b>Personal Goals</b>' + esc(gSum) + '</div><div><b>Cycle Year</b>' + esc(d.year) + '</div><div><b>Generated</b>' + esc(new Date().toLocaleDateString()) + '</div>' +
      '</div></div>' +
      '<div class="pp-sec"><h2>Cycle ' + esc(d.year) + ' Skills, Sub-skills, Notes &amp; L&amp;D</h2><table class="pp-tbl"><thead><tr><th class="l">Skill</th><th class="l">Sub-skill</th><th>Share</th><th>Self</th><th>Rev.</th><th>Final</th><th>Gap</th><th>Goal</th><th>vs Goal</th><th class="l">Reviewer / Approver notes</th><th class="l">L&amp;D Plan</th><th class="l">L&amp;D Actual</th></tr></thead><tbody>' + curRows.join('') + '</tbody></table></div>' +
      histHtml +
      '<div class="pp-foot">Skill Assessment Dashboard &middot; ' + esc(e.name) + ' (' + esc(e.code) + ')</div>';
    document.body.appendChild(el);
    document.body.classList.add('printing-profile');
    const cleanup = () => {
      document.body.classList.remove('printing-profile');
      const p = document.getElementById('printProfile'); if (p) p.remove();
      window.removeEventListener('afterprint', cleanup);
    };
    window.addEventListener('afterprint', cleanup);
    window.print();
    return;
  }
  const pRows = [
    ['Engineer Skill Profile', e.name],
    ['Code', e.code],
    ['Email', e.email || ''],
    ['Department', e.department || ''],
    ['Section', e.section || ''],
    ['Manager', e.manager || ''],
    ['Reviewer', e.reviewer || ''],
    ['Approver', e.approver || ''],
    ['Experience (yrs)', e.exp == null ? '' : e.exp],
    ['Cycle Year', d.year],
    ['Status', stLabel],
    ['Avg Final', d.avg == null ? '' : d.avg],
    ['Personal Goals', gSum],
    [],
    ['Skill', 'Sub-skill', 'Share %', 'Self', 'Reviewer', 'Final', 'Gap (Rev-Self)', 'Personal Goal', 'vs Goal', 'Reviewer / Approver notes', 'L&D Plan', 'L&D Actual'],
  ];
  d.skills.forEach(s => {
    const hasSubs = (s.subs || []).length > 0;
    pRows.push([s.name, hasSubs ? '(Skill total)' : '', hasSubs ? 100 : '', s.self == null ? '' : s.self, s.reviewer == null ? '' : s.reviewer, s.final == null ? '' : s.final, s.gap == null ? '' : s.gap, s.target == null ? '' : s.target, profileVsGoal(e, s, s.target), profileNotes(s), s.ldPlan || '', s.ldActual || '']);
    (s.subs || []).forEach(b => {
      const g = b.self != null && b.reviewer != null ? b.reviewer - b.self : null;
      pRows.push([s.name, b.name, b.share, b.self == null ? '' : b.self, b.reviewer == null ? '' : b.reviewer, b.final == null ? '' : b.final, g == null ? '' : g, b.goal == null ? '' : b.goal, profileVsGoal(e, b, b.goal), '', b.ldPlan || '', b.ldActual || '']);
    });
  });
  if (kind === 'csv') {
    dlBlob(new Blob(['\ufeff' + toCsv(pRows)], { type: 'text/csv' }), 'profile_' + safe + '_' + d.year + '.csv');
    return;
  }
  const kvIdx = Array.from({ length: 13 }, (_, i) => i);
  const sheets = [{
    name: 'Profile ' + d.year,
    title: 'Engineer Skill Profile — ' + e.name + ' (' + d.year + ')',
    subtitle: e.code + '  |  ' + (e.department || 'Default') + ' / ' + e.section + '  |  Exported ' + new Date().toLocaleDateString(),
    rows: pRows,
    kvRows: kvIdx,
    headerRows: [14],
    autoFilter: false,
  }];
  if (h) {
    const hRows = [['Skill', 'Sub-skill'].concat(h.years.map(String)).concat(['Change (last)'])];
    h.skills.forEach(s => {
      hRows.push([s.name, (s.subs || []).length ? '(Skill total)' : ''].concat(s.values.map(v => v == null ? '' : v)).concat([s.change == null ? '' : s.change]));
      (s.subs || []).forEach(b => {
        hRows.push([s.name, b.name].concat(b.values.map(v => v == null ? '' : v)).concat([b.change == null ? '' : b.change]));
      });
    });
    hRows.push(['AVG', ''].concat(h.avg.map(v => v == null ? '' : v)).concat([h.avgChange == null ? '' : h.avgChange]));
    const ldHdrIdx = hRows.length + 1;
    hRows.push([], ['Year', 'Skill', 'L&D Plan', 'L&D Actual']);
    h.skills.forEach(s => {
      (s.ld || []).forEach((x, i) => {
        if (x && (x.plan || x.actual)) hRows.push([h.years[i], s.name, x.plan || '', x.actual || '']);
      });
    });
    sheets.push({
      name: 'History',
      title: 'Multi-Year History — ' + e.name,
      subtitle: 'Approved final levels across ' + h.years.join(', '),
      rows: hRows,
      headerRows: [0, ldHdrIdx],
      autoFilter: false,
    });
  }
  dlBlob(XL.blobSheets(sheets), 'profile_' + safe + '_' + d.year + '.xlsx');
}
function drawerHtml() {
  const d = drData, e = d.engineer;
  const isAdmDr = !!M && (M.me.roles || [M.me.role]).includes('Admin');
  const cyDr = M && M.years ? M.years.find(y => String(y.year) === String(d.year)) : null;
  const canAdmAllDr = isAdmDr && (!cyDr || cyDr.state !== 'Planned');
  const body = drView === 'history' ? (drHist ? drHistBody(drHist) : '<p class="lead">Loading...</p>') : drDetailBody(d);
  return '<div class="dr-h"><div><b class="dr-t">' + esc(e.name) + '</b> ' + pill(e.dstatus || e.status, e) + '<div class="dr-s">' + esc(e.email) + ' &middot; ' + esc(e.manager) + ' &middot; ' + (e.exp == null ? '-' : e.exp) + ' yrs &middot; Section ' + esc(e.section) + '</div></div><button class="btn" data-dclose="1">&times; Close</button></div>' +
    '<div class="dr-b"><div class="sumbar"><b>Avg final ' + fmt(d.avg) + '</b> &middot; ' + esc(STAT[e.status]) + ' &middot; target = next-cycle target per skill, set by Admin</div>' +
    '<div class="tabs"><button class="tab' + (drView === 'detail' ? ' on' : '') + '" data-dview="detail">Detail</button><button class="tab' + (drView === 'history' ? ' on' : '') + '" data-dview="history">History</button><a class="tab" href="#form/' + esc(e.code) + '">Assessment form</a>' +
    (canAdmAllDr ? '<button type="button" class="btn" data-dr-admall="' + esc(e.code) + '" title="Open Assessment form with all columns unlocked (Self, Reviewer, Final, Goal, Notes, L&amp;D, Status)">&#9998; Edit all (Admin)</button>' : '') +
    '<span class="sp"></span>' +
    '<button type="button" class="btn" data-pexp="xlsx" title="Download 2-sheet Excel profile (Current cycle + History)">Excel</button>' +
    '<button type="button" class="btn" data-pexp="csv" title="Download CSV of current cycle skills &amp; sub-skills">CSV</button>' +
    '<button type="button" class="btn" data-pexp="print" title="Print or Save as PDF (clean engineer profile)">PDF / Print</button></div>' +
    body + '</div>';
}
async function openDrawer(code, pre, view) {
  const el = $('#drawer'); drCode = code; drView = view || 'detail'; drHist = null; el.hidden = false;
  try {
    drData = pre || await api('/api/engineer/' + encodeURIComponent(code));
    if (drView === 'history') drHist = await api('/api/history/' + encodeURIComponent(code));
  } catch (err) { el.innerHTML = '<div class="dr-h"><b>Cannot open</b><button class="btn" data-dclose="1">Close</button></div><p class="lead" style="padding:14px">' + esc(err.message) + '</p>'; return; }
  el.innerHTML = drawerHtml();
}
async function setDView(v) {
  drView = v;
  if (v === 'history' && !drHist && drCode) { try { drHist = await api('/api/history/' + encodeURIComponent(drCode)); } catch (err) { drView = 'detail'; } }
  if (drData) $('#drawer').innerHTML = drawerHtml();
}
function closeDrawer() { drCode = null; drData = null; drHist = null; const el = $('#drawer'); if (el) { el.hidden = true; el.innerHTML = ''; } }
document.addEventListener('click', e => {
  const t = e.target; if (!t || !t.closest) return;
  if (t.closest('[data-pexp]')) { exportProfile(t.closest('[data-pexp]').dataset.pexp); return; }
  if (t.closest('[data-dclose]')) { closeDrawer(); if (/^#(engineer|history)\//.test(location.hash)) location.hash = '#heatmap'; return; }
  const v = t.closest('[data-dview]'); if (v) { setDView(v.dataset.dview); return; }
  const x = t.closest('[data-dx]');
  if (x) { const c = x.dataset.dx; S.dExp.has(c) ? S.dExp.delete(c) : S.dExp.add(c); if (drData) $('#drawer').innerHTML = drawerHtml(); return; }
  const drg = t.closest('[data-drg-f]');
  if (drg) {
    e.stopPropagation();
    if (typeof editAdminGoalDialog === 'function') {
      editAdminGoalDialog({
        code: drg.dataset.drgCode,
        name: drg.dataset.drgName,
        year: Number(drg.dataset.drgYear || S.year),
        field: drg.dataset.drgF,
        label: drg.dataset.drgL,
        oldV: drg.dataset.drgV,
        skill: drg.dataset.drgSk || null,
        subId: drg.dataset.drgSubid ? Number(drg.dataset.drgSubid) : null,
        subName: drg.dataset.drgSubname || null,
      });
    }
    return;
  }
  if (t.closest('.ldbox')) { e.stopPropagation(); return; }
  const drAdm = t.closest('[data-dr-admall]');
  if (drAdm) {
    e.stopPropagation();
    const cd = drAdm.dataset.drAdmall;
    S.formAdminAll = true;
    closeDrawer();
    location.hash = '#form/' + encodeURIComponent(cd);
    return;
  }
  const rw = t.closest('[data-eng]'); if (rw) openDrawer(rw.dataset.eng);
});
document.addEventListener('change', e => {
  const s = e.target && e.target.closest && e.target.closest('[data-hyear]'); if (!s || !drData) return;
  S.hYear = s.value;
  const el = $('#drawer'), b0 = el.querySelector('.dr-b'), st = [el.scrollTop, b0 ? b0.scrollTop : 0];
  el.innerHTML = drawerHtml();
  const b1 = el.querySelector('.dr-b'); el.scrollTop = st[0]; if (b1) b1.scrollTop = st[1];
});
document.addEventListener('keydown', e => { if (e.key === 'Escape' && drCode && !document.querySelector('.fpop')) closeDrawer(); });
window.addEventListener('hashchange', () => {
  if (!/^#(engineer|history)\//.test(location.hash)) closeDrawer();
  if (!/^#form\//.test(location.hash)) S.formAdminAll = false;
});
window.addEventListener('sd:changed', () => { if (drCode) openDrawer(drCode, null, drView); });
async function pageEngineer(code) {
  const d = await api('/api/engineer/' + encodeURIComponent(code));
  await pageHeatmap((d.engineer.department ? d.engineer.department + '/' : '') + d.engineer.section);
  await openDrawer(code, d, 'detail');
}
async function pageHistory(code) {
  const d = await api('/api/engineer/' + encodeURIComponent(code));
  await pageHeatmap((d.engineer.department ? d.engineer.department + '/' : '') + d.engineer.section);
  await openDrawer(code, d, 'history');
}

// ---------- shell ----------
async function route() {
  if (!M) return;
  engExportCtx = null;
  const hsh = location.hash.slice(1) || 'home', sl = hsh.indexOf('/'), p = sl < 0 ? hsh : hsh.slice(0, sl), a = sl < 0 ? undefined : hsh.slice(sl + 1);   // keep a "Department/Section" label in one piece
  const navKey = (p === 'engineer' || p === 'history' || p === 'form' || p === 'heatmap') ? 'sections' : (p === 'mytargets' ? 'myteam' : p);
  document.querySelectorAll('#nav a').forEach(el => el.classList.toggle('on', el.dataset.p === navKey));
  $('#banner').hidden = true;
  $('#banner').removeAttribute('style');
  try {
    if (p === 'home') await pageHome();
    else if (p === 'sections') await pageSections(a);
    else if (p === 'heatmap') await pageHeatmap(a);
    else if (p === 'engineer') await pageEngineer(a);
    else if (p === 'history') await pageHistory(a);
    else if (window.SDX && window.SDX[p]) await window.SDX[p](a);
    else location.hash = '#home';
  } catch (err) {
    $('#banner').textContent = 'Cannot show this page: ' + err.message; $('#banner').hidden = false;
    $('#view').innerHTML = '';
  }
}
async function loadMeta() {
  M = await api('/api/meta');
  S.authMode = M.authMode || 'password';
  const ys0 = M.years.filter(y => y.state !== 'Planned'), ys = ys0.length ? ys0 : M.years;
  if (!S.year || !ys.some(y => y.year === S.year)) { const o = ys.filter(y => y.state === 'Open'); S.year = (o.length ? o[o.length - 1] : ys[ys.length - 1] || { year: new Date().getFullYear() }).year; }
  $('#selYear').innerHTML = ys.map(y => '<option value="' + y.year + '"' + (y.year === S.year ? ' selected' : '') + '>' + y.year + (y.state === 'Open' ? ' (open)' : '') + '</option>').join('');
  $('#btnLogout').textContent = M.me.role === 'Guest' ? 'Sign in' : 'Sign out';
  if ($('#btnPw')) $('#btnPw').hidden = !(S.authMode === 'password' && M.me.role !== 'Guest');
  $('#avatar').textContent = M.me.name.split(' ').map(w => w[0]).join('').slice(0, 2).toUpperCase();
  $('#welcome').innerHTML = 'Welcome, <strong>' + esc(M.me.name) + '</strong>';
  $('#upd').textContent = 'Updated: ' + new Date(M.now).toLocaleString() + ' - cycle ' + S.year;
  const isAdm = (M.me.roles || [M.me.role]).includes('Admin');
  let tb = $('#testBadge');
  if (M.testMode && isAdm) {
    if (!tb) { tb = document.createElement('span'); tb.id = 'testBadge'; tb.className = 'testpill'; tb.textContent = M.testSandbox ? 'TEST MODE \u00b7 SANDBOX' : 'TEST MODE'; tb.title = 'SKILL_TEST_MODE=1: ' + (M.testSandbox ? 'Running on isolated test_sandbox/skill.db copy — real production data is NOT modified. ' : '') + 'Zero-setup testing: all workflow/CR bell To-do items and outgoing E-mail/Teams notifications are automatically redirected to SKILL_ADMIN_EMAILS only (no reassignment needed; other users receive nothing). (Admin can edit/approve all workflow stages in all modes.) Set TEST_MODE=0 in run_skill_dashboard.csh for production.'; const h1 = document.querySelector('.brand h1'); if (h1) h1.appendChild(tb); }
  } else if (tb) tb.remove();
  const roles = M.me.roles || [M.me.role];
  $('#navAdmin').hidden = !isAdm;
  $('#navTargets').hidden = !roles.some(r => r === 'Approver' || r === 'DeptHead');
  const navPl = $('#navPlanning');
  if (navPl) {
    navPl.hidden = M.me.role === 'Guest';
    navPl.setAttribute('href', roles.some(r => ['Admin', 'DeptHead', 'Approver', 'Reviewer'].includes(r)) ? '#planning/capacity' : '#planning/allocations');
  }
  ['requests', 'audit'].forEach(p => { document.querySelector('#nav a[data-p="' + p + '"]').hidden = M.me.role === 'Guest'; });
  const authNote = S.authMode === 'email' ? 'Sign-in is by email only (no password) until SSO is connected. ' : '';
  $('#foot').textContent = (M.placeholder ? 'Placeholder example data. Skills, sections and people will be configured by Admin. ' : '') + authNote + 'Updated ' + new Date(M.now).toLocaleString() + ' - cycle ' + S.year;
}
$('#selYear').addEventListener('change', e => { S.year = Number(e.target.value); if (S.goalDraft) S.goalDraft.clear(); homeCache = null; loadMeta().then(route); });
if ($('#selTheme')) {
  $('#selTheme').value = curTheme();
  $('#selTheme').addEventListener('change', e => {
    const v = VALID_THEMES.includes(e.target.value) ? e.target.value : 'canva';
    document.documentElement.dataset.theme = v;
    S.homeSkillChart = null;
    S.homeTrendChart = null;
    try { localStorage.setItem('sd_theme', v); } catch (_) { }
    const h = (location.hash || '#home').slice(1);
    if ((h === '' || h === 'home') && homeCacheValid()) redrawHomeLocal();
    else if (h.startsWith('engineer/') || h.startsWith('history/') || h.startsWith('planning')) route();
  });
}
let loginStep = 'email', loginEmailVal = '';
async function authPost(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  let j = {}; try { j = await r.json(); } catch (e) { }
  if (!r.ok) { const er = new Error(j.error || r.status); er.status = r.status; throw er; }
  return j;
}
function setLoginStep(step, email, name, msg) {
  loginStep = step;
  if (email !== undefined) loginEmailVal = email;
  $('#loginEmailStep').hidden = step !== 'email';
  $('#loginPwStep').hidden = step !== 'password';
  $('#loginSetupStep').hidden = step !== 'setup';
  $('#loginErr').textContent = msg || '';
  $('#loginHint').textContent = S.authMode === 'email'
    ? 'Email sign-in is not authentication: no password is checked until company SSO is connected.'
    : 'Protected by password and HttpOnly session cookie (' + ((M && M.sessionDays) || 7) + '-day session).';
  if (step === 'email') {
    $('#loginSubmit').textContent = 'Continue';
    $('#loginPw').value = ''; $('#loginNewPw').value = ''; $('#loginNewPw2').value = '';
    $('#loginEmail').focus();
  } else if (step === 'password') {
    $('#loginWhoEmail').textContent = loginEmailVal;
    $('#loginPwLead').textContent = (name ? 'Welcome back, ' + name + '. ' : '') + 'Enter your password to sign in.';
    $('#loginSubmit').textContent = 'Sign in';
    $('#loginPw').value = '';
    $('#loginPw').focus();
  } else if (step === 'setup') {
    $('#loginSetupEmail').textContent = loginEmailVal;
    $('#loginSetupLead').textContent = (name ? 'Welcome, ' + name + '. ' : '') + 'First-time sign-in: create a password (at least 8 characters).';
    $('#loginSubmit').textContent = 'Set password & sign in';
    $('#loginNewPw').value = ''; $('#loginNewPw2').value = '';
    $('#loginNewPw').focus();
  }
}
function showLogin(msg) {
  $('#login').hidden = false; $('#view').innerHTML = ''; $('#banner').hidden = true;
  if (loginEmailVal) $('#loginEmail').value = loginEmailVal;
  setLoginStep('email', loginEmailVal, '', msg || '');
}
function openForceChangePw() {
  if ($('#forcePwOv')) return;
  const ov = document.createElement('div'); ov.id = 'forcePwOv'; ov.className = 'mov';
  ov.innerHTML = '<form class="mdlg" id="forcePwForm" role="dialog" aria-modal="true">' +
    '<h3>Change temporary password</h3>' +
    '<p class="mtext">Your account requires a new password before continuing.</p>' +
    '<label class="mf"><span>Temporary password *</span><input id="fp_cur" type="password" autocomplete="current-password" required></label>' +
    '<label class="mf"><span>New password (min 8 chars) *</span><input id="fp_new" type="password" autocomplete="new-password" required></label>' +
    '<label class="mf"><span>Confirm new password *</span><input id="fp_new2" type="password" autocomplete="new-password" required></label>' +
    '<div class="merr" id="fp_err" hidden></div>' +
    '<div class="mb"><button type="button" class="btn" id="fp_out">Sign out</button><button type="submit" class="btn pri" id="fp_ok">Update password</button></div>' +
    '</form>';
  document.body.appendChild(ov);
  const errEl = $('#fp_err'), showErr = m => { errEl.textContent = m; errEl.hidden = !m; };
  $('#fp_out').onclick = async () => {
    ov.remove();
    try { await authPost('/api/auth/logout', {}); } catch (e) { }
    M = null; homeCache = null; sessionStorage.removeItem('sd_guest'); S.exp.clear(); location.hash = '#home'; showLogin('');
  };
  $('#forcePwForm').onsubmit = async ev => {
    ev.preventDefault(); showErr('');
    const cur = $('#fp_cur').value, nw = $('#fp_new').value, nw2 = $('#fp_new2').value;
    if (nw.length < 8) return showErr('New password must be at least 8 characters');
    if (nw !== nw2) return showErr('New passwords do not match');
    $('#fp_ok').disabled = true;
    try {
      await authPost('/api/auth/change-password', { currentPassword: cur, newPassword: nw });
      ov.remove();
      await loadMeta();
      await route();
      const b = $('#banner'); b.textContent = 'Password updated.'; b.hidden = false; b.style.background = '#d1fae5'; b.style.color = '#047857';
    } catch (e) { $('#fp_ok').disabled = false; showErr(e.message); }
  };
  $('#fp_cur').focus();
}
if ($('#btnPw')) $('#btnPw').addEventListener('click', () => {
  mDialog({
    title: 'Change password',
    text: 'Changing your password signs out other browsers and keeps this session signed in.',
    ok: 'Update password',
    fields: [
      { id: 'cur', label: 'Current password', type: 'password', required: true },
      { id: 'nw', label: 'New password (min 8 chars)', type: 'password', required: true },
      { id: 'nw2', label: 'Confirm new password', type: 'password', required: true },
    ],
    submit: async v => {
      if (v.nw.length < 8) throw new Error('New password must be at least 8 characters');
      if (v.nw !== v.nw2) throw new Error('New passwords do not match');
      await authPost('/api/auth/change-password', { currentPassword: v.cur, newPassword: v.nw });
    },
  }).then(v => {
    if (v) { const b = $('#banner'); b.textContent = 'Password updated.'; b.hidden = false; b.style.background = '#d1fae5'; b.style.color = '#047857'; }
  });
});
$('#btnLogout').addEventListener('click', async () => {
  if (M && M.me && M.me.role === 'Guest') { showLogin(''); return; }
  if (S.authMode === 'password') { try { await authPost('/api/auth/logout', {}); } catch (e) { } }
  M = null; S.as = ''; homeCache = null; localStorage.removeItem('sd_as'); sessionStorage.removeItem('sd_guest'); S.exp.clear(); location.hash = '#home'; showLogin('');
});
window.addEventListener('hashchange', route);
async function enter(email) {
  S.as = email;
  try { await loadMeta(); }
  catch (err) { S.as = ''; localStorage.removeItem('sd_as'); if (err.status === 401) return showLogin(err.message); throw err; }
  if (S.authMode === 'email') localStorage.setItem('sd_as', S.as);
  $('#login').hidden = true; await route();
}
$('#loginBack').addEventListener('click', () => setLoginStep('email', loginEmailVal, '', ''));
$('#loginBack2').addEventListener('click', () => setLoginStep('email', loginEmailVal, '', ''));
$('#loginForm').addEventListener('submit', async ev => {
  ev.preventDefault();
  $('#loginErr').textContent = '';
  const btn = $('#loginSubmit');
  if (loginStep === 'email') {
    const v = $('#loginEmail').value.trim();
    if (!v) return ($('#loginErr').textContent = 'Enter your email, or continue as guest.');
    btn.disabled = true;
    try {
      if (S.authMode === 'email') { await enter(v); return; }
      const r = await authPost('/api/auth/check', { email: v });
      if (r.status === 'email') { S.authMode = 'email'; await enter(v); return; }
      if (r.status === 'setup') setLoginStep('setup', r.email, r.name, '');
      else setLoginStep('password', r.email, r.name, r.mustChange ? 'Sign in with your temporary password; you will be asked to change it.' : '');
    } catch (err) { $('#loginErr').textContent = err.message || String(err); }
    finally { btn.disabled = false; }
    return;
  }
  if (loginStep === 'password') {
    const pw = $('#loginPw').value;
    if (!pw) return ($('#loginErr').textContent = 'Enter your password.');
    btn.disabled = true;
    try {
      await authPost('/api/auth/login', { email: loginEmailVal, password: pw });
      sessionStorage.removeItem('sd_guest'); localStorage.removeItem('sd_as'); S.as = '';
      await loadMeta(); $('#login').hidden = true;
      if (M.me.mustChange) openForceChangePw(); else await route();
    } catch (err) { $('#loginErr').textContent = err.message || String(err); }
    finally { btn.disabled = false; }
    return;
  }
  if (loginStep === 'setup') {
    const pw = $('#loginNewPw').value, pw2 = $('#loginNewPw2').value;
    if (pw.length < 8) return ($('#loginErr').textContent = 'Password must be at least 8 characters.');
    if (pw !== pw2) return ($('#loginErr').textContent = 'Passwords do not match.');
    btn.disabled = true;
    try {
      await authPost('/api/auth/setup', { email: loginEmailVal, password: pw });
      sessionStorage.removeItem('sd_guest'); localStorage.removeItem('sd_as'); S.as = '';
      await loadMeta(); $('#login').hidden = true; await route();
    } catch (err) { $('#loginErr').textContent = err.message || String(err); }
    finally { btn.disabled = false; }
  }
});
$('#btnGuest').addEventListener('click', async () => {
  if (S.authMode === 'email') { enter('guest').catch(err => showLogin('Cannot reach the API: ' + err.message)); return; }
  try {
    try { await authPost('/api/auth/logout', {}); } catch (e) { }
    sessionStorage.setItem('sd_guest', '1'); S.as = ''; localStorage.removeItem('sd_as');
    await loadMeta(); $('#login').hidden = true; await route();
  } catch (err) { showLogin('Cannot reach the API: ' + err.message); }
});
const boot = async () => {
  try {
    await loadMeta();
    if (S.authMode === 'email') {
      if (!S.as) return showLogin('');
      return enter(S.as).catch(err => { $('#banner').textContent = 'Cannot reach the API: ' + err.message; $('#banner').hidden = false; });
    }
    S.as = ''; localStorage.removeItem('sd_as');
    if (M.me.role !== 'Guest') {
      $('#login').hidden = true;
      if (M.me.mustChange) openForceChangePw(); else await route();
    } else if (sessionStorage.getItem('sd_guest') === '1') {
      $('#login').hidden = true; await route();
    } else {
      showLogin('');
    }
  } catch (err) {
    if (err && err.status === 401) return showLogin(err.message);
    $('#banner').textContent = 'Cannot reach the API: ' + err.message; $('#banner').hidden = false;
  }
};
// start after every script has run: workflow.js and admin.js register their pages on window.SDX
document.addEventListener('DOMContentLoaded', boot);

// ---------- live refresh: re-render read-only pages when the data changed (also by other users), notice on forms / admin ----------
(function () {
  const POLL = Number(new URLSearchParams(location.search).get('pollms')) || 5000;
  const SAFE = /^(#(home|sections|heatmap|engineer|history|requests|audit)(\/.*)?)?$/;
  const origFetch = window.fetch.bind(window);
  let last = null, busy = false, toast = null, refreshes = 0;
  document.body.dataset.refreshes = '0';
  async function rebase() { try { const r = await origFetch('/api/version', { cache: 'no-store' }); if (r.ok) last = (await r.json()).v; } catch (e) { /* ignore */ } }
  window.fetch = function (input, init) {   // own writes (and opening a form, which marks it opened) must not look like someone else's change
    const p = origFetch.apply(null, arguments);
    const u = typeof input === 'string' ? input : (input && input.href) || String(input), m = (init && init.method) || 'GET';
    if (!/\/api\/version/.test(u) && (m !== 'GET' || /\/api\/form\//.test(u))) p.then(r => {
      if (m !== 'GET' && r && r.ok) { homeCache = null; window.dispatchEvent(new Event('sd:mutated')); }
      setTimeout(rebase, 300);
    }, () => { });
    return p;
  };
  const editing = () => { const e = document.activeElement; return !!document.querySelector('.fpop') || !!(e && /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) && e.closest && e.closest('#view')); };
  function hideToast() { if (toast) { toast.remove(); toast = null; } }
  function showToast() {
    if (toast) return;
    toast = document.createElement('div'); toast.id = 'chg'; toast.className = 'chg';
    toast.innerHTML = 'Data was updated by someone else. <button class="btn pri" id="chgBtn">Refresh</button> <button class="linkbtn" id="chgX">Dismiss</button>';
    document.body.appendChild(toast);
    toast.querySelector('#chgBtn').onclick = async () => { hideToast(); await route(); };
    toast.querySelector('#chgX').onclick = hideToast;
  }
  async function tick() {
    if (busy || !M || document.visibilityState !== 'visible') return;
    busy = true;
    try {
      const r = await origFetch('/api/version', { cache: 'no-store' }); if (!r.ok) return;
      const v = (await r.json()).v;
      if (last === null) { last = v; return; }
      if (v === last) return;
      homeCache = null;
      window.dispatchEvent(new Event('sd:changed'));
      if (!SAFE.test(location.hash)) { last = v; showToast(); return; }
      if (editing()) return;                       // try again at the next poll
      const y = window.scrollY, tb = document.querySelector('#view .tblw'), st = tb ? [tb.scrollTop, tb.scrollLeft] : null, bn = $('#banner');
      const keep = bn.hidden ? null : [bn.textContent, bn.getAttribute('style')];
      await route();
      if (st) { const t2 = document.querySelector('#view .tblw'); if (t2) { t2.scrollTop = st[0]; t2.scrollLeft = st[1]; } }
      window.scrollTo(0, y);
      if (keep && bn.hidden) { bn.textContent = keep[0]; if (keep[1]) bn.setAttribute('style', keep[1]); bn.hidden = false; }
      last = v; document.body.dataset.refreshes = String(++refreshes);
    } catch (e) { /* offline or server restarting: try again */ } finally { busy = false; }
  }
  setInterval(tick, POLL);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') tick(); });
  window.addEventListener('hashchange', hideToast);
})();
