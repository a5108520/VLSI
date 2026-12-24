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
  check('deadline change confirmed', r.s === 200 && r.j.changed === 1, r);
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
  check('planned cycle deadlines saved without confirm', r.s === 200 && r.j.changed === 3, r);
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
  check('2027 form prefilled from 2026 final (RTL set, new DFT empty)', rtl && rtl.self != null && dft && dft.self == null && !r.j.skills.some(k => k.code === 'SCR'), r.j.skills);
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
  r = await A('POST', '/api/admin/targets/save', { year: 2027, cells: [{ scope: 'Department', code: 'RTL', value: '' }] });
  check('blank department target -> 400', r.s === 400, r);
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
  r = await A('GET', '/api/engineers', undefined, 2027);
  check('48 engineers after deactivation', r.j.engineers.length === 48, r.j.engineers.length);
  r = await call('GET', '/api/meta', 'new.eng@renesas.com');
  check('deactivated person cannot sign in -> 401', r.s === 401, r);
  r = await A('POST', '/api/admin/people/active', { code: 'NEW_ENG', active: true });
  check('reactivate the engineer', r.s === 200 && r.j.changed === 1, r);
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
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => { console.log('TEST CRASH', e); });