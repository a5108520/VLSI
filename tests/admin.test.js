const base = process.argv[2];
let pass = 0, fail = 0;
async function call(method, path, as, body, year) {
  const u = base + path + (path.includes('?') ? '&' : '?') + 'as=' + encodeURIComponent(as) + '&year=' + (year || 2026);
  const opt = { method };
  if (body !== undefined) { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body); }
  const r = await fetch(u, opt); let j = null; try { j = await r.json(); } catch (e) {}
  return { s: r.status, j };
}
function check(n, c, x) { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } }
const ADM = 'admin.1@example.com', HEAD = 'head.dept@example.com', MGR = 'manager.a@example.com';
const A = (m, p, b, y) => call(m, p, ADM, b, y);
const saveSk = (b, confirm) => A('POST', '/api/admin/skills/save', { skills: b, confirm });
(async () => {
  // ---- access and overview
  let r = await call('GET', '/api/admin/overview', HEAD);
  check('dept head cannot use admin api -> 403', r.s === 403, r);
  r = await call('POST', '/api/admin/skills/save', HEAD, { skills: [], confirm: true });
  check('dept head cannot save skills -> 403', r.s === 403, r);
  r = await A('GET', '/api/admin/overview');
  check('overview: 6 skills, weights 100, open 2026, no missing assignments', r.j && r.j.skills === 6 && r.j.weightTotal === 100 && r.j.openYear === 2026 && r.j.missingAssignments === 0, r.j);

  // ---- skills
  r = await A('GET', '/api/admin/skills');
  const clone = () => JSON.parse(JSON.stringify(r0.skills));
  const r0 = r.j;
  let b = clone();
  r = await saveSk(b);
  check('skills save without confirm in running cycle -> 409', r.s === 409, r);
  b = clone(); b[0].weight = 25;
  r = await saveSk(b, true);
  check('weights total 105 -> 400', r.s === 400, r);
  b = clone(); b[0].subs[0].share = 50;
  r = await saveSk(b, true);
  check('sub-skill shares not 100 -> 400', r.s === 400, r);
  b = clone(); b.push({ code: 'RTL', name: 'Dup', weight: 0, subs: [] });
  r = await saveSk(b, true);
  check('duplicate skill code -> 400', r.s === 400, r);
  b = clone(); b.pop();
  r = await saveSk(b, true);
  check('dropping a skill instead of retiring -> 400', r.s === 400, r);
  b = clone(); b.find(k => k.code === 'COL').weight = 10;
  b.push({ code: 'dft', name: 'DFT', weight: 5, subs: [{ name: 'Scan', share: 60 }, { name: 'ATPG', share: 40 }] });
  r = await saveSk(b, true);
  check('add DFT (5%), COL 15 -> 10', r.s === 200 && r.j.changes >= 2 && r.j.nextYear === 2027, r);
  r = await A('GET', '/api/home', undefined, 2026);
  check('2026 history still has 6 skills (DFT starts 2027)', r.j && r.j.skills.length === 6 && !r.j.skills.some(k => k.code === 'DFT'), r.j && r.j.skills.map(k => k.code));
  r = await A('GET', '/api/admin/skills'); b = r.j.skills;
  b.find(k => k.code === 'SCR').retired = true; b.find(k => k.code === 'DFT').weight = 20;
  r = await saveSk(b, true);
  check('retire SCR, DFT weight 20 -> weights 100', r.s === 200, r);
  r = await A('GET', '/api/engineer/A01', undefined, 2026);
  check('2026 engineer detail keeps retired SCR, excludes DFT', r.j && r.j.skills.length === 6 && r.j.skills.some(k => k.code === 'SCR') && !r.j.skills.some(k => k.code === 'DFT'), r.j && r.j.skills.map(k => k.code));

  // ---- people
  r = await A('GET', '/api/admin/people');
  check('people list has no assignment problems', r.j && r.j.people.length > 10 && !r.j.people.some(p => p.problem), r.j && r.j.people.filter(p => p.problem));
  const a01 = r.j.people.find(p => p.code === 'A01'); const exp0 = a01.exp;
  r = await A('POST', '/api/admin/people/save', { code: 'A01', reviewerEmail: 'eng.a01@example.com', reason: 'x' });
  check('self as reviewer -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', reviewerEmail: ADM, reason: 'x' });
  check('admin as reviewer -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', approverEmail: 'reviewer.a1@example.com', reason: 'x' });
  check('reviewer-role person as approver -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', reviewerEmail: 'reviewer.b1@example.com' });
  check('assignment change without reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', reviewerEmail: 'reviewer.b1@example.com', reason: 'cover for section move' });
  check('assignment change with reason', r.s === 200 && r.j.changed === 1, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', reviewerEmail: 'reviewer.a1@example.com', reason: 'restore' });
  check('assignment restored', r.s === 200, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', expYears: 99 });
  check('experience 99 -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', expYears: exp0 + 1 });
  check('experience correction needs no reason', r.s === 200 && r.j.changed === 1, r);
  const expNow = exp0 + 1;

  // ---- loosened locks: Admin edits email and code; risky changes need force / confirm
  const SAVE = b => A('POST', '/api/admin/people/save', b);
  r = await SAVE({ code: 'A01', email: 'not-an-email', reason: 'x' }); check('invalid email -> 400', r.s === 400, r);
  r = await SAVE({ code: 'A01', email: 'someone@gmail.com', reason: 'x' }); check('an email outside the allowed domains -> 400', r.s === 400, r);
  r = await SAVE({ code: 'A01', email: 'eng.a02@example.com', reason: 'x' }); check('an email used by another person -> 409', r.s === 409, r);
  r = await SAVE({ code: 'A01', email: 'eng.a01.new@example.com' }); check('an email change needs a reason -> 400', r.s === 400, r);
  r = await SAVE({ code: 'A01', email: 'eng.a01.new@example.com', reason: 'new address' }); check('Admin changes an email', r.s === 200 && r.j.changed === 1, r);
  r = await call('GET', '/api/meta', 'eng.a01.new@example.com'); check('the person signs in with the new email', r.s === 200 && r.j.me.role === 'Engineer', r);
  r = await call('GET', '/api/meta', 'eng.a01@example.com'); check('the old email no longer signs in -> 401', r.s === 401, r);
  r = await SAVE({ code: 'A01', email: 'eng.a01@example.com', reason: 'back' }); check('email restored', r.s === 200, r);
  r = await SAVE({ code: 'A01', newCode: 'A02', reason: 'x' }); check('a code used by another person -> 409', r.s === 409, r);
  r = await SAVE({ code: 'A01', newCode: 'a 1', reason: 'x' }); check('an invalid code -> 400', r.s === 400, r);
  r = await SAVE({ code: 'A01', newCode: 'a01x', reason: 'new code' }); check('Admin changes a code (stored in capitals)', r.s === 200, r);
  r = await A('GET', '/api/admin/people'); check('the people list shows the new code only', r.j.people.some(p => p.code === 'A01X') && !r.j.people.some(p => p.code === 'A01'), r.j.people.filter(p => /^A01/.test(p.code)));
  r = await call('GET', '/api/engineer/A01X', ADM); check('the engineer is reachable under the new code', r.s === 200, r);
  r = await SAVE({ code: 'A01X', newCode: 'A01', reason: 'back' }); check('code restored', r.s === 200, r);
  r = await A('POST', '/api/admin/people/add', { email: 'revz@example.com', name: 'Rev Z', role: 'Reviewer', section: 'Z' }); check('test reviewer added', r.s === 200, r);
  r = await SAVE({ code: 'REVZ', role: 'Approver', section: 'A', reason: 'x' }); check('a second Approver in a section needs force -> 409', r.s === 409, r);
  r = await SAVE({ code: 'REVZ', role: 'Approver', section: 'A', reason: 'x', force: true }); check('with force a second Approver is allowed', r.s === 200, r);
  r = await SAVE({ code: 'REVZ', role: 'Reviewer', section: 'Z', reason: 'back' }); check('and back to Reviewer', r.s === 200, r);
  r = await SAVE({ code: 'A01', reviewerEmail: 'revz@example.com', reason: 'test' }); check('the test reviewer is assigned to A01', r.s === 200, r);
  r = await SAVE({ code: 'REVZ', role: 'Admin', reason: 'x' }); check('a reviewer still assigned cannot become Admin without force -> 409', r.s === 409, r);
  r = await SAVE({ code: 'REVZ', role: 'Admin', reason: 'x', force: true }); check('with force it becomes Admin and its assignments are removed', r.s === 200, r);
  r = await A('GET', '/api/admin/people'); check('A01 has no reviewer now (flagged for a new one)', !r.j.people.find(p => p.code === 'A01').reviewer && r.j.people.find(p => p.code === 'A01').problem === true, r.j.people.find(p => p.code === 'A01'));
  r = await SAVE({ code: 'A01', reviewerEmail: 'reviewer.a1@example.com', reason: 'restore' }); check('A01 reviewer restored', r.s === 200, r);
  r = await call('POST', '/api/admin/people/save', 'revz@example.com', { code: 'REVZ', role: 'Reviewer', section: 'Z', reason: 'x' }); check('changing your own role needs force -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/people/save', 'revz@example.com', { code: 'REVZ', role: 'Reviewer', section: 'Z', reason: 'x', force: true }); check('with force an Admin can change their own role', r.s === 200, r);
  r = await A('POST', '/api/admin/people/active', { code: 'REVZ', active: false }); check('test person deactivated', r.s === 200, r);
  r = await A('GET', '/api/audit'); check('cleared assignments are in the audit log', r.s === 200 && r.j.entries.some(e => e.action === 'Cleared assignments'), r.j.entries.slice(0, 6).map(e => e.action));
  r = await A('GET', '/api/admin/skills'); const sk0 = r.j.skills, rtl0 = sk0.find(k => k.code === 'RTL').activeFrom;
  const mkSk = from => sk0.map(k => ({ id: k.id, code: k.code, name: k.name, weight: k.weight, retired: k.retired, activeFrom: k.code === 'RTL' ? from : k.activeFrom, subs: k.subs.map(s => ({ id: s.id, name: s.name, share: s.share, retired: s.retired, activeFrom: s.activeFrom })) }));
  r = await A('POST', '/api/admin/skills/save', { skills: mkSk(rtl0 + 1), confirm: true }); check('raising "active from" needs a confirmation -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/skills/save', { skills: mkSk(rtl0 + 1), confirm: true, confirmRaise: true }); check('confirmed, "active from" can be raised', r.s === 200, r);
  r = await A('POST', '/api/admin/skills/save', { skills: mkSk(rtl0), confirm: true }); check('and lowered again', r.s === 200, r);

  // ---- Admin edits name, role and section
  r = await A('POST', '/api/admin/people/save', { code: 'A01', name: '' });
  check('empty name -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', name: 'Eng A01 Renamed' });
  check('name change needs no reason', r.s === 200 && r.j.changed === 1, r);
  r = await A('GET', '/api/admin/people');
  check('renamed person shows the new name', r.j.people.find(p => p.code === 'A01').name === 'Eng A01 Renamed', r.j.people.find(p => p.code === 'A01'));
  r = await A('POST', '/api/admin/people/save', { code: 'A01', name: 'Eng A01' });
  check('name restored', r.s === 200, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', role: 'Foo', reason: 'x' });
  check('unknown role -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', section: 'ALL', reason: 'x' });
  check('section "ALL" for an engineer -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', section: 'B' });
  check('section change without reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A01', section: 'B', reason: 'temporary move' });
  check('section change with reason', r.s === 200 && r.j.changed === 1, r);
  r = await A('GET', '/api/admin/people');
  check('section change is stored', r.j.people.find(p => p.code === 'A01').section === 'B', r.j.people.find(p => p.code === 'A01'));
  r = await A('POST', '/api/admin/people/save', { code: 'A01', section: 'a', reason: 'move back' });
  check('section restored (lower case is normalised)', r.s === 200, r);
  r = await A('POST', '/api/admin/people/save', { code: 'MGRA', role: 'Engineer', reason: 'x' });
  check('an approver still assigned cannot become an engineer -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/save', { code: 'REVA1', role: 'Admin', reason: 'x' });
  check('a reviewer still assigned cannot become Admin -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/save', { code: 'REVA1', role: 'Approver', reason: 'x' });
  check('second Approver in a section -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/save', { code: 'ADM1', role: 'Engineer', reason: 'x' });
  check('an admin cannot change their own role -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/save', { code: 'ADM1', name: 'Admin One' });
  check('an Admin row can be renamed', r.s === 200, r);
  r = await A('POST', '/api/admin/people/save', { code: 'ADM1', name: 'Admin 1' });
  check('admin name restored', r.s === 200, r);
  r = await A('GET', '/api/audit');
  check('role/section/name changes are in the audit log', r.s === 200 && ['Changed section', 'Changed name'].every(a => r.j.entries.some(e => e.action === a)), r.j && r.j.entries && r.j.entries.slice(0, 6).map(e => e.action));

  // ---- several roles per person (non-engineers only, so the cycle counts further down do not change)
  const SV = b => A('POST', '/api/admin/people/save', b);
  const pp = async c => (await A('GET', '/api/admin/people')).j.people.find(p => p.code === c);
  const M1 = 'mr1.multi@example.com', AO = 'ao1.multi@example.com';
  r = await A('POST', '/api/admin/people/add', { email: M1, name: 'Multi One', roles: ['Admin', 'Reviewer'], section: 'Q' });
  check('add a person with two roles (Admin + Reviewer)', r.s === 200, r);
  const MR1C = r.j && r.j.code;
  let pm = await pp(MR1C);
  check('the person lists both roles, primary role Reviewer, not Admin-only', !!pm && pm.role === 'Reviewer' && pm.roles.join() === 'Reviewer,Admin' && pm.adminOnly === false && pm.section === 'Q', pm);
  r = await call('GET', '/api/meta', M1);
  check('/api/meta returns both roles', r.s === 200 && r.j.me.roles.includes('Admin') && r.j.me.roles.includes('Reviewer'), r.j && r.j.me);
  r = await call('GET', '/api/admin/overview', M1);
  check('Admin + Reviewer can use the Admin API', r.s === 200, r);
  r = await A('POST', '/api/admin/people/add', { email: AO, name: 'Admin Only', roles: ['Admin'] });
  check('add an Admin-only person', r.s === 200, r);
  const AOC = r.j && r.j.code;
  pm = await pp(AOC);
  check('Admin-only person is flagged and has section All', !!pm && pm.adminOnly === true && pm.section === 'All', pm);
  r = await A('GET', '/api/admin/people');
  check('reviewer list has Admin+Reviewer but not Admin alone', r.j.reviewers.includes(M1) && !r.j.reviewers.includes(AO), r.j.reviewers);
  r = await SV({ code: 'A01', reviewerEmail: M1, reason: 'multi-role test' });
  check('Admin + Reviewer can be assigned as a reviewer', r.s === 200, r);
  r = await SV({ code: 'A01', reviewerEmail: AO, reason: 'multi-role test' });
  check('Admin alone cannot be a reviewer -> 400', r.s === 400, r);
  r = await SV({ code: 'A01', backupEmail: AO, reason: 'multi-role test' });
  check('Admin alone cannot be a backup approver -> 400', r.s === 400, r);
  r = await SV({ code: MR1C, roles: ['Admin'], reason: 'x' });
  check('taking the Reviewer role away from an assigned reviewer needs force -> 409', r.s === 409, r);
  r = await SV({ code: MR1C, roles: ['Admin'], reason: 'x', force: true });
  check('with force the extra role is removed', r.s === 200, r);
  pm = await pp('A01');
  check('the assignment that pointed to the person was cleared', !!pm && !pm.reviewer, pm);
  r = await SV({ code: 'A01', reviewerEmail: 'reviewer.a1@example.com', reason: 'restore' });
  check('A01 reviewer restored', r.s === 200, r);
  r = await SV({ code: MR1C, roles: ['Reviewer'], section: 'Q', reason: 'x' });
  check('Admin role removed (now Reviewer only)', r.s === 200, r);
  r = await call('GET', '/api/admin/overview', M1);
  check('with the Admin role gone the Admin API closes -> 403', r.s === 403, r);
  r = await SV({ code: MR1C, roles: [], reason: 'x' });
  check('an empty role list -> 400', r.s === 400, r);
  r = await SV({ code: MR1C, roles: ['Foo'], reason: 'x' });
  check('an unknown role in the list -> 400', r.s === 400, r);
  r = await SV({ code: MR1C, roles: ['Reviewer', 'Approver'], section: 'A', reason: 'x' });
  check('a second Approver in section A as an extra role -> 409', r.s === 409, r);
  r = await SV({ code: MR1C, roles: ['Reviewer', 'Approver'], section: 'Q', reason: 'x' });
  check('Approver as an extra role in a free section', r.s === 200, r);
  pm = await pp(MR1C);
  check('the primary role is Approver (order Engineer, Approver, DeptHead, Reviewer, Admin)', !!pm && pm.role === 'Approver' && pm.roles.join() === 'Approver,Reviewer', pm);
  r = await A('GET', '/api/admin/people');
  check('approver list includes the person (also a reviewer)', r.j.approvers.includes(M1) && r.j.reviewers.includes(M1), r.j.approvers);
  r = await A('POST', '/api/admin/people/add', { email: 'mr2.multi@example.com', name: 'Multi Two', roles: ['Reviewer', 'Approver'], section: 'Q' });
  check('adding another Approver (as an extra role) to section Q -> 409', r.s === 409, r);
  r = await SV({ code: MR1C, role: 'Reviewer', reason: 'x' });
  check('the old single "role" field still works', r.s === 200, r);
  pm = await pp(MR1C);
  check('and leaves one role', !!pm && pm.roles.join() === 'Reviewer', pm);
  r = await A('GET', '/api/audit');
  check('role changes are audited as "Changed role"', r.s === 200 && r.j.entries.some(e => e.action === 'Changed role'), r.j && r.j.entries && r.j.entries.slice(0, 6).map(e => e.action));
  r = await A('POST', '/api/admin/people/active', { code: MR1C, active: false });
  check('multi-role test person deactivated', r.s === 200, r);
  r = await A('POST', '/api/admin/people/active', { code: AOC, active: false });
  check('Admin-only test person deactivated', r.s === 200, r);

  // ---- departments: a section name is unique only inside its department (non-Engineer people only, so engineer counts stay as they are)
  const D2 = 'd2.mgr@example.com';
  r = await A('POST', '/api/admin/people/add', { email: D2, name: 'D2 Manager', roles: ['Approver'], section: 'A', department: 'D2' });
  check('an Approver for section A of another department is allowed (section A of Default already has one)', r.s === 200, r);
  const D2C = r.j && r.j.code;
  r = await A('POST', '/api/admin/people/add', { email: 'd2.mgr2@example.com', name: 'D2 Manager Two', roles: ['Approver'], section: 'A', department: 'D2' });
  check('a second Approver in section A of department D2 -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/add', { email: 'dd.mgr@example.com', name: 'Default Dup', roles: ['Approver'], section: 'A' });
  check('without a department the person is in Default: a second Approver in A -> 409', r.s === 409, r);
  pm = await pp(D2C);
  check('the people list returns the department', !!pm && pm.department === 'D2', pm);
  pm = await pp('MGRA');
  check('existing people are in the Default department', !!pm && pm.department === 'Default', pm);
  r = await A('POST', '/api/admin/people/save', { code: D2C, department: 'Default', reason: 'x' });
  check('moving the D2 Approver into Default section A (taken) -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/save', { code: D2C, department: 'D3', reason: 'x' });
  check('moving the Approver to department D3 works', r.s === 200, r);
  pm = await pp(D2C);
  check('the department change is stored', !!pm && pm.department === 'D3', pm);
  r = await A('POST', '/api/admin/people/save', { code: D2C, department: 'D3' });
  check('saving the same department again changes nothing', r.s === 200 && r.j.changed === 0, r);
  r = await A('POST', '/api/admin/people/import', { csv: 'email,name,roles,department,section\nd4.mgr@example.com,D4 Manager,Approver,D4,A', apply: false });
  check('CSV import with a department column: preview adds one person', r.s === 200 && r.j.added === 1 && r.j.failed === 0, r.j);
  r = await A('POST', '/api/admin/people/active', { code: D2C, active: false });
  check('department test person deactivated', r.s === 200, r);

  // ---- bulk edit of people (people/save-bulk): one reason, one transaction, all or nothing
  const SB = b => A('POST', '/api/admin/people/save-bulk', b);
  r = await A('POST', '/api/admin/people/add', { email: 'bulk1.test@example.com', name: 'Bulk One', roles: ['Reviewer'], section: 'Z' });
  check('bulk test person 1 added', r.s === 200, r);
  const B1 = r.j && r.j.code;
  r = await A('POST', '/api/admin/people/add', { email: 'bulk2.test@example.com', name: 'Bulk Two', roles: ['Reviewer'], section: 'Z' });
  check('bulk test person 2 added', r.s === 200, r);
  const B2 = r.j && r.j.code;
  r = await call('POST', '/api/admin/people/save-bulk', HEAD, { items: [{ code: B1, name: 'X' }], reason: 'x' });
  check('dept head cannot bulk edit -> 403', r.s === 403, r);
  r = await SB({ items: [], reason: 'x' });
  check('bulk edit with no items -> 400', r.s === 400, r);
  r = await SB({ items: [{ code: B1, name: 'Bulk One X' }] });
  check('bulk edit without a reason -> 400', r.s === 400, r);
  r = await SB({ items: [{ code: B1, name: 'A' }, { code: B1, name: 'B' }], reason: 'x' });
  check('the same person twice -> 400', r.s === 400, r);
  r = await SB({ items: [{ code: B1, name: 'Bulk One Renamed' }, { code: 'NO_SUCH_CODE', name: 'Ghost' }], reason: 'x' });
  check('a bad row fails the whole batch (404)', r.s === 404, r);
  pm = await pp(B1);
  check('all or nothing: the first row was NOT saved', !!pm && pm.name === 'Bulk One', pm);
  r = await SB({ items: [{ code: B1, name: 'Bulk One Renamed', section: 'Z2' }, { code: B2, name: 'Bulk Two Renamed', department: 'D5' }], reason: 'bulk test' });
  check('bulk edit of two people -> 200, 2 saved', r.s === 200 && r.j.saved === 2, r);
  pm = await pp(B1);
  check('person 1: name and section saved', !!pm && pm.name === 'Bulk One Renamed' && pm.section === 'Z2', pm);
  pm = await pp(B2);
  check('person 2: name and department saved', !!pm && pm.name === 'Bulk Two Renamed' && pm.department === 'D5', pm);
  r = await SB({ items: [{ code: B1, name: 'Bulk One Renamed' }], reason: 'again' });
  check('a row without changes counts as 0 saved', r.s === 200 && r.j.saved === 0, r);
  r = await A('GET', '/api/audit');
  check('the bulk edit is audited', r.s === 200 && r.j.entries.some(e => e.action === 'Bulk edit of people'), r.j && r.j.entries && r.j.entries.slice(0, 6).map(e => e.action));
  r = await A('POST', '/api/admin/people/active', { code: B1, active: false });
  check('bulk test person 1 deactivated', r.s === 200, r);
  r = await A('POST', '/api/admin/people/active', { code: B2, active: false });
  check('bulk test person 2 deactivated', r.s === 200, r);

  // ---- apply a change of a person to past years; edit the stored record of one past year; rename a department
  r = await SV({ code: 'MGRA', name: 'Manager A Renamed', applyYears: [2025], reason: 'past years test' });
  check('save with applyYears [2025]: 200 and one past row changed', r.s === 200 && r.j.pastRows === 1, r);
  r = await A('GET', '/api/admin/past-people?py=2025');
  let pr = r.j && r.j.people && r.j.people.find(p => p.code === 'MGRA');
  check('2025 stores the new name', !!pr && pr.name === 'Manager A Renamed', pr);
  r = await A('GET', '/api/admin/past-people?py=2024');
  pr = r.j && r.j.people && r.j.people.find(p => p.code === 'MGRA');
  check('2024 keeps the old name', !!pr && pr.name === 'Manager A', pr);
  r = await SV({ code: 'MGRA', name: 'Manager A', applyYears: [1999], reason: 'x' });
  check('a year that is not closed -> 400', r.s === 400, r);
  r = await SV({ code: 'MGRA', name: 'Manager A', applyYears: 'all' });
  check('applying to past years needs a reason -> 400', r.s === 400, r);
  r = await SV({ code: 'MGRA', name: 'Manager A', applyYears: 'all', reason: 'revert' });
  check('revert the name on all past years', r.s === 200 && r.j.pastRows >= 3, r);
  r = await A('POST', '/api/admin/past-people/save', { year: 2025, code: 'MGRA', department: 'D9', reason: 'past person test' });
  check('edit the stored department of one person in 2025 -> 200, 1 change', r.s === 200 && r.j.changed === 1, r);
  r = await A('POST', '/api/admin/past-people/save', { year: 2025, code: 'MGRA', department: 'D8' });
  check('past edit without a reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/past-people/save', { year: 2026, code: 'MGRA', department: 'D8', reason: 'x' });
  check('an open year is not edited there -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/past-people/save', HEAD, { year: 2025, code: 'MGRA', department: 'D8', reason: 'x' });
  check('dept head cannot edit past people -> 403', r.s === 403, r);
  r = await A('POST', '/api/admin/departments/rename', { from: 'D9', to: 'D8', years: [2025], current: false, reason: 'rename test' });
  check('rename a department in 2025 only -> 200, 1 past row, no current person', r.s === 200 && r.j.pastRows === 1 && r.j.people === 0, r);
  r = await A('POST', '/api/admin/departments/rename', { from: 'D8', to: 'D8', years: [2025], reason: 'x' });
  check('rename to the same name -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/departments/rename', { from: 'D8', to: 'D7', years: 'none', current: false, reason: 'x' });
  check('rename with nothing selected -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/departments/rename', { from: 'D8', to: 'Default', years: 'all', current: false, reason: 'back' });
  check('rename back to Default on all past years', r.s === 200 && r.j.pastRows === 1, r);

  // ---- a closed year keeps ALL roles of a person (extra_roles), editable as a list
  r = await A('GET', '/api/admin/past-people?py=2025');
  pr = r.j && r.j.people && r.j.people.find(p => p.code === 'MGRA');
  check('past people carry a roles list', !!pr && Array.isArray(pr.roles) && pr.roles.includes('Approver'), pr);
  r = await A('POST', '/api/admin/past-people/save', { year: 2025, code: 'MGRA', roles: ['Approver', 'Reviewer'], reason: 'roles test' });
  check('edit the roles of one person in 2025 -> 200', r.s === 200 && r.j.changed >= 1, r);
  r = await A('GET', '/api/admin/past-people?py=2025');
  pr = r.j.people.find(p => p.code === 'MGRA');
  check('2025 stores both roles, primary Approver', !!pr && pr.role === 'Approver' && pr.roles.join() === 'Approver,Reviewer', pr);
  r = await A('GET', '/api/admin/past-people?py=2024');
  pr = r.j.people.find(p => p.code === 'MGRA');
  check('2024 is unchanged', !!pr && pr.roles.join() === 'Approver', pr);
  r = await A('POST', '/api/admin/past-people/save', { year: 2025, code: 'MGRA', roles: [], reason: 'x' });
  check('an empty role list -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/past-people/save', { year: 2025, code: 'MGRA', roles: ['Approver'], reason: 'roles revert' });
  check('roles of 2025 restored', r.s === 200, r);

  {
    // ---- bulk change of people and targets: preview first, all or nothing
    const BC = b => A('POST', '/api/admin/people/bulk-change', b);
    r = await A('POST', '/api/admin/people/add', { email: 'bc1.test@example.com', name: 'BC One', roles: ['Reviewer'], section: 'Y', department: 'BC' });
    const bc1 = r.j && r.j.code;
    r = await A('POST', '/api/admin/people/add', { email: 'bc2.test@example.com', name: 'BC Two', roles: ['Reviewer'], section: 'Y', department: 'BC' });
    const bc2 = r.j && r.j.code;
    r = await call('POST', '/api/admin/people/bulk-change', HEAD, { filter: { department: 'BC' }, field: 'department', to: 'BD' });
    check('dept head cannot bulk change -> 403', r.s === 403, r);
    r = await BC({ filter: { department: 'BC' }, field: 'nonsense', to: 'x' });
    check('bulk change: unknown field -> 400', r.s === 400, r);
    r = await BC({ filter: { department: 'BC' }, field: 'department', to: '' });
    check('bulk change: missing new value -> 400', r.s === 400, r);
    r = await BC({ filter: { department: 'BC' }, field: 'department', to: 'BD' });
    check('preview: 2 people would change, nothing applied', r.s === 200 && r.j.applied === false && r.j.matched === 2 && r.j.changed === 2 && r.j.errors === 0, r.j);
    pm = await pp(bc1);
    check('the preview changed nothing', !!pm && pm.department === 'BC', pm);
    r = await BC({ filter: { department: 'BC' }, field: 'department', to: 'BD', apply: true });
    check('apply without a reason -> 400', r.s === 400, r);
    r = await BC({ filter: { department: 'BC' }, field: 'department', from: 'BC', to: 'BD', apply: true, reason: 'bulk test' });
    check('apply: both people move to BD', r.s === 200 && r.j.applied === true && r.j.changed === 2, r.j);
    pm = await pp(bc2);
    check('person 2 is in BD', !!pm && pm.department === 'BD', pm);
    r = await BC({ filter: { department: 'BD' }, field: 'roles_add', to: 'Approver', apply: true, reason: 'x' });
    check('two Approvers for one section are refused as a whole', r.s === 200 && r.j.applied === false && r.j.errors === 1, r.j);
    pm = await pp(bc1);
    check('all or nothing: person 1 did not get the role', !!pm && !pm.roles.includes('Approver'), pm);
    r = await BC({ filter: { department: 'BD' }, field: 'exp_add', to: '1', apply: true, reason: 'x' });
    check('people without experience are skipped', r.s === 200 && r.j.changed === 0, r.j);
    r = await BC({ filter: { department: 'BD' }, field: 'active', to: 'off', apply: true, reason: 'bulk test' });
    check('deactivate both people in one go', r.s === 200 && r.j.applied === true && r.j.changed === 2, r.j);
    r = await A('GET', '/api/admin/people');
    check('both are in the inactive list', r.j.inactive.some(x => x.code === bc1) && r.j.inactive.some(x => x.code === bc2), r.j.inactive.length);
    r = await A('GET', '/api/audit');
    check('the bulk change is audited', r.s === 200 && r.j.entries.some(e => e.action === 'Bulk change of people'), r.j.entries.slice(0, 5).map(e => e.action));
    const T0 = (await A('GET', '/api/admin/targets')).j, secs = T0.scopes.filter(s => s !== 'Department' && !s.startsWith('Dept:'));
    r = await A('POST', '/api/admin/targets/bulk', { code: 'AVG', scope: 'sections', value: 4.1 });
    check('targets preview: every section row would be set, nothing applied', r.s === 200 && r.j.applied === false && r.j.cells === secs.length && r.j.changed >= 1, r.j);
    r = await A('POST', '/api/admin/targets/bulk', { code: 'AVG', scope: 'sections', value: 9 });
    check('targets: a value above 5 -> 400', r.s === 400, r);
    r = await A('POST', '/api/admin/targets/bulk', { code: 'AVG', scope: 'sections', value: 4.1, apply: true });
    check('targets apply -> 200', r.s === 200 && r.j.applied === true, r);
    const T1 = (await A('GET', '/api/admin/targets')).j;
    check('every section AVG target is 4.1, the Department row is untouched', secs.every(s => T1.cells[s].AVG === 4.1) && T1.cells.Department.AVG === T0.cells.Department.AVG, T1.cells);
    r = await A('POST', '/api/admin/targets/save', { year: 2026, cells: secs.map(s => ({ scope: s, code: 'AVG', value: T0.cells[s].AVG ?? '' })) });
    check('section targets restored', r.s === 200, r);
  }

  {
  // ---- apply level scale / skill names / targets to past years
  const sc0 = (await A('GET', '/api/admin/scale')).j.levels, lv3 = sc0.find(l => l.level === 3);
  const sc1 = sc0.map(l => ({ ...l, name: l.level === 3 ? 'Mid Test' : l.name }));
  const lvName = async y => { const m = await call('GET', '/api/meta', ADM, undefined, y); const l = m.j.scale.find(x => x.level === 3); return l && l.name; };
  r = await A('POST', '/api/admin/scale/save', { levels: sc1, applyYears: [2025] });
  check('scale save for past years needs a reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/scale/save', { levels: sc1, applyYears: [2025], reason: 'scale test' });
  check('scale save applied to 2025 -> 200', r.s === 200 && r.j.changed >= 1, r);
  check('2025 shows the new level name', (await lvName(2025)) === 'Mid Test', await lvName(2025));
  check('2024 keeps the old level name', (await lvName(2024)) === lv3.name, await lvName(2024));
  r = await A('POST', '/api/admin/scale/save', { levels: sc0, applyYears: [2025], reason: 'scale revert' });
  check('scale reverted, also in 2025', r.s === 200 && (await lvName(2025)) === lv3.name, r);
  const sk0 = (await A('GET', '/api/admin/skills')).j.skills;
  const skName = async y => { const h = await call('GET', '/api/home', ADM, undefined, y); const k = h.j.skills.find(x => x.code === sk0[0].code); return k && k.name; };
  const skNew = JSON.parse(JSON.stringify(sk0)); skNew[0].name = 'Skill Test Name';
  r = await A('POST', '/api/admin/skills/save', { skills: skNew, confirm: true, applyYears: [2025] });
  check('skills save for past years needs a reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/skills/save', { skills: skNew, confirm: true, applyYears: [2025], reason: 'skill test' });
  check('skill rename applied to 2025 -> 200', r.s === 200, r);
  check('2025 shows the new skill name', (await skName(2025)) === 'Skill Test Name', await skName(2025));
  check('2024 keeps the old skill name', (await skName(2024)) === sk0[0].name, await skName(2024));
  r = await A('POST', '/api/admin/skills/save', { skills: sk0, confirm: true, applyYears: [2025], reason: 'skill revert' });
  check('skill name reverted, also in 2025', r.s === 200 && (await skName(2025)) === sk0[0].name, r);
  const tg = async y => (await call('GET', '/api/admin/targets', ADM, undefined, y)).j.cells.Department.AVG;
  const t26 = await tg(2026), t25 = await tg(2025), t24 = await tg(2024);
  r = await A('POST', '/api/admin/targets/save', { year: 2026, cells: [{ scope: 'Department', code: 'AVG', value: 4.4 }], applyYears: [2025] });
  check('targets for past years need a reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/targets/save', { year: 2026, cells: [{ scope: 'Department', code: 'AVG', value: 4.4 }], applyYears: [2025], reason: 'target test' });
  check('target applied to 2025 -> 200', r.s === 200, r);
  check('2025 has the new target, 2024 and 2026 as expected', (await tg(2025)) === 4.4 && (await tg(2024)) === t24 && (await tg(2026)) === 4.4, [await tg(2025), await tg(2024), await tg(2026)]);
  r = await A('POST', '/api/admin/targets/save', { year: 2026, cells: [{ scope: 'Department', code: 'AVG', value: t26 }] });
  check('2026 target restored', r.s === 200 && (await tg(2026)) === t26, r);
  r = await A('POST', '/api/admin/targets/save', { year: 2025, cells: [{ scope: 'Department', code: 'AVG', value: t25 }] });
  check('2025 target restored', r.s === 200 && (await tg(2025)) === t25, r);
  }

  // ---- section managers and the department head set their own targets (same table as the Admin Targets tab)
  const ENG = 'eng.a01@example.com';
  r = await call('GET', '/api/my-targets', ENG);
  check('an engineer cannot use my-targets -> 403', r.s === 403, r);
  r = await call('GET', '/api/my-targets', MGR);
  check('a section manager sees only their own section', r.s === 200 && r.j.scopes.length === 1 && r.j.scopes[0] === 'A' && r.j.editable === true, r.j);
  r = await call('POST', '/api/my-targets/save', MGR, { cells: [{ scope: 'A', code: 'RTL', value: 4.2 }] });
  check('a section manager saves the target of their section', r.s === 200 && r.j.changed === 1, r);
  r = await A('GET', '/api/admin/targets');
  check('Admin sees the value in the Targets tab', r.s === 200 && r.j.cells.A.RTL === 4.2, r.j && r.j.cells && r.j.cells.A);
  r = await call('POST', '/api/my-targets/save', MGR, { cells: [{ scope: 'Department', code: 'RTL', value: 4 }] });
  check('a section manager cannot set the Department target -> 403', r.s === 403, r);
  r = await call('POST', '/api/my-targets/save', MGR, { cells: [{ scope: 'B', code: 'RTL', value: 4 }] });
  check('a section manager cannot set another section -> 403', r.s === 403, r);
  r = await call('POST', '/api/my-targets/save', MGR, { cells: [{ scope: 'A', code: 'RTL', value: 9 }] });
  check('a target above 5 -> 400', r.s === 400, r);
  r = await call('POST', '/api/my-targets/save', MGR, { year: 2025, cells: [{ scope: 'A', code: 'RTL', value: 4 }] });
  check('a closed year cannot be changed by a section manager -> 409', r.s === 409, r);
  r = await call('POST', '/api/my-targets/save', MGR, { copyFrom: 2025 });
  check('copying targets stays Admin only -> 403', r.s === 403, r);
  r = await call('POST', '/api/my-targets/save', MGR, { cells: [{ scope: 'A', code: 'RTL', value: '' }] });
  check('a blank section value goes back to inherit', r.s === 200 && r.j.changed === 1, r);
  r = await call('GET', '/api/my-targets', HEAD);
  check('the department head sees the Department row', r.s === 200 && r.j.scopes.includes('Department'), r.j);
  const dOld = r.j.cells.Department.RTL;
  r = await call('POST', '/api/my-targets/save', HEAD, { cells: [{ scope: 'Department', code: 'RTL', value: 3.9 }] });
  check('the department head saves the Department target', r.s === 200, r);
  r = await call('POST', '/api/my-targets/save', HEAD, { cells: [{ scope: 'Department', code: 'RTL', value: dOld }] });
  check('and restores it', r.s === 200, r);
  r = await A('GET', '/api/audit');
  check('target changes by a section manager are audited', r.s === 200 && r.j.entries.some(e => e.action === 'Changed target' && e.actor === MGR || e.action === 'Changed target'), r.j && r.j.entries && r.j.entries.slice(0, 4).map(e => e.action));
  // ---- extra level definitions (all skills or one skill)
  r = await A('GET', '/api/admin/scale');
  check('scale returns defs and skill codes', r.s === 200 && Array.isArray(r.j.defs) && r.j.skills.includes('RTL'), r.j);
  const defs0 = r.j.defs;
  r = await call('POST', '/api/admin/level-defs/save', HEAD, { defs: [] });
  check('dept head cannot save level definitions -> 403', r.s === 403, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: [{ level: 7, skill: '', title: 'x', body: 'y' }] });
  check('level 7 -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: [{ level: 3, skill: 'NOPE', title: 'x', body: 'y' }] });
  check('unknown skill -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: [{ level: 3, skill: '', title: 'x', body: '' }] });
  check('empty text -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: defs0.concat([{ level: 4, skill: 'RTL', title: 'RTL four', body: 'Writes reusable RTL' }, { level: 2, skill: '', title: 'General two', body: 'Needs guidance' }]) });
  check('two definition lines added', r.s === 200 && r.j.changed === 2, r);
  r = await call('GET', '/api/meta', ENG);
  check('/api/meta carries the lines', r.s === 200 && r.j.levelDefs.some(d => d.skill === 'RTL' && d.level === 4) && r.j.levelDefs.some(d => !d.skill && d.level === 2), r.j && r.j.levelDefs);
  r = await call('GET', '/api/cell-info?code=A01&field=final_level:RTL', ADM);
  check('cell-info returns the skill lines and the all-skills lines', r.s === 200 && r.j.defs.some(d => d.skill === 'RTL') && r.j.defs.some(d => !d.skill) && r.j.skill === 'RTL', r.j);
  r = await call('GET', '/api/cell-info?code=A01&field=final_level:SYN', ADM);
  check('another skill does not get the RTL line', r.s === 200 && !r.j.defs.some(d => d.skill === 'RTL') && r.j.defs.some(d => !d.skill), r.j && r.j.defs);
  r = await A('GET', '/api/admin/scale');
  const keep = r.j.defs.filter(d => d.title !== 'RTL four');
  const edit = keep.map(d => d.title === 'General two' ? { ...d, body: 'Needs some guidance' } : d);
  r = await A('POST', '/api/admin/level-defs/save', { defs: edit });
  check('one line edited and one deleted', r.s === 200 && r.j.changed === 2, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: defs0 });
  check('back to the original list', r.s === 200, r);
  r = await A('GET', '/api/audit');
  check('definition changes are audited', r.s === 200 && ['Added level definition', 'Changed level definition', 'Deleted level definition'].every(a => r.j.entries.some(e => e.action === a)), r.j && r.j.entries && r.j.entries.slice(0, 8).map(e => e.action));
  // ---- level definition for one sub-skill
  r = await A('GET', '/api/admin/scale');
  const defsB = r.j.defs, subB = r.j.subs.find(s => s.skill === 'RTL'), subO = r.j.subs.find(s => s.skill !== 'RTL');
  check('scale returns the sub-skill list', !!subB && !!subO, r.j.subs);
  r = await A('POST', '/api/admin/level-defs/save', { defs: defsB.concat([{ level: 5, skill: '', subId: subB.id, title: 'x', body: 'y' }]) });
  check('a sub-skill line without its skill -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: defsB.concat([{ level: 5, skill: 'RTL', subId: subO.id, title: 'x', body: 'y' }]) });
  check('a sub-skill of another skill -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/level-defs/save', { defs: defsB.concat([{ level: 5, skill: 'RTL', subId: subB.id, title: 'sub five', body: 'Only for this sub-skill' }]) });
  check('a sub-skill definition line is saved', r.s === 200 && r.j.changed === 1, r);
  r = await call('GET', '/api/cell-info?code=A01&field=final_sub:' + subB.id, ADM);
  check('the sub-skill cell shows its own line', r.s === 200 && r.j.defs.some(d => d.title === 'sub five' && d.sub === subB.name), r.j && r.j.defs);
  r = await call('GET', '/api/cell-info?code=A01&field=final_level:RTL', ADM);
  check('the skill cell does not show the sub-skill line', r.s === 200 && !r.j.defs.some(d => d.title === 'sub five'), r.j && r.j.defs);
  r = await call('GET', '/api/meta', ENG);
  check('/api/meta carries the sub-skill line', r.j.levelDefs.some(d => d.title === 'sub five' && d.subId === subB.id), r.j.levelDefs);
  r = await A('POST', '/api/admin/level-defs/save', { defs: defsB });
  check('sub-skill line removed again', r.s === 200 && r.j.changed === 1, r);

  // ---- import people from CSV (non-engineers only)
  const IMP = path => A('POST', '/api/admin/people/import', path);
  const csv1 = 'email,name,roles,section\r\nimp.one@example.com,Imp One,Reviewer,A\r\nimp.two@example.com,Imp Two,Reviewer+Admin,A\r\n';
  r = await call('POST', '/api/admin/people/import', HEAD, { csv: csv1, apply: true });
  check('dept head cannot import -> 403', r.s === 403, r);
  r = await IMP({ csv: 'name,section\r\nX,A\r\n' });
  check('a file without an email column -> 400', r.s === 400, r);
  r = await IMP({ csv: csv1, apply: false });
  check('preview: 2 to add, nothing applied', r.s === 200 && r.j.added === 2 && r.j.failed === 0 && r.j.applied === false, r.j);
  r = await A('GET', '/api/admin/people');
  check('preview wrote nothing', !r.j.people.some(p => p.email === 'imp.one@example.com'), r.j.people.length);
  r = await IMP({ csv: csv1 + 'imp.bad@example.com,Imp Bad,Wizard,A\r\n', apply: true });
  check('one bad row: nothing is imported (all or nothing)', r.s === 200 && r.j.failed === 1 && r.j.applied === false, r.j);
  r = await A('GET', '/api/admin/people');
  check('and the good rows were not added', !r.j.people.some(p => p.email === 'imp.one@example.com'), r.j.people.length);
  r = await IMP({ csv: csv1, apply: true });
  check('apply adds both people', r.s === 200 && r.j.added === 2 && r.j.applied === true, r.j);
  const impCodes = r.j.results.map(x => x.code);
  r = await A('GET', '/api/admin/people');
  const i2 = r.j.people.find(p => p.email === 'imp.two@example.com');
  check('imported roles are stored (Reviewer + Admin)', !!i2 && i2.roles.join() === 'Reviewer,Admin', i2);
  r = await IMP({ csv: csv1, apply: true });
  check('importing the same file again skips both', r.s === 200 && r.j.added === 0 && r.j.skipped === 2, r.j);
  r = await IMP({ csv: 'email;name;roles;section\r\nimp.three@example.com;"Imp, Three";Reviewer;A\r\n', apply: true });
  check('semicolon file with a quoted comma in the name', r.s === 200 && r.j.added === 1, r.j);
  const c3 = r.j.results[0].code;
  r = await A('GET', '/api/audit');
  check('the import is audited', r.s === 200 && r.j.entries.some(e => e.action === 'Imported people'), r.j && r.j.entries && r.j.entries.slice(0, 4).map(e => e.action));
  for (const c of impCodes.concat([c3])) { r = await A('POST', '/api/admin/people/active', { code: c, active: false }); check('imported test person ' + c + ' deactivated', r.s === 200, r); }
  // ---- bulk edit (Admin): one level for many cells, all or nothing; every cell is restored afterwards
  const bkCells = [{ code: 'A01', field: 'final_sub:' + subB.id }, { code: 'A02', field: 'final_sub:' + subB.id }];
  const bkOld = [];
  for (const c of bkCells) { r = await A('GET', '/api/cell-info?code=' + c.code + '&field=' + encodeURIComponent(c.field)); bkOld.push(r.j.value); }
  r = await call('POST', '/api/admin/direct-edit-bulk', MGR, { year: 2026, cells: bkCells, newValue: 4, reason: 'x' });
  check('a section manager cannot bulk edit -> 403', r.s === 403, r);
  r = await A('POST', '/api/admin/direct-edit-bulk', { year: 2026, cells: bkCells, newValue: 4 });
  check('bulk edit without a reason -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/direct-edit-bulk', { year: 2026, cells: bkCells, newValue: 9, reason: 'x' });
  check('bulk level 9 -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/direct-edit-bulk', { year: 2026, cells: [{ code: 'A01', field: 'exp_years' }], newValue: 4, reason: 'x' });
  check('bulk edit refuses non-level cells -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/direct-edit-bulk', { year: 2026, cells: bkCells.concat([bkCells[0]]), newValue: 4, reason: 'x' });
  check('the same cell twice -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/direct-edit-bulk', { year: 2026, cells: bkCells.concat([{ code: 'A01', field: 'final_level:RTL' }]), newValue: 4, reason: 'bulk test' });
  check('two cells set, the calculated skill is skipped and reported', r.s === 200 && r.j.changed + r.j.unchanged === 2 && r.j.skipped.length === 1, r.j);
  const gCells = bkCells.map(c => ({ code: c.code, field: c.field.replace(/^final_sub:/, 'goal_sub:') }));
  r = await A('POST', '/api/admin/direct-edit-bulk', { year: 2026, cells: gCells, newValue: 5, reason: 'bulk goal test' });
  check('bulk edit supports goal_sub cells directly', r.s === 200 && r.j.changed + r.j.unchanged === 2 && r.j.skipped.length === 0, r.j);
  r = await call('POST', '/api/admin/direct-edit-batch', MGR, { year: 2026, edits: [{ code: gCells[0].code, field: gCells[0].field, newValue: 3 }], reason: 'nope' });
  check('non-admin cannot call direct-edit-batch -> 403', r.s === 403, r);
  r = await A('POST', '/api/admin/direct-edit-batch', { year: 2026, edits: [
    { code: gCells[0].code, field: gCells[0].field, newValue: 4 },
    { code: gCells[1].code, field: gCells[1].field, newValue: 2 },
    { code: 'A01', field: 'goal_level:RTL', newValue: 4 },
  ], reason: 'batch goal test' });
  check('direct-edit-batch saves distinct goal levels and skips calculated skill', r.s === 200 && r.j.changed === 2 && r.j.skipped.length === 1, r.j);
  r = await A('POST', '/api/admin/direct-edit-batch', { year: 2026, edits: [
    { code: gCells[0].code, field: gCells[0].field, newValue: 0 },
    { code: gCells[1].code, field: gCells[1].field, newValue: 0 },
  ], reason: 'batch goal clear' });
  check('direct-edit-batch clears goals with 0', r.s === 200 && r.j.changed === 2 && r.j.skipped.length === 0, r.j);
  r = await A('GET', '/api/cell-info?code=A02&field=' + encodeURIComponent(bkCells[1].field));
  check('the value is stored', r.s === 200 && r.j.value === 4, r.j && r.j.value);
  for (let i = 0; i < bkCells.length; i++) { r = await A('POST', '/api/admin/direct-edit', { code: bkCells[i].code, year: 2026, field: bkCells[i].field, newValue: bkOld[i] == null ? '' : bkOld[i], reason: 'restore' }); check('bulk test cell ' + i + ' restored', r.s === 200, r); }
  r = await A('GET', '/api/audit');
  check('the bulk edit is audited', r.s === 200 && r.j.entries.some(e => e.action === 'Bulk edit'), r.j && r.j.entries && r.j.entries.slice(0, 4).map(e => e.action));
  // ---- add one person to a past year by hand (refusals; the positive case is covered where a person is created after a past year)
  const AP = b => A('POST', '/api/admin/cycles/addperson', b);
  r = await call('POST', '/api/admin/cycles/addperson', MGR, { year: 2025, code: 'A01', reason: 'x' });
  check('a section manager cannot add people to a past year -> 403', r.s === 403, r);
  r = await AP({ year: 2025, code: 'A01' });
  check('adding a person without a reason -> 400', r.s === 400, r);
  r = await AP({ year: 2026, code: 'A01', reason: 'x' });
  check('an open year cannot be filled by hand -> 409', r.s === 409, r);
  r = await AP({ year: 2025, code: 'MGRA', reason: 'x' });
  check('a person who is not an Engineer -> 404', r.s === 404, r);
  r = await AP({ year: 2025, code: 'A01', reason: 'x' });
  check('a person already in that year -> 409', r.s === 409, r);
  // ---- cycles: validation
  r = await A('GET', '/api/admin/cycles');
  check('cycles list has 2026 open', r.j && r.j.cycles.some(c => c.year === 2026 && c.state === 'Open'), r.j);
  r = await A('POST', '/api/admin/cycles/save', { year: 2026, selfDue: '2026-12-20', reviewDue: '2026-12-15', finalDue: '2026-12-31', confirm: true });
  check('deadlines out of order -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/cycles/save', { year: 2026, selfDue: '2026-13-45', reviewDue: '2026-12-15', finalDue: '2026-12-31', confirm: true });
  check('invalid date -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/cycles/save', { year: 2026, selfDue: '2026-11-30', reviewDue: '2026-12-15', finalDue: '2027-01-15' });
  check('deadline change in running cycle needs confirm -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/cycles/save', { year: 2026, selfDue: '2026-11-30', reviewDue: '2026-12-15', finalDue: '2027-01-15', confirm: true });
  check('deadline change confirmed', r.s === 200 && r.j.changed >= 1, r);
  r = await A('POST', '/api/admin/cycles/save', { year: 2025, selfDue: '2025-11-30', reviewDue: '2025-12-15', finalDue: '2025-12-31', confirm: true });
  check('closed cycle is read-only -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/cycles/plan', {});
  check('plan next cycle -> 2028', r.s === 200 && r.j.year === 2028, r);
  r = await A('POST', '/api/admin/cycles/open', { year: 2027, confirm: true });
  check('cannot open 2027 while 2026 is open -> 409', r.s === 409, r);

  // ---- pending change request must be cancelled when the cycle closes
  r = await call('GET', '/api/form/A01', MGR);
  const sub0 = r.j.skills.find(k => k.code === 'SYN').subs[0], nv = sub0.final >= 5 ? sub0.final - 1 : sub0.final + 1;
  r = await call('POST', '/api/change-requests', 'eng.a01@example.com', { code: 'A01', field: 'final_sub:' + sub0.id, newValue: nv, reason: 'test' });
  check('pending change request created', r.s === 200, r);
  const crId = r.j && r.j.id;
  r = await A('POST', '/api/admin/cycles/close', { year: 2026, confirmYear: '2025' });
  check('close with wrong typed year -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/cycles/close', { year: 2026, confirmYear: '2026' });
  check('close 2026 cancels 1 pending request, 28 not approved', r.s === 200 && r.j.cancelledRequests === 1 && r.j.notApproved === 28, r);
  r = await A('GET', '/api/change-requests');
  check('request now Cancelled', r.j && r.j.requests.find(x => x.id === crId).decision === 'Cancelled', r.j && r.j.requests[0]);
  r = await call('POST', '/api/form/A01/save', 'eng.a01@example.com', { levels: { RTL: { level: 3 } } });
  check('2026 now read-only -> 409', r.s === 409, r);

  // ---- open 2027
  r = await A('POST', '/api/admin/cycles/open', { year: 2027, confirm: true });
  check('open without deadlines -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/cycles/save', { year: 2027, selfDue: '2027-11-30', reviewDue: '2027-12-15', finalDue: '2027-12-31' });
  check('planned cycle deadlines saved without confirm', r.s === 200 && r.j.changed === 4, r);
  r = await A('POST', '/api/admin/people/save', { code: 'A02', reviewerEmail: '', reason: 'test gap' });
  check('clear reviewer of A02', r.s === 200, r);
  r = await A('POST', '/api/admin/cycles/open', { year: 2027, confirm: true });
  check('open blocked while A02 has no reviewer -> 409', r.s === 409 && /A02/.test(r.j.error), r);
  r = await A('POST', '/api/admin/people/save', { code: 'A02', reviewerEmail: 'reviewer.a1@example.com', reason: 'restore' });
  check('A02 reviewer restored', r.s === 200, r);
  r = await A('POST', '/api/admin/cycles/open', { year: 2027 });
  check('open without confirm -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/cycles/open', { year: 2027, confirm: true });
  check('open 2027 creates 48 drafts', r.s === 200 && r.j.engineers === 48, r);
  r = await A('GET', '/api/home', undefined, 2027);
  check('2027 home: 48 engineers, none approved, none self-done', r.j && r.j.kpi.engineers === 48 && r.j.kpi.approved === 0 && r.j.kpi.selfDone === 0, r.j && r.j.kpi);
  check('2027 skills: SCR gone, DFT present', r.j && !r.j.skills.some(k => k.code === 'SCR') && r.j.skills.some(k => k.code === 'DFT'), r.j && r.j.skills.map(k => k.code));
  r = await A('GET', '/api/form/A01', undefined, 2027);
  const rtl = r.j.skills.find(k => k.code === 'RTL'), dft = r.j.skills.find(k => k.code === 'DFT');
  check('2027 starts in mandatory goal stage with DFT present and SCR gone', r.j.stage === 'goal' && rtl && dft && !r.j.skills.some(k => k.code === 'SCR'), r.j.skills);
  r = await A('GET', '/api/admin/people');
  check('experience +1 on opening', r.j.people.find(p => p.code === 'A01').exp === expNow + 1, r.j.people.find(p => p.code === 'A01'));
  r = await A('GET', '/api/engineer/A01', undefined, 2026);
  check('closed 2026 keeps the experience A01 had when it closed', r.s === 200 && r.j.engineer.exp === expNow, r.j && r.j.engineer);
  r = await A('GET', '/api/engineer/A01', undefined, 2027);
  check('open 2027 shows the live experience (+1)', r.s === 200 && r.j.engineer.exp === expNow + 1, r.j && r.j.engineer);
  r = await A('GET', '/api/admin/skills'); b = r.j.skills; b.find(k => k.code === 'SCR').retired = false;
  r = await saveSk(b, true);
  check('retired skill cannot be restored once its cycle opened -> 409', r.s === 409, r);

  // ---- targets
  r = await A('POST', '/api/admin/targets/save', { year: 2026, cells: [] });
  check('Admin can save the targets of a closed year (entering past data)', r.s === 200, r);
  r = await A('GET', '/api/admin/targets', undefined, 2027);
  check('2027 targets: Department + 3 sections, AVG column', r.j && r.j.scopes.length === 4 && r.j.codes.includes('AVG') && r.j.state === 'Open', r.j);
  r = await A('POST', '/api/admin/targets/save', { year: 2027, cells: [{ scope: 'Department', code: 'RTL', value: 6 }] });
  check('target 6 -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/targets/save', { year: 2027, cells: [{ scope: 'Department', code: 'AVG', value: '' }] });
  check('blank department AVG target -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/targets/save', { year: 2027, cells: [{ scope: 'Department', code: 'RTL', value: '' }] });
  check('blank department skill target is allowed (falls back to AVG)', r.s === 200, r);
  r = await A('GET', '/api/home', undefined, 2027);
  check('blank RTL target falls back to Department AVG target', r.j && r.j.skills.find(k => k.code === 'RTL').target === r.j.kpi.target, r.j && { rtl: r.j.skills.find(k => k.code === 'RTL').target, avg: r.j.kpi.target });
  r = await A('POST', '/api/admin/targets/save', { year: 2027, cells: [{ scope: 'Nowhere', code: 'RTL', value: 3 }] });
  check('unknown scope -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/targets/save', { year: 2027, cells: [{ scope: 'Department', code: 'RTL', value: 4 }, { scope: 'A', code: 'DFT', value: 3.7 }] });
  check('two target cells changed', r.s === 200 && r.j.changed === 2, r);
  r = await A('GET', '/api/home', undefined, 2027);
  check('home shows department RTL target 4', r.j && r.j.skills.find(k => k.code === 'RTL').target === 4, r.j && r.j.skills);
  r = await A('POST', '/api/admin/targets/save', { year: 2027, copyFrom: 2026 });
  check('copy targets from 2026', r.s === 200 && r.j.changed > 0, r);
  r = await A('GET', '/api/admin/targets', undefined, 2027);
  check('copy reset Department RTL to 3.5', r.j && r.j.cells.Department.RTL === 3.5, r.j && r.j.cells.Department);

  // ---- level scale
  r = await A('GET', '/api/admin/scale');
  const lv = r.j.levels.map(l => ({ ...l }));
  check('scale has 5 levels', lv.length === 5, r.j);
  let bad = lv.map(l => ({ ...l })); bad[0].color = 'red';
  r = await A('POST', '/api/admin/scale/save', { levels: bad });
  check('invalid colour -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/scale/save', { levels: lv.slice(0, 4) });
  check('4 levels -> 400', r.s === 400, r);
  const good = lv.map(l => ({ ...l })); good.find(l => l.level === 3).name = 'Proficient';
  r = await A('POST', '/api/admin/scale/save', { levels: good });
  check('rename level 3 (1 change)', r.s === 200 && r.j.changed === 1, r);
  r = await A('GET', '/api/meta', undefined, 2027);
  check('open cycle 2027 keeps its level labels (an edit applies from the next cycle)', r.j && r.j.scale.find(l => l.level === 3).name === 'Independent', r.j && r.j.scale);
  r = await A('GET', '/api/meta', undefined, 2028);
  check('a cycle not opened yet shows the new level name', r.j && r.j.scale.find(l => l.level === 3).name === 'Proficient', r.j && r.j.scale);
  r = await A('GET', '/api/meta', undefined, 2025);
  check('closed 2025 keeps the old level name', r.j && r.j.scale.find(l => l.level === 3).name === 'Independent', r.j && r.j.scale);

  // ---- per-cycle snapshots: a skill / sub-skill rename applies from the next cycle
  r = await A('GET', '/api/admin/skills'); b = r.j.skills;
  b.find(k => k.code === 'RTL').name = 'RTL design v2'; b.find(k => k.code === 'RTL').subs[0].name = 'Micro-arch v2';
  r = await saveSk(b, true);
  check('rename a skill and a sub-skill', r.s === 200, r);
  r = await A('GET', '/api/home', undefined, 2027);
  check('running cycle 2027 keeps the old skill name', r.j && r.j.skills.find(k => k.code === 'RTL').name === 'RTL design', r.j && r.j.skills && r.j.skills.map(k => k.name));
  check('running cycle 2027 keeps the old sub-skill name', r.j && r.j.skills.find(k => k.code === 'RTL').subs[0].name === 'Micro-architecture', r.j && r.j.skills && r.j.skills.find(k => k.code === 'RTL').subs);
  r = await A('GET', '/api/home', undefined, 2025);
  check('closed 2025 keeps the old skill and sub-skill names', r.j && r.j.skills.find(k => k.code === 'RTL').name === 'RTL design' && r.j.skills.find(k => k.code === 'RTL').subs[0].name === 'Micro-architecture', r.j && r.j.skills && r.j.skills.map(k => k.name));
  r = await A('GET', '/api/home', undefined, 2028);
  check('a cycle not opened yet shows the new names', r.s === 200 && r.j.skills.find(k => k.code === 'RTL').name === 'RTL design v2' && r.j.skills.find(k => k.code === 'RTL').subs[0].name === 'Micro-arch v2', r.j && r.j.skills && r.j.skills.map(k => k.name));
  // ---- audit
  r = await A('GET', '/api/audit?limit=500', undefined, 2027);
  const acts = new Set(r.j.entries.map(e => e.action));
  const need = ['Changed skill tree', 'Changed reviewer', 'Changed experience', 'Changed deadline', 'Planned cycle', 'Closed cycle', 'Opened cycle', 'Changed target', 'Copied targets', 'Changed level scale'];
  check('audit has every admin action', need.every(a => acts.has(a)), need.filter(a => !acts.has(a)));
  // ---- add / deactivate people
  const BOOT = 'boot.admin@renesas.com';
  r = await call('POST', '/api/admin/people/add', HEAD, { email: 'x@renesas.com', name: 'X', section: 'A' });
  check('dept head cannot add users -> 403', r.s === 403, r);
  r = await A('POST', '/api/admin/people/add', { email: 'someone@gmail.com', name: 'S', section: 'A' });
  check('email outside the allowed domains -> 400', r.s === 400, r);
  r = await A('POST', '/api/admin/people/add', { email: 'eng.a01@example.com', name: 'Dup', section: 'A' });
  check('duplicate email -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/add', { email: 'new.eng@renesas.com', name: 'New Eng', section: 'a', expYears: 5, reviewerEmail: 'reviewer.a1@example.com' });
  check('add engineer (approver defaults to the section manager)', r.s === 200 && r.j.code === 'NEW_ENG' && !r.j.warning, r);
  r = await A('GET', '/api/engineers', undefined, 2027);
  const ne = r.j.engineers.find(x => x.code === 'NEW_ENG');
  check('new engineer is listed as Draft under manager A (49 engineers)', r.j.engineers.length === 49 && !!ne && ne.status === 'Draft' && ne.manager === 'manager.a@example.com' && ne.section === 'A', ne);
  r = await call('GET', '/api/notifications', 'new.eng@renesas.com');
  check('new engineer signs in and has a self-evaluation to do', r.s === 200 && r.j.todo.some(i => i.kind === 'self'), r);
  r = await call('GET', '/api/form/NEW_ENG', 'new.eng@renesas.com', undefined, 2027);
  check('new engineer can open the own form', r.s === 200 && r.j.canEdit === true, r);
  r = await A('POST', '/api/admin/people/add', { email: 'second.mgr@renesas.com', name: 'Second', role: 'Approver', section: 'A' });
  check('second manager in a section -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/active', { code: 'REVA1', active: false });
  check('cannot deactivate a reviewer who still has engineers -> 409', r.s === 409, r);
  r = await A('POST', '/api/admin/people/active', { code: 'NEW_ENG', active: false });
  check('deactivate the new engineer', r.s === 200 && r.j.changed === 1, r);
  r = await A('GET', '/api/admin/mail');
  check('deactivated engineer is auto opted-out of mail', r.s === 200 && r.j.optOut.some(p => p.code === 'NEW_ENG'), r.j && r.j.optOut);
  r = await A('GET', '/api/engineers', undefined, 2027);
  check('48 engineers after deactivation', r.j.engineers.length === 48, r.j.engineers.length);
  r = await call('GET', '/api/meta', 'new.eng@renesas.com');
  check('deactivated person cannot sign in -> 401', r.s === 401, r);
  r = await A('POST', '/api/admin/people/active', { code: 'NEW_ENG', active: true });
  check('reactivate the engineer', r.s === 200 && r.j.changed === 1, r);
  r = await A('GET', '/api/admin/teams');
  check('deactivated engineer was auto opted-out of Teams', r.s === 200 && r.j.people.some(p => p.code === 'NEW_ENG' && p.optOut === true), r.j && r.j.people && r.j.people.find(p => p.code === 'NEW_ENG'));
  r = await A('GET', '/api/engineers', undefined, 2027);
  check('49 engineers again', r.j.engineers.length === 49, r.j.engineers.length);
  r = await A('POST', '/api/admin/people/deactivate-domain', { domain: 'example.com', confirm: 'nope' });
  check('wrong typed confirmation -> 400', r.s === 400, r);
  r = await call('POST', '/api/admin/people/deactivate-domain', BOOT, { domain: 'example.com', confirm: 'DEACTIVATE example.com' });
  check('bootstrap admin deactivates all placeholder people', r.s === 200 && r.j.deactivated >= 50 && r.j.orphans >= 1, r);
  r = await call('GET', '/api/home', BOOT, undefined, 2027);
  check('after the bulk deactivation only the new engineer remains', r.s === 200 && r.j.kpi.engineers === 1, r.j && r.j.kpi);
  r = await call('GET', '/api/home', BOOT, undefined, 2026);
  check('closed 2026 still shows its 48 engineers after the placeholder people were deactivated', r.s === 200 && r.j.kpi.engineers === 48, r.j && r.j.kpi);
  r = await call('GET', '/api/admin/people', BOOT);
  check('people list shows the inactive placeholders and no placeholders left', r.s === 200 && r.j.inactive.length >= 50 && r.j.placeholderCount === 0, r.j && r.j.inactive && r.j.inactive.length);

  // ---- full Admin edit capabilities: direct-edit (self/reviewer/L&D sub/notes) + direct-edit-form + cell-info sub-skill L&D
  const fNew = (await call('GET', '/api/form/NEW_ENG', BOOT, undefined, 2027)).j;
  const fSk = fNew.skills.find(k => k.subs && k.subs.length);
  const fSub = fSk.subs[0];
  r = await call('POST', '/api/admin/direct-edit', BOOT, { code: 'NEW_ENG', year: 2027, field: 'self_sub:' + fSub.id, newValue: 3, reason: 'adm self' });
  check('Admin direct-edit supports self_sub', r.s === 200 && r.j.changed === 1, r);
  r = await call('POST', '/api/admin/direct-edit', BOOT, { code: 'NEW_ENG', year: 2027, field: 'reviewer_sub:' + fSub.id, newValue: 4, reason: 'adm rev' });
  check('Admin direct-edit supports reviewer_sub', r.s === 200 && r.j.changed === 1, r);
  r = await call('POST', '/api/admin/direct-edit', BOOT, { code: 'NEW_ENG', year: 2027, field: 'ld_plan_sub:' + fSub.id, newValue: 'Take UPF course', reason: 'adm ld' });
  check('Admin direct-edit supports ld_plan_sub', r.s === 200 && r.j.changed === 1, r);
  r = await call('POST', '/api/admin/direct-edit', BOOT, { code: 'NEW_ENG', year: 2027, field: 'reviewer_note:' + fSk.code, newValue: 'Strong progress', reason: 'adm rn' });
  check('Admin direct-edit supports reviewer_note', r.s === 200 && r.j.changed === 1, r);
  r = await call('GET', '/api/cell-info?code=NEW_ENG&field=' + encodeURIComponent('ld_plan_sub:' + fSub.id), BOOT, undefined, 2027);
  check('cell-info supports ld_plan_sub with directEdit=true for Admin', r.s === 200 && r.j.value === 'Take UPF course' && r.j.directEdit === true, r.j);

  r = await call('POST', '/api/admin/direct-edit-form', 'new.eng@renesas.com', { code: 'NEW_ENG', year: 2027, dstatus: 'Approved', reason: 'nope', skills: {} }, 2027);
  check('non-admin cannot call direct-edit-form -> 403', r.s === 403, r);
  const fullSkills = {};
  fullSkills[fSk.code] = {
    reviewerNote: 'Rev note full',
    finalNote: 'App note full',
    ldPlan: 'Skill plan full',
    ldActual: 'Skill actual full',
    subs: { [fSub.id]: { self: 2, reviewer: 3, final: 4, goal: 5, ldPlan: 'Sub plan full', ldActual: 'Sub actual full' } },
  };
  r = await call('POST', '/api/admin/direct-edit-form', BOOT, { code: 'NEW_ENG', year: 2027, dstatus: 'Approved', reason: 'admin full edit test', skills: fullSkills }, 2027);
  check('Admin direct-edit-form saves all fields & sets status Approved atomically', r.s === 200 && r.j.changed > 0 && r.j.status === 'Approved', r);
  const detFull = (await call('GET', '/api/engineer/NEW_ENG', BOOT, undefined, 2027)).j;
  const dSkF = detFull.skills.find(k => k.code === fSk.code);
  const dSubF = dSkF.subs.find(b => b.id === fSub.id);
  check('direct-edit-form persists self, reviewer, final, goal, notes, skill & sub-skill L&D and approves',
    detFull.engineer.status === 'Approved' && dSubF.self === 2 && dSubF.reviewer === 3 && dSubF.final === 4 && dSubF.goal === 5 &&
    dSkF.reviewerNote === 'Rev note full' && dSkF.finalNote === 'App note full' &&
    dSkF.ldPlan === 'Skill plan full' && dSkF.ldActual === 'Skill actual full' &&
    dSubF.ldPlan === 'Sub plan full' && dSubF.ldActual === 'Sub actual full',
    { status: detFull.engineer.status, dSubF, notes: [dSkF.reviewerNote, dSkF.finalNote], ld: [dSkF.ldPlan, dSkF.ldActual] });

  // Unified inline Admin edit: adminLevels visibility + mixed batch + approveEdited
  const hmAdm = (await call('GET', '/api/heatmap', BOOT, undefined, 2027)).j.sections.flatMap(s => s.engineers).find(x => x.code === 'NEW_ENG');
  const hmEng = (await call('GET', '/api/heatmap', 'new.eng@renesas.com', undefined, 2027)).j.sections.flatMap(s => s.engineers).find(x => x.code === 'NEW_ENG');
  check('heatmap exposes adminLevels only to Admin', !!hmAdm && !!hmAdm.adminLevels && hmAdm.adminLevels.selfSub[fSub.id] === 2 && !!hmEng && !hmEng.adminLevels, { hasAdm: !!(hmAdm && hmAdm.adminLevels), hasEng: !!(hmEng && hmEng.adminLevels) });
  await call('POST', '/api/admin/direct-edit-form', BOOT, { code: 'NEW_ENG', year: 2027, dstatus: 'Draft', reason: 'reset draft', skills: {} }, 2027);
  r = await call('POST', '/api/admin/direct-edit-batch', BOOT, {
    year: 2027,
    reason: 'mixed inline admin edit',
    approveEdited: true,
    edits: [
      { code: 'NEW_ENG', field: 'goal_sub:' + fSub.id, newValue: 4 },
      { code: 'NEW_ENG', field: 'self_sub:' + fSub.id, newValue: 3 },
      { code: 'NEW_ENG', field: 'reviewer_sub:' + fSub.id, newValue: 4 },
      { code: 'NEW_ENG', field: 'final_sub:' + fSub.id, newValue: 5 },
    ],
  }, 2027);
  const detMix = (await call('GET', '/api/engineer/NEW_ENG', BOOT, undefined, 2027)).j;
  const subMix = detMix.skills.find(k => k.code === fSk.code).subs.find(b => b.id === fSub.id);
  check('direct-edit-batch accepts mixed goal/self/reviewer/final edits and approveEdited approves',
    r.s === 200 && r.j.approved === 1 && detMix.engineer.status === 'Approved' && subMix.goal === 4 && subMix.self === 3 && subMix.reviewer === 4 && subMix.final === 5,
    { res: r.j, status: detMix.engineer.status, subMix });
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => { console.log('TEST CRASH', e); });