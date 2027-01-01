// E-mail notifications in dry-run mode (SKILL_MAIL=dry-run, example.com allowed for the test only): the mails are files, nothing is sent.
const fs = require('node:fs');
const path = require('node:path');
const base = process.argv[2];
let pass = 0, fail = 0;
async function call(method, p, as, body) {
  const u = base + p + (p.includes('?') ? '&' : '?') + 'as=' + encodeURIComponent(as);
  const opt = { method };
  if (body !== undefined) { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body); }
  const r = await fetch(u, opt); let j = null; try { j = await r.json(); } catch (e) {}
  return { s: r.status, j };
}
function check(n, c, x) { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } }
const ADM = 'admin.1@example.com', E1 = 'eng.a01@example.com', OPT = 'reviewer.b1@example.com';
(async () => {
  let r = await call('GET', '/api/admin/mail', ADM);
  check('mail status: dry-run, nothing queued yet', r.s === 200 && r.j.mode === 'dry-run' && r.j.from.includes('@'), r);
  r = await call('GET', '/api/admin/mail', E1); check('mail status is Admin only', r.s === 403, r);
  r = await call('POST', '/api/admin/mail/optout', ADM, { code: 'REVB1', optOut: true }); check('opt a reviewer out', r.s === 200, r);
  r = await call('POST', '/api/admin/mail/scan', ADM, {});
  check('first scan queues mails', r.s === 200 && r.j.mode === 'dry-run' && r.j.queued > 0 && r.j.baseline === false, r);
  const first = r.j && r.j.queued;
  r = await call('GET', '/api/admin/mail?limit=500', ADM);
  const rows = r.j.recent, dir = r.j.dir;
  check('every queued mail was written as a dry-run file', r.j.counts.dry === first && !r.j.counts.queued && fs.readdirSync(dir).filter(f => f.endsWith('.eml')).length === first, r.j.counts);
  check('cycle-open mail reaches an engineer', rows.some(x => x.to_email === E1 && /^Skill assessment 2026 is open/.test(x.subject)), rows.slice(0, 3));
  check('a person who opted out gets nothing', !rows.some(x => x.to_email === OPT), rows.filter(x => x.to_email === OPT));
  check('stage, deadline or approval mails exist', rows.some(x => /^(Review needed|Approval needed|Overdue|Due soon)/.test(x.subject)), rows.map(x => x.subject).slice(0, 5));
  { const seen = new Map(); rows.forEach(x => { const k = x.to_email + '|' + x.subject; seen.set(k, (seen.get(k) || 0) + 1); });
    check('nobody gets the same mail twice (an address listed as owner and manager, or as engineer and reviewer, gets one)', [...seen.values()].every(n => n === 1), [...seen.entries()].filter(e => e[1] > 1)); }
  const od = rows.find(x => /^Overdue:/.test(x.subject));
  if (od) check('overdue mails go to the owner AND the manager', rows.filter(x => x.subject === od.subject).length >= 2, rows.filter(x => x.subject === od.subject).map(x => x.to_email));
  const f0 = fs.readFileSync(path.join(dir, fs.readdirSync(dir).filter(f => f.endsWith('.eml'))[0]), 'utf8');
  check('a mail file has From, To, Subject and a text body', /^From: .+@/m.test(f0) && /^To: .+@/m.test(f0) && /^Subject: .+/m.test(f0) && /Content-Type: text\/plain; charset=UTF-8/.test(f0), f0.slice(0, 200));
  r = await call('POST', '/api/admin/mail/scan', ADM, {});
  check('a second scan queues nothing new (no duplicates)', r.s === 200 && r.j.queued === 0, r);
  // ---- change request mails
  r = await call('GET', '/api/cell-info?code=A01&field=ld_plan%3ASYN', E1); const ci = r.j;
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_plan:SYN', newValue: 'mail test plan', reason: 'testing mail', approverId: ci.defaultApproverId });
  check('change request created', r.s === 200 && r.j.id, r);
  const apr = ci.approvers.find(p => p.id === ci.defaultApproverId);
  await call('POST', '/api/admin/mail/scan', ADM, {});
  r = await call('GET', '/api/admin/mail?limit=500', ADM);
  check('the chosen approver gets a "waiting for your approval" mail', r.j.recent.some(x => x.to_email === apr.email && /^Change request waiting for your approval/.test(x.subject)), r.j.recent.slice(0, 3));
  r = await call('POST', '/api/change-requests/' + (await call('GET', '/api/change-requests', E1)).j.requests[0].id + '/approve', apr.email, {});
  check('approver approves', r.s === 200, r);
  await call('POST', '/api/admin/mail/scan', ADM, {});
  r = await call('GET', '/api/admin/mail?limit=500', ADM);
  check('the requester gets an "approved" mail', r.j.recent.some(x => x.to_email === E1 && /^Change request approved/.test(x.subject)), r.j.recent.slice(0, 3));
  // ---- test mail and opt-out
  r = await call('POST', '/api/admin/mail/test', ADM, { to: 'someone@renesas.com' }); check('test mail is queued', r.s === 200 && r.j.queued === 1, r);
  r = await call('POST', '/api/admin/mail/test', ADM, { to: 'not-an-address' }); check('test mail to a bad address -> 400', r.s === 400, r);
  r = await call('POST', '/api/admin/mail/test', ADM, { to: OPT }); check('test mail to an opted-out person -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/mail/test', E1, { to: 'someone@renesas.com' }); check('test mail is Admin only', r.s === 403, r);
  r = await call('POST', '/api/admin/mail/optout', ADM, { code: 'REVB1', optOut: false }); check('opt back in', r.s === 200, r);
  // ---- 3-day due-soon threshold (SKILL_NOW = 2026-12-23T12:00:00)
  r = await call('POST', '/api/admin/cycles/save', ADM, { year: 2026, selfDue: '2026-11-30', reviewDue: '2026-12-15', finalDue: '2026-12-28', confirm: true });
  check('set final_due to 5 days away', r.s === 200, r);
  await call('POST', '/api/admin/mail/scan', ADM, {});
  r = await call('GET', '/api/admin/mail?limit=500', ADM);
  const h5 = await call('GET', '/api/home', 'head.dept@example.com');
  check('5 days away is NOT due soon (mail and /api/home)', !r.j.recent.some(x => /^Due soon:.*2026-12-28/.test(x.subject)) && h5.j.kpi.dueSoon === 0, { dueSoon: h5.j && h5.j.kpi.dueSoon });
  r = await call('POST', '/api/admin/cycles/save', ADM, { year: 2026, selfDue: '2026-11-30', reviewDue: '2026-12-15', finalDue: '2026-12-25', confirm: true });
  check('set final_due to 2 days away', r.s === 200, r);
  await call('POST', '/api/admin/mail/scan', ADM, {});
  r = await call('GET', '/api/admin/mail?limit=500', ADM);
  const h2 = await call('GET', '/api/home', 'head.dept@example.com');
  check('2 days away IS due soon (mail and /api/home)', r.j.recent.some(x => /^Due soon:.*2026-12-25/.test(x.subject)) && h2.j.kpi.dueSoon > 0, { dueSoon: h2.j && h2.j.kpi.dueSoon });
  await call('POST', '/api/admin/cycles/save', ADM, { year: 2026, selfDue: '2026-11-30', reviewDue: '2026-12-15', finalDue: '2026-12-31', confirm: true });
  // ---- Public Active project assignment e-mail notifications
  const capM = await call('GET', '/api/planning/capacity?period=2029-Q4', 'head.dept@example.com');
  const engM = capM.j && capM.j.engineers && capM.j.engineers.find(e => e.code === 'A01');
  if (engM) {
    const pDr = await call('POST', '/api/planning/projects/save', 'head.dept@example.com', {
      name: 'MailAssign-Draft', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 3,
      visibility: 'public', status: 'Draft', demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }],
      roster: [{ employeeId: engM.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const pPv = await call('POST', '/api/planning/projects/save', 'head.dept@example.com', {
      name: 'MailAssign-Priv', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 3,
      visibility: 'private', status: 'Active', demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }],
      roster: [{ employeeId: engM.id, skillCode: 'RTL', allocPct: 50 }],
    });
    await call('POST', '/api/admin/mail/scan', ADM, {});
    r = await call('GET', '/api/admin/mail?limit=500', ADM);
    check('no assignment mail queued for Draft or Private plans',
      !r.j.recent.some(x => /Project assignment: MailAssign-(Draft|Priv)/.test(x.subject)),
      r.j.recent.filter(x => /Project assignment:/.test(x.subject)));

    const pAc = await call('POST', '/api/planning/projects/save', 'head.dept@example.com', {
      name: 'MailAssign-Pub', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 3,
      visibility: 'public', status: 'Active', demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }],
      roster: [{ employeeId: engM.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const s1 = await call('POST', '/api/admin/mail/scan', ADM, {});
    r = await call('GET', '/api/admin/mail?limit=500', ADM);
    const am = r.j.recent.find(x => x.to_email === E1 && /Project assignment: MailAssign-Pub \(50%, 2029-Q4\)/.test(x.subject));
    const amBody = am ? fs.readFileSync(path.join(r.j.dir, String(am.id).padStart(5, '0') + '.eml'), 'utf8') : '';
    check('Public Active assignment queues mail with schedule, skill, and owner',
      s1.j.queued >= 1 && !!am && /MailAssign-Pub/.test(amBody) && /50%/.test(amBody) && /Nov\/M/.test(amBody) && /RTL/.test(amBody) && /Plan owner:/.test(amBody),
      am || r.j.recent.slice(0, 5));

    const s2 = await call('POST', '/api/admin/mail/scan', ADM, {});
    check('second scan does not duplicate assignment mail', s2.j.queued === 0, s2.j);

    await call('POST', '/api/planning/projects/save', 'head.dept@example.com', {
      id: pAc.j.project.id, name: 'MailAssign-Pub', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 3,
      visibility: 'public', status: 'Active', demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }],
      roster: [{ employeeId: engM.id, skillCode: 'RTL', allocPct: 75 }],
    });
    const s3 = await call('POST', '/api/admin/mail/scan', ADM, {});
    r = await call('GET', '/api/admin/mail?limit=500', ADM);
    check('changing assignment % queues updated assignment mail (75%)',
      s3.j.queued >= 1 && r.j.recent.some(x => x.to_email === E1 && /Project assignment: MailAssign-Pub \(75%, 2029-Q4\)/.test(x.subject)),
      r.j.recent.filter(x => /MailAssign-Pub/.test(x.subject)));

    await call('POST', '/api/planning/projects/delete', 'head.dept@example.com', { id: pAc.j.project.id });
    await call('POST', '/api/planning/projects/delete', 'head.dept@example.com', { id: pPv.j.project.id });
    await call('POST', '/api/planning/projects/delete', 'head.dept@example.com', { id: pDr.j.project.id });
  }
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => { console.log('TEST CRASH', e); });