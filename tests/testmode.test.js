'use strict';
// Test mode (SKILL_TEST_MODE=1): Admin can self-assign as reviewer/approver and run the full workflow, while non-Admin restrictions stay enforced.
const base = process.argv[2];
let pass = 0, fail = 0;
async function call(method, path, as, body) {
  const u = base + path + (path.includes('?') ? '&' : '?') + 'as=' + encodeURIComponent(as) + '&year=2026';
  const opt = { method };
  if (body !== undefined) { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body); }
  const r = await fetch(u, opt); let j = null; try { j = await r.json(); } catch (e) {}
  return { s: r.status, j };
}
function check(n, c, x) { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } }

const ADM = 'admin.1@example.com', ENG = 'eng.a01@example.com';

(async () => {
  let r;
  r = await call('GET', '/api/meta', ADM);
  check('meta reports testMode=true', r.s === 200 && r.j.testMode === true, r.j && r.j.testMode);

  // Admin dropdowns include Admin-only account in test mode
  r = await call('GET', '/api/admin/people', ADM);
  check('admin people dropdowns include Admin in test mode', r.s === 200 && r.j.reviewers.includes(ADM) && r.j.approvers.includes(ADM), { rev: r.j && r.j.reviewers.includes(ADM), app: r.j && r.j.approvers.includes(ADM) });

  // Admin assigns self as reviewer and approver on A01 (and test self-assigning on own Engineer record)
  r = await call('POST', '/api/admin/people/save', ADM, { code: 'A01', reviewerEmail: ADM, approverEmail: ADM, reason: 'test mode self-assign' });
  check('Admin can assign self as reviewer and approver on A01', r.s === 200, r);

  // Set goal deadline so full 6-state flow runs
  const cyc = (await call('GET', '/api/admin/cycles', ADM)).j.cycles.find(c => c.year === 2026);
  r = await call('POST', '/api/admin/cycles/save', ADM, { year: 2026, selfDue: cyc.selfDue, reviewDue: cyc.reviewDue, finalDue: cyc.finalDue, goalDue: cyc.selfDue, confirm: true });
  check('goal deadline set for test mode flow', r.s === 200, r);

  // Pick a Draft engineer
  const drafts = (await call('GET', '/api/engineers?status=Draft', ADM)).j.engineers;
  check('Draft engineer exists', drafts.length > 0, drafts.length);
  const E = drafts[0].code;

  const mkPayload = (form, lv, key) => {
    const out = {};
    form.skills.forEach(k => {
      if (key === 'goal') {
        out[k.code] = k.subs.length ? { goals: Object.fromEntries(k.subs.map(b => [b.id, lv])), ldPlan: 'test plan' } : { target: lv, ldPlan: 'test plan' };
      } else {
        out[k.code] = k.subs.length ? { subs: Object.fromEntries(k.subs.map(b => [b.id, lv])), note: 'test note' } : { level: lv, note: 'test note' };
      }
    });
    return out;
  };

  // Non-admin still cannot edit someone else's form in test mode
  r = await call('GET', '/api/form/' + E, ENG);
  check('non-Admin still denied another engineer form -> 404', r.s === 404, r.s);

  // 1. Personal goals
  let f = (await call('GET', '/api/form/' + E, ADM)).j;
  check('Admin can edit personal goals stage in test mode', f.stage === 'goal' && f.canEdit === true && f.testAdmin === true, { st: f.stage, ce: f.canEdit, ta: f.testAdmin });
  r = await call('POST', '/api/form/' + E + '/submit', ADM, { levels: mkPayload(f, 3, 'goal') });
  check('Admin submits personal goals -> 200', r.s === 200 && r.j.goalsSubmitted === true, r);

  // 2. Goal review
  f = (await call('GET', '/api/form/' + E, ADM)).j;
  check('Admin can confirm goals in test mode', f.stage === 'goal_review' && f.canConfirmGoals === true, { st: f.stage, cg: f.canConfirmGoals });
  r = await call('POST', '/api/form/' + E + '/confirm-goals', ADM, { comment: 'looks good' });
  check('Admin confirms goals -> 200', r.s === 200 && r.j.goalsConfirmed === true, r);

  // 3. Self-evaluation
  f = (await call('GET', '/api/form/' + E, ADM)).j;
  check('Admin can edit self-evaluation in test mode', f.stage === 'self' && f.canEdit === true, { st: f.stage, ce: f.canEdit });
  r = await call('POST', '/api/form/' + E + '/submit', ADM, { levels: mkPayload(f, 3, 'self') });
  check('Admin submits self-evaluation -> SelfEvaluated', r.s === 200 && r.j.status === 'SelfEvaluated', r);

  // 4. Review
  f = (await call('GET', '/api/form/' + E, ADM)).j;
  check('Admin can edit review stage in test mode', f.stage === 'review' && f.canEdit === true, { st: f.stage, ce: f.canEdit });
  r = await call('POST', '/api/form/' + E + '/submit', ADM, { levels: mkPayload(f, 4, 'review') });
  check('Admin submits review -> Reviewed', r.s === 200 && r.j.status === 'Reviewed', r);

  // 5. Final & Approve
  f = (await call('GET', '/api/form/' + E, ADM)).j;
  check('Admin can approve final stage in test mode', f.stage === 'final' && f.canApprove === true, { st: f.stage, ca: f.canApprove });
  r = await call('POST', '/api/form/' + E + '/approve', ADM, { levels: mkPayload(f, 4, 'final') });
  check('Admin approves final levels -> Approved', r.s === 200 && r.j.status === 'Approved', r);

  // 6. Change request self-propose & self-approve by Admin
  const sub = f.skills.find(k => k.subs && k.subs.length).subs[0];
  const ci = (await call('GET', '/api/cell-info?code=' + E + '&field=' + encodeURIComponent('final_sub:' + sub.id), ADM)).j;
  check('cell-info allows Admin to propose in test mode and lists self in approvers', ci.canPropose === true && ci.directEdit === true && ci.approvers.some(p => p.email === ADM), { cp: ci.canPropose, de: ci.directEdit });
  r = await call('POST', '/api/change-requests', ADM, { code: E, field: 'final_sub:' + sub.id, newValue: 5, reason: 'test mode cr' });
  check('Admin proposes change request -> 200', r.s === 200 && r.j.id, r);
  const crId = r.j && r.j.id;
  r = await call('POST', '/api/change-requests/' + crId + '/approve', ENG, {});
  check('non-Admin still cannot approve change request -> 403', r.s === 403, r.s);
  r = await call('POST', '/api/change-requests/' + crId + '/approve', ADM, {});
  check('Admin approves own change request in test mode -> 200', r.s === 200, r);

  // 7. Outgoing E-mail and Teams notifications restricted to SKILL_ADMIN_EMAILS only in test mode
  const ALLOW = ['boot.admin@renesas.com', 'admin.1@example.com'];
  await call('POST', '/api/admin/mail/scan', ADM, {});
  r = await call('GET', '/api/admin/mail?limit=500', ADM);
  check('mail status reports testMode=true and only admin recipients',
    r.s === 200 && r.j.testMode === true && r.j.recent.every(x => ALLOW.includes(x.to_email)),
    { tm: r.j && r.j.testMode, nonAdmin: r.j && r.j.recent.filter(x => !ALLOW.includes(x.to_email)).map(x => x.to_email) });
  r = await call('POST', '/api/admin/mail/test', ADM, { to: ENG });
  check('mail test to non-admin is blocked in test mode -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/mail/test', ADM, { to: ADM });
  check('mail test to SKILL_ADMIN_EMAILS succeeds -> 200', r.s === 200 && r.j.queued === 1, r);

  await call('POST', '/api/admin/teams/scan', ADM, {});
  r = await call('GET', '/api/admin/teams', ADM);
  check('teams status reports testMode=true and queues nothing for non-admins',
    r.s === 200 && r.j.testMode === true && r.j.recent.every(x => ALLOW.includes(x.to_email)),
    { tm: r.j && r.j.testMode, nonAdmin: r.j && r.j.recent.filter(x => !ALLOW.includes(x.to_email)).map(x => x.to_email) });
  r = await call('POST', '/api/admin/teams/test', ADM, { code: 'A01' });
  check('teams test to non-admin is blocked in test mode -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/teams/test', ADM, { code: 'ADM1' });
  check('teams test to SKILL_ADMIN_EMAILS succeeds -> 200', r.s === 200 && r.j.queued === 1, r);
  const nxt = await fetch(base + '/api/teams/next', { headers: { Authorization: 'Bearer test-token-123' } });
  check('teams agent receives only admin card', nxt.status === 200 && nxt.headers.get('x-teams-to') === ADM, { s: nxt.status, to: nxt.headers.get('x-teams-to') });
  if (nxt.status === 200) {
    await fetch(base + '/api/teams/result', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer test-token-123' }, body: JSON.stringify({ results: [{ id: Number(nxt.headers.get('x-teams-id')), ok: true }] }) });
  }

  // 8. Self-assigning Admin as BOTH reviewer & approver sends Approval needed to Admin (bell + mail + Teams) without DeptHead
  const E2 = drafts[1] ? drafts[1].code : null;
  check('second Draft engineer exists for self-notification test', !!E2, drafts.length);
  if (E2) {
    await call('POST', '/api/admin/people/save', ADM, { code: E2, reviewerEmail: ADM, approverEmail: ADM, reason: 'test mode self-notif' });
    let f2 = (await call('GET', '/api/form/' + E2, ADM)).j;
    await call('POST', '/api/form/' + E2 + '/submit', ADM, { levels: mkPayload(f2, 3, 'goal') });
    await call('POST', '/api/form/' + E2 + '/confirm-goals', ADM, { comment: 'ok' });
    f2 = (await call('GET', '/api/form/' + E2, ADM)).j;
    await call('POST', '/api/form/' + E2 + '/submit', ADM, { levels: mkPayload(f2, 3, 'self') });
    f2 = (await call('GET', '/api/form/' + E2, ADM)).j;
    await call('POST', '/api/form/' + E2 + '/submit', ADM, { levels: mkPayload(f2, 4, 'review') });

    const n2 = (await call('GET', '/api/notifications', ADM)).j;
    check('bell todo includes Final approval needed for Admin when reviewer === approver',
      n2.todo.some(i => i.title === 'Final approval needed' && i.href === '#form/' + E2),
      n2.todo.map(i => i.title + ' ' + i.href));

    await call('POST', '/api/admin/mail/scan', ADM, {});
    const m2 = (await call('GET', '/api/admin/mail?limit=500', ADM)).j;
    check('mail scan delivers Approval needed to Admin (no non-admins)',
      m2.recent.some(x => x.to_email === ADM && /^Approval needed:/.test(x.subject)) && m2.recent.every(x => ALLOW.includes(x.to_email)),
      m2.recent.filter(x => /^Approval needed:/.test(x.subject)));

    await call('POST', '/api/admin/teams/scan', ADM, {});
    const cards = [];
    for (let i = 0; i < 30; i++) {
      const tr = await fetch(base + '/api/teams/next', { headers: { Authorization: 'Bearer test-token-123' } });
      if (tr.status !== 200) break;
      const to = tr.headers.get('x-teams-to'), tid = Number(tr.headers.get('x-teams-id')), tx = await tr.text();
      cards.push({ to, tx });
      await fetch(base + '/api/teams/result', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer test-token-123' }, body: JSON.stringify({ results: [{ id: tid, ok: true }] }) });
    }
    check('Teams delivers Approval needed card to Admin only',
      cards.some(c => c.to === ADM && /Approval needed:/.test(c.tx)) && cards.every(c => ALLOW.includes(c.to)),
      cards.map(c => c.to));

    const crCi = (await call('GET', '/api/cell-info?code=' + E + '&field=' + encodeURIComponent('ld_plan:SYN'), ADM)).j;
    const admAp = crCi.approvers.find(p => p.email === ADM);
    const cr2 = await call('POST', '/api/change-requests', ADM, { code: E, field: 'ld_plan:SYN', newValue: 'self cr bell test', reason: 'test bell', approverId: admAp.id });
    const n3 = (await call('GET', '/api/notifications', ADM)).j;
    check('bell todo includes own pending CR Approval request in test mode',
      cr2.s === 200 && n3.todo.some(i => i.title === 'Approval request' && i.key === 'cr:' + cr2.j.id),
      { cr2, todo: n3.todo.map(i => i.key + ':' + i.title) });
  }

  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));
