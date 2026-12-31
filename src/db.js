'use strict';
// Database layer: Node built-in SQLite (node:sqlite), no npm dependencies.
// Path is configurable via SKILL_DB (use a local path if SMB file locking causes errors).
const path = require('node:path');
const fs = require('node:fs');
const { DatabaseSync } = require('node:sqlite');

// Database file: SKILL_DB (full path) wins, else SKILL_DATA_DIR/skill.db (shared data folder), else ./data/skill.db
// In SKILL_TEST_MODE=1 (without explicit SKILL_DB), automatically redirects to <DATA_DIR>/test_sandbox/skill.db so test edits never touch real data.
const BASE_DATA_DIR = process.env.SKILL_DATA_DIR || path.join(__dirname, '..', 'data');
const REAL_DB_PATH = path.join(BASE_DATA_DIR, 'skill.db');
const IS_AUTO_SANDBOX = process.env.SKILL_TEST_MODE === '1' && !process.env.SKILL_DB;
const SANDBOX_DIR = path.basename(BASE_DATA_DIR) === 'test_sandbox' ? BASE_DATA_DIR : path.join(BASE_DATA_DIR, 'test_sandbox');
const DB_PATH = process.env.SKILL_DB || (IS_AUTO_SANDBOX ? path.join(SANDBOX_DIR, 'skill.db') : REAL_DB_PATH);
const IS_SANDBOX = process.env.SKILL_TEST_MODE === '1' && /[\\/]test_sandbox([\\/]|$)/i.test(DB_PATH);
fs.mkdirSync(path.dirname(DB_PATH), { recursive: true });

function cloneDb(src, dst) {
  fs.mkdirSync(path.dirname(dst), { recursive: true });
  const tmp = dst + '.tmp';
  try { fs.rmSync(tmp, { force: true }); } catch (_) {}
  try { fs.rmSync(tmp + '-journal', { force: true }); } catch (_) {}
  try {
    const r = new DatabaseSync(src, { readOnly: true });
    try { r.exec("VACUUM INTO '" + tmp.replace(/'/g, "''") + "'"); }
    finally { r.close(); }
  } catch (e) {
    fs.copyFileSync(src, tmp);
  }
  try { fs.rmSync(dst + '-journal', { force: true }); } catch (_) {}
  fs.renameSync(tmp, dst);
}

function cloneSanitizedDb(src, dst) {
  cloneDb(src, dst);
  const d = new DatabaseSync(dst);
  try {
    for (const tbl of ['teams_webhook', 'mail_outbox', 'teams_outbox', 'mail_state', 'user_session', 'user_auth']) {
      try { d.exec('DELETE FROM ' + tbl); } catch (_) {}
    }
    d.exec('PRAGMA journal_mode = DELETE;');
    d.exec('VACUUM;');
  } finally {
    d.close();
  }
}

const SCHEMA = `
CREATE TABLE IF NOT EXISTS level_scale (
  level      INTEGER PRIMARY KEY CHECK (level BETWEEN 1 AND 5),
  name       TEXT NOT NULL,
  descriptor TEXT NOT NULL,
  evidence   TEXT,
  color      TEXT
);

CREATE TABLE IF NOT EXISTS skill (
  id          INTEGER PRIMARY KEY,
  code        TEXT NOT NULL UNIQUE,      -- RTL, SYN, VER, AI, SCR, COL
  name        TEXT NOT NULL,
  weight      REAL NOT NULL,             -- percent, all active skills sum to 100
  active_from INTEGER NOT NULL,
  retired     INTEGER NOT NULL DEFAULT 0,
  sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS subskill (
  id          INTEGER PRIMARY KEY,
  skill_id    INTEGER NOT NULL REFERENCES skill(id),
  name        TEXT NOT NULL,
  share       REAL NOT NULL,             -- percent share inside the skill
  active_from INTEGER NOT NULL,
  retired     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS employee (
  id            INTEGER PRIMARY KEY,
  code          TEXT NOT NULL UNIQUE,    -- e.g. A01
  name          TEXT NOT NULL,
  email         TEXT NOT NULL UNIQUE,
  section       TEXT NOT NULL,           -- A, B, C
  manager_email TEXT,                    -- from HR, one per section
  exp_years     INTEGER,
  role          TEXT NOT NULL DEFAULT 'Engineer'
                CHECK (role IN ('Engineer','Reviewer','Approver','Admin','DeptHead')),
  reviewer_id   INTEGER REFERENCES employee(id),
  approver_id   INTEGER REFERENCES employee(id),
  backup_approver_id INTEGER REFERENCES employee(id),
  active        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cycle (
  year        INTEGER PRIMARY KEY,
  state       TEXT NOT NULL CHECK (state IN ('Planned','Open','Closed')),
  self_due    TEXT,
  review_due  TEXT,
  final_due   TEXT
);

-- One status per engineer per year: Draft > GoalsSet (goal_done=1) > SelfEvaluated > Reviewed > Approved
CREATE TABLE IF NOT EXISTS assessment_status (
  employee_id INTEGER NOT NULL REFERENCES employee(id),
  year        INTEGER NOT NULL REFERENCES cycle(year),
  status      TEXT NOT NULL DEFAULT 'Draft'
              CHECK (status IN ('Draft','SelfEvaluated','Reviewed','Approved')),
  opened      INTEGER NOT NULL DEFAULT 0,   -- reviewer has opened it (new vs updated)
  updated_after_review INTEGER NOT NULL DEFAULT 0,
  updated_at  TEXT,
  PRIMARY KEY (employee_id, year)
);

-- One row per engineer, year and skill
CREATE TABLE IF NOT EXISTS assessment (
  id             INTEGER PRIMARY KEY,
  employee_id    INTEGER NOT NULL REFERENCES employee(id),
  year           INTEGER NOT NULL REFERENCES cycle(year),
  skill_id       INTEGER NOT NULL REFERENCES skill(id),
  self_level     INTEGER CHECK (self_level     BETWEEN 1 AND 5),
  reviewer_level INTEGER CHECK (reviewer_level BETWEEN 1 AND 5),
  final_level    INTEGER CHECK (final_level    BETWEEN 1 AND 5),
  self_note      TEXT,
  reviewer_note  TEXT,
  final_note     TEXT,
  target_level   INTEGER,
  ld_plan        TEXT,
  ld_actual      TEXT,
  version        INTEGER NOT NULL DEFAULT 1,
  UNIQUE (employee_id, year, skill_id)
);

CREATE TABLE IF NOT EXISTS target (
  year      INTEGER NOT NULL,
  scope     TEXT NOT NULL,              -- 'Department' or section letter
  skill_code TEXT NOT NULL,             -- skill code or 'AVG'
  value     REAL NOT NULL,
  PRIMARY KEY (year, scope, skill_code)
);

CREATE TABLE IF NOT EXISTS change_request (
  id           INTEGER PRIMARY KEY,
  employee_id  INTEGER NOT NULL REFERENCES employee(id),
  year         INTEGER NOT NULL,
  field        TEXT NOT NULL,           -- e.g. 'final_level:SYN' or 'exp_years'
  old_value    TEXT,
  new_value    TEXT,
  reason       TEXT NOT NULL,
  evidence     TEXT,
  requester_id INTEGER NOT NULL REFERENCES employee(id),
  decision     TEXT NOT NULL DEFAULT 'Pending'
               CHECK (decision IN ('Pending','Approved','Rejected','Cancelled')),
  decided_by   INTEGER REFERENCES employee(id),
  decision_comment TEXT,
  created_at   TEXT NOT NULL,
  decided_at   TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
  id        INTEGER PRIMARY KEY,
  ts        TEXT NOT NULL,
  actor     TEXT NOT NULL,
  action    TEXT NOT NULL,
  object    TEXT,
  before    TEXT,
  after     TEXT,
  version   TEXT
);

-- Levels per sub-skill. The skill level in the assessment table is derived: weighted mean of sub-skills, rounded half up.
CREATE TABLE IF NOT EXISTS sub_assessment (
  employee_id    INTEGER NOT NULL REFERENCES employee(id),
  year           INTEGER NOT NULL REFERENCES cycle(year),
  subskill_id    INTEGER NOT NULL REFERENCES subskill(id),
  self_level     INTEGER CHECK (self_level     BETWEEN 1 AND 5),
  reviewer_level INTEGER CHECK (reviewer_level BETWEEN 1 AND 5),
  final_level    INTEGER CHECK (final_level    BETWEEN 1 AND 5),
  self_note      TEXT,
  reviewer_note  TEXT,
  final_note     TEXT,
  PRIMARY KEY (employee_id, year, subskill_id)
);
CREATE TABLE IF NOT EXISTS mail_outbox (
  id         INTEGER PRIMARY KEY,
  mkey       TEXT NOT NULL UNIQUE,          -- event key + recipient: the same event is never mailed twice to the same person
  to_email   TEXT NOT NULL,
  subject    TEXT NOT NULL,
  body       TEXT NOT NULL,
  status     TEXT NOT NULL DEFAULT 'queued', -- queued | sent | dry | skipped | failed
  attempts   INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  created_at TEXT NOT NULL,
  sent_at    TEXT
);
CREATE TABLE IF NOT EXISTS mail_state (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS mail_optout (employee_id INTEGER PRIMARY KEY REFERENCES employee(id));

CREATE TABLE IF NOT EXISTS notif_read (
  employee_id INTEGER NOT NULL,
  nkey        TEXT NOT NULL,
  PRIMARY KEY (employee_id, nkey)
);

-- Frozen people data per cycle: who was in the department, in which section, with which manager, reviewer, approver and experience.
-- Written when a cycle closes; closed years read only from here, so later changes never alter history.
CREATE TABLE IF NOT EXISTS cycle_employee (
  year        INTEGER NOT NULL,
  employee_id INTEGER NOT NULL,
  name        TEXT NOT NULL,
  email       TEXT NOT NULL,
  section     TEXT NOT NULL,
  manager_email TEXT,
  exp_years   INTEGER,
  role        TEXT NOT NULL,
  reviewer_id INTEGER,
  approver_id INTEGER,
  backup_approver_id INTEGER,
  active      INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (year, employee_id)
);

-- Per-cycle snapshots: names, weights, shares and level labels as they were when the cycle opened.
CREATE TABLE IF NOT EXISTS cycle_skill (
  year     INTEGER NOT NULL,
  skill_id INTEGER NOT NULL,
  name     TEXT NOT NULL,
  weight   REAL NOT NULL,
  PRIMARY KEY (year, skill_id)
);
CREATE TABLE IF NOT EXISTS cycle_subskill (
  year        INTEGER NOT NULL,
  subskill_id INTEGER NOT NULL,
  name        TEXT NOT NULL,
  share       REAL NOT NULL,
  PRIMARY KEY (year, subskill_id)
);
-- extra definition lines for the 5 levels: skill_id NULL = valid for every skill, otherwise only for that skill (edited in Admin > Level scale)
CREATE TABLE IF NOT EXISTS level_def (
  id         INTEGER PRIMARY KEY,
  skill_id   INTEGER REFERENCES skill(id),
  subskill_id INTEGER REFERENCES subskill(id),
  level      INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
  title      TEXT NOT NULL DEFAULT '',
  body       TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cycle_level (
  year       INTEGER NOT NULL,
  level      INTEGER NOT NULL,
  name       TEXT NOT NULL,
  descriptor TEXT NOT NULL,
  evidence   TEXT,
  color      TEXT,
  PRIMARY KEY (year, level)
);

CREATE TABLE IF NOT EXISTS user_auth (
  email        TEXT PRIMARY KEY,          -- lowercase email (works for employees + SKILL_ADMIN_EMAILS bootstrap admins)
  pw_hash      TEXT NOT NULL,             -- scrypt$16384$8$1$<salt_hex>$<hash_hex>
  must_change  INTEGER NOT NULL DEFAULT 0,
  failed_count INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  updated_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_session (
  token_hash   TEXT PRIMARY KEY,          -- sha256 hex of raw cookie token
  email        TEXT NOT NULL,             -- lowercase email
  created_at   TEXT NOT NULL,
  expires_at   TEXT NOT NULL,
  last_seen    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plan_multiplier (
  level       INTEGER PRIMARY KEY CHECK (level BETWEEN 1 AND 5),
  mult        REAL NOT NULL,
  mentor_need REAL NOT NULL DEFAULT 0,
  mentor_cap  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS plan_project (
  id              INTEGER PRIMARY KEY,
  name            TEXT NOT NULL,
  subproject      TEXT NOT NULL DEFAULT '',
  scenario        TEXT NOT NULL DEFAULT 'Baseline',
  department      TEXT NOT NULL DEFAULT 'All',
  section         TEXT NOT NULL DEFAULT 'All',
  period          TEXT NOT NULL,
  start_month     INTEGER NOT NULL DEFAULT 1 CHECK (start_month BETWEEN 1 AND 3),
  start_part      TEXT NOT NULL DEFAULT 'B' CHECK (start_part IN ('B','M','E')),
  visibility      TEXT NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private')),
  duration_months REAL NOT NULL DEFAULT 6,
  unit            TEXT NOT NULL DEFAULT 'EM' CHECK (unit IN ('EM','EW')),
  status          TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft','Active','Closed','Archived')),
  notes           TEXT NOT NULL DEFAULT '',
  general_lead_id INTEGER REFERENCES employee(id),
  created_by      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_demand (
  project_id     INTEGER NOT NULL REFERENCES plan_project(id) ON DELETE CASCADE,
  skill_code     TEXT NOT NULL,
  effort_em      REAL NOT NULL,
  min_lead_level INTEGER NOT NULL DEFAULT 3 CHECK (min_lead_level BETWEEN 1 AND 5),
  PRIMARY KEY (project_id, skill_code)
);
CREATE TABLE IF NOT EXISTS plan_roster (
  project_id  INTEGER NOT NULL REFERENCES plan_project(id) ON DELETE CASCADE,
  employee_id INTEGER NOT NULL REFERENCES employee(id) ON DELETE CASCADE,
  skill_code  TEXT NOT NULL,
  alloc_pct   INTEGER NOT NULL CHECK (alloc_pct BETWEEN 5 AND 100),
  PRIMARY KEY (project_id, employee_id, skill_code)
);
CREATE TABLE IF NOT EXISTS plan_allocation (
  employee_id  INTEGER NOT NULL REFERENCES employee(id) ON DELETE CASCADE,
  period       TEXT NOT NULL,
  project_name TEXT NOT NULL,
  pct          INTEGER NOT NULL CHECK (pct BETWEEN 0 AND 100),
  updated_by   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  PRIMARY KEY (employee_id, period, project_name)
);
CREATE TABLE IF NOT EXISTS plan_alloc_request (
  employee_id      INTEGER NOT NULL REFERENCES employee(id) ON DELETE CASCADE,
  period           TEXT NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('Requested','Submitted','Approved','Rejected')),
  requested_by     TEXT NOT NULL,
  requested_at     TEXT NOT NULL,
  submitted_json   TEXT,
  submitted_at     TEXT,
  note             TEXT,
  decided_by       TEXT,
  decided_at       TEXT,
  decision_comment TEXT,
  PRIMARY KEY (employee_id, period)
);

CREATE INDEX IF NOT EXISTS ix_subass_year ON sub_assessment(year, employee_id);
CREATE INDEX IF NOT EXISTS ix_assess_year  ON assessment(year, employee_id);
CREATE INDEX IF NOT EXISTS ix_status_year  ON assessment_status(year, status);
CREATE INDEX IF NOT EXISTS ix_emp_section  ON employee(section);
CREATE INDEX IF NOT EXISTS ix_audit_ts     ON audit_log(ts);
CREATE INDEX IF NOT EXISTS ix_audit_obj    ON audit_log(object, id DESC);
CREATE INDEX IF NOT EXISTS ix_cr_dec       ON change_request(decision, employee_id);
CREATE INDEX IF NOT EXISTS ix_emp_active_role ON employee(active, role);
CREATE INDEX IF NOT EXISTS ix_emp_email_lo ON employee(lower(email));
CREATE INDEX IF NOT EXISTS ix_session_email ON user_session(email);
CREATE INDEX IF NOT EXISTS ix_session_exp   ON user_session(expires_at);
CREATE INDEX IF NOT EXISTS ix_plan_alloc_per ON plan_allocation(period, employee_id);
CREATE INDEX IF NOT EXISTS ix_plan_req_st    ON plan_alloc_request(status, period);
`;

const hasCol = (db, t, c) => db.prepare('PRAGMA table_info(' + t + ')').all().some(x => x.name === c);
// Numbered, append-only migrations. Never edit or reorder an existing one: add a new entry at the end.
// (New tables need no migration: SCHEMA uses CREATE TABLE IF NOT EXISTS. Use a migration for new columns and data fixes.)
const MIGRATIONS = [
  { v: 1, name: 'baseline tables', up: () => {} },
  { v: 2, name: 'skill.retired_from', up: db => { if (!hasCol(db, 'skill', 'retired_from')) db.exec('ALTER TABLE skill ADD COLUMN retired_from INTEGER'); } },
  { v: 3, name: 'cycle_employee: freeze people data of closed cycles (experience estimated)', up: db => {
    const last = db.prepare("SELECT MAX(year) y FROM cycle WHERE state<>'Planned'").get().y;
    for (const c of db.prepare("SELECT year FROM cycle WHERE state='Closed'").all()) {
      db.prepare('INSERT OR IGNORE INTO cycle_employee(year,employee_id,name,email,section,manager_email,exp_years,role,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, manager_email, CASE WHEN exp_years IS NULL THEN NULL ELSE MAX(0, exp_years - (? - ?)) END, role, reviewer_id, approver_id, backup_approver_id, active FROM employee').run(c.year, last, c.year);
    }
  } },
  { v: 4, name: 'per-cycle snapshots of skill, sub-skill and level labels', up: db => {
    for (const c of db.prepare("SELECT year FROM cycle WHERE state<>'Planned'").all()) {
      db.prepare('INSERT OR IGNORE INTO cycle_skill(year,skill_id,name,weight) SELECT ?, id, name, weight FROM skill').run(c.year);
      db.prepare('INSERT OR IGNORE INTO cycle_subskill(year,subskill_id,name,share) SELECT ?, id, name, share FROM subskill').run(c.year);
      db.prepare('INSERT OR IGNORE INTO cycle_level(year,level,name,descriptor,evidence,color) SELECT ?, level, name, descriptor, evidence, color FROM level_scale').run(c.year);
    }
  } },
  { v: 5, name: 'change_request.chosen_approver_id (the approver picked by the requester)', up: db => { if (!hasCol(db, 'change_request', 'chosen_approver_id')) db.exec('ALTER TABLE change_request ADD COLUMN chosen_approver_id INTEGER REFERENCES employee(id)'); } },
  { v: 6, name: 'change_request.batch_id (several cell changes submitted together)', up: db => { if (!hasCol(db, 'change_request', 'batch_id')) db.exec('ALTER TABLE change_request ADD COLUMN batch_id INTEGER'); } },
  { v: 7, name: 'employee.extra_roles (a person may hold several roles; role is the primary one)', up: db => { if (!hasCol(db, 'employee', 'extra_roles')) db.exec("ALTER TABLE employee ADD COLUMN extra_roles TEXT NOT NULL DEFAULT ''"); } },
{ v: 8, name: 'level_def.subskill_id (a definition line may belong to one sub-skill)', up: db => { if (!hasCol(db, 'level_def', 'subskill_id')) db.exec('ALTER TABLE level_def ADD COLUMN subskill_id INTEGER REFERENCES subskill(id)'); } },
  { v: 9, name: 'section managers who are also engineers report to the department head (data fix)', up: db => { db.exec("UPDATE employee SET manager_email=(SELECT h.email FROM employee h WHERE h.active=1 AND (h.role='DeptHead' OR instr(',' || h.extra_roles || ',', ',DeptHead,')>0) ORDER BY h.id LIMIT 1) WHERE role='Engineer' AND instr(',' || extra_roles || ',', ',Approver,')>0"); } },
  { v: 10, name: 'manager of an engineer = the assigned approver (data fix)', up: db => { db.exec("UPDATE employee SET manager_email=(SELECT a.email FROM employee a WHERE a.id=employee.approver_id) WHERE role='Engineer'"); } },
  { v: 11, name: 'department on employee and cycle_employee (a person belongs to one department and one section inside it)', up: db => {
    if (!hasCol(db, 'employee', 'department')) db.exec("ALTER TABLE employee ADD COLUMN department TEXT NOT NULL DEFAULT 'Default'");
    if (!hasCol(db, 'cycle_employee', 'department')) db.exec("ALTER TABLE cycle_employee ADD COLUMN department TEXT NOT NULL DEFAULT 'Default'");
  } },
  { v: 12, name: 'cycle_employee.extra_roles (a closed year keeps all roles of a person; filled for existing closed years from the current roles when they still include the stored role)', up: db => {
    if (!hasCol(db, 'cycle_employee', 'extra_roles')) db.exec("ALTER TABLE cycle_employee ADD COLUMN extra_roles TEXT NOT NULL DEFAULT ''");
    const emp = new Map(db.prepare('SELECT id, role, extra_roles FROM employee').all().map(e => [e.id, e]));
    const upd = db.prepare('UPDATE cycle_employee SET extra_roles=? WHERE year=? AND employee_id=?');
    for (const c of db.prepare("SELECT year, employee_id, role FROM cycle_employee WHERE year IN (SELECT year FROM cycle WHERE state='Closed')").all()) {
      const e = emp.get(c.employee_id); if (!e) continue;
      const cur = [e.role].concat(String(e.extra_roles || '').split(',').filter(Boolean));
      if (!cur.includes(c.role)) continue;
      const extra = cur.filter(r => r !== c.role);
      if (extra.length) upd.run(extra.join(','), c.year, c.employee_id);
    }
  } },
  { v: 13, name: 'goal stage: cycle.goal_due, assessment_status.goal_done (existing records skip the goal step), sub_assessment.goal_level', up: db => {
    if (!hasCol(db, 'cycle', 'goal_due')) db.exec('ALTER TABLE cycle ADD COLUMN goal_due TEXT');
    if (!hasCol(db, 'assessment_status', 'goal_done')) db.exec('ALTER TABLE assessment_status ADD COLUMN goal_done INTEGER NOT NULL DEFAULT 1');
    if (!hasCol(db, 'sub_assessment', 'goal_level')) db.exec('ALTER TABLE sub_assessment ADD COLUMN goal_level INTEGER CHECK (goal_level BETWEEN 1 AND 5)');
  } },
  { v: 14, name: 'merge FinalJudged into Reviewed->Approved and require cycle.goal_due', up: db => {
    db.exec("UPDATE assessment_status SET status='Reviewed' WHERE status='FinalJudged'");
    db.exec("UPDATE cycle SET goal_due=self_due WHERE goal_due IS NULL AND self_due IS NOT NULL");
  } },
  { v: 15, name: 'unlock personal goals for existing Draft records that have no goals set yet', up: db => {
    db.exec(`UPDATE assessment_status SET goal_done=0
      WHERE status='Draft' AND goal_done=1
        AND year IN (SELECT year FROM cycle WHERE state='Open' AND goal_due IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM assessment a WHERE a.employee_id=assessment_status.employee_id AND a.year=assessment_status.year AND a.target_level IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM sub_assessment sa WHERE sa.employee_id=assessment_status.employee_id AND sa.year=assessment_status.year AND sa.goal_level IS NOT NULL)`);
  } },
  { v: 16, name: 'sub-skill L&D plan and actual columns on sub_assessment', up: db => {
    if (!hasCol(db, 'sub_assessment', 'ld_plan')) db.exec('ALTER TABLE sub_assessment ADD COLUMN ld_plan TEXT');
    if (!hasCol(db, 'sub_assessment', 'ld_actual')) db.exec('ALTER TABLE sub_assessment ADD COLUMN ld_actual TEXT');
  } },
  { v: 17, name: 'auto opt-out already-deactivated users from mail_optout', up: db => {
    db.exec('INSERT OR IGNORE INTO mail_optout(employee_id) SELECT id FROM employee WHERE active=0');
  } },
  { v: 18, name: 'plan_project.general_lead_id (proposed overall project lead)', up: db => {
    if (!hasCol(db, 'plan_project', 'general_lead_id')) db.exec('ALTER TABLE plan_project ADD COLUMN general_lead_id INTEGER REFERENCES employee(id)');
  } },
  { v: 19, name: 'plan_project.subproject (parent project / sub-project mapping)', up: db => {
    if (!hasCol(db, 'plan_project', 'subproject')) db.exec("ALTER TABLE plan_project ADD COLUMN subproject TEXT NOT NULL DEFAULT ''");
  } },
  { v: 20, rebuild: true, name: 'plan_project.status allow Closed (project history + resource flush)', up: db => {
    const row = db.prepare("SELECT sql FROM sqlite_master WHERE type='table' AND name='plan_project'").get();
    const sql = (row && row.sql) || '';
    if (!sql || sql.includes("'Closed'")) return;
    db.exec(`CREATE TABLE plan_project_new (
      id              INTEGER PRIMARY KEY,
      name            TEXT NOT NULL,
      subproject      TEXT NOT NULL DEFAULT '',
      scenario        TEXT NOT NULL DEFAULT 'Baseline',
      department      TEXT NOT NULL DEFAULT 'All',
      section         TEXT NOT NULL DEFAULT 'All',
      period          TEXT NOT NULL,
      duration_months REAL NOT NULL DEFAULT 6,
      unit            TEXT NOT NULL DEFAULT 'EM' CHECK (unit IN ('EM','EW')),
      status          TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft','Active','Closed','Archived')),
      notes           TEXT NOT NULL DEFAULT '',
      general_lead_id INTEGER REFERENCES employee(id),
      created_by      TEXT NOT NULL,
      updated_at      TEXT NOT NULL
    )`);
    db.exec(`INSERT INTO plan_project_new(id,name,subproject,scenario,department,section,period,duration_months,unit,status,notes,general_lead_id,created_by,updated_at)
      SELECT id,name,subproject,scenario,department,section,period,duration_months,unit,status,notes,general_lead_id,created_by,updated_at FROM plan_project`);
    db.exec('DROP TABLE plan_project');
    db.exec('ALTER TABLE plan_project_new RENAME TO plan_project');
  } },
  { v: 21, name: 'plan_project.start_month (1-3 within quarter) and visibility (public/private)', up: db => {
    if (!hasCol(db, 'plan_project', 'start_month')) db.exec('ALTER TABLE plan_project ADD COLUMN start_month INTEGER NOT NULL DEFAULT 1 CHECK (start_month BETWEEN 1 AND 3)');
    if (!hasCol(db, 'plan_project', 'visibility')) db.exec("ALTER TABLE plan_project ADD COLUMN visibility TEXT NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private'))");
  } },
  { v: 22, name: 'plan_project.start_part (B/M/E beginning, middle, end of start month)', up: db => {
    if (!hasCol(db, 'plan_project', 'start_part')) db.exec("ALTER TABLE plan_project ADD COLUMN start_part TEXT NOT NULL DEFAULT 'B' CHECK (start_part IN ('B','M','E'))");
  } },
];
const SCHEMA_VERSION = MIGRATIONS[MIGRATIONS.length - 1].v;
function migrate(db) {
  db.exec('CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)');
  const cur = () => { const r = db.prepare('SELECT MAX(version) v FROM schema_version').get(); return r && r.v != null ? r.v : 0; };
  if (cur() > SCHEMA_VERSION) throw new Error('database schema v' + cur() + ' is newer than this program (v' + SCHEMA_VERSION + '): update the program; do not run old code on this database');
  if (cur() === SCHEMA_VERSION) return;
  const have = cur();
  const needsRebuild = MIGRATIONS.some(m => m.v > have && m.rebuild);
  if (needsRebuild) db.exec('PRAGMA foreign_keys = OFF;');
  try {
    db.exec('BEGIN IMMEDIATE');
    try {
      for (const m of MIGRATIONS) {
        if (m.v > have) { m.up(db); db.prepare('INSERT INTO schema_version(version,name,applied_at) VALUES (?,?,?)').run(m.v, m.name, new Date().toISOString()); }
      }
      db.exec('COMMIT');
    } catch (e) { try { db.exec('ROLLBACK'); } catch (_) { /* ignore */ } throw e; }
  } finally {
    if (needsRebuild) db.exec('PRAGMA foreign_keys = ON;');
  }
}

function open() {
  if (IS_AUTO_SANDBOX && fs.existsSync(REAL_DB_PATH) && (process.env.SKILL_TEST_FRESH === '1' || !fs.existsSync(DB_PATH))) {
    cloneDb(REAL_DB_PATH, DB_PATH);
    console.log('Test sandbox: cloned from ' + REAL_DB_PATH + ' -> ' + DB_PATH + ' (real database untouched)');
  }
  const db = new DatabaseSync(DB_PATH);
  db.exec('PRAGMA foreign_keys = ON;');
  db.exec('PRAGMA journal_mode = DELETE;'); // safer than WAL on network shares
  db.exec('PRAGMA busy_timeout = 5000;');
  db.exec('PRAGMA temp_store = MEMORY;');
  db.exec('PRAGMA cache_size = -16000;');
  db.exec(SCHEMA);
  // numbered migrations (see MIGRATIONS above)
  migrate(db);
  return db;
}

if (require.main === module && (process.argv[2] === '--clone' || process.argv[2] === '--clone-sanitized')) {
  const src = process.argv[3], dst = process.argv[4];
  if (!src || !dst) { console.error('Usage: node src/db.js ' + process.argv[2] + ' <src> <dst>'); process.exit(2); }
  if (process.argv[2] === '--clone-sanitized') cloneSanitizedDb(src, dst);
  else cloneDb(src, dst);
  process.exit(0);
}

module.exports = { open, DB_PATH, SCHEMA, SCHEMA_VERSION, IS_SANDBOX, cloneDb, cloneSanitizedDb };