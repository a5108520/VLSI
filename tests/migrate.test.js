'use strict';
// Migration tests (no server): fresh database, legacy database without schema_version, database newer than the code, reopen.
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const root = path.join(__dirname, '..');
const [maj, min] = process.versions.node.split('.').map(Number);
const flags = maj === 22 && min < 13 ? ['--experimental-sqlite'] : [];
let pass = 0, fail = 0;
const check = (n, c, x) => { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } };
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-mig-'));
function js(db, code) {
  const r = spawnSync(process.execPath, [...flags, '-e', code], { cwd: root, env: { ...process.env, SKILL_DB: db }, encoding: 'utf8' });
  return { s: r.status, out: (r.stdout || '').trim(), err: (r.stderr || '').trim() };
}
const OPEN = `const m=require('./src/db.js');const d=m.open();`;
const Q = `console.log(JSON.stringify({v:d.prepare('SELECT MAX(version) v, COUNT(*) n FROM schema_version').get(),cols:d.prepare('PRAGMA table_info(skill)').all().map(c=>c.name),skills:d.prepare('SELECT COUNT(*) c FROM skill').get().c,snapE:d.prepare('SELECT COUNT(*) c, MIN(exp_years) e FROM cycle_employee').get(),snapS:d.prepare('SELECT COUNT(*) c FROM cycle_skill').get().c,latest:m.SCHEMA_VERSION}))`;
const LEGACY = `const {DatabaseSync}=require('node:sqlite');const d=new DatabaseSync(process.env.SKILL_DB);d.exec("INSERT INTO skill(code,name,weight,active_from,sort_order) VALUES ('ZZ','Legacy',0,2023,99)");d.exec("INSERT INTO cycle(year,state) VALUES (2025,'Closed'),(2026,'Open')");d.exec("INSERT INTO employee(code,name,email,section,exp_years,role) VALUES ('E1','E One','e1@x.com','A',5,'Engineer')");d.exec('ALTER TABLE skill DROP COLUMN retired_from');d.exec('DROP TABLE schema_version');`;
const FUTURE = `const {DatabaseSync}=require('node:sqlite');const d=new DatabaseSync(process.env.SKILL_DB);d.exec("INSERT INTO schema_version(version,name,applied_at) VALUES (999,'future','x')");`;
const parse = r => { try { return JSON.parse(r.out); } catch (e) { return null; } };
(() => {
  const a = path.join(tmp, 'fresh.db');
  let r = js(a, OPEN + Q), j = parse(r);
  check('fresh database is at the latest version with every migration recorded', !!j && j.v.v === j.latest && j.v.n === j.latest && j.cols.includes('retired_from'), r);
  r = js(a, OPEN + Q); const j2 = parse(r);
  check('reopening changes nothing (idempotent)', !!j2 && j2.v.n === j.v.n && j2.v.v === j.v.v, r);
  r = js(a, OPEN + "process.stdout.write(String(d.prepare('PRAGMA table_info(change_request)').all().some(c=>c.name==='chosen_approver_id')))");
  check('migration 5: change_request has chosen_approver_id', r.out === 'true', r);
  r = js(a, OPEN + "process.stdout.write(String(d.prepare('PRAGMA table_info(change_request)').all().some(c=>c.name==='batch_id')))");
  check('migration 6: change_request has batch_id', r.out === 'true', r);
  r = js(a, OPEN + "process.stdout.write(JSON.stringify({c:d.prepare('PRAGMA table_info(employee)').all().some(c=>c.name==='extra_roles'),v:m.SCHEMA_VERSION}))");
  check('migration 7: employee has extra_roles and the schema version is at least 7', !!parse(r) && parse(r).c === true && parse(r).v >= 7, r);
  r = js(a, OPEN + "process.stdout.write(String(d.prepare('PRAGMA table_info(level_def)').all().some(c=>c.name==='subskill_id')))");
  check('migration 8: level_def has subskill_id', r.out === 'true', r);
  r = js(a, OPEN + "const has=t=>d.prepare('PRAGMA table_info('+t+')').all().find(c=>c.name==='department');process.stdout.write(JSON.stringify({e:!!has('employee'),c:!!has('cycle_employee'),dflt:has('employee')&&has('employee').dflt_value,v:m.SCHEMA_VERSION}))");
  check('migration 11: employee and cycle_employee have department (default Default)', !!parse(r) && parse(r).e === true && parse(r).c === true && parse(r).dflt === "'Default'" && parse(r).v >= 11, r);
  r = js(a, OPEN + "process.stdout.write(String(d.prepare('PRAGMA table_info(cycle_employee)').all().some(c=>c.name==='extra_roles')))");
  check('migration 12: cycle_employee has extra_roles', r.out === 'true', r);
  r = js(a, OPEN + "process.stdout.write(JSON.stringify({c:d.prepare('PRAGMA table_info(cycle)').all().some(c=>c.name==='goal_due'),s:d.prepare('PRAGMA table_info(assessment_status)').all().find(c=>c.name==='goal_done'),g:d.prepare('PRAGMA table_info(sub_assessment)').all().some(c=>c.name==='goal_level')}))");
  check('migration 13: goal_due, goal_done (default 1) and goal_level exist', !!parse(r) && parse(r).c === true && parse(r).g === true && !!parse(r).s && parse(r).s.dflt_value === '1', r);
  const b = path.join(tmp, 'legacy.db');
  js(b, OPEN);
  r = js(b, LEGACY); check('legacy fixture prepared (no version table, no retired_from)', r.s === 0, r);
  r = js(b, OPEN + Q); const j3 = parse(r);
  check('legacy database is upgraded and keeps its data', !!j3 && j3.v.v === j3.latest && j3.cols.includes('retired_from') && j3.skills === 1 && j3.snapE.c === 1 && j3.snapE.e === 4 && j3.snapS === 2, r);
  r = js(b, FUTURE); check('newer-version fixture prepared', r.s === 0, r);
  r = js(b, OPEN + Q);
  check('a database newer than the code is refused with a clear message', r.s !== 0 && /newer than this program/.test(r.err), r);
  {
    const sd = path.join(tmp, 'seeded.db'), env = { ...process.env, SKILL_DB: sd };
    const seedRun = a => spawnSync(process.execPath, [...flags, 'src/seed.js', ...a], { cwd: root, env, encoding: 'utf8' });
    const cnt = () => Number(js(sd, OPEN + "process.stdout.write(String(d.prepare('SELECT COUNT(*) c FROM employee').get().c))").out);
    let q = seedRun([]); check('placeholder seed works', q.status === 0 && cnt() > 40, q.stderr);
    q = seedRun(['--empty']); check('--empty refuses to wipe a database that holds data', q.status === 2 && /--force/.test(q.stderr) && cnt() > 40, q.stderr);
    q = seedRun(['--empty', '--force']); check('--empty --force wipes it after making a backup copy', q.status === 0 && cnt() === 0 && fs.readdirSync(tmp).some(f => f.startsWith('seeded.db.bak-')), q.stderr);
  }
  {
    const sdir = path.join(tmp, 'sbdata');
    fs.mkdirSync(sdir, { recursive: true });
    const realDb = path.join(sdir, 'skill.db');
    spawnSync(process.execPath, [...flags, 'src/seed.js'], { cwd: root, env: { ...process.env, SKILL_DB: realDb }, encoding: 'utf8' });
    const rSb = spawnSync(process.execPath, [...flags, '-e', `const m=require('./src/db.js');const d=m.open();d.prepare("INSERT INTO employee(code,name,email,section,role) VALUES ('SBX','Sandbox Only','sbx@example.com','A','Engineer')").run();console.log(JSON.stringify({p:m.DB_PATH,sb:m.IS_SANDBOX,c:d.prepare("SELECT COUNT(*) c FROM employee WHERE code='SBX'").get().c}));`],
      { cwd: root, env: { ...process.env, SKILL_DB: '', SKILL_DATA_DIR: sdir, SKILL_TEST_MODE: '1', SKILL_TEST_FRESH: '1' }, encoding: 'utf8' });
    const jSb = parse({ out: (rSb.stdout || '').trim().split('\n').pop() });
    const rReal = js(realDb, OPEN + "process.stdout.write(String(d.prepare(\"SELECT COUNT(*) c FROM employee WHERE code='SBX'\").get().c))");
    check('test mode auto-redirects to test_sandbox/skill.db and leaves real DB untouched',
      !!jSb && jSb.sb === true && /test_sandbox[\\/]skill\.db$/i.test(jSb.p) && jSb.c === 1 && rReal.out === '0',
      { jSb, realOut: rReal.out, err: rSb.stderr });
  }
  console.log('RESULT pass=' + pass + ' fail=' + fail);
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* ignore */ }
})();