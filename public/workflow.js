'use strict';
// Phase 2 UI: assessment form, change requests, audit log. Uses globals from app.js.
async function post(path, body) {
  const u = new URL(path, location.origin);
  if (S.year) u.searchParams.set('year', S.year);
  if (S.authMode === 'email' && S.as) u.searchParams.set('as', S.as);
  const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  let j = {}; try { j = await r.json(); } catch (e) { /* ignore */ }
  if (!r.ok) {
    if (r.status === 401 && M && M.me && M.me.role !== 'Guest' && S.authMode === 'password') { M = null; showLogin(j.error || 'Your session expired. Please sign in again.'); }
    throw new Error(j.error || r.status);
  }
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
  const key = { self: ['self', null], review: ['reviewer', 'reviewerNote'], final: ['final', 'finalNote'] }[f.stage] || [null, null];
  const stageName = { goal: 'Personal goals', goal_review: 'Goal review', self: 'Self-evaluation', review: 'Review', final: 'Final & Approve' }[f.stage] || 'Locked';
  const optList = (v, blank) => '<option value="">' + (blank || '-') + '</option>' + [1, 2, 3, 4, 5].map(n => '<option value="' + n + '"' + (n === v ? ' selected' : '') + '>' + n + '</option>').join('');
  const sel = (attrs, v, blank) => '<select ' + attrs + '>' + optList(v, blank) + '</select>';
  const canReq = f.cycleState === 'Open' && e.status === 'Approved';
  const goalMode = f.stage === 'goal' && f.canEdit;   // first step: the engineer sets a personal goal per sub-skill
  const rq = (field, old) => (canReq ? '<td><button class="btn" data-rq="' + esc(field) + '" data-old="' + (old == null ? '' : old) + '">Request edit</button></td>' : '');
  const canAdminAll = !!f.adminEdit && f.cycleState !== 'Planned';
  const adminAll = canAdminAll && !!(typeof S !== 'undefined' && S.formAdminAll);
  const canLdPlan = !adminAll && f.canEdit && (f.stage === 'goal' || (f.stage === 'self' && !f.goalFlow));
  const canLdActual = !adminAll && f.canEdit && f.stage === 'self';
  const canAdminGoal = !!f.adminEdit && f.cycleState !== 'Planned' && !goalMode && !adminAll;
  const adgBtn = (field, lbl, val) => canAdminGoal
    ? ' <button type="button" class="btn adg-btn" data-adg-f="' + esc(field) + '" data-adg-l="' + esc(lbl) + '" data-adg-v="' + (val == null ? '' : val) + '" title="Edit personal goal directly (Admin)">&#9998;</button>'
    : '';
  const noteCell = k => {
    if (adminAll) {
      return '<td class="wrap">' +
        '<span class="af-note-lbl">Reviewer:</span><textarea class="ta" data-af-rn="' + esc(k.code) + '" maxlength="1000" placeholder="Reviewer comment">' + esc(k.reviewerNote) + '</textarea>' +
        '<span class="af-note-lbl">Approver:</span><textarea class="ta" data-af-fn="' + esc(k.code) + '" maxlength="1000" placeholder="Approver comment">' + esc(k.finalNote) + '</textarea>' +
      '</td>';
    }
    if (f.canEdit && key[1]) {
      const ctx = key[0] === 'final' && k.reviewerNote ? '<div class="revnote-ctx"><b>Reviewer:</b> ' + esc(k.reviewerNote) + '</div>' : '';
      const ph = key[0] === 'final' ? 'Approver comment (required if overriding calculated level or differing >= 2 from reviewer)' : 'Reviewer comment / feedback (optional)';
      return '<td class="wrap">' + ctx + '<textarea class="ta" data-n="' + esc(k.code) + '" maxlength="1000" placeholder="' + ph + '">' + esc(k[key[1]]) + '</textarea></td>';
    }
    const t = [['Reviewer', k.reviewerNote], ['Approver', k.finalNote]].filter(x => x[1]).map(x => '<b>' + x[0] + ':</b> ' + esc(x[1])).join('<br>');
    return '<td class="wrap">' + (t || '-') + '</td>';
  };
  const ldCells = k => {
    if (adminAll) {
      return '<td class="wrap"><textarea class="ta" data-af-ldp="' + esc(k.code) + '" maxlength="500" placeholder="Planned learning">' + esc(k.ldPlan) + '</textarea></td>' +
        '<td class="wrap"><textarea class="ta" data-af-lda="' + esc(k.code) + '" maxlength="500" placeholder="Learning done">' + esc(k.ldActual) + '</textarea></td>';
    }
    return (canLdPlan
      ? '<td class="wrap"><textarea class="ta" data-ldp="' + esc(k.code) + '" maxlength="500" placeholder="Planned learning">' + esc(k.ldPlan) + '</textarea></td>'
      : '<td class="wrap">' + esc(k.ldPlan || '-') + '</td>') +
      (canLdActual
        ? '<td class="wrap"><textarea class="ta" data-lda="' + esc(k.code) + '" maxlength="500" placeholder="Learning done">' + esc(k.ldActual) + '</textarea></td>'
        : '<td class="wrap">' + esc(k.ldActual || '-') + '</td>');
  };
  let body = '';
  f.skills.forEach(k => {
    const has = k.subs.length > 0;
    const tg = adminAll
      ? (has ? cell(k.target) : '<td>' + sel('data-af-k="' + esc(k.code) + '" data-af-col="target"', k.target) + '</td>')
      : ((goalMode && !has) || (f.canEdit && key[0] === 'self' && !f.goalFlow) ? '<td>' + sel('data-tg="' + esc(k.code) + '"', k.target) + '</td>' : (!has && canAdminGoal ? '<td class="c">' + (k.target == null ? '-' : k.target) + adgBtn('goal_level:' + k.code, k.name, k.target) + '</td>' : cell(k.target)));
    const lc = col => {
      if (adminAll) {
        if (has) return col === 'final' ? '<td>' + sel('data-af-ov="' + esc(k.code) + '" title="Leave on calc. to auto-derive from sub-skills, or override 1-5"', k.override ? k.final : null, 'calc.') + '</td>' : cell(k[col]);
        return '<td>' + sel('data-af-k="' + esc(k.code) + '" data-af-col="' + col + '"', k[col]) + '</td>';
      }
      if (!f.canEdit || key[0] !== col) return cell(k[col]);
      if (has) return col === 'final' ? '<td>' + sel('data-ov="' + esc(k.code) + '" title="Leave on calculated unless you override it with a comment"', k.override ? k.final : null, 'calc.') + '</td>' : cell(k[col]);
      return '<td>' + sel('data-k="' + esc(k.code) + '"', k[col]) + '</td>';
    };
    body += '<tr class="' + (has ? 'sec' : '') + '"><td class="l">' + esc(k.name) + (has ? ' <small class="nv">calculated from sub-skills</small>' : '') + (k.override ? ' <span class="badge" style="background:#f59e0b">override</span>' : '') + '</td>' +
      lc('self') + lc('reviewer') + lc('final') + noteCell(k) + ldCells(k) + tg + (!adminAll && canReq ? (has ? '<td></td>' : rq('final_level:' + k.code, k.final)) : '') + '</tr>';
    k.subs.forEach(b => {
      const sc = col => adminAll
        ? '<td class="sbc">' + sel('data-af-sub="' + b.id + '" data-af-k="' + esc(k.code) + '" data-af-col="' + col + '"', b[col]) + '</td>'
        : (f.canEdit && key[0] === col ? '<td class="sbc">' + sel('data-sub="' + b.id + '" data-k="' + esc(k.code) + '"', col === 'final' && b[col] == null ? b.reviewer : b[col]) + '</td>' : cell(b[col]));
      const subLd = adminAll
        ? '<td class="wrap"><textarea class="ta" data-af-sub-ldp="' + b.id + '" data-af-k="' + esc(k.code) + '" maxlength="500" placeholder="Planned learning">' + esc(b.ldPlan) + '</textarea></td>' +
          '<td class="wrap"><textarea class="ta" data-af-sub-lda="' + b.id + '" data-af-k="' + esc(k.code) + '" maxlength="500" placeholder="Learning done">' + esc(b.ldActual) + '</textarea></td>'
        : ((canLdPlan
            ? '<td class="wrap"><textarea class="ta" data-sub-ldp="' + b.id + '" data-k="' + esc(k.code) + '" maxlength="500" placeholder="Planned learning">' + esc(b.ldPlan) + '</textarea></td>'
            : '<td class="wrap">' + esc(b.ldPlan || '-') + '</td>') +
            (canLdActual
              ? '<td class="wrap"><textarea class="ta" data-sub-lda="' + b.id + '" data-k="' + esc(k.code) + '" maxlength="500" placeholder="Learning done">' + esc(b.ldActual) + '</textarea></td>'
              : '<td class="wrap">' + esc(b.ldActual || '-') + '</td>'));
      const gCell = adminAll
        ? '<td class="sbc">' + sel('data-af-sub="' + b.id + '" data-af-k="' + esc(k.code) + '" data-af-col="goal"', b.goal) + '</td>'
        : (goalMode ? '<td class="sbc">' + sel('data-goal="' + b.id + '" data-gk="' + esc(k.code) + '"', b.goal) + '</td>' : (canAdminGoal ? '<td class="c">' + (b.goal == null ? '-' : b.goal) + adgBtn('goal_sub:' + b.id, k.code + ' / ' + b.name, b.goal) + '</td>' : cell(b.goal)));
      body += '<tr class="sub"><td class="l">' + esc(b.name) + ' <small class="nv">' + b.share + '%</small></td>' + sc('self') + sc('reviewer') + sc('final') + '<td></td>' + subLd + gCell + (!adminAll ? rq('final_sub:' + b.id, b.final) : '') + '</tr>';
    });
  });
  const b = (id, label) => '<button class="btn" id="' + id + '">' + label + '</button>';
  const stageHelp = f.stage === 'goal'
    ? ' Set your personal goal (1-5) for every sub-skill and fill in your L&amp;D plan, then submit for reviewer confirmation; L&amp;D actual unlocks in Self-evaluation.'
    : f.stage === 'goal_review'
      ? (f.canConfirmGoals
        ? ' Review the engineer&#39;s personal goals and L&amp;D plan, then Confirm goals (with optional feedback) or Send back with comments.'
        : ' Personal goals and L&amp;D plan are awaiting reviewer confirmation before Self-evaluation opens.')
      : f.stage === 'self'
        ? ' Rate each sub-skill 1-5 (5 = highest) and update L&amp;D actual.' + (f.goalFlow ? ' To adjust Personal goals or L&amp;D plan, click Reopen goals (requires re-confirmation).' : '')
        : ' Rate each sub-skill 1-5 (5 = highest). The skill level is calculated as the weighted mean of its sub-skills, rounded half up' + (key[0] === 'final' ? '; as approver you may override a skill level with a comment' : '') + '.';
  const fmtRec = r => (r && r.name ? r.name + (r.email ? ' (' + r.email + ')' : '') : '');
  const watchNote = (w, rec) => (w && w.name && (!rec || rec.email !== w.email) ? '\nWatcher (' + (w.role || 'Approver') + '): ' + fmtRec(w) : '');
  const watchSuffix = (w, rec) => (w && w.name && (!rec || rec.email !== w.email) ? ' · Watcher: ' + w.name : '');
  const rt = f.routing || {};
  const routeParts = [];
  if (rt.reviewer && rt.reviewer.name) routeParts.push('Reviewer: <b>' + esc(rt.reviewer.name) + '</b>');
  const wt = rt.watcher || rt.approver;
  if (wt && wt.name) routeParts.push('Watcher (' + esc(wt.role || 'Approver') + '): <b>' + esc(wt.name) + '</b>');
  if (f.canConfirmGoals && rt.nextReceiver) routeParts.push('Confirm sends to: <b>' + esc(fmtRec(rt.nextReceiver)) + '</b> (' + esc(rt.nextReceiver.role) + ')');
  else if (f.canSubmit && rt.nextReceiver) routeParts.push('Submit sends to: <b>' + esc(fmtRec(rt.nextReceiver)) + '</b> (' + esc(rt.nextReceiver.role) + ')');
  const stOpts = (f.goalFlow ? ['Draft', 'GoalsReview', 'GoalsSet', 'SelfEvaluated', 'Reviewed', 'Approved'] : ['Draft', 'SelfEvaluated', 'Reviewed', 'Approved']);
  const curDst = e.dstatus || e.status;
  const adminBar = adminAll
    ? '<div class="gedit-bar">' +
        '<span><b>Admin edit all</b> &mdash; edit any stage directly (audited).</span>' +
        '<label style="display:inline-flex;align-items:center;gap:5px;font-weight:700">Status <select id="adFormStatus">' + stOpts.map(s => '<option value="' + s + '"' + (s === curDst ? ' selected' : '') + '>' + esc(STAT[s] || s) + '</option>').join('') + '</select></label>' +
        '<input type="text" id="adFormReason" class="gedit-reason" placeholder="Reason for audit log" value="' + esc(sessionStorage.getItem('sd_direct_reason') || 'Admin full assessment edit') + '">' +
        '<button type="button" class="btn pri" id="bAdminSaveAll">Save all (Admin)</button>' +
        '<button type="button" class="btn" id="bAdminCancelAll">Cancel</button>' +
      '</div>'
    : '';
  $('#view').innerHTML =
    '<div class="crumb"><a href="#heatmap">Heatmap</a> &rsaquo; <a href="#engineer/' + esc(e.code) + '">' + esc(e.name) + '</a> &rsaquo; Assessment form ' + f.year + '</div>' +
    '<h2 class="pg">' + esc(e.name) + ' ' + pill(e.dstatus || e.status, e) + '</h2>' +
    '<p class="lead">Stage: ' + stageName + (adminAll ? ' (Admin edit all)' : f.canEdit ? ' (you can edit)' : f.canConfirmGoals ? ' (review &amp; confirm)' : ' (read-only for you)') + (f.testAdmin ? ' <b>[Admin test mode]</b>' : f.adminEdit && (adminAll || f.canEdit || f.canConfirmGoals) ? ' <b>[Admin]</b>' : '') + '. Cycle ' + f.year + ' is ' + esc(f.cycleState.toLowerCase()) + '.' + (adminAll ? ' Edit Self, Reviewer, Final, Personal goals, Notes, L&amp;D, and Status directly, then click <b>Save all (Admin)</b>.' : stageHelp) + '</p>' +
    (routeParts.length ? '<p class="lead" style="margin-top:-8px">' + routeParts.join(' &middot; ') + '</p>' : '') +
    (f.sentBack ? '<div class="sent"><b>Sent back for revision by ' + esc(f.sentBack.byName || f.sentBack.by) + '</b> (' + esc(f.sentBack.ts) + '): ' + esc(f.sentBack.comment) + '</div>' : '') +
    (f.goalFeedback ? '<div class="gfb"><b>Goal confirmed by ' + esc(f.goalFeedback.byName || f.goalFeedback.by) + '</b> (' + esc(f.goalFeedback.ts) + '): ' + esc(f.goalFeedback.comment) + '</div>' : '') +
    '<div class="tabs"><a class="tab" href="#engineer/' + esc(e.code) + '">&larr; Back to engineer</a>' +
    (!adminAll && f.canEdit ? b('bSave', 'Save draft') : '') + (!adminAll && f.canSubmit ? b('bSubmit', 'Submit ' + stageName.toLowerCase()) : '') +
    (!adminAll && f.canConfirmGoals ? '<button class="btn blue" id="bConfirmGoals">Confirm goals</button>' : '') +
    (!adminAll && f.canEdit && (f.pastYears || []).length && (!f.goalFlow || f.stage === 'goal') ? ' <label>Fill from past year <select id="pastY">' + f.pastYears.map(y => '<option>' + y + '</option>').join('') + '</select></label> ' + b('bPastFill', 'Fill') : '') + (!adminAll && f.canReopenGoals ? b('bReopen', 'Reopen goals') : '') + (!adminAll && f.canApprove ? b('bApprove', 'Final & Approve') : '') + (!adminAll && f.canReject ? b('bReject', 'Send back') : '') +
    (canAdminAll ? '<span class="sp"></span><button type="button" class="btn' + (adminAll ? ' pri' : '') + '" id="bAdminAll" title="Unlock every column (Personal goal, Self, Reviewer, Final, Notes, L&amp;D, and Status) for direct Admin editing">&#9998; ' + (adminAll ? 'Editing all (Admin)' : 'Admin edit all') + '</button>' : '') + '</div>' +
    adminBar +
    '<div class="tblw"><table><thead><tr><th class="l">Skill / sub-skill</th><th>Self</th><th>Reviewer</th><th>Final</th><th class="l">Reviewer / Approver notes</th><th class="l">L&amp;D plan</th><th class="l">L&amp;D actual</th><th title="Your own goal level for this skill. It is not the section or department target (Team targets).">Personal goal</th>' + (!adminAll && canReq ? '<th>Change</th>' : '') + '</tr></thead><tbody>' + body + '</tbody></table></div>' +
    '<p class="lead" style="margin-top:10px">Edits after approval need the approver&#39;s sign-off. See <a href="#requests">Requests</a>.</p>' + levelLegend() + levelDefs(f.skills.map(k => k.code));

  const collect = () => {
    const o = {};
    document.querySelectorAll('#view select[data-sub]').forEach(s => { const c = s.dataset.k; o[c] = o[c] || {}; o[c].subs = o[c].subs || {}; o[c].subs[s.dataset.sub] = s.value === '' ? null : Number(s.value); });
    document.querySelectorAll('#view select[data-k]:not([data-sub])').forEach(s => { const c = s.dataset.k; o[c] = o[c] || {}; o[c].level = s.value === '' ? null : Number(s.value); });
    document.querySelectorAll('#view select[data-tg]').forEach(s => { const c = s.dataset.tg; o[c] = o[c] || {}; o[c].target = s.value === '' ? null : Number(s.value); });
    document.querySelectorAll('#view select[data-goal]').forEach(s => { const c = s.dataset.gk; o[c] = o[c] || {}; o[c].goals = o[c].goals || {}; o[c].goals[s.dataset.goal] = s.value === '' ? null : Number(s.value); });
    document.querySelectorAll('#view select[data-ov]').forEach(s => { const c = s.dataset.ov; o[c] = o[c] || {}; o[c].level = s.value === '' ? null : Number(s.value); });
    document.querySelectorAll('#view textarea[data-n]').forEach(t => { const c = t.dataset.n; o[c] = o[c] || {}; o[c].note = t.value; });
    document.querySelectorAll('#view textarea[data-ldp]').forEach(t => { const c = t.dataset.ldp; o[c] = o[c] || {}; o[c].ldPlan = t.value; });
    document.querySelectorAll('#view textarea[data-lda]').forEach(t => { const c = t.dataset.lda; o[c] = o[c] || {}; o[c].ldActual = t.value; });
    document.querySelectorAll('#view textarea[data-sub-ldp]').forEach(t => { const c = t.dataset.k; o[c] = o[c] || {}; o[c].subLdPlan = o[c].subLdPlan || {}; o[c].subLdPlan[t.dataset.subLdp] = t.value; });
    document.querySelectorAll('#view textarea[data-sub-lda]').forEach(t => { const c = t.dataset.k; o[c] = o[c] || {}; o[c].subLdActual = o[c].subLdActual || {}; o[c].subLdActual[t.dataset.subLda] = t.value; });
    return o;
  };
  const act = async (path, body2, msg) => {
    try { const res = await post('/api/form/' + encodeURIComponent(code) + path, body2); await pageForm(code); note(typeof msg === 'function' ? msg(res) : msg, true); }
    catch (err) { note(err.message, false); }
  };
  if ($('#bPastFill')) $('#bPastFill').onclick = async () => {
    try {
      const p = await api('/api/form/' + encodeURIComponent(code) + '/past?from=' + $('#pastY').value);
      let n = 0;
      const put = (el, v) => { if (el && v != null && v !== '' && el.value === '') { el.value = String(v); n++; } };
      if (f.stage === 'goal') {   // goal step: last year's goal, else last year's final level; plus L&D plan
        p.skills.forEach(k => {
          put(document.querySelector('#view select[data-tg="' + k.code + '"]'), k.target != null ? k.target : k.final);
          put(document.querySelector('#view textarea[data-ldp="' + k.code + '"]'), k.ldPlan);
        });
        document.querySelectorAll('#view select[data-goal]').forEach(s => put(s, p.subGoals && p.subGoals[s.dataset.goal] != null ? p.subGoals[s.dataset.goal] : p.subs[s.dataset.goal]));
      } else p.skills.forEach(k => {
        put(document.querySelector('#view select[data-k="' + k.code + '"]:not([data-sub])'), k.final);
        put(document.querySelector('#view select[data-tg="' + k.code + '"]'), k.target);
        put(document.querySelector('#view textarea[data-ldp="' + k.code + '"]'), k.ldPlan);
        put(document.querySelector('#view textarea[data-lda="' + k.code + '"]'), k.ldActual);
      });
      document.querySelectorAll('#view select[data-sub]').forEach(s => put(s, p.subs[s.dataset.sub]));
      document.querySelectorAll('#view textarea[data-sub-ldp]').forEach(t => put(t, p.subLdPlan && p.subLdPlan[t.dataset.subLdp]));
      document.querySelectorAll('#view textarea[data-sub-lda]').forEach(t => put(t, p.subLdActual && p.subLdActual[t.dataset.subLda]));
      note(n ? 'Filled ' + n + ' empty field(s) from ' + p.from + '. Check them, then Save draft.' : 'Nothing to fill: the editable fields are not empty or ' + p.from + ' has no matching values', n > 0);
    } catch (err) { note(err.message, false); }
  };
  if ($('#bAdminAll')) $('#bAdminAll').onclick = () => { S.formAdminAll = !S.formAdminAll; pageForm(code); };
  if ($('#bAdminCancelAll')) $('#bAdminCancelAll').onclick = () => { S.formAdminAll = false; pageForm(code); };
  if ($('#bAdminSaveAll')) $('#bAdminSaveAll').onclick = async () => {
    const rEl = $('#adFormReason'), reason = rEl ? rEl.value.trim() : '';
    if (!reason) { note('Please enter a reason for the audit log', false); if (rEl) rEl.focus(); return; }
    const skills = {};
    const ensure = c => (skills[c] = skills[c] || {});
    const ensureSub = (c, sid) => { ensure(c).subs = ensure(c).subs || {}; return (ensure(c).subs[sid] = ensure(c).subs[sid] || {}); };
    document.querySelectorAll('#view select[data-af-k][data-af-col]:not([data-af-sub])').forEach(s => {
      ensure(s.dataset.afK)[s.dataset.afCol] = s.value === '' ? null : Number(s.value);
    });
    document.querySelectorAll('#view select[data-af-ov]').forEach(s => {
      ensure(s.dataset.afOv).finalOverride = s.value === '' ? null : Number(s.value);
    });
    document.querySelectorAll('#view select[data-af-sub]').forEach(s => {
      ensureSub(s.dataset.afK, s.dataset.afSub)[s.dataset.afCol] = s.value === '' ? null : Number(s.value);
    });
    document.querySelectorAll('#view textarea[data-af-rn]').forEach(t => { ensure(t.dataset.afRn).reviewerNote = t.value; });
    document.querySelectorAll('#view textarea[data-af-fn]').forEach(t => { ensure(t.dataset.afFn).finalNote = t.value; });
    document.querySelectorAll('#view textarea[data-af-ldp]').forEach(t => { ensure(t.dataset.afLdp).ldPlan = t.value; });
    document.querySelectorAll('#view textarea[data-af-lda]').forEach(t => { ensure(t.dataset.afLda).ldActual = t.value; });
    document.querySelectorAll('#view textarea[data-af-sub-ldp]').forEach(t => { ensureSub(t.dataset.afK, t.dataset.afSubLdp).ldPlan = t.value; });
    document.querySelectorAll('#view textarea[data-af-sub-lda]').forEach(t => { ensureSub(t.dataset.afK, t.dataset.afSubLda).ldActual = t.value; });
    const dstatus = $('#adFormStatus') ? $('#adFormStatus').value : undefined;
    const btn = $('#bAdminSaveAll'); btn.disabled = true; btn.textContent = 'Saving...';
    try {
      const res = await post('/api/admin/direct-edit-form', { code: e.code, year: f.year, dstatus, reason, skills });
      sessionStorage.setItem('sd_direct_reason', reason);
      S.formAdminAll = false;
      await pageForm(code);
      note('Saved all changes (Admin) · ' + res.changed + ' update(s) · Status: ' + (STAT[res.dstatus] || res.status), true);
    } catch (err) {
      btn.disabled = false; btn.textContent = 'Save all (Admin)';
      note(err.message, false);
    }
  };
  if ($('#bReopen')) $('#bReopen').onclick = async () => { if (await mConfirm('Reopen goals', 'Personal goals and L&D plan will reopen for editing and require reviewer confirmation again before self-evaluation. The change is audited.', 'Reopen')) act('/reopen-goals', {}, 'Goals reopened'); };
  if ($('#bSave')) $('#bSave').onclick = () => act('/save', { levels: collect() }, 'Saved');
  if ($('#bSubmit')) $('#bSubmit').onclick = async () => {
    const rec = rt.nextReceiver, w = rt.watcher || rt.approver;
    if (f.stage === 'goal') {
      const ok = await mConfirm('Submit personal goals', 'Submit personal goals and L&D plan for ' + e.name + '?' + (rec ? '\n\nReceiver: ' + fmtRec(rec) + ' (' + rec.role + ')' : '') + watchNote(w, rec) + '\nYour reviewer will check and confirm them before Self-evaluation opens.', 'Submit goals');
      if (ok) act('/submit', { levels: collect() }, r => (r.receiver ? 'Personal goals submitted to ' + fmtRec(r.receiver) + ' for confirmation' + watchSuffix(r.watcher, r.receiver) : 'Personal goals submitted for confirmation'));
    } else if (f.stage === 'self') {
      const ok = await mConfirm('Submit self-evaluation', 'Submit self-evaluation for ' + e.name + '?' + (rec ? '\n\nReceiver: ' + fmtRec(rec) + ' (' + rec.role + ')' : '') + watchNote(w, rec) + '\nYour self-evaluation will be locked until reviewed.', 'Submit');
      if (ok) act('/submit', { levels: collect() }, r => (r.receiver ? 'Submitted to ' + fmtRec(r.receiver) + ' (' + r.receiver.role + ')' + watchSuffix(r.watcher, r.receiver) : 'Submitted'));
    } else if (f.stage === 'review') {
      const ok = await mConfirm('Submit review', 'Submit review for ' + e.name + '?' + (rec ? '\n\nReceiver: ' + fmtRec(rec) + ' (' + rec.role + ')' : '') + '\nYour review will be sent for final approval.', 'Submit');
      if (ok) act('/submit', { levels: collect() }, r => (r.receiver ? 'Submitted to ' + fmtRec(r.receiver) + ' (' + r.receiver.role + ')' : 'Submitted'));
    } else {
      act('/submit', { levels: collect() }, r => (r.receiver ? 'Submitted to ' + fmtRec(r.receiver) : 'Submitted'));
    }
  };
  if ($('#bConfirmGoals')) $('#bConfirmGoals').onclick = async () => {
    const rec = rt.nextReceiver, w = rt.watcher || rt.approver;
    const v = await mDialog({ title: 'Confirm personal goals', text: 'Confirm personal goals and L&D plan for ' + e.name + '?' + (rec ? '\n\nReceiver: ' + fmtRec(rec) : '') + watchNote(w, rec) + '\nSelf-evaluation will unlock for ' + e.name + '.', ok: 'Confirm goals', fields: [{ id: 'c', label: 'Feedback (optional)', type: 'textarea' }] });
    if (v) act('/confirm-goals', { comment: v.c }, r => (r.receiver ? 'Personal goals confirmed — Self-evaluation unlocked for ' + fmtRec(r.receiver) + watchSuffix(r.watcher, r.receiver) : 'Personal goals confirmed'));
  };
  if ($('#bApprove')) $('#bApprove').onclick = async () => { if (await mConfirm('Final & Approve', 'Set final levels and approve for ' + e.name + '?\n\nFinal levels will become official and visible to ' + e.name + '. The record will be locked.', 'Final & Approve')) act('/approve', { levels: collect() }, r => (r.receiver ? 'Approved — final levels released to ' + fmtRec(r.receiver) : 'Approved')); };
  if ($('#bReject')) $('#bReject').onclick = async () => {
    const w = rt.watcher || rt.approver;
    if (f.stage === 'goal_review') {
      const v = await mDialog({ title: 'Send back personal goals', text: 'Will be sent back to ' + e.name + ' (Engineer) to revise personal goals and L&D plan.' + watchNote(w, { email: e.email }), ok: 'Send back', fields: [{ id: 'c', label: 'Feedback / comment', type: 'textarea', required: true }] });
      if (v) act('/reject', { comment: v.c }, r => (r.receiver ? 'Sent back to ' + fmtRec(r.receiver) + watchSuffix(r.watcher, r.receiver) : 'Sent back'));
      return;
    }
    const target = f.stage === 'review' ? e.name + ' (Engineer)' : (f.stage === 'final' && rt.reviewer ? fmtRec(rt.reviewer) + ' (Reviewer)' : 'the previous owner');
    const recEmail = f.stage === 'review' ? e.email : (rt.reviewer ? rt.reviewer.email : '');
    const v = await mDialog({ title: 'Send back one step', text: 'Will be sent back to ' + target + '.' + watchNote(w, { email: recEmail }) + ' They will be notified and must resubmit.', ok: 'Send back', fields: [{ id: 'c', label: 'Comment', type: 'textarea', required: true }].concat(f.goalFlow && f.stage === 'review' ? [{ id: 'g', label: 'Also reopen the personal goals?', type: 'select', options: [{ v: 'no', l: 'No' }, { v: 'yes', l: 'Yes' }] }] : []) });
    if (v) act('/reject', { comment: v.c, reopenGoals: v.g === 'yes' }, r => (r.receiver ? 'Sent back to ' + fmtRec(r.receiver) + watchSuffix(r.watcher, r.receiver) : 'Sent back one step'));
  };
  document.querySelectorAll('[data-rq]').forEach(el => el.addEventListener('click', async () => {
    const field = el.dataset.rq;
    const sm = /^final_sub:(\d+)$/.exec(field), km = /^final_level:([A-Za-z0-9_]+)$/.exec(field);
    let skCode = km ? km[1] : null, subName = null;
    if (sm) {
      const skObj = f.skills.find(k => k.subs.some(b => String(b.id) === sm[1]));
      if (skObj) { skCode = skObj.code; const b = skObj.subs.find(x => String(x.id) === sm[1]); subName = b ? b.name : null; }
    }
    const defs = skCode && M && M.levelDefs ? M.levelDefs.filter(d => !d.skill || (d.skill === skCode && (d.subId == null || (sm && String(d.subId) === sm[1])))) : [];
    const dd = { kind: 'level', skill: skCode, subName, defs, scale: M ? M.scale : [] };
    const opts = typeof levelOptions === 'function' ? levelOptions(dd, false) : [{ v: '', l: 'Select...' }].concat([5, 4, 3, 2, 1].map(n => ({ v: String(n), l: String(n) })));
    const html = typeof cellDefsBlock === 'function' ? cellDefsBlock(dd, el.dataset.old) : '';
    const rv = await mDialog({ title: 'Request an edit', text: e.name + ' (final level now ' + (el.dataset.old || '-') + '). Nothing changes until the approver accepts it.', ok: 'Send request', fields: [{ id: 'nv', label: 'New level', type: 'select', required: true, options: opts }, { id: 'reason', label: 'Reason', type: 'textarea', required: true }, { id: 'ev', label: 'Evidence (optional)', type: 'textarea' }], html, onOpen: typeof bindDefHighlight === 'function' ? bindDefHighlight : undefined }); if (!rv) return; const nv = rv.nv;
    const reason = rv.reason;
    const ev = rv.ev || '';
    try { await post('/api/change-requests', { code: e.code, field, newValue: Number(nv), reason, evidence: ev }); note('Change request sent to the approver', true); }
    catch (err) { note(err.message, false); }
  }));
  document.querySelectorAll('[data-adg-f]').forEach(el => el.addEventListener('click', async () => {
    const field = el.dataset.adgF, lbl = el.dataset.adgL, oldV = el.dataset.adgV;
    const sm = /^goal_sub:(\d+)$/.exec(field), km = /^goal_level:([A-Za-z0-9_]+)$/.exec(field);
    let skCode = km ? km[1] : null, subName = null;
    if (sm) {
      const skObj = f.skills.find(k => k.subs.some(b => String(b.id) === sm[1]));
      if (skObj) { skCode = skObj.code; const b = skObj.subs.find(x => String(x.id) === sm[1]); subName = b ? b.name : null; }
    }
    const defs = skCode && M && M.levelDefs ? M.levelDefs.filter(d => !d.skill || (d.skill === skCode && (d.subId == null || (sm && String(d.subId) === sm[1])))) : [];
    const dd = { kind: 'level', skill: skCode, subName, defs, scale: M ? M.scale : [] };
    const opts = typeof levelOptions === 'function' ? levelOptions(dd, true) : [{ v: '', l: 'Select...' }].concat([5, 4, 3, 2, 1].map(n => ({ v: String(n), l: String(n) }))).concat([{ v: '0', l: '(clear this goal)' }]);
    const html = typeof cellDefsBlock === 'function' ? cellDefsBlock(dd, oldV) : '';
    const rv = await mDialog({
      title: 'Edit personal goal (Admin)',
      text: e.name + ' / ' + lbl + ' - ' + f.year + '\nCurrent personal goal: ' + (oldV || '-') + '\nSaved at once, without reopening the workflow, and written to the audit log.',
      ok: 'Save goal',
      fields: [
        { id: 'nv', label: 'New personal goal', type: 'select', required: true, options: opts },
        { id: 'reason', label: 'Reason (kept for the next edit)', type: 'textarea', required: true, value: sessionStorage.getItem('sd_direct_reason') || '' },
      ],
      html,
      onOpen: typeof bindDefHighlight === 'function' ? bindDefHighlight : undefined,
      submit: x => post('/api/admin/direct-edit', { code: e.code, year: f.year, field, newValue: x.nv, reason: x.reason }),
    });
    if (!rv) return;
    sessionStorage.setItem('sd_direct_reason', rv.reason);
    await pageForm(code);
    note('Saved personal goal: ' + lbl, true);
  }));
}

async function pageRequests() {
  $('#banner').removeAttribute('style');
  const d = await api('/api/change-requests');
  const col = { Pending: '#f59e0b', Approved: '#059669', Rejected: '#e11d48', Cancelled: '#94a3b8' };
  const bseen = new Set(), bcount = {}; d.requests.forEach(r => { if (r.batchId && r.canDecide) bcount[r.batchId] = (bcount[r.batchId] || 0) + 1; });
  $('#view').innerHTML = '<h2 class="pg">Change requests</h2><p class="lead">Edits after approval. Nothing changes until the approver accepts. Year ' + S.year + ' and earlier requests are listed.</p>' +
    '<div class="tabs">' + exportBar() + '</div>' +
    '<div class="tblw"><table><thead><tr><th>#</th><th>Year</th><th class="l">Engineer</th><th class="l">Field</th><th>Old &rarr; New</th><th class="l">Reason</th><th class="l">Requester</th><th>Status</th><th>Created</th><th>Action</th></tr></thead><tbody>' +
    (d.requests.length ? d.requests.map(r => '<tr><td>' + r.id + '</td><td>' + r.year + '</td><td class="l"><a href="#engineer/' + esc(r.code) + '">' + esc(r.engineer) + '</a></td><td class="l">' + esc(r.field) + (r.batchId ? ' <small class="nv">batch ' + r.batchId + '</small>' : '') + '</td><td>' + esc(r.oldValue) + ' &rarr; ' + esc(r.newValue) + '</td>' +
      '<td class="wrap">' + esc(r.reason) + (r.decisionComment ? '<br><i>Decision: ' + esc(r.decisionComment) + '</i>' : '') + '</td><td class="l">' + esc(r.requester) + '</td>' +
      '<td><span class="badge" style="background:' + (col[r.decision] || '#64748b') + '">' + esc(r.decision) + '</span></td><td>' + esc(r.createdAt) + '</td><td>' +
      (r.canDecide ? '<button class="btn" data-cr="approve" data-id="' + r.id + '">Approve</button> <button class="btn" data-cr="reject" data-id="' + r.id + '">Reject</button>' : '') +
      (r.canDecide && r.batchId && bcount[r.batchId] > 1 && !bseen.has(r.batchId) && bseen.add(r.batchId) ? ' <button class="btn" data-cb="approve" data-id="' + r.batchId + '">Approve all ' + bcount[r.batchId] + '</button> <button class="btn" data-cb="reject" data-id="' + r.batchId + '">Reject all</button>' : '') +
      (r.canCancel ? '<button class="btn" data-cr="cancel" data-id="' + r.id + '">Cancel</button>' : '') + (r.canRevise ? ' <button class="btn pri" data-rv="' + r.id + '" title="Put the rejected change back in your basket, edit it and send it again">Revise and resend</button>' : '') + '</td></tr>').join('') : '<tr><td colspan="10" class="none">No change requests yet.</td></tr>') + '</tbody></table></div>';
  document.querySelectorAll('[data-cr]').forEach(el => el.addEventListener('click', async () => {
    const a = el.dataset.cr, id = el.dataset.id; let comment = '';
    if (a === 'reject') { const v = await mDialog({ title: 'Reject request ' + id, ok: 'Reject', danger: true, fields: [{ id: 'c', label: 'Comment', type: 'textarea', required: true }] }); if (!v) return; comment = v.c; }
    else if (a === 'approve') { const v = await mDialog({ title: 'Approve request ' + id, ok: 'Approve', fields: [{ id: 'c', label: 'Comment for the requester (optional)', type: 'textarea' }] }); if (!v) return; comment = v.c; }
    try { await post('/api/change-requests/' + id + '/' + a, { comment }); await pageRequests(); note('Request ' + id + ': ' + a + ' done', true); }
    catch (err) { note(err.message, false); }
  }));
}

document.addEventListener('click', async e => {
  const b = e.target.closest && e.target.closest('[data-cb]'); if (!b) return;
  const a = b.dataset.cb, id = b.dataset.id;
  const v = await mDialog({ title: (a === 'approve' ? 'Approve' : 'Reject') + ' the whole batch', text: 'Every pending line of batch ' + id + ' is decided together.', ok: a === 'approve' ? 'Approve all' : 'Reject all', danger: a === 'reject', fields: [{ id: 'c', label: a === 'reject' ? 'Comment' : 'Comment for the requester (optional)', type: 'textarea', required: a === 'reject' }] });
  if (!v) return;
  try { await post('/api/change-requests/batch/' + id + '/' + a, { comment: v.c }); await pageRequests(); note('Batch ' + id + ': ' + a + ' done', true); }
  catch (err) { note(err.message, false); }
});
document.addEventListener('click', e => { const b = e.target.closest && e.target.closest('[data-rv]'); if (b && typeof reviseRequest === 'function') reviseRequest(Number(b.dataset.rv)); });
async function pageAudit() {
  $('#banner').removeAttribute('style');
  const d = await api('/api/audit?limit=200');
  $('#view').innerHTML = '<h2 class="pg">Audit log</h2><p class="lead">Who, when, what changed. Showing ' + d.entries.length + ' of ' + d.total + ' entries (newest first). Visible to Admin and the department head.</p>' +
    '<div class="tabs">' + exportBar() + '</div>' +
    '<div class="tblw"><table><thead><tr><th>Time</th><th class="l">User</th><th class="l">Action</th><th class="l">Object</th><th class="l">Before &rarr; After</th><th>Ver.</th></tr></thead><tbody>' +
    d.entries.map(x => '<tr><td>' + esc(x.ts) + '</td><td class="l">' + esc(x.actor) + '</td><td class="l">' + esc(x.action) + '</td><td class="l">' + esc(x.object) + '</td><td class="l">' + esc(x.before == null || x.before === '' ? '-' : x.before) + ' &rarr; ' + esc(x.after == null || x.after === '' ? '-' : x.after) + '</td><td>' + esc(x.version || '-') + '</td></tr>').join('') + '</tbody></table></div>';
}

window.SDX = { form: pageForm, requests: pageRequests, audit: pageAudit };