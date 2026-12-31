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
  r = js(a, OPEN + "process.stdout.write(JSON.stringify({c:d.prepare('PRAGMA table_info(plan_project)').all().some(c=>c.name==='general_lead_id'),v:m.SCHEMA_VERSION}))");
  check('migration 18: plan_project has general_lead_id and schema >= 18', !!parse(r) && parse(r).c === true && parse(r).v >= 18, r);
  r = js(a, OPEN + "process.stdout.write(JSON.stringify({c:d.prepare('PRAGMA table_info(plan_project)').all().some(c=>c.name==='subproject'),v:m.SCHEMA_VERSION}))");
  check('migration 19: plan_project has subproject and schema >= 19', !!parse(r) && parse(r).c === true && parse(r).v >= 19, r);
  {
    const v19 = path.join(tmp, 'v19.db');
    const setupV19 = `const {DatabaseSync}=require('node:sqlite');const m=require('./src/db.js');const d=m.open();d.exec("PRAGMA foreign_keys=OFF; DROP TABLE plan_project; CREATE TABLE plan_project(id INTEGER PRIMARY KEY,name TEXT NOT NULL,subproject TEXT NOT NULL DEFAULT '',scenario TEXT NOT NULL DEFAULT 'Baseline',department TEXT NOT NULL DEFAULT 'All',section TEXT NOT NULL DEFAULT 'All',period TEXT NOT NULL,duration_months REAL NOT NULL DEFAULT 6,unit TEXT NOT NULL DEFAULT 'EM' CHECK (unit IN ('EM','EW')),status TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft','Active','Archived')),notes TEXT NOT NULL DEFAULT '',general_lead_id INTEGER REFERENCES employee(id),created_by TEXT NOT NULL,updated_at TEXT NOT NULL); INSERT INTO employee(code,name,email,section,role) VALUES ('E9','Test Eng','e9@x.com','A','Engineer'); INSERT INTO plan_project(id,name,subproject,period,status,created_by,updated_at) VALUES (1,'X5H','SYN','2026-Q4','Active','a@x.com','2026-01-01'); INSERT INTO plan_demand(project_id,skill_code,effort_em,min_lead_level) VALUES (1,'RTL',4,3); INSERT INTO plan_roster(project_id,employee_id,skill_code,alloc_pct) VALUES (1,1,'RTL',50); DELETE FROM schema_version WHERE version>=20; PRAGMA foreign_keys=ON;");`;
    const r0 = js(v19, setupV19);
    const r1 = js(v19, OPEN + "d.prepare(\"UPDATE plan_project SET status='Closed' WHERE id=1\").run();console.log(JSON.stringify({v:d.prepare('SELECT MAX(version) v FROM schema_version').get().v,st:d.prepare('SELECT status FROM plan_project WHERE id=1').get().status,dm:d.prepare('SELECT COUNT(*) c FROM plan_demand').get().c,rs:d.prepare('SELECT COUNT(*) c FROM plan_roster').get().c}))");
    const j1 = parse(r1);
    check('migration 20: upgrades v19 plan_project to allow Closed while preserving demand & roster', r0.s === 0 && !!j1 && j1.v >= 20 && j1.st === 'Closed' && j1.dm === 1 && j1.rs === 1, { r0, r1 });
  }
  r = js(a, OPEN + "const cols=d.prepare('PRAGMA table_info(plan_project)').all();const sm=cols.find(c=>c.name==='start_month'),vi=cols.find(c=>c.name==='visibility');process.stdout.write(JSON.stringify({sm:!!sm&&sm.dflt_value==='1',vi:!!vi&&vi.dflt_value===\"'public'\",v:m.SCHEMA_VERSION}))");
  check('migration 21: plan_project has start_month (default 1) and visibility (default public) and schema >= 21', !!parse(r) && parse(r).sm === true && parse(r).vi === true && parse(r).v >= 21, r);
  r = js(a, OPEN + "const sp=d.prepare('PRAGMA table_info(plan_project)').all().find(c=>c.name==='start_part');process.stdout.write(JSON.stringify({sp:!!sp&&sp.dflt_value===\"'B'\",v:m.SCHEMA_VERSION}))");
  check('migration 22: plan_project has start_part (default B) and schema >= 22', !!parse(r) && parse(r).sp === true && parse(r).v >= 22, r);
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
  {
    // ---- plain seed.js anti-wipe guard + automated Git backup (sanitized skill.db + complete snapshots)
    const gdir = path.join(tmp, 'gitbk');
    fs.mkdirSync(gdir, { recursive: true });
    const srcDb = path.join(gdir, 'skill.db');
    spawnSync(process.execPath, [...flags, 'src/seed.js'], { cwd: root, env: { ...process.env, SKILL_DB: srcDb }, encoding: 'utf8' });
    const noForce = spawnSync(process.execPath, [...flags, 'src/seed.js'], { cwd: root, env: { ...process.env, SKILL_DB: srcDb }, encoding: 'utf8' });
    check('plain seed.js refuses to wipe non-empty DB without --force', noForce.status === 2 && /--force/.test(noForce.stderr), { s: noForce.status, err: noForce.stderr });

    // Seed a secret webhook URL into srcDb to verify sanitization
    js(srcDb, OPEN + "d.exec(\"CREATE TABLE IF NOT EXISTS teams_webhook (employee_id INTEGER PRIMARY KEY, url TEXT NOT NULL, updated_at TEXT NOT NULL)\");d.prepare(\"INSERT INTO teams_webhook VALUES (1,'https://secret.webhook.test/DO_NOT_LEAK_999','2026-12-30')\").run();");
    const bare = path.join(gdir, 'remote.git');
    spawnSync('git', ['init', '--bare', bare], { encoding: 'utf8' });
    const wt = path.join(gdir, 'wt');
    const bkEnv = { ...process.env, SKILL_DB: srcDb, SKILL_GIT_BACKUP_URL: bare, SKILL_GIT_BACKUP_BRANCH: 'Skill_Dashboard_Data', SKILL_GIT_BACKUP_WT: wt, SKILL_TEST_MODE: '0' };
    const runBk = (extraEnv = {}) => spawnSync(process.execPath, [...flags, path.join(root, 'tools', 'git_backup.js'), '--once'], { cwd: root, env: { ...bkEnv, ...extraEnv }, encoding: 'utf8' });
    const revCount = () => Number((spawnSync('git', ['-C', bare, 'rev-list', '--count', 'Skill_Dashboard_Data'], { encoding: 'utf8' }).stdout || '0').trim());

    const b1 = runBk();
    check('git_backup creates initial commit on Skill_Dashboard_Data', b1.status === 0 && revCount() === 1, { s: b1.status, out: b1.stdout, err: b1.stderr, revs: revCount() });

    // Clone the backup branch and inspect contents + verify zero webhook leak
    const chk = path.join(gdir, 'chk');
    spawnSync('git', ['clone', '--branch', 'Skill_Dashboard_Data', bare, chk], { encoding: 'utf8' });
    const peopleCsv = fs.existsSync(path.join(chk, 'snapshot', 'people.csv')) ? fs.readFileSync(path.join(chk, 'snapshot', 'people.csv'), 'utf8') : '';
    const assCsv = fs.existsSync(path.join(chk, 'snapshot', 'assessments.csv')) ? fs.readFileSync(path.join(chk, 'snapshot', 'assessments.csv'), 'utf8') : '';
    const subCsv = fs.existsSync(path.join(chk, 'snapshot', 'sub_assessments.csv')) ? fs.readFileSync(path.join(chk, 'snapshot', 'sub_assessments.csv'), 'utf8') : '';
    check('backup branch includes complete snapshots and level_def.csv',
      fs.existsSync(path.join(chk, 'skill.db')) && fs.existsSync(path.join(chk, 'README.md')) &&
      fs.existsSync(path.join(chk, 'snapshot', 'tables', 'level_def.csv')) &&
      peopleCsv.includes(',department,') && assCsv.includes(',reviewer_note,final_note,') && subCsv.includes(',goal,') && subCsv.includes(',ld_plan,ld_actual'),
      { peopleHdr: peopleCsv.split('\n')[0], assHdr: assCsv.split('\n')[0], subHdr: subCsv.split('\n')[0] });

    const bkDbRaw = fs.readFileSync(path.join(chk, 'skill.db'));
    const bkHooks = js(path.join(chk, 'skill.db'), OPEN + "process.stdout.write(String(d.prepare('SELECT COUNT(*) c FROM teams_webhook').get().c))").out;
    const bkEmps = Number(js(path.join(chk, 'skill.db'), OPEN + "process.stdout.write(String(d.prepare('SELECT COUNT(*) c FROM employee').get().c))").out);
    check('backed-up skill.db is sanitized (zero webhook rows or bytes) and intact',
      bkHooks === '0' && bkEmps > 40 && !bkDbRaw.includes(Buffer.from('DO_NOT_LEAK_999')),
      { bkHooks, bkEmps, leaked: bkDbRaw.includes(Buffer.from('DO_NOT_LEAK_999')) });

    const b2 = runBk();
    check('git_backup skips committing when no data changed', b2.status === 0 && /skipped/i.test(b2.stdout) && revCount() === 1, { s: b2.status, out: b2.stdout, revs: revCount() });

    const bTest = runBk({ SKILL_TEST_MODE: '1' });
    check('git_backup skips cleanly in SKILL_TEST_MODE=1', bTest.status === 0 && /Skipped/i.test(bTest.stdout) && revCount() === 1, { s: bTest.status, out: bTest.stdout, revs: revCount() });

    js(srcDb, OPEN + "d.prepare(\"UPDATE employee SET name='Renamed Test Eng' WHERE code='A01'\").run();");
    const b3 = runBk();
    check('git_backup commits and pushes when data changes', b3.status === 0 && revCount() === 2, { s: b3.status, out: b3.stdout, err: b3.stderr, revs: revCount() });
  }
  console.log('RESULT pass=' + pass + ' fail=' + fail);
  try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) { /* ignore */ }
})();