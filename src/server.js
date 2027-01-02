'use strict';
// Skill dashboard API (read-only, phase 1). Node built-ins only.
// Auth is a STUB: user comes from ?as=<email> (default dept head). Replace with SSO later.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const { open } = require('./db.js');
const { rolesOf } = require('./roles.js');
const isAdmin = me => rolesOf(me).includes('Admin');
const testMode = () => process.env.SKILL_TEST_MODE === '1';
const isTestAdmin = me => testMode() && isAdmin(me);

const db = open();
const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || '127.0.0.1';
const PUB = path.join(__dirname, '..', 'public');
const nowD = () => (process.env.SKILL_NOW ? new Date(process.env.SKILL_NOW) : new Date());   // live clock (SKILL_NOW pins it for tests)
const DUE_SOON_DAYS = 3;

const stmts = new Map();
const prep = sql => { let s = stmts.get(sql); if (!s) { s = db.prepare(sql); stmts.set(sql, s); } return s; };
const all = (sql, ...p) => prep(sql).all(...p);
const one = (sql, ...p) => prep(sql).get(...p);
const mean = a => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
const r1 = v => (v == null ? null : Math.round(v * 10) / 10);
const ymdLocal = t => t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0');
const STATUSES = ['Draft', 'SelfEvaluated', 'Reviewed', 'Approved'];
const workflow = require('./workflow.js')(db, { visible });
const { HttpError } = require('./workflow.js');
const snapshot = require('./snapshot.js')(db, { dir: path.join(path.dirname(require('./db.js').DB_PATH), 'snapshot') });
const mail = require('./mail.js')(db, { dir: path.join(path.dirname(require('./db.js').DB_PATH), 'mail-dryrun') });
const notify = require('./notify.js')(db, { HttpError });
const teams = require('./teams.js')(db, { build: notify.build, events: mail.events });
const stamp = () => { const t = nowD(); return new Date(t.getTime() - t.getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' '); };
function auditLog(actor, action, object, before, after) {
  const id = Number(prep('INSERT INTO audit_log(ts,actor,action,object,before,after) VALUES (?,?,?,?,?,?)').run(
    stamp(), actor, action, object, before == null ? null : String(before), after == null ? null : String(after)).lastInsertRowid);
  prep('UPDATE audit_log SET version=? WHERE id=?').run('v' + id, id);
}
const auth = require('./auth.js')(db, { HttpError, resolveEmail, nowD, audit: auditLog });
const planning = require('./planning.js')(db, { HttpError, audit: auditLog, nowD });
const admin = require('./admin.js')(db, { HttpError, snapshot, mail, teams, auth });

// ---------- identity and visibility ----------
const GUEST = { id: -1, code: 'GUEST', name: 'Guest', email: '', role: 'Guest', roles: ['Guest'], section: null };
// Sign-in by email only (no password): this is NOT authentication.
// Only emails of the allowed domains (SKILL_EMAIL_DOMAINS, default renesas.com) that are in the employee list sign in; any other email is rejected (401). A guest exists only when the user chooses guest.
const DOMAINS = (process.env.SKILL_EMAIL_DOMAINS || 'renesas.com').split(/[\s,;]+/).filter(Boolean).map(d => d.toLowerCase().replace(/^@/, ''));
// First-admin bootstrap: emails listed in SKILL_ADMIN_EMAILS (space/comma separated) sign in as Admin even when they are not in the employee list yet.
const ADMINS = (process.env.SKILL_ADMIN_EMAILS || '').split(/[\s,;]+/).filter(Boolean).map(x => x.toLowerCase());
// "bao.phan.uj@renesas.com" -> "Bao Phan" (first two parts of the address before the @)
function displayName(email) {
  const parts = String(email).split('@')[0].split(/[._-]+/).filter(Boolean).slice(0, 2);
  return parts.map(p => p.charAt(0).toUpperCase() + p.slice(1).toLowerCase()).join(' ') || String(email);
}
function resolveEmail(rawEmail) {
  const email = String(rawEmail || '').trim().toLowerCase();
  if (!email) return { reject: 'email is required' };
  if (!email.includes('@') || !DOMAINS.includes(email.slice(email.lastIndexOf('@') + 1))) return { reject: 'only ' + DOMAINS.map(d => '@' + d).join(' / ') + ' emails can sign in; use your company email, or continue as guest' };
  const row = one('SELECT * FROM employee WHERE lower(email)=? AND active=1', email);
  // An address listed in SKILL_ADMIN_EMAILS is ALWAYS Admin, whatever its employee row says (so an Admin who changed their own role can still get back in).
  if (row) { const rr = rolesOf(row); return { user: { ...row, roles: ADMINS.includes(email) && !rr.includes('Admin') ? rr.concat('Admin') : rr } }; }   // an address in SKILL_ADMIN_EMAILS is Admin on top of its own roles
  if (ADMINS.includes(email)) return { user: { id: -2, code: 'BOOT', name: displayName(email), email, role: 'Admin', roles: ['Admin'], section: 'All' } };
  return { reject: email + ' is not in the department list; use your company email, or continue as guest' };
}
function getMe(url, req) {
  const qAs = (url.searchParams.get('as') || '').trim().toLowerCase();
  if (auth.mode() === 'email') {
    if (!qAs || qAs === 'guest') return GUEST;
    const r = resolveEmail(qAs);
    return r.reject ? { reject: r.reject } : r.user;
  }
  if (url.searchParams.has('as') && qAs && qAs !== 'guest') {
    return { reject: 'email-only ?as= sign-in is disabled; sign in with your email and password' };
  }
  const sess = auth.readSession(req);
  if (!sess) return GUEST;
  const r = resolveEmail(sess.email);
  if (r.reject) return { reject: 'session is no longer valid; please sign in again', clearCookie: true };
  return { ...r.user, mustChange: auth.mustChangeFor(sess.email) };
}
function visible(me, e) {
  const r = rolesOf(me);   // the union of everything the person's roles allow
  if (r.includes('DeptHead') || r.includes('Admin')) return true;
  return (r.includes('Engineer') && e.id === me.id)
    || (r.includes('Reviewer') && e.reviewer_id === me.id)
    || e.approver_id === me.id || e.backup_approver_id === me.id
    || (r.includes('Approver') && e.section === me.section && (e.department == null || me.department == null || e.department === me.department));
}

// ---------- data helpers ----------
const cycleOf = year => one('SELECT * FROM cycle WHERE year=?', year);
function stageDue(cy, status, goalOpen) {
  if (!cy) return null;
  if (status === 'Draft') return goalOpen && cy.goal_due ? cy.goal_due : cy.self_due;
  if (status === 'SelfEvaluated') return cy.review_due;
  if (status === 'Reviewed') return cy.final_due;
  return null;
}
function dueInfo(cy, status, goalOpen) {
  const d = stageDue(cy, status, goalOpen);
  if (!d || !cy || cy.state !== 'Open') return { overdue: false, dueSoon: false };
  const t = new Date(d + 'T23:59:59');
  const NOW = nowD(), days = (t - NOW) / 86400000;
  return { overdue: t < NOW, dueSoon: days >= 0 && days <= DUE_SOON_DAYS };
}
// Final levels exist officially only for Approved engineers.
function finalsOf(year) {
  const m = new Map();
  const rows = all(`SELECT a.employee_id id, k.code code, a.final_level lv
    FROM assessment a JOIN skill k ON k.id=a.skill_id
    JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
    WHERE a.year=? AND s.status='Approved' AND a.final_level IS NOT NULL`, year);
  for (const r of rows) { if (!m.has(r.id)) m.set(r.id, {}); m.get(r.id)[r.code] = r.lv; }
  return m;
}
function finalsOfYears(years) {
  const byYear = new Map();
  const uniq = [...new Set(years)];
  for (const y of uniq) byYear.set(y, new Map());
  if (!uniq.length) return byYear;
  const ph = uniq.map(() => '?').join(',');
  const rows = all(`SELECT a.year y, a.employee_id id, k.code code, a.final_level lv
    FROM assessment a JOIN skill k ON k.id=a.skill_id
    JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
    WHERE a.year IN (${ph}) AND s.status='Approved' AND a.final_level IS NOT NULL`, ...uniq);
  for (const r of rows) {
    const m = byYear.get(r.y);
    let obj = m.get(r.id); if (!obj) { obj = {}; m.set(r.id, obj); }
    obj[r.code] = r.lv;
  }
  return byYear;
}
function finalsOfEmployee(empId, years) {
  const byYear = new Map();
  const uniq = [...new Set(years)];
  for (const y of uniq) byYear.set(y, {});
  if (!uniq.length) return byYear;
  const ph = uniq.map(() => '?').join(',');
  const rows = all(`SELECT a.year y, k.code code, a.final_level lv
    FROM assessment a JOIN skill k ON k.id=a.skill_id
    JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
    WHERE a.employee_id=? AND a.year IN (${ph}) AND s.status='Approved' AND a.final_level IS NOT NULL`, empId, ...uniq);
  for (const r of rows) byYear.get(r.y)[r.code] = r.lv;
  return byYear;
}
function subFinalsOfEmployee(empId, years) {
  const byYear = new Map();
  const uniq = [...new Set(years)];
  for (const y of uniq) byYear.set(y, {});
  if (!uniq.length) return byYear;
  const ph = uniq.map(() => '?').join(',');
  const rows = all(`SELECT a.year y, a.subskill_id sid, a.final_level lv
    FROM sub_assessment a
    JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
    WHERE a.employee_id=? AND a.year IN (${ph}) AND s.status='Approved' AND a.final_level IS NOT NULL`, empId, ...uniq);
  for (const r of rows) byYear.get(r.y)[r.sid] = r.lv;
  return byYear;
}
const engAvg = f => (f ? mean(Object.values(f)) : null);
// ---- sub-skills (levels live in sub_assessment; skill level = weighted mean, half up) ----
function subsOfYear(year) {
  return all(`SELECT b.id, b.skill_id, k.code skill, COALESCE(cb.name,b.name) name, COALESCE(cb.share,b.share) share FROM subskill b JOIN skill k ON k.id=b.skill_id LEFT JOIN cycle_subskill cb ON cb.subskill_id=b.id AND cb.year=?
    WHERE b.active_from<=? AND (b.retired=0 OR b.id IN (SELECT subskill_id FROM sub_assessment WHERE year=?)) ORDER BY k.sort_order, b.id`, year, year, year);
}
function subsBySkill(year) { const o = {}; subsOfYear(year).forEach(b => (o[b.skill] = o[b.skill] || []).push(b)); return o; }
function subsMeta(year) { const o = {}; for (const [k, v] of Object.entries(subsBySkill(year))) o[k] = v.map(b => ({ id: b.id, name: b.name, share: b.share })); return o; }
// official sub-skill finals: approved engineers only
function subFinalsOf(year) {
  const m = new Map();
  const rows = all(`SELECT a.employee_id id, a.subskill_id sid, a.final_level lv FROM sub_assessment a
    JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
    WHERE a.year=? AND s.status='Approved' AND a.final_level IS NOT NULL`, year);
  for (const r of rows) { if (!m.has(r.id)) m.set(r.id, {}); m.get(r.id)[r.sid] = r.lv; }
  return m;
}

function makeTargetResolver(years) {
  const uniq = [...new Set(years)];
  const map = new Map();
  if (uniq.length) {
    const ph = uniq.map(() => '?').join(',');
    for (const r of all(`SELECT year, scope, skill_code, value FROM target WHERE year IN (${ph})`, ...uniq)) {
      map.set(r.year + '|' + r.scope + '|' + r.skill_code, r.value);
    }
  }
  const resolve = (year, scope, code) => {
    let v = map.get(year + '|' + scope + '|' + code);
    if (v !== undefined) return v;
    const sl = scope.lastIndexOf('/');
    if (sl > 0) {
      v = map.get(year + '|Dept:' + scope.slice(0, sl) + '|' + code);
      if (v !== undefined) return v;
    }
    v = map.get(year + '|Department|' + code);
    if (v !== undefined) return v;
    return code !== 'AVG' ? resolve(year, scope, 'AVG') : 3.5;
  };
  return resolve;
}
function targetOf(year, scope, code) {
  const r = one('SELECT value FROM target WHERE year=? AND scope=? AND skill_code=?', year, scope, code)
        || (scope.lastIndexOf('/') > 0 ? one('SELECT value FROM target WHERE year=? AND scope=? AND skill_code=?', year, 'Dept:' + scope.slice(0, scope.lastIndexOf('/')), code) : null)
        || one("SELECT value FROM target WHERE year=? AND scope='Department' AND skill_code=?", year, code);
  if (r) return r.value;
  return code !== 'AVG' ? targetOf(year, scope, 'AVG') : 3.5;
}
function skillsOf(year) {
  return all('SELECT k.id,k.code,COALESCE(cs.name,k.name) name,COALESCE(cs.weight,k.weight) weight FROM skill k LEFT JOIN cycle_skill cs ON cs.skill_id=k.id AND cs.year=? WHERE k.active_from<=? AND (k.retired_from IS NULL OR k.retired_from>?) ORDER BY k.sort_order', year, year, year);
}

// Visible engineers for a year, enriched
function loadRows(year, me, opts = {}) {
  const cy = opts.cy !== undefined ? opts.cy : cycleOf(year);
  const frozen = !!cy && cy.state === 'Closed';   // a closed year reads only its frozen people data (cycle_employee)
  const emps = (frozen ? all(`SELECT e.id, e.code, c.name, c.email, c.section, c.department, c.manager_email, c.exp_years, c.role, c.reviewer_id, c.approver_id, c.backup_approver_id, c.active, s.status, s.goal_done, s.opened, s.updated_after_review, s.updated_at
    FROM cycle_employee c JOIN employee e ON e.id=c.employee_id JOIN assessment_status s ON s.employee_id=c.employee_id AND s.year=c.year
    WHERE c.year=? AND c.role='Engineer' ORDER BY c.section, e.code`, year) : all(`SELECT e.*, s.status, s.goal_done, s.opened, s.updated_after_review, s.updated_at
    FROM employee e JOIN assessment_status s ON s.employee_id=e.id AND s.year=?
    WHERE e.role='Engineer' AND e.active=1 ORDER BY e.section, e.code`, year)).filter(e => visible(me, e) || me.role === 'Guest');
  const ass = all(`SELECT a.*, k.code skill FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.year=?`, year);
  const A = new Map();
  for (const a of ass) { if (!A.has(a.employee_id)) A.set(a.employee_id, {}); A.get(a.employee_id)[a.skill] = a; }
  const subAss = all('SELECT employee_id, subskill_id, goal_level, self_level, reviewer_level, final_level, ld_plan, ld_actual FROM sub_assessment WHERE year=?', year);
  const SA = new Map();
  for (const s of subAss) { if (!SA.has(s.employee_id)) SA.set(s.employee_id, {}); SA.get(s.employee_id)[s.subskill_id] = s; }
  const F = opts.finals || finalsOf(year), SF = opts.subFinals || subFinalsOf(year);
  const GS = new Set(all('SELECT DISTINCT employee_id id FROM sub_assessment WHERE year=? AND goal_level IS NOT NULL', year).map(r => r.id));   // people who really saved goals
  return emps.map(e => {
    const approved = e.status === 'Approved';
    const finals = approved ? (F.get(e.id) || {}) : {};
    const lv = A.get(e.id) || {};
    const gap = Object.values(lv).some(a => a.self_level != null && a.reviewer_level != null && Math.abs(a.reviewer_level - a.self_level) >= 1);
    return { ...e, approved, finals, subFinals: approved ? (SF.get(e.id) || {}) : {}, ass: lv, subAss: SA.get(e.id) || {}, avg: approved ? engAvg(finals) : null, gap, dstatus: e.status === 'Draft' ? (cy && cy.goal_due && e.goal_done === 2 ? 'GoalsReview' : cy && cy.goal_due && e.goal_done === 1 && GS.has(e.id) ? 'GoalsSet' : 'Draft') : e.status, ...dueInfo(cy, e.status, e.goal_done !== 1) };
  });
}

// ---------- endpoint builders ----------
const scaleOf = year => all('SELECT l.level, COALESCE(c.name,l.name) name, COALESCE(c.descriptor,l.descriptor) descriptor, COALESCE(c.evidence,l.evidence) evidence, COALESCE(c.color,l.color) color FROM level_scale l LEFT JOIN cycle_level c ON c.level=l.level AND c.year=? ORDER BY l.level DESC', year);
function meta(me, year) {
  const users = all(`SELECT email, name, role, extra_roles, section FROM employee
    WHERE role<>'Engineer' OR extra_roles<>'' OR code IN ('A01','B01','C01') ORDER BY CASE role WHEN 'DeptHead' THEN 0 WHEN 'Admin' THEN 1 WHEN 'Approver' THEN 2 WHEN 'Reviewer' THEN 3 ELSE 4 END, section`);
  return {
    me: { email: me.email, name: me.name, role: me.role, roles: rolesOf(me), section: me.section, mustChange: !!me.mustChange },
    authMode: auth.mode(),
    sessionDays: auth.sessionDays(),
    years: all('SELECT year,state FROM cycle ORDER BY year'),
    skills: all('SELECT code,name,weight,active_from FROM skill WHERE retired_from IS NULL ORDER BY sort_order').map(k => ({ ...k, subs: all('SELECT b.id, b.name, b.share FROM subskill b JOIN skill s ON s.id=b.skill_id WHERE s.code=? AND b.retired=0 ORDER BY b.id', k.code) })),
    scale: scaleOf(year),
    levelDefs: all("SELECT d.id, k.code skill, d.subskill_id subId, b.name sub, d.level, d.title, d.body FROM level_def d LEFT JOIN skill k ON k.id=d.skill_id LEFT JOIN subskill b ON b.id=d.subskill_id ORDER BY d.level DESC, d.sort_order, d.id").map(d => ({ skill: d.skill, subId: d.subId, sub: d.sub, level: d.level, title: d.title, body: d.body })),
    sections: all("SELECT DISTINCT section FROM employee WHERE role='Engineer' ORDER BY section").map(r => r.section),
    departments: all("SELECT DISTINCT department FROM employee WHERE role='Engineer' AND active=1 ORDER BY department").map(r => r.department),
    managers: me.role === 'Guest' ? [] : all("SELECT DISTINCT manager_email m FROM employee WHERE role='Engineer' ORDER BY m").map(r => r.m),
    now: nowD().toISOString(),
    testMode: testMode(),
    testSandbox: !!require('./db.js').IS_SANDBOX,
    placeholder: !!one("SELECT 1 x FROM employee WHERE lower(email) LIKE '%@example.com'"),
  };
}

function statusCounts(rows) {
  const c = Object.fromEntries(['Draft', 'GoalsReview', 'GoalsSet'].concat(STATUSES.slice(1)).map(s => [s, 0]));
  rows.forEach(r => c[r.dstatus || r.status]++);
  return c;
}

// Cumulative approved count by approval date (assessment_status.updated_at) and the change in approved share over the last 7 days.
// The database keeps no daily history, so this is rebuilt from the approval dates.
function approvedTrend(rows, year) {
  const ap = rows.filter(r => r.approved), cy = cycleOf(year);
  const ds = ap.map(r => (/^\d{4}-\d{2}-\d{2}/.test(r.updated_at || '') ? String(r.updated_at).slice(0, 10) : null));
  const dated = ds.filter(Boolean).sort();
  const DAY = 86400000, day = s => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)), iso = t => new Date(t).toISOString().slice(0, 10);
  const NOW = nowD(), nowS = iso(Date.UTC(NOW.getFullYear(), NOW.getMonth(), NOW.getDate()));
  const endT = day(cy && cy.state === 'Open' ? nowS : (dated.length ? dated[dated.length - 1] : nowS));
  const cnt = t => ds.filter(d => d === null || Math.min(day(d), endT) <= t).length;
  let start = Math.max(dated.length ? Math.min(day(dated[0]), endT) : endT, endT - 29 * DAY);
  start = Math.min(start, endT - DAY);
  const spark = [];
  const tot = rows.length, rowIds = new Set(rows.map(r => r.id));
  const pr = all('SELECT employee_id id, status, updated_at FROM assessment_status WHERE year=?', year - 1).filter(x => rowIds.has(x.id));
  const prevTot = pr.length;
  const prevAp = pr.filter(x => x.status === 'Approved').map(x => (/^\d{4}-\d{2}-\d{2}/.test(x.updated_at || '') ? String(x.updated_at).slice(0, 10) : null));
  const lastYear = t => { const q = new Date(t); return Date.UTC(q.getUTCFullYear() - 1, q.getUTCMonth(), q.getUTCDate()); };
  const cntP = t => prevAp.filter(d => d === null || day(d) <= lastYear(t)).length;
  for (let t = start; t <= endT; t += DAY) spark.push({ d: iso(t), n: cnt(t), pct: tot ? Math.round(cnt(t) / tot * 1000) / 10 : 0, pp: prevTot ? Math.round(cntP(t) / prevTot * 1000) / 10 : null });
  const ptsYoY = prevTot && tot ? Math.round((cnt(endT) / tot - cntP(endT) / prevTot) * 1000) / 10 : null;
  const prevYear = prevTot ? year - 1 : null;
  const total = rows.length;
  return { spark, ptsYoY, prevYear, ptsWeek: total ? Math.round((cnt(endT) - cnt(endT - 7 * DAY)) / total * 1000) / 10 : null };
}
function home(year, me, q) {
  const cy = cycleOf(year);
  const years = all('SELECT year FROM cycle WHERE year<=? ORDER BY year DESC LIMIT 12', year).map(r => r.year).reverse();   // last 12 years only
  const fYears = years.includes(year - 1) ? years : years.concat(year - 1);
  if (!fYears.includes(year)) fYears.push(year);
  const finalsByYear = finalsOfYears(fYears);
  const tRes = makeTargetResolver(fYears);
  const allRows = loadRows(year, me, { cy, finals: finalsByYear.get(year) });
  const availableDepartments = [...new Set(allRows.map(r => r.department || 'Default'))].sort();
  const dsel = q && q.get('department') && q.get('department') !== 'All' ? q.get('department') : null;   // the home page for ONE department
  const rows = dsel ? allRows.filter(r => (r.department || 'Default') === dsel) : allRows;
  const rowDepts = [...new Set(rows.map(r => r.department || 'Default'))].sort();
  const effDept = dsel || (rowDepts.length === 1 ? rowDepts[0] : null);
  const dsc = effDept && effDept !== 'Default' ? 'Dept:' + effDept : 'Department';
  const rls = rolesOf(me);
  const fullOrg = me.role === 'Guest' || rls.includes('DeptHead') || rls.includes('Admin');
  const scope = {
    mode: dsel ? 'department' : (availableDepartments.length > 1 ? 'all' : (availableDepartments.length === 1 ? 'department' : 'empty')),
    department: effDept,
    fullOrg,
  };
  const P = finalsByYear.get(year - 1) || new Map();
  const ids = new Set(rows.map(r => r.id));
  const approved = rows.filter(r => r.approved);
  const avgFinal = mean(approved.map(r => r.avg));
  const both = approved.filter(r => P.has(r.id));
  const delta = both.length ? mean(both.map(r => r.avg)) - mean(both.map(r => engAvg(P.get(r.id)))) : null;
  const trend = years.map(y => {
    const f = finalsByYear.get(y) || new Map();
    const a = [...f.entries()].filter(([id]) => ids.has(id)).map(([, v]) => engAvg(v));
    return {
      year: y,
      avg: r1(mean(a)),
      n: a.length,
      target: tRes(y, dsc, 'AVG'),
      levels: [1, 2, 3, 4, 5].map(l => a.filter(v => v != null && Math.round(v) === l).length),
    };
  });
  const skList = skillsOf(year);
  const skillTargetsFor = sc => Object.fromEntries(skList.map(k => [k.code, tRes(year, sc, k.code)]));
  const SBh = subsBySkill(year);
  const allSubs = Object.values(SBh).flat();
  const subSkillsFor = ap => Object.fromEntries(allSubs.map(b => [b.id, r1(mean(ap.map(r => r.subFinals[b.id]).filter(x => x != null)))]));
  const skills = skList.map(k => {
    const v = approved.map(r => r.finals[k.code]).filter(x => x != null);
    return { code: k.code, name: k.name, avg: r1(mean(v)), n: v.length, target: tRes(year, dsc, k.code),
      subs: (SBh[k.code] || []).map(b => { const v2 = approved.map(r => r.subFinals[b.id]).filter(x => x != null); return { id: b.id, name: b.name, avg: r1(mean(v2)), n: v2.length }; }) };
  });
  const multi = multiDept(rows);
  const sections = [...new Set(rows.map(r => secLabel(r, multi)))].map(sec => {
    const rs = rows.filter(r => secLabel(r, multi) === sec);
    const ap = rs.filter(r => r.approved);
    const sc = secScope(rs[0]);
    return { section: sec, name: rs[0].section, department: rs[0].department || 'Default', total: rs.length, status: statusCounts(rs), avg: r1(mean(ap.map(r => r.avg))), approved: ap.length, target: tRes(year, sc, 'AVG'),
      skillTargets: skillTargetsFor(sc),
      skills: Object.fromEntries(skList.map(k => [k.code, r1(mean(ap.map(r => r.finals[k.code]).filter(x => x != null)))])),
      subSkills: subSkillsFor(ap),
      levels: [1, 2, 3, 4, 5].map(l => ap.filter(r => Math.round(r.avg) === l).length) };
  });
  const department = { total: rows.length, status: statusCounts(rows), avg: r1(mean(approved.map(r => r.avg))), approved: approved.length, target: tRes(year, dsc, 'AVG'),
    skillTargets: skillTargetsFor(dsc),
    skills: Object.fromEntries(skList.map(k => [k.code, r1(mean(approved.map(r => r.finals[k.code]).filter(x => x != null)))])),
    subSkills: subSkillsFor(approved),
    levels: [1, 2, 3, 4, 5].map(l => approved.filter(r => Math.round(r.avg) === l).length) };
  const depts = [...new Set(rows.map(r => r.department || 'Default'))].sort().map(dn => {
    const rs = rows.filter(r => (r.department || 'Default') === dn), ap = rs.filter(r => r.approved);
    const sc = dn === 'Default' ? 'Department' : 'Dept:' + dn;
    return { department: dn, total: rs.length, status: statusCounts(rs), avg: r1(mean(ap.map(r => r.avg))), approved: ap.length, target: tRes(year, sc, 'AVG'),
      skillTargets: skillTargetsFor(sc),
      sections: new Set(rs.map(r => r.section)).size,
      skills: Object.fromEntries(skList.map(k => [k.code, r1(mean(ap.map(r => r.finals[k.code]).filter(x => x != null)))])),
      subSkills: subSkillsFor(ap),
      levels: [1, 2, 3, 4, 5].map(l => ap.filter(r => Math.round(r.avg) === l).length) };
  });
  const sc = statusCounts(rows);
  const stageMeta = {};
  for (const st of ['Draft', 'GoalsReview', 'GoalsSet', 'SelfEvaluated', 'Reviewed', 'Approved']) {
    const rs = rows.filter(r => (r.dstatus || r.status) === st);
    const due = !cy ? null : st === 'Draft' ? (cy.goal_due || cy.self_due || null) : st === 'GoalsReview' ? (cy.goal_due || null) : st === 'GoalsSet' ? (cy.self_due || null) : st === 'SelfEvaluated' ? (cy.review_due || null) : st === 'Reviewed' ? (cy.final_due || null) : null;
    stageMeta[st] = { count: rs.length, overdue: rs.filter(r => r.overdue).length, dueSoon: rs.filter(r => r.dueSoon).length, due };
  }
  const myRow = rows.find(r => r.id === me.id);
  const myStage = myRow ? { code: myRow.code, status: myRow.dstatus || myRow.status, overdue: myRow.overdue, dueSoon: myRow.dueSoon, due: stageDue(cy, myRow.status, myRow.goal_done !== 1) } : null;
  const pendingCR = ids.size ? all("SELECT employee_id FROM change_request WHERE decision='Pending'").filter(r => ids.has(r.employee_id)).length : 0;
  return {
    year,
    availableDepartments,
    selectedDepartment: dsel || 'All',
    scope,
    cycle: cy ? { state: cy.state, goalDue: cy.goal_due || null, selfDue: cy.self_due || null, reviewDue: cy.review_due || null, finalDue: cy.final_due || null } : null,
    stageMeta,
    myStage,
    pendingCR,
    kpi: {
      engineers: rows.length, sections: sections.length, departments: depts.length,
      avgFinal: r1(avgFinal), delta: r1(delta), target: tRes(year, dsc, 'AVG'),
      selfDone: rows.filter(r => r.status !== 'Draft').length,
      reviewDone: rows.filter(r => STATUSES.indexOf(r.status) >= 2).length,
      approved: approved.length,
      overdue: rows.filter(r => r.overdue).length,
      dueSoon: rows.filter(r => r.dueSoon).length,
    },
    statusCounts: sc, trend, skills, sections, department, departments: depts, ...approvedTrend(rows, year),
    levelDist: [1, 2, 3, 4, 5].map(l => ({ level: l, engineers: approved.filter(r => Math.round(r.avg) === l).length })),
  };
}

// With more than one department the same section name can exist twice: group by "Department/Section" then. One department: the plain section name, as before.
const multiDept = rows => new Set(rows.map(r => r.department || 'Default')).size > 1;
// Target scope of a section: plain name in the Default department, "Department/Section" elsewhere (a section name has no "/").
const secScope = r => (!r.department || r.department === 'Default' ? r.section : r.department + '/' + r.section);
const secLabel = (r, multi) => (multi ? (r.department || 'Default') + '/' + r.section : r.section);

// Manager of a section = its Approver (open year: the live record, closed year: the frozen row). Without one: the most common manager among its engineers.
function sectionManagersMap(year, cy) {
  const closed = !!cy && cy.state === 'Closed';
  const rows = closed
    ? all("SELECT department, section, email FROM cycle_employee WHERE year=? AND (role='Approver' OR instr(',' || extra_roles || ',', ',Approver,')>0) AND active=1 ORDER BY employee_id", year)
    : all("SELECT department, section, email FROM employee WHERE active=1 AND (role='Approver' OR instr(',' || extra_roles || ',', ',Approver,')>0) ORDER BY id");
  const m = new Map();
  for (const r of rows) {
    const k = (r.department || 'Default') + '|' + r.section;
    if (!m.has(k) && r.email) m.set(k, r.email);
  }
  return m;
}
function sectionMgrFromMap(mgrMap, section, rs) {
  const dept = (rs.find(r => r.department) || {}).department || 'Default';
  const hit = mgrMap.get(dept + '|' + section);
  if (hit) return hit;
  const n = new Map();
  for (const r of rs) if (r.manager_email) n.set(r.manager_email, (n.get(r.manager_email) || 0) + 1);
  let best = null, c = 0;
  for (const [m, k] of n) if (k > c) { best = m; c = k; }
  return best;
}

function sectionTable(year, me) {
  const cy = cycleOf(year);
  const rows = loadRows(year, me, { cy });
  const tRes = makeTargetResolver([year]);
  const mgrMap = me.role !== 'Guest' ? sectionManagersMap(year, cy) : null;
  const mk = (label, rs, scope) => {
    const ap = rs.filter(r => r.approved);
    return {
      section: label, name: rs[0] ? rs[0].section : label, department: label !== 'ALL' && rs[0] ? rs[0].department || 'Default' : null, manager: me.role !== 'Guest' && label !== 'ALL' ? sectionMgrFromMap(mgrMap, rs[0] ? rs[0].section : label, rs) : null, total: rs.length, approved: ap.length,
      progress: rs.length ? ap.length / rs.length : 0,
      inReview: rs.filter(r => ['SelfEvaluated', 'Reviewed'].includes(r.status)).length,
      draft: rs.filter(r => r.status === 'Draft').length,
      overdue: rs.filter(r => r.overdue).length,
      gaps: rs.filter(r => r.gap).length,
      toReviewNew: rs.filter(r => r.status === 'SelfEvaluated' && !r.opened).length,
      toReviewUpdated: rs.filter(r => r.updated_after_review).length,
      avg: r1(mean(ap.map(r => r.avg))), target: tRes(year, scope, 'AVG'),
    };
  };
  const multi = multiDept(rows);
  const secs = [...new Set(rows.map(r => secLabel(r, multi)))].sort();
  const depts = [...new Set(rows.map(r => r.department || 'Default'))].sort().map(dn => {
    const drs = rows.filter(r => (r.department || 'Default') === dn);
    return { ...mk(dn, drs, dn === 'Default' ? 'Department' : 'Dept:' + dn), department: dn, name: null, manager: null };
  });
  return { year, total: mk('ALL', rows, 'Department'), departments: depts, sections: secs.map(s => { const rs = rows.filter(r => secLabel(r, multi) === s); return mk(s, rs, secScope(rs[0])); }) };
}

function skillTable(year, me, q) {
  const cy = cycleOf(year);
  let rows = loadRows(year, me, { cy }).filter(r => r.approved);
  if (q && q.get('section') && q.get('section') !== 'All') rows = rows.filter(r => r.section === q.get('section'));
  if (q && q.get('department') && q.get('department') !== 'All') rows = rows.filter(r => (r.department || 'Default') === q.get('department'));
  if (q && q.get('manager') && q.get('manager') !== 'All' && me.role !== 'Guest') rows = rows.filter(r => r.manager_email === q.get('manager'));
  const P = finalsOf(year - 1);
  const SB = subsBySkill(year), PS = subFinalsOf(year - 1);
  const tRes = makeTargetResolver([year]);
  const substats = (rs, bid, code) => {
    const cur = [], c2 = [], p2 = [], mix = [0, 0, 0, 0, 0];
    for (const r of rs) {
      const v = r.subFinals[bid]; if (v == null) continue;
      cur.push(v); mix[v - 1]++;
      const p = (PS.get(r.id) || {})[bid];
      if (p != null) { c2.push(v); p2.push(p); }
    }
    const avg = mean(cur), t = tRes(year, 'Department', code);
    return { avg: r1(avg), n: cur.length, delta: c2.length ? r1(mean(c2) - mean(p2)) : null, vsTarget: avg == null ? null : r1(avg - t), target: t, mix, low: cur.filter(v => v <= 2).length };
  };
  const stats = (rs, code, scope) => {
    const cur = [], c2 = [], p2 = [], mix = [0, 0, 0, 0, 0];
    for (const r of rs) {
      const v = r.finals[code]; if (v == null) continue;
      cur.push(v); mix[v - 1]++;
      const p = (P.get(r.id) || {})[code];
      if (p != null) { c2.push(v); p2.push(p); }
    }
    const avg = mean(cur), t = tRes(year, scope, code);
    return { avg: r1(avg), n: cur.length, delta: c2.length ? r1(mean(c2) - mean(p2)) : null,
             vsTarget: avg == null ? null : r1(avg - t), target: t, mix, low: cur.filter(v => v <= 2).length };
  };
  const secs = [...new Set(rows.map(r => r.section))].sort();
  return {
    year,
    skills: skillsOf(year).map(k => ({
      code: k.code, name: k.name, ...stats(rows, k.code, 'Department'), subs: (SB[k.code] || []).map(b => ({ id: b.id, name: b.name, ...substats(rows, b.id, k.code) })),
      sections: secs.map(s => ({ section: s, ...stats(rows.filter(r => r.section === s), k.code, s) })),
    })),
  };
}

function engineerRow(year, r, codes, me, cy) {
  if (cy === undefined) cy = cycleOf(year);
  // L&D shown in lists: the skill with the largest gap to its target
  let best = null;
  for (const c of codes) {
    const a = r.ass[c]; if (!a || r.finals[c] == null || a.target_level == null) continue;
    const d = a.target_level - r.finals[c];
    if (!best || d > best.d) best = { d, a, c };
  }
  // no gap to show: the first skill that has an L&D text, else the first skill, so the cell can still be edited (Admin direct edit, or a proposal)
  const ld = best ? { a: best.a, c: best.c } : (() => { const c = codes.find(k => r.ass[k] && (r.ass[k].ld_plan || r.ass[k].ld_actual)) || codes[0] || null; return { a: c ? r.ass[c] || null : null, c }; })();
  const goals = {};
  for (const c of codes) { const a = r.ass[c]; if (a && a.target_level != null) goals[c] = a.target_level; }
  const subGoals = {};
  for (const [sid, s] of Object.entries(r.subAss || {})) { if (s.goal_level != null) subGoals[sid] = s.goal_level; }
  let provisional = null;
  if (!r.approved) {
    const hideRev = !!(me && me.id === r.id && !r.approved && !isAdmin(me));
    const hasSr = r.status === 'SelfEvaluated' || r.status === 'Reviewed';
    const allowRev = r.status === 'Reviewed' && !hideRev;
    const pLevels = {}, pSubLevels = {};
    let hasDraftFinal = false;
    for (const c of codes) {
      const a = r.ass[c]; if (!a) continue;
      let v = null;
      if (!hideRev && a.final_level != null) { v = a.final_level; hasDraftFinal = true; }
      else if (allowRev && a.reviewer_level != null) v = a.reviewer_level;
      else if (hasSr && a.self_level != null) v = a.self_level;
      if (v != null) pLevels[c] = v;
    }
    for (const [sid, s] of Object.entries(r.subAss || {})) {
      let v = null;
      if (!hideRev && s.final_level != null) { v = s.final_level; hasDraftFinal = true; }
      else if (allowRev && s.reviewer_level != null) v = s.reviewer_level;
      else if (hasSr && s.self_level != null) v = s.self_level;
      if (v != null) pSubLevels[sid] = v;
    }
    if (Object.keys(pLevels).length || Object.keys(pSubLevels).length) {
      const pStage = allowRev ? 'reviewer' : (hasDraftFinal ? 'draft_final' : 'self');
      provisional = { stage: pStage, levels: pLevels, subLevels: pSubLevels, avg: r1(mean(Object.values(pLevels))) };
    }
  }
  const ldBySkill = {};
  for (const c of codes) {
    const a = r.ass[c];
    if (a && ((a.ld_plan && String(a.ld_plan).trim()) || (a.ld_actual && String(a.ld_actual).trim()))) {
      ldBySkill[c] = { plan: a.ld_plan || '', actual: a.ld_actual || '' };
    }
  }
  const subLd = {};
  for (const [sid, s] of Object.entries(r.subAss || {})) {
    if ((s.ld_plan && String(s.ld_plan).trim()) || (s.ld_actual && String(s.ld_actual).trim())) {
      subLd[sid] = { plan: s.ld_plan || '', actual: s.ld_actual || '' };
    }
  }
  let adminLevels;
  if (isAdmin(me)) {
    const self = {}, selfSub = {}, reviewer = {}, reviewerSub = {}, final = {}, finalSub = {};
    for (const c of codes) {
      const a = r.ass[c]; if (!a) continue;
      if (a.self_level != null) self[c] = a.self_level;
      if (a.reviewer_level != null) reviewer[c] = a.reviewer_level;
      if (a.final_level != null) final[c] = a.final_level;
    }
    for (const [sid, s] of Object.entries(r.subAss || {})) {
      if (s.self_level != null) selfSub[sid] = s.self_level;
      if (s.reviewer_level != null) reviewerSub[sid] = s.reviewer_level;
      if (s.final_level != null) finalSub[sid] = s.final_level;
    }
    adminLevels = { self, selfSub, reviewer, reviewerSub, final, finalSub };
  }
  return {
    code: r.code, name: r.name, email: r.email, section: r.section, department: r.department || 'Default', manager: r.manager_email, exp: r.exp_years,
    status: r.status, dstatus: r.dstatus, goalStage: r.goal_done === 0 && r.status === 'Draft' && !!(cy && cy.goal_due), avg: r1(r.avg), levels: r.finals, subLevels: r.subFinals, goals, subGoals, provisional, ldBySkill, subLd, gap: r.gap, overdue: r.overdue, dueSoon: r.dueSoon, due: (r.overdue || r.dueSoon) ? stageDue(cy, r.status, r.goal_done !== 1) : null,
    ldPlan: ld.a ? ld.a.ld_plan : null, ldActual: ld.a ? ld.a.ld_actual : null, ldSkill: ld.c,
    ...(adminLevels ? { adminLevels } : {}),
  };
}
function engineers(year, me, q) {
  const cy = cycleOf(year);
  const codes = skillsOf(year).map(k => k.code);
  let rows = loadRows(year, me, { cy });
  if (q.get('section') && q.get('section') !== 'All') rows = rows.filter(r => r.section === q.get('section'));
  if (q.get('department') && q.get('department') !== 'All') rows = rows.filter(r => (r.department || 'Default') === q.get('department'));
  if (q.get('manager') && q.get('manager') !== 'All') rows = rows.filter(r => r.manager_email === q.get('manager'));
  if (q.get('status') && q.get('status') !== 'All') rows = rows.filter(r => (r.dstatus || r.status) === q.get('status'));
  if (q.get('expMin')) rows = rows.filter(r => (r.exp_years || 0) >= Number(q.get('expMin')));
  if (q.get('lte')) rows = rows.filter(r => Object.values(r.finals).some(v => v <= Number(q.get('lte'))));
  return { year, skills: codes, subs: subsMeta(year), engineers: rows.map(r => engineerRow(year, r, codes, me, cy)) };
}

function heatmap(year, me) {
  const cy = cycleOf(year);
  const codes = skillsOf(year).map(k => k.code);
  const rows = loadRows(year, me, { cy });
  const prevRows = loadRows(year - 1, me);
  const prevById = new Map(prevRows.filter(r => r.approved).map(r => [r.id, r]));
  const SBM = subsBySkill(year);
  const tRes = makeTargetResolver([year]);
  const targetsFor = sc => Object.fromEntries(codes.map(c => [c, tRes(year, sc, c)]));
  const mgrMap = me.role !== 'Guest' ? sectionManagersMap(year, cy) : null;
  const avgBy = rs => {
    const ap = rs.filter(r => r.approved);
    const pr = rs.map(r => prevById.get(r.id)).filter(Boolean);
    const sk = {}, psk = {};
    codes.forEach(c => {
      sk[c] = r1(mean(ap.map(r => r.finals[c]).filter(x => x != null)));
      psk[c] = r1(mean(pr.map(r => r.finals[c]).filter(x => x != null)));
    });
    const sb = {}, psb = {};
    Object.values(SBM).flat().forEach(b => {
      sb[b.id] = r1(mean(ap.map(r => r.subFinals[b.id]).filter(x => x != null)));
      psb[b.id] = r1(mean(pr.map(r => r.subFinals[b.id]).filter(x => x != null)));
    });
    return { total: rs.length, approved: ap.length, avg: r1(mean(ap.map(r => r.avg))), skills: sk, subs: sb, prevSkills: psk, prevSubs: psb };
  };
  const order = r => (r.approved ? 0 : 1) * 10 + (4 - STATUSES.indexOf(r.status)); // approved first, then by status
  const multi = multiDept(rows);
  const deptNames = [...new Set(rows.map(r => r.department || 'Default'))].sort();
  const dsc = deptNames.length === 1 && deptNames[0] !== 'Default' ? 'Dept:' + deptNames[0] : 'Department';
  const secs = [...new Set(rows.map(r => secLabel(r, multi)))].sort();
  const withPrev = r => {
    const er = engineerRow(year, r, codes, me, cy);
    const pr = prevById.get(r.id);
    if (pr) { er.prevLevels = pr.finals; er.prevSubLevels = pr.subFinals; }
    return er;
  };
  return {
    year, prevYear: year - 1, skills: codes, subs: subsMeta(year), targets: targetsFor(dsc),
    department: { ...avgBy(rows), skillTargets: targetsFor(dsc) },
    departments: deptNames.map(dn => {
      const sc = dn === 'Default' ? 'Department' : 'Dept:' + dn;
      return { department: dn, ...avgBy(rows.filter(r => (r.department || 'Default') === dn)), skillTargets: targetsFor(sc) };
    }),
    sections: secs.map(s => {
      const rs = rows.filter(r => secLabel(r, multi) === s);
      const sc = secScope(rs[0]);
      return { section: s, name: rs[0].section, department: rs[0].department || 'Default', manager: me.role !== 'Guest' ? sectionMgrFromMap(mgrMap, rs[0].section, rs) : null, ...avgBy(rs), skillTargets: targetsFor(sc),
        engineers: [...rs].sort((a, b) => order(a) - order(b) || a.code.localeCompare(b.code)).map(withPrev) };
    }),
  };
}

// The person as recorded for a year: a closed year uses the frozen copy (cycle_employee), the open year the live record.
function empAt(code, year) {
  const e = one("SELECT * FROM employee WHERE code=? AND role='Engineer'", code);
  if (!e) return null;
  const cy = cycleOf(year);
  if (cy && cy.state === 'Closed') {
    const c = one('SELECT * FROM cycle_employee WHERE year=? AND employee_id=?', year, e.id);
    if (!c) return null;
    return { ...e, name: c.name, email: c.email, section: c.section, department: c.department, manager_email: c.manager_email, exp_years: c.exp_years, reviewer_id: c.reviewer_id, approver_id: c.approver_id, backup_approver_id: c.backup_approver_id, active: c.active };
  }
  return e;
}
function engineerDetail(code, year, me) {
  const cy = cycleOf(year);
  const e0 = empAt(code, year);
  if (!e0) return null;
  const st0 = one('SELECT status, goal_done FROM assessment_status WHERE employee_id=? AND year=?', e0.id, year);
  const e = { ...e0, status: st0 ? st0.status : null, goal_done: st0 ? st0.goal_done : 1 };
  if (!visible(me, e)) return null;
  const approved = e.status === 'Approved';
  const skills = skillsOf(year);
  const ass = all('SELECT a.*, k.code skill FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=? AND a.year=?', e.id, year);
  const A = Object.fromEntries(ass.map(a => [a.skill, a]));
  const years = all('SELECT year FROM cycle WHERE year<=? ORDER BY year DESC LIMIT 5', year).map(r => r.year).reverse();
  const byYear = finalsOfEmployee(e.id, years);
  const ownUnapproved = me.id === e.id && !approved && !isAdmin(me);   // engineers do not see reviewer levels or notes before approval (same rule as the form)
  const rows = skills.map(k => {
    const a = A[k.code] || {};
    const fin = approved ? a.final_level ?? null : null;
    const draftFinal = !approved && !ownUnapproved ? (a.final_level ?? null) : null;
    return { code: k.code, name: k.name, self: a.self_level ?? null, reviewer: ownUnapproved ? null : (a.reviewer_level ?? null), final: fin, draftFinal,
      gap: !ownUnapproved && a.self_level != null && a.reviewer_level != null ? a.reviewer_level - a.self_level : null,
      target: a.target_level ?? null, byYear: years.map(y => (byYear.get(y) || {})[k.code] ?? null),
      selfNote: a.self_note || '', reviewerNote: ownUnapproved ? '' : (a.reviewer_note || ''), finalNote: approved ? (a.final_note || '') : '',
      ldPlan: a.ld_plan ?? null, ldActual: a.ld_actual ?? null };
  });
  const SBd = subsBySkill(year);
  const SA = Object.fromEntries(all('SELECT * FROM sub_assessment WHERE employee_id=? AND year=?', e.id, year).map(x => [x.subskill_id, x]));
  const SBY = subFinalsOfEmployee(e.id, years);
  rows.forEach(r => {
    r.subs = (SBd[r.code] || []).map(b => { const x = SA[b.id] || {};
      return { id: b.id, name: b.name, share: b.share, goal: x.goal_level ?? null, self: x.self_level ?? null, reviewer: ownUnapproved ? null : x.reviewer_level ?? null,
        final: approved ? x.final_level ?? null : null, draftFinal: !approved && !ownUnapproved ? (x.final_level ?? null) : null, ldPlan: x.ld_plan || '', ldActual: x.ld_actual || '', byYear: years.map(y => (SBY.get(y) || {})[b.id] ?? null) }; });
  });
  const fin = rows.map(r => r.final).filter(x => x != null);
  const revRow = me.role !== 'Guest' && e.reviewer_id != null ? one('SELECT name FROM employee WHERE id=?', e.reviewer_id) : null;
  const appRow = me.role !== 'Guest' && e.approver_id != null ? one('SELECT name FROM employee WHERE id=?', e.approver_id) : null;
  const goalDue = !!(cy && cy.goal_due);
  return { year, years, engineer: { code: e.code, name: e.name, email: e.email, section: e.section, department: e.department || 'Default', manager: e.manager_email, reviewer: revRow ? revRow.name : null, approver: appRow ? appRow.name : null, exp: e.exp_years, status: e.status, dstatus: e.status === 'Draft' ? (goalDue && e.goal_done === 2 ? 'GoalsReview' : goalDue && e.goal_done === 1 && !!one('SELECT 1 x FROM sub_assessment WHERE employee_id=? AND year=? AND goal_level IS NOT NULL', e.id, year) ? 'GoalsSet' : 'Draft') : e.status, goalStage: e.status === 'Draft' && e.goal_done === 0 && goalDue },
    avg: r1(mean(fin)), skills: rows };
}

function history(code, year, me) {
  const e = empAt(code, year);
  if (!e || !visible(me, e)) return null;
  const years = all('SELECT year FROM cycle WHERE year<=? ORDER BY year', year).map(r => r.year);
  const F = finalsOfEmployee(e.id, years);
  const skills = all('SELECT k.code, COALESCE(cs.name,k.name) name FROM skill k LEFT JOIN cycle_skill cs ON cs.skill_id=k.id AND cs.year=? WHERE k.active_from<=? ORDER BY k.sort_order', year, year);
  const LDH = {}; all('SELECT a.year y, k.code c, a.ld_plan lp, a.ld_actual la FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.employee_id=?', e.id).forEach(r => { if ((r.lp && r.lp.trim()) || (r.la && r.la.trim())) LDH[r.c + '|' + r.y] = { plan: r.lp || '', actual: r.la || '' }; });
  const rows = skills.map(k => {
    const v = years.map(y => (F.get(y) || {})[k.code] ?? null);
    const nz = v.filter(x => x != null);
    return { code: k.code, name: k.name, values: v, ld: years.map(y => LDH[k.code + '|' + y] || null), change: nz.length > 1 ? nz[nz.length - 1] - nz[nz.length - 2] : null };
  });
  const SBH = subsBySkill(year);
  const SFH = subFinalsOfEmployee(e.id, years);
  rows.forEach(r => { r.subs = (SBH[r.code] || []).map(b => { const v = years.map(y => (SFH.get(y) || {})[b.id] ?? null), nz = v.filter(x => x != null);
    return { id: b.id, name: b.name, values: v, change: nz.length > 1 ? nz[nz.length - 1] - nz[nz.length - 2] : null }; }); });
  const avgs = years.map(y => { const fy = F.get(y) || {}; return r1(engAvg(Object.keys(fy).length ? fy : null)); });
  const na = avgs.filter(x => x != null);
  return { engineer: { code: e.code, name: e.name, section: e.section, department: e.department || 'Default' }, years, skills: rows, avg: avgs,
    avgChange: na.length > 1 ? r1(na[na.length - 1] - na[na.length - 2]) : null };
}

// ---------- HTTP ----------
const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon' };
const wantsGzip = req => !!(req && /\bgzip\b/i.test(req.headers['accept-encoding'] || ''));
const send = (res, code, body, type = 'application/json', req = null, extraHeaders = null) => {
  const raw = Buffer.isBuffer(body) ? body : Buffer.from(typeof body === 'string' ? body : JSON.stringify(body));
  const hdrs = { 'Content-Type': type, 'Cache-Control': 'no-store' };
  if (extraHeaders) Object.assign(hdrs, extraHeaders);
  if (raw.length >= 1024 && wantsGzip(req)) {
    const gz = zlib.gzipSync(raw, { level: 6 });
    hdrs['Content-Encoding'] = 'gzip';
    hdrs['Vary'] = 'Accept-Encoding';
    res.writeHead(code, hdrs);
    return res.end(gz);
  }
  res.writeHead(code, hdrs);
  res.end(raw);
};
function sendCached(req, res, entry, type = 'application/json') {
  const hdrs = { 'Content-Type': type, 'Cache-Control': 'no-store' };
  if (entry.raw.length >= 1024 && wantsGzip(req)) {
    if (!entry.gz) entry.gz = zlib.gzipSync(entry.raw, { level: 6 });
    hdrs['Content-Encoding'] = 'gzip';
    hdrs['Vary'] = 'Accept-Encoding';
    res.writeHead(200, hdrs);
    return res.end(entry.gz);
  }
  res.writeHead(200, hdrs);
  res.end(entry.raw);
}

// Opaque value that changes whenever skill.db changes (also from another process on the same DATA_DIR). Used by the browser to refresh and to key apiCache.
let verTick = 0, localVer = 0, statCache = { at: 0, val: 'x' }, lastCacheVer = '';
const apiCache = new Map();
const staticCache = new Map();
const MAX_API_CACHE = 80;
function bumpVer() { localVer++; statCache.at = 0; apiCache.clear(); }
function dataVersion() {
  const now = Date.now();
  if (process.env.SKILL_TEST_TICK || now - statCache.at >= 250) {
    try { const st = fs.statSync(require('./db.js').DB_PATH); statCache = { at: now, val: st.mtimeMs + '-' + st.size }; } catch (e) { statCache = { at: now, val: 'x' }; }
  }
  let s = statCache.val + '-' + localVer;
  if (process.env.SKILL_TEST_TICK) s += '-' + (++verTick);   // test only: every call looks like a change
  return s;
}
function cacheGet(key, ver) {
  if (ver !== lastCacheVer) { apiCache.clear(); lastCacheVer = ver; return null; }
  return apiCache.get(key) || null;
}
function cacheSet(key, ver, obj) {
  if (ver !== lastCacheVer) { apiCache.clear(); lastCacheVer = ver; }
  if (apiCache.size >= MAX_API_CACHE) { const first = apiCache.keys().next().value; if (first !== undefined) apiCache.delete(first); }
  const entry = { obj, raw: Buffer.from(JSON.stringify(obj)), gz: null };
  apiCache.set(key, entry);
  return entry;
}
const CACHEABLE_READ = p => p === '/api/home' || p === '/api/sections' || p === '/api/skills' || p === '/api/heatmap' || p === '/api/engineers' || p === '/api/notifications' || p.startsWith('/api/engineer/') || p.startsWith('/api/history/');

function api(url, res, method = 'GET', body = null, req = null) {
  const p = url.pathname;
  if (p.startsWith('/api/auth/')) {
    try {
      const meForAuth = p === '/api/auth/change-password' ? getMe(url, req) : null;
      const out = auth.handle(method, p, body, req, meForAuth);
      if (out === undefined) return send(res, 404, { error: 'not found' });
      if (p === '/api/auth/change-password' || p === '/api/auth/setup') bumpVer();
      const hdrs = out.setCookie ? { 'Set-Cookie': out.setCookie } : null;
      return send(res, 200, out.body, 'application/json', req, hdrs);
    } catch (e) {
      if (e instanceof HttpError) return send(res, e.code, { error: e.message });
      throw e;
    }
  }
  const me = getMe(url, req);
  if (!me || me.reject) {
    const hdrs = me && me.clearCookie ? { 'Set-Cookie': auth.clearCookieHeader(req) } : null;
    return send(res, 401, { error: me ? me.reject : 'unknown email' }, 'application/json', req, hdrs);
  }
  if (me.mustChange && p !== '/api/meta') return send(res, 403, { error: 'password change required before continuing', mustChange: true });
  if (me.role === 'Guest' && !['/api/meta', '/api/home', '/api/sections', '/api/skills'].includes(p)) return send(res, 403, { error: 'sign in with your email to see this' });
  const q = url.searchParams;
  const latest = one("SELECT year FROM cycle WHERE state='Open' ORDER BY year DESC LIMIT 1") || one("SELECT MAX(year) year FROM cycle WHERE state<>'Planned'") || one('SELECT MAX(year) year FROM cycle');
  const year = Number(q.get('year')) || (latest && latest.year) || nowD().getFullYear();
  const meKey = (me.id < 0 ? me.email : me.id) + ':' + (isAdmin(me) ? 'adm' : me.role);
  if (method === 'GET' && p === '/api/notifications') {
    const ver = dataVersion();
    const ck = ver + '|' + ymdLocal(nowD()) + '|/api/notifications|' + year + '|' + meKey + '|';
    const hit = cacheGet(ck, ver);
    if (hit) return sendCached(req, res, hit);
    try {
      const w = notify.handle(method, p, q, body, me, year);
      if (w === undefined) return send(res, 404, { error: 'not found' });
      return sendCached(req, res, cacheSet(ck, ver, w));
    } catch (e) {
      if (e instanceof HttpError) return send(res, e.code, { error: e.message });
      throw e;
    }
  }
  if (method !== 'GET' || /^\/api\/(form|change-requests|cell-info|audit|admin|notifications|my-targets|my-team|planning)/.test(p)) {
    try {
      let w = workflow.handle(method, p, q, body, me, year);
      if (w === undefined) w = admin.handle(method, p, q, body, me, year);
      if (w === undefined) w = planning.handle(method, p, q, body, me, year);
      if (w === undefined) w = notify.handle(method, p, q, body, me, year);
      if (w === undefined) return send(res, 404, { error: 'not found' });
      if (method !== 'GET') { bumpVer(); snapshot.schedule(); mail.schedule(); teams.schedule(); }
      else if (p.startsWith('/api/form/')) bumpVer();
      return send(res, 200, w, 'application/json', req);
    } catch (e) {
      if (e instanceof HttpError) return send(res, e.code, { error: e.message });
      throw e;
    }
  }
  if (p === '/api/meta') {
    const ver = dataVersion();
    const ck = ver + '|meta|' + year + '|' + meKey + ':' + (me.mustChange ? 1 : 0);
    const hit = cacheGet(ck, ver);
    const base = hit ? hit.obj : cacheSet(ck, ver, meta(me, year)).obj;
    return send(res, 200, { ...base, now: nowD().toISOString() }, 'application/json', req);
  }
  if (CACHEABLE_READ(p)) {
    const ver = dataVersion();
    const ck = ver + '|' + ymdLocal(nowD()) + '|' + p + '|' + year + '|' + meKey + '|' + q.toString();
    const hit = cacheGet(ck, ver);
    if (hit) return sendCached(req, res, hit);
    let out;
    if (p === '/api/home') out = home(year, me, q);
    else if (p === '/api/sections') out = sectionTable(year, me);
    else if (p === '/api/skills') out = skillTable(year, me, q);
    else if (p === '/api/engineers') out = engineers(year, me, q);
    else if (p === '/api/heatmap') out = heatmap(year, me);
    else if (p.startsWith('/api/engineer/')) out = engineerDetail(decodeURIComponent(p.slice(14)), year, me);
    else if (p.startsWith('/api/history/')) out = history(decodeURIComponent(p.slice(13)), year, me);
    if (out == null) return send(res, 404, { error: 'not found or not permitted' });
    return sendCached(req, res, cacheSet(ck, ver, out));
  }
  return send(res, 404, { error: 'not found' });
}
// Mail pull agent (SKILL_MAIL=agent): protected by a secret token (Authorization: Bearer), NOT by the email sign-in.
function mailAgentRoute(req, res, url) {
  const tok = mail.token();
  if (mail.mode() !== 'agent') return send(res, 409, { error: 'SKILL_MAIL is not agent' });
  if (!tok) return send(res, 503, { error: 'no agent token configured (SKILL_MAIL_TOKEN or SKILL_MAIL_TOKEN_FILE)' });
  const a = Buffer.from(String(req.headers.authorization || '').replace(/^Bearer\s+/i, '')), b = Buffer.from(tok);
  if (a.length !== b.length || !require('node:crypto').timingSafeEqual(a, b)) return send(res, 401, { error: 'bad token' });
  if (req.method === 'GET' && url.pathname === '/api/mail/pending') return send(res, 200, mail.pending(url.searchParams.get('limit')));
  if (req.method === 'GET' && url.pathname === '/api/mail/next') {   // ONE mail as plain text for tools/mail_agent.csh (curl + sendmail, no JSON parsing); not consumed until reported
    const m = mail.pending(1).mails[0];
    if (!m) { res.writeHead(204, { 'Cache-Control': 'no-store' }); return res.end(); }
    res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store', 'X-Mail-Id': String(m.id), 'X-Mail-To': m.to });
    return res.end(m.raw);
  }
  if (req.method === 'POST' && url.pathname === '/api/mail/result') {
    if (!String(req.headers['content-type'] || '').startsWith('application/json')) return send(res, 415, { error: 'content-type must be application/json' });
    let raw = '', big = false;
    req.on('data', c => { raw += c; if (raw.length > 200000) { big = true; req.destroy(); } });
    req.on('end', () => {
      if (big) return;
      let body;
      try { body = raw ? JSON.parse(raw) : {}; } catch (e) { return send(res, 400, { error: 'invalid JSON' }); }
      try { send(res, 200, mail.result(body.results)); } catch (e) { console.error(e); send(res, 500, { error: String(e.message || e) }); }
    });
    return;
  }
  send(res, 404, { error: 'not found' });
}
// Teams agent (SKILL_TEAMS=agent): same secret token as the mail agent (Authorization: Bearer), NOT the email sign-in.
function teamsAgentRoute(req, res, url) {
  const tok = mail.token();
  if (teams.mode() !== 'agent') return send(res, 409, { error: 'SKILL_TEAMS is not agent' });
  if (!tok) return send(res, 503, { error: 'no agent token configured (SKILL_MAIL_TOKEN or SKILL_MAIL_TOKEN_FILE)' });
  const a = Buffer.from(String(req.headers.authorization || '').replace(/^Bearer\s+/i, '')), b = Buffer.from(tok);
  if (a.length !== b.length || !require('node:crypto').timingSafeEqual(a, b)) return send(res, 401, { error: 'bad token' });
  if (req.method === 'GET' && url.pathname === '/api/teams/next') {   // ONE card as JSON, not consumed until reported; 204 when nothing is queued
    const m = teams.next();
    if (!m) { res.writeHead(204, { 'Cache-Control': 'no-store' }); return res.end(); }
    const hh = { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', 'X-Teams-Id': String(m.id), 'X-Teams-To': m.to_email };
    if (m.hook) hh['X-Teams-Hook'] = m.hook;   // the personal webhook link set by Admin (secret, only for the token holder)
    res.writeHead(200, hh);
    return res.end(m.card);
  }
  if (req.method === 'POST' && url.pathname === '/api/teams/result') {
    if (!String(req.headers['content-type'] || '').startsWith('application/json')) return send(res, 415, { error: 'content-type must be application/json' });
    let raw = '', big = false;
    req.on('data', c => { raw += c; if (raw.length > 200000) { big = true; req.destroy(); } });
    req.on('end', () => {
      if (big) return;
      let body;
      try { body = raw ? JSON.parse(raw) : {}; } catch (e) { return send(res, 400, { error: 'invalid JSON' }); }
      try { send(res, 200, teams.result(body.results)); } catch (e) { console.error(e); send(res, 500, { error: String(e.message || e) }); }
    });
    return;
  }
  send(res, 404, { error: 'not found' });
}
const server = http.createServer((req, res) => {
  try {
    const url = new URL(req.url, 'http://localhost');
    if (req.method === 'GET' && url.pathname === '/api/version') return send(res, 200, { v: dataVersion() });
    if (url.pathname.startsWith('/api/mail/')) return mailAgentRoute(req, res, url);
    if (url.pathname.startsWith('/api/teams/')) return teamsAgentRoute(req, res, url);
    if (req.method === 'POST' && url.pathname.startsWith('/api/')) {
      if (!String(req.headers['content-type'] || '').startsWith('application/json')) return send(res, 415, { error: 'content-type must be application/json' });
      let raw = '', big = false;
      req.on('data', c => { raw += c; if (raw.length > 200000) { big = true; req.destroy(); } });
      req.on('end', () => {
        if (big) return;
        try {
          let body = {};
          try { body = raw ? JSON.parse(raw) : {}; } catch (e) { return send(res, 400, { error: 'invalid JSON' }); }
          api(url, res, 'POST', body, req);
        } catch (e) { console.error(e); send(res, 500, { error: String(e.message || e) }); }
      });
      return;
    }
    if (req.method !== 'GET') return send(res, 405, { error: 'method not allowed' });
    if (url.pathname.startsWith('/api/')) return api(url, res, 'GET', null, req);
    let rel = decodeURIComponent(url.pathname);
    if (rel === '/') rel = '/index.html';
    const file = path.normalize(path.join(PUB, rel));
    if (!file.startsWith(PUB)) return send(res, 403, 'forbidden', 'text/plain');
    fs.stat(file, (statErr, st) => {
      if (statErr || !st.isFile()) return send(res, 404, 'not found', 'text/plain');
      const etag = '"' + st.mtimeMs.toString(36) + '-' + st.size.toString(36) + '"';
      if (req.headers['if-none-match'] === etag) {
        res.writeHead(304, { 'Cache-Control': 'no-cache', 'ETag': etag, 'Vary': 'Accept-Encoding' });
        return res.end();
      }
      const mime = MIME[path.extname(file).toLowerCase()] || 'application/octet-stream';
      const serve = entry => {
        const hdrs = { 'Content-Type': mime, 'Cache-Control': 'no-cache', 'ETag': etag, 'Vary': 'Accept-Encoding' };
        if (entry.gz && wantsGzip(req)) {
          hdrs['Content-Encoding'] = 'gzip';
          res.writeHead(200, hdrs);
          return res.end(entry.gz);
        }
        res.writeHead(200, hdrs);
        res.end(entry.raw);
      };
      const hit = staticCache.get(file);
      if (hit && hit.mtimeMs === st.mtimeMs && hit.size === st.size) return serve(hit);
      fs.readFile(file, (err, buf) => {
        if (err) return send(res, 404, 'not found', 'text/plain');
        const entry = { mtimeMs: st.mtimeMs, size: st.size, etag, raw: buf, gz: buf.length >= 1024 ? zlib.gzipSync(buf, { level: 6 }) : null };
        staticCache.set(file, entry);
        serve(entry);
      });
    });
  } catch (e) {
    console.error(e);
    send(res, 500, { error: String(e.message || e) });
  }
});

snapshot.schedule(1500);
mail.start();
server.listen(PORT, HOST, () => {
  const shown = process.env.SKILL_BASE_URL || ('http://' + (/^(0\.0\.0\.0|::)$/.test(HOST) ? require('node:os').hostname() : HOST) + ':' + PORT);
  console.log('Skill dashboard on ' + shown + '/  (listening on ' + HOST + ':' + PORT + ', db: ' + require('./db.js').DB_PATH + ', auth: ' + (auth.mode() === 'password' ? 'password (' + auth.sessionDays() + 'd session)' : 'email') + ')');
  if (testMode()) console.log('WARNING: SKILL_TEST_MODE=1 is active (' + (require('./db.js').IS_SANDBOX ? 'isolated sandbox DB — real data is NOT modified' : 'explicit SKILL_DB') + '; Admin can self-assign as reviewer/approver for testing; outgoing E-mail and Teams notifications are restricted to SKILL_ADMIN_EMAILS only). Set TEST_MODE=0 for production.');
});