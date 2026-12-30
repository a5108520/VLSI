'use strict';
// Readable snapshots of skill.db for people: CSV files written into <DATA_DIR>/snapshot/ so the data can be inspected, diffed and backed up.
// skill.db stays the only source of truth; these files are never read back. SKILL_SNAPSHOT=0 switches them off.
// Written a couple of seconds after any change (debounced) and at start-up; only files whose content changed are rewritten.
const fs = require('node:fs');
const path = require('node:path');

const RAW = ['level_scale', 'level_def', 'skill', 'subskill', 'employee', 'cycle', 'assessment_status', 'assessment', 'sub_assessment', 'target', 'change_request', 'audit_log', 'cycle_employee', 'cycle_skill', 'cycle_subskill', 'cycle_level'];
const READABLE = [
  ['people.csv', ['code', 'name', 'email', 'role', 'extra_roles', 'section', 'department', 'manager', 'exp_years', 'reviewer', 'approver', 'backup', 'active'],
    `SELECT e.code, e.name, e.email, e.role, e.extra_roles, e.section, COALESCE(e.department,'Default') department, e.manager_email manager, e.exp_years, r.email reviewer, a.email approver, b.email backup, e.active
     FROM employee e LEFT JOIN employee r ON r.id=e.reviewer_id LEFT JOIN employee a ON a.id=e.approver_id LEFT JOIN employee b ON b.id=e.backup_approver_id ORDER BY COALESCE(e.department,'Default'), e.section, e.code`],
  ['assessments.csv', ['year', 'section', 'code', 'name', 'status', 'skill', 'self', 'reviewer', 'final', 'target', 'reviewer_note', 'final_note', 'ld_plan', 'ld_actual'],
    `SELECT a.year, e.section, e.code, e.name, s.status, k.code skill, a.self_level self, a.reviewer_level reviewer, a.final_level final, a.target_level target, a.reviewer_note, a.final_note, a.ld_plan, a.ld_actual
     FROM assessment a JOIN employee e ON e.id=a.employee_id JOIN skill k ON k.id=a.skill_id
     LEFT JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year ORDER BY a.year, e.section, e.code, k.sort_order`],
  ['sub_assessments.csv', ['year', 'section', 'code', 'name', 'skill', 'subskill', 'goal', 'self', 'reviewer', 'final', 'ld_plan', 'ld_actual'],
    `SELECT x.year, e.section, e.code, e.name, k.code skill, b.name subskill, x.goal_level goal, x.self_level self, x.reviewer_level reviewer, x.final_level final, x.ld_plan, x.ld_actual
     FROM sub_assessment x JOIN employee e ON e.id=x.employee_id JOIN subskill b ON b.id=x.subskill_id JOIN skill k ON k.id=b.skill_id
     ORDER BY x.year, e.section, e.code, k.sort_order, b.id`],
  ['change_requests.csv', ['id', 'batch_id', 'year', 'code', 'name', 'field', 'old_value', 'new_value', 'reason', 'evidence', 'requester', 'awaiting', 'decision', 'decided_by', 'decision_comment', 'created_at', 'decided_at'],
    `SELECT c.id, c.batch_id, c.year, e.code, e.name, c.field, c.old_value, c.new_value, c.reason, c.evidence, r.email requester, w.email awaiting, c.decision, d.email decided_by, c.decision_comment, c.created_at, c.decided_at
     FROM change_request c JOIN employee e ON e.id=c.employee_id JOIN employee r ON r.id=c.requester_id LEFT JOIN employee w ON w.id=c.chosen_approver_id LEFT JOIN employee d ON d.id=c.decided_by ORDER BY c.id`],
];

function create(db, { dir }) {
  const enabled = process.env.SKILL_SNAPSHOT !== '0';
  const all = (s, ...p) => db.prepare(s).all(...p);
  const cell = v => {
    if (v == null) return '';
    let s = String(v);
    if (/^[=+@]|^-[^0-9.]/.test(s)) s = "'" + s;   // a spreadsheet must not run it as a formula
    return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const csv = (cols, rows) => '\ufeff' + [cols.join(',')].concat(rows.map(r => cols.map(c => cell(r[c])).join(','))).join('\n') + '\n';
  let last = null, timer = null;

  function write() {
    if (!enabled) return { enabled: false };
    const files = new Map(), counts = {};
    for (const t of RAW) {
      try {
        const cols = all('PRAGMA table_info(' + t + ')').map(c => c.name);
        const rows = all('SELECT * FROM ' + t + ' ORDER BY rowid');
        files.set('tables/' + t + '.csv', csv(cols, rows)); counts[t] = rows.length;
      } catch (e) { /* table not there: skip */ }
    }
    for (const [name, cols, sql] of READABLE) { const rows = all(sql); files.set(name, csv(cols, rows)); counts[name.replace(/\.csv$/, '')] = rows.length; }
    fs.mkdirSync(path.join(dir, 'tables'), { recursive: true });
    let written = 0, unchanged = 0;
    const put = (rel, text) => {
      const f = path.join(dir, rel); let old = null;
      try { old = fs.readFileSync(f, 'utf8'); } catch (e) { /* new file */ }
      if (old === text) { unchanged++; return false; }
      const tmp = f + '.tmp'; fs.writeFileSync(tmp, text); fs.renameSync(tmp, f); written++; return true;
    };
    for (const [rel, text] of files) put(rel, text);
    const v = (all('SELECT MAX(version) v FROM schema_version')[0] || {}).v;
    const base = { schema_version: v, rows: counts };
    let oldM = null; try { oldM = JSON.parse(fs.readFileSync(path.join(dir, 'manifest.json'), 'utf8')); delete oldM.written_at; } catch (e) { /* none yet */ }
    if (written > 0 || JSON.stringify(oldM) !== JSON.stringify(base)) fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify({ written_at: new Date().toISOString(), ...base }, null, 2) + '\n');
    last = { enabled: true, dir, writtenAt: new Date().toISOString(), written, unchanged, files: [...files.keys()].concat('manifest.json') };
    return last;
  }
  function schedule(ms) {
    if (!enabled || timer) return;
    timer = setTimeout(() => { timer = null; try { write(); } catch (e) { console.error('snapshot failed: ' + e.message); } }, ms || 2000);
    if (timer.unref) timer.unref();
  }
  return { write, schedule, dir, enabled, info: () => last };
}
module.exports = create;