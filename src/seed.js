'use strict';
// PLACEHOLDER example data only. Admin will configure real skills, sections and people later.
// Mirrors the deck: 48 engineers, 3 sections (18/16/14), 6 skills, years 2023-2026.
const { open, DB_PATH } = require('./db.js');
const db = open();

// node src/seed.js --empty : only the level scale and one planned cycle (no people, no skills). Refuses to wipe a database that holds data unless --force (a backup copy is made first).
const EMPTY = process.argv.includes('--empty');
if (EMPTY) {
  const held = db.prepare('SELECT (SELECT COUNT(*) FROM employee) + (SELECT COUNT(*) FROM skill) n').get().n;
  if (held > 0) {
    if (!process.argv.includes('--force')) { console.error('This database already holds data (' + DB_PATH + '). --empty would wipe it. Run again with --force; a backup copy is made first.'); process.exit(2); }
    const bak = DB_PATH + '.bak-' + new Date().toISOString().replace(/[:.]/g, '-');
    require('node:fs').copyFileSync(DB_PATH, bak); console.log('Backup copy: ' + bak);
  }
}

// Deterministic PRNG so the seed is reproducible
let s = 42;
const rnd = () => ((s = (s * 1664525 + 1013904223) % 4294967296) / 4294967296);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

db.exec('PRAGMA foreign_keys = OFF;');
for (const t of ['mail_optout','mail_outbox','mail_state','cycle_skill','cycle_subskill','cycle_level','cycle_employee','audit_log','notif_read','change_request','sub_assessment','target','assessment','assessment_status','cycle','employee','subskill','level_def','skill','level_scale']) {
  db.exec('DELETE FROM ' + t + ';');
}
db.exec('PRAGMA foreign_keys = ON;');
db.exec('BEGIN;');

// ---- Level scale
const scale = [
  [5,'Leader','Sets direction and trains others',"Designs the team's flow; mentors seniors",'#1a7f37'],
  [4,'Expert','Solves hard cases alone','Debugs cross-block issues without help','#56b36b'],
  [3,'Independent','Delivers without help','Owns a block end to end','#f2c94c'],
  [2,'Guided','Needs review on work','Works with a reviewer on each task','#f2994a'],
  [1,'Aware','Knows the basics','Understands concepts, no hands-on delivery','#eb5757'],
];
const insScale = db.prepare('INSERT INTO level_scale(level,name,descriptor,evidence,color) VALUES (?,?,?,?,?)');
scale.forEach(r => insScale.run(...r));
if (EMPTY) {
  const y0 = new Date().getFullYear();
  db.prepare("INSERT INTO cycle(year,state,self_due,review_due,final_due) VALUES (?,'Planned',NULL,NULL,NULL)").run(y0);
  db.exec('COMMIT;');
  console.log('Empty database ready: level scale and a planned cycle ' + y0 + '. Sign in with an address from SKILL_ADMIN_EMAILS, then add skills, people and deadlines in Admin.');
  process.exit(0);
}

// ---- Skills and sub-skills (example)
const skills = [
  ['RTL','RTL design',20,2023,[['Micro-architecture',40],['Coding quality',30],['CDC / RDC',30]]],
  ['SYN','Synthesis',15,2023,[['Constraints (SDC)',40],['QoR analysis',30],['Timing closure',30]]],
  ['VER','Verification',20,2023,[['UVM',30],['Formal',25],['Coverage closure',25],['Debug',20]]],
  ['AI','AI / ML',15,2025,[['Prompt & agent use',40],['Model basics',30],['Flow automation',30]]],
  ['SCR','Scripting & flow',15,2023,[['Python',35],['Tcl',25],['CI',20],['Data handling',20]]],
  ['COL','Collaboration',15,2023,[['Handoff quality',40],['Documentation',30],['Mentoring',30]]],
];
const insSkill = db.prepare('INSERT INTO skill(code,name,weight,active_from,sort_order) VALUES (?,?,?,?,?)');
const insSub = db.prepare('INSERT INTO subskill(skill_id,name,share,active_from) VALUES (?,?,?,?)');
const skillIds = {};
skills.forEach((k, i) => {
  const r = insSkill.run(k[0], k[1], k[2], k[3], i + 1);
  skillIds[k[0]] = Number(r.lastInsertRowid);
  k[4].forEach(([n, sh]) => insSub.run(skillIds[k[0]], n, sh, k[3]));
});
const codes = skills.map(k => k[0]);

// ---- Cycles
const insCycle = db.prepare('INSERT INTO cycle(year,state,self_due,review_due,final_due) VALUES (?,?,?,?,?)');
[2023,2024,2025].forEach(y => insCycle.run(y,'Closed', y+'-11-30', y+'-12-15', y+'-12-31'));
insCycle.run(2026,'Open','2026-11-30','2026-12-15','2026-12-31');
insCycle.run(2027,'Planned',null,null,null);

// ---- People
const insEmp = db.prepare('INSERT INTO employee(code,name,email,section,manager_email,exp_years,role,reviewer_id,approver_id,backup_approver_id) VALUES (?,?,?,?,?,?,?,?,?,?)');
const mk = (code,name,email,sec,mgrEmail,exp,role,rev=null,app=null,bak=null) =>
  Number(insEmp.run(code,name,email,sec,mgrEmail,exp,role,rev,app,bak).lastInsertRowid);

const head = mk('HEAD','Dept Head','head.dept@example.com','All',null,20,'DeptHead');
mk('ADM1','Admin 1','admin.1@example.com','All',null,null,'Admin');
const mgr = {}, rev = {};
for (const sec of ['A','B','C']) {
  const l = sec.toLowerCase();
  mgr[sec] = mk('MGR'+sec,'Manager '+sec,'manager.'+l+'@example.com',sec,null,14,'Approver',null,head);
  rev[sec] = mk('REV'+sec+'1','Reviewer '+sec+'1','reviewer.'+l+'1@example.com',sec,'manager.'+l+'@example.com',9,'Reviewer',null,mgr[sec],head);
}

// 2026 status counts per section, from slide 9 (A: 10/7/1, B: 7/7/2, C: 3/7/4)
const plan = {
  A: { Approved:10, FinalJudged:1, Reviewed:3, SelfEvaluated:3, Draft:1 },
  B: { Approved:7,  FinalJudged:2, Reviewed:2, SelfEvaluated:3, Draft:2 },
  C: { Approved:3,  FinalJudged:2, Reviewed:2, SelfEvaluated:3, Draft:4 },
};
const bias = { A: 0.15, B: 0.0, C: -0.1 };
const skillBias = { RTL:0.1, SYN:0.1, VER:0, AI:-0.4, SCR:0, COL:0.15 };
const order = ['Draft','SelfEvaluated','Reviewed','FinalJudged','Approved'];
const rank = st => order.indexOf(st);
const planNote = {
  RTL: ['Lead block micro-architecture review; mentor 1 junior','Led CDC review (Q2); mentored a junior'],
  SYN: ['Take SDC / timing-closure course; own constraints for next tape-in','Course completed (Oct); owned SDC for block X'],
  VER: ['Learn formal basics; write 2 assertion suites','Formal workshop attended; 1 suite written'],
  AI:  ['Build a lint-triage agent; present at team demo','Prototype built; demo given (Nov)'],
  SCR: ['Refactor 2 flow scripts into Python packages','Not started'],
  COL: ['Run weekly handoff sync; draft handoff doc template','Sync running since Sep; template drafted'],
};

// ---- Sub-skill levels: skill level = weighted mean of its sub-skills, rounded half up (slide 26)
const subsOf = {};
for (const c of codes) subsOf[c] = db.prepare('SELECT id, share, active_from FROM subskill WHERE skill_id=? ORDER BY id').all(skillIds[c]).map(r => ({ id: Number(r.id), share: r.share, from: r.active_from }));
const insSubA = db.prepare('INSERT INTO sub_assessment(employee_id,year,subskill_id,self_level,reviewer_level,final_level) VALUES (?,?,?,?,?,?)');
const wmean = (subs, lv) => { let S = 0, T = 0; subs.forEach((x, i) => { S += x.share * lv[i]; T += x.share; }); return Math.floor((2 * S + T) / (2 * T)); };
function withSubs(id, year, c, selfV, review, fin, tgt) {
  const subs = subsOf[c].filter(x => x.from <= year);
  if (!subs.length) return [selfV, review, fin, tgt];
  const spread = lv => (lv == null ? null : subs.map(() => clamp(lv + [-1, 0, 0, 1][Math.floor(rnd() * 4)], 1, 5)));
  const sl = spread(selfV), rl = spread(review), fl = fin == null ? null : rl;   // approved final = reviewer sub-levels
  subs.forEach((x, i) => insSubA.run(id, year, x.id, sl ? sl[i] : null, rl ? rl[i] : null, fl ? fl[i] : null));
  return [sl ? wmean(subs, sl) : null, rl ? wmean(subs, rl) : null, fl ? wmean(subs, fl) : null, tgt];
}const insStatus = db.prepare('INSERT INTO assessment_status(employee_id,year,status,opened,updated_after_review,updated_at) VALUES (?,?,?,?,?,?)');
const insAss = db.prepare('INSERT INTO assessment(employee_id,year,skill_id,self_level,reviewer_level,final_level,target_level,ld_plan,ld_actual) VALUES (?,?,?,?,?,?,?,?,?)');

for (const sec of ['A','B','C']) {
  const list = [];
  for (const [st, c] of Object.entries(plan[sec])) for (let i = 0; i < c; i++) list.push(st);
  list.sort((a, b) => rank(b) - rank(a)); // approved engineers first, as in the deck
  const l = sec.toLowerCase();
  list.forEach((st26, i) => {
    const code = sec + String(i + 1).padStart(2, '0');
    const exp = 3 + Math.floor(rnd() * 13);
    const id = mk(code, 'Eng ' + code, 'eng.' + code.toLowerCase() + '@example.com', sec,
      'manager.' + l + '@example.com', exp, 'Engineer', rev[sec], mgr[sec], head);
    const base = 1.9 + rnd() * 0.9 + bias[sec];
    for (const year of [2023, 2024, 2025, 2026]) {
      const status = year < 2026 ? 'Approved' : st26;       // closed years are fully approved
      const upd = status === 'Reviewed' && rnd() < 0.3 ? 1 : 0;
      insStatus.run(id, year, status, status === 'SelfEvaluated' ? 0 : 1, upd, year + '-12-' + String(10 + Math.floor(rnd() * 12)));
      for (const c of codes) {
        if (c === 'AI' && year < 2025) continue;             // AI / ML active from 2025
        const truth = clamp(Math.round(base + (year - 2023) * 0.25 + skillBias[c] + (rnd() - 0.5) * 1.4), 1, 5);
        const self = clamp(truth + Math.round((rnd() - 0.4) * 1.6), 1, 5);
        const review = rank(status) >= 2 ? clamp(truth + Math.round((rnd() - 0.5) * 1.2), 1, 5) : null;
        const fin = status === 'Approved' ? (review ?? truth) : null;   // Final is official only when Approved
        const selfV = rank(status) >= 1 ? self : null;
        const tgt = clamp((fin ?? truth) + (rnd() < 0.7 ? 1 : 0), 1, 5);
        const cur = year === 2026;
        insAss.run(id, year, skillIds[c], ...withSubs(id, year, c, selfV, review, fin, tgt),
          cur ? planNote[c][0] : null, cur && fin ? planNote[c][1] : null);
      }
    }
  });
}

// ---- Targets: default 3.5, three section overrides as in the deck
const insT = db.prepare('INSERT INTO target(year,scope,skill_code,value) VALUES (?,?,?,?)');
for (const y of [2023,2024,2025,2026]) for (const scope of ['Department','A','B','C']) for (const c of [...codes,'AVG']) insT.run(y, scope, c, 3.5);
db.prepare("UPDATE target SET value=3.8 WHERE year=2026 AND scope='A' AND skill_code='RTL'").run();
db.prepare("UPDATE target SET value=3.8 WHERE year=2026 AND scope='B' AND skill_code='SYN'").run();
db.prepare("UPDATE target SET value=3.8 WHERE year=2026 AND scope='C' AND skill_code='VER'").run();

// ---- Sample audit log
const insAud = db.prepare('INSERT INTO audit_log(ts,actor,action,object,before,after,version) VALUES (?,?,?,?,?,?,?)');
[
  ['2026-12-23 11:36','manager.a','Approved change request','Eng A03 - SYN','2','3','v4'],
  ['2026-12-23 09:12','admin.1','Changed approver','Eng B01','manager.b','head.dept','v2'],
  ['2026-12-22 17:40','Eng A03','Requested edit','SYN level','2','3 (pending)',null],
  ['2026-12-22 08:00','system','HR import','48 rows','','2 updated, 1 new','v12'],
  ['2026-12-20 14:05','admin.1','Changed deadline','Final due 2026','12-15','12-31','v3'],
  ['2026-12-19 10:30','admin.1','Added sub-skill','RTL - CDC / RDC','','30% share','v7'],
  ['2026-12-18 16:20','manager.c','Rejected change request','Eng C02 - AI','2','3','v2'],
].forEach(r => insAud.run(...r));

for (const c of db.prepare("SELECT year FROM cycle WHERE state='Closed'").all()) {
  db.prepare('INSERT OR REPLACE INTO cycle_employee(year,employee_id,name,email,section,manager_email,exp_years,role,reviewer_id,approver_id,backup_approver_id,active) SELECT ?, id, name, email, section, manager_email, CASE WHEN exp_years IS NULL THEN NULL ELSE MAX(0, exp_years - (? - ?)) END, role, reviewer_id, approver_id, backup_approver_id, active FROM employee').run(c.year, 2026, c.year);
}
for (const c of db.prepare("SELECT year FROM cycle WHERE state<>'Planned'").all()) {
  db.prepare('INSERT OR REPLACE INTO cycle_skill(year,skill_id,name,weight) SELECT ?, id, name, weight FROM skill').run(c.year);
  db.prepare('INSERT OR REPLACE INTO cycle_subskill(year,subskill_id,name,share) SELECT ?, id, name, share FROM subskill').run(c.year);
  db.prepare('INSERT OR REPLACE INTO cycle_level(year,level,name,descriptor,evidence,color) SELECT ?, level, name, descriptor, evidence, color FROM level_scale').run(c.year);
}
db.exec('COMMIT;');

// ---- Summary
const q = sql => db.prepare(sql).all();
console.log('engineers:', q("SELECT COUNT(*) c FROM employee WHERE role='Engineer'")[0].c);
console.log('2026 status by section:');
q("SELECT e.section sec, a.status st, COUNT(*) c FROM assessment_status a JOIN employee e ON e.id=a.employee_id WHERE a.year=2026 AND e.role='Engineer' GROUP BY e.section, a.status ORDER BY e.section").forEach(r => console.log('  ' + r.sec + ' ' + r.st + ' ' + r.c));
console.log('self done (not Draft):', q("SELECT COUNT(*) c FROM assessment_status WHERE year=2026 AND status<>'Draft'")[0].c - 0);
console.log('review done (Reviewed+):', q("SELECT COUNT(*) c FROM assessment_status WHERE year=2026 AND status IN ('Reviewed','FinalJudged','Approved')")[0].c);
console.log('avg final 2026 (approved):', q("SELECT ROUND(AVG(final_level),2) a FROM assessment WHERE year=2026 AND final_level IS NOT NULL")[0].a);