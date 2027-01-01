// Teams agent: SKILL_TEAMS=agent. The server queues cards, never posts; token-protected endpoints hand them to tools/teams_agent.csh.
const base = process.argv[2]; let pass = 0, fail = 0;
const TOKEN = 'test-token-123';
const check = (n, c, x) => { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } };
async function nx(tok, p) {   // tok: undefined = the right token, null = no header
  const h = {}; if (tok !== null) h.Authorization = 'Bearer ' + (tok === undefined ? TOKEN : tok);
  const r = await fetch(base + (p || '/api/teams/next'), { headers: h });
  const text = r.status === 200 ? await r.text() : '';
  return { s: r.status, id: r.headers.get('x-teams-id'), to: r.headers.get('x-teams-to'), hook: r.headers.get('x-teams-hook'), text };
}
async function res(items, tok) {
  const h = { 'Content-Type': 'application/json' }; if (tok !== null) h.Authorization = 'Bearer ' + (tok === undefined ? TOKEN : tok);
  const r = await fetch(base + '/api/teams/result', { method: 'POST', headers: h, body: JSON.stringify({ results: items }) });
  let j = null; try { j = await r.json(); } catch (e) {} return { s: r.status, j };
}
(async () => {
  let r = await nx(null);
  check('next without a token -> 401', r.s === 401, r);
  r = await nx('wrong-token');
  check('next with a wrong token -> 401', r.s === 401, r);
  r = await res([], 'wrong-token');
  check('result with a wrong token -> 401', r.s === 401, r);
  r = await nx(undefined, '/api/teams/nothing');
  check('unknown teams path -> 404', r.s === 404, r);

  const first = await nx();
  let card = null; try { card = JSON.parse(first.text); } catch (e) { /* not JSON */ }
  check('next returns one card with id and recipient headers', first.s === 200 && /^\d+$/.test(first.id) && /@/.test(first.to) && !!card, first);
  check('it is an Adaptive Card message with a digest text', !!card && card.type === 'message' && card.attachments[0].contentType === 'application/vnd.microsoft.card.adaptive' && /Skill Dashboard/.test(first.text) && /open item/.test(first.text), first.text.slice(0, 300));
  const again = await nx();
  check('next does not consume it', again.s === 200 && again.id === first.id, again);

  r = await res([{ id: Number(first.id), ok: false, skip: true, error: 'no webhook for this person' }]);
  check('a person without a webhook is reported as skipped', r.s === 200 && r.j.skipped === 1, r.j);
  const second = await nx();
  check('the skipped one is not offered again', second.s === 200 && second.id !== first.id, [first.id, second.id]);

  for (let i = 0; i < 4; i++) r = await res([{ id: Number(second.id), ok: false, error: 'Teams answered HTTP 500' }]);
  check('failed posts are requeued', r.s === 200 && r.j.requeued === 1, r.j);
  r = await res([{ id: Number(second.id), ok: false, error: 'Teams answered HTTP 500' }]);
  check('the fifth failure marks it failed', r.s === 200 && r.j.failed === 1, r.j);

  // webhook links stored by Admin: Admin only, https only, never shown again, handed to the agent in a header
  const adm = async (m, p, b) => { const x = await fetch(base + p + '?as=admin.1%40example.com&year=2026', { method: m, headers: b ? { 'Content-Type': 'application/json' } : {}, body: b ? JSON.stringify(b) : undefined }); const tx = await x.text(); let j = null; try { j = JSON.parse(tx); } catch (e) { /* not JSON */ } return { s: x.status, j, tx }; };
  r = await fetch(base + '/api/admin/teams?as=eng.a01%40example.com&year=2026');
  check('an engineer cannot open the Teams admin page -> 403', r.status === 403, r.status);
  const nxt = await nx();
  check('a card is still queued for the webhook test', nxt.s === 200, nxt);
  let v = await adm('GET', '/api/admin/teams');
  const person = v.j && v.j.people && v.j.people.find(p => p.email === nxt.to);
  check('the Teams admin page lists people and shows no link', v.s === 200 && !!person && person.hasWebhook === false && v.j.mode === 'agent', v.tx.slice(0, 200));
  let w = await adm('POST', '/api/admin/teams/hook', { code: person.code, url: 'http://insecure.example/hook' });
  check('a link that is not https -> 400', w.s === 400, w);
  w = await adm('POST', '/api/admin/teams/hook', { code: person.code, url: 'https://hooks.example.test/flow?sig=SECRET123' });
  check('an https link is saved', w.s === 200 && w.j.set === true, w);
  v = await adm('GET', '/api/admin/teams');
  check('the link is never returned, only set / not set', v.s === 200 && v.j.people.find(p => p.code === person.code).hasWebhook === true && !v.tx.includes('SECRET123'), v.tx.slice(0, 200));
  const au = await adm('GET', '/api/audit');
  check('the audit log notes the change but not the link', au.s === 200 && au.tx.includes('Teams webhook set') && !au.tx.includes('SECRET123'), au.tx.slice(0, 200));
  const withHook = await nx();
  check('the agent gets the personal link together with the card', withHook.s === 200 && withHook.id === nxt.id && withHook.hook === 'https://hooks.example.test/flow?sig=SECRET123', [withHook.id, nxt.id, withHook.hook]);
  w = await adm('POST', '/api/admin/teams/hook', { code: person.code, url: '' });
  check('removing the link works', w.s === 200 && w.j.set === false, w);
  const noHook = await nx();
  check('without a link no hook header is sent', noHook.s === 200 && !noHook.hook, noHook);
  w = await adm('POST', '/api/admin/teams/hook', { code: 'NOPE', url: '' });
  check('unknown person -> 404', w.s === 404, w);
  const seen = [], recipients = []; let guard = 0, cur = await nx();
  while (cur.s === 200 && guard++ < 400) { seen.push(cur.text); recipients.push(cur.to); await res([{ id: Number(cur.id), ok: true }]); cur = await nx(); }
  check('the queue drains: 204 when nothing is left', cur.s === 204 && seen.length >= 3, [cur.s, seen.length]);
  check('one digest per person', new Set(recipients).size === recipients.length, recipients);
  check('cards carry no values or arrows (titles, counts and a link only)', seen.every(t => !/->/.test(t) && !/final_level/.test(t) && !/Reason/.test(t)), seen.find(t => /->|final_level|Reason/.test(t)));
  r = await res([{ id: Number(first.id), ok: true }, { id: 999999, ok: true }, null]);
  check('reports for done or unknown ids are ignored', r.s === 200 && r.j.ignored === 3 && r.j.sent === 0, r.j);
  w = await adm('POST', '/api/admin/teams/optout', { code: person.code, optOut: true });
  check('opt-out is saved', w.s === 200 && w.j.optOut === true, w);
  v = await adm('GET', '/api/admin/teams');
  check('the Teams page shows the opt-out and the digest setting', v.s === 200 && v.j.people.find(p => p.code === person.code).optOut === true && v.j.digest === true, v.tx.slice(0, 200));
  w = await adm('POST', '/api/admin/teams/test', { code: person.code });
  check('an opted-out person gets no test message -> 409', w.s === 409, w);
  w = await adm('POST', '/api/admin/teams/optout', { code: person.code, optOut: false });
  check('opt back in', w.s === 200 && w.j.optOut === false, w);
  w = await adm('POST', '/api/admin/teams/test', { code: person.code });
  check('a test message can be queued for a person', w.s === 200 && w.j.queued === 1, w);
  const tm = await nx();
  check('the test message is the next card for that person', tm.s === 200 && tm.to === person.email && /Test message/.test(tm.text), tm);
  if (tm.s === 200) await res([{ id: Number(tm.id), ok: true }]);

  // ---- event parity with E-mail (privacy-safe Adaptive Cards for every workflow & change-request event)
  const callApi = async (m, p, as, b) => {
    const u = base + p + (p.includes('?') ? '&' : '?') + 'as=' + encodeURIComponent(as) + '&year=2026';
    const x = await fetch(u, { method: m, headers: b !== undefined ? { 'Content-Type': 'application/json' } : {}, body: b !== undefined ? JSON.stringify(b) : undefined });
    const tx = await x.text(); let j = null; try { j = JSON.parse(tx); } catch (e) {} return { s: x.status, j, tx };
  };
  const drain = async () => {
    const out = []; let g = 0, c = await nx();
    while (c.s === 200 && g++ < 200) { out.push(c); await res([{ id: Number(c.id), ok: true }]); c = await nx(); }
    return out;
  };
  const a18Form = await callApi('GET', '/api/form/A18', 'eng.a18@example.com');
  const pn = {}; a18Form.j.skills.forEach(k => { pn[k.code] = { subs: Object.fromEntries(k.subs.map(b => [b.id, 3])) }; });
  r = await callApi('POST', '/api/form/A18/submit', 'eng.a18@example.com', { levels: pn });
  check('A18 submits self-evaluation for Teams parity test', r.s === 200, r.tx.slice(0, 200));
  r = await adm('POST', '/api/admin/teams/scan', {});
  check('Teams scan queues event cards', r.s === 200 && r.j.queued > 0, r.j);
  let evCards = await drain();
  check('Review needed card queued for reviewer only (no approver/DeptHead watcher spam)',
    evCards.some(c => c.to === 'reviewer.a1@example.com' && /Review needed:/.test(c.text)) &&
    !evCards.some(c => c.to === 'manager.a@example.com' && /Review needed:/.test(c.text)) &&
    !evCards.some(c => c.to === 'head.dept@example.com' && /Review needed:/.test(c.text)),
    evCards.map(c => c.to + ':' + JSON.parse(c.text).attachments[0].content.body[1].text));

  r = await callApi('POST', '/api/form/A18/submit', 'reviewer.a1@example.com', { levels: pn });
  check('reviewer submits review for A18', r.s === 200, r.tx.slice(0, 200));
  await adm('POST', '/api/admin/teams/scan', {});
  evCards = await drain();
  check('Approval needed card queued for approver',
    evCards.some(c => c.to === 'manager.a@example.com' && /Approval needed:/.test(c.text)),
    evCards.map(c => c.to + ':' + JSON.parse(c.text).attachments[0].content.body[1].text));

  r = await callApi('POST', '/api/form/A18/submit', 'manager.a@example.com', { levels: pn });
  check('approver approves A18', r.s === 200 && r.j.status === 'Approved', r.tx.slice(0, 200));
  await adm('POST', '/api/admin/teams/scan', {});
  evCards = await drain();
  check('Approved card queued for engineer',
    evCards.some(c => c.to === 'eng.a18@example.com' && /skill levels were approved/.test(c.text)),
    evCards.map(c => c.to + ':' + JSON.parse(c.text).attachments[0].content.body[1].text));

  const ci = (await callApi('GET', '/api/cell-info?code=A01&field=ld_plan%3ASYN', 'eng.a01@example.com')).j;
  const apr = ci.approvers.find(p => p.id === ci.defaultApproverId);
  r = await callApi('POST', '/api/change-requests', 'eng.a01@example.com', { code: 'A01', field: 'ld_plan:SYN', newValue: 'teams parity plan', reason: 'SECRET_REASON_XYZ', approverId: ci.defaultApproverId });
  check('change request created for Teams parity test', r.s === 200 && r.j.id, r.tx.slice(0, 200));
  const crId = r.j.id;
  await adm('POST', '/api/admin/teams/scan', {});
  evCards = await drain();
  const crWait = evCards.find(c => c.to === apr.email && /Change request waiting for your approval/.test(c.text));
  check('CR waiting card sent without reason, arrows, or values', !!crWait && !/->|final_level|Reason|SECRET_REASON_XYZ/.test(crWait.text), crWait && crWait.text);

  r = await callApi('POST', '/api/change-requests/' + crId + '/approve', apr.email, { comment: 'SECRET_COMMENT_XYZ' });
  check('change request approved for Teams parity test', r.s === 200, r.tx.slice(0, 200));
  await adm('POST', '/api/admin/teams/scan', {});
  evCards = await drain();
  const crDone = evCards.find(c => c.to === 'eng.a01@example.com' && /Change request approved/.test(c.text));
  check('CR approved card sent without comment, arrows, or values', !!crDone && !/->|final_level|Comment|SECRET_COMMENT_XYZ/.test(crDone.text), crDone && crDone.text);

  r = await callApi('GET', '/api/admin/teams', 'eng.a01@example.com');
  check('engineer cannot trigger Teams scan -> 403', (await callApi('POST', '/api/admin/teams/scan', 'eng.a01@example.com', {})).s === 403, 'expected 403');
  // ---- Public Active project assignment Teams Adaptive Card
  const capT = await callApi('GET', '/api/planning/capacity?period=2029-Q4', 'head.dept@example.com');
  const engT = capT.j && capT.j.engineers && capT.j.engineers.find(e => e.code === 'A02');
  if (engT) {
    const pDrT = await callApi('POST', '/api/planning/projects/save', 'head.dept@example.com', {
      name: 'TeamsAssign-Draft', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 3,
      visibility: 'public', status: 'Draft', demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }],
      roster: [{ employeeId: engT.id, skillCode: 'RTL', allocPct: 50 }],
    });
    await adm('POST', '/api/admin/teams/scan', {});
    evCards = await drain();
    check('no Teams assignment card queued for Draft plan',
      !evCards.some(c => /Project assignment:/.test(c.text)),
      evCards.map(c => c.to));

    const pAcT = await callApi('POST', '/api/planning/projects/save', 'head.dept@example.com', {
      name: 'TeamsAssign-Pub', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 3,
      visibility: 'public', status: 'Active', demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }],
      roster: [{ employeeId: engT.id, skillCode: 'RTL', allocPct: 50 }],
    });
    await adm('POST', '/api/admin/teams/scan', {});
    evCards = await drain();
    const paCard = evCards.find(c => c.to === 'eng.a02@example.com' && /Project assignment: TeamsAssign-Pub \(50%, 2029-Q4\)/.test(c.text));
    check('Public Active assignment sends privacy-safe Teams Adaptive Card',
      !!paCard && /Nov\/M/.test(paCard.text) && !/->|final_level|Reason/.test(paCard.text),
      paCard && paCard.text);

    await callApi('POST', '/api/planning/projects/delete', 'head.dept@example.com', { id: pAcT.j.project.id });
    await callApi('POST', '/api/planning/projects/delete', 'head.dept@example.com', { id: pDrT.j.project.id });
  }
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));