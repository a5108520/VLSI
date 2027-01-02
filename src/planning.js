'use strict';
// Resource Planning & Estimation module (zero npm dependencies).
// Covers Capacity & Risk, Project Estimator (EM/EW, scenarios, mentor overhead, growth picks),
// and lightweight quarterly Allocations + Manager-requested self-update approval flow.

const { hasRole } = require('./roles.js');

const DEFAULT_MULT = [
  { level: 1, mult: 0.35, mentor_need: 0.25, mentor_cap: 0 },
  { level: 2, mult: 0.65, mentor_need: 0.15, mentor_cap: 0 },
  { level: 3, mult: 1.00, mentor_need: 0.00, mentor_cap: 0 },
  { level: 4, mult: 1.25, mentor_need: 0.00, mentor_cap: 2 },
  { level: 5, mult: 1.40, mentor_need: 0.00, mentor_cap: 3 },
];
const EW_PER_EM = 4;
const r2 = v => (v == null || !Number.isFinite(v) ? null : Math.round(v * 100) / 100);
const r1 = v => (v == null || !Number.isFinite(v) ? null : Math.round(v * 10) / 10);

function create(db, { HttpError, audit, nowD }) {
  const err = (c, m) => new HttpError(c, m);
  const all = (s, ...p) => db.prepare(s).all(...p);
  const one = (s, ...p) => db.prepare(s).get(...p);
  const run = (s, ...p) => db.prepare(s).run(...p);
  const stamp = () => {
    const t = nowD();
    return new Date(t.getTime() - t.getTimezoneOffset() * 60000).toISOString().slice(0, 16).replace('T', ' ');
  };
  const tx = fn => {
    db.exec('BEGIN');
    try { const out = fn(); db.exec('COMMIT'); return out; }
    catch (e) { try { db.exec('ROLLBACK'); } catch (_) {} throw e; }
  };

  function ensureMultipliers() {
    const c = one('SELECT COUNT(*) c FROM plan_multiplier').c;
    if (c < 5) {
      const st = db.prepare('INSERT OR IGNORE INTO plan_multiplier(level,mult,mentor_need,mentor_cap) VALUES (?,?,?,?)');
      for (const m of DEFAULT_MULT) st.run(m.level, m.mult, m.mentor_need, m.mentor_cap);
    }
  }
  function getMultipliers() {
    ensureMultipliers();
    return all('SELECT level, mult, mentor_need, mentor_cap FROM plan_multiplier ORDER BY level');
  }
  function multMapOf(list) {
    const m = {};
    for (const x of list) m[x.level] = x;
    return m;
  }

  // ---------- period helpers ----------
  const isPeriod = s => typeof s === 'string' && /^\d{4}-Q[1-4]$/.test(s);
  function defaultPeriod() {
    const d = nowD();
    return d.getFullYear() + '-Q' + (Math.floor(d.getMonth() / 3) + 1);
  }
  function shiftPeriod(p, delta) {
    const y = Number(p.slice(0, 4)), q = Number(p.slice(6));
    const idx = y * 4 + (q - 1) + delta;
    return Math.floor(idx / 4) + '-Q' + ((idx % 4 + 4) % 4 + 1);
  }
  const prevPeriod = p => shiftPeriod(p, -1);
  const periodToMonth = p => {
    if (!isPeriod(p)) return null;
    return Number(p.slice(0, 4)) * 12 + (Number(p.slice(6)) - 1) * 3;
  };
  const projFullLabel = (name, sub) => {
    const n = String(name || '').trim();
    const s = String(sub || '').trim();
    return s ? n + ' / ' + s : n;
  };
  const normKey = s => String(s || '').trim().toLowerCase().replace(/\s+/g, ' ');
  const normStartMonth = v => { const n = Number(v); return n === 2 || n === 3 ? n : 1; };
  const START_PART_OFF = { B: 0, M: 1 / 3, E: 2 / 3 };
  const TIME_EPS = 1e-6;
  const normStartPart = v => { const s = String(v || '').trim().toUpperCase(); return s === 'M' || s === 'E' ? s : 'B'; };
  const normVisibility = v => (String(v || '').trim().toLowerCase() === 'private' ? 'private' : 'public');
  function loadOwnerNameMap() {
    const m = new Map();
    for (const r of all('SELECT lower(email) em, name FROM employee')) {
      if (r.em) m.set(r.em, r.name);
    }
    return m;
  }
  function ownerNameOf(email, map) {
    const e = String(email || '').trim();
    if (!e) return '';
    const k = e.toLowerCase();
    if (map) return map.get(k) || e;
    const row = one('SELECT name FROM employee WHERE lower(email)=?', k);
    return (row && row.name) || e;
  }
  const planStartMonth = (period, startMonth, startPart) => {
    const m = periodToMonth(period);
    return m == null ? null : m + (normStartMonth(startMonth) - 1) + (START_PART_OFF[normStartPart(startPart)] || 0);
  };
  function spannedPeriods(startPeriod, durationMonths, startMonth, startPart) {
    const pStart = planStartMonth(startPeriod, startMonth, startPart);
    if (pStart == null) return [];
    const pEnd = pStart + Math.max(0.25, Number(durationMonths) || 3);
    const out = [];
    for (let i = 0; i < 24; i++) {
      const q = shiftPeriod(startPeriod, i);
      const qStart = periodToMonth(q);
      if (qStart == null || qStart >= pEnd - TIME_EPS) break;
      if (pStart < qStart + 3 - TIME_EPS) out.push(q);
    }
    return out;
  }

  // Compute each engineer's % committed in OTHER overlapping public saved plans (deduping sibling scenarios & synced Allocations).
  function computeOtherPlanLoads(opts) {
    const out = new Map();
    const mode = opts && opts.mode ? opts.mode : 'active_draft';
    if (mode === 'none') return out;
    const tStart = planStartMonth(opts.period, opts.startMonth, opts.startPart);
    if (tStart == null) return out;
    const tEnd = tStart + Math.max(0.25, Number(opts.durationMonths) || 3);
    const exId = opts.excludeProjectId != null ? Number(opts.excludeProjectId) : null;
    const exNameN = normKey(opts.excludeName);
    const exPair = exNameN ? exNameN + '|' + normKey(opts.excludeSubproject) : null;
    const sql = mode === 'active'
      ? "SELECT id, name, subproject, scenario, status, period, start_month, start_part, visibility, duration_months FROM plan_project WHERE status='Active' AND visibility='public' ORDER BY updated_at DESC, id DESC"
      : "SELECT id, name, subproject, scenario, status, period, start_month, start_part, visibility, duration_months FROM plan_project WHERE status IN ('Active','Draft') AND visibility='public' ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, updated_at DESC, id DESC";
    const rows = all(sql);
    const seenPairs = new Set();
    const chosen = [];
    for (const p of rows) {
      if (exId != null && Number(p.id) === exId) continue;
      const pair = normKey(p.name) + '|' + normKey(p.subproject);
      if (exPair && pair === exPair) continue;
      const pStart = planStartMonth(p.period, p.start_month, p.start_part);
      if (pStart == null) continue;
      const pEnd = pStart + Math.max(0.25, Number(p.duration_months) || 3);
      if (!(pStart < tEnd - TIME_EPS && tStart < pEnd - TIME_EPS)) continue;
      if (seenPairs.has(pair)) continue;
      seenPairs.add(pair);
      chosen.push(p);
    }
    if (!chosen.length) return out;
    const byId = new Map(chosen.map(p => [Number(p.id), p]));
    const marks = chosen.map(() => '?').join(',');
    const ros = all(`SELECT project_id, employee_id, SUM(alloc_pct) pct FROM plan_roster WHERE project_id IN (${marks}) GROUP BY project_id, employee_id`, ...chosen.map(p => p.id));
    const engById = opts.engById || new Map();
    for (const r of ros) {
      const pct = Number(r.pct) || 0;
      if (pct <= 0) continue;
      const p = byId.get(Number(r.project_id));
      if (!p) continue;
      const lbl = projFullLabel(p.name, p.subproject);
      const e = engById.get(Number(r.employee_id));
      if (e && Array.isArray(e.allocations) && e.allocations.length) {
        const allocNames = new Set(e.allocations.map(a => normKey(a.project)));
        if (allocNames.has(normKey(lbl)) || (!String(p.subproject || '').trim() && allocNames.has(normKey(p.name)))) continue;
      }
      let cur = out.get(Number(r.employee_id));
      if (!cur) { cur = { otherPlanPct: 0, items: [] }; out.set(Number(r.employee_id), cur); }
      cur.otherPlanPct += pct;
      cur.items.push({ id: p.id, label: lbl, scenario: p.scenario, status: p.status, period: p.period, startMonth: normStartMonth(p.start_month), startPart: normStartPart(p.start_part), pct });
    }
    return out;
  }

  function parsePlanMode(q, fallback) {
    const def = fallback || 'active_draft';
    const v = String((q && q.get('planMode')) || '').trim();
    return ['active_draft', 'active', 'none'].includes(v) ? v : def;
  }

  // Project overlapping public saved plans into a quarter as read-only "plan" allocations (never stored in plan_allocation).
  // Deduplicates sibling scenarios (Active > Draft, latest updated) and skips any project already present as human Actual.
  function computePeriodPlanAllocations(period, mode, actualAllocByEmp) {
    const out = new Map();
    if (!mode || mode === 'none') return out;
    const qStart = periodToMonth(period);
    if (qStart == null) return out;
    const qEnd = qStart + 3;
    const sql = mode === 'active'
      ? "SELECT id, name, subproject, scenario, status, period, start_month, start_part, duration_months, created_by FROM plan_project WHERE status='Active' AND visibility='public' ORDER BY updated_at DESC, id DESC"
      : "SELECT id, name, subproject, scenario, status, period, start_month, start_part, duration_months, created_by FROM plan_project WHERE status IN ('Active','Draft') AND visibility='public' ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, updated_at DESC, id DESC";
    const rows = all(sql);
    const seenPairs = new Set();
    const chosen = [];
    for (const p of rows) {
      const pair = normKey(p.name) + '|' + normKey(p.subproject);
      const pStart = planStartMonth(p.period, p.start_month, p.start_part);
      if (pStart == null) continue;
      const pEnd = pStart + Math.max(0.25, Number(p.duration_months) || 3);
      if (!(pStart < qEnd - TIME_EPS && qStart < pEnd - TIME_EPS)) continue;
      if (seenPairs.has(pair)) continue;
      seenPairs.add(pair);
      chosen.push(p);
    }
    if (!chosen.length) return out;
    const byId = new Map(chosen.map(p => [Number(p.id), p]));
    const marks = chosen.map(() => '?').join(',');
    const ownerMap = loadOwnerNameMap();
    const ros = all(`SELECT project_id, employee_id, SUM(alloc_pct) pct FROM plan_roster WHERE project_id IN (${marks}) GROUP BY project_id, employee_id`, ...chosen.map(p => p.id));
    for (const r of ros) {
      const pct = Number(r.pct) || 0;
      if (pct <= 0) continue;
      const p = byId.get(Number(r.project_id));
      if (!p) continue;
      const eid = Number(r.employee_id);
      const lbl = projFullLabel(p.name, p.subproject);
      const actualList = actualAllocByEmp && actualAllocByEmp.get(eid);
      if (actualList && actualList.length) {
        const allocNames = new Set(actualList.map(a => normKey(a.project)));
        if (allocNames.has(normKey(lbl)) || (!String(p.subproject || '').trim() && allocNames.has(normKey(p.name)))) continue;
      }
      let arr = out.get(eid);
      if (!arr) { arr = []; out.set(eid, arr); }
      arr.push({
        project: lbl,
        pct: Math.min(100, Math.round(pct)),
        source: 'plan',
        projectId: p.id,
        scenario: p.scenario || 'Baseline',
        status: p.status,
        startPeriod: p.period,
        startMonth: normStartMonth(p.start_month),
        startPart: normStartPart(p.start_part),
        durationMonths: p.duration_months,
        createdBy: p.created_by || '',
        createdByName: ownerNameOf(p.created_by, ownerMap),
      });
    }
    for (const arr of out.values()) {
      arr.sort((a, b) => b.pct - a.pct || a.project.localeCompare(b.project));
    }
    return out;
  }

  function periodList(center) {
    const def = defaultPeriod();
    const set = new Set();
    for (let i = -2; i <= 8; i++) set.add(shiftPeriod(def, i));
    if (isPeriod(center)) {
      set.add(center);
      set.add(shiftPeriod(center, -1));
      set.add(shiftPeriod(center, 1));
    }
    for (const tbl of ['plan_project', 'plan_allocation', 'plan_alloc_request']) {
      try { for (const r of all('SELECT DISTINCT period FROM ' + tbl)) if (isPeriod(r.period)) set.add(r.period); } catch (_) {}
    }
    try {
      for (const r of all("SELECT period, start_month, start_part, duration_months FROM plan_project WHERE status IN ('Active','Draft')")) {
        for (const sp of spannedPeriods(r.period, r.duration_months, r.start_month, r.start_part)) set.add(sp);
      }
    } catch (_) {}
    return [...set].sort();
  }
  const parsePeriod = q => {
    const p = String((q && q.get('period')) || '').trim();
    return isPeriod(p) ? p : defaultPeriod();
  };
  const parseUnapproved = q => !!(q && (q.get('unapproved') === '1' || q.get('unapproved') === 'true'));
  const isProvSrc = s => s === 'final' || s === 'reviewed' || s === 'self';

  // ---------- permissions & scope ----------
  const isTestAdmin = me => process.env.SKILL_TEST_MODE === '1' && hasRole(me, 'Admin');
  function scopeOf(me) {
    if (!me || me.role === 'Guest') throw err(403, 'sign in to access resource planning');
    const isAdmin = hasRole(me, 'Admin');
    const isHead = hasRole(me, 'DeptHead');
    const isMgr = hasRole(me, 'Approver') && !!me.section && me.section !== 'All';
    const isRev = hasRole(me, 'Reviewer');
    const myDept = me.department || 'Default';
    const mySec = me.section || 'All';
    const isOwner = pr => String((pr && pr.created_by) || '').toLowerCase() === String(me.email || '').toLowerCase();
    if (isAdmin) {
      return {
        role: 'Admin', isManager: true, canReadAll: true, canManageAll: true, canEditMult: true,
        canReadCap: true, dept: null, section: null,
        canViewEmp: () => true,
        canManageEmp: () => true,
        canViewProj: () => true,
        canEditProj: () => true,
      };
    }
    if (isHead) {
      return {
        role: 'DeptHead', isManager: true, canReadAll: true, canManageAll: false, canEditMult: false,
        canReadCap: true, dept: myDept, section: null,
        canViewEmp: () => true,
        canManageEmp: e => (e.department || 'Default') === myDept,
        canViewProj: pr => pr.visibility !== 'private' || isOwner(pr),
        canEditProj: pr => pr.department === myDept && (pr.visibility !== 'private' || isOwner(pr)),
      };
    }
    if (isMgr) {
      return {
        role: 'Approver', isManager: true, canReadAll: false, canManageAll: false, canEditMult: false,
        canReadCap: true, dept: myDept, section: mySec,
        canViewEmp: e => (e.department || 'Default') === myDept,
        canManageEmp: e => (e.department || 'Default') === myDept && e.section === mySec,
        canViewProj: pr => (pr.department === 'All' || pr.department === myDept) && (pr.visibility !== 'private' || isOwner(pr)),
        canEditProj: pr => pr.department === myDept && pr.section === mySec && (pr.visibility !== 'private' || isOwner(pr)),
      };
    }
    if (isRev) {
      return {
        role: 'Reviewer', isManager: false, canReadAll: false, canManageAll: false, canEditMult: false,
        canReadCap: true, dept: myDept, section: mySec,
        canViewEmp: e => e.reviewer_id === me.id || ((e.department || 'Default') === myDept && e.section === mySec),
        canManageEmp: () => false,
        canViewProj: pr => (pr.department === 'All' || pr.department === myDept) && pr.visibility !== 'private',
        canEditProj: () => false,
      };
    }
    return {
      role: 'Engineer', isManager: false, canReadAll: false, canManageAll: false, canEditMult: false,
      canReadCap: false, dept: myDept, section: mySec,
      canViewEmp: e => e.id === me.id,
      canManageEmp: () => false,
      canViewProj: () => false,
      canEditProj: () => false,
    };
  }
  const needCap = sc => { if (!sc.canReadCap) throw err(403, 'managers and reviewers only'); };
  const needMgr = sc => { if (!sc.isManager) throw err(403, 'only section managers, department heads, and Admin can edit planning data'); };

  // ---------- effective skill & allocation loader ----------
  function activeSkills(year) {
    return all(`SELECT k.id, k.code, COALESCE(cs.name, k.name) name, COALESCE(cs.weight, k.weight) weight
      FROM skill k LEFT JOIN cycle_skill cs ON cs.skill_id=k.id AND cs.year=?
      WHERE k.active_from<=? AND (k.retired_from IS NULL OR k.retired_from>?)
      ORDER BY k.sort_order`, year, year, year);
  }
  function activeSubskills(year) {
    return all(`SELECT b.id, b.skill_id, k.code skill, COALESCE(cb.name, b.name) name
      FROM subskill b JOIN skill k ON k.id=b.skill_id
      LEFT JOIN cycle_subskill cb ON cb.subskill_id=b.id AND cb.year=?
      WHERE b.active_from<=? AND b.retired=0 ORDER BY k.sort_order, b.id`, year, year);
  }

  function loadEngineers(year, period, opts) {
    const o = opts || {};
    const includeUnapproved = !!o.includeUnapproved;
    const planMode = o.planMode || 'none';
    const viewerId = o.viewerId != null ? Number(o.viewerId) : null;
    const viewerIsAdmin = !!o.viewerIsAdmin;
    const emps = all("SELECT id, code, name, email, department, section, exp_years, reviewer_id, approver_id FROM employee WHERE role='Engineer' AND active=1 ORDER BY department, section, code");
    // Latest approved year <= year per employee
    const appYears = new Map();
    for (const r of all("SELECT employee_id id, year FROM assessment_status WHERE status='Approved' AND year<=? ORDER BY year ASC", year)) {
      appYears.set(r.id, r.year); // last (highest) wins
    }
    // Skill finals from each engineer's latest approved year
    const skillFinals = new Map();
    const skillByYear = new Map();
    const skillSource = new Map();
    for (const r of all(`SELECT a.employee_id id, a.year, k.code, a.final_level lv
      FROM assessment a JOIN skill k ON k.id=a.skill_id
      JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
      WHERE s.status='Approved' AND a.year<=? AND a.final_level IS NOT NULL`, year)) {
      if (appYears.get(r.id) !== r.year) continue;
      let obj = skillFinals.get(r.id); if (!obj) { obj = {}; skillFinals.set(r.id, obj); }
      obj[r.code] = r.lv;
      skillByYear.set(r.id, r.year);
      skillSource.set(r.id, 'approved');
    }
    // Sub-skill finals from each engineer's latest approved year
    const subFinals = new Map();
    for (const r of all(`SELECT a.employee_id id, a.year, a.subskill_id sid, a.final_level lv
      FROM sub_assessment a
      JOIN assessment_status s ON s.employee_id=a.employee_id AND s.year=a.year
      WHERE s.status='Approved' AND a.year<=? AND a.final_level IS NOT NULL`, year)) {
      if (appYears.get(r.id) !== r.year) continue;
      let obj = subFinals.get(r.id); if (!obj) { obj = {}; subFinals.set(r.id, obj); }
      obj[r.sid] = r.lv;
    }
    // Optional: overlay non-approved current-year ratings (final -> reviewer -> self)
    if (includeUnapproved) {
      const curStatus = new Map(all('SELECT employee_id id, status FROM assessment_status WHERE year=?', year).map(r => [r.id, r.status]));
      const srcRank = { none: 0, approved: 0, self: 1, reviewed: 2, final: 3 };
      const bump = (id, stg) => {
        const cur = skillSource.get(id) || 'none';
        if ((srcRank[stg] || 0) > (srcRank[cur] || 0)) skillSource.set(id, stg);
      };
      for (const r of all(`SELECT a.employee_id id, k.code, a.self_level s, a.reviewer_level r, a.final_level f
        FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.year=?`, year)) {
        if (curStatus.get(r.id) === 'Approved') continue;
        const mask = viewerId != null && r.id === viewerId && !viewerIsAdmin;
        const fv = mask ? null : r.f, rv = mask ? null : r.r, sv = r.s;
        let lv = null, stg = null;
        if (fv != null) { lv = fv; stg = 'final'; }
        else if (rv != null) { lv = rv; stg = 'reviewed'; }
        else if (sv != null) { lv = sv; stg = 'self'; }
        if (lv == null) continue;
        let obj = skillFinals.get(r.id); if (!obj) { obj = {}; skillFinals.set(r.id, obj); }
        obj[r.code] = lv;
        skillByYear.set(r.id, year);
        bump(r.id, stg);
      }
      for (const r of all('SELECT employee_id id, subskill_id sid, self_level s, reviewer_level r, final_level f FROM sub_assessment WHERE year=?', year)) {
        if (curStatus.get(r.id) === 'Approved') continue;
        const mask = viewerId != null && r.id === viewerId && !viewerIsAdmin;
        const fv = mask ? null : r.f, rv = mask ? null : r.r, sv = r.s;
        let lv = null, stg = null;
        if (fv != null) { lv = fv; stg = 'final'; }
        else if (rv != null) { lv = rv; stg = 'reviewed'; }
        else if (sv != null) { lv = sv; stg = 'self'; }
        if (lv == null) continue;
        let obj = subFinals.get(r.id); if (!obj) { obj = {}; subFinals.set(r.id, obj); }
        obj[r.sid] = lv;
        bump(r.id, stg);
      }
    }
    // Personal goals for current year (target_level on assessment)
    const goals = new Map();
    for (const r of all('SELECT a.employee_id id, k.code, a.target_level g FROM assessment a JOIN skill k ON k.id=a.skill_id WHERE a.year=? AND a.target_level IS NOT NULL', year)) {
      let obj = goals.get(r.id); if (!obj) { obj = {}; goals.set(r.id, obj); }
      obj[r.code] = r.g;
    }
    // Allocations for selected period (Actual = human-filled plan_allocation; Plan = live projected saved plans)
    const allocs = new Map();
    for (const r of all('SELECT employee_id id, project_name project, pct, updated_by, updated_at FROM plan_allocation WHERE period=? ORDER BY pct DESC, project_name', period)) {
      let a = allocs.get(r.id); if (!a) { a = []; allocs.set(r.id, a); }
      a.push({ project: r.project, pct: r.pct, source: 'actual', updatedBy: r.updated_by || '', updatedAt: r.updated_at || '' });
    }
    const planAllocs = computePeriodPlanAllocations(period, planMode, allocs);
    return emps.map(e => {
      const al = allocs.get(e.id) || [];
      const pl = planAllocs.get(e.id) || [];
      const actualAllocPct = al.reduce((s, x) => s + x.pct, 0);
      const planAllocPct = pl.reduce((s, x) => s + x.pct, 0);
      const allocPct = actualAllocPct + planAllocPct;
      return {
        id: e.id,
        code: e.code,
        name: e.name,
        email: e.email,
        department: e.department || 'Default',
        section: e.section,
        exp: e.exp_years,
        reviewer_id: e.reviewer_id,
        approver_id: e.approver_id,
        skillYear: skillByYear.get(e.id) || null,
        skillSource: skillSource.get(e.id) || 'none',
        skills: skillFinals.get(e.id) || {},
        subSkills: subFinals.get(e.id) || {},
        goals: goals.get(e.id) || {},
        allocations: al,
        planAllocations: pl,
        actualAllocPct,
        planAllocPct,
        allocPct,
        freePct: Math.max(0, 100 - allocPct),
        actualFreePct: Math.max(0, 100 - actualAllocPct),
      };
    });
  }

  // ---------- feasibility calculation ----------
  function evaluateProject(demands, roster, engById, multMap, durationMonths) {
    const dur = Math.max(0.25, Number(durationMonths) || 6);
    const bySkill = [];
    const empSet = new Set();
    let totalEm = 0, growthHits = 0, maxEst = 0, anyUnstaffed = false, bottleneckSkill = null, worstRisk = 'ok';
    const rankRisk = r => (r === 'red' ? 2 : r === 'amber' ? 1 : 0);

    for (const d of demands) {
      const code = d.skillCode;
      const effortEm = Math.max(0, Number(d.effortEm) || 0);
      const minLead = Number(d.minLeadLevel) || 3;
      totalEm += effortEm;
      const assigned = [];
      let rawSpeed = 0, juniors = 0, mentorCap = 0, mentorNeed = 0, hasLead = false, skillGrowth = 0;

      for (const r of roster) {
        if (r.skillCode !== code) continue;
        const e = engById.get(Number(r.employeeId));
        if (!e) continue;
        const pct = Number(r.allocPct) || 0;
        if (pct <= 0) continue;
        empSet.add(e.id);
        const lv = e.skills[code] != null ? Number(e.skills[code]) : null;
        const mInfo = lv != null ? (multMap[lv] || { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 }) : { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 };
        const share = pct / 100;
        const contrib = mInfo.mult * share;
        rawSpeed += contrib;
        if (lv != null && lv >= minLead) hasLead = true;
        if (lv == null || lv <= 2) {
          juniors++;
          mentorNeed += mInfo.mentor_need * share;
        } else if (lv >= 4) {
          mentorCap += mInfo.mentor_cap;
        }
        const goal = e.goals[code] != null ? Number(e.goals[code]) : null;
        const isGrowth = lv != null && lv <= 2 && goal != null && goal > lv;
        if (isGrowth) { skillGrowth++; growthHits++; }
        assigned.push({ employeeId: e.id, code: e.code, name: e.name, allocPct: pct, level: lv, mult: mInfo.mult, contrib: r2(contrib), isGrowth, goal });
      }

      let mentorOverhead = 0;
      if (juniors > mentorCap) mentorOverhead = mentorNeed;
      else if (juniors > 0) mentorOverhead = mentorNeed * 0.5;
      const effSpeed = Math.max(0, rawSpeed - mentorOverhead);
      const reqSpeed = effortEm / dur;
      const estMonths = effSpeed > 0.01 ? effortEm / effSpeed : null;
      let risk = 'ok';
      if (effortEm > 0) {
        if (effSpeed <= 0.01 || !hasLead || (estMonths != null && estMonths > dur * 1.15)) risk = 'red';
        else if ((estMonths != null && estMonths > dur) || juniors > mentorCap) risk = 'amber';
      }
      if (effortEm > 0 && estMonths == null) anyUnstaffed = true;
      if (estMonths != null && estMonths > maxEst) { maxEst = estMonths; bottleneckSkill = code; }
      if (rankRisk(risk) > rankRisk(worstRisk)) worstRisk = risk;
      const flags = [];
      if (effortEm > 0 && assigned.length === 0) flags.push('Unstaffed');
      else if (effortEm > 0 && !hasLead) flags.push('No L' + minLead + '+ lead');
      if (juniors > mentorCap) flags.push('Mentor shortage (' + juniors + ' jr / ' + mentorCap + ' cap)');
      if (estMonths != null && estMonths > dur) flags.push('Over target (+' + r1(estMonths - dur) + 'm)');
      bySkill.push({
        skillCode: code,
        effortEm: r2(effortEm),
        minLeadLevel: minLead,
        reqSpeed: r2(reqSpeed),
        rawSpeed: r2(rawSpeed),
        mentorOverhead: r2(mentorOverhead),
        effSpeed: r2(effSpeed),
        estMonths: r2(estMonths),
        hasLead,
        juniors,
        mentorCap,
        growthCount: skillGrowth,
        risk,
        flags,
        assigned,
      });
    }

    return {
      totalEm: r2(totalEm),
      durationMonths: r2(dur),
      estMonths: anyUnstaffed ? null : (maxEst > 0 ? r2(maxEst) : (demands.length ? 0 : null)),
      bottleneckSkill: anyUnstaffed ? (bySkill.find(x => x.effortEm > 0 && x.estMonths == null) || {}).skillCode || null : bottleneckSkill,
      overallRisk: worstRisk,
      headcount: empSet.size,
      growthHits,
      bySkill,
    };
  }

  function recommendGeneralLeads(demands, pool) {
    const dems = (Array.isArray(demands) ? demands : []).filter(d => d && d.skillCode && Number(d.effortEm) > 0);
    const totEff = dems.reduce((s, d) => s + Number(d.effortEm), 0);
    const scored = pool.map(e => {
      let weightedLv = 0, covered = 0, l45Count = 0;
      if (dems.length && totEff > 0) {
        for (const d of dems) {
          const lv = e.skills[d.skillCode] != null ? Number(e.skills[d.skillCode]) : 0;
          weightedLv += lv * Number(d.effortEm);
          if (lv >= 3) covered++;
          if (lv >= 4) l45Count++;
        }
        weightedLv /= totEff;
      } else {
        const vals = Object.values(e.skills || {}).map(Number).filter(v => v > 0);
        weightedLv = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0;
        covered = vals.filter(v => v >= 3).length;
        l45Count = vals.filter(v => v >= 4).length;
      }
      const covBonus = dems.length ? (covered / dems.length) * 1.2 : Math.min(1.2, covered * 0.25);
      const leadBonus = l45Count * 0.45;
      const expBonus = Math.min(1, (Number(e.exp) || 0) / 15) * 0.4;
      const availBonus = ((Number(e.freePct) || 0) / 100) * 0.5;
      const score = weightedLv + covBonus + leadBonus + expBonus + availBonus;
      const parts = [];
      parts.push(dems.length ? covered + '/' + dems.length + ' skills L3+' : covered + ' skills L3+');
      if (l45Count) parts.push(l45Count + '\u00d7L4+');
      if (e.exp != null) parts.push(e.exp + 'y exp');
      parts.push((e.freePct || 0) + '% free');
      return {
        employeeId: e.id, code: e.code, name: e.name, section: e.section,
        score: r2(score), weightedLv: r2(weightedLv), covered, totalSkills: dems.length,
        l45Count, exp: e.exp, freePct: e.freePct || 0, reason: parts.join(', '),
      };
    });
    return scored.sort((a, b) => b.score - a.score || b.freePct - a.freePct || a.name.localeCompare(b.name)).slice(0, 5);
  }

  // ---------- endpoints ----------
  function capacityGet(me, q, year) {
    const sc = scopeOf(me);
    needCap(sc);
    const period = parsePeriod(q);
    const includeUnapproved = parseUnapproved(q);
    const planMode = parsePlanMode(q, 'active_draft');
    const deptF = String(q.get('department') || 'All').trim();
    const secF = String(q.get('section') || 'All').trim();
    const mults = getMultipliers();
    const multMap = multMapOf(mults);
    const skills = activeSkills(year);
    const subs = activeSubskills(year);
    const allEngs = loadEngineers(year, period, { includeUnapproved, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin', planMode }).filter(sc.canViewEmp);
    const departments = [...new Set(allEngs.map(e => e.department))].sort();
    const sections = [...new Set(allEngs.map(e => e.department === 'Default' ? e.section : e.department + '/' + e.section))].sort();
    const engs = allEngs.filter(e => {
      if (deptF !== 'All' && e.department !== deptF) return false;
      const sk = e.department === 'Default' ? e.section : e.department + '/' + e.section;
      if (secF !== 'All' && sk !== secF && e.section !== secF) return false;
      return true;
    });

    // Group matrix by scope key (department/section)
    const groups = new Map();
    for (const e of engs) {
      const key = e.department === 'Default' ? e.section : e.department + '/' + e.section;
      if (!groups.has(key)) groups.set(key, { scope: key, department: e.department, section: e.section, list: [] });
      groups.get(key).list.push(e);
    }
    const calcCell = (list, code) => {
      let hc = 0, effHc = 0, freeEffHc = 0, readyEffHc = 0, freeReadyEffHc = 0;
      let mentorNeed = 0, freeMentorNeed = 0, mentorCap = 0;
      let l45 = 0, l3 = 0, l12 = 0, unrated = 0;
      for (const e of list) {
        const lv = e.skills[code];
        if (lv == null) { unrated++; continue; }
        hc++;
        const mInfo = multMap[lv] || { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 };
        const m = mInfo.mult;
        const freeShare = (e.freePct || 0) / 100;
        effHc += m;
        freeEffHc += m * freeShare;
        if (lv >= 4) {
          l45++;
          readyEffHc += m;
          freeReadyEffHc += m * freeShare;
          mentorCap += mInfo.mentor_cap || 0;
        } else if (lv === 3) {
          l3++;
          readyEffHc += m;
          freeReadyEffHc += m * freeShare;
        } else {
          l12++;
          mentorNeed += mInfo.mentor_need || 0;
          freeMentorNeed += (mInfo.mentor_need || 0) * freeShare;
        }
      }
      const mentorOverhead = l12 > mentorCap ? mentorNeed : (l12 > 0 ? mentorNeed * 0.5 : 0);
      const freeMentorOverhead = l12 > mentorCap ? freeMentorNeed : (l12 > 0 ? freeMentorNeed * 0.5 : 0);
      const netEffHc = Math.max(0, effHc - mentorOverhead);
      const freeNetEffHc = Math.max(0, freeEffHc - freeMentorOverhead);
      const ready = l45 + l3;
      const busRisk = ready === 0 ? 'red' : ready === 1 ? 'amber' : 'ok';
      let readiness = 'capable';
      if (ready === 0) readiness = 'not_ready';
      else if (freeReadyEffHc <= 0.005) readiness = 'busy';
      else if (ready === 1) readiness = 'watch';
      else if (l45 >= 1) readiness = 'ready';
      return {
        hc, unrated,
        effHc: r2(effHc), freeEffHc: r2(freeEffHc),
        netEffHc: r2(netEffHc), freeNetEffHc: r2(freeNetEffHc),
        estEm: r2(effHc * 3), freeEstEm: r2(freeEffHc * 3),
        netEstEm: r2(netEffHc * 3), freeNetEstEm: r2(freeNetEffHc * 3),
        readyEstEm: r2(readyEffHc * 3), freeReadyEstEm: r2(freeReadyEffHc * 3),
        mentorOverheadEm: r2(mentorOverhead * 3),
        l45, l3, l12, busRisk, readiness,
      };
    };
    const freeFteOf = list => r2(list.reduce((s, e) => s + (e.freePct || 0) / 100, 0));
    const teamStatsOf = (list, bySkill) => {
      let estEmQtr = 0, freeEstEmQtr = 0, leads = 0;
      for (const e of list) {
        let mSum = 0, mCnt = 0, hasLead = false;
        for (const k of skills) {
          const lv = e.skills[k.code];
          if (lv == null) continue;
          mSum += (multMap[lv] || { mult: 0.35 }).mult;
          mCnt++;
          if (lv >= 4) hasLead = true;
        }
        const avgM = mCnt ? (mSum / mCnt) : 0.35;
        estEmQtr += avgM * 3;
        freeEstEmQtr += avgM * ((e.freePct || 0) / 100) * 3;
        if (hasLead) leads++;
      }
      let readySkills = 0, leadSkills = 0;
      for (const k of skills) {
        const cell = bySkill[k.code];
        if (!cell) continue;
        if (cell.l45 + cell.l3 >= 2) readySkills++;
        if (cell.l45 >= 1) leadSkills++;
      }
      const freeFte = freeFteOf(list);
      let teamStatus = 'watch';
      if (list.length === 0 || (readySkills === 0 && leads === 0)) teamStatus = 'gap';
      else if (freeFte <= 0.01) teamStatus = 'busy';
      else if (readySkills >= Math.ceil(skills.length * 0.5) && leads >= 1) teamStatus = 'ready';
      return {
        estEmQtr: r2(estEmQtr),
        freeEstEmQtr: r2(freeEstEmQtr),
        readySkills,
        leadSkills,
        totalSkills: skills.length,
        leads,
        teamStatus,
      };
    };
    const matrix = [...groups.values()]
      .sort((a, b) => a.scope.localeCompare(b.scope))
      .map(g => {
        const bySkill = {};
        for (const k of skills) bySkill[k.code] = calcCell(g.list, k.code);
        const st = teamStatsOf(g.list, bySkill);
        return { scope: g.scope, department: g.department, section: g.section, count: g.list.length, freeFte: freeFteOf(g.list), ...st, skills: bySkill };
      });
    const qStartC = periodToMonth(period);
    const qEndC = qStartC != null ? qStartC + 3 : null;
    const projRows = all("SELECT * FROM plan_project WHERE status IN ('Draft','Active') AND visibility='public'").filter(sc.canViewProj);
    const demandBySkill = {};
    let plannedDemandEm = 0;
    for (const pr of projRows) {
      const pStart = planStartMonth(pr.period, pr.start_month, pr.start_part);
      const durM = Math.max(0.25, Number(pr.duration_months) || 3);
      if (pStart == null || qStartC == null) continue;
      const ov = Math.min(qEndC, pStart + durM) - Math.max(qStartC, pStart);
      if (ov <= TIME_EPS) continue;
      const qShare = Math.min(1, ov / durM);
      for (const dm of all('SELECT skill_code, effort_em FROM plan_demand WHERE project_id=?', pr.id)) {
        const val = dm.effort_em * qShare;
        demandBySkill[dm.skill_code] = (demandBySkill[dm.skill_code] || 0) + val;
        plannedDemandEm += val;
      }
    }
    const totalFreeFte = freeFteOf(engs);
    const totalFreePctAvg = engs.length ? Math.round((100 * totalFreeFte) / engs.length) : 0;
    const actualFreeFte = r2(engs.reduce((s, e) => s + (e.actualFreePct || 0) / 100, 0));
    const actualBookedFte = r2(engs.reduce((s, e) => s + (e.actualAllocPct || 0) / 100, 0));
    const planBookedFte = r2(engs.reduce((s, e) => s + (e.planAllocPct || 0) / 100, 0));
    const planBookedCount = engs.filter(e => (e.planAllocPct || 0) > 0).length;
    const totalSkills = {};
    let criticalSkills = 0, warnSkills = 0;
    for (const k of skills) {
      const c = calcCell(engs, k.code);
      c.plannedDemandEm = r2(demandBySkill[k.code] || 0);
      totalSkills[k.code] = c;
      if (c.busRisk === 'red') criticalSkills++;
      else if (c.busRisk === 'amber') warnSkills++;
    }
    const totalStats = teamStatsOf(engs, totalSkills);
    let multSum = 0, multCnt = 0;
    for (const e of engs) {
      for (const k of skills) {
        const lv = e.skills[k.code];
        if (lv != null) { multSum += (multMap[lv] || { mult: 0.35 }).mult; multCnt++; }
      }
    }
    const readyLeads = engs.filter(e => Object.values(e.skills).some(v => v >= 4)).length;
    const subRisk = subs.map(b => {
      let l45 = 0, l3 = 0, l12 = 0;
      for (const e of engs) {
        const lv = e.subSkills[b.id];
        if (lv == null) continue;
        if (lv >= 4) l45++; else if (lv === 3) l3++; else l12++;
      }
      const ready = l45 + l3;
      return { id: b.id, skill: b.skill, name: b.name, l45, l3, l12, ready, risk: ready === 0 ? 'red' : ready === 1 ? 'amber' : 'ok' };
    }).filter(x => x.risk !== 'ok').sort((a, b) => a.ready - b.ready || a.skill.localeCompare(b.skill));

    return {
      year,
      period,
      includeUnapproved,
      planMode,
      provisionalCount: engs.filter(e => isProvSrc(e.skillSource)).length,
      periods: periodList(period),
      multipliers: mults,
      ewPerEm: EW_PER_EM,
      skills,
      departments,
      sections,
      summary: {
        engineers: engs.length,
        freeFte: totalFreeFte,
        freePctAvg: totalFreePctAvg,
        actualFreeFte,
        actualBookedFte,
        planBookedFte,
        planBookedCount,
        estEmQtr: totalStats.estEmQtr,
        freeEstEmQtr: totalStats.freeEstEmQtr,
        plannedDemandEm: r2(plannedDemandEm),
        avgMultiplier: multCnt ? r2(multSum / multCnt) : null,
        criticalSkills,
        warnSkills,
        readyLeads,
      },
      matrix,
      total: { scope: 'Total', count: engs.length, freeFte: totalFreeFte, ...totalStats, skills: totalSkills },
      subRisk: subRisk.slice(0, 40),
      engineers: engs.map(e => {
        const freeShare = (e.freePct || 0) / 100;
        const skillEm = {};
        let mSum = 0, mCnt = 0, hasLead = false, hasReady = false;
        for (const k of skills) {
          const lv = e.skills[k.code];
          if (lv == null) continue;
          const m = (multMap[lv] || { mult: 0.35 }).mult;
          skillEm[k.code] = {
            mult: m,
            estEm: r2(m * 3),
            freeEstEm: r2(m * 3 * freeShare),
          };
          mSum += m;
          mCnt++;
          if (lv >= 4) hasLead = true;
          else if (lv >= 3) hasReady = true;
        }
        const avgMult = mCnt ? r2(mSum / mCnt) : 0.35;
        const readiness = hasLead ? 'lead' : hasReady ? 'ready' : (mCnt > 0 ? 'junior' : 'unrated');
        return {
          id: e.id, code: e.code, name: e.name, department: e.department, section: e.section,
          exp: e.exp, skillYear: e.skillYear, skillSource: e.skillSource, skills: e.skills, goals: e.goals,
          allocations: e.allocations, planAllocations: e.planAllocations,
          actualAllocPct: e.actualAllocPct, planAllocPct: e.planAllocPct, actualFreePct: e.actualFreePct,
          allocPct: e.allocPct, freePct: e.freePct,
          avgMult,
          estEmQtr: r2(avgMult * 3),
          freeEstEmQtr: r2(avgMult * freeShare * 3),
          readiness,
          skillEm,
        };
      }),
      canManage: sc.isManager,
      canEditMult: sc.canEditMult,
      isManager: sc.isManager,
      myDept: sc.dept,
      mySection: sc.section,
    };
  }

  function multipliersSave(me, body) {
    const sc = scopeOf(me);
    if (!sc.canEditMult) throw err(403, 'Admin only');
    const items = Array.isArray(body.multipliers) ? body.multipliers : null;
    if (!items || items.length !== 5) throw err(400, 'provide all 5 levels (1-5)');
    const seen = new Set();
    for (const m of items) {
      const lv = Number(m.level), mult = Number(m.mult), mn = Number(m.mentor_need), mc = Number(m.mentor_cap);
      if (!Number.isInteger(lv) || lv < 1 || lv > 5 || seen.has(lv)) throw err(400, 'levels must be 1..5');
      seen.add(lv);
      if (!Number.isFinite(mult) || mult < 0.05 || mult > 5) throw err(400, 'multiplier must be between 0.05 and 5');
      if (!Number.isFinite(mn) || mn < 0 || mn > 2) throw err(400, 'mentor_need must be between 0 and 2');
      if (!Number.isInteger(mc) || mc < 0 || mc > 20) throw err(400, 'mentor_cap must be 0..20');
    }
    return tx(() => {
      const st = db.prepare('INSERT INTO plan_multiplier(level,mult,mentor_need,mentor_cap) VALUES (?,?,?,?) ON CONFLICT(level) DO UPDATE SET mult=excluded.mult, mentor_need=excluded.mentor_need, mentor_cap=excluded.mentor_cap');
      for (const m of items) st.run(Number(m.level), r2(Number(m.mult)), r2(Number(m.mentor_need)), Number(m.mentor_cap));
      audit(me.email, 'Updated planning multipliers', 'plan_multiplier', '-', items.map(m => 'L' + m.level + '=' + r2(Number(m.mult))).join(', '));
      return { ok: true, multipliers: getMultipliers() };
    });
  }

  function hydrateProject(p, multMap, year, engCache, loadOpts, ownerMap) {
    const demands = all('SELECT skill_code skillCode, effort_em effortEm, min_lead_level minLeadLevel FROM plan_demand WHERE project_id=? ORDER BY skill_code', p.id);
    const roster = all(`SELECT r.employee_id employeeId, r.skill_code skillCode, r.alloc_pct allocPct, e.code, e.name
      FROM plan_roster r JOIN employee e ON e.id=r.employee_id WHERE r.project_id=? ORDER BY r.skill_code, e.code`, p.id);
    let engById = engCache.get(p.period);
    if (!engById) {
      engById = new Map(loadEngineers(year, p.period, loadOpts).map(e => [e.id, e]));
      engCache.set(p.period, engById);
    }
    const evalRes = evaluateProject(demands, roster, engById, multMap, p.duration_months);
    const gl = p.general_lead_id != null ? one('SELECT id, code, name FROM employee WHERE id=?', p.general_lead_id) : null;
    return {
      id: p.id, name: p.name, subproject: p.subproject || '', scenario: p.scenario, department: p.department, section: p.section,
      period: p.period, startMonth: normStartMonth(p.start_month), startPart: normStartPart(p.start_part), visibility: normVisibility(p.visibility),
      durationMonths: p.duration_months, unit: p.unit, status: p.status, notes: p.notes,
      generalLeadId: gl ? gl.id : null,
      generalLead: gl ? { id: gl.id, code: gl.code, name: gl.name } : null,
      createdBy: p.created_by, createdByName: ownerNameOf(p.created_by, ownerMap), updatedAt: p.updated_at,
      demands, roster, eval: evalRes,
    };
  }

  function projectsGet(me, q, year) {
    const sc = scopeOf(me);
    needCap(sc);
    const includeUnapproved = parseUnapproved(q);
    const loadOpts = { includeUnapproved, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin' };
    const mults = getMultipliers();
    const multMap = multMapOf(mults);
    const engCache = new Map();
    const ownerMap = loadOwnerNameMap();
    const rows = all('SELECT * FROM plan_project ORDER BY updated_at DESC, id DESC').filter(sc.canViewProj);
    const projects = rows.map(p => ({ ...hydrateProject(p, multMap, year, engCache, loadOpts, ownerMap), canEdit: sc.canEditProj(p) }));
    const period = parsePeriod(q);
    const engs = loadEngineers(year, period, loadOpts).filter(sc.canViewEmp).map(e => ({
      id: e.id, code: e.code, name: e.name, department: e.department, section: e.section,
      exp: e.exp, skillYear: e.skillYear, skillSource: e.skillSource, skills: e.skills, goals: e.goals, allocations: e.allocations, allocPct: e.allocPct, freePct: e.freePct,
    }));
    return {
      year,
      period,
      includeUnapproved,
      provisionalCount: engs.filter(e => isProvSrc(e.skillSource)).length,
      periods: periodList(period),
      ewPerEm: EW_PER_EM,
      multipliers: mults,
      skills: activeSkills(year),
      departments: [...new Set(engs.map(e => e.department))].sort(),
      projects,
      engineers: engs,
      canManage: sc.isManager,
      myDept: sc.dept,
      mySection: sc.section,
    };
  }

  function projectsSave(me, body, year) {
    const sc = scopeOf(me);
    needMgr(sc);
    const name = String(body.name || '').trim();
    if (!name || name.length > 80) throw err(400, 'project name is required (max 80 chars)');
    const subproject = String(body.subproject || '').trim().slice(0, 80);
    const scenario = String(body.scenario || 'Baseline').trim().slice(0, 40) || 'Baseline';
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const startMonth = normStartMonth(body.startMonth);
    const startPart = normStartPart(body.startPart);
    const visibility = normVisibility(body.visibility);
    const dur = Number(body.durationMonths);
    if (!Number.isFinite(dur) || dur < 0.25 || dur > 60) throw err(400, 'duration must be 0.25 to 60 months');
    const unit = body.unit === 'EW' ? 'EW' : 'EM';
    const status = ['Draft', 'Active', 'Closed', 'Archived'].includes(body.status) ? body.status : 'Draft';
    const notes = String(body.notes || '').trim().slice(0, 1000);
    let department = String(body.department || '').trim() || (sc.dept || 'All');
    let section = String(body.section || '').trim() || (sc.section || 'All');
    if (sc.role === 'DeptHead') department = sc.dept;
    if (sc.role === 'Approver') { department = sc.dept; section = sc.section; }

    const demands = Array.isArray(body.demands) ? body.demands : [];
    const seenSk = new Set();
    const cleanDem = [];
    for (const d of demands) {
      const code = String(d.skillCode || '').trim().toUpperCase();
      const em = Number(d.effortEm);
      const ml = Number(d.minLeadLevel) || 3;
      if (!code || seenSk.has(code)) continue;
      if (!Number.isFinite(em) || em <= 0 || em > 1000) throw err(400, 'effort for ' + code + ' must be > 0');
      if (!Number.isInteger(ml) || ml < 1 || ml > 5) throw err(400, 'min lead level must be 1..5');
      seenSk.add(code);
      cleanDem.push({ skillCode: code, effortEm: r2(em), minLeadLevel: ml });
    }
    const roster = Array.isArray(body.roster) ? body.roster : [];
    const cleanRos = [];
    const seenRos = new Set();
    for (const r of roster) {
      const eid = Number(r.employeeId), code = String(r.skillCode || '').trim().toUpperCase(), pct = Math.round(Number(r.allocPct));
      if (!Number.isInteger(eid) || !code || !seenSk.has(code)) continue;
      if (!Number.isInteger(pct) || pct < 5 || pct > 100) throw err(400, 'allocation % must be 5..100');
      const key = eid + '|' + code;
      if (seenRos.has(key)) continue;
      seenRos.add(key);
      cleanRos.push({ employeeId: eid, skillCode: code, allocPct: pct });
    }

    const existingId = body.id != null ? Number(body.id) : null;
    let generalLeadId = null;
    if (body.generalLeadId !== undefined && body.generalLeadId !== null && body.generalLeadId !== '') {
      const glRow = one('SELECT id FROM employee WHERE id=? AND active=1', Number(body.generalLeadId));
      if (!glRow) throw err(400, 'selected general lead not found');
      generalLeadId = glRow.id;
    }
    let exRow = null;
    if (existingId) {
      exRow = one('SELECT * FROM plan_project WHERE id=?', existingId);
      if (!exRow) throw err(404, 'project not found');
      if (!sc.canEditProj(exRow)) throw err(403, 'you cannot edit this project');
    }
    if (!sc.canEditProj({ department, section, visibility, created_by: exRow ? exRow.created_by : me.email })) throw err(403, 'project scope is outside your permission');

    const ts = stamp();
    const id = tx(() => {
      let pid = existingId;
      if (pid) {
        run('UPDATE plan_project SET name=?, subproject=?, scenario=?, department=?, section=?, period=?, start_month=?, start_part=?, visibility=?, duration_months=?, unit=?, status=?, notes=?, general_lead_id=?, updated_at=? WHERE id=?',
          name, subproject, scenario, department, section, period, startMonth, startPart, visibility, r2(dur), unit, status, notes, generalLeadId, ts, pid);
        run('DELETE FROM plan_demand WHERE project_id=?', pid);
        run('DELETE FROM plan_roster WHERE project_id=?', pid);
      } else {
        pid = Number(run('INSERT INTO plan_project(name,subproject,scenario,department,section,period,start_month,start_part,visibility,duration_months,unit,status,notes,general_lead_id,created_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
          name, subproject, scenario, department, section, period, startMonth, startPart, visibility, r2(dur), unit, status, notes, generalLeadId, me.email, ts).lastInsertRowid);
      }
      const stD = db.prepare('INSERT INTO plan_demand(project_id,skill_code,effort_em,min_lead_level) VALUES (?,?,?,?)');
      for (const d of cleanDem) stD.run(pid, d.skillCode, d.effortEm, d.minLeadLevel);
      const stR = db.prepare('INSERT INTO plan_roster(project_id,employee_id,skill_code,alloc_pct) VALUES (?,?,?,?)');
      for (const r of cleanRos) stR.run(pid, r.employeeId, r.skillCode, r.allocPct);
      const pLbl = name + (subproject ? ' / ' + subproject : '');
      audit(me.email, existingId ? 'Updated project plan' : 'Created project plan', pLbl + ' (' + scenario + ')', '-', period + ', ' + cleanDem.length + ' skill(s), ' + cleanRos.length + ' assignment(s)');
      return pid;
    });
    const multMap = multMapOf(getMultipliers());
    const loadOpts = { includeUnapproved: !!body.includeUnapproved, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin' };
    const proj = hydrateProject(one('SELECT * FROM plan_project WHERE id=?', id), multMap, year, new Map(), loadOpts);
    return { ok: true, project: { ...proj, canEdit: true } };
  }

  function projectsClone(me, body, year) {
    const sc = scopeOf(me);
    needMgr(sc);
    const ex = one('SELECT * FROM plan_project WHERE id=?', Number(body.id));
    if (!ex) throw err(404, 'project not found');
    if (!sc.canViewProj(ex)) throw err(403, 'not permitted');
    const scenario = String(body.scenario || (ex.scenario + ' copy')).trim().slice(0, 40) || 'Scenario 2';
    const department = sc.role === 'Admin' ? ex.department : sc.dept;
    const section = sc.role === 'Approver' ? sc.section : ex.section;
    const ts = stamp();
    const pid = tx(() => {
      const sub = ex.subproject || '';
      const vis = body.visibility !== undefined ? normVisibility(body.visibility) : normVisibility(ex.visibility);
      const nid = Number(run('INSERT INTO plan_project(name,subproject,scenario,department,section,period,start_month,start_part,visibility,duration_months,unit,status,notes,general_lead_id,created_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        ex.name, sub, scenario, department, section, ex.period, normStartMonth(ex.start_month), normStartPart(ex.start_part), vis, ex.duration_months, ex.unit, 'Draft', ex.notes, ex.general_lead_id, me.email, ts).lastInsertRowid);
      run('INSERT INTO plan_demand(project_id,skill_code,effort_em,min_lead_level) SELECT ?, skill_code, effort_em, min_lead_level FROM plan_demand WHERE project_id=?', nid, ex.id);
      run('INSERT INTO plan_roster(project_id,employee_id,skill_code,alloc_pct) SELECT ?, employee_id, skill_code, alloc_pct FROM plan_roster WHERE project_id=?', nid, ex.id);
      const pLbl = ex.name + (sub ? ' / ' + sub : '');
      audit(me.email, 'Cloned project plan', pLbl + ' (' + scenario + ')', ex.scenario, scenario);
      return nid;
    });
    const multMap = multMapOf(getMultipliers());
    const loadOpts = { includeUnapproved: !!body.includeUnapproved, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin' };
    return { ok: true, project: { ...hydrateProject(one('SELECT * FROM plan_project WHERE id=?', pid), multMap, year, new Map(), loadOpts), canEdit: true } };
  }

  function projectsDelete(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const ex = one('SELECT * FROM plan_project WHERE id=?', Number(body.id));
    if (!ex) throw err(404, 'project not found');
    if (!sc.canEditProj(ex)) throw err(403, 'you cannot delete this project');
    tx(() => {
      run('DELETE FROM plan_project WHERE id=?', ex.id);
      audit(me.email, 'Deleted project plan', ex.name + ' (' + ex.scenario + ')', ex.period, 'deleted');
    });
    return { ok: true };
  }

  function prepareSuggestCtx(me, body, year) {
    const sc = scopeOf(me);
    needCap(sc);
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const dur = Math.max(0.25, Number(body.durationMonths) || 6);
    const deptF = String(body.department || 'All').trim();
    const secF = String(body.section || 'All').trim();
    const includeGrowth = body.includeGrowth !== false;
    const demands = (Array.isArray(body.demands) ? body.demands : []).map(d => ({
      skillCode: String(d.skillCode || '').trim().toUpperCase(),
      effortEm: Math.max(0, Number(d.effortEm) || 0),
      minLeadLevel: Number(d.minLeadLevel) || 3,
    })).filter(d => d.skillCode && d.effortEm > 0);
    const multMap = multMapOf(getMultipliers());
    const loadOpts = { includeUnapproved: !!body.includeUnapproved, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin' };
    const pool = loadEngineers(year, period, loadOpts).filter(sc.canViewEmp).filter(e => {
      if (deptF !== 'All' && e.department !== deptF) return false;
      if (secF !== 'All' && e.section !== secF && (e.department + '/' + e.section) !== secF) return false;
      return true;
    });
    const otherPlansMode = ['active_draft', 'active', 'none'].includes(body.otherPlansMode) ? body.otherPlansMode : 'active_draft';
    const engById = new Map(pool.map(e => [e.id, e]));
    const otherLoads = computeOtherPlanLoads({
      period,
      startMonth: normStartMonth(body.startMonth),
      startPart: normStartPart(body.startPart),
      durationMonths: dur,
      excludeProjectId: body.excludeProjectId != null ? Number(body.excludeProjectId) : null,
      excludeName: body.name || '',
      excludeSubproject: body.subproject || '',
      mode: otherPlansMode,
      engById,
    });
    const effFreeOf = e => Math.max(0, e.freePct - ((otherLoads.get(e.id) || {}).otherPlanPct || 0));
    const effPool = pool.map(e => ({ ...e, freePct: effFreeOf(e) }));
    const otherLoadedCount = [...otherLoads.values()].filter(x => x.otherPlanPct > 0).length;
    return { period, dur, includeGrowth, demands, multMap, pool, engById, otherPlansMode, otherLoadedCount, effFreeOf, effPool };
  }

  function buildStrategyRoster(strategy, demands, dur, pool, multMap, effFreeOf, includeGrowth) {
    const hasFree = pool.some(e => effFreeOf(e) > 0);
    const rem = new Map(pool.map(e => [e.id, hasFree ? effFreeOf(e) : 100]));
    const roster = [];
    const pickPct = avail => (avail >= 100 ? 100 : avail >= 75 ? 75 : avail >= 50 ? 50 : avail >= 25 ? 25 : 0);

    for (const d of demands) {
      const needSpeed = d.effortEm / dur;
      let curSpeed = 0, hasLead = false;
      const used = new Set();
      const addEmp = (e, maxPct) => {
        const avail = rem.get(e.id) || 0;
        const pct = pickPct(Math.min(avail, maxPct));
        if (pct < 25 || used.has(e.id)) return false;
        const lv = e.skills[d.skillCode] || 1;
        const mult = (multMap[lv] || { mult: 0.35 }).mult;
        roster.push({ employeeId: e.id, code: e.code, name: e.name, skillCode: d.skillCode, allocPct: pct });
        rem.set(e.id, avail - pct);
        used.add(e.id);
        curSpeed += mult * (pct / 100);
        if (lv >= d.minLeadLevel) hasLead = true;
        return true;
      };

      if (strategy === 'best') {
        const target = needSpeed * 1.25;
        const leads = pool.filter(e => (e.skills[d.skillCode] || 0) >= d.minLeadLevel && (rem.get(e.id) || 0) >= 25)
          .sort((a, b) => (b.skills[d.skillCode] || 0) - (a.skills[d.skillCode] || 0) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
        if (leads.length) addEmp(leads[0], needSpeed < 0.4 ? 50 : 100);
        const execs = pool.filter(e => !used.has(e.id) && (e.skills[d.skillCode] || 0) >= 3 && (rem.get(e.id) || 0) >= 25)
          .sort((a, b) => (b.skills[d.skillCode] || 0) - (a.skills[d.skillCode] || 0) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
        for (const e of execs) {
          if (curSpeed >= target) break;
          const lv = e.skills[d.skillCode] || 3;
          const m = (multMap[lv] || { mult: 1 }).mult;
          const gap = Math.max(0.25, target - curSpeed);
          const wantPct = Math.min(100, Math.ceil((gap / m) * 4) * 25);
          addEmp(e, wantPct);
        }
        if (curSpeed < needSpeed) {
          const rest = pool.filter(e => !used.has(e.id) && (e.skills[d.skillCode] || 0) >= 1 && (rem.get(e.id) || 0) >= 25)
            .sort((a, b) => (b.skills[d.skillCode] || 0) - (a.skills[d.skillCode] || 0) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
          for (const e of rest) {
            if (curSpeed >= needSpeed) break;
            addEmp(e, 100);
          }
        }
        continue;
      }

      if (strategy === 'worst') {
        const target = Math.max(0.2, needSpeed * 0.72);
        const juniors = pool.filter(e => {
          const lv = e.skills[d.skillCode];
          return lv != null && lv <= 2 && (rem.get(e.id) || 0) >= 25;
        }).sort((a, b) => (a.skills[d.skillCode] || 1) - (b.skills[d.skillCode] || 1) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
        let jrPicked = 0;
        for (const e of juniors) {
          if (jrPicked >= 2 || curSpeed >= target) break;
          if (addEmp(e, jrPicked === 0 ? 75 : 50)) jrPicked++;
        }
        if (curSpeed < target) {
          const mids = pool.filter(e => !used.has(e.id) && e.skills[d.skillCode] === 3 && (rem.get(e.id) || 0) >= 25)
            .sort((a, b) => (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
          for (const e of mids) {
            if (curSpeed >= target) break;
            addEmp(e, 50);
          }
        }
        if (curSpeed < target) {
          const seniors = pool.filter(e => !used.has(e.id) && (e.skills[d.skillCode] || 0) >= 4 && (rem.get(e.id) || 0) >= 25)
            .sort((a, b) => (a.skills[d.skillCode] || 4) - (b.skills[d.skillCode] || 4) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
          for (const e of seniors) {
            if (curSpeed >= target) break;
            addEmp(e, 50);
          }
        }
        if (curSpeed <= 0.01) {
          const anyAvail = pool.filter(e => !used.has(e.id) && (rem.get(e.id) || 0) >= 25)
            .sort((a, b) => (a.skills[d.skillCode] || 0) - (b.skills[d.skillCode] || 0) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
          if (anyAvail.length) addEmp(anyAvail[0], 50);
        }
        continue;
      }

      // 'typical' (balanced): lead + optional growth pick + L3+ executors + fallback
      const leads = pool.filter(e => (e.skills[d.skillCode] || 0) >= d.minLeadLevel && (rem.get(e.id) || 0) >= 25)
        .sort((a, b) => (b.skills[d.skillCode] || 0) - (a.skills[d.skillCode] || 0) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
      if (leads.length) addEmp(leads[0], needSpeed < 0.75 ? 50 : 100);
      if (includeGrowth && hasLead && curSpeed < needSpeed) {
        const growth = pool.filter(e => !used.has(e.id) && e.skills[d.skillCode] === 2 && (e.goals[d.skillCode] || 0) >= 3 && (rem.get(e.id) || 0) >= 25)
          .sort((a, b) => (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
        if (growth.length) addEmp(growth[0], 50);
      }
      const execs = pool.filter(e => !used.has(e.id) && (e.skills[d.skillCode] || 0) >= 3 && (rem.get(e.id) || 0) >= 25)
        .sort((a, b) => (b.skills[d.skillCode] || 0) - (a.skills[d.skillCode] || 0) || (rem.get(b.id) || 0) - (rem.get(a.id) || 0));
      for (const e of execs) {
        if (curSpeed >= needSpeed) break;
        const lv = e.skills[d.skillCode] || 3;
        const m = (multMap[lv] || { mult: 1 }).mult;
        const gap = Math.max(0.25, needSpeed - curSpeed);
        const wantPct = Math.min(100, Math.ceil((gap / m) * 4) * 25);
        addEmp(e, wantPct);
      }
      if (curSpeed < needSpeed) {
        const l2s = pool.filter(e => !used.has(e.id) && (e.skills[d.skillCode] || 0) >= 1 && (rem.get(e.id) || 0) >= 25)
          .sort((a, b) => (b.skills[d.skillCode] || 0) - (a.skills[d.skillCode] || 0));
        for (const e of l2s) {
          if (curSpeed >= needSpeed) break;
          addEmp(e, 100);
        }
      }
    }
    return roster;
  }

  function projectsSuggest(me, body, year) {
    const ctx = prepareSuggestCtx(me, body, year);
    const roster = buildStrategyRoster('typical', ctx.demands, ctx.dur, ctx.pool, ctx.multMap, ctx.effFreeOf, ctx.includeGrowth);
    const generalLeadSuggestions = recommendGeneralLeads(ctx.demands, ctx.effPool);
    return {
      ok: true,
      roster,
      otherPlansMode: ctx.otherPlansMode,
      otherLoadedCount: ctx.otherLoadedCount,
      generalLeadSuggestions,
      generalLeadId: generalLeadSuggestions.length ? generalLeadSuggestions[0].employeeId : null,
      eval: evaluateProject(ctx.demands, roster, ctx.engById, ctx.multMap, ctx.dur),
    };
  }

  function projectsSuggestPlans(me, body, year) {
    const ctx = prepareSuggestCtx(me, body, year);
    const leadRecs = recommendGeneralLeads(ctx.demands, ctx.effPool);
    const defs = [
      { key: 'best', label: 'Best plan', tagline: 'Senior-led, fast delivery, minimal mentoring overhead.' },
      { key: 'typical', label: 'Typical plan', tagline: 'Balanced lead + executor mix with optional growth pick.' },
      { key: 'worst', label: 'Worst plan', tagline: 'Constrained senior bandwidth, junior-heavy risk baseline.' },
    ];
    const plans = {};
    for (const def of defs) {
      const roster = buildStrategyRoster(def.key, ctx.demands, ctx.dur, ctx.pool, ctx.multMap, ctx.effFreeOf, ctx.includeGrowth);
      const ev = evaluateProject(ctx.demands, roster, ctx.engById, ctx.multMap, ctx.dur);
      const planFte = r2(roster.reduce((s, r) => s + (Number(r.allocPct) || 0), 0) / 100);
      let gl = null;
      if (def.key === 'worst' && roster.length) {
        const assignedIds = [...new Set(roster.map(r => Number(r.employeeId)))];
        const ranked = assignedIds.map(id => ctx.engById.get(id)).filter(Boolean)
          .sort((a, b) => {
            const avg = e => {
              const vals = ctx.demands.map(d => e.skills[d.skillCode] || 0);
              return vals.length ? vals.reduce((s, v) => s + v, 0) / vals.length : 0;
            };
            return avg(b) - avg(a) || a.name.localeCompare(b.name);
          });
        if (ranked.length) gl = { id: ranked[0].id, code: ranked[0].code, name: ranked[0].name };
      }
      if (!gl && leadRecs.length) {
        const pick = def.key === 'worst' ? leadRecs[Math.min(leadRecs.length - 1, 2)] : leadRecs[0];
        gl = { id: pick.employeeId, code: pick.code, name: pick.name };
      }
      plans[def.key] = {
        key: def.key,
        label: def.label,
        tagline: def.tagline,
        roster,
        planFte,
        generalLeadId: gl ? gl.id : null,
        generalLead: gl,
        eval: ev,
        deltaMonths: ev.estMonths != null ? r1(ev.estMonths - ctx.dur) : null,
      };
    }
    return {
      ok: true,
      otherPlansMode: ctx.otherPlansMode,
      otherLoadedCount: ctx.otherLoadedCount,
      plans,
    };
  }

  function projectsApplyAllocations(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const id = Number(body.id);
    const ex = one('SELECT * FROM plan_project WHERE id=?', id);
    if (!ex) throw err(404, 'project not found');
    if (!sc.canEditProj(ex)) throw err(403, 'you cannot sync this project plan');
    if (normVisibility(ex.visibility) === 'private') throw err(400, 'private plans do not occupy resources; switch visibility to Public before syncing to Allocations');
    const ros = all('SELECT employee_id, SUM(alloc_pct) pct FROM plan_roster WHERE project_id=? GROUP BY employee_id', ex.id);
    if (!ros.length) throw err(400, 'no engineers assigned to sync');
    const projName = projFullLabel(ex.name, ex.subproject).slice(0, 60);
    const targetKey = normKey(projName);
    const period = ex.period;
    const overbooked = [], skipped = [];
    let updated = 0;
    tx(() => {
      for (const r of ros) {
        const pct = Math.min(100, Math.round(Number(r.pct) || 0));
        if (pct <= 0) continue;
        const e = one("SELECT * FROM employee WHERE id=? AND role='Engineer' AND active=1", Number(r.employee_id));
        if (!e || !sc.canManageEmp(e)) {
          skipped.push({ code: e ? e.code : String(r.employee_id), name: e ? e.name : ('#' + r.employee_id), reason: 'out of your scope' });
          continue;
        }
        const curRows = all('SELECT project_name project, pct FROM plan_allocation WHERE employee_id=? AND period=?', e.id, period);
        const merged = curRows.filter(x => normKey(x.project) !== targetKey).map(x => ({ project: x.project, pct: x.pct }));
        merged.push({ project: projName, pct });
        const newTotal = merged.reduce((s, x) => s + x.pct, 0);
        if (newTotal > 150) {
          skipped.push({ code: e.code, name: e.name, reason: 'total ' + newTotal + '% exceeds 150% limit' });
          continue;
        }
        replaceAllocations(e.id, period, merged, me.email);
        updated++;
        if (newTotal > 100) overbooked.push({ code: e.code, name: e.name, totalPct: newTotal });
      }
      audit(me.email, 'Synced plan to allocations', projName + ' (' + period + ')', '-', updated + ' updated' + (overbooked.length ? ', ' + overbooked.length + ' overbooked' : '') + (skipped.length ? ', ' + skipped.length + ' skipped' : ''));
    });
    return { ok: true, period, projectName: projName, updated, overbooked, skipped };
  }

  function flushProjectAllocations(ex, sc) {
    const projName = projFullLabel(ex.name, ex.subproject).slice(0, 60);
    const targetKey = normKey(projName);
    const rawNameKey = !String(ex.subproject || '').trim() ? normKey(ex.name) : null;
    const periods = spannedPeriods(ex.period, ex.duration_months, ex.start_month, ex.start_part);
    let flushedRows = 0;
    const flushedEmpIds = new Set();
    if (periods.length) {
      const marks = periods.map(() => '?').join(',');
      const rows = all(`SELECT a.employee_id, a.period, a.project_name, e.department, e.section
        FROM plan_allocation a JOIN employee e ON e.id=a.employee_id
        WHERE a.period IN (${marks}) AND e.active=1`, ...periods);
      for (const r of rows) {
        if (!sc.canManageEmp(r)) continue;
        const rk = normKey(r.project_name);
        if (rk === targetKey || (rawNameKey && rk === rawNameKey)) {
          run('DELETE FROM plan_allocation WHERE employee_id=? AND period=? AND project_name=?', r.employee_id, r.period, r.project_name);
          flushedRows++;
          flushedEmpIds.add(Number(r.employee_id));
        }
      }
    }
    return { flushedRows, flushedEmpIds };
  }

  function projectsSetStatus(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const status = String(body.status || '').trim();
    if (!['Draft', 'Active', 'Closed', 'Archived'].includes(status)) throw err(400, 'status must be Draft, Active, Closed, or Archived');
    const isSingle = !Array.isArray(body.ids);
    const rawIds = isSingle ? [Number(body.id)] : body.ids.map(Number);
    const ids = [...new Set(rawIds.filter(n => Number.isInteger(n) && n > 0))];
    if (!ids.length) throw err(400, 'project id(s) required');
    if (ids.length > 50) throw err(400, 'too many projects (max 50)');
    const flushAllocations = !!body.flushAllocations && (status === 'Closed' || status === 'Archived');

    const targets = [], skipped = [];
    for (const id of ids) {
      const ex = one('SELECT * FROM plan_project WHERE id=?', id);
      if (!ex) {
        if (isSingle) throw err(404, 'project not found');
        skipped.push({ id, reason: 'not found' });
        continue;
      }
      if (!sc.canEditProj(ex)) {
        if (isSingle) throw err(403, 'you cannot update this project');
        skipped.push({ id, name: projFullLabel(ex.name, ex.subproject), reason: 'out of your scope' });
        continue;
      }
      targets.push(ex);
    }

    let updated = 0, flushedRows = 0;
    const flushedEmpIds = new Set();
    const ts = stamp();
    tx(() => {
      for (const ex of targets) {
        run('UPDATE plan_project SET status=?, updated_at=? WHERE id=?', status, ts, ex.id);
        updated++;
        let flushedForProj = 0;
        if (flushAllocations) {
          const fl = flushProjectAllocations(ex, sc);
          flushedForProj = fl.flushedRows;
          flushedRows += fl.flushedRows;
          for (const eid of fl.flushedEmpIds) flushedEmpIds.add(eid);
        }
        audit(
          me.email,
          status === 'Closed' ? 'Closed project plan' : 'Updated project status',
          projFullLabel(ex.name, ex.subproject) + ' (' + ex.scenario + ')',
          ex.status,
          status + (flushedForProj ? ' (flushed ' + flushedForProj + ' allocation row(s))' : '')
        );
      }
    });
    return { ok: true, status, updated, flushedRows, flushedEngineers: flushedEmpIds.size, skipped };
  }

  function projectsSetVisibility(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const rawVis = String(body.visibility || '').trim().toLowerCase();
    if (rawVis !== 'public' && rawVis !== 'private') throw err(400, 'visibility must be public or private');
    const ex = one('SELECT * FROM plan_project WHERE id=?', Number(body.id));
    if (!ex) throw err(404, 'project not found');
    if (!sc.canEditProj(ex)) throw err(403, 'you cannot update this project');
    const flushAllocations = rawVis === 'private' && !!body.flushAllocations;
    const ts = stamp();
    let flushedRows = 0;
    let flushedEmpIds = new Set();
    tx(() => {
      run('UPDATE plan_project SET visibility=?, updated_at=? WHERE id=?', rawVis, ts, ex.id);
      if (flushAllocations) {
        const fl = flushProjectAllocations(ex, sc);
        flushedRows = fl.flushedRows;
        flushedEmpIds = fl.flushedEmpIds;
      }
      audit(
        me.email,
        'Updated project visibility',
        projFullLabel(ex.name, ex.subproject) + ' (' + ex.scenario + ')',
        normVisibility(ex.visibility),
        rawVis + (flushedRows ? ' (flushed ' + flushedRows + ' allocation row(s))' : '')
      );
    });
    return { ok: true, id: ex.id, visibility: rawVis, flushedRows, flushedEngineers: flushedEmpIds.size };
  }

  // ---------- allocations & self-update approval flow ----------
  function cleanAllocItems(items) {
    if (!Array.isArray(items)) throw err(400, 'items list required');
    if (items.length > 10) throw err(400, 'maximum 10 project rows per engineer');
    const byName = new Map();
    for (const it of items) {
      const proj = String((it && (it.project || it.project_name)) || '').trim().slice(0, 60);
      const pct = Math.round(Number(it && it.pct));
      if (!proj) continue;
      if (!Number.isInteger(pct) || pct < 0 || pct > 100) throw err(400, 'percentage must be 0..100 for ' + proj);
      if (pct === 0) continue;
      byName.set(proj, Math.min(100, (byName.get(proj) || 0) + pct));
    }
    const out = [...byName.entries()].map(([project, pct]) => ({ project, pct }));
    const total = out.reduce((s, x) => s + x.pct, 0);
    if (total > 150) throw err(400, 'total allocation cannot exceed 150%');
    return out;
  }

  function replaceAllocations(empId, period, items, actorEmail) {
    const ts = stamp();
    run('DELETE FROM plan_allocation WHERE employee_id=? AND period=?', empId, period);
    const st = db.prepare('INSERT INTO plan_allocation(employee_id,period,project_name,pct,updated_by,updated_at) VALUES (?,?,?,?,?,?)');
    for (const it of items) st.run(empId, period, it.project, it.pct, actorEmail, ts);
  }

  function computeAssignedPeriodsForEmp(empId) {
    const curP = defaultPeriod();
    const byP = new Map();
    const ensure = p => {
      let e = byP.get(p);
      if (!e) { e = { actualNames: new Set(), actualCount: 0, actualPct: 0, planPairs: new Set(), planCount: 0, draftCount: 0, planPct: 0 }; byP.set(p, e); }
      return e;
    };
    for (const r of all('SELECT period, project_name, pct FROM plan_allocation WHERE employee_id=? AND pct > 0', empId)) {
      if (!isPeriod(r.period)) continue;
      const e = ensure(r.period);
      e.actualCount++;
      e.actualPct += Math.round(Number(r.pct) || 0);
      e.actualNames.add(normKey(r.project_name));
    }
    const projs = all(`SELECT p.id, p.name, p.subproject, p.status, p.period, p.start_month, p.start_part, p.duration_months, SUM(r.alloc_pct) pct
      FROM plan_roster r
      JOIN plan_project p ON p.id = r.project_id
      WHERE r.employee_id = ? AND p.status IN ('Active','Draft') AND p.visibility = 'public' AND r.alloc_pct > 0
      GROUP BY p.id
      ORDER BY CASE p.status WHEN 'Active' THEN 0 ELSE 1 END, p.updated_at DESC, p.id DESC`, empId);
    for (const p of projs) {
      const spanned = spannedPeriods(p.period, p.duration_months, p.start_month, p.start_part);
      const pair = normKey(p.name) + '|' + normKey(p.subproject);
      const fullN = normKey(projFullLabel(p.name, p.subproject));
      const baseN = normKey(p.name);
      const pct = Math.round(Number(p.pct) || 0);
      for (const qp of spanned) {
        const e = ensure(qp);
        if (e.planPairs.has(pair)) continue;
        e.planPairs.add(pair);
        if (e.actualNames.has(fullN) || (!p.subproject && e.actualNames.has(baseN))) continue;
        e.planCount++;
        if (p.status === 'Draft') e.draftCount++;
        e.planPct += pct;
      }
    }
    return [...byP.entries()]
      .filter(([, v]) => v.actualCount > 0 || v.planCount > 0)
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([period, v]) => ({
        period,
        actualCount: v.actualCount,
        planCount: v.planCount,
        draftCount: v.draftCount,
        actualPct: v.actualPct,
        planPct: v.planPct,
        totalPct: v.actualPct + v.planPct,
        isCurrent: period === curP,
        isUpcoming: period > curP,
      }));
  }

  function allocationsGet(me, q, year) {
    const sc = scopeOf(me);
    const period = parsePeriod(q);
    const includeUnapproved = sc.isManager && parseUnapproved(q);
    const planMode = parsePlanMode(q, 'active_draft');
    const deptF = String(q.get('department') || 'All').trim();
    const secF = String(q.get('section') || 'All').trim();
    const allEngs = loadEngineers(year, period, { includeUnapproved, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin', planMode });
    const reqRows = new Map(all('SELECT * FROM plan_alloc_request WHERE period=?', period).map(r => [r.employee_id, r]));
    const parseSub = r => {
      if (!r || !r.submitted_json) return null;
      try { return JSON.parse(r.submitted_json); } catch (_) { return null; }
    };
    const fmtReq = r => r ? {
      status: r.status, requestedBy: r.requested_by, requestedAt: r.requested_at,
      submittedItems: parseSub(r), submittedAt: r.submitted_at, note: r.note || '',
      decidedBy: r.decided_by || '', decidedAt: r.decided_at || '', decisionComment: r.decision_comment || '',
    } : null;

    const knownProjects = [...new Set(
      all(`SELECT DISTINCT name n FROM plan_project WHERE name<>''
        UNION SELECT DISTINCT (name || ' / ' || subproject) n FROM plan_project WHERE name<>'' AND subproject<>''
        UNION SELECT DISTINCT project_name n FROM plan_allocation WHERE project_name<>''`).map(r => r.n)
    )].sort((a, b) => a.localeCompare(b));
    const assignedPeriods = me && me.id > 0 ? computeAssignedPeriodsForEmp(me.id) : [];
    const mergedPeriods = [...new Set(periodList(period).concat(assignedPeriods.map(x => x.period)))].sort();

    if (!sc.isManager) {
      const own = allEngs.find(e => e.id === me.id);
      return {
        year, period, periods: mergedPeriods, assignedPeriods, planMode, canManage: false, selfOnly: true,
        knownProjects,
        engineers: own ? [{
          id: own.id, code: own.code, name: own.name, email: own.email,
          department: own.department, section: own.section,
          allocations: own.allocations, planAllocations: own.planAllocations,
          actualAllocPct: own.actualAllocPct, planAllocPct: own.planAllocPct, actualFreePct: own.actualFreePct,
          allocPct: own.allocPct, freePct: own.freePct, request: fmtReq(reqRows.get(own.id)),
        }] : [],
        pendingApprovals: [],
        supplyDemand: [],
        departments: own ? [own.department] : [],
        sections: own ? [own.section] : [],
      };
    }

    const visibleEngs = allEngs.filter(sc.canViewEmp);
    const departments = [...new Set(visibleEngs.map(e => e.department))].sort();
    const sections = [...new Set(visibleEngs.map(e => e.department === 'Default' ? e.section : e.department + '/' + e.section))].sort();
    const filtered = visibleEngs.filter(e => {
      if (deptF !== 'All' && e.department !== deptF) return false;
      const sk = e.department === 'Default' ? e.section : e.department + '/' + e.section;
      if (secF !== 'All' && sk !== secF && e.section !== secF) return false;
      return true;
    });

    const engineers = filtered.map(e => ({
      id: e.id, code: e.code, name: e.name, email: e.email,
      department: e.department, section: e.section,
      allocations: e.allocations, planAllocations: e.planAllocations,
      actualAllocPct: e.actualAllocPct, planAllocPct: e.planAllocPct, actualFreePct: e.actualFreePct,
      allocPct: e.allocPct, freePct: e.freePct,
      canEdit: sc.canManageEmp(e),
      request: fmtReq(reqRows.get(e.id)),
    }));

    const pendingApprovals = allEngs
      .filter(e => sc.canManageEmp(e) && (sc.role === 'Admin' || e.id !== me.id))
      .map(e => ({ e, r: reqRows.get(e.id) }))
      .filter(x => x.r && x.r.status === 'Submitted')
      .map(x => ({
        code: x.e.code, name: x.e.name, department: x.e.department, section: x.e.section,
        period, submittedItems: parseSub(x.r) || [], note: x.r.note || '',
        submittedAt: x.r.submitted_at, current: x.e.allocations,
      }));

    // Supply vs. Demand for the selected period (in standard EM capacity per quarter = 3 months)
    const multMap = multMapOf(getMultipliers());
    const skills = activeSkills(year);
    const qStartA = periodToMonth(period);
    const qEndA = qStartA != null ? qStartA + 3 : null;
    const projRows = all("SELECT * FROM plan_project WHERE status IN ('Draft','Active') AND visibility='public'").filter(sc.canViewProj);
    const demandBySkill = {};
    for (const pr of projRows) {
      const pStart = planStartMonth(pr.period, pr.start_month, pr.start_part);
      const durM = Math.max(0.25, Number(pr.duration_months) || 3);
      if (pStart == null || qStartA == null) continue;
      const ov = Math.min(qEndA, pStart + durM) - Math.max(qStartA, pStart);
      if (ov <= TIME_EPS) continue;
      const qShare = Math.min(1, ov / durM);
      for (const d of all('SELECT skill_code, effort_em FROM plan_demand WHERE project_id=?', pr.id)) {
        demandBySkill[d.skill_code] = (demandBySkill[d.skill_code] || 0) + d.effort_em * qShare;
      }
    }
    const supplyDemand = skills.map(k => {
      let supplyEm = 0, freeEm = 0;
      for (const e of filtered) {
        const lv = e.skills[k.code];
        if (lv == null) continue;
        const m = (multMap[lv] || { mult: 0.35 }).mult;
        supplyEm += m * 3; // 3 months per quarter
        freeEm += m * 3 * (e.freePct / 100);
      }
      const demandEm = demandBySkill[k.code] || 0;
      return {
        skill: k.code, name: k.name,
        supplyEm: r2(supplyEm), freeEm: r2(freeEm), demandEm: r2(demandEm),
        utilPct: supplyEm > 0 ? Math.round((demandEm / supplyEm) * 100) : 0,
      };
    });

    return {
      year, period, prevPeriod: prevPeriod(period), periods: mergedPeriods, assignedPeriods,
      includeUnapproved, planMode,
      provisionalCount: filtered.filter(e => isProvSrc(e.skillSource)).length,
      canManage: true, selfOnly: false, knownProjects,
      departments, sections, engineers, pendingApprovals, supplyDemand,
    };
  }

  function allocationsSave(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const e = one("SELECT * FROM employee WHERE code=? AND active=1", String(body.code || ''));
    if (!e) throw err(404, 'engineer not found');
    if (!sc.canManageEmp(e)) throw err(403, 'you can only manage allocations in your scope');
    const items = cleanAllocItems(body.items);
    tx(() => {
      replaceAllocations(e.id, period, items, me.email);
      audit(me.email, 'Updated allocation', e.name + ' (' + period + ')', '-', items.map(x => x.project + ' ' + x.pct + '%').join(', ') || 'cleared');
    });
    return { ok: true, period, items, allocPct: items.reduce((s, x) => s + x.pct, 0) };
  }

  function allocationsCopyPrev(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const from = isPeriod(body.fromPeriod) ? body.fromPeriod : prevPeriod(period);
    const overwrite = body.overwrite === true;
    const engs = all("SELECT * FROM employee WHERE role='Engineer' AND active=1").filter(sc.canManageEmp);
    let copied = 0;
    tx(() => {
      const ts = stamp();
      const st = db.prepare('INSERT OR REPLACE INTO plan_allocation(employee_id,period,project_name,pct,updated_by,updated_at) VALUES (?,?,?,?,?,?)');
      for (const e of engs) {
        const src = all('SELECT project_name, pct FROM plan_allocation WHERE employee_id=? AND period=?', e.id, from);
        if (!src.length) continue;
        const hasDst = one('SELECT COUNT(*) c FROM plan_allocation WHERE employee_id=? AND period=?', e.id, period).c > 0;
        if (hasDst && !overwrite) continue;
        if (overwrite) run('DELETE FROM plan_allocation WHERE employee_id=? AND period=?', e.id, period);
        for (const r of src) st.run(e.id, period, r.project_name, r.pct, me.email, ts);
        copied++;
      }
      audit(me.email, 'Copied allocations', period, from, copied + ' engineer(s) copied');
    });
    return { ok: true, fromPeriod: from, period, copied };
  }

  function parseCsv(text) {
    text = String(text || '').replace(/^\uFEFF/, '');
    const first = text.split(/\r?\n/, 1)[0] || '';
    const sep = (first.match(/;/g) || []).length > (first.match(/,/g) || []).length ? ';' : ',';
    const rows = []; let row = [], cur = '', q = false;
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (q) { if (c === '"') { if (text[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += c; }
      else if (c === '"') q = true;
      else if (c === sep) { row.push(cur); cur = ''; }
      else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(cur); cur = ''; rows.push(row); row = []; }
      else cur += c;
    }
    if (cur !== '' || row.length) { row.push(cur); rows.push(row); }
    return rows.filter(r => r.some(x => String(x).trim() !== ''));
  }

  function allocationsImport(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const rows = parseCsv(body.csv);
    if (rows.length < 2) throw err(400, 'CSV needs header (email, project, period, pct) and at least one row');
    if (rows.length > 501) throw err(400, 'too many rows (max 500)');
    const norm = s => String(s || '').trim().toLowerCase().replace(/[^a-z]/g, '');
    const head = rows[0].map(h => {
      const n = norm(h);
      if (n === 'email' || n === 'mail') return 'email';
      if (n === 'project' || n === 'projectname' || n === 'task') return 'project';
      if (n === 'period' || n === 'quarter') return 'period';
      if (n === 'pct' || n === 'percent' || n === 'allocation' || n === 'alloc') return 'pct';
      return null;
    });
    if (!head.includes('email') || !head.includes('project') || !head.includes('pct')) {
      throw err(400, 'header must contain email, project, pct (optional: period)');
    }
    const defPer = isPeriod(body.period) ? body.period : defaultPeriod();
    const emps = new Map(all('SELECT * FROM employee WHERE active=1').map(e => [e.email.toLowerCase(), e]));
    const grouped = new Map();
    const errors = [];
    rows.slice(1).forEach((cells, i) => {
      const o = {}; head.forEach((k, j) => { if (k) o[k] = String(cells[j] == null ? '' : cells[j]).trim(); });
      const line = i + 2;
      const e = emps.get((o.email || '').toLowerCase());
      if (!e) { errors.push('line ' + line + ': email not found (' + o.email + ')'); return; }
      if (!sc.canManageEmp(e)) { errors.push('line ' + line + ': ' + e.email + ' is outside your scope'); return; }
      const per = o.period ? o.period.toUpperCase() : defPer;
      if (!isPeriod(per)) { errors.push('line ' + line + ': invalid period (' + per + ', use YYYY-Q1..Q4)'); return; }
      const pct = Math.round(Number(o.pct));
      if (!o.project || !Number.isInteger(pct) || pct < 0 || pct > 100) { errors.push('line ' + line + ': invalid project/pct'); return; }
      const k = e.id + '|' + per;
      if (!grouped.has(k)) grouped.set(k, { emp: e, period: per, items: [] });
      grouped.get(k).items.push({ project: o.project, pct });
    });
    if (body.apply !== true || errors.length) {
      return { ok: true, applied: false, groups: grouped.size, rows: rows.length - 1, errors: errors.slice(0, 15) };
    }
    tx(() => {
      for (const g of grouped.values()) {
        const cleaned = cleanAllocItems(g.items);
        replaceAllocations(g.emp.id, g.period, cleaned, me.email);
      }
      audit(me.email, 'Imported allocations CSV', defPer, '-', grouped.size + ' engineer-period group(s)');
    });
    return { ok: true, applied: true, groups: grouped.size, rows: rows.length - 1, errors: [] };
  }

  function allocationsRequestUpdate(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const note = String(body.note || '').trim().slice(0, 400);
    let targets = all("SELECT * FROM employee WHERE role='Engineer' AND active=1").filter(sc.canManageEmp);
    if (body.all !== true) {
      const codes = new Set((Array.isArray(body.codes) ? body.codes : []).map(String));
      targets = targets.filter(e => codes.has(e.code));
    }
    if (!targets.length) throw err(400, 'no engineers selected in your scope');
    const ts = stamp();
    tx(() => {
      const st = db.prepare(`INSERT INTO plan_alloc_request(employee_id,period,status,requested_by,requested_at,submitted_json,submitted_at,note,decided_by,decided_at,decision_comment)
        VALUES (?,?,'Requested',?,?,NULL,NULL,?,NULL,NULL,NULL)
        ON CONFLICT(employee_id,period) DO UPDATE SET status='Requested', requested_by=excluded.requested_by, requested_at=excluded.requested_at, note=excluded.note, decided_by=NULL, decided_at=NULL, decision_comment=NULL`);
      for (const e of targets) st.run(e.id, period, me.email, ts, note);
      audit(me.email, 'Requested allocation update', period, '-', targets.length + ' engineer(s)' + (note ? ' (' + note + ')' : ''));
    });
    return { ok: true, period, requested: targets.length };
  }

  function allocationsSubmitSelf(me, body) {
    if (!me || me.role === 'Guest' || me.id < 0) throw err(403, 'sign in as an engineer to submit');
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const req = one('SELECT * FROM plan_alloc_request WHERE employee_id=? AND period=?', me.id, period);
    if (!req || (req.status !== 'Requested' && req.status !== 'Rejected')) {
      throw err(409, 'your manager has not requested an allocation update for ' + period);
    }
    const items = cleanAllocItems(body.items);
    const note = String(body.note || '').trim().slice(0, 400);
    const ts = stamp();
    tx(() => {
      run("UPDATE plan_alloc_request SET status='Submitted', submitted_json=?, submitted_at=?, note=? WHERE employee_id=? AND period=?",
        JSON.stringify(items), ts, note, me.id, period);
      audit(me.email, 'Submitted allocation update', me.name + ' (' + period + ')', req.status, items.map(x => x.project + ' ' + x.pct + '%').join(', ') || '0%');
    });
    return { ok: true, period, status: 'Submitted', items };
  }

  function allocationsDecide(me, body) {
    const sc = scopeOf(me);
    needMgr(sc);
    const period = isPeriod(body.period) ? body.period : defaultPeriod();
    const e = one("SELECT * FROM employee WHERE code=? AND active=1", String(body.code || ''));
    if (!e) throw err(404, 'engineer not found');
    if (!sc.canManageEmp(e)) throw err(403, 'you can only decide requests in your scope');
    if (e.id === me.id && sc.role !== 'Admin' && !isTestAdmin(me)) throw err(403, 'you cannot approve your own allocation update');
    const req = one('SELECT * FROM plan_alloc_request WHERE employee_id=? AND period=?', e.id, period);
    if (!req || req.status !== 'Submitted') throw err(409, 'no submitted allocation update waiting for approval');
    const decision = body.decision;
    if (decision !== 'Approved' && decision !== 'Rejected') throw err(400, 'decision must be Approved or Rejected');
    const comment = String(body.comment || '').trim().slice(0, 400);
    if (decision === 'Rejected' && !comment) throw err(400, 'a comment is required when returning an allocation update');
    const ts = stamp();
    return tx(() => {
      if (decision === 'Approved') {
        const rawItems = Array.isArray(body.items) ? body.items : (req.submitted_json ? JSON.parse(req.submitted_json) : []);
        const items = cleanAllocItems(rawItems);
        replaceAllocations(e.id, period, items, me.email);
        run("UPDATE plan_alloc_request SET status='Approved', decided_by=?, decided_at=?, decision_comment=? WHERE employee_id=? AND period=?",
          me.email, ts, comment, e.id, period);
        audit(me.email, 'Approved allocation update', e.name + ' (' + period + ')', 'Submitted', items.map(x => x.project + ' ' + x.pct + '%').join(', ') || '0%');
        return { ok: true, decision, items };
      }
      run("UPDATE plan_alloc_request SET status='Rejected', decided_by=?, decided_at=?, decision_comment=? WHERE employee_id=? AND period=?",
        me.email, ts, comment, e.id, period);
      audit(me.email, 'Returned allocation update', e.name + ' (' + period + ')', 'Submitted', 'Rejected: ' + comment);
      return { ok: true, decision };
    });
  }

  function homeSummaryGet(me, q, year) {
    if (!me || me.role === 'Guest') return { hidden: true };
    const sc = scopeOf(me);
    const basePeriod = isPeriod(q.get('period')) ? q.get('period') : defaultPeriod();

    if (!sc.isManager) {
      const allEngs = loadEngineers(year, basePeriod, { includeUnapproved: false, viewerId: me.id, viewerIsAdmin: false, planMode: 'active_draft' });
      const own = allEngs.find(e => e.id === me.id);
      const assignedPeriods = me.id > 0 ? computeAssignedPeriodsForEmp(me.id) : [];
      return {
        hidden: false,
        selfOnly: true,
        period: basePeriod,
        assignedPeriods,
        own: own ? {
          code: own.code, name: own.name,
          department: own.department, section: own.section,
          actualAllocPct: own.actualAllocPct, planAllocPct: own.planAllocPct,
          allocPct: own.allocPct, freePct: own.freePct,
          allocations: own.allocations, planAllocations: own.planAllocations,
        } : null,
      };
    }

    const deptF = String(q.get('department') || 'All').trim();
    const qPeriods = [0, 1, 2, 3].map(i => shiftPeriod(basePeriod, i));
    const multMap = multMapOf(getMultipliers());
    const skills = activeSkills(year);
    const projRows = all("SELECT * FROM plan_project WHERE status IN ('Draft','Active') AND visibility='public'").filter(sc.canViewProj);
    const demandsByProj = new Map();
    for (const d of all('SELECT project_id, skill_code, effort_em FROM plan_demand')) {
      let arr = demandsByProj.get(d.project_id);
      if (!arr) { arr = []; demandsByProj.set(d.project_id, arr); }
      arr.push(d);
    }

    const quarters = qPeriods.map(period => {
      const engs = loadEngineers(year, period, { includeUnapproved: false, viewerId: me.id, viewerIsAdmin: sc.role === 'Admin', planMode: 'active_draft' })
        .filter(sc.canViewEmp)
        .filter(e => deptF === 'All' || e.department === deptF);
      const total = engs.length;
      let sumAct = 0, sumPlan = 0, sumFree = 0, overbooked = 0;
      const secMap = new Map();
      for (const e of engs) {
        const a = e.actualAllocPct || 0;
        const p = e.planAllocPct || 0;
        const fr = e.freePct || 0;
        sumAct += a;
        sumPlan += p;
        sumFree += fr;
        if ((e.allocPct || 0) > 100) overbooked++;
        const sk = e.department === 'Default' ? e.section : e.department + '/' + e.section;
        let sg = secMap.get(sk);
        if (!sg) { sg = { key: sk, department: e.department, name: e.section, total: 0, sumAct: 0, sumPlan: 0, sumFree: 0, overbooked: 0 }; secMap.set(sk, sg); }
        sg.total++;
        sg.sumAct += a;
        sg.sumPlan += p;
        sg.sumFree += fr;
        if ((e.allocPct || 0) > 100) sg.overbooked++;
      }

      const qStart = periodToMonth(period);
      const qEnd = qStart != null ? qStart + 3 : null;
      const demandBySkill = {};
      const planPairs = new Set();
      for (const pr of projRows) {
        const pStart = planStartMonth(pr.period, pr.start_month, pr.start_part);
        const durM = Math.max(0.25, Number(pr.duration_months) || 3);
        if (pStart == null || qStart == null) continue;
        const ov = Math.min(qEnd, pStart + durM) - Math.max(qStart, pStart);
        if (ov <= TIME_EPS) continue;
        planPairs.add(normKey(pr.name) + '|' + normKey(pr.subproject));
        const qShare = Math.min(1, ov / durM);
        const pds = demandsByProj.get(pr.id) || [];
        for (const d of pds) {
          demandBySkill[d.skill_code] = (demandBySkill[d.skill_code] || 0) + d.effort_em * qShare;
        }
      }

      const skillRows = skills.map(k => {
        let supplyEm = 0, freeEm = 0;
        for (const e of engs) {
          const lv = e.skills[k.code];
          if (lv == null) continue;
          const m = (multMap[lv] || { mult: 0.35 }).mult;
          supplyEm += m * 3;
          freeEm += m * 3 * ((e.freePct || 0) / 100);
        }
        const demandEm = demandBySkill[k.code] || 0;
        return {
          code: k.code,
          name: k.name,
          supplyEm: r1(supplyEm),
          freeEm: r1(freeEm),
          demandEm: r1(demandEm),
          utilPct: supplyEm > 0 ? Math.round((demandEm / supplyEm) * 100) : 0,
        };
      });

      const secRows = [...secMap.values()]
        .sort((a, b) => a.key.localeCompare(b.key))
        .map(sg => ({
          key: sg.key,
          department: sg.department,
          name: sg.name,
          total: sg.total,
          actualPct: sg.total ? Math.round(sg.sumAct / sg.total) : 0,
          planPct: sg.total ? Math.round(sg.sumPlan / sg.total) : 0,
          freePct: sg.total ? Math.round(sg.sumFree / sg.total) : 0,
          freeFte: r1(sg.sumFree / 100),
          overbooked: sg.overbooked,
        }));

      return {
        period,
        total,
        actualFte: r1(sumAct / 100),
        planFte: r1(sumPlan / 100),
        freeFte: r1(sumFree / 100),
        freePct: total ? Math.round(sumFree / total) : 0,
        overbooked,
        planCount: planPairs.size,
        skills: skillRows,
        sections: secRows,
      };
    });

    return { hidden: false, selfOnly: false, period: basePeriod, department: deptF, quarters };
  }

  function handle(method, p, q, body, me, year) {
    if (!p.startsWith('/api/planning/')) return undefined;
    body = body && typeof body === 'object' ? body : {};
    switch (method + ' ' + p) {
      case 'GET /api/planning/home': return homeSummaryGet(me, q, year);
      case 'GET /api/planning/capacity': return capacityGet(me, q, year);
      case 'POST /api/planning/multipliers': return multipliersSave(me, body);
      case 'GET /api/planning/projects': return projectsGet(me, q, year);
      case 'POST /api/planning/projects/save': return projectsSave(me, body, year);
      case 'POST /api/planning/projects/clone': return projectsClone(me, body, year);
      case 'POST /api/planning/projects/delete': return projectsDelete(me, body);
      case 'POST /api/planning/projects/suggest': return projectsSuggest(me, body, year);
      case 'POST /api/planning/projects/suggest-plans': return projectsSuggestPlans(me, body, year);
      case 'POST /api/planning/projects/apply-allocations': return projectsApplyAllocations(me, body);
      case 'POST /api/planning/projects/status': return projectsSetStatus(me, body);
      case 'POST /api/planning/projects/visibility': return projectsSetVisibility(me, body);
      case 'GET /api/planning/allocations': return allocationsGet(me, q, year);
      case 'POST /api/planning/allocations/save': return allocationsSave(me, body);
      case 'POST /api/planning/allocations/copy-prev': return allocationsCopyPrev(me, body);
      case 'POST /api/planning/allocations/import': return allocationsImport(me, body);
      case 'POST /api/planning/allocations/request-update': return allocationsRequestUpdate(me, body);
      case 'POST /api/planning/allocations/submit-self': return allocationsSubmitSelf(me, body);
      case 'POST /api/planning/allocations/decide': return allocationsDecide(me, body);
      default: return undefined;
    }
  }

  return { handle };
}

module.exports = create;
