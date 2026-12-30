'use strict';
// Per-cell flow on any cell with data-ce: hover = tooltip (data-tip), click = details panel, "Propose changes" = request to an approver.
// Uses globals of app.js, workflow.js and modal.js: api, post, note, esc, STAT, mDialog, ceAttr.
// redraw the current page after an edit WITHOUT moving it: keeps the page scroll and the table scroll (both directions)
async function reroute() {
  const pg = [window.scrollX, window.scrollY], tb = document.querySelector('#view .tblw'), st = tb ? [tb.scrollTop, tb.scrollLeft] : null;
  const drOpen = typeof drCode !== 'undefined' && drCode && !/^#(engineer|history)\//.test(location.hash) && typeof openDrawer === 'function';
  const drCodeKeep = drOpen ? drCode : null, drViewKeep = drOpen ? drView : null;
  const drEl = drOpen ? document.getElementById('drawer') : null, drB = drEl ? drEl.querySelector('.dr-b') : null;
  const drSt = drEl ? [drEl.scrollTop, drB ? drB.scrollTop : 0] : null;
  if (typeof route === 'function') await route();
  const t2 = document.querySelector('#view .tblw'); if (st && t2) { t2.scrollTop = st[0]; t2.scrollLeft = st[1]; }
  window.scrollTo(pg[0], pg[1]);
  if (drCodeKeep) {
    await openDrawer(drCodeKeep, null, drViewKeep);
    const drEl2 = document.getElementById('drawer'), drB2 = drEl2 ? drEl2.querySelector('.dr-b') : null;
    if (drEl2 && drSt) { drEl2.scrollTop = drSt[0]; if (drB2) drB2.scrollTop = drSt[1]; }
  }
}
function ldTd(e, kind, sk, sm) {
  const items = [];
  if (Array.isArray(sk) && (e.ldBySkill || e.subLd)) {
    sk.forEach(c => {
      const skObj = e.ldBySkill && e.ldBySkill[c];
      const sv = skObj ? (skObj[kind] || '').trim() : '';
      if (sv) items.push({ field: 'ld_' + kind + ':' + c, label: c, full: e.name + ' / L&D ' + kind + ' / ' + c, text: sv });
      const subs = (sm && sm[c]) || [];
      subs.forEach(b => {
        const bObj = e.subLd && e.subLd[b.id];
        const bv = bObj ? (bObj[kind] || '').trim() : '';
        if (bv) items.push({ field: 'ld_' + kind + '_sub:' + b.id, label: c + '/' + b.name, full: e.name + ' / L&D ' + kind + ' / ' + c + ' / ' + b.name, text: bv });
      });
    });
  } else {
    const v = kind === 'plan' ? e.ldPlan : e.ldActual;
    if (v && String(v).trim()) items.push({ field: e.ldSkill ? 'ld_' + kind + ':' + e.ldSkill : null, label: e.ldSkill || '', full: e.name + ' / L&D ' + kind + (e.ldSkill ? ' / ' + e.ldSkill : ''), text: String(v).trim() });
  }
  if (!items.length) {
    if (!e.ldSkill) return '<td class="wrap nv">-</td>';
    return '<td class="wrap nv ce"' + ceAttr(e.code, 'ld_' + kind + ':' + e.ldSkill, e.name + ' / L&D ' + kind + ' / ' + e.ldSkill, '') + '>-</td>';
  }
  const inner = items.map(it => {
    const tip = it.full + '|' + it.text + (it.field ? '|Click to view or edit' : '');
    const attr = it.field ? ceAttr(e.code, it.field, it.full, it.text, tip) : ' data-tip="' + esc(tip) + '"';
    return '<div class="lditem' + (it.field ? ' ce' : '') + '"' + attr + '>' + (it.label ? '<b>' + esc(it.label) + ':</b> ' : '') + esc(it.text) + '</div>';
  }).join('');
  return '<td class="wrap ldcell"><div class="ldbox">' + inner + '</div></td>';
}
function ldSpan(code, name, s, kind) {
  const v = kind === 'plan' ? s.ldPlan : s.ldActual;
  return '<em class="ldv ce"' + ceAttr(code, 'ld_' + kind + ':' + s.code, name + ' / L&D ' + kind + ' / ' + s.name, v || '') + '>' + esc(v || '-') + '</em>';
}
function ldSubSpan(code, name, skillCode, sub, kind) {
  const v = kind === 'plan' ? sub.ldPlan : sub.ldActual;
  return '<em class="ldv ce"' + ceAttr(code, 'ld_' + kind + '_sub:' + sub.id, name + ' / L&D ' + kind + ' / ' + skillCode + ' / ' + sub.name, v || '') + '>' + esc(v || '-') + '</em>';
}
function cellDefsMeta(d) {
  const scale = (d && d.scale && d.scale.length ? d.scale : (typeof M !== 'undefined' && M && M.scale ? M.scale : [])).slice().sort((a, b) => a.level - b.level);
  const byLv = Object.fromEntries(scale.map(s => [s.level, s]));
  const defs = (d && d.defs) || [];
  const hasCustom = defs.length > 0;
  const rows = [1, 2, 3, 4, 5].map(lv => {
    const sc = byLv[lv] || {};
    const items = defs.filter(x => x.level === lv);
    if (items.length) {
      return {
        level: lv,
        title: (items[0].title || '').trim() || sc.name || '',
        body: items.map(x => (items.length > 1 && x.title ? x.title + ': ' : '') + (x.body || '')).join('\n'),
        evidence: null,
        custom: true,
      };
    }
    return { level: lv, title: sc.name || '', body: sc.descriptor || '', evidence: sc.evidence || '', custom: false };
  }).filter(r => r.title || r.body || r.evidence);
  return { hasCustom, rows, source: hasCustom ? ((d.skill || 'Custom') + (d.subName ? ' \u203a ' + d.subName : '')) : 'Default scale' };
}
function cellDefsBlock(d, curLv) {
  if (!d || d.kind !== 'level') return '';
  const meta = cellDefsMeta(d);
  if (!meta.rows.length) return '';
  const cur = curLv != null && curLv !== '' ? Number(curLv) : null;
  const body = meta.rows.map(r => '<tr data-clv="' + r.level + '"' + (cur === r.level ? ' class="cur"' : '') + '>' +
    '<td class="cdef-lv"><span class="ldm-badge l' + r.level + '">L' + r.level + '</span></td>' +
    '<td>' + (r.title ? '<div class="cdef-t">' + esc(r.title) + '</div>' : '') + (r.body ? '<div class="cdef-b">' + esc(r.body).replace(/\n/g, '<br>') + '</div>' : '') + (r.evidence ? '<div class="cdef-ev"><b>Evidence:</b> ' + esc(r.evidence) + '</div>' : '') + '</td></tr>').join('');
  return '<h4 class="cph">Level definitions <span class="cdef-src">(' + esc(meta.source) + ')</span></h4><div class="cdefbox"><table class="cdeftbl"><tbody>' + body + '</tbody></table></div>';
}
function levelOptions(d, includeClear) {
  const meta = cellDefsMeta(d);
  const byLv = Object.fromEntries(meta.rows.map(r => [r.level, r]));
  const opts = [{ v: '', l: 'Select...' }].concat([5, 4, 3, 2, 1].map(n => {
    const r = byLv[n];
    return { v: String(n), l: r && r.title ? n + ' \u2014 ' + r.title : String(n) };
  }));
  if (includeClear) opts.push({ v: '0', l: '(clear this level)' });
  return opts;
}
function bindDefHighlight(ov) {
  const sel = ov.querySelector('#mf_nv');
  if (!sel) return;
  const paint = () => {
    const lv = sel.value === '' ? null : Number(sel.value);
    ov.querySelectorAll('[data-clv]').forEach(tr => tr.classList.toggle('cur', lv != null && Number(tr.dataset.clv) === lv));
  };
  sel.addEventListener('change', paint);
}
// step 2: details panel. Resolves 'propose' or null.
function cellPanel(d) {
  return new Promise(resolve => {
    const ov = document.createElement('div'); ov.className = 'mov';
    const lv = d.levelInfo, empty = x => x == null || x === '';
    const shownBase = d.kind === 'level' ? (empty(d.value) ? '-' : d.value + (lv ? ' - ' + lv.name : '')) : (empty(d.value) ? '-' : d.value);
    const shown = (d.kind === 'level' && !empty(d.value) && d.status !== 'Approved' && d.cycleState === 'Open')
      ? shownBase + ' (unapproved draft — approve in Assessment form to make official)'
      : shownBase;
    const kv = (k, v) => '<dt>' + esc(k) + '</dt><dd>' + esc(empty(v) ? '-' : v) + '</dd>';
    const goalText = (() => {
      if (d.goal == null) return '-';
      const ref = d.value != null ? d.value : (d.reviewerLevel != null ? d.reviewerLevel : d.selfLevel);
      const tag = d.value != null ? '' : (d.reviewerLevel != null ? ' vs Rev.' : d.selfLevel != null ? ' vs Self' : '');
      if (ref == null) return String(d.goal);
      const diff = ref - d.goal;
      return d.goal + ' (' + (diff < 0 ? diff + ', below' : diff > 0 ? '+' + diff + ', above' : 'met') + tag + ')';
    })();
    ov.innerHTML = '<div class="mdlg wide cpanel" role="dialog" aria-modal="true"><h3>' + esc(d.label) + '</h3><p class="mtext">' + esc(d.engineer) + '</p>' +
      '<h4 class="cph">Summary</h4><dl class="ckv">' + kv(d.kind === 'level' ? 'Final level' : 'Current value', shown) + (d.kind === 'level' ? kv('Personal goal', goalText) : '') + kv('Assessment status', STAT[d.status] || d.status) + kv('Cycle', d.cycleState) + kv('Assigned approver', d.assignedApprover) + '</dl>' +
      (d.kind === 'level' ? cellDefsBlock(d, d.value) : (
        (lv && lv.evidence ? '<h4 class="cph">Evidence expected at this level</h4><p class="cpt">' + esc(lv.evidence) + '</p>' : '') +
        (lv && lv.descriptor ? '<h4 class="cph">Details</h4><p class="cpt">' + esc(lv.descriptor) + '</p>' : '') +
        (d.defs && d.defs.length ? '<h4 class="cph">Level definitions' + (d.skill ? ' (' + esc(d.skill) + ')' : '') + '</h4><ul class="cdefs">' + d.defs.map(x => '<li><b>' + x.level + (x.sub ? ' &rsaquo; ' + esc(x.sub) : '') + (x.title ? ' ' + esc(x.title) : '') + (x.skill ? '' : ' <small>(all skills)</small>') + '</b>: ' + esc(x.body) + '</li>').join('') + '</ul>' : '')
      )) +
      (d.pending ? '<div class="cpend">Pending approval, awaiting ' + esc(d.pending.awaiting || 'an approver') + '. Proposed: ' + esc(d.pending.newValue) + ' (by ' + esc(d.pending.requester) + '). Reason: ' + esc(d.pending.reason) + '</div>' : '') +
      (!d.directEdit && !d.canPropose && d.why && !d.pending ? '<div class="cwhy">' + esc(d.why) + '</div>' : '') +
      '<div class="mb"><button type="button" class="btn" data-c="close">Close</button>' + (d.directEdit && d.kind === 'level' && !d.hasSubs ? '<button type="button" class="btn" data-c="direct_goal">Edit goal (Admin)</button>' : '') + (d.directEdit && d.canPropose ? '<button type="button" class="btn" data-c="propose">Propose changes</button><button type="button" class="btn pri" data-c="direct">Edit directly (Admin)</button>' : d.directEdit ? '<button type="button" class="btn pri" data-c="direct">Edit directly (Admin)</button>' : !d.canPropose && d.formEdit ?'<button type="button" class="btn pri" data-c="form">Edit in the assessment form</button>' : '<button type="button" class="btn pri" data-c="propose"' + (d.canPropose ? '' : ' disabled') + '>Propose changes</button>') + '</div></div>';
    document.body.appendChild(ov);
    function close(v) { document.removeEventListener('keydown', onKey, true); ov.remove(); resolve(v); }
    function onKey(e) { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(null); } }
    document.addEventListener('keydown', onKey, true);
    ov.addEventListener('mousedown', e => { if (e.target === ov) close(null); });
    ov.addEventListener('click', e => { const b = e.target.closest && e.target.closest('[data-c]'); if (b && !b.disabled) close(b.dataset.c === 'propose' || b.dataset.c === 'form' || b.dataset.c === 'direct' || b.dataset.c === 'direct_goal' ? b.dataset.c : null); });
    const pb = ov.querySelector('[data-c=propose]'); (pb && !pb.disabled ? pb : ov.querySelector('[data-c=close]')).focus();
  });
}
// ---- basket: several cell proposals of ONE engineer, submitted together (one reason, evidence and approver) ----
const BK = 'sd_basket';
function bkLoad() { try { return JSON.parse(sessionStorage.getItem(BK)) || null; } catch (e) { return null; } }
function bkSave(b) { if (b && b.items.length) sessionStorage.setItem(BK, JSON.stringify(b)); else sessionStorage.removeItem(BK); bkDraw(); }
function bkLive(b) { return !!b && b.items.length > 0 && String(b.year) === String(S.year) && b.as === S.as; }
function bkDraw() {
  let el = document.getElementById('basket'); const b = bkLoad();
  if (!bkLive(b)) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('div'); el.id = 'basket'; el.className = 'basket'; document.body.appendChild(el); }
  el.innerHTML = '<b>' + b.items.length + ' change' + (b.items.length > 1 ? 's' : '') + ' pending</b> for ' + esc(b.engineer) +
    b.items.map((i, k) => '<span class="bchip" data-tip="' + esc(i.label + '|' + (i.old === '' || i.old == null ? '(empty)' : i.old) + ' -> ' + i.nv) + '">' + esc(i.label.split(' / ').slice(1).join(' / ')) + ' <a data-bk="rm" data-i="' + k + '" title="Remove">&times;</a></span>').join('') +
    '<button class="btn pri" data-bk="submit">Review and submit for approval</button><button class="btn" data-bk="clear">Clear</button>';
}
document.addEventListener('click', e => {
  const t = e.target.closest && e.target.closest('[data-bk]'); if (!t) return;
  const a = t.dataset.bk;
  if (a === 'submit') submitBasket();
  else if (a === 'clear') bkSave(null);
  else if (a === 'rm') { const b = bkLoad(); if (b) { b.items.splice(Number(t.dataset.i), 1); bkSave(b); } }
});
window.addEventListener('hashchange', bkDraw);
setTimeout(bkDraw, 600);
const apField = b => {
  const aps = b.approvers.slice().sort((x, y) => (x.id === b.defaultApproverId ? -1 : y.id === b.defaultApproverId ? 1 : 0));
  return { aps, field: { id: 'ap', label: 'Approver', type: 'select', options: aps.length ? aps.map(p => ({ v: String(p.id), l: p.name + (p.name === b.assignedApprover ? ' (assigned)' : '') })) : [{ v: '', l: 'Any authorised approver' }] } };
};
// step 3: only the proposed value; the cell goes to the basket of this engineer
async function proposeCell(d) {
  const b0 = bkLoad(), live = bkLive(b0);
  if (live && b0.code !== d.code) { note('Your basket holds changes for ' + b0.engineer + '. Submit or clear them before proposing changes for someone else.', false); return; }
  const cur = d.value == null || d.value === '' ? '(empty)' : String(d.value);
  const nv = d.kind === 'level' ? { id: 'nv', label: 'Proposed level', type: 'select', required: true, options: levelOptions(d, false) }
    : d.kind === 'number' ? { id: 'nv', label: 'Proposed experience (years)', type: 'number', required: true }
    : { id: 'nv', label: 'Proposed text', type: 'textarea', required: true, value: d.value || '' };
  const v = await mDialog({
    title: 'Propose changes', text: d.label + '\nCurrent: ' + cur + (d.goal != null ? ' · Personal goal: ' + d.goal : '') + '\nThe change goes to your basket. Nothing is sent until you submit the basket.', ok: 'Add to basket', fields: [nv],
    html: d.kind === 'level' ? cellDefsBlock(d, d.value) : '',
    onOpen: d.kind === 'level' ? bindDefHighlight : undefined,
    submit: async x => { const same = d.kind === 'text' ? x.nv.trim() === String(d.value || '').trim() : (d.value != null && d.value !== '' && Number(x.nv) === Number(d.value)); if (same) throw new Error('The proposed value equals the current value'); },
  });
  if (!v) return;
  const b = live ? b0 : { code: d.code, engineer: d.engineer, year: S.year, as: S.as, approvers: d.approvers, defaultApproverId: d.defaultApproverId, assignedApprover: d.assignedApprover, items: [] };
  b.items = b.items.filter(i => i.field !== d.field).concat([{ field: d.field, label: d.label, old: d.value, nv: d.kind === 'text' ? v.nv : Number(v.nv) }]);
  bkSave(b);
  note('Added to your basket (' + b.items.length + '). Submit it when you are done.', true);
}
// step 3b: Current vs Proposed for every line, one Evidence, one Reason, one Approver; ends with "Pending approval, awaiting <name>"
async function submitBasket(pre) {
  const b = bkLoad(); if (!bkLive(b)) return;
  const lines = b.items.map(i => '- ' + i.label + ': ' + (i.old === '' || i.old == null ? '(empty)' : i.old) + ' -> ' + i.nv).join('\n');
  const ap = apField(b);
  const v = await mDialog({
    title: 'Submit ' + b.items.length + ' change' + (b.items.length > 1 ? 's' : '') + ' for approval', text: (pre && pre.rejected ? 'Rejected by the approver: "' + pre.rejected + '"\nChange what is needed, or remove lines in the basket, then send it again.\n\n' : '') + lines + '\nNothing changes until the approver accepts it.', ok: 'Submit for approval',
    fields: [{ id: 'ev', label: 'Evidence (optional)', type: 'textarea', value: (pre && pre.evidence) || '' }, { id: 'reason', label: 'Reason', type: 'textarea', required: true, value: (pre && pre.reason) || '' }, ap.field],
    submit: x => post('/api/change-requests/batch', { code: b.code, changes: b.items.map(i => ({ field: i.field, newValue: i.nv })), reason: x.reason, evidence: x.ev, approverId: x.ap ? Number(x.ap) : undefined }),
  });
  if (!v) return;
  bkSave(null);
  const who = ap.aps.find(p => String(p.id) === v.ap);
  await mDialog({ title: 'Request sent', text: 'Pending approval, awaiting ' + (who ? who.name : (b.assignedApprover || 'an approver')) + '.', ok: 'OK' });
  reroute();
}
// Admin only, closed (past) years: the value is saved at once (no approval), with a reason, and written to the audit log
async function directEditCell(d) {
  const cur = d.value == null || d.value === '' ? '(empty)' : String(d.value);
  const nv = d.kind === 'level' ? { id: 'nv', label: 'New level', type: 'select', required: true, options: levelOptions(d, true) }
    : d.kind === 'number' ? { id: 'nv', label: 'Experience in years (blank = clear)', type: 'number' }
    : { id: 'nv', label: 'Text (blank = clear)', type: 'textarea', value: d.value || '' };
  const v = await mDialog({
    title: 'Edit directly (Admin)', text: d.label + ' - ' + S.year + '\nCurrent: ' + cur + (d.goal != null ? ' · Personal goal: ' + d.goal : '') + '\nSaved at once, without approval, and written to the audit log.', ok: 'Save',
    fields: [nv, { id: 'reason', label: 'Reason (kept for the next edit)', type: 'textarea', required: true, value: sessionStorage.getItem('sd_direct_reason') || '' }],
    html: d.kind === 'level' ? cellDefsBlock(d, d.value) : '',
    onOpen: d.kind === 'level' ? bindDefHighlight : undefined,
    submit: x => post('/api/admin/direct-edit', { code: d.code, year: S.year, field: d.field, newValue: x.nv, reason: x.reason }),
  });
  if (!v) return;
  sessionStorage.setItem('sd_direct_reason', v.reason);
  if (d.kind === 'level' && d.status !== 'Approved' && d.cycleState === 'Open') {
    note('Saved draft final: ' + d.label + ' (' + S.year + ') — shown as provisional (F) until Approved in Assessment form', true);
  } else {
    note('Saved: ' + d.label + ' (' + S.year + ')', true);
  }
  reroute();
}
// Admin only: edit an engineer's Personal goal directly (without reopening/sending back the workflow)
async function directEditGoalCell(d) {
  const goalField = String(d.field || '').replace(/^final_sub:/, 'goal_sub:').replace(/^final_level:/, 'goal_level:');
  const cur = d.goal == null || d.goal === '' ? '(empty)' : String(d.goal);
  const v = await mDialog({
    title: 'Edit personal goal (Admin)',
    text: d.label + ' - ' + S.year + '\nCurrent personal goal: ' + cur + '\nSaved at once, without reopening the workflow, and written to the audit log.',
    ok: 'Save goal',
    fields: [
      { id: 'nv', label: 'New personal goal', type: 'select', required: true, options: levelOptions(d, true) },
      { id: 'reason', label: 'Reason (kept for the next edit)', type: 'textarea', required: true, value: sessionStorage.getItem('sd_direct_reason') || '' },
    ],
    html: cellDefsBlock(d, d.goal),
    onOpen: bindDefHighlight,
    submit: x => post('/api/admin/direct-edit', { code: d.code, year: S.year, field: goalField, newValue: x.nv, reason: x.reason }),
  });
  if (!v) return;
  sessionStorage.setItem('sd_direct_reason', v.reason);
  note('Saved personal goal: ' + d.label + ' (' + S.year + ')', true);
  reroute();
}
// Reusable Admin dialog to edit a Personal goal directly from any view (e.g. Engineer Detail Drawer)
async function editAdminGoalDialog({ code, name, year, field, label, oldV, skill, subId, subName }) {
  const defs = skill && typeof M !== 'undefined' && M && M.levelDefs
    ? M.levelDefs.filter(d => !d.skill || (d.skill === skill && (d.subId == null || (subId != null && Number(d.subId) === Number(subId)))))
    : [];
  const dd = { kind: 'level', skill, subName, defs, scale: typeof M !== 'undefined' && M ? M.scale : [] };
  const cur = oldV == null || oldV === '' ? '-' : String(oldV);
  const v = await mDialog({
    title: 'Edit personal goal (Admin)',
    text: name + ' / ' + label + ' - ' + year + '\nCurrent personal goal: ' + cur + '\nSaved at once, without reopening the workflow, and written to the audit log.',
    ok: 'Save goal',
    fields: [
      { id: 'nv', label: 'New personal goal', type: 'select', required: true, options: levelOptions(dd, true) },
      { id: 'reason', label: 'Reason (kept for the next edit)', type: 'textarea', required: true, value: sessionStorage.getItem('sd_direct_reason') || '' },
    ],
    html: cellDefsBlock(dd, oldV),
    onOpen: bindDefHighlight,
    submit: x => post('/api/admin/direct-edit', { code, year, field, newValue: x.nv, reason: x.reason }),
  });
  if (!v) return;
  sessionStorage.setItem('sd_direct_reason', v.reason);
  note('Saved personal goal: ' + label + ' (' + year + ')', true);
  await reroute();
}
// A rejected request comes back into the basket (old value as the proposal) and the submit dialog opens with the old reason and evidence
async function reviseRequest(id) {
  let list;
  try { list = (await api('/api/change-requests')).requests; } catch (e) { note(e.message || String(e), false); return; }
  const r0 = list.find(x => x.id === id && x.canRevise);
  if (!r0) { note('This request cannot be revised', false); return; }
  if (String(r0.year) !== String(S.year)) { note('Choose year ' + r0.year + ' in the Year box first, then revise it', false); return; }
  const rows = list.filter(x => x.canRevise && (r0.batchId ? x.batchId === r0.batchId : x.id === r0.id));
  const b0 = bkLoad();
  if (bkLive(b0) && b0.code !== r0.code) { note('Your basket holds changes for ' + b0.engineer + '. Submit or clear them first.', false); return; }
  let b = bkLive(b0) ? b0 : null; const skipped = [];
  for (const r of rows) {
    let d;
    try { d = await api('/api/cell-info?code=' + encodeURIComponent(r.code) + '&field=' + encodeURIComponent(r.fieldKey)); } catch (e) { skipped.push(r.field); continue; }
    if (!d.canPropose) { skipped.push(r.field + ' (' + (d.why || 'not possible') + ')'); continue; }
    if (!b) b = { code: d.code, engineer: d.engineer, year: S.year, as: S.as, approvers: d.approvers, defaultApproverId: d.defaultApproverId, assignedApprover: d.assignedApprover, items: [] };
    b.items = b.items.filter(i => i.field !== r.fieldKey).concat([{ field: r.fieldKey, label: d.engineer + ' / ' + d.label, old: d.value, nv: d.kind === 'text' ? r.newValue : Number(r.newValue) }]);
  }
  if (!b || !b.items.length) { note('Nothing to resend: ' + (skipped.join('; ') || 'no rejected lines'), false); return; }
  bkSave(b);
  if (skipped.length) note('Skipped: ' + skipped.join('; '), false);
  await submitBasket({ reason: r0.reason, evidence: r0.evidence, rejected: r0.decisionComment });
}
async function openCell(code, field, label) {
  let d;
  try { d = await api('/api/cell-info?code=' + encodeURIComponent(code) + '&field=' + encodeURIComponent(field)); }
  catch (e) { note(e.message || String(e), false); return; }
  const act = await cellPanel(d); if (act === 'propose') await proposeCell(d); else if (act === 'form') location.hash = '#form/' + encodeURIComponent(d.code); else if (act === 'direct') await directEditCell(d); else if (act === 'direct_goal') await directEditGoalCell(d);
}

// ---- bulk selection: Ctrl-click toggles a cell, Shift-click selects the whole visible column; Admin saves at once, everyone else fills the basket (one engineer, one approval)
const SEL = new Map();   // "code|field" -> { code, field, label, old }
const selKey = c => c.dataset.ceCode + '|' + c.dataset.ceField;
const selIsLevel = f => /^final_(sub:\d+|level:)/.test(f || '');
const selAdmin = () => !!M && (M.me.roles || [M.me.role]).includes('Admin');
function selClick(c, e) {
  if (!selIsLevel(c.dataset.ceField)) return false;
  const add = x => SEL.set(selKey(x), { code: x.dataset.ceCode, field: x.dataset.ceField, label: x.dataset.ceLabel, old: x.dataset.ceOld });
  if (e.shiftKey) {
    const idx = [...c.parentElement.children].indexOf(c), tb = c.closest('table');
    const cells = [...tb.querySelectorAll('tr')].filter(r => r.style.display !== 'none').map(r => r.children[idx]).filter(x => x && x.dataset && x.dataset.ce && selIsLevel(x.dataset.ceField));
    const allOn = cells.every(x => SEL.has(selKey(x)));
    cells.forEach(x => (allOn ? SEL.delete(selKey(x)) : add(x)));
  } else if (SEL.has(selKey(c))) SEL.delete(selKey(c));
  else add(c);
  selDraw(); return true;
}
function selDraw() {
  document.querySelectorAll('[data-ce]').forEach(x => x.classList.toggle('sel', SEL.has(selKey(x))));
  let el = document.getElementById('selbar');
  if (!SEL.size) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('div'); el.id = 'selbar'; el.className = 'basket selbar'; document.body.appendChild(el); }
  el.innerHTML = '<b>' + SEL.size + ' cell' + (SEL.size > 1 ? 's' : '') + ' selected</b> <span class="nv">Ctrl-click adds or removes a cell, Shift-click selects the whole column</span><button class="btn pri" data-sel="set">' + (selAdmin() ? 'Set level for all' : 'Propose level for all') + '</button>' + (selAdmin() ? '<button class="btn" data-sel="set_goal">Set goal for all</button>' : '') + '<button class="btn" data-sel="clear">Clear selection</button>';
}
async function selApply(mode) {
  const isGoal = mode === 'goal';
  const items = [...SEL.values()], admin = selAdmin();
  const lvl = { id: 'nv', label: isGoal ? 'Personal goal level' : 'Level', type: 'select', required: true, options: levelOptions({ scale: typeof M !== 'undefined' && M ? M.scale : [], defs: [] }, admin) };
  if (admin) {
    let res = null;
    const mapped = items.map(i => ({ code: i.code, field: isGoal ? String(i.field || '').replace(/^final_sub:/, 'goal_sub:').replace(/^final_level:/, 'goal_level:') : i.field }));
    const v = await mDialog({
      title: (isGoal ? 'Set personal goal for ' : 'Set level for ') + items.length + ' cells',
      text: 'Year ' + S.year + '. Saved at once, without approval' + (isGoal ? ' or reopening the workflow' : '') + '; every cell gets its own audit line. Cells that cannot be edited (a skill calculated from sub-skills) are skipped.',
      ok: 'Save',
      fields: [lvl, { id: 'reason', label: 'Reason (kept for the next edit)', type: 'textarea', required: true, value: sessionStorage.getItem('sd_direct_reason') || '' }],
      submit: async x => { res = await post('/api/admin/direct-edit-bulk', { year: S.year, cells: mapped, newValue: x.nv, reason: x.reason }); },
    });
    if (!v) return;
    sessionStorage.setItem('sd_direct_reason', v.reason);
    SEL.clear(); selDraw();
    note('Saved ' + res.changed + ' cell(s), ' + res.unchanged + ' unchanged' + (res.skipped.length ? ', ' + res.skipped.length + ' skipped (' + res.skipped.slice(0, 3).map(s => s.code + ': ' + s.message).join('; ') + ')' : ''), true);
    reroute(); return;
  }
  if (new Set(items.map(i => i.code)).size > 1) { note('Select cells of ONE engineer: changes for several engineers cannot share one approval.', false); return; }
  const v = await mDialog({ title: 'Propose a level for ' + items.length + ' cells', text: 'The changes go to your basket. Nothing is sent until you submit the basket.', ok: 'Add to basket', fields: [lvl] });
  if (!v) return;
  const b0 = bkLoad(), live = bkLive(b0);
  if (live && b0.code !== items[0].code) { note('Your basket holds changes for ' + b0.engineer + '. Submit or clear them first.', false); return; }
  let b = live ? b0 : null; const skipped = []; let n = 0;
  for (const i of items) {
    let d;
    try { d = await api('/api/cell-info?code=' + encodeURIComponent(i.code) + '&field=' + encodeURIComponent(i.field)); } catch (e) { skipped.push(i.label); continue; }
    if (!d.canPropose) { skipped.push(i.label + ' (' + (d.why || 'not possible') + ')'); continue; }
    if (d.value != null && d.value !== '' && Number(d.value) === Number(v.nv)) continue;
    if (!b) b = { code: d.code, engineer: d.engineer, year: S.year, as: S.as, approvers: d.approvers, defaultApproverId: d.defaultApproverId, assignedApprover: d.assignedApprover, items: [] };
    b.items = b.items.filter(x => x.field !== i.field).concat([{ field: i.field, label: d.label, old: d.value, nv: Number(v.nv) }]); n++;
  }
  if (b && b.items.length) bkSave(b);
  SEL.clear(); selDraw();
  note(n + ' change(s) added to your basket' + (skipped.length ? '. Skipped: ' + skipped.slice(0, 3).join('; ') : ''), n > 0);
}
document.addEventListener('click', e => {
  const t = e.target.closest && e.target.closest('[data-sel]'); if (!t) return;
  if (t.dataset.sel === 'clear') { SEL.clear(); selDraw(); } else if (t.dataset.sel === 'set_goal') selApply('goal'); else selApply('level');
});
window.addEventListener('hashchange', () => { SEL.clear(); selDraw(); });
setTimeout(() => { const v = document.getElementById('view'); if (v) new MutationObserver(() => { if (SEL.size) selDraw(); }).observe(v, { childList: true, subtree: true }); }, 600);