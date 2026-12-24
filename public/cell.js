'use strict';
// Per-cell flow on any cell with data-ce: hover = tooltip (data-tip), click = details panel, "Propose changes" = request to an approver.
// Uses globals of app.js, workflow.js and modal.js: api, post, note, esc, STAT, mDialog, ceAttr.
function ldTd(e, kind) {
  const v = kind === 'plan' ? e.ldPlan : e.ldActual;
  if (!e.ldSkill) return '<td class="wrap">' + esc(v || '-') + '</td>';
  return '<td class="wrap ce"' + ceAttr(e.code, 'ld_' + kind + ':' + e.ldSkill, e.name + ' / L&D ' + kind + ' / ' + e.ldSkill, v || '') + '>' + esc(v || '-') + '</td>';
}
function ldSpan(code, name, s, kind) {
  const v = kind === 'plan' ? s.ldPlan : s.ldActual;
  return '<em class="ldv ce"' + ceAttr(code, 'ld_' + kind + ':' + s.code, name + ' / L&D ' + kind + ' / ' + s.name, v || '') + '>' + esc(v || '-') + '</em>';
}
// step 2: details panel. Resolves 'propose' or null.
function cellPanel(d) {
  return new Promise(resolve => {
    const ov = document.createElement('div'); ov.className = 'mov';
    const lv = d.levelInfo, empty = x => x == null || x === '';
    const shown = d.kind === 'level' ? (empty(d.value) ? '-' : d.value + (lv ? ' - ' + lv.name : '')) : (empty(d.value) ? '-' : d.value);
    const kv = (k, v) => '<dt>' + esc(k) + '</dt><dd>' + esc(empty(v) ? '-' : v) + '</dd>';
    ov.innerHTML = '<div class="mdlg cpanel" role="dialog" aria-modal="true"><h3>' + esc(d.label) + '</h3><p class="mtext">' + esc(d.engineer) + '</p>' +
      '<h4 class="cph">Summary</h4><dl class="ckv">' + kv(d.kind === 'level' ? 'Final level' : 'Current value', shown) + kv('Assessment status', STAT[d.status] || d.status) + kv('Cycle', d.cycleState) + kv('Assigned approver', d.assignedApprover) + '</dl>' +
      (lv && lv.evidence ? '<h4 class="cph">Evidence expected at this level</h4><p class="cpt">' + esc(lv.evidence) + '</p>' : '') +
      (lv && lv.descriptor ? '<h4 class="cph">Details</h4><p class="cpt">' + esc(lv.descriptor) + '</p>' : '') +
      (d.pending ? '<div class="cpend">Pending approval, awaiting ' + esc(d.pending.awaiting || 'an approver') + '. Proposed: ' + esc(d.pending.newValue) + ' (by ' + esc(d.pending.requester) + '). Reason: ' + esc(d.pending.reason) + '</div>' : '') +
      (!d.canPropose && d.why && !d.pending ? '<div class="cwhy">' + esc(d.why) + '</div>' : '') +
      '<div class="mb"><button type="button" class="btn" data-c="close">Close</button><button type="button" class="btn pri" data-c="propose"' + (d.canPropose ? '' : ' disabled') + '>Propose changes</button></div></div>';
    document.body.appendChild(ov);
    function close(v) { document.removeEventListener('keydown', onKey, true); ov.remove(); resolve(v); }
    function onKey(e) { if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(null); } }
    document.addEventListener('keydown', onKey, true);
    ov.addEventListener('mousedown', e => { if (e.target === ov) close(null); });
    ov.addEventListener('click', e => { const b = e.target.closest && e.target.closest('[data-c]'); if (b && !b.disabled) close(b.dataset.c === 'propose' ? 'propose' : null); });
    const pb = ov.querySelector('[data-c=propose]'); (pb && !pb.disabled ? pb : ov.querySelector('[data-c=close]')).focus();
  });
}
// step 3: Current vs Proposed, evidence, reason, approver; ends with "Pending approval, awaiting <name>"
async function proposeCell(d) {
  const cur = d.value == null || d.value === '' ? '(empty)' : String(d.value);
  const nv = d.kind === 'level' ? { id: 'nv', label: 'Proposed level', type: 'select', required: true, options: [{ v: '', l: 'Select...' }].concat([5, 4, 3, 2, 1].map(n => ({ v: String(n), l: String(n) }))) }
    : d.kind === 'number' ? { id: 'nv', label: 'Proposed experience (years)', type: 'number', required: true }
    : { id: 'nv', label: 'Proposed text', type: 'textarea', required: true, value: d.value || '' };
  const aps = d.approvers.slice().sort((a, b) => (a.id === d.defaultApproverId ? -1 : b.id === d.defaultApproverId ? 1 : 0));
  const ap = { id: 'ap', label: 'Approver', type: 'select', options: aps.length ? aps.map(p => ({ v: String(p.id), l: p.name + (p.name === d.assignedApprover ? ' (assigned)' : '') })) : [{ v: '', l: 'Any authorised approver' }] };
  const v = await mDialog({
    title: 'Propose changes', text: d.label + '\nCurrent: ' + cur + '\nNothing changes until the approver accepts it.', ok: 'Submit for approval',
    fields: [nv, { id: 'ev', label: 'Evidence (optional)', type: 'textarea' }, { id: 'reason', label: 'Reason', type: 'textarea', required: true }, ap],
    submit: x => post('/api/change-requests', { code: d.code, field: d.field, newValue: d.kind === 'text' ? x.nv : Number(x.nv), reason: x.reason, evidence: x.ev, approverId: x.ap ? Number(x.ap) : undefined }),
  });
  if (!v) return;
  const who = aps.find(p => String(p.id) === v.ap);
  await mDialog({ title: 'Request sent', text: 'Pending approval, awaiting ' + (who ? who.name : (d.assignedApprover || 'an approver')) + '.', ok: 'OK' });
}
async function openCell(code, field, label) {
  let d;
  try { d = await api('/api/cell-info?code=' + encodeURIComponent(code) + '&field=' + encodeURIComponent(field)); }
  catch (e) { note(e.message || String(e), false); return; }
  if ((await cellPanel(d)) === 'propose') await proposeCell(d);
}