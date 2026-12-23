'use strict';
// Phase 2 UI: assessment form, change requests, audit log. Uses globals from app.js.
async function post(path, body) {
  const u = new URL(path, location.origin);
  if (S.year) u.searchParams.set('year', S.year);
  if (S.as) u.searchParams.set('as', S.as);
  const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  let j = {}; try { j = await r.json(); } catch (e) { /* ignore */ }
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
}
function note(msg, ok) {
  const b = $('#banner');
  b.textContent = msg; b.hidden = false;
  b.style.background = ok ? '#d1fae5' : '#ffe4e6';
  b.style.color = ok ? '#047857' : '#9f1239';
}
const lvSel = (c, v) => '<select data-k="' + esc(c) + '"><option value="">-</option>' + [1, 2, 3, 4, 5].map(n => '<option value="' + n + '"' + (n === v ? ' selected' : '') + '>' + n + '</option>').join('') + '</select>';

async function pageForm(code) {
  $('#banner').removeAttribute('style');
  const f = await api('/api/form/' + encodeURIComponent(code)), e = f.engineer;
  const key = { self: ['self', 'selfNote'], review: ['reviewer', 'reviewerNote'], final: ['final', 'finalNote'] }[f.stage] || [null, null];
  const stageName = { self: 'Self-evaluation', review: 'Review', final: 'Final judgement' }[f.stage] || 'Locked';
  const lvCell = (k, col) => (f.canEdit && key[0] === col ? '<td>' + lvSel(k.code, k[col]) + '</td>' : cell(k[col]));
  const noteCell = k => {
    if (f.canEdit) return '<td class="wrap"><textarea class="ta" data-n="' + esc(k.code) + '" maxlength="1000">' + esc(k[key[1]]) + '</textarea></td>';
    const t = [['Self', k.selfNote], ['Reviewer', k.reviewerNote], ['Final', k.finalNote]].filter(x => x[1]).map(x => esc(x[0]) + ': ' + esc(x[1])).join('<br>');
    return '<td class="wrap">' + (t || '-') + '</td>';
  };
  const canReq = f.cycleState === 'Open' && e.status === 'Approved';
  const b = (id, label) => '<button class="btn" id="' + id + '">' + label + '</button>';
  $('#view').innerHTML =
    '<div class="crumb"><a href="#heatmap">Heatmap</a> &rsaquo; <a href="#engineer/' + esc(e.code) + '">' + esc(e.name) + '</a> &rsaquo; Assessment form ' + f.year + '</div>' +
    '<h2 class="pg">' + esc(e.name) + ' ' + pill(e.status) + '</h2>' +
    '<p class="lead">Stage: ' + stageName + (f.canEdit ? ' (you can edit)' : ' (read-only for you)') + '. Cycle ' + f.year + ' is ' + esc(f.cycleState.toLowerCase()) + '. Levels 1-5, 5 = highest.</p>' +
    (f.sentBack ? '<div class="sent">Sent back by ' + esc(f.sentBack.by) + ' (' + esc(f.sentBack.ts) + '): ' + esc(f.sentBack.comment) + '</div>' : '') +
    '<div class="tabs"><a class="tab" href="#engineer/' + esc(e.code) + '">&larr; Back to engineer</a>' +
    (f.canEdit ? b('bSave', 'Save draft') : '') +
    (f.canSubmit ? b('bSubmit', 'Submit ' + stageName.toLowerCase()) : '') +
    (f.canApprove ? b('bApprove', 'Approve final level') : '') +
    (f.canReject ? b('bReject', 'Send back') : '') + '</div>' +
    '<div class="tblw"><table><thead><tr><th class="l">Skill</th><th>Self</th><th>Reviewer</th><th>Final</th><th class="l">Note / evidence</th>' + (canReq ? '<th>Change</th>' : '') + '</tr></thead><tbody>' +
    f.skills.map(k => '<tr><td class="l">' + esc(k.name) + '</td>' + lvCell(k, 'self') + lvCell(k, 'reviewer') + lvCell(k, 'final') + noteCell(k) +
      (canReq ? '<td><button class="btn" data-rq="' + esc(k.code) + '" data-old="' + (k.final == null ? '' : k.final) + '">Request edit</button></td>' : '') + '</tr>').join('') + '</tbody></table></div>' +
    '<p class="lead" style="margin-top:10px">Edits after approval need the approver&#39;s sign-off. See <a href="#requests">Requests</a>.</p>' + levelLegend();

  const collect = () => {
    const o = {};
    document.querySelectorAll('#view select[data-k]').forEach(s => { const c = s.dataset.k; o[c] = o[c] || {}; o[c].level = s.value === '' ? null : Number(s.value); });
    document.querySelectorAll('#view textarea[data-n]').forEach(t => { const c = t.dataset.n; o[c] = o[c] || {}; o[c].note = t.value; });
    return o;
  };
  const act = async (path, body, msg) => {
    try { await post('/api/form/' + encodeURIComponent(code) + path, body); await pageForm(code); note(msg, true); }
    catch (err) { note(err.message, false); }
  };
  if ($('#bSave')) $('#bSave').onclick = () => act('/save', { levels: collect() }, 'Saved');
  if ($('#bSubmit')) $('#bSubmit').onclick = () => act('/submit', { levels: collect() }, 'Submitted');
  if ($('#bApprove')) $('#bApprove').onclick = () => { if (confirm('Approve the final levels for ' + e.name + '? The record will be locked.')) act('/approve', {}, 'Approved'); };
  if ($('#bReject')) $('#bReject').onclick = () => { const c = prompt('Comment for sending back (required):'); if (c != null) act('/reject', { comment: c }, 'Sent back one step'); };
  document.querySelectorAll('[data-rq]').forEach(el => el.addEventListener('click', async () => {
    const c = el.dataset.rq;
    const nv = prompt('New final level for ' + c + ' (now ' + (el.dataset.old || '-') + '), 1-5:'); if (nv == null) return;
    const reason = prompt('Reason (required):'); if (reason == null) return;
    const ev = prompt('Evidence (optional):') || '';
    try { await post('/api/change-requests', { code: e.code, field: 'final_level:' + c, newValue: Number(nv), reason, evidence: ev }); note('Change request sent to the approver', true); }
    catch (err) { note(err.message, false); }
  }));
}

async function pageRequests() {
  $('#banner').removeAttribute('style');
  const d = await api('/api/change-requests');
  const col = { Pending: '#f59e0b', Approved: '#059669', Rejected: '#e11d48', Cancelled: '#94a3b8' };
  $('#view').innerHTML = '<h2 class="pg">Change requests</h2><p class="lead">Edits after approval. Nothing changes until the approver accepts. Year ' + S.year + ' and earlier requests are listed.</p>' +
    '<div class="tabs">' + exportBar() + '</div>' +
    '<div class="tblw"><table><thead><tr><th>#</th><th>Year</th><th class="l">Engineer</th><th class="l">Field</th><th>Old &rarr; New</th><th class="l">Reason</th><th class="l">Requester</th><th>Status</th><th>Created</th><th>Action</th></tr></thead><tbody>' +
    (d.requests.length ? d.requests.map(r => '<tr><td>' + r.id + '</td><td>' + r.year + '</td><td class="l"><a href="#engineer/' + esc(r.code) + '">' + esc(r.engineer) + '</a></td><td class="l">' + esc(r.field) + '</td><td>' + esc(r.oldValue) + ' &rarr; ' + esc(r.newValue) + '</td>' +
      '<td class="wrap">' + esc(r.reason) + (r.decisionComment ? '<br><i>Decision: ' + esc(r.decisionComment) + '</i>' : '') + '</td><td class="l">' + esc(r.requester) + '</td>' +
      '<td><span class="badge" style="background:' + (col[r.decision] || '#64748b') + '">' + esc(r.decision) + '</span></td><td>' + esc(r.createdAt) + '</td><td>' +
      (r.canDecide ? '<button class="btn" data-cr="approve" data-id="' + r.id + '">Approve</button> <button class="btn" data-cr="reject" data-id="' + r.id + '">Reject</button>' : '') +
      (r.canCancel ? '<button class="btn" data-cr="cancel" data-id="' + r.id + '">Cancel</button>' : '') + '</td></tr>').join('') : '<tr><td colspan="10" class="none">No change requests yet.</td></tr>') + '</tbody></table></div>';
  document.querySelectorAll('[data-cr]').forEach(el => el.addEventListener('click', async () => {
    const a = el.dataset.cr, id = el.dataset.id; let comment = '';
    if (a === 'reject') { comment = prompt('Comment (required):'); if (comment == null) return; }
    try { await post('/api/change-requests/' + id + '/' + a, { comment }); await pageRequests(); note('Request ' + id + ': ' + a + ' done', true); }
    catch (err) { note(err.message, false); }
  }));
}

async function pageAudit() {
  $('#banner').removeAttribute('style');
  const d = await api('/api/audit?limit=200');
  $('#view').innerHTML = '<h2 class="pg">Audit log</h2><p class="lead">Who, when, what changed. Showing ' + d.entries.length + ' of ' + d.total + ' entries (newest first). Visible to Admin and the department head.</p>' +
    '<div class="tabs">' + exportBar() + '</div>' +
    '<div class="tblw"><table><thead><tr><th>Time</th><th class="l">User</th><th class="l">Action</th><th class="l">Object</th><th class="l">Before &rarr; After</th><th>Ver.</th></tr></thead><tbody>' +
    d.entries.map(x => '<tr><td>' + esc(x.ts) + '</td><td class="l">' + esc(x.actor) + '</td><td class="l">' + esc(x.action) + '</td><td class="l">' + esc(x.object) + '</td><td class="l">' + esc(x.before == null || x.before === '' ? '-' : x.before) + ' &rarr; ' + esc(x.after == null || x.after === '' ? '-' : x.after) + '</td><td>' + esc(x.version || '-') + '</td></tr>').join('') + '</tbody></table></div>';
}

window.SDX = { form: pageForm, requests: pageRequests, audit: pageAudit };