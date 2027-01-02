'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { DatabaseSync } = require('node:sqlite');

const base = process.argv[2];
let pass = 0, fail = 0;
const check = (n, c, x) => { if (c) { pass++; console.log('PASS', n); } else { fail++; console.log('FAIL', n, JSON.stringify(x)); } };

async function req(method, p, as, body, qs) {
  const sep = p.includes('?') ? '&' : '?';
  const url = base + p + sep + 'year=2026' + (as ? '&as=' + encodeURIComponent(as) : '') + (qs ? '&' + qs : '');
  const r = await fetch(url, {
    method,
    headers: method === 'POST' ? { 'Content-Type': 'application/json' } : {},
    body: method === 'POST' ? JSON.stringify(body || {}) : undefined,
  });
  let j = null;
  try { j = await r.json(); } catch (_) {}
  return { s: r.status, j };
}
const get = (p, as, qs) => req('GET', p, as, null, qs);
const post = (p, as, body) => req('POST', p, as, body);

(async () => {
  // 1. Guest & role gating
  let r = await get('/api/planning/capacity');
  check('guest blocked from capacity -> 403', r.s === 403, r);
  r = await get('/api/planning/projects');
  check('guest blocked from projects -> 403', r.s === 403, r);
  r = await get('/api/planning/allocations');
  check('guest blocked from allocations -> 403', r.s === 403, r);

  r = await get('/api/planning/capacity', 'eng.a01@example.com');
  check('engineer blocked from capacity -> 403', r.s === 403, r);
  r = await get('/api/planning/projects', 'eng.a01@example.com');
  check('engineer blocked from projects -> 403', r.s === 403, r);

  // 2. Capacity & Risk
  r = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2026-Q4');
  check('dept head gets capacity matrix for all 48 engineers',
    r.s === 200 && r.j.summary.engineers === 48 && r.j.matrix.length === 3 && r.j.multipliers.length === 5 && r.j.ewPerEm === 4 && typeof r.j.summary.freeFte === 'number' && typeof r.j.summary.freePctAvg === 'number' && typeof r.j.matrix[0].freeFte === 'number',
    r.j && { sum: r.j.summary, matrixLen: r.j.matrix && r.j.matrix.length, m0: r.j.matrix && r.j.matrix[0] && r.j.matrix[0].freeFte });
  const rFut = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2029-Q2');
  check('dynamic future quarter accepted and included in periods', rFut.s === 200 && rFut.j.period === '2029-Q2' && rFut.j.periods.includes('2029-Q2'), rFut.j && { p: rFut.j.period, len: rFut.j.periods.length });
  const a01Cap = r.j.engineers.find(e => e.code === 'A01');
  check('engineer skillYear populated (approved or fallback)', a01Cap && a01Cap.skillYear >= 2023, a01Cap);
  check('engineer includes avgMult, estEmQtr, freeEstEmQtr, readiness, and per-skill skillEm',
    a01Cap &&
    typeof a01Cap.avgMult === 'number' && a01Cap.avgMult > 0 &&
    typeof a01Cap.estEmQtr === 'number' && a01Cap.estEmQtr > 0 &&
    typeof a01Cap.freeEstEmQtr === 'number' && a01Cap.freeEstEmQtr <= a01Cap.estEmQtr &&
    ['lead', 'ready', 'junior', 'unrated'].includes(a01Cap.readiness) &&
    a01Cap.skillEm && a01Cap.skillEm.RTL &&
    a01Cap.skillEm.RTL.estEm === Math.round(a01Cap.skillEm.RTL.mult * 3 * 100) / 100 &&
    a01Cap.skillEm.RTL.freeEstEm <= a01Cap.skillEm.RTL.estEm,
    a01Cap && { avgMult: a01Cap.avgMult, estEmQtr: a01Cap.estEmQtr, readiness: a01Cap.readiness, rtl: a01Cap.skillEm && a01Cap.skillEm.RTL });
  const origEff = r.j.total.skills.RTL.effHc;
  check('effective HC computed > 0 for RTL', typeof origEff === 'number' && origEff > 0, origEff);
  const rtlCell = r.j.total.skills.RTL;
  check('capacity summary & matrix include quarterly Est. EM and readiness',
    typeof r.j.summary.estEmQtr === 'number' && r.j.summary.estEmQtr > 0 &&
    typeof r.j.summary.freeEstEmQtr === 'number' && r.j.summary.freeEstEmQtr > 0 &&
    typeof r.j.matrix[0].estEmQtr === 'number' && typeof r.j.matrix[0].freeEstEmQtr === 'number' &&
    typeof r.j.matrix[0].readySkills === 'number' && typeof r.j.matrix[0].leads === 'number' &&
    ['ready', 'watch', 'busy', 'gap'].includes(r.j.matrix[0].teamStatus) &&
    rtlCell.estEm === Math.round(origEff * 3 * 100) / 100 &&
    rtlCell.netEstEm <= rtlCell.estEm && rtlCell.readyEstEm <= rtlCell.estEm &&
    ['ready', 'capable', 'watch', 'busy', 'not_ready'].includes(rtlCell.readiness),
    { sum: r.j.summary, m0: r.j.matrix[0] && { estEmQtr: r.j.matrix[0].estEmQtr, teamStatus: r.j.matrix[0].teamStatus, readySkills: r.j.matrix[0].readySkills }, rtlCell });

  r = await get('/api/planning/capacity', 'manager.a@example.com', 'period=2026-Q4');
  check('section manager A sees department capacity matrix', r.s === 200 && r.j.matrix.length >= 1 && r.j.canEditMult === false, r.s);

  // 3. Multipliers (Admin only)
  r = await post('/api/planning/multipliers', 'head.dept@example.com', { multipliers: [{ level: 1, mult: 0.5, mentor_need: 0.2, mentor_cap: 0 }, { level: 2, mult: 0.7, mentor_need: 0.1, mentor_cap: 0 }, { level: 3, mult: 1, mentor_need: 0, mentor_cap: 0 }, { level: 4, mult: 1.5, mentor_need: 0, mentor_cap: 2 }, { level: 5, mult: 1.6, mentor_need: 0, mentor_cap: 3 }] });
  check('non-admin cannot update multipliers -> 403', r.s === 403, r);

  const customMults = [
    { level: 1, mult: 0.5, mentor_need: 0.2, mentor_cap: 0 },
    { level: 2, mult: 0.8, mentor_need: 0.1, mentor_cap: 0 },
    { level: 3, mult: 1.0, mentor_need: 0, mentor_cap: 0 },
    { level: 4, mult: 1.5, mentor_need: 0, mentor_cap: 2 },
    { level: 5, mult: 1.8, mentor_need: 0, mentor_cap: 3 },
  ];
  r = await post('/api/planning/multipliers', 'admin.1@example.com', { multipliers: customMults });
  check('admin updates multipliers', r.s === 200 && r.j.ok === true && r.j.multipliers[4].mult === 1.8, r);

  r = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2026-Q4');
  check('effective HC increases after raising multipliers', r.j.total.skills.RTL.effHc > origEff, { origEff, now: r.j.total.skills.RTL.effHc });

  // Reset multipliers back to defaults
  await post('/api/planning/multipliers', 'admin.1@example.com', {
    multipliers: [
      { level: 1, mult: 0.35, mentor_need: 0.25, mentor_cap: 0 },
      { level: 2, mult: 0.65, mentor_need: 0.15, mentor_cap: 0 },
      { level: 3, mult: 1.0, mentor_need: 0, mentor_cap: 0 },
      { level: 4, mult: 1.25, mentor_need: 0, mentor_cap: 2 },
      { level: 5, mult: 1.4, mentor_need: 0, mentor_cap: 3 },
    ],
  });

  // 4. Project Estimator: suggest, save, clone, delete, EM/EW unit, mentor overhead
  const demands = [
    { skillCode: 'RTL', effortEm: 10, minLeadLevel: 4 },
    { skillCode: 'SYN', effortEm: 6, minLeadLevel: 3 },
  ];
  r = await post('/api/planning/projects/suggest', 'head.dept@example.com', { demands, durationMonths: 6, period: '2026-Q4', includeGrowth: true });
  check('auto-suggest returns roster, generalLeadSuggestions, and eval',
    r.s === 200 && r.j.roster.length > 0 && r.j.eval.totalEm === 16 && Array.isArray(r.j.generalLeadSuggestions) && r.j.generalLeadSuggestions.length > 0 && r.j.generalLeadId === r.j.generalLeadSuggestions[0].employeeId,
    r.j && { len: r.j.roster.length, gl: r.j.generalLeadSuggestions && r.j.generalLeadSuggestions[0] });

  const suggestedRoster = r.j.roster;
  const topGlId = r.j.generalLeadId;
  r = await post('/api/planning/projects/save', 'head.dept@example.com', {
    name: 'RCAR-X5H', subproject: 'SYNTHESIS', scenario: 'Plan A', period: '2026-Q4', durationMonths: 6, unit: 'EW', status: 'Active',
    notes: 'Test plan', generalLeadId: topGlId, demands, roster: suggestedRoster,
  });
  check('dept head saves project with subproject, EW unit, and generalLead',
    r.s === 200 && r.j.project.id > 0 && r.j.project.name === 'RCAR-X5H' && r.j.project.subproject === 'SYNTHESIS' && r.j.project.unit === 'EW' && r.j.project.status === 'Active' && r.j.project.generalLeadId === topGlId && !!r.j.project.generalLead, r);
  const pid = r.j.project.id;

  r = await post('/api/planning/projects/save', 'head.dept@example.com', {
    name: 'Bad', period: '2026-Q4', durationMonths: 6, demands: [{ skillCode: 'RTL', effortEm: 0, minLeadLevel: 3 }], roster: [],
  });
  check('project rejects effort <= 0 -> 400', r.s === 400, r);

  r = await post('/api/planning/projects/clone', 'head.dept@example.com', { id: pid, scenario: 'Plan B' });
  check('clone scenario creates second project and keeps generalLead and subproject', r.s === 200 && r.j.project.id !== pid && r.j.project.scenario === 'Plan B' && r.j.project.subproject === 'SYNTHESIS' && r.j.project.generalLeadId === topGlId, r);
  const pid2 = r.j.project.id;

  r = await get('/api/planning/projects', 'head.dept@example.com', 'period=2026-Q4');
  check('projects list includes both scenarios', r.s === 200 && r.j.projects.length === 2, r.j && r.j.projects.length);

  r = await post('/api/planning/projects/delete', 'manager.b@example.com', { id: pid2 });
  check('section B manager cannot delete Default/All dept project -> 403', r.s === 403, r);

  r = await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pid2 });
  check('dept head deletes cloned scenario', r.s === 200, r);

  // Mentor overhead check: assign juniors without a lead -> mentorOverhead > 0 & risk === 'red' (no lead)
  const capRes = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2026-Q4');
  const juniors = capRes.j.engineers.filter(e => (e.skills.RTL || 0) <= 2 && e.skills.RTL != null).slice(0, 2);
  if (juniors.length) {
    r = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'Junior Test', scenario: 'No Lead', period: '2026-Q4', durationMonths: 3, unit: 'EM',
      demands: [{ skillCode: 'RTL', effortEm: 6, minLeadLevel: 4 }],
      roster: juniors.map(e => ({ employeeId: e.id, skillCode: 'RTL', allocPct: 50 })),
    });
    const sk = r.j.project.eval.bySkill[0];
    check('unmentored juniors incur mentor overhead and red risk', r.s === 200 && sk.mentorOverhead > 0 && sk.risk === 'red' && !sk.hasLead, sk);
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: r.j.project.id });
  }

  // 5. Allocations: direct save, copy-prev, CSV import, supply vs demand
  r = await post('/api/planning/allocations/save', 'manager.a@example.com', {
    code: 'A01', period: '2026-Q3', items: [{ project: 'Legacy-Proj', pct: 75 }, { project: 'Support', pct: 25 }],
  });
  check('section A manager saves A01 Q3 allocation', r.s === 200 && r.j.allocPct === 100, r);

  r = await post('/api/planning/allocations/save', 'manager.a@example.com', {
    code: 'B01', period: '2026-Q3', items: [{ project: 'Hack', pct: 50 }],
  });
  check('section A manager cannot edit section B allocation -> 403', r.s === 403, r);

  r = await post('/api/planning/allocations/copy-prev', 'manager.a@example.com', { fromPeriod: '2026-Q3', period: '2026-Q4', overwrite: false });
  check('copy-prev copies A01 into 2026-Q4', r.s === 200 && r.j.copied >= 1, r);

  const csv = 'email,project,period,pct\neng.a02@example.com,RCAR-X5H,2026-Q4,75\neng.a02@example.com,Tools,2026-Q4,25\n';
  r = await post('/api/planning/allocations/import', 'manager.a@example.com', { csv, period: '2026-Q4', apply: false });
  check('CSV import preview succeeds', r.s === 200 && r.j.applied === false && r.j.groups === 1 && r.j.errors.length === 0, r);

  r = await post('/api/planning/allocations/import', 'manager.a@example.com', { csv, period: '2026-Q4', apply: true });
  check('CSV import applies cleanly', r.s === 200 && r.j.applied === true && r.j.groups === 1, r);

  r = await get('/api/planning/allocations', 'manager.a@example.com', 'period=2026-Q4');
  const a02Al = r.j.engineers.find(e => e.code === 'A02');
  check('allocations returns supplyDemand and knownProjects (incl. parent / subproject)',
    r.s === 200 && r.j.supplyDemand.some(s => s.skill === 'RTL' && s.demandEm > 0) && a02Al && a02Al.actualAllocPct === 100 && a02Al.allocPct === a02Al.actualAllocPct + a02Al.planAllocPct && Array.isArray(r.j.knownProjects) && r.j.knownProjects.includes('RCAR-X5H') && r.j.knownProjects.includes('RCAR-X5H / SYNTHESIS'),
    r.j && { rtl: r.j.supplyDemand.find(s => s.skill === 'RTL'), kp: r.j.knownProjects, a02: a02Al && { actual: a02Al.actualAllocPct, plan: a02Al.planAllocPct, total: a02Al.allocPct } });

  // 6. Request self-update -> Engineer submit -> Reject -> Resubmit -> Approve flow + Bell notifications
  r = await post('/api/planning/allocations/submit-self', 'eng.a03@example.com', { period: '2026-Q4', items: [{ project: 'Sneak', pct: 50 }] });
  check('engineer cannot self-submit without manager request -> 409', r.s === 409, r);

  r = await post('/api/planning/allocations/request-update', 'manager.a@example.com', { period: '2026-Q4', codes: ['A03'], note: 'Please update for Q4' });
  check('manager A requests update from A03', r.s === 200 && r.j.requested === 1, r);

  r = await get('/api/notifications', 'eng.a03@example.com');
  check('A03 bell shows allocation update To do', r.s === 200 && r.j.todo.some(t => t.kind === 'planning' && /Allocation update requested/.test(t.title)), r.j && r.j.todo);

  r = await get('/api/planning/allocations', 'eng.a03@example.com', 'period=2026-Q4');
  check('A03 sees selfOnly view with Requested status', r.s === 200 && r.j.selfOnly === true && r.j.engineers[0].request.status === 'Requested', r);

  r = await post('/api/planning/allocations/submit-self', 'eng.a03@example.com', { period: '2026-Q4', items: [{ project: 'RCAR-X5H', pct: 75 }], note: 'Main task' });
  check('A03 submits allocation update', r.s === 200 && r.j.status === 'Submitted', r);

  r = await get('/api/notifications', 'manager.a@example.com');
  check('manager A bell shows Submitted approval To do', r.s === 200 && r.j.todo.some(t => t.kind === 'planning' && /Approve allocation update/.test(t.title)), r.j && r.j.todo);

  r = await post('/api/planning/allocations/decide', 'manager.a@example.com', { code: 'A03', period: '2026-Q4', decision: 'Rejected', comment: '' });
  check('reject requires comment -> 400', r.s === 400, r);

  r = await post('/api/planning/allocations/decide', 'manager.a@example.com', { code: 'A03', period: '2026-Q4', decision: 'Rejected', comment: 'Include support %' });
  check('manager A returns A03 allocation update', r.s === 200 && r.j.decision === 'Rejected', r);

  r = await post('/api/planning/allocations/submit-self', 'eng.a03@example.com', { period: '2026-Q4', items: [{ project: 'RCAR-X5H', pct: 75 }, { project: 'Support', pct: 25 }] });
  check('A03 resubmits after rejection', r.s === 200 && r.j.status === 'Submitted', r);

  r = await post('/api/planning/allocations/decide', 'manager.a@example.com', { code: 'A03', period: '2026-Q4', decision: 'Approved', items: [{ project: 'RCAR-X5H', pct: 50 }, { project: 'Support', pct: 25 }], comment: 'Adjusted' });
  check('manager A approves with override', r.s === 200 && r.j.decision === 'Approved', r);

  r = await get('/api/planning/allocations', 'eng.a03@example.com', 'period=2026-Q4');
  const a03Al = r.j.engineers[0];
  check('A03 allocation updated to 75% actual and status Approved', a03Al.actualAllocPct === 75 && a03Al.allocPct === a03Al.actualAllocPct + a03Al.planAllocPct && a03Al.request.status === 'Approved', a03Al);

  r = await get('/api/notifications', 'manager.a@example.com');
  check('manager A bell clears approval To do after decision', !r.j.todo.some(t => t.kind === 'planning' && /A03|Approve allocation update/.test(t.title + t.text)), r.j.todo);

  // 7. Sanitized Git backup preserves planning tables
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'skill-plan-san-'));
  try {
    const srcDb = path.join(tmp, 'src.db'), dstDb = path.join(tmp, 'dst.db');
    process.env.SKILL_DB = srcDb;
    const dbMod = require('../src/db.js');
    const d = dbMod.open();
    d.prepare("INSERT INTO plan_project(name,scenario,department,section,period,duration_months,unit,status,notes,created_by,updated_at) VALUES ('Keep','Base','All','All','2026-Q4',6,'EM','Active','','admin','2026-12-30')").run();
    d.close();
    dbMod.cloneSanitizedDb(srcDb, dstDb);
    const ck = new DatabaseSync(dstDb, { readOnly: true });
    const nProj = ck.prepare('SELECT COUNT(*) c FROM plan_project').get().c;
    ck.close();
    check('cloneSanitizedDb preserves planning data', nProj === 1, { nProj });
  } finally {
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (_) {}
  }

  // 8. Non-approved data toggle (default Approved only; ?unapproved=1 includes provisional Self/Reviewed ratings)
  const capDef = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2026-Q4');
  const capUnapp = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2026-Q4&unapproved=1');
  const prUnapp = await get('/api/planning/projects', 'head.dept@example.com', 'period=2026-Q4&unapproved=1');
  const alUnapp = await get('/api/planning/allocations', 'manager.a@example.com', 'period=2026-Q4&unapproved=1');
  check('default capacity excludes unapproved and reports includeUnapproved=false',
    capDef.s === 200 && capDef.j.includeUnapproved === false && capDef.j.provisionalCount === 0 &&
    capDef.j.engineers.every(e => e.skillSource === 'approved' || e.skillSource === 'none'),
    { inc: capDef.j.includeUnapproved, cnt: capDef.j.provisionalCount });
  check('capacity/projects/allocations accept ?unapproved=1 and report includeUnapproved=true',
    capUnapp.s === 200 && capUnapp.j.includeUnapproved === true &&
    prUnapp.s === 200 && prUnapp.j.includeUnapproved === true &&
    alUnapp.s === 200 && alUnapp.j.includeUnapproved === true,
    { cap: capUnapp.j.includeUnapproved, prov: capUnapp.j.provisionalCount, pr: prUnapp.j.includeUnapproved, al: alUnapp.j.includeUnapproved });
  check('seeded open-year provisional engineers appear when ?unapproved=1',
    capUnapp.j.provisionalCount > 0 &&
    capUnapp.j.engineers.some(e => ['self', 'reviewed', 'final'].includes(e.skillSource)),
    { prov: capUnapp.j.provisionalCount, sources: [...new Set(capUnapp.j.engineers.map(e => e.skillSource))] });

  // 8b. Cross-project overbooking detection in Auto-suggest & Sync to Allocations (isolated in 2027-Q2)
  const capQ2 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2027-Q2');
  const leadA = capQ2.j.engineers.find(e => (e.skills.RTL || 0) >= 3);
  if (leadA) {
    const pSubA = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'SYN', scenario: 'Baseline', period: '2027-Q2', durationMonths: 3, status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: leadA.id, skillCode: 'RTL', allocPct: 100 }],
    });
    check('saved Sub-project A (100% on leadA in 2027-Q2)', pSubA.s === 200, pSubA);
    const pSubAId = pSubA.j.project.id;

    const sgOther = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'UPF', period: '2027-Q2', durationMonths: 3,
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }], otherPlansMode: 'active_draft',
    });
    const pickedAInOther = sgOther.j.roster.some(x => Number(x.employeeId) === leadA.id);
    check('suggest for overlapping sub-project avoids already-booked engineer', sgOther.s === 200 && !pickedAInOther && sgOther.j.otherLoadedCount >= 1, { pickedAInOther, loaded: sgOther.j.otherLoadedCount });

    const sgSib = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'SYN', period: '2027-Q2', durationMonths: 3,
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }], otherPlansMode: 'active_draft',
    });
    check('suggest for sibling scenario does not count itself as other plan load', sgSib.s === 200 && sgSib.j.otherLoadedCount === 0, { loaded: sgSib.j.otherLoadedCount });

    const sgNone = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'UPF', period: '2027-Q2', durationMonths: 3,
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }], otherPlansMode: 'none',
    });
    check('suggest with otherPlansMode=none ignores other saved plans', sgNone.s === 200 && sgNone.j.otherLoadedCount === 0, { loaded: sgNone.j.otherLoadedCount });

    const syncRes = await post('/api/planning/projects/apply-allocations', 'head.dept@example.com', { id: pSubAId });
    check('apply-allocations pushes roster to plan_allocation for 2027-Q2', syncRes.s === 200 && syncRes.j.updated === 1 && syncRes.j.projectName === 'X5H-OB / SYN', syncRes);

    const alAfter = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2027-Q2');
    const aRow = alAfter.j.engineers.find(x => x.code === leadA.code);
    check('synced engineer shows 100% allocated in Allocations tab', !!aRow && aRow.allocPct === 100, aRow && { allocPct: aRow.allocPct, allocs: aRow.allocations });

    const sgAfterSync = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'UPF', period: '2027-Q2', durationMonths: 3,
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }], otherPlansMode: 'active_draft',
    });
    check('already-synced plan is not double-counted in otherLoadedCount', sgAfterSync.s === 200 && sgAfterSync.j.otherLoadedCount === 0, { loaded: sgAfterSync.j.otherLoadedCount });

    // 8c. Project status lifecycle: Close + flush allocations (keeps history & unrelated allocations), Reopen, batch Close
    const pOther = await post('/api/planning/allocations/save', 'head.dept@example.com', {
      code: leadA.code, period: '2027-Q2', items: [{ project: 'X5H-OB / SYN', pct: 100 }, { project: 'Unrelated-Keep', pct: 25 }],
    });
    check('seeded unrelated allocation alongside X5H-OB / SYN', pOther.s === 200 && pOther.j.allocPct === 125, pOther);

    const denyClose = await post('/api/planning/projects/status', 'manager.b@example.com', { id: pSubAId, status: 'Closed', flushAllocations: true });
    check('out-of-scope manager cannot close project -> 403', denyClose.s === 403, denyClose);

    const clRes = await post('/api/planning/projects/status', 'head.dept@example.com', { id: pSubAId, status: 'Closed', flushAllocations: true });
    check('closing project flushes matching allocation row and returns flushed counts',
      clRes.s === 200 && clRes.j.status === 'Closed' && clRes.j.updated === 1 && clRes.j.flushedRows === 1 && clRes.j.flushedEngineers === 1, clRes);

    const alFlushed = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2027-Q2');
    const aRowFl = alFlushed.j.engineers.find(x => x.code === leadA.code);
    check('flush removes only closed project allocation and preserves unrelated project',
      !!aRowFl && aRowFl.allocPct === 25 && aRowFl.allocations.some(x => x.project === 'Unrelated-Keep'), aRowFl && { allocPct: aRowFl.allocPct, allocs: aRowFl.allocations });

    const prListCl = await get('/api/planning/projects', 'head.dept@example.com', 'period=2027-Q2');
    const clProj = prListCl.j.projects.find(x => x.id === pSubAId);
    check('closed project preserves historical roster and effort',
      !!clProj && clProj.status === 'Closed' && clProj.roster.length === 1 && clProj.roster[0].employeeId === leadA.id, clProj && { status: clProj.status, ros: clProj.roster.length });

    const reRes = await post('/api/planning/projects/status', 'head.dept@example.com', { id: pSubAId, status: 'Active' });
    const sgReopen = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'UPF', period: '2027-Q2', durationMonths: 3,
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }], otherPlansMode: 'active_draft',
    });
    check('reopening project restores cross-plan load immediately', reRes.s === 200 && sgReopen.j.otherLoadedCount >= 1, { reRes: reRes.j, loaded: sgReopen.j.otherLoadedCount });

    const pSubB = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'X5H-OB', subproject: 'UPF', scenario: 'Baseline', period: '2027-Q2', durationMonths: 3, status: 'Draft',
      demands: [{ skillCode: 'RTL', effortEm: 2, minLeadLevel: 3 }], roster: [],
    });
    const batchCl = await post('/api/planning/projects/status', 'head.dept@example.com', { ids: [pSubAId, pSubB.j.project.id], status: 'Closed', flushAllocations: false });
    check('batch close closes multiple sub-projects together', batchCl.s === 200 && batchCl.j.updated === 2, batchCl);

    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pSubB.j.project.id });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pSubAId });
    await post('/api/planning/allocations/save', 'head.dept@example.com', { code: leadA.code, period: '2027-Q2', items: [] });
  }

  // 8d. Auto-sync saved plans into Capacity & Risk and Allocations (Actual vs Plan distinction, isolated in 2028-Q1/Q2)
  const cap28 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q1');
  const engX = cap28.j.engineers.find(e => e.code === 'A01') || cap28.j.engineers[0];
  if (engX) {
    const asActive = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'AutoSync-Proj', subproject: 'RTL', scenario: 'Baseline', period: '2028-Q1', durationMonths: 6, status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engX.id, skillCode: 'RTL', allocPct: 50 }],
    });
    check('saved 6-month Active plan starting 2028-Q1 (no manual apply-allocations)', asActive.s === 200, asActive);
    const asActiveId = asActive.j.project.id;

    // 2) Capacity & Risk in both 2028-Q1 and 2028-Q2 auto-reflect the saved plan
    const cQ1 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q1');
    const cQ2 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q2');
    const eCQ1 = cQ1.j.engineers.find(e => e.code === engX.code);
    const eCQ2 = cQ2.j.engineers.find(e => e.code === engX.code);
    check('capacity auto-syncs Active plan across spanned quarters (Q1 & Q2)',
      cQ1.j.planMode === 'active_draft' && cQ1.j.summary.planBookedFte >= 0.5 && cQ1.j.summary.planBookedCount >= 1 &&
      eCQ1 && eCQ1.planAllocPct === 50 && eCQ1.actualAllocPct === 0 && eCQ1.allocPct === 50 && eCQ1.freePct === 50 &&
      eCQ1.planAllocations.length === 1 && eCQ1.planAllocations[0].source === 'plan' &&
      eCQ2 && eCQ2.planAllocPct === 50 && eCQ2.actualAllocPct === 0 && eCQ2.allocPct === 50 && eCQ2.freePct === 50,
      { sum: cQ1.j.summary, q1: eCQ1 && { act: eCQ1.actualAllocPct, pl: eCQ1.planAllocPct, tot: eCQ1.allocPct, free: eCQ1.freePct }, q2: eCQ2 && { act: eCQ2.actualAllocPct, pl: eCQ2.planAllocPct, tot: eCQ2.allocPct, free: eCQ2.freePct } });

    // 3) Allocations in both 2028-Q1 and 2028-Q2 auto-reflect the saved plan with source='plan'
    const aQ1 = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q1');
    const aQ2 = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q2');
    const eAQ1 = aQ1.j.engineers.find(e => e.code === engX.code);
    const eAQ2 = aQ2.j.engineers.find(e => e.code === engX.code);
    check('allocations auto-syncs Active plan across spanned quarters with source=plan',
      aQ1.j.planMode === 'active_draft' &&
      eAQ1 && eAQ1.planAllocations.length === 1 && eAQ1.planAllocations[0].source === 'plan' && eAQ1.planAllocations[0].status === 'Active' && eAQ1.planAllocations[0].pct === 50 &&
      eAQ1.actualAllocPct === 0 && eAQ1.allocPct === 50 && eAQ1.freePct === 50 &&
      eAQ2 && eAQ2.planAllocations.length === 1 && eAQ2.planAllocations[0].pct === 50 && eAQ2.freePct === 50,
      { q1: eAQ1 && { act: eAQ1.allocations, pl: eAQ1.planAllocations, tot: eAQ1.allocPct }, q2: eAQ2 && { pl: eAQ2.planAllocations } });

    // 4) Human Actual allocation alongside Saved Plan keeps distinct sources
    await post('/api/planning/allocations/save', 'head.dept@example.com', {
      code: engX.code, period: '2028-Q1', items: [{ project: 'Support', pct: 25 }],
    });
    const aMix = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q1');
    const eMix = aMix.j.engineers.find(e => e.code === engX.code);
    check('actual and plan allocations remain distinct and sum correctly',
      eMix && eMix.allocations.length === 1 && eMix.allocations[0].source === 'actual' && eMix.allocations[0].project === 'Support' &&
      eMix.planAllocations.length === 1 && eMix.planAllocations[0].source === 'plan' && eMix.planAllocations[0].project === 'AutoSync-Proj / RTL' &&
      eMix.actualAllocPct === 25 && eMix.planAllocPct === 50 && eMix.allocPct === 75 && eMix.freePct === 25,
      eMix && { act: eMix.allocations, pl: eMix.planAllocations, aP: eMix.actualAllocPct, pP: eMix.planAllocPct, tot: eMix.allocPct, free: eMix.freePct });

    // 5) ?planMode=none disables auto-sync in both Capacity & Risk and Allocations
    const cNone = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q1&planMode=none');
    const aNone = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q1&planMode=none');
    const eCNone = cNone.j.engineers.find(e => e.code === engX.code);
    const eANone = aNone.j.engineers.find(e => e.code === engX.code);
    check('planMode=none returns Actual only in both capacity and allocations',
      eCNone && eCNone.planAllocPct === 0 && eCNone.planAllocations.length === 0 && eCNone.allocPct === 25 && eCNone.freePct === 75 &&
      eANone && eANone.planAllocPct === 0 && eANone.planAllocations.length === 0 && eANone.allocPct === 25 && eANone.freePct === 75,
      { c: eCNone && { pl: eCNone.planAllocPct, tot: eCNone.allocPct }, a: eANone && { pl: eANone.planAllocPct, tot: eANone.allocPct } });

    // 6) Public Draft plan respects planMode on both manager and engineer self-view (Option 1: visible on My Allocation, silent until Active)
    const asDraft = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'AutoSync-Draft', scenario: 'Draft Scen', period: '2028-Q1', durationMonths: 3, status: 'Draft',
      demands: [{ skillCode: 'RTL', effortEm: 1, minLeadLevel: 3 }],
      roster: [{ employeeId: engX.id, skillCode: 'RTL', allocPct: 25 }],
    });
    const asDraftId = asDraft.j.project.id;
    const aMgrAD = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q1&planMode=active_draft');
    const aMgrAct = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q1&planMode=active');
    const engXEmail = aMgrAD.j.engineers.find(e => e.code === engX.code).email;
    const aEngSelf = await get('/api/planning/allocations', engXEmail, 'period=2028-Q1&planMode=active_draft');
    const aEngAct = await get('/api/planning/allocations', engXEmail, 'period=2028-Q1&planMode=active');
    const eAD = aMgrAD.j.engineers.find(e => e.code === engX.code);
    const eAct = aMgrAct.j.engineers.find(e => e.code === engX.code);
    const eSelf = aEngSelf.j.engineers[0];
    const eSelfAct = aEngAct.j.engineers[0];
    check('draft plan respects planMode and shows on engineer self-view as Plan · Draft',
      eAD && eAD.planAllocPct === 75 && eAD.allocPct === 100 &&
      eAct && eAct.planAllocPct === 50 && eAct.allocPct === 75 &&
      eSelf && aEngSelf.j.selfOnly === true && aEngSelf.j.planMode === 'active_draft' && eSelf.planAllocPct === 75 &&
      eSelf.planAllocations.some(p => p.status === 'Draft' && p.pct === 25) &&
      eSelfAct && aEngAct.j.planMode === 'active' && eSelfAct.planAllocPct === 50 &&
      eSelfAct.planAllocations.every(p => p.status === 'Active'),
      { ad: eAD && eAD.planAllocPct, act: eAct && eAct.planAllocPct, self: eSelf && { mode: aEngSelf.j.planMode, pl: eSelf.planAllocPct, items: eSelf.planAllocations }, selfAct: eSelfAct && eSelfAct.planAllocPct });

    // 7) Human Actual override removes matching Saved Plan (zero double-counting)
    await post('/api/planning/allocations/save', 'head.dept@example.com', {
      code: engX.code, period: '2028-Q1', items: [{ project: 'AutoSync-Proj / RTL', pct: 60 }, { project: 'Support', pct: 25 }],
    });
    const aOvr = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2028-Q1&planMode=active_draft');
    const eOvr = aOvr.j.engineers.find(e => e.code === engX.code);
    check('human Actual overrides matching Saved Plan with zero double-counting',
      eOvr && eOvr.actualAllocPct === 85 && eOvr.planAllocPct === 25 && eOvr.allocPct === 110 &&
      eOvr.planAllocations.every(p => p.project !== 'AutoSync-Proj / RTL'),
      eOvr && { act: eOvr.actualAllocPct, pl: eOvr.planAllocPct, tot: eOvr.allocPct, plItems: eOvr.planAllocations });

    // 8) Project Estimator keeps loadEngineers Actual-only (no double-count with computeOtherPlanLoads)
    const pr28 = await get('/api/planning/projects', 'head.dept@example.com', 'period=2028-Q1');
    const ePr28 = pr28.j.engineers.find(e => e.code === engX.code);
    check('projects endpoint keeps engineer.allocPct Actual-only',
      ePr28 && ePr28.allocPct === 85, ePr28 && { allocPct: ePr28.allocPct });

    // 9) Cleanup restores 0% plan load in both quarters
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: asDraftId });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: asActiveId });
    await post('/api/planning/allocations/save', 'head.dept@example.com', { code: engX.code, period: '2028-Q1', items: [] });
    const cCleanQ1 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q1');
    const cCleanQ2 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q2');
    check('deleting saved plans immediately clears auto-synced load in Q1 and Q2',
      cCleanQ1.j.engineers.find(e => e.code === engX.code).planAllocPct === 0 &&
      cCleanQ2.j.engineers.find(e => e.code === engX.code).planAllocPct === 0,
      { q1: cCleanQ1.j.engineers.find(e => e.code === engX.code).planAllocPct, q2: cCleanQ2.j.engineers.find(e => e.code === engX.code).planAllocPct });
  }

  // 8e. Start month staggering & Public vs Private visibility (isolated in 2028-Q3 / 2028-Q4)
  const cap28Q3 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q3');
  const engY = cap28Q3.j.engineers.find(e => e.code === 'A02') || cap28Q3.j.engineers[0];
  const engZ = cap28Q3.j.engineers.find(e => e.code === 'A03') || cap28Q3.j.engineers[1];
  if (engY && engZ) {
    // 1) Task 1: 1-month task in Jul (startMonth=1 of 2028-Q3), 100% on engY
    const t1 = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'Stagger', subproject: 'A', scenario: 'Baseline', period: '2028-Q3', startMonth: 1, durationMonths: 1, visibility: 'public', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 1, minLeadLevel: 3 }],
      roster: [{ employeeId: engY.id, skillCode: 'RTL', allocPct: 100 }],
    });
    check('saved 1-month task in 2028-Q3 M1 (Jul)', t1.s === 200 && t1.j.project.startMonth === 1 && t1.j.project.visibility === 'public', t1);
    const t1Id = t1.j.project.id;

    // 2) Task 2 starting Sep (startMonth=3 of 2028-Q3) does NOT overlap Jul task in the same quarter
    const sgSep = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'Stagger', subproject: 'SepOnly', period: '2028-Q3', startMonth: 3, durationMonths: 1,
      demands: [{ skillCode: 'RTL', effortEm: 1, minLeadLevel: 3 }], otherPlansMode: 'active_draft',
    });
    check('suggest for M3 (Sep) has no overlap with M1 (Jul) 1-month task', sgSep.s === 200 && sgSep.j.otherLoadedCount === 0, { loaded: sgSep.j.otherLoadedCount });

    // 3) Task 3 starting Aug (startMonth=2 of 2028-Q3), 3-month duration -> spans Aug, Sep, Oct (spills into 2028-Q4!)
    const t3 = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'Stagger', subproject: 'B', scenario: 'Baseline', period: '2028-Q3', startMonth: 2, durationMonths: 3, visibility: 'public', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 1.5, minLeadLevel: 3 }],
      roster: [{ employeeId: engY.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const t3Id = t3.j.project.id;
    const cap28Q4 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q4');
    const eYQ4 = cap28Q4.j.engineers.find(e => e.code === engY.code);
    check('3-month task starting M2 (Aug) spills into 2028-Q4', eYQ4 && eYQ4.planAllocPct === 50 && eYQ4.planAllocations.some(x => x.project === 'Stagger / B' && x.startMonth === 2), eYQ4 && { pl: eYQ4.planAllocPct, items: eYQ4.planAllocations });

    // 4) Private plan saved by manager.a (100% on engZ): visible to creator & Admin only, NO resource occupancy
    const priv = await post('/api/planning/projects/save', 'manager.a@example.com', {
      name: 'Secret-Plan', scenario: 'Sandbox', period: '2028-Q3', startMonth: 1, durationMonths: 3, visibility: 'private', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engZ.id, skillCode: 'RTL', allocPct: 100 }],
    });
    check('manager A saves private plan', priv.s === 200 && priv.j.project.visibility === 'private', priv);
    const privId = priv.j.project.id;

    const pMgrA = await get('/api/planning/projects', 'manager.a@example.com', 'period=2028-Q3');
    const pAdmin = await get('/api/planning/projects', 'admin.1@example.com', 'period=2028-Q3');
    const pMgrB = await get('/api/planning/projects', 'manager.b@example.com', 'period=2028-Q3');
    const pHead = await get('/api/planning/projects', 'head.dept@example.com', 'period=2028-Q3');
    check('private plan visible only to creator and Admin',
      pMgrA.j.projects.some(x => x.id === privId) &&
      pAdmin.j.projects.some(x => x.id === privId) &&
      !pMgrB.j.projects.some(x => x.id === privId) &&
      !pHead.j.projects.some(x => x.id === privId),
      { a: pMgrA.j.projects.some(x => x.id === privId), adm: pAdmin.j.projects.some(x => x.id === privId), b: pMgrB.j.projects.some(x => x.id === privId), h: pHead.j.projects.some(x => x.id === privId) });

    const capPriv = await get('/api/planning/capacity', 'manager.a@example.com', 'period=2028-Q3');
    const alPriv = await get('/api/planning/allocations', 'manager.a@example.com', 'period=2028-Q3');
    const eZCap = capPriv.j.engineers.find(e => e.code === engZ.code);
    const eZAl = alPriv.j.engineers.find(e => e.code === engZ.code);
    check('private plan does not occupy engineer in Capacity or Allocations',
      eZCap && eZCap.planAllocPct === 0 && eZAl && eZAl.planAllocPct === 0,
      { cap: eZCap && eZCap.planAllocPct, al: eZAl && eZAl.planAllocPct });

    const syncPriv = await post('/api/planning/projects/apply-allocations', 'manager.a@example.com', { id: privId });
    check('apply-allocations rejected for private plan -> 400', syncPriv.s === 400, syncPriv);

    // 5) Toggle Private -> Public: visible to dept head & occupies resources immediately
    const toPub = await post('/api/planning/projects/visibility', 'manager.a@example.com', { id: privId, visibility: 'public' });
    const pHeadPub = await get('/api/planning/projects', 'head.dept@example.com', 'period=2028-Q3');
    const capPub = await get('/api/planning/capacity', 'manager.a@example.com', 'period=2028-Q3');
    const eZPub = capPub.j.engineers.find(e => e.code === engZ.code);
    check('switching private -> public shares plan and occupies engineer',
      toPub.s === 200 && toPub.j.visibility === 'public' &&
      pHeadPub.j.projects.some(x => x.id === privId) &&
      eZPub && eZPub.planAllocPct === 100,
      { toPub, headSees: pHeadPub.j.projects.some(x => x.id === privId), zPl: eZPub && eZPub.planAllocPct });

    // 6) Toggle Public -> Private: hides from dept head & releases occupancy immediately
    const toPrv = await post('/api/planning/projects/visibility', 'manager.a@example.com', { id: privId, visibility: 'private' });
    const pHeadPrv = await get('/api/planning/projects', 'head.dept@example.com', 'period=2028-Q3');
    const capPrv2 = await get('/api/planning/capacity', 'manager.a@example.com', 'period=2028-Q3');
    const eZPrv2 = capPrv2.j.engineers.find(e => e.code === engZ.code);
    check('switching public -> private hides plan and releases occupancy',
      toPrv.s === 200 && toPrv.j.visibility === 'private' &&
      !pHeadPrv.j.projects.some(x => x.id === privId) &&
      eZPrv2 && eZPrv2.planAllocPct === 0,
      { toPrv, headSees: pHeadPrv.j.projects.some(x => x.id === privId), zPl: eZPrv2 && eZPrv2.planAllocPct });

    // Clean up prior 2028-Q3 tasks before isolated B/M/E overlap checks
    await post('/api/planning/projects/delete', 'manager.a@example.com', { id: privId });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: t3Id });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: t1Id });

    // 7) B/M/E (beginning / middle / end of month) precision & quarter-crossing
    const bmeB = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'BME-Test', subproject: 'Early', scenario: 'Baseline', period: '2028-Q3', startMonth: 1, startPart: 'B', durationMonths: 0.5, visibility: 'public', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 0.5, minLeadLevel: 3 }],
      roster: [{ employeeId: engY.id, skillCode: 'RTL', allocPct: 100 }],
    });
    const bmeBId = bmeB.j.project.id;
    const sgJulE = await post('/api/planning/projects/suggest', 'head.dept@example.com', {
      name: 'BME-Test', subproject: 'Late', period: '2028-Q3', startMonth: 1, startPart: 'E', durationMonths: 0.25,
      demands: [{ skillCode: 'RTL', effortEm: 0.25, minLeadLevel: 3 }], otherPlansMode: 'active_draft',
    });
    check('B/M/E: 0.5m task at Jul/B does not overlap Jul/E', bmeB.s === 200 && bmeB.j.project.startPart === 'B' && sgJulE.s === 200 && sgJulE.j.otherLoadedCount === 0, { sp: bmeB.j.project.startPart, loaded: sgJulE.j.otherLoadedCount });

    const bmeM = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'BME-Spill', scenario: 'Baseline', period: '2028-Q3', startMonth: 1, startPart: 'M', durationMonths: 3, visibility: 'public', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engZ.id, skillCode: 'RTL', allocPct: 40 }],
    });
    const bmeMId = bmeM.j.project.id;
    const capBmeQ4 = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2028-Q4');
    const eZBmeQ4 = capBmeQ4.j.engineers.find(e => e.code === engZ.code);
    const clonedBme = await post('/api/planning/projects/clone', 'head.dept@example.com', { id: bmeMId, scenario: 'Clone B' });
    check('B/M/E: 3m task at Jul/M spills into Q4 and clone preserves startMonth/startPart',
      bmeM.s === 200 && bmeM.j.project.startPart === 'M' &&
      eZBmeQ4 && eZBmeQ4.planAllocations.some(x => x.project === 'BME-Spill' && x.startPart === 'M') &&
      clonedBme.s === 200 && clonedBme.j.project.startMonth === 1 && clonedBme.j.project.startPart === 'M',
      { q4: eZBmeQ4 && eZBmeQ4.planAllocations, clone: clonedBme.j && { sm: clonedBme.j.project.startMonth, sp: clonedBme.j.project.startPart } });

    // 8) Cleanup
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: clonedBme.j.project.id });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: bmeMId });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: bmeBId });
  }

  // 8f. Auto-estimate Best / Typical / Worst plans (isolated in 2029-Q1)
  {
    const gDeny = await post('/api/planning/projects/suggest-plans', null, { demands, durationMonths: 6, period: '2029-Q1' });
    const eDeny = await post('/api/planning/projects/suggest-plans', 'eng.a01@example.com', { demands, durationMonths: 6, period: '2029-Q1' });
    check('guest & engineer blocked from suggest-plans -> 403', gDeny.s === 403 && eDeny.s === 403, { g: gDeny.s, e: eDeny.s });

    const spRes = await post('/api/planning/projects/suggest-plans', 'head.dept@example.com', {
      demands, durationMonths: 6, period: '2029-Q1', startMonth: 2, startPart: 'M', includeGrowth: true,
    });
    const pl = spRes.j && spRes.j.plans;
    const bEst = pl && pl.best && pl.best.eval && pl.best.eval.estMonths;
    const tEst = pl && pl.typical && pl.typical.eval && pl.typical.eval.estMonths;
    const wEst = pl && pl.worst && pl.worst.eval && pl.worst.eval.estMonths;
    check('suggest-plans returns valid Best / Typical / Worst options',
      spRes.s === 200 && pl && pl.best && pl.typical && pl.worst &&
      pl.best.roster.length > 0 && pl.typical.roster.length > 0 && pl.worst.roster.length > 0 &&
      typeof bEst === 'number' && typeof tEst === 'number' && typeof wEst === 'number' &&
      pl.best.planFte > 0 && pl.typical.planFte > 0 && pl.worst.planFte > 0 &&
      !!pl.best.generalLeadId && !!pl.typical.generalLeadId && !!pl.worst.generalLeadId &&
      !!pl.best.tagline && !!pl.typical.tagline && !!pl.worst.tagline,
      spRes.j && { bEst, tEst, wEst, bFte: pl && pl.best && pl.best.planFte, wFte: pl && pl.worst && pl.worst.planFte });
    check('suggest-plans finish times follow best <= typical <= worst with best < worst',
      bEst <= tEst && tEst <= wEst && bEst < wEst,
      { bEst, tEst, wEst });
  }

  // 8g. Non-overlapping sibling scenario in another quarter must not suppress auto-sync
  {
    const capDup = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2029-Q3');
    const engD = capDup.j.engineers.find(e => e.code === 'A04') || capDup.j.engineers[0];
    const pOld = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'DupQ-Proj', scenario: 'Old Q2 Active', period: '2029-Q2', startMonth: 1, startPart: 'B', durationMonths: 1, visibility: 'public', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 1, minLeadLevel: 3 }],
      roster: [{ employeeId: engD.id, skillCode: 'RTL', allocPct: 25 }],
    });
    const pNew = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'DupQ-Proj', scenario: 'New Q3 Draft', period: '2029-Q3', startMonth: 1, startPart: 'B', durationMonths: 3, visibility: 'public', status: 'Draft',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engD.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const alQ3 = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2029-Q3&planMode=active_draft');
    const rowD = alQ3.j.engineers.find(e => e.code === engD.code);
    const prQ3 = await get('/api/planning/projects', 'head.dept@example.com', 'period=2029-Q3');
    const prNew = prQ3.j.projects.find(x => x.id === pNew.j.project.id);
    check('non-overlapping Active scenario in Q2 does not suppress Q3 Draft auto-sync',
      pOld.s === 200 && pNew.s === 200 && rowD && rowD.planAllocPct === 50 && rowD.planAllocations.some(x => x.project === 'DupQ-Proj' && x.scenario === 'New Q3 Draft'),
      rowD && { pl: rowD.planAllocPct, items: rowD.planAllocations });
    check('saved project and auto-synced plan allocation include resolved createdByName',
      pNew.j.project.createdBy === 'head.dept@example.com' &&
      typeof pNew.j.project.createdByName === 'string' && pNew.j.project.createdByName.length > 0 && pNew.j.project.createdByName !== pNew.j.project.createdBy &&
      prNew && prNew.createdByName === pNew.j.project.createdByName &&
      rowD.planAllocations.some(x => x.project === 'DupQ-Proj' && x.createdBy === 'head.dept@example.com' && x.createdByName === pNew.j.project.createdByName),
      { saved: pNew.j.project.createdByName, list: prNew && prNew.createdByName, alloc: rowD && rowD.planAllocations });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pNew.j.project.id });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pOld.j.project.id });
  }

  // 8h. Assignment notifications (Bell Updates) & assignedPeriods on My Allocation (isolated in 2029-Q4 / 2030-Q1)
  {
    const capN = await get('/api/planning/capacity', 'head.dept@example.com', 'period=2029-Q4');
    const engN = capN.j.engineers.find(e => e.code === 'A05') || capN.j.engineers.find(e => e.code === 'A01') || capN.j.engineers[0];
    const alMgrN = await get('/api/planning/allocations', 'head.dept@example.com', 'period=2029-Q4');
    const engNEmail = (alMgrN.j.engineers.find(e => e.code === engN.code) || {}).email;
    const nBase = await get('/api/notifications', engNEmail);
    const baseBadge = nBase.j.badge;

    const pPrivN = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'Notif-Priv', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 6,
      visibility: 'private', status: 'Active',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engN.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const pDraftN = await post('/api/planning/projects/save', 'head.dept@example.com', {
      name: 'Notif-Draft', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 6,
      visibility: 'public', status: 'Draft',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engN.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const nHidden = await get('/api/notifications', engNEmail);
    const alHidden = await get('/api/planning/allocations', engNEmail, 'period=2026-Q4');
    const alDrfQ = await get('/api/planning/allocations', engNEmail, 'period=2029-Q4');
    const drfAp = (alDrfQ.j.assignedPeriods || []).find(x => x.period === '2029-Q4');
    const drfSelf = alDrfQ.j.engineers[0];
    check('Private Active is hidden everywhere; Public Draft shows on My Allocation without notifying',
      !nHidden.j.sent.some(x => /Notif-(Priv|Draft)/.test(x.title)) &&
      !nHidden.j.todo.some(x => /Notif-(Priv|Draft)/.test(x.title)) &&
      !!drfAp && drfAp.planCount === 1 && drfAp.draftCount === 1 && drfAp.totalPct === 50 &&
      !!drfSelf && drfSelf.planAllocations.some(p => p.project === 'Notif-Draft' && p.status === 'Draft') &&
      !drfSelf.planAllocations.some(p => p.project === 'Notif-Priv') &&
      !(alHidden.j.assignedPeriods || []).some(x => x.totalPct === 100),
      { sent: nHidden.j.sent.map(x => x.title), ap: alDrfQ.j.assignedPeriods, items: drfSelf && drfSelf.planAllocations });

    // Switch draft -> Active (becomes Public + Active)
    const stAct = await post('/api/planning/projects/status', 'head.dept@example.com', { id: pDraftN.j.project.id, status: 'Active' });
    const nAct = await get('/api/notifications', engNEmail);
    const alActQ = await get('/api/planning/allocations', engNEmail, 'period=2029-Q4');
    const actAp = (alActQ.j.assignedPeriods || []).find(x => x.period === '2029-Q4');
    const hit = nAct.j.sent.find(x => x.kind === 'planning' && /Notif-Draft/.test(x.title));
    check('Public Active assignment sends unread bell Update with deep-link & owner without inflating todo badge',
      stAct.s === 200 && !!hit && hit.unread === true &&
      hit.href === '#planning/allocations/2029-Q4' &&
      /50%/.test(hit.title) && /Nov\/M/.test(hit.text) && /6m/.test(hit.text) && /RTL/.test(hit.text) &&
      hit.text.includes(pDraftN.j.project.createdByName) &&
      !!actAp && actAp.draftCount === 0 &&
      nAct.j.badge === baseBadge,
      { hit, actAp, badge: nAct.j.badge, baseBadge });

    // Mark read -> unrelated notes edit keeps it read -> % change makes it unread again
    await post('/api/notifications/read', engNEmail, { keys: [hit.key] });
    await post('/api/planning/projects/save', 'head.dept@example.com', {
      id: pDraftN.j.project.id,
      name: 'Notif-Draft', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 6,
      visibility: 'public', status: 'Active', notes: 'Unrelated note update',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engN.id, skillCode: 'RTL', allocPct: 50 }],
    });
    const nSame = await get('/api/notifications', engNEmail);
    const hitSame = nSame.j.sent.find(x => x.key === hit.key);
    await post('/api/planning/projects/save', 'head.dept@example.com', {
      id: pDraftN.j.project.id,
      name: 'Notif-Draft', scenario: 'Baseline', period: '2029-Q4', startMonth: 2, startPart: 'M', durationMonths: 6,
      visibility: 'public', status: 'Active', notes: 'Changed pct',
      demands: [{ skillCode: 'RTL', effortEm: 3, minLeadLevel: 3 }],
      roster: [{ employeeId: engN.id, skillCode: 'RTL', allocPct: 75 }],
    });
    const nUpd = await get('/api/notifications', engNEmail);
    const hitUpd = nUpd.j.sent.find(x => x.kind === 'planning' && /Notif-Draft/.test(x.title));
    check('unrelated notes edit keeps bell item read; allocation % change triggers new unread item',
      !!hitSame && hitSame.unread === false &&
      !!hitUpd && hitUpd.key !== hit.key && hitUpd.unread === true && /75%/.test(hitUpd.title),
      { hitSame: hitSame && hitSame.unread, hitUpd });

    // assignedPeriods lists both 2029-Q4 and 2030-Q1 as upcoming even when viewing 2026-Q4
    const alUp = await get('/api/planning/allocations', engNEmail, 'period=2026-Q4');
    const ap9 = (alUp.j.assignedPeriods || []).find(x => x.period === '2029-Q4');
    const ap0 = (alUp.j.assignedPeriods || []).find(x => x.period === '2030-Q1');
    check('My Allocation returns assignedPeriods for spanned future quarters and includes them in periods',
      !!ap9 && ap9.planCount >= 1 && ap9.totalPct === 75 && ap9.isUpcoming === true &&
      !!ap0 && ap0.planCount >= 1 && ap0.totalPct === 75 && ap0.isUpcoming === true &&
      alUp.j.periods.includes('2029-Q4') && alUp.j.periods.includes('2030-Q1'),
      { ap: alUp.j.assignedPeriods, periods: alUp.j.periods });

    // Switching back to Private removes bell item and assignedPeriods
    await post('/api/planning/projects/visibility', 'head.dept@example.com', { id: pDraftN.j.project.id, visibility: 'private' });
    const nOff = await get('/api/notifications', engNEmail);
    const alOff = await get('/api/planning/allocations', engNEmail, 'period=2026-Q4');
    check('switching project back to Private removes bell item and assignedPeriods',
      !nOff.j.sent.some(x => /Notif-Draft/.test(x.title)) &&
      !(alOff.j.assignedPeriods || []).some(x => x.period === '2029-Q4' || x.period === '2030-Q1'),
      { sent: nOff.j.sent.map(x => x.title), ap: alOff.j.assignedPeriods });

    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pDraftN.j.project.id });
    await post('/api/planning/projects/delete', 'head.dept@example.com', { id: pPrivN.j.project.id });
  }

  // 8b. Home Resource Planning summary endpoint (/api/planning/home)
  {
    const hmMgr = await get('/api/planning/home', 'head.dept@example.com', 'period=2027-Q1');
    const hmDept = await get('/api/planning/home', 'head.dept@example.com', 'period=2027-Q1&department=' + encodeURIComponent(hmMgr.j.quarters[0].sections[0].department));
    const hmEng = await get('/api/planning/home', 'eng.a01@example.com', 'period=2027-Q1');
    const hmGuest = await get('/api/planning/home', undefined, 'period=2027-Q1');
    check('GET /api/planning/home returns 4-quarter forecast for manager with department filter',
      hmMgr.s === 200 && hmMgr.j.hidden === false && hmMgr.j.selfOnly === false &&
      Array.isArray(hmMgr.j.quarters) && hmMgr.j.quarters.length === 4 &&
      hmMgr.j.quarters[0].period === '2027-Q1' && hmMgr.j.quarters[3].period === '2027-Q4' &&
      Array.isArray(hmMgr.j.quarters[0].skills) && hmMgr.j.quarters[0].skills.length > 0 &&
      Array.isArray(hmMgr.j.quarters[0].sections) && hmMgr.j.quarters[0].sections.length > 0 &&
      hmDept.s === 200 && hmDept.j.quarters.length === 4 &&
      hmDept.j.quarters[0].total <= hmMgr.j.quarters[0].total,
      { mgrQ: hmMgr.j.quarters && hmMgr.j.quarters.length, deptTot: hmDept.j.quarters && hmDept.j.quarters[0].total });
    check('GET /api/planning/home returns selfOnly for engineer and blocks guest with 403',
      hmEng.s === 200 && hmEng.j.hidden === false && hmEng.j.selfOnly === true &&
      !!hmEng.j.own && Array.isArray(hmEng.j.assignedPeriods) &&
      hmGuest.s === 403,
      { eng: hmEng.j && { selfOnly: hmEng.j.selfOnly, hasOwn: !!hmEng.j.own }, guestStatus: hmGuest.s, guest: hmGuest.j });
  }

  // 9. Styled XLSX writer produces valid ZIP and strips messy values
  const XL = require('../public/xlsx.js');
  const buf = XL.buildSheets([
    { name: 'Summary', title: 'Test Plan', subtitle: 'Sub', rows: [['Project', 'Status', 'Val'], ['Alpha', 'Healthy', 12], ['Bad', 'Critical', NaN], ['U', undefined, '▲ 3']], },
  ]);
  const text = Buffer.from(buf).toString('latin1');
  check('XL.buildSheets emits valid ZIP with styles.xml, autoFilter, mergeCells and strips NaN/undefined',
    buf[0] === 0x50 && buf[1] === 0x4b && buf[2] === 0x03 && buf[3] === 0x04 &&
    text.includes('xl/styles.xml') && text.includes('autoFilter') && text.includes('mergeCells') &&
    !text.includes('>NaN<') && !text.includes('>undefined<') && XL.cleanVal('▲ 3') === '3' && XL.cleanVal(NaN) === '',
    { magic: [buf[0], buf[1], buf[2], buf[3]] });

  console.log('RESULT pass=' + pass + ' fail=' + fail);
  process.exit(fail ? 1 : 0);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
