// Mail pull agent: SKILL_MAIL=agent. The server queues mail but never sends; the token-protected endpoints hand it to the agent and record the result.
const base = process.argv[2]; let pass = 0, fail = 0;
const TOKEN = 'test-token-123';
const check = (n, c, x) => { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } };
async function adm(m, p, b) {
  const r = await fetch(base + p + '?as=admin.1%40example.com&year=2026', { method: m, headers: b ? { 'Content-Type': 'application/json' } : {}, body: b ? JSON.stringify(b) : undefined });
  let j = null; try { j = await r.json(); } catch (e) {} return { s: r.status, j };
}
async function ag(m, p, b, tok) {   // tok: undefined = the right token, null = no header
  const h = {}; if (tok !== null) h.Authorization = 'Bearer ' + (tok === undefined ? TOKEN : tok); if (b) h['Content-Type'] = 'application/json';
  const r = await fetch(base + p, { method: m, headers: h, body: b ? JSON.stringify(b) : undefined });
  let j = null; try { j = await r.json(); } catch (e) {} return { s: r.status, j };
}
const find = (r, to) => r.j.mails.find(x => x.to === to);
(async () => {
  let r = await ag('GET', '/api/mail/pending', null, null);
  check('pending without a token -> 401', r.s === 401, r);
  r = await ag('GET', '/api/mail/pending', null, 'wrong-token');
  check('pending with a wrong token -> 401', r.s === 401, r);
  r = await ag('POST', '/api/mail/result', { results: [] }, 'wrong-token');
  check('result with a wrong token -> 401', r.s === 401, r);
  r = await ag('GET', '/api/mail/nothing');
  check('unknown agent path -> 404', r.s === 404, r);
  r = await ag('GET', '/api/mail/pending');
  check('pending with the token -> 200 and a list', r.s === 200 && Array.isArray(r.j.mails) && /@/.test(r.j.from), r);

  r = await adm('GET', '/api/admin/mail');
  check('admin mail status: mode agent, token set', r.s === 200 && r.j.mode === 'agent' && r.j.agentToken === true, r.j && { mode: r.j.mode, tok: r.j.agentToken });

  const TO = 'agent.test@renesas.com';
  r = await adm('POST', '/api/admin/mail/test', { to: TO });
  check('test mail is queued (nothing is sent by the server)', r.s === 200 && r.j.queued === 1, r);
  r = await ag('GET', '/api/mail/pending');
  let m = find(r, TO);
  check('the agent sees it, ready to pipe to sendmail', !!m && /To: agent\.test@renesas\.com/.test(m.raw) && /Subject: Skill Dashboard test mail/.test(m.raw) && /From: .+@/.test(m.raw), m);
  r = await ag('GET', '/api/mail/pending');
  check('fetching does not consume it', !!find(r, TO), r.j);

  // failures: requeued four times, failed on the fifth
  const id = m.id;
  r = await ag('POST', '/api/mail/result', { results: [{ id, ok: false, error: 'boom' }] });
  check('failed delivery is requeued', r.s === 200 && r.j.requeued === 1 && r.j.failed === 0, r.j);
  r = await ag('GET', '/api/mail/pending'); m = find(r, TO);
  check('attempt count is 1 after one failure', !!m && m.attempts === 1, m);
  for (let i = 0; i < 3; i++) await ag('POST', '/api/mail/result', { results: [{ id, ok: false, error: 'boom' }] });
  r = await ag('POST', '/api/mail/result', { results: [{ id, ok: false, error: 'boom' }] });
  check('the fifth failure marks it failed', r.s === 200 && r.j.failed === 1, r.j);
  r = await ag('GET', '/api/mail/pending');
  check('a failed mail is not offered again', !find(r, TO), r.j);

  // success
  r = await adm('POST', '/api/admin/mail/test', { to: TO });
  check('second test mail queued', r.s === 200 && r.j.queued === 1, r);
  r = await ag('GET', '/api/mail/pending'); m = find(r, TO);
  check('the second mail is offered', !!m, r.j);
  r = await ag('POST', '/api/mail/result', { results: [{ id: m.id, ok: true }] });
  check('reported as sent', r.s === 200 && r.j.sent === 1, r.j);
  r = await ag('POST', '/api/mail/result', { results: [{ id: m.id, ok: true }] });
  check('reporting the same mail twice is ignored', r.s === 200 && r.j.sent === 0 && r.j.ignored === 1, r.j);
  r = await ag('POST', '/api/mail/result', { results: [{ id: 999999, ok: true }, null, {}] });
  check('unknown ids and junk entries are ignored', r.s === 200 && r.j.ignored === 3 && r.j.sent === 0, r.j);
  r = await ag('GET', '/api/mail/pending');
  check('a sent mail is not offered again', !find(r, TO), r.j);

  r = await adm('GET', '/api/admin/mail');
  check('status counts sent and failed, shows the agent was seen', r.s === 200 && r.j.counts.sent >= 1 && r.j.counts.failed >= 1 && !!r.j.agentSeen, r.j && { c: r.j.counts, seen: r.j.agentSeen });
  r = await adm('POST', '/api/admin/mail/test', { to: 'x@example.com' });
  check('a placeholder @example.com address is still never queued in agent mode', r.s === 409, r);
  // plain-text endpoint for the csh agent (curl + sendmail only)
  r = await fetch(base + '/api/mail/next');
  check('next without a token -> 401', r.status === 401, r.status);
  await adm('POST', '/api/admin/mail/test', { to: TO });
  const nx = async () => { const x = await fetch(base + '/api/mail/next', { headers: { Authorization: 'Bearer ' + TOKEN } }); const raw = x.status === 200 ? await x.text() : ''; return { s: x.status, id: x.headers.get('x-mail-id'), to: x.headers.get('x-mail-to'), raw }; };
  const n1 = await nx();
  check('next returns one mail as plain text with id and recipient headers', n1.s === 200 && /^\d+$/.test(n1.id) && /@/.test(n1.to) && /^From: .+\nTo: /m.test(n1.raw) && /Subject: /.test(n1.raw), n1);
  const n1b = await nx();
  check('next does not consume it', n1b.s === 200 && n1b.id === n1.id, n1b);
  let guard = 0, last = n1;
  while (last.s === 200 && guard++ < 30) { await ag('POST', '/api/mail/result', { results: [{ id: Number(last.id), ok: true }] }); last = await nx(); }
  check('after reporting them all, next answers 204 (nothing to send)', last.s === 204, last);
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));