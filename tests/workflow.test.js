const base = process.argv[2];
let pass = 0, fail = 0;
async function call(method, path, as, body) {
  const u = base + path + (path.includes('?') ? '&' : '?') + 'as=' + encodeURIComponent(as) + (path.includes('year=') ? '' : '&year=2026');
  const opt = { method };
  if (body !== undefined) { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body); }
  const r = await fetch(u, opt); let j = null; try { j = await r.json(); } catch (e) {}
  return { s: r.status, j };
}
function check(n, c, x) { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } }
const ENG = 'eng.a18@example.com', REV = 'reviewer.a1@example.com', MGR = 'manager.a@example.com', HEAD = 'head.dept@example.com';
const payload = (form, n) => { const o = {}; form.skills.forEach(k => { o[k.code] = k.subs.length ? { subs: Object.fromEntries(k.subs.map(b => [b.id, n])) } : { level: n }; }); return o; };
const wm = (subs, key) => { let S = 0, T = 0; subs.forEach(b => { S += b.share * b[key]; T += b.share; }); return Math.floor((2 * S + T) / (2 * T)); };
(async () => {
  let r = await call('GET', '/api/form/A18', ENG); let form = r.j;
  check('A18 starts Draft and engineer can edit', form.engineer.status === 'Draft' && form.canEdit, form);
  check('every skill is rated per sub-skill', form.skills.every(k => k.subs.length > 0), form.skills.map(k => k.subs.length));
  const P3 = payload(form, 3);
  const part = JSON.parse(JSON.stringify(P3)); part.RTL.subs[form.skills[0].subs[0].id] = null;
  r = await call('POST', '/api/form/A18/submit', ENG, { levels: part });
  check('submit with a sub-skill missing -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/submit', ENG, { levels: { ...P3, RTL: { ...P3.RTL, level: 3 } } });
  check('skill level typed at self stage -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/submit', ENG, { levels: { ...P3, RTL: { subs: { 99999: 3 } } } });
  check('unknown sub-skill -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/submit', ENG, { levels: { ...P3, RTL: { subs: { [form.skills[0].subs[0].id]: 9 } } } });
  check('sub-skill level 9 -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/save', REV, { levels: P3 });
  check('reviewer cannot edit a Draft -> 403', r.s === 403, r);
  r = await call('POST', '/api/form/A18/save', ENG, { levels: { ...P3, RTL: { ...P3.RTL, target: 9 } } });
  check('own target 9 -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/save', ENG, { levels: { ...P3, RTL: { ...P3.RTL, target: 4 } } });
  check('engineer saves an own target for a skill', r.s === 200, r);
  r = await call('GET', '/api/form/A18', ENG);
  check('the own target comes back in the form', r.s === 200 && r.j.skills.find(k => k.code === 'RTL').target === 4, r.j && r.j.skills.map(k => k.target));
  r = await call('POST', '/api/form/A18/submit', ENG, { levels: P3 });
  check('self submit -> SelfEvaluated', r.s === 200 && r.j.status === 'SelfEvaluated', r);
  r = await call('GET', '/api/form/A18', REV);
  check('self skill levels are derived (3 everywhere)', r.j.skills.every(k => k.self === 3), r.j.skills.map(k => k.self));
  r = await call('POST', '/api/form/A18/save', ENG, { levels: P3 });
  check('engineer locked after submit -> 403', r.s === 403, r);
  r = await call('POST', '/api/form/A18/reject', REV, {});
  check('send back without comment -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/reject', REV, { comment: 'Add evidence notes' });
  check('send back with comment -> Draft', r.s === 200 && r.j.status === 'Draft', r);
  r = await call('GET', '/api/form/A18', ENG);
  check('engineer sees sent-back comment', r.j.sentBack && r.j.sentBack.comment === 'Add evidence notes', r.j.sentBack);
  r = await call('POST', '/api/form/A18/submit', ENG, { levels: P3 });
  check('resubmit self -> SelfEvaluated', r.s === 200, r);
  r = await call('POST', '/api/form/A18/submit', REV, { levels: P3 });
  check('review submit -> Reviewed', r.s === 200 && r.j.status === 'Reviewed', r);
  r = await call('GET', '/api/form/A18', ENG);
  check('engineer cannot see reviewer levels (skills or sub-skills)', r.j.skills.every(k => k.reviewer === null && k.subs.every(b => b.reviewer === null)), r.j.skills[0]);
  r = await call('POST', '/api/form/A18/submit', MGR, { levels: payload(form, 5) });
  check('final differs from reviewer by 2 without comment -> 400', r.s === 400, r);
  r = await call('POST', '/api/form/A18/approve', ENG, {});
  check('engineer cannot approve -> 403', r.s === 403, r);
  r = await call('POST', '/api/form/A18/save', MGR, { levels: { ...P3, RTL: { subs: P3.RTL.subs, level: 4 } } });
  check('approver overrides calculated RTL level', r.s === 200, r);
  r = await call('GET', '/api/form/A18', MGR);
  check('form flags the override', r.j.skills.find(k => k.code === 'RTL').override === true && r.j.skills.find(k => k.code === 'RTL').final === 4, r.j.skills[0]);
  r = await call('POST', '/api/form/A18/approve', MGR, {});
  check('approve with override but no comment -> 400', r.s === 400 && /RTL/.test(r.j.error), r);
  r = await call('POST', '/api/form/A18/save', MGR, { levels: { RTL: { note: 'Led the block review' } } });
  check('override comment saved', r.s === 200, r);
  r = await call('POST', '/api/form/A18/approve', MGR, {});
  check('approver approves -> Approved', r.s === 200 && r.j.status === 'Approved', r);
  r = await call('GET', '/api/form/A18', MGR);
  const rtl = r.j.skills.find(k => k.code === 'RTL');
  check('approved: RTL final 4 (override), its sub-skills 3, other skills 3', rtl.final === 4 && rtl.subs.every(b => b.final === 3) && r.j.skills.filter(k => k.code !== 'RTL').every(k => k.final === 3), r.j.skills[0]);
  r = await call('GET', '/api/home', HEAD);
  check('dept head sees 21 approved', r.j.kpi.approved === 21, r.j.kpi);
  r = await call('GET', '/api/home', MGR);
  check('section A manager sees 11 approved of 18', r.j.kpi.approved === 11 && r.j.kpi.engineers === 18, r.j.kpi);
  r = await call('POST', '/api/form/A18/save', MGR, { levels: P3 });
  check('approved record is locked -> 409', r.s === 409, r);
  r = await call('POST', '/api/form/A01/save?year=2025', 'eng.a01@example.com', { levels: {} });
  check('closed year is read-only -> 409', r.s === 409, r);

  // ---- change requests on a sub-skill
  r = await call('GET', '/api/form/A01', MGR);
  const syn = r.j.skills.find(k => k.code === 'SYN'), sub = syn.subs[0], nv = sub.final >= 5 ? sub.final - 1 : sub.final + 1;
  r = await call('POST', '/api/change-requests', 'eng.a01@example.com', { code: 'A01', field: 'final_level:SYN', newValue: nv, reason: 'x' });
  check('change request on a skill that has sub-skills -> 409', r.s === 409, r);
  r = await call('POST', '/api/change-requests', 'eng.a01@example.com', { code: 'A01', field: 'final_sub:' + sub.id, newValue: nv });
  check('request without reason -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests', 'eng.a01@example.com', { code: 'A01', field: 'final_sub:' + sub.id, newValue: nv, reason: 'Led SDC for block X', evidence: 'review doc' });
  check('engineer creates sub-skill change request', r.s === 200 && r.j.id, r);
  const id = r.j && r.j.id;
  r = await call('POST', '/api/change-requests', 'eng.a01@example.com', { code: 'A01', field: 'final_sub:' + sub.id, newValue: nv, reason: 'dup' });
  check('duplicate pending request -> 409', r.s === 409, r);
  r = await call('POST', '/api/change-requests/' + id + '/approve', 'eng.a01@example.com', {});
  check('requester cannot approve own request -> 403', r.s === 403, r);
  r = await call('POST', '/api/change-requests/' + id + '/approve', 'manager.b@example.com', {});
  check('other section manager cannot approve -> 403', r.s === 403, r);
  r = await call('POST', '/api/change-requests/' + id + '/approve', MGR, {});
  check('approver approves request', r.s === 200 && r.j.decision === 'Approved', r);
  r = await call('GET', '/api/form/A01', MGR);
  const syn2 = r.j.skills.find(k => k.code === 'SYN');
  check('sub-skill final changed and skill final recalculated', syn2.subs[0].final === nv && syn2.final === wm(syn2.subs, 'final'), syn2);
  r = await call('POST', '/api/change-requests/' + id + '/approve', MGR, {});
  check('already decided -> 409', r.s === 409, r);
  r = await call('GET', '/api/audit', 'admin.1@example.com');
  const acts = r.j ? r.j.entries.map(e => e.action) : [];
  check('audit has workflow rows', ['Submitted self level', 'Sent back', 'Approved final level', 'Requested edit', 'Approved change request'].every(a => acts.includes(a)), acts.slice(0, 15));
  r = await call('GET', '/api/audit', 'eng.a01@example.com');
  check('engineer cannot read audit log -> 403', r.s === 403, r);
  // ---- cell proposals: L&D text, experience, chosen approver (migration 5)
  const E1 = 'eng.a01@example.com', cinfo = (as, f) => call('GET', '/api/cell-info?code=A01&field=' + encodeURIComponent(f), as);
  r = await cinfo(E1, 'ld_plan:SYN'); const ci = r.j;
  check('cell-info for an L&D cell: text kind, engineer may propose, approvers listed', r.s === 200 && ci.kind === 'text' && ci.canPropose === true && ci.approvers.some(p => p.email === MGR) && ci.defaultApproverId != null, r);
  r = await cinfo(E1, 'bogus:1'); check('cell-info with an unknown field -> 400', r.s === 400, r);
  r = await cinfo('guest', 'ld_plan:SYN'); check('cell-info as guest is refused', r.s === 403 || r.s === 401, r);
  const newPlan = 'Synopsys SDC course Q3 (test)';
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_plan:SYN', newValue: newPlan });
  check('L&D request without reason -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_plan:SYN', newValue: ci.value });
  check('L&D request equal to the current text -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_plan:SYN', newValue: newPlan, reason: 'Plan changed', approverId: 999999 });
  check('unknown approver -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_plan:SYN', newValue: newPlan, reason: 'Plan changed', approverId: ci.defaultApproverId });
  check('L&D request with a chosen approver is created', r.s === 200 && r.j.id, r);
  const ldId = r.j && r.j.id;
  r = await cinfo(E1, 'ld_plan:SYN');
  check('cell-info shows the pending request and no new proposal', r.j.pending && r.j.pending.id === ldId && r.j.canPropose === false, r.j);
  r = await call('GET', '/api/change-requests', E1);
  const lrow = r.j && r.j.requests.find(x => x.id === ldId);
  check('request list names who it is awaiting', !!lrow && !!lrow.awaiting && lrow.field.indexOf('L&D') === 0, lrow);
  r = await call('POST', '/api/change-requests/' + ldId + '/approve', E1, {});
  check('requester cannot approve the L&D request -> 403', r.s === 403, r);
  const defName = ci.approvers.find(p => p.id === ci.defaultApproverId);
  r = await call('POST', '/api/change-requests/' + ldId + '/approve', defName.email, {});
  check('chosen approver approves the L&D request', r.s === 200, r);
  r = await call('GET', '/api/engineer/A01', MGR);
  const synE = r.j && r.j.skills && r.j.skills.find(k => k.code === 'SYN');
  check('approved L&D text is stored', !!synE && synE.ldPlan === newPlan, synE);
  r = await cinfo(E1, 'exp_years'); const ce = r.j;
  check('experience cell: engineer may propose', r.s === 200 && ce.kind === 'number' && ce.canPropose === true, r);
  r = await cinfo(MGR, 'exp_years');
  check('experience cell: the manager may not propose for someone else', r.s === 200 && r.j.canPropose === false && !!r.j.why, r);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'exp_years', newValue: Number(ce.value) + 1, reason: 'One more year', approverId: ce.defaultApproverId });
  check('experience request with a chosen approver', r.s === 200 && r.j.id, r);
  const exId = r.j && r.j.id;
  r = await call('POST', '/api/change-requests/' + exId + '/approve', MGR, {});
  check('assigned approver approves the experience request', r.s === 200, r);
  r = await cinfo(E1, 'exp_years');
  check('experience value updated', r.j.value === Number(ce.value) + 1, r.j);
  r = await call('GET', '/api/home', HEAD);
  check('home trend carries a target for every year', r.s === 200 && r.j.trend.length > 1 && r.j.trend.every(t => typeof t.target === 'number'), r.j && r.j.trend);
  r = await call('GET', '/api/engineers', HEAD);
  check('engineer rows name the skill their L&D belongs to', r.s === 200 && JSON.stringify(r.j).includes('"ldSkill":"'), r.s);
  r = await call('GET', '/api/home', HEAD);
  check('home has a department row that covers every engineer', r.s === 200 && r.j.department && r.j.department.total === r.j.kpi.engineers && r.j.department.levels.length === 5 && 'avg' in r.j.department, r.j && r.j.department);
  r = await call('GET', '/api/heatmap', HEAD);
  const rowsH = r.j.sections.flatMap(s => s.engineers);
  check('engineer rows carry dueSoon, and every overdue row its deadline', rowsH.length > 0 && rowsH.every(e => 'dueSoon' in e) && rowsH.some(e => e.overdue) && rowsH.filter(e => e.overdue).every(e => /^\d{4}-\d\d-\d\d/.test(e.due || '')), rowsH.filter(e => e.overdue).slice(0, 2));
  r = await call('GET', '/api/home', HEAD);
  check('overdue KPI equals the number of overdue rows', r.j.kpi.overdue === rowsH.filter(e => e.overdue).length, [r.j.kpi.overdue, rowsH.filter(e => e.overdue).length]);
  // ---- several cells, one approval (migration 6)
  const bch = [{ field: 'ld_actual:SYN', newValue: 'batch test actual' }, { field: 'ld_plan:RTL', newValue: 'batch test plan' }];
  r = await call('POST', '/api/change-requests/batch', E1, { code: 'A01', changes: [], reason: 'x' });
  check('batch without changes -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests/batch', E1, { code: 'A01', changes: bch, reason: '' });
  check('batch without a reason -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests/batch', E1, { code: 'A01', changes: [bch[0], { field: 'bogus:1', newValue: 'x' }], reason: 'r' });
  check('batch with one bad cell -> 400', r.s === 400, r);
  r = await cinfo(E1, 'ld_actual:SYN'); const bci = r.j;
  check('the failed batch left no pending request', bci.pending === null && bci.canPropose === true, bci);
  r = await call('POST', '/api/change-requests/batch', E1, { code: 'A01', changes: [bch[0], bch[0]], reason: 'r' });
  check('the same cell twice -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests/batch', E1, { code: 'A01', changes: bch, reason: 'Course finished and next one planned', evidence: 'certificate', approverId: bci.defaultApproverId });
  check('batch of two cells creates two linked requests', r.s === 200 && r.j.ids.length === 2 && r.j.batch === r.j.ids[0], r);
  const bid = r.j && r.j.batch;
  r = await call('GET', '/api/change-requests', E1);
  const brows = r.j.requests.filter(x => x.batchId === bid);
  check('both rows carry the batch id and the awaited approver', brows.length === 2 && brows.every(x => x.decision === 'Pending' && x.awaiting), brows);
  r = await call('POST', '/api/change-requests/batch/' + bid + '/approve', E1, {});
  check('requester cannot approve the batch -> 403', r.s === 403, r);
  const bap = bci.approvers.find(p => p.id === bci.defaultApproverId);
  r = await call('POST', '/api/change-requests/batch/' + bid + '/approve', bap.email, {});
  check('chosen approver approves the whole batch', r.s === 200 && r.j.count === 2, r);
  r = await call('GET', '/api/engineer/A01', MGR);
  const bsk = r.j && r.j.skills;
  check('both cells of the batch changed', !!bsk && bsk.find(k => k.code === 'SYN').ldActual === 'batch test actual' && bsk.find(k => k.code === 'RTL').ldPlan === 'batch test plan', bsk && bsk.map(k => [k.code, k.ldPlan, k.ldActual]));
  r = await call('POST', '/api/change-requests/batch/' + bid + '/approve', bap.email, {});
  check('an already decided batch -> 404', r.s === 404, r);
  r = await call('POST', '/api/change-requests/batch', E1, { code: 'A01', changes: [{ field: 'ld_actual:SYN', newValue: 'batch test actual 2' }], reason: 'again', approverId: bci.defaultApproverId });
  const bid2 = r.j && r.j.batch;
  r = await call('POST', '/api/change-requests/batch/' + bid2 + '/reject', bap.email, {});
  check('rejecting a batch needs a comment -> 400', r.s === 400, r);
  r = await call('POST', '/api/change-requests/batch/' + bid2 + '/reject', bap.email, { comment: 'not needed' });
  check('batch rejected', r.s === 200 && r.j.count === 1, r);
  r = await call('GET', '/api/home', HEAD);
  check('home trend holds at most the last 12 years, oldest first, each with a target', r.s === 200 && r.j.trend.length >= 1 && r.j.trend.length <= 12 && r.j.trend.every((t, i, a) => typeof t.target === 'number' && (i === 0 || a[i - 1].year < t.year)) && r.j.trend[r.j.trend.length - 1].year === r.j.year, r.j && r.j.trend);
  r = await cinfo(E1, 'ld_plan:SYN');
  check('cell-info says whether the cell is edited in the assessment form instead (false for an approved record)', r.s === 200 && r.j.formEdit === false, r.j);
  // ---- any cell can be proposed, also while the record is in progress
  r = await call('GET', '/api/heatmap', HEAD);
  const npr = r.j.sections.flatMap(s => s.engineers).find(e => e.status !== 'Approved');
  check('there is an engineer whose record is not approved', !!npr, r.j.sections.map(s => s.engineers.map(e => e.status)));
  if (npr) {
    r = await call('GET', '/api/form/' + npr.code, HEAD); const nsub = r.j.skills[0].subs[0], nfield = 'final_sub:' + nsub.id;
    r = await call('GET', '/api/cell-info?code=' + npr.code + '&field=' + encodeURIComponent(nfield), npr.email); const nci = r.j;
    check('a level cell of an in-progress record can be proposed (empty current value allowed)', r.s === 200 && nci.canPropose === true && nci.formEdit === false, r);
    r = await call('POST', '/api/change-requests', npr.email, { code: npr.code, field: nfield, newValue: 4, reason: 'cell edit on an in-progress record', approverId: nci.defaultApproverId });
    check('the request is created and still needs approval', r.s === 200 && r.j.id, r);
    const nid = r.j && r.j.id, nap = nci.approvers.find(p => p.id === nci.defaultApproverId);
    r = await call('POST', '/api/change-requests/' + nid + '/approve', npr.email, {});
    check('the requester cannot approve it -> 403', r.s === 403, r);
    r = await call('POST', '/api/change-requests/' + nid + '/approve', nap.email, {});
    check('the approver approves it', r.s === 200, r);
  }
  // ---- Admin renames a skill code: targets and pending requests follow
  const ADMX = 'admin.1@example.com';
  const saveSk2 = async (from, to) => { const d = (await call('GET', '/api/admin/skills', ADMX)).j; return call('POST', '/api/admin/skills/save', ADMX, { confirm: true, skills: d.skills.map(k => ({ id: k.id, code: k.code === from ? to : k.code, name: k.name, weight: k.weight, retired: k.retired, activeFrom: k.activeFrom, subs: k.subs.map(s => ({ id: s.id, name: s.name, share: s.share, retired: s.retired, activeFrom: s.activeFrom })) })) }); };
  r = await cinfo(E1, 'ld_plan:RTL'); const rci = r.j, rapr = rci.approvers.find(p => p.id === rci.defaultApproverId);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_plan:RTL', newValue: 'rename test plan', reason: 'rename test', approverId: rci.defaultApproverId });
  check('a pending request exists before the rename', r.s === 200 && r.j.id, r);
  const rnid = r.j && r.j.id;
  r = await saveSk2('RTL', 'SYN'); check('rename to a code another skill uses -> 409', r.s === 409, r);
  r = await saveSk2('RTL', 'AVG'); check('rename to the reserved AVG -> 400', r.s === 400, r);
  r = await saveSk2('RTL', 'x'); check('a too short code -> 400', r.s === 400, r);
  r = await saveSk2('RTL', 'rtlx'); check('Admin renames the skill code (lower case is normalised)', r.s === 200 && r.j.changes >= 1, r);
  r = await call('GET', '/api/engineer/A01', MGR);
  check('the engineer detail uses the new code, results are kept', !!r.j.skills.find(k => k.code === 'RTLX') && !r.j.skills.some(k => k.code === 'RTL'), r.j.skills.map(k => k.code));
  r = await call('GET', '/api/admin/targets', ADMX);
  check('the targets moved to the new code', r.s === 200 && r.j.cells.A.RTLX === 3.8 && r.j.cells.A.RTL === undefined, r.j && r.j.cells && r.j.cells.A);
  r = await call('GET', '/api/change-requests', E1);
  const rnrow = r.j.requests.find(x => x.id === rnid);
  check('the pending request follows the new code', !!rnrow && rnrow.field === 'L&D plan / RTLX' && rnrow.decision === 'Pending', rnrow);
  r = await call('POST', '/api/change-requests/' + rnid + '/approve', rapr.email, {});
  check('the pending request can still be approved', r.s === 200, r);
  r = await call('GET', '/api/engineer/A01', MGR);
  check('and it changed the renamed skill', r.j.skills.find(k => k.code === 'RTLX').ldPlan === 'rename test plan', r.j.skills.find(k => k.code === 'RTLX'));
  r = await call('GET', '/api/audit', ADMX); check('the rename is in the audit log', r.s === 200 && r.j.entries.some(e => e.action === 'Changed skill tree' && e.object === 'RTL code'), r.j.entries.slice(0, 4));
  r = await saveSk2('RTLX', 'RTL'); check('it can be renamed back', r.s === 200, r);
  r = await call('GET', '/api/admin/targets', ADMX); check('and the targets come back too', r.j.cells.A.RTL === 3.8, r.j.cells.A);
  // ---- Admin edits a cell of an OPEN year directly (no approval, audited)
  r = await call('GET', '/api/cell-info?code=A01&field=ld_actual%3AVER', ADMX); check('cell-info: Admin may edit a cell of an open year directly', r.s === 200 && r.j.directEdit === true, r.j);
  const dxe = b => call('POST', '/api/admin/direct-edit', ADMX, Object.assign({ code: 'A01', year: 2026 }, b));
  r = await dxe({ field: 'ld_actual:VER', newValue: 'admin typed', reason: '' }); check('direct edit of an open year needs a reason -> 400', r.s === 400, r);
  r = await dxe({ field: 'ld_actual:VER', newValue: 'admin typed', reason: 'correction' }); check('Admin edits an open-year cell directly', r.s === 200 && r.j.changed === 1, r);
  r = await call('GET', '/api/engineer/A01', MGR); check('the value is stored', r.j.skills.find(k => k.code === 'VER').ldActual === 'admin typed', r.j.skills.find(k => k.code === 'VER'));
  r = await dxe({ year: 2027, field: 'ld_actual:VER', newValue: 'x', reason: 'x' }); check('a planned year cannot be edited -> 409', r.s === 409, r);
  r = await dxe({ field: 'exp_years', newValue: 99, reason: 'x' }); check('experience 99 -> 400', r.s === 400, r);
  r = await call('GET', '/api/audit', ADMX); check('the open-year edit is in the audit log', r.s === 200 && r.j.entries.some(e => e.action === 'Direct edit (open year)'), r.j.entries.slice(0, 5).map(e => e.action));
  // ---- rejected request: the requester can revise and resend
  r = await cinfo(E1, 'ld_actual:COL'); const rvi = r.j, rva = rvi.approvers.find(p => p.id === rvi.defaultApproverId);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_actual:COL', newValue: 'first try', reason: 'first reason', evidence: 'first evidence', approverId: rvi.defaultApproverId });
  const rvid = r.j && r.j.id; check('a request to revise later is created', r.s === 200 && rvid, r);
  r = await call('POST', '/api/change-requests/' + rvid + '/reject', rva.email, { comment: 'add the course name' }); check('the approver rejects it with a comment', r.s === 200, r);
  r = await call('GET', '/api/change-requests', E1); const rvrow = r.j.requests.find(x => x.id === rvid);
  check('the requester may revise: canRevise, raw field and the comment', !!rvrow && rvrow.canRevise === true && rvrow.fieldKey === 'ld_actual:COL' && rvrow.decisionComment === 'add the course name' && rvrow.reason === 'first reason' && rvrow.evidence === 'first evidence', rvrow);
  r = await call('GET', '/api/change-requests', MGR); const rvm = r.j.requests.find(x => x.id === rvid);
  check('someone else cannot revise it', !rvm || rvm.canRevise === false, rvm);
  r = await cinfo(E1, 'ld_actual:COL'); check('the cell is free again after a rejection', r.s === 200 && r.j.canPropose === true && r.j.pending === null, r.j);
  r = await call('POST', '/api/change-requests', E1, { code: 'A01', field: 'ld_actual:COL', newValue: 'second try with the course name', reason: 'revised', approverId: rvi.defaultApproverId }); check('the revised request is sent again', r.s === 200 && r.j.id && r.j.id !== rvid, r);
  r = await call('POST', '/api/change-requests/' + r.j.id + '/approve', rva.email, {}); check('and approved', r.s === 200, r);
  // ---- L&D in the assessment form
  r = await call('GET', '/api/heatmap', HEAD); const drow = r.j.sections.flatMap(s => s.engineers).find(e => e.status === 'Draft');
  if (drow) {
    r = await call('GET', '/api/form/' + drow.code, drow.email); const fk = r.j.skills[0].code;
    check('the form returns L&D fields', r.s === 200 && r.j.canEdit === true && typeof r.j.skills[0].ldPlan === 'string' && 'ldActual' in r.j.skills[0], r.j && r.j.skills[0]);
    r = await call('POST', '/api/form/' + drow.code + '/save', drow.email, { levels: { [fk]: { ldPlan: 'plan typed in the form', ldActual: 'done typed in the form' } } }); check('the engineer saves L&D with the form', r.s === 200, r);
    r = await call('GET', '/api/form/' + drow.code, drow.email); check('and reads it back', r.j.skills[0].ldPlan === 'plan typed in the form' && r.j.skills[0].ldActual === 'done typed in the form', r.j.skills[0]);
    r = await call('GET', '/api/engineer/' + drow.code, HEAD); check('the same text shows in the engineer panel', r.j.skills.find(k => k.code === fk).ldPlan === 'plan typed in the form', null);
    r = await call('POST', '/api/form/' + drow.code + '/save', HEAD, { levels: { [fk]: { ldPlan: 'not allowed' } } }); check('someone who cannot edit the form cannot write L&D -> 403', r.s === 403, r);
    r = await call('POST', '/api/form/' + drow.code + '/save', drow.email, { levels: { [fk]: { ldPlan: '' } } }); r = await call('GET', '/api/form/' + drow.code, drow.email); check('an empty box clears it', r.j.skills[0].ldPlan === '', r.j.skills[0]);
  } else check('a Draft engineer exists for the form L&D test', false, null);
  {
    // ---- the form can fill empty fields from an earlier approved year
    let r2 = await call('GET', '/api/form/A18', ENG);
    check('the form lists the earlier approved years', Array.isArray(r2.j.pastYears) && r2.j.pastYears.includes(2025), r2.j && r2.j.pastYears);
    r2 = await call('GET', '/api/form/A18/past?from=2025', ENG);
    check('past data of 2025: skills with finals and sub-skill levels', r2.s === 200 && r2.j.from === 2025 && r2.j.skills.length > 0 && Object.keys(r2.j.subs).length > 0, r2.j && Object.keys(r2.j));
    check('every skill row has code, final, target and L&D fields', r2.j.skills.every(k => k.code && 'final' in k && 'target' in k && 'ldPlan' in k && 'ldActual' in k), r2.j.skills[0]);
    r2 = await call('GET', '/api/form/A18/past?from=2026', ENG);
    check('the same year or a later one -> 400', r2.s === 400, r2);
    r2 = await call('GET', '/api/form/A18/past?from=abc', ENG);
    check('a year that is not a number -> 400', r2.s === 400, r2);
    r2 = await call('GET', '/api/form/A18/past?from=1999', ENG);
    check('a year with no approved record -> 404', r2.s === 404, r2);
    r2 = await call('GET', '/api/form/A18/past?from=2025', 'eng.a01@example.com');
    check('another engineer cannot read it -> 404', r2.s === 404, r2);
    r2 = await call('GET', '/api/form/A18/past?from=2025', MGR);
    check('the section manager can read it', r2.s === 200, r2);
  }
  {
    // ---- goal stage: personal goals first (own deadline), then self-evaluation, review, final
    const AD = 'admin.1@example.com';
    const cyc = (await call('GET', '/api/admin/cycles', AD)).j.cycles.find(c => c.year === 2026);
    const setGoalDue = dd => call('POST', '/api/admin/cycles/save', AD, { year: 2026, selfDue: cyc.selfDue, reviewDue: cyc.reviewDue, finalDue: cyc.finalDue, goalDue: dd, confirm: true });
    let g = await setGoalDue('2999-01-01');
    check('a goal deadline after the self deadline -> 400', g.s === 400, g);
    g = await setGoalDue(cyc.selfDue);
    check('goal deadline saved on the open cycle -> 200', g.s === 200, g);
    check('the cycle list returns it', (await call('GET', '/api/admin/cycles', AD)).j.cycles.find(c => c.year === 2026).goalDue === cyc.selfDue, null);
    check('goal date added to a running cycle: nobody is left at Goals set', (await call('GET', '/api/engineers?status=GoalsSet', AD)).j.engineers.length === 0, null);
    const drafts = (await call('GET', '/api/engineers?status=Draft', AD)).j.engineers.filter(e => e.code !== 'A18');
    const E = drafts[0];
    check('a Draft engineer exists for the goal test', !!E, drafts.length);
    if (E) {
      const EM = E.email, cd = '/api/form/' + E.code;
      let q = await call('POST', cd + '/reopen-goals', 'head.dept@example.com', {});
      check('someone else cannot reopen the goals -> 403', q.s === 403, q);
      q = await call('POST', cd + '/reopen-goals', EM, {});
      check('goal date added to a running cycle: the Draft engineer is already in the goal step (reopen -> 409)', q.s === 409 && E.goalStage === true, [q.s, E.goalStage]);
      q = await call('POST', cd + '/reopen-goals', EM, {});
      check('reopening twice -> 409', q.s === 409, q);
      const pl = (await call('GET', '/api/admin/people', AD)).j.people.find(p => p.code === E.code);
      let f2 = (await call('GET', cd, EM)).j;
      check('the form is in the goal stage and editable', f2.stage === 'goal' && f2.canEdit === true && f2.goalFlow === true, [f2.stage, f2.canEdit, f2.goalFlow]);
      check('form routing carries reviewer, approver, and nextReceiver', !!f2.routing && !!f2.routing.approver && !!f2.routing.watcher && !!f2.routing.nextReceiver && f2.routing.nextReceiver.email === pl.reviewer && f2.routing.nextReceiver.role === 'Reviewer', f2.routing);
      check('goal stage allows L&D plan only (L&D actual locked)', f2.canEditLdPlan === true && f2.canEditLdActual === false, [f2.canEditLdPlan, f2.canEditLdActual]);
      const ldSk = f2.skills[0].code, ldSub = f2.skills[0].subs[0].id;
      await call('POST', cd + '/save', EM, { levels: { [ldSk]: { ldPlan: 'goal skill plan', ldActual: 'blocked in goal', subLdPlan: { [ldSub]: 'goal sub plan' }, subLdActual: { [ldSub]: 'blocked sub actual' } } } });
      f2 = (await call('GET', cd, EM)).j;
      check('goal stage saves L&D plan and ignores L&D actual', f2.skills[0].ldPlan === 'goal skill plan' && f2.skills[0].subs[0].ldPlan === 'goal sub plan' && f2.skills[0].ldActual !== 'blocked in goal' && f2.skills[0].subs[0].ldActual !== 'blocked sub actual', [f2.skills[0].ldPlan, f2.skills[0].ldActual, f2.skills[0].subs[0].ldPlan, f2.skills[0].subs[0].ldActual]);
      check('goals open: shown as Not started with the goal tooltip flag', f2.engineer.dstatus === 'Draft' && f2.engineer.goalStage === true, f2.engineer);
      q = await call('GET', '/api/notifications', EM);
      check('the bell asks for the goals', q.s === 200 && JSON.stringify(q.j).includes('"kind":"goal"'), q.j);
      const selfBefore = JSON.stringify(f2.skills.map(k => k.subs.map(b => b.self)));
      await call('POST', cd + '/save', EM, { levels: payload(f2, 3) });
      f2 = (await call('GET', cd, EM)).j;
      check('self levels are not written in the goal stage', JSON.stringify(f2.skills.map(k => k.subs.map(b => b.self))) === selfBefore, null);
      q = await call('POST', cd + '/submit', EM, { levels: {} });
      check('submit goals with goals missing -> 400', q.s === 400, q);
      const gp = o => { const r = {}; f2.skills.forEach(k => { r[k.code] = { goals: Object.fromEntries(k.subs.map(b => [b.id, o])) }; }); return r; };
      q = await call('POST', cd + '/save', EM, { levels: { [f2.skills[0].code]: { goals: { 999999: 3 } } } });
      check('goal for an unknown sub-skill -> 400', q.s === 400, q);
      q = await call('POST', cd + '/save', EM, { levels: { [f2.skills[0].code]: { goals: { [f2.skills[0].subs[0].id]: 9 } } } });
      check('goal 9 -> 400', q.s === 400, q);
      q = await call('POST', cd + '/submit', EM, { levels: gp(3) });
      check('submit goals -> 200 to reviewer for confirmation', q.s === 200 && q.j.goalsSubmitted === true && q.j.receiver && q.j.receiver.email === pl.reviewer && q.j.receiver.role === 'Reviewer' && !!q.j.watcher, q);
      const watchEmail = pl.approver && pl.approver !== pl.reviewer ? pl.approver : null;
      if (watchEmail) {
        q = await call('GET', '/api/notifications', watchEmail);
        check('approver watcher sees personal goals submitted update', q.s === 200 && q.j.sent.some(i => i.kind === 'watcher' && /submitted personal goals/.test(i.title) && i.href === '#form/' + E.code), q.j && q.j.sent.slice(0, 5));
      }
      f2 = (await call('GET', cd, EM)).j;
      check('engineer sees goals in review (read-only)', f2.stage === 'goal_review' && f2.engineer.dstatus === 'GoalsReview' && f2.canEdit === false && f2.canConfirmGoals === false && f2.canReopenGoals === true, [f2.stage, f2.engineer.dstatus, f2.canEdit, f2.canConfirmGoals]);
      q = await call('POST', cd + '/submit', EM, { levels: payload(f2, 3) });
      check('engineer cannot submit self-eval while goals await review -> 403', q.s === 403, q);
      q = await call('GET', '/api/notifications', pl.reviewer);
      check('reviewer bell asks to confirm personal goals', q.s === 200 && JSON.stringify(q.j).includes('"kind":"goal_review"'), q.j);
      let gr = (await call('GET', cd, pl.reviewer)).j;
      check('reviewer form can confirm or send back goals (not edit)', gr.stage === 'goal_review' && gr.canConfirmGoals === true && gr.canReject === true && gr.canEdit === false && gr.routing.nextReceiver.email === EM, [gr.stage, gr.canConfirmGoals, gr.canReject, gr.canEdit]);
      q = await call('POST', cd + '/save', pl.reviewer, { levels: {} });
      check('reviewer cannot save edits in goal_review -> 409', q.s === 409, q);
      q = await call('POST', cd + '/reject', pl.reviewer, { comment: '' });
      check('goal send-back without comment -> 400', q.s === 400, q);
      q = await call('POST', cd + '/reject', pl.reviewer, { comment: 'raise RTL goal' });
      check('reviewer sends back goals -> 200', q.s === 200 && q.j.goalsSentBack === true && q.j.receiver && q.j.receiver.email === EM, q);
      f2 = (await call('GET', cd, EM)).j;
      check('engineer back in goal stage with reviewer feedback banner', f2.stage === 'goal' && !!f2.sentBack && f2.sentBack.comment === 'raise RTL goal', [f2.stage, f2.sentBack]);
      q = await call('POST', cd + '/submit', EM, { levels: gp(3) });
      check('resubmit goals -> 200 to goal_review', q.s === 200 && q.j.goalsSubmitted === true, q);
      q = await call('POST', cd + '/confirm-goals', pl.reviewer, { comment: 'Looks solid' });
      check('reviewer confirms goals -> 200 to engineer', q.s === 200 && q.j.goalsConfirmed === true && q.j.receiver && q.j.receiver.email === EM && !!q.j.watcher, q);
      if (watchEmail) {
        q = await call('GET', '/api/notifications', watchEmail);
        check('approver watcher sees personal goals confirmed update', q.s === 200 && q.j.sent.some(i => i.kind === 'watcher' && /personal goals confirmed/.test(i.title) && i.href === '#form/' + E.code), q.j && q.j.sent.slice(0, 5));
      }
      f2 = (await call('GET', cd, EM)).j;
      check('self-evaluation stage now; goals confirmed with feedback; every sub goal is 3', f2.stage === 'self' && f2.sentBack === null && !!f2.goalFeedback && f2.goalFeedback.comment === 'Looks solid' && f2.skills.every(k => k.target === 3 && k.subs.every(b => b.goal === 3)), [f2.stage, f2.goalFeedback, f2.skills[0].target]);
      q = await call('GET', '/api/notifications', EM);
      check('engineer bell shows goals_confirmed update', q.s === 200 && JSON.stringify(q.j).includes('"kind":"goals_confirmed"'), q.j);
      check('self-eval allows L&D actual only (L&D plan locked)', f2.canEditLdPlan === false && f2.canEditLdActual === true, [f2.canEditLdPlan, f2.canEditLdActual]);
      await call('POST', cd + '/save', EM, { levels: { [ldSk]: { ldPlan: 'blocked in self', ldActual: 'self skill actual', subLdPlan: { [ldSub]: 'blocked sub plan' }, subLdActual: { [ldSub]: 'self sub actual' } } } });
      f2 = (await call('GET', cd, EM)).j;
      check('self-eval keeps L&D plan locked and saves L&D actual', f2.skills[0].ldPlan === 'goal skill plan' && f2.skills[0].subs[0].ldPlan === 'goal sub plan' && f2.skills[0].ldActual === 'self skill actual' && f2.skills[0].subs[0].ldActual === 'self sub actual', [f2.skills[0].ldPlan, f2.skills[0].ldActual, f2.skills[0].subs[0].ldPlan, f2.skills[0].subs[0].ldActual]);
      check('the goals can be reopened', f2.canReopenGoals === true, f2.canReopenGoals);
      check('goals confirmed: shown as GoalsSet', f2.engineer.dstatus === 'GoalsSet' && f2.engineer.goalStage === false, f2.engineer);
      q = await call('GET', '/api/engineers?status=GoalsSet', AD);
      check('the Goals confirmed filter lists the engineer', q.s === 200 && q.j.engineers.some(x => x.code === E.code && x.dstatus === 'GoalsSet'), q.j && q.j.engineers && q.j.engineers.length);
      q = await call('GET', '/api/home', AD);
      check('home status counts include GoalsReview and GoalsSet', q.s === 200 && q.j.statusCounts.GoalsSet >= 1 && q.j.statusCounts.GoalsReview >= 0 && q.j.statusCounts.Draft >= 0, q.j && q.j.statusCounts);
      q = await call('GET', '/api/engineer/' + E.code, AD);
      check('the engineer panel carries the display state', q.s === 200 && q.j.engineer.dstatus === 'GoalsSet', q.j && q.j.engineer);
      await call('POST', cd + '/save', EM, { levels: { [f2.skills[0].code]: { goals: { [f2.skills[0].subs[0].id]: 5 } } } });
      f2 = (await call('GET', cd, EM)).j;
      check('goals are locked in the self-evaluation stage', f2.skills[0].subs[0].goal === 3, f2.skills[0].subs[0].goal);
      q = await call('GET', cd + '/past?from=2025', EM);
      check('the past-year data carries sub-skill goals', q.s === 200 && q.j.subGoals && typeof q.j.subGoals === 'object', q.j && Object.keys(q.j));
      q = await call('POST', cd + '/reopen-goals', EM, {});
      check('reopen again -> 200', q.s === 200, q);
      q = await call('POST', cd + '/submit', EM, { levels: gp(4) });
      check('resubmit goals -> 200', q.s === 200 && q.j.goalsSubmitted === true, q);
      q = await call('POST', cd + '/confirm-goals', pl.reviewer, {});
      check('reviewer confirms reopened goals -> 200', q.s === 200 && q.j.goalsConfirmed === true, q);
      f2 = (await call('GET', cd, EM)).j;
      q = await call('POST', cd + '/submit', EM, { levels: payload(f2, 3) });
      check('self-evaluation submit -> 200', q.s === 200 && q.j.status === 'SelfEvaluated', q);
      check('self-eval submit returns assigned reviewer as receiver', q.j.receiver && q.j.receiver.role === 'Reviewer' && q.j.receiver.email === pl.reviewer, q.j.receiver);
      q = await call('POST', cd + '/reopen-goals', EM, {});
      check('after the self-evaluation is submitted the engineer cannot reopen -> 409', q.s === 409, q);
      const rf = (await call('GET', cd, pl.reviewer)).j;
      check('review stage locks both L&D plan and L&D actual', rf.canEditLdPlan === false && rf.canEditLdActual === false, [rf.canEditLdPlan, rf.canEditLdActual]);
      check('review form routing nextReceiver is approver or DeptHead', !!rf.routing && !!rf.routing.nextReceiver && (rf.routing.nextReceiver.role === 'Approver' || rf.routing.nextReceiver.role === 'Department Head') && !!rf.routing.nextReceiver.email, rf.routing && rf.routing.nextReceiver);
      await call('POST', cd + '/save', pl.reviewer, { levels: { [ldSk]: { ldPlan: 'rev blocked plan', ldActual: 'rev blocked actual', subLdPlan: { [ldSub]: 'rev blocked sub plan' }, subLdActual: { [ldSub]: 'rev blocked sub actual' } } } });
      const rf2 = (await call('GET', cd, pl.reviewer)).j;
      check('reviewer save cannot overwrite L&D plan or actual', rf2.skills[0].ldPlan === 'goal skill plan' && rf2.skills[0].ldActual === 'self skill actual' && rf2.skills[0].subs[0].ldPlan === 'goal sub plan' && rf2.skills[0].subs[0].ldActual === 'self sub actual', [rf2.skills[0].ldPlan, rf2.skills[0].ldActual, rf2.skills[0].subs[0].ldPlan, rf2.skills[0].subs[0].ldActual]);
      q = await call('POST', cd + '/reject', pl.reviewer, { comment: 'goals too low', reopenGoals: true });
      check('the reviewer sends back and reopens the goals -> 200', q.s === 200 && q.j.status === 'Draft' && q.j.receiver && q.j.receiver.email === EM, q);
      f2 = (await call('GET', cd, EM)).j;
      check('the engineer is back in the goal stage', f2.stage === 'goal', f2.stage);
      q = await call('GET', '/api/audit', AD);
      check('goal submit, confirm, and reopen are audited', q.s === 200 && ['Submitted goals', 'Confirmed goals', 'Reopened goals'].every(a => q.j.entries.some(e => e.action === a)), q.j.entries.slice(0, 10).map(e => e.action));
    }
    g = await setGoalDue('');
    check('clearing mandatory goal deadline rejected -> 400', g.s === 400, g);
  }
  {
    // ---- goals, provisional Self/Reviewer, sub-skill goal in engineer detail, and default scale in cell-info
    const hmH = (await call('GET', '/api/heatmap', HEAD)).j;
    const allEngs = hmH.sections.flatMap(s => s.engineers);
    check('heatmap rows carry goals and subGoals objects', allEngs.every(e => e.goals && typeof e.goals === 'object' && e.subGoals && typeof e.subGoals === 'object'), allEngs[0] && { g: allEngs[0].goals, sg: allEngs[0].subGoals });
    const apEng = allEngs.find(e => e.status === 'Approved');
    const drEng = allEngs.find(e => e.status === 'Draft');
    const rvEng = allEngs.find(e => e.status === 'Reviewed');
    check('approved and draft rows have provisional=null', (!apEng || apEng.provisional === null) && (!drEng || drEng.provisional === null), { ap: apEng && apEng.provisional, dr: drEng && drEng.provisional });
    if (rvEng) {
      check('head sees reviewer provisional levels for Reviewed engineer', !!rvEng.provisional && rvEng.provisional.stage === 'reviewer', rvEng.provisional);
      const ownRows = (await call('GET', '/api/engineers', rvEng.email)).j.engineers;
      const own = ownRows.find(e => e.code === rvEng.code);
      check('engineer does NOT see reviewer provisional levels on own unapproved row', !own || !own.provisional || own.provisional.stage === 'self', own && own.provisional);
    }
    const ed = (await call('GET', '/api/engineer/A01', HEAD)).j;
    check('engineer detail carries goal field on every sub-skill', ed.skills.every(s => (s.subs || []).every(b => 'goal' in b)), ed.skills[0] && ed.skills[0].subs && ed.skills[0].subs[0]);
    const ci = (await call('GET', '/api/cell-info?code=A01&field=final_level:RTL', HEAD)).j;
    check('cell-info returns 5-level default scale and goal field', Array.isArray(ci.scale) && ci.scale.length === 5 && ci.scale.every(x => x.level && x.name && 'descriptor' in x && 'evidence' in x) && 'goal' in ci, { scLen: ci.scale && ci.scale.length, hasGoal: 'goal' in ci });
    // ---- export enrichments: ldBySkill / subLd, drawer notes, sub-skill L&D, and multi-sheet XLSX
    check('heatmap rows carry ldBySkill and subLd objects', allEngs.every(e => e.ldBySkill && typeof e.ldBySkill === 'object' && e.subLd && typeof e.subLd === 'object'), allEngs[0] && { ld: allEngs[0].ldBySkill, sld: allEngs[0].subLd });
    check('engineer detail carries evidence notes and sub-skill L&D fields', ed.skills.every(s => 'selfNote' in s && 'reviewerNote' in s && 'finalNote' in s && (s.subs || []).every(b => 'ldPlan' in b && 'ldActual' in b)), ed.skills[0]);
    if (rvEng) {
      const ownD = (await call('GET', '/api/engineer/' + rvEng.code, rvEng.email)).j;
      check('engineer does NOT see reviewerNote on own unapproved detail', ownD.skills.every(s => !s.reviewerNote), ownD.skills.map(s => s.reviewerNote));
    }
    const XL = require('../public/xlsx.js');
    const ms = XL.buildSheets([{ name: 'Summary', rows: [['A', 'B'], [1, 2]] }, { name: 'Sub-skills', rows: [['C'], ['ok']] }, { name: 'L&D', rows: [['D'], ['plan']] }]);
    const msStr = Buffer.from(ms).toString('latin1');
    check('XL.buildSheets produces valid 3-sheet ZIP', ms[0] === 0x50 && ms[1] === 0x4b && msStr.includes('xl/worksheets/sheet1.xml') && msStr.includes('xl/worksheets/sheet2.xml') && msStr.includes('xl/worksheets/sheet3.xml'), { len: ms.length });
    const ss = XL.build([['H'], [42]], 'Single');
    check('XL.build remains backwards-compatible', ss[0] === 0x50 && ss[1] === 0x4b && Buffer.from(ss).toString('latin1').includes('xl/worksheets/sheet1.xml'), { len: ss.length });
  }
  {
    // ---- Admin can edit goals and run full workflow / change requests in production mode (SKILL_TEST_MODE=0)
    const AD = 'admin.1@example.com';
    const drList = (await call('GET', '/api/engineers?status=Draft', AD)).j.engineers;
    const targetE = drList.find(x => x.goalStage) || drList[0];
    check('Draft engineer available for production-mode Admin edit test', !!targetE, drList.length);
    if (targetE) {
      let af = (await call('GET', '/api/form/' + targetE.code, AD)).j;
      const gSkill = af.skills.find(k => k.subs && k.subs.length);
      const gSub = gSkill.subs[0];
      r = await call('POST', '/api/admin/direct-edit', AD, { code: targetE.code, year: 2026, field: 'goal_sub:' + gSub.id, newValue: 5, reason: 'admin goal adjust' });
      check('Admin can direct-edit personal goal sub-skill in production mode', r.s === 200 && r.j.changed === 1, r);
      const afAfterGoal = (await call('GET', '/api/form/' + targetE.code, AD)).j;
      const gSkillAfter = afAfterGoal.skills.find(k => k.code === gSkill.code);
      check('direct-edited goal sub-skill persists and derives parent target', gSkillAfter.subs.find(b => b.id === gSub.id).goal === 5 && gSkillAfter.target != null, { subGoal: gSkillAfter.subs.find(b => b.id === gSub.id).goal, target: gSkillAfter.target });

      // Direct-edited unapproved Final shows as provisional draft_final (F) to Admin/Head, hidden from engineer
      r = await call('POST', '/api/admin/direct-edit', AD, { code: targetE.code, year: 2026, field: 'final_sub:' + gSub.id, newValue: 4, reason: 'admin draft final test' });
      check('Admin can direct-edit unapproved final_sub on Draft engineer', r.s === 200 && r.j.changed === 1, r);
      const hmDraftFin = (await call('GET', '/api/heatmap', HEAD)).j.sections.flatMap(s => s.engineers).find(x => x.code === targetE.code);
      check('unapproved direct-edited Final shows as provisional draft_final in heatmap',
        !!hmDraftFin && !!hmDraftFin.provisional && hmDraftFin.provisional.stage === 'draft_final' && hmDraftFin.provisional.subLevels[gSub.id] === 4,
        hmDraftFin && hmDraftFin.provisional);
      const detDraftFin = (await call('GET', '/api/engineer/' + targetE.code, HEAD)).j;
      const dSk = detDraftFin.skills.find(k => k.code === gSkill.code);
      const dSub = dSk && dSk.subs.find(b => b.id === gSub.id);
      check('engineer detail keeps final=null and exposes draftFinal on unapproved engineer',
        !!dSub && dSub.final === null && dSub.draftFinal === 4, dSub);
      const ownDetDraft = (await call('GET', '/api/engineer/' + targetE.code, targetE.email)).j;
      const ownSubDraft = ownDetDraft.skills.find(k => k.code === gSkill.code).subs.find(b => b.id === gSub.id);
      check('engineer does NOT see unapproved draftFinal on own record', ownSubDraft.draftFinal === null, ownSubDraft);
      await call('POST', '/api/admin/direct-edit', AD, { code: targetE.code, year: 2026, field: 'final_sub:' + gSub.id, newValue: '', reason: 'cleanup' });

      const mkP = (form, lv, key) => {
        const out = {};
        form.skills.forEach(k => {
          if (key === 'goal') out[k.code] = k.subs.length ? { goals: Object.fromEntries(k.subs.map(b => [b.id, lv])) } : { target: lv };
          else out[k.code] = k.subs.length ? { subs: Object.fromEntries(k.subs.map(b => [b.id, lv])) } : { level: lv };
        });
        return out;
      };
      if (afAfterGoal.stage === 'goal') {
        r = await call('POST', '/api/form/' + targetE.code + '/submit', AD, { levels: mkP(afAfterGoal, 3, 'goal') });
        check('Admin submits personal goals in production mode', r.s === 200 && r.j.goalsSubmitted === true, r);
        af = (await call('GET', '/api/form/' + targetE.code, AD)).j;
        check('Admin can confirm goals in production mode', af.stage === 'goal_review' && af.canConfirmGoals === true && af.adminEdit === true && af.testAdmin === false, { st: af.stage, cg: af.canConfirmGoals, ae: af.adminEdit, ta: af.testAdmin });
        r = await call('POST', '/api/form/' + targetE.code + '/confirm-goals', AD, { comment: 'admin confirmed' });
        check('Admin confirms goals in production mode', r.s === 200 && r.j.goalsConfirmed === true, r);
      }
      af = (await call('GET', '/api/form/' + targetE.code, AD)).j;
      r = await call('POST', '/api/form/' + targetE.code + '/submit', AD, { levels: mkP(af, 3, 'self') });
      check('Admin submits self-eval in production mode', r.s === 200 && r.j.status === 'SelfEvaluated', r);
      af = (await call('GET', '/api/form/' + targetE.code, AD)).j;
      r = await call('POST', '/api/form/' + targetE.code + '/submit', AD, { levels: mkP(af, 4, 'review') });
      check('Admin submits review in production mode', r.s === 200 && r.j.status === 'Reviewed', r);
      af = (await call('GET', '/api/form/' + targetE.code, AD)).j;
      r = await call('POST', '/api/form/' + targetE.code + '/approve', AD, { levels: mkP(af, 4, 'final') });
      check('Admin approves final levels in production mode', r.s === 200 && r.j.status === 'Approved', r);

      const crSub = af.skills.find(k => k.subs && k.subs.length).subs[0];
      r = await call('POST', '/api/change-requests', AD, { code: targetE.code, field: 'final_sub:' + crSub.id, newValue: 5, reason: 'admin prod cr' });
      check('Admin proposes change request in production mode', r.s === 200 && r.j.id, r);
      r = await call('POST', '/api/change-requests/' + r.j.id + '/approve', AD, {});
      check('Admin approves change request in production mode', r.s === 200, r);
    }
  }
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => { console.log('TEST CRASH', e); });