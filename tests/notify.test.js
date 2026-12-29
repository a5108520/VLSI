const base = process.argv[2]; let pass = 0, fail = 0;
async function call(method, path, as, body) {
  const u = base + path + (path.includes('?') ? '&' : '?') + 'as=' + encodeURIComponent(as) + '&year=2026';
  const opt = { method };
  if (body !== undefined) { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body); }
  const r = await fetch(u, opt); let j = null; try { j = await r.json(); } catch (e) {}
  return { s: r.status, j };
}
function check(n, c, x) { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } }
const cnt = (j, k) => j.todo.filter(i => i.kind === k).length;
const MGR = 'manager.a@example.com', A01 = 'eng.a01@example.com';
(async () => {
  const V0 = (await (await fetch(base + '/api/version')).json()).v;
  let r = await call('GET', '/api/notifications', 'guest');
  check('guest cannot read notifications -> 403', r.s === 403, r);
  r = await call('GET', '/api/notifications', 'nobody@example.com');
  check('unknown email -> 401', r.s === 401, r);
  r = await call('GET', '/api/notifications', 'reviewer.a1@example.com');
  check('reviewer: 3 review requests and badge = to-do count', r.s === 200 && cnt(r.j, 'review') === 3 && r.j.badge === r.j.todo.length, r.j);
  check('reviewer: overdue item for 3 reviews', r.j.todo.some(i => i.kind === 'overdue' && i.crit && /^3 reviews/.test(i.text)), r.j.todo.map(i => i.text));
  check('overdue items come first', r.j.todo[0].kind === 'overdue', r.j.todo.map(i => i.kind));
  r = await call('GET', '/api/notifications', MGR);
  const mBefore = r.j;
  check('approver A: 4 final approvals pending', cnt(mBefore, 'approve') === 4 && cnt(mBefore, 'final') === 0, mBefore.todo.map(i => i.kind));
  r = await call('GET', '/api/notifications', 'manager.b@example.com'); const bBefore = cnt(r.j, 'approve');
  r = await call('GET', '/api/notifications', 'eng.a18@example.com');
  check('draft engineer: has the self-evaluation to-do and an overdue item', cnt(r.j, 'self') === 1 && cnt(r.j, 'overdue') === 1, r.j.todo.map(i => i.kind));
  r = await call('GET', '/api/notifications', 'admin.1@example.com');
  check('admin: nothing to do, nothing sent', r.j.todo.length === 0 && r.j.sent.length === 0 && r.j.badge === 0, r.j);
  r = await call('GET', '/api/notifications', 'head.dept@example.com');
  check('dept head: no personal to-dos', r.j.todo.length === 0, r.j.todo);
  r = await call('GET', '/api/notifications', A01);
  const pub = r.j.sent.find(i => i.kind === 'published');
  check('approved engineer: sees "final levels approved", unread', !!pub && pub.unread === true && r.j.todo.length === 0, r.j);
  r = await call('POST', '/api/notifications/read', A01, { keys: 'x' });
  check('bad keys -> 400', r.s === 400, r);
  r = await call('POST', '/api/notifications/read', 'guest', { all: true });
  check('guest cannot mark read -> 403', r.s === 403, r);
  r = await call('POST', '/api/notifications/read', A01, { all: true });
  check('mark all read', r.s === 200 && r.j.marked >= 1, r);
  r = await call('GET', '/api/notifications', A01);
  check('nothing unread after mark all', r.j.unread === 0 && r.j.sent.every(i => !i.unread), r.j);
  r = await call('GET', '/api/notifications', MGR);
  check('read marks are per user (manager unaffected)', r.j.todo.length === mBefore.todo.length, r.j.todo.length);

  r = await call('GET', '/api/form/A01', MGR);
  const sub = r.j.skills.find(k => k.code === 'SYN').subs[0], nv = sub.final >= 5 ? sub.final - 1 : sub.final + 1;
  r = await call('POST', '/api/change-requests', A01, { code: 'A01', field: 'final_sub:' + sub.id, newValue: nv, reason: 'Led SDC for block X' });
  check('change request created', r.s === 200, r);
  const id = r.j.id;
  r = await call('GET', '/api/notifications', A01);
  const pend = r.j.sent.find(i => i.kind === 'request');
  check('requester: pending request shown, unread', !!pend && pend.status === 'Pending' && pend.unread && /with approver/.test(pend.text), r.j.sent);
  check('requester has no approval to-do for own request', cnt(r.j, 'approve') === 0, r.j.todo);
  r = await call('GET', '/api/notifications', MGR);
  check('approval to-do shows the requester reason', r.j.todo.some(i => i.kind === 'approve' && /Reason: Led SDC/.test(i.text)), r.j.todo);
  check('approver: one more approval request', cnt(r.j, 'approve') === cnt(mBefore, 'approve') + 1 && r.j.badge === mBefore.badge + 1, r.j.todo.map(i => i.kind));
  r = await call('GET', '/api/notifications', 'manager.b@example.com');
  check('other section approver not notified', cnt(r.j, 'approve') === bBefore, r.j.todo.map(i => i.kind));
  r = await call('POST', '/api/change-requests/' + id + '/approve', MGR, { comment: 'Evidence verified' });
  check('request approved', r.s === 200, r);
  r = await call('GET', '/api/notifications', MGR);
  check('approver to-do drops back', cnt(r.j, 'approve') === cnt(mBefore, 'approve'), r.j.todo.map(i => i.kind));
  r = await call('GET', '/api/notifications', A01);
  const ok = r.j.sent.find(i => i.kind === 'request');
  check('requester: now "approved" and unread again', !!ok && ok.status === 'Approved' && ok.unread && r.j.sent.filter(i => i.kind === 'request').length === 1, r.j.sent);
  r = await call('POST', '/api/notifications/read', A01, { keys: [ok.key] });
  check('mark one key read', r.s === 200 && r.j.marked === 1, r);
  r = await call('GET', '/api/notifications', A01);
  check('that item is read', r.j.sent.find(i => i.kind === 'request').unread === false, r.j.sent);
    r = await call('GET', '/api/notifications', A01);
  check('requester sees the approver comment on an approved request', r.j.sent.some(i => i.kind === 'request' && /Comment: Evidence verified/.test(i.text)), r.j.sent);
  r = await call('GET', '/api/notifications', 'eng.a12@example.com');
  check('reviewed engineer gets a "Review done" update', r.j.sent.some(i => i.kind === 'reviewed' && /after approval/.test(i.text)), r.j.sent);
  r = await call('POST', '/api/form/A11/save', MGR, { levels: { RTL: { note: 'Strong CDC work' } } });
  check('approver adds a final comment', r.s === 200, r);
  r = await call('POST', '/api/form/A11/approve', MGR, {});
  check('A11 approved', r.s === 200, r);
  r = await call('GET', '/api/notifications', 'eng.a11@example.com');
  const pb = r.j.sent.find(i => i.kind === 'published');
  check('published update shows the approver comment', !!pb && /Strong CDC work/.test(pb.text), r.j.sent);
  check('review-done update is gone once approved', !r.j.sent.some(i => i.kind === 'reviewed'), r.j.sent);
    const PN = {};
  r = await call('GET', '/api/form/A18', 'eng.a18@example.com');
  const fm = r.j; fm.skills.forEach(k => { PN[k.code] = { subs: Object.fromEntries(k.subs.map(b => [b.id, 3])) }; });
  const withNote = txt => { const o = JSON.parse(JSON.stringify(PN)); o.RTL.note = txt; return o; };
  r = await call('POST', '/api/form/A18/submit', 'eng.a18@example.com', { levels: withNote('Built the CDC checker') });
  check('A18 submits self-evaluation with a note', r.s === 200, r);
  r = await call('GET', '/api/notifications', MGR);
  check('approver watcher sees self-eval submitted update without inflating todo badge', r.j.sent.some(i => i.kind === 'watcher' && /A18/.test(i.title) && /submitted self-evaluation/.test(i.title)) && r.j.todo.filter(i => i.kind === 'watcher').length === 0, r.j.sent.slice(0, 5));
  r = await call('GET', '/api/notifications', 'reviewer.a1@example.com');
  check('review request shows the self-evaluation notes', r.j.todo.some(i => i.kind === 'review' && /A18/.test(i.text) && /Self-evaluation notes - RTL: Built the CDC checker/.test(i.text)), r.j.todo.map(i => i.text));
  r = await call('POST', '/api/form/A18/submit', 'reviewer.a1@example.com', { levels: withNote('Saw the demo, solid') });
  check('reviewer submits with a note', r.s === 200, r);
  r = await call('GET', '/api/notifications', MGR);
  check('final approval shows the reviewer notes', r.j.todo.some(i => i.kind === 'approve' && /A18/.test(i.text) && /Reviewer notes - RTL: Saw the demo, solid/.test(i.text)), r.j.todo.map(i => i.text));
  r = await call('POST', '/api/form/A18/submit', MGR, { levels: withNote('Agree, approve') });
  check('approver submits final and approves in one step', r.s === 200 && r.j.status === 'Approved', r);
  r = await call('GET', '/api/notifications', 'eng.a18@example.com');
  check('engineer sees published update with reviewer notes and approver comments', r.j.sent.some(i => i.kind === 'published' && /Reviewer notes/.test(i.text) && /Approver comments - RTL: Agree, approve/.test(i.text)), r.j.sent.map(i => i.text));
  const V1 = (await (await fetch(base + '/api/version')).json()).v;
  check('data version changed after the writes of this suite', V1 !== V0, { V0, V1 });
  // ---- send-back notifications clearly show revision title + actor name + comment
  r = await call('POST', '/api/form/A12/reject', MGR, { comment: 'Please check RTL score' });
  check('approver sends back A12 review', r.s === 200 && r.j.status === 'SelfEvaluated', r);
  r = await call('GET', '/api/notifications', 'reviewer.a1@example.com');
  check('reviewer todo shows Sent back: Revise review with approver name and comment (not Review request)',
    r.j.todo.some(i => i.kind === 'sentback' && i.crit && /Sent back: Revise review/.test(i.title) && /Manager A/.test(i.text) && /Please check RTL score/.test(i.text)) &&
    !r.j.todo.some(i => i.title === 'Review request' && i.href === '#form/A12'),
    r.j.todo.map(i => i.title + ' | ' + i.text));
  r = await call('POST', '/api/form/A12/reject', 'reviewer.a1@example.com', { comment: 'Update L&D actual' });
  check('reviewer sends back A12 self-evaluation', r.s === 200 && r.j.status === 'Draft', r);
  r = await call('GET', '/api/notifications', 'eng.a12@example.com');
  check('engineer todo shows Sent back: Revise self-evaluation with reviewer name and comment',
    r.j.todo.some(i => i.kind === 'sentback' && i.crit && /Sent back: Revise self-evaluation/.test(i.title) && /Reviewer A1/.test(i.text) && /Update L&D actual/.test(i.text)),
    r.j.todo.map(i => i.title + ' | ' + i.text));
  check('engineer sent also shows send-back comment',
    r.j.sent.some(i => i.kind === 'sentback' && /Self-evaluation/.test(i.text) && /Reviewer A1/.test(i.text) && /Update L&D actual/.test(i.text)),
    r.j.sent.map(i => i.title + ' | ' + i.text));
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));