// Department views: a second department (sections B and C moved to D2) and the read endpoints that group by it.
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
const ADM = 'admin.1@example.com', HEAD = 'head.dept@example.com';
const A = (m, p, b) => call(m, p, ADM, b);
const H = p => call('GET', p, HEAD);
(async () => {
  let r;
  // ---- before: one department
  r = await H('/api/home');
  check('one department: home still returns the department list (Default only)', r.s === 200 && r.j.departments.length === 1 && r.j.departments[0].department === 'Default' && r.j.departments[0].total === 48, r.j && r.j.departments);
  check('one department: home returns scope metadata and skillTargets', r.j.availableDepartments.join() === 'Default' && r.j.scope.mode === 'department' && r.j.scope.department === 'Default' && r.j.scope.fullOrg === true && r.j.sections.every(s => s.skillTargets && s.skillTargets.RTL != null) && r.j.department.skillTargets && r.j.department.skillTargets.RTL != null, r.j && { av: r.j.availableDepartments, sc: r.j.scope });
  r = await H('/api/sections');
  check('one department: section labels stay plain (A, B, C)', r.s === 200 && r.j.sections.map(s => s.section).join() === 'A,B,C', r.j && r.j.sections.map(s => s.section));

  // ---- move sections B and C to department D2 (preview first, then apply)
  for (const sec of ['B', 'C']) {
    r = await A('POST', '/api/admin/people/bulk-change', { filter: { section: sec }, field: 'department', from: 'Default', to: 'D2' });
    check('preview: section ' + sec + ' would move to D2', r.s === 200 && r.j.applied === false && r.j.errors === 0 && r.j.matched > 0, r.j);
    r = await A('POST', '/api/admin/people/bulk-change', { filter: { section: sec }, field: 'department', from: 'Default', to: 'D2', apply: true, reason: 'department view tests', force: true });
    check('apply: section ' + sec + ' moved to D2', r.s === 200 && r.j.applied === true && r.j.errors === 0 && r.j.changed > 0, r.j);
  }

  // ---- meta
  r = await H('/api/meta');
  check('meta lists both departments', r.s === 200 && r.j.departments.join() === 'D2,Default', r.j && r.j.departments);

  // ---- home
  r = await H('/api/home');
  check('home: two department rows with 18 and 30 engineers', r.s === 200 && r.j.departments.length === 2 && r.j.departments.find(d => d.department === 'Default').total === 18 && r.j.departments.find(d => d.department === 'D2').total === 30, r.j && r.j.departments);
  check('home: all departments scope metadata', r.j.availableDepartments.join() === 'D2,Default' && r.j.scope.mode === 'all' && r.j.scope.department === null && r.j.scope.fullOrg === true, r.j && { av: r.j.availableDepartments, sc: r.j.scope });
  check('home: every section row carries its department and plain name', r.j.sections.length === 3 && r.j.sections.every(s => s.department && /^[ABC]$/.test(s.name)) && r.j.sections.filter(s => s.department === 'D2').length === 2, r.j && r.j.sections.map(s => [s.section, s.name, s.department]));
  check('home: KPI engineers is 48 for All', r.j.kpi.engineers === 48, r.j.kpi);
  const approvedAll = r.j.kpi.approved;
  r = await H('/api/home?department=D2');
  check('home?department=D2: 30 engineers, 2 sections, only D2', r.s === 200 && r.j.kpi.engineers === 30 && r.j.sections.length === 2 && r.j.sections.every(s => s.department === 'D2'), r.j && { k: r.j.kpi, s: r.j.sections && r.j.sections.map(s => s.department) });
  check('home?department=D2: scope metadata reflects selected dept', r.j.scope.mode === 'department' && r.j.scope.department === 'D2' && r.j.availableDepartments.join() === 'D2,Default', r.j && { av: r.j.availableDepartments, sc: r.j.scope });
  const approvedD2 = r.j.kpi.approved;
  r = await H('/api/home?department=Default');
  check('home?department=Default: 18 engineers, section A only', r.s === 200 && r.j.kpi.engineers === 18 && r.j.sections.length === 1 && r.j.sections[0].name === 'A', r.j && { k: r.j.kpi, s: r.j.sections });
  check('home: approved counts of the two departments add up to All', r.j.kpi.approved + approvedD2 === approvedAll, [r.j.kpi.approved, approvedD2, approvedAll]);
  r = await H('/api/home?department=All');
  check('home?department=All = no filter', r.s === 200 && r.j.kpi.engineers === 48, r.j && r.j.kpi);
  // per-skill section target override reflected in /api/home skillTargets
  r = await A('POST', '/api/admin/targets/save', { cells: [{ scope: 'D2/B', code: 'RTL', value: 4.2 }] });
  check('admin sets D2/B RTL target override to 4.2', r.s === 200, r);
  r = await H('/api/home?department=D2');
  const secB = r.j && r.j.sections && r.j.sections.find(s => s.name === 'B');
  check('home skillTargets reflects D2/B RTL target 4.2', secB && secB.skillTargets && secB.skillTargets.RTL === 4.2, secB && secB.skillTargets);
  // restricted visibility user
  r = await call('GET', '/api/home', 'manager.b@example.com');
  check('approver home: fullOrg is false and availableDepartments is D2 only', r.s === 200 && r.j.scope && r.j.scope.fullOrg === false && r.j.availableDepartments.join() === 'D2', r.j && { av: r.j.availableDepartments, sc: r.j.scope });

  // ---- sections table
  r = await H('/api/sections');
  check('sections: labels become Department/Section', r.s === 200 && r.j.sections.map(s => s.section).sort().join() === 'D2/B,D2/C,Default/A', r.j && r.j.sections.map(s => s.section));
  check('sections: name and department fields set', r.j.sections.every(s => /^[ABC]$/.test(s.name) && s.department), r.j.sections);
  check('sections: two department rows', r.j.departments.length === 2 && r.j.departments.every(d => d.name === null && d.manager === null), r.j.departments);
  const rb = r.j.sections.find(s => s.section === 'D2/B');
  check('sections: D2/B shows its Approver as manager (manager.b)', rb && rb.manager === 'manager.b@example.com', rb);
  r = await call('GET', '/api/sections', 'guest');
  check('guest: sections table groups by department, no manager emails', r.s === 200 && r.j.departments.length === 2 && r.j.sections.every(s => s.manager === null), r.j);

  // ---- heatmap
  r = await H('/api/heatmap');
  check('heatmap: department rows and section rows with department', r.s === 200 && r.j.departments && r.j.departments.length === 2 && r.j.sections.length === 3 && r.j.sections.every(s => s.department), r.j && { d: r.j.departments, s: r.j.sections && r.j.sections.map(s => s.section) });
  check('heatmap: department rows total 18 (Default) and 30 (D2)', r.j.departments.find(d => d.department === 'Default').total === 18 && r.j.departments.find(d => d.department === 'D2').total === 30, r.j && r.j.departments && r.j.departments.map(d => [d.department, d.total]));
  check('heatmap: section rows hold their engineers (Default/A 18, D2/B 16, D2/C 14)', ['Default/A:18', 'D2/B:16', 'D2/C:14'].every(x => { const [n, c] = x.split(':'); const s = r.j.sections.find(q => q.section === n); return s && s.engineers.length === Number(c); }), r.j && r.j.sections && r.j.sections.map(s => [s.section, s.engineers.length]));

  // ---- engineers and skills filters
  r = await H('/api/engineers?department=D2');
  check('engineers?department=D2: 30 rows, all D2', r.s === 200 && r.j.engineers.length === 30 && r.j.engineers.every(e => e.department === 'D2'), r.j && r.j.engineers && r.j.engineers.length);
  r = await H('/api/engineers?department=Default');
  check('engineers?department=Default: 18 rows', r.s === 200 && r.j.engineers.length === 18, r.j && r.j.engineers && r.j.engineers.length);
  r = await H('/api/engineers');
  check('engineers: every row carries a department', r.s === 200 && r.j.engineers.length === 48 && r.j.engineers.every(e => e.department), r.j && r.j.engineers && r.j.engineers.length);
  r = await H('/api/skills?department=D2');
  check('skills?department=D2 works and counts only D2 engineers', r.s === 200 && r.j.skills.length === 6 && r.j.skills.every(k => k.sections.every(s => s.section === 'B' || s.section === 'C' || /B|C/.test(String(s.section)))), r.j && r.j.skills && r.j.skills[0] && r.j.skills[0].sections);

  // ---- rights across departments
  r = await call('GET', '/api/engineers', 'manager.b@example.com');
  check('approver of D2/B sees only section B (16 engineers)', r.s === 200 && r.j.engineers.length === 16 && r.j.engineers.every(e => e.section === 'B' && e.department === 'D2'), r.j && r.j.engineers && r.j.engineers.length);
  r = await call('GET', '/api/engineers', 'manager.a@example.com');
  check('approver of Default/A sees only section A (18 engineers)', r.s === 200 && r.j.engineers.length === 18 && r.j.engineers.every(e => e.section === 'A'), r.j && r.j.engineers && r.j.engineers.length);

  // ---- same section name in two departments
  r = await A('POST', '/api/admin/people/add', { email: 'dup.a@example.com', name: 'Dup A', roles: ['Engineer'], section: 'A', department: 'D2' });
  check('add an engineer in D2 with section name A (exists in Default)', r.s === 200 && r.j.code, r);
  r = await H('/api/sections');
  check('same section name in two departments: Default/A and D2/A are separate rows', r.s === 200 && r.j.sections.map(s => s.section).sort().join() === 'D2/A,D2/B,D2/C,Default/A', r.j && r.j.sections.map(s => s.section));
  const da = r.j && r.j.sections.find(s => s.section === 'D2/A'), dd = r.j && r.j.sections.find(s => s.section === 'Default/A');
  check('Default/A keeps 18 engineers, D2/A has 1', da && dd && dd.total === 18 && da.total === 1, [dd && dd.total, da && da.total]);
  r = await H('/api/home?department=D2');
  check('home?department=D2 now has 31 engineers and 3 sections', r.s === 200 && r.j.kpi.engineers === 31 && r.j.sections.length === 3, r.j && { k: r.j.kpi, s: r.j.sections && r.j.sections.length });

  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => console.log('TEST CRASH', e));
