// Empty database (node src/seed.js --empty): the app must work with no skills, no people and only a planned cycle.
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
const BOOT = 'boot.admin@renesas.com';
(async () => {
  let r = await call('GET', '/api/meta', BOOT);
  check('meta: one planned cycle, no skills, no placeholder people', r.s === 200 && r.j.years.length === 1 && r.j.years[0].state === 'Planned' && r.j.skills.length === 0 && r.j.placeholder === false, r);
  check('meta: the five level names are there', r.s === 200 && r.j.scale.length === 5, r.j && r.j.scale);
  for (const p of ['/api/home', '/api/sections', '/api/heatmap', '/api/engineers', '/api/skills', '/api/audit', '/api/change-requests', '/api/notifications', '/api/admin/overview', '/api/admin/skills', '/api/admin/cycles', '/api/admin/people', '/api/admin/targets', '/api/admin/scale']) {
    r = await call('GET', p, BOOT); check('empty database: GET ' + p + ' -> 200', r.s === 200, r);
  }
  r = await call('POST', '/api/admin/cycles/plan', BOOT, {});
  check('planning the next cycle works with no earlier cycle', r.s === 200, r);
  r = await call('POST', '/api/admin/people/add', BOOT, { email: 'mgr.x@renesas.com', name: 'Mgr X', role: 'Approver', section: 'X' });
  check('first manager can be added', r.s === 200, r);
  r = await call('POST', '/api/admin/people/add', BOOT, { email: 'eng.x@renesas.com', name: 'Eng X', role: 'Engineer', section: 'X', reviewerEmail: 'mgr.x@renesas.com' });
  check('first engineer can be added', r.s === 200, r);
  r = await call('GET', '/api/admin/people', BOOT);
  check('people list shows both', r.s === 200 && r.j.people.length === 2, r.j && r.j.people);
  // ---- snapshot files
  r = await call('POST', '/api/admin/snapshot', 'mgr.x@renesas.com', {});
  check('snapshot is Admin only', r.s === 403, r);
  r = await call('POST', '/api/admin/snapshot', BOOT, {});
  check('snapshot now writes files', r.s === 200 && r.j.ok && r.j.files.includes('people.csv') && r.j.files.includes('tables/employee.csv') && r.j.files.includes('manifest.json'), r);
  const dir = r.j && r.j.dir;
  const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
  check('people.csv is readable and lists the new people', /\bcode,name,email,role,extra_roles,section/.test(read('people.csv')) && read('people.csv').includes('eng.x@renesas.com') && read('people.csv').includes('mgr.x@renesas.com'), read('people.csv'));
  check('raw table file has the employees too', read('tables/employee.csv').includes('eng.x@renesas.com'), null);
  check('manifest has the row counts', JSON.parse(read('manifest.json')).rows.employee === 2, read('manifest.json'));
  r = await call('POST', '/api/admin/snapshot', BOOT, {});
  check('a second snapshot with no change rewrites nothing', r.s === 200 && r.j.written === 0 && r.j.unchanged >= 19, r.j);
  // ---- past years entered by hand (Admin)
  r = await call('GET', '/api/admin/cycles', BOOT);
  const Y = Math.min(...r.j.cycles.filter(c => c.state !== 'Closed').map(c => c.year)), PY = Y - 2;
  r = await call('POST', '/api/admin/skills/save', BOOT, { skills: [{ id: null, code: 'RTL', name: 'RTL design', weight: 100, activeFrom: PY - 1, subs: [{ id: null, name: 'Micro-architecture', share: 60 }, { id: null, name: 'Coding', share: 40 }] }] });
  check('a new skill can start in a past year ("active from")', r.s === 200, r);
  r = await call('POST', '/api/admin/cycles/addpast', BOOT, { year: Y }); check('a year that exists cannot be added -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/cycles/addpast', BOOT, { year: 1999 }); check('year before 2000 -> 400', r.s === 400, r);
  r = await call('POST', '/api/admin/cycles/addpast', 'mgr.x@renesas.com', { year: PY }); check('adding a past year is Admin only -> 403', r.s === 403, r);
  r = await call('POST', '/api/admin/cycles/addpast', BOOT, { year: PY }); check('past year added as a closed cycle with the people', r.s === 200 && r.j.engineers >= 1, r);
  r = await call('GET', '/api/admin/cycles', BOOT); check('the past year is listed as Closed', r.s === 200 && r.j.cycles.find(c => c.year === PY).state === 'Closed', r.j && r.j.cycles);
  r = await call('GET', '/api/admin/people', BOOT); const ex = r.j.people.find(p => p.email === 'eng.x@renesas.com').code;
  r = await call('GET', '/api/meta?year=' + PY, BOOT); const sk = r.j.skills.find(k => k.code === 'RTL'); const s1 = sk.subs[0], s2 = sk.subs[1];
  check('the skill and its sub-skills exist', !!sk && sk.subs.length === 2, r.j.skills);
  r = await call('GET', '/api/heatmap?year=' + PY, BOOT); const row0 = r.j.sections.flatMap(s => s.engineers).find(e => e.code === ex);
  check('the person is in the past year with status Draft', !!row0 && row0.status === 'Draft', row0);
  const ci = f => call('GET', '/api/cell-info?year=' + PY + '&code=' + ex + '&field=' + encodeURIComponent(f), BOOT);
  const de = (b, as) => call('POST', '/api/admin/direct-edit', as || BOOT, Object.assign({ code: ex, year: PY }, b));
  r = await ci('final_sub:' + s1.id); check('cell-info: Admin may edit a closed-year cell directly', r.s === 200 && r.j.directEdit === true && r.j.canPropose === false, r);
  r = await de({ field: 'final_sub:' + s1.id, newValue: 4 }); check('direct edit without a reason -> 400', r.s === 400, r);
  r = await de({ field: 'final_sub:' + s1.id, newValue: 9, reason: 'x' }); check('level 9 -> 400', r.s === 400, r);
  r = await de({ field: 'final_sub:' + s1.id, newValue: 4, reason: 'x' }, 'mgr.x@renesas.com'); check('direct edit is Admin only -> 403', r.s === 403, r);
  r = await de({ year: Y, field: 'final_sub:' + s1.id, newValue: 4, reason: 'x' }); check('direct edit of a planned/open year -> 409', r.s === 409, r);
  r = await de({ field: 'final_sub:' + s1.id, newValue: 4, reason: 'from the old report' }); check('sub-skill final entered', r.s === 200 && r.j.changed === 1, r);
  r = await de({ field: 'final_sub:' + s2.id, newValue: 2, reason: 'from the old report' }); check('second sub-skill final entered', r.s === 200, r);
  r = await de({ field: 'final_level:RTL', newValue: 5, reason: 'x' }); check('a skill rated per sub-skill cannot be set directly -> 409', r.s === 409, r);
  r = await call('GET', '/api/history/' + ex + '?year=' + PY, BOOT); const hv = r.j.skills[0];
  check('skill level is calculated from the sub-skills (weighted mean, half up: 3)', hv.values[hv.values.length - 1] === 3 && hv.subs[0].values[hv.subs[0].values.length - 1] === 4, hv);
  r = await call('GET', '/api/heatmap?year=' + PY, BOOT);
  check('the person counts (Approved) once a level is entered', r.j.sections.flatMap(s => s.engineers).find(e => e.code === ex).status === 'Approved', null);
  r = await de({ field: 'exp_years', newValue: 99, reason: 'x' }); check('experience 99 -> 400', r.s === 400, r);
  r = await de({ field: 'exp_years', newValue: 6, reason: 'from HR' }); check('experience of the past year entered', r.s === 200, r);
  r = await ci('exp_years'); check('the past-year experience is read back', r.s === 200 && r.j.value === 6, r);
  r = await de({ field: 'ld_plan:RTL', newValue: 'Past plan text', reason: 'from the old report' }); check('L&D plan of the past year entered', r.s === 200, r);
  r = await call('GET', '/api/engineer/' + ex + '?year=' + PY, BOOT); check('L&D plan is stored for that year', r.s === 200 && r.j.skills[0].ldPlan === 'Past plan text', r.j && r.j.skills);
  r = await de({ field: 'final_sub:' + s1.id, newValue: 4, reason: 'same value' }); check('the same value changes nothing', r.s === 200 && r.j.changed === 0, r);
  r = await de({ field: 'final_sub:' + s1.id, newValue: '', reason: 'wrong entry' }); check('a level can be cleared', r.s === 200, r);
  r = await de({ field: 'final_sub:' + s2.id, newValue: 0, reason: 'wrong entry' }); check('0 clears a level too', r.s === 200, r);
  r = await call('GET', '/api/heatmap?year=' + PY, BOOT);
  check('with no final level left the person is Draft again', r.j.sections.flatMap(s => s.engineers).find(e => e.code === ex).status === 'Draft', null);
  r = await call('GET', '/api/audit', BOOT); check('direct edits are in the audit log', r.s === 200 && r.j.entries.some(e => e.action === 'Direct edit (closed year)') && r.j.entries.some(e => e.action === 'Added past year'), r.j && r.j.entries.slice(0, 5).map(e => e.action));
  r = await call('POST', '/api/admin/targets/save', BOOT, { year: PY, cells: [{ scope: 'Department', code: 'RTL', value: 3 }] }); check('Admin can set the target of a closed past year', r.s === 200 && r.j.changed === 1, r);
  r = await call('POST', '/api/admin/people/add', BOOT, { email: 'eng.y@renesas.com', name: 'Eng Y', role: 'Engineer', section: 'X', reviewerEmail: 'mgr.x@renesas.com' }); check('a person added later', r.s === 200, r);
  r = await call('POST', '/api/admin/cycles/syncpast', BOOT, { year: Y }); check('filling an open or planned year -> 409', r.s === 409, r);
  r = await call('POST', '/api/admin/cycles/syncpast', BOOT, { year: PY }); check('people added later can be filled into the past year', r.s === 200 && r.j.addedPeople === 1, r);
  r = await call('GET', '/api/heatmap?year=' + PY, BOOT); check('the later person appears in the past year', r.j.sections.flatMap(s => s.engineers).some(e => e.name === 'Eng Y'), null);
  // ---- a bootstrap admin who is also a person with another role is still Admin
  r = await call('POST', '/api/admin/people/add', BOOT, { email: BOOT, name: 'Boot Admin', role: 'Engineer', section: 'X', reviewerEmail: 'mgr.x@renesas.com' });
  check('the bootstrap admin is added as an Engineer', r.s === 200, r);
  r = await call('GET', '/api/meta', BOOT);
  check('and is still Admin (SKILL_ADMIN_EMAILS wins over the employee row)', r.s === 200 && r.j.me.roles.includes('Admin'), r.j && r.j.me);
  r = await call('GET', '/api/admin/overview', BOOT);
  check('and can open the Admin pages', r.s === 200, r);
  // ---- a section manager who is also an Engineer reports to the department head
  r = await call('POST', '/api/admin/people/add', BOOT, { email: 'head.x@renesas.com', name: 'Head X', roles: ['DeptHead'] });
  check('a department head is added', r.s === 200, r);
  r = await call('POST', '/api/admin/people/add', BOOT, { email: 'sm.x@renesas.com', name: 'Sm X', roles: ['Engineer', 'Approver'], section: 'Y', reviewerEmail: 'mgr.x@renesas.com', approverEmail: 'head.x@renesas.com' });
  check('a section manager who is also an Engineer is added', r.s === 200, r);
  r = await call('POST', '/api/admin/snapshot', BOOT, {});
  check('snapshot written again', r.s === 200 && r.j.ok, r);
  { const csv = read('people.csv').split('\n'), line = csv.find(l => l.includes('sm.x@renesas.com')) || '', eng = csv.find(l => l.includes('eng.x@renesas.com')) || '';
    check('the section manager reports to the department head, not to themselves', line.includes(',Engineer,Approver,Y,Default,head.x@renesas.com,'), line);
    check('an ordinary engineer still reports to the section manager', eng.includes(',X,Default,mgr.x@renesas.com,'), eng); }  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => { console.log('TEST CRASH', e); });