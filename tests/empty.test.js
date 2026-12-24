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
  check('people.csv is readable and lists the new people', /\bcode,name,email,role,section/.test(read('people.csv')) && read('people.csv').includes('eng.x@renesas.com') && read('people.csv').includes('mgr.x@renesas.com'), read('people.csv'));
  check('raw table file has the employees too', read('tables/employee.csv').includes('eng.x@renesas.com'), null);
  check('manifest has the row counts', JSON.parse(read('manifest.json')).rows.employee === 2, read('manifest.json'));
  r = await call('POST', '/api/admin/snapshot', BOOT, {});
  check('a second snapshot with no change rewrites nothing', r.s === 200 && r.j.written === 0 && r.j.unchanged >= 19, r.j);
  console.log('RESULT pass=' + pass + ' fail=' + fail);
})().catch(e => { console.log('TEST CRASH', e); });