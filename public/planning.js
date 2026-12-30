'use strict';
// Resource Planning & Estimation UI: Capacity & Risk, Project Estimator (EM/EW, scenarios, Excel export),
// and lightweight quarterly Allocations + Manager-requested self-update approval workflow.
(function () {
  const EW_PER_EM = 4;
  const r2 = v => (v == null || !Number.isFinite(v) ? 0 : Math.round(v * 100) / 100);
  const r1 = v => (v == null || !Number.isFinite(v) ? '-' : (Math.round(v * 10) / 10).toFixed(1));
  const plState = {
    period: '',
    dept: 'All',
    section: 'All',
    showFree: false,
    est: null,
    estId: null,
    compare: false,
  };

  const rolesOfMe = () => (M && M.me ? (M.me.roles || [M.me.role]) : []);
  const canSeeCap = () => rolesOfMe().some(r => ['Admin', 'DeptHead', 'Approver', 'Reviewer'].includes(r));

  function plTabs(cur) {
    const tabs = canSeeCap()
      ? [['capacity', 'Capacity & Risk'], ['estimator', 'Project Estimator'], ['allocations', 'Allocations']]
      : [['allocations', 'My Allocation']];
    return '<div class="tabs">' + tabs.map(t =>
      '<a class="tab' + (t[0] === cur ? ' on' : '') + '" href="#planning/' + t[0] + '">' + esc(t[1]) + '</a>'
    ).join('') + '</div>';
  }

  const riskBadge = (risk, label) => {
    const cls = risk === 'red' ? 'r-red' : risk === 'amber' ? 'r-amb' : 'r-ok';
    const txt = label || (risk === 'red' ? 'Critical' : risk === 'amber' ? 'Watch' : 'Healthy');
    return '<span class="pl-risk ' + cls + '">' + esc(txt) + '</span>';
  };

  // ---------- client-side mirror of server evaluateProject for instant feedback ----------
  function evalLocal(draft, engs, mults) {
    const mm = Object.fromEntries(mults.map(m => [m.level, m]));
    const engById = new Map(engs.map(e => [Number(e.id), e]));
    const dur = Math.max(0.25, Number(draft.durationMonths) || 6);
    const bySkill = [];
    const empSet = new Set();
    let totalEm = 0, growthHits = 0, maxEst = 0, anyUnstaffed = false, bottleneck = null, worst = 'ok';
    const rk = x => (x === 'red' ? 2 : x === 'amber' ? 1 : 0);

    for (const d of draft.demands) {
      const em = Math.max(0, Number(d.effortEm) || 0);
      const minLead = Number(d.minLeadLevel) || 3;
      totalEm += em;
      let raw = 0, jr = 0, mCap = 0, mNeed = 0, hasLead = false, gCnt = 0;
      const assigned = [];
      for (const r of draft.roster) {
        if (r.skillCode !== d.skillCode) continue;
        const e = engById.get(Number(r.employeeId));
        if (!e) continue;
        const pct = Number(r.allocPct) || 0;
        if (pct <= 0) continue;
        empSet.add(e.id);
        const lv = e.skills[d.skillCode] != null ? Number(e.skills[d.skillCode]) : null;
        const mi = lv != null ? (mm[lv] || { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 }) : { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 };
        const share = pct / 100;
        raw += mi.mult * share;
        if (lv != null && lv >= minLead) hasLead = true;
        if (lv == null || lv <= 2) { jr++; mNeed += mi.mentor_need * share; }
        else if (lv >= 4) mCap += mi.mentor_cap;
        const g = e.goals && e.goals[d.skillCode] != null ? Number(e.goals[d.skillCode]) : null;
        const isGrowth = lv != null && lv <= 2 && g != null && g > lv;
        if (isGrowth) { gCnt++; growthHits++; }
        assigned.push({ ...r, code: e.code, name: e.name, level: lv, mult: mi.mult, contrib: r2(mi.mult * share), isGrowth, goal: g });
      }
      const overhead = jr > mCap ? mNeed : (jr > 0 ? mNeed * 0.5 : 0);
      const eff = Math.max(0, raw - overhead);
      const req = em / dur;
      const estM = eff > 0.01 ? em / eff : null;
      let risk = 'ok';
      if (em > 0) {
        if (eff <= 0.01 || !hasLead || (estM != null && estM > dur * 1.15)) risk = 'red';
        else if ((estM != null && estM > dur) || jr > mCap) risk = 'amber';
      }
      if (em > 0 && estM == null) anyUnstaffed = true;
      if (estM != null && estM > maxEst) { maxEst = estM; bottleneck = d.skillCode; }
      if (rk(risk) > rk(worst)) worst = risk;
      const flags = [];
      if (em > 0 && !assigned.length) flags.push('Unstaffed');
      else if (em > 0 && !hasLead) flags.push('No L' + minLead + '+ lead');
      if (jr > mCap) flags.push('Mentor shortage (' + jr + ' jr / ' + mCap + ' cap)');
      if (estM != null && estM > dur) flags.push('Over target (+' + r1(estM - dur) + 'm)');
      bySkill.push({ skillCode: d.skillCode, effortEm: r2(em), minLeadLevel: minLead, reqSpeed: r2(req), rawSpeed: r2(raw), mentorOverhead: r2(overhead), effSpeed: r2(eff), estMonths: r2(estM), hasLead, juniors: jr, mentorCap: mCap, growthCount: gCnt, risk, flags, assigned });
    }
    return {
      totalEm: r2(totalEm), durationMonths: r2(dur),
      estMonths: anyUnstaffed ? null : (maxEst > 0 ? r2(maxEst) : (draft.demands.length ? 0 : null)),
      bottleneckSkill: anyUnstaffed ? ((bySkill.find(x => x.effortEm > 0 && x.estMonths == null) || {}).skillCode || null) : bottleneck,
      overallRisk: worst, headcount: empSet.size, growthHits, bySkill,
    };
  }

  // ---------- TAB 1: CAPACITY & RISK ----------
  async function pageCapacity() {
    const qs = new URLSearchParams();
    if (plState.period) qs.set('period', plState.period);
    if (plState.dept !== 'All') qs.set('department', plState.dept);
    if (plState.section !== 'All') qs.set('section', plState.section);
    const d = await api('/api/planning/capacity?' + qs.toString());
    plState.period = d.period;
    const sum = d.summary;
    const multTxt = d.multipliers.map(m => 'L' + m.level + ': ' + m.mult.toFixed(2) + 'x').join(' · ');

    const cellHtml = (c, scope, skCode) => {
      const val = plState.showFree ? c.freeEffHc : c.effHc;
      const cls = c.busRisk === 'red' ? 'pl-cell-red' : c.busRisk === 'amber' ? 'pl-cell-amb' : '';
      return '<td class="pl-c ' + cls + '" data-tf-scope="' + esc(scope) + '" data-tf-skill="' + esc(skCode) + '" data-tip="' + esc(skCode + ' (' + scope + ')|Effective HC: ' + c.effHc + ' (free: ' + c.freeEffHc + ')|Leads (L4-5): ' + c.l45 + ', L3: ' + c.l3 + ', L1-2: ' + c.l12 + '|Click to inspect matching engineers') + '">' +
        '<b>' + r1(val) + '</b><small>' + c.l45 + 'L / ' + c.l3 + 'R / ' + c.l12 + 'J</small>' +
        (c.busRisk !== 'ok' ? '<div class="pl-bf">' + (c.busRisk === 'red' ? '&#9888; 0 ready' : '&#9888; 1 ready') + '</div>' : '') +
      '</td>';
    };

    const rowsHtml = d.matrix.map(g =>
      '<tr><td class="l"><b>' + esc(g.scope) + '</b> <small class="nv">(' + g.count + ')</small></td>' +
      d.skills.map(k => cellHtml(g.skills[k.code], g.scope, k.code)).join('') + '</tr>'
    ).join('') + '<tr class="tot"><td class="l">Total (' + d.total.count + ')</td>' +
      d.skills.map(k => cellHtml(d.total.skills[k.code], 'All', k.code)).join('') + '</tr>';

    const subHtml = d.subRisk.length
      ? '<div class="card"><h3>Sub-skill bus-factor watch <span>(&lt; 2 engineers at L3+)</span></h3><div class="pl-tags">' +
        d.subRisk.map(s => '<span class="pl-tag ' + (s.risk === 'red' ? 'red' : 'amb') + '">' + esc(s.skill) + ' &rsaquo; ' + esc(s.name) + ' <b>(' + s.ready + ' ready)</b></span>').join('') +
        '</div></div>'
      : '';

    $('#view').innerHTML =
      '<h2 class="pg">Resource planning &mdash; Capacity &amp; Risk</h2>' +
      '<p class="lead">Skill-weighted effective headcount computed automatically from approved skill levels (falls back to latest approved year). Multipliers: ' + esc(multTxt) + '.</p>' +
      plTabs('capacity') +
      '<div class="flt">' +
        '<label>Quarter <select id="plPer">' + d.periods.map(p => '<option' + (p === d.period ? ' selected' : '') + '>' + esc(p) + '</option>').join('') + '</select></label>' +
        (d.departments.length > 1 ? '<label>Department <select id="plDep"><option>All</option>' + d.departments.map(x => '<option' + (x === plState.dept ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label>' : '') +
        '<label>Section <select id="plSec"><option>All</option>' + d.sections.map(x => '<option' + (x === plState.section ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label>' +
        '<label class="pl-chk"><input type="checkbox" id="plFree"' + (plState.showFree ? ' checked' : '') + '> Free capacity only</label>' +
        '<span class="sp"></span>' +
        (d.canEditMult ? '<button class="btn" id="plEditMult">Edit multipliers</button>' : '') +
      '</div>' +
      '<div class="kpis">' +
        '<div class="kpi"><div><span>Engineers</span><b>' + sum.engineers + '</b><small>active in scope</small></div><div class="kic">&#128101;</div></div>' +
        '<div class="kpi"><div><span>Avg multiplier</span><b>' + (sum.avgMultiplier != null ? sum.avgMultiplier.toFixed(2) + 'x' : '-') + '</b><small>L3 = 1.00x baseline</small></div><div class="kic">&#9889;</div></div>' +
        '<div class="kpi ' + (sum.criticalSkills ? 'bad' : 'ok') + '"><div><span>Critical skills</span><b>' + sum.criticalSkills + '</b><small>0 engineers L3+ (' + sum.warnSkills + ' watch)</small></div><div class="kic">&#9888;</div></div>' +
        '<div class="kpi ok"><div><span>Ready leads</span><b>' + sum.readyLeads + '</b><small>with any skill L4/L5</small></div><div class="kic">&#9733;</div></div>' +
      '</div>' +
      '<div class="tblw"><table class="pl-tbl"><thead><tr><th class="l">Scope</th>' +
        d.skills.map(k => '<th title="' + esc(k.name) + '">' + esc(k.code) + '</th>').join('') +
      '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>' +
      '<p class="lead" style="margin-top:8px">Cell format: <b>Effective HC</b> (' + (plState.showFree ? 'free share for ' + esc(d.period) : 'total') + '), below: <b>L</b>=L4–5 leads / <b>R</b>=L3 ready / <b>J</b>=L1–2 junior. Click any cell to open the Talent Finder.</p>' +
      subHtml;

    $('#plPer').onchange = ev => { plState.period = ev.target.value; pageCapacity(); };
    if ($('#plDep')) $('#plDep').onchange = ev => { plState.dept = ev.target.value; plState.section = 'All'; pageCapacity(); };
    $('#plSec').onchange = ev => { plState.section = ev.target.value; pageCapacity(); };
    $('#plFree').onchange = ev => { plState.showFree = ev.target.checked; pageCapacity(); };
    if ($('#plEditMult')) $('#plEditMult').onclick = () => editMultipliersDialog(d.multipliers);

    document.querySelectorAll('[data-tf-skill]').forEach(td => {
      td.onclick = () => {
        const sc = td.dataset.tfScope, sk = td.dataset.tfSkill;
        const list = d.engineers.filter(e => {
          const eSc = e.department === 'Default' ? e.section : e.department + '/' + e.section;
          return sc === 'All' || eSc === sc;
        }).sort((a, b) => (b.skills[sk] || 0) - (a.skills[sk] || 0) || b.freePct - a.freePct);
        const rows = list.map(e => {
          const lv = e.skills[sk];
          const g = e.goals && e.goals[sk];
          const tag = lv >= 4 ? '<span class="pl-risk r-ok">Lead</span>' : lv === 3 ? '<span class="pl-risk r-blu">Ready</span>' : (lv <= 2 && g > lv ? '<span class="pl-risk r-amb">Growth &rarr; L' + g + '</span>' : '');
          return '<tr><td class="l">' + esc(e.name) + ' <small class="nv">(' + esc(e.code) + ')</small></td><td>' + esc(e.section) + '</td><td>' + (lv != null ? 'L' + lv : '-') + (e.skillYear && e.skillYear !== d.year ? ' <small class="nv">(' + e.skillYear + ')</small>' : '') + '</td><td>' + (g != null ? 'L' + g : '-') + '</td><td>' + e.freePct + '%</td><td>' + tag + '</td></tr>';
        }).join('');
        mDialog({
          title: 'Talent Finder — ' + sk + ' (' + sc + ')',
          text: 'Period ' + d.period + ' · sorted by approved skill level, then free capacity.',
          html: '<div class="tblw" style="max-height:50vh"><table><thead><tr><th class="l">Engineer</th><th>Sec</th><th>Level</th><th>Goal</th><th>Free</th><th>Role fit</th></tr></thead><tbody>' + (rows || '<tr><td colspan="6" class="nv">No engineers</td></tr>') + '</tbody></table></div>',
          ok: 'Close',
        });
      };
    });
  }

  function editMultipliersDialog(mults) {
    const fields = [];
    for (const m of mults) {
      fields.push({ id: 'm' + m.level, label: 'L' + m.level + ' speed multiplier (e.g. 1.00)', value: String(m.mult), required: true });
    }
    const html = '<div class="pl-mult-extra">' + mults.map(m =>
      '<div class="pl-mrow"><b>L' + m.level + '</b>' +
      '<label>Mentor need <input type="number" step="0.05" min="0" max="2" data-mn="' + m.level + '" value="' + m.mentor_need + '"></label>' +
      '<label>Mentor cap (juniors) <input type="number" step="1" min="0" max="20" data-mc="' + m.level + '" value="' + m.mentor_cap + '"></label></div>'
    ).join('') + '</div>';
    let capObj = null;
    mDialog({
      title: 'Edit skill productivity multipliers',
      text: 'Changes recalculate effective capacity and project estimates across the entire dashboard.',
      fields,
      html,
      ok: 'Save multipliers',
      onOpen: ov => { capObj = ov; },
      submit: v => {
        const out = mults.map(m => ({
          level: m.level,
          mult: Number(v['m' + m.level]),
          mentor_need: Number(capObj.querySelector('[data-mn="' + m.level + '"]').value),
          mentor_cap: Number(capObj.querySelector('[data-mc="' + m.level + '"]').value),
        }));
        return post('/api/planning/multipliers', { multipliers: out });
      },
    }).then(v => { if (v) { note('Multipliers updated', true); pageCapacity(); } });
  }

  // ---------- TAB 2: PROJECT ESTIMATOR ----------
  function blankDraft(d) {
    const firstSkill = d.skills && d.skills[0] ? d.skills[0].code : '';
    return {
      id: null,
      name: '',
      scenario: 'Baseline',
      department: d.myDept || 'All',
      section: d.mySection || 'All',
      period: plState.period || d.period,
      durationMonths: 6,
      unit: 'EM',
      status: 'Draft',
      notes: '',
      demands: firstSkill ? [{ skillCode: firstSkill, effortEm: 6, minLeadLevel: 4 }] : [],
      roster: [],
      canEdit: d.canManage,
    };
  }

  async function pageEstimator() {
    const d = await api('/api/planning/projects' + (plState.period ? '?period=' + encodeURIComponent(plState.period) : ''));
    plState.period = d.period;
    if (!plState.est) {
      if (plState.estId && d.projects.some(p => p.id === plState.estId)) {
        plState.est = structuredClone(d.projects.find(p => p.id === plState.estId));
      } else if (d.projects.length) {
        plState.est = structuredClone(d.projects[0]);
        plState.estId = d.projects[0].id;
      } else {
        plState.est = blankDraft(d);
      }
    }
    const draw = () => {
      const dr = plState.est;
      const isEW = dr.unit === 'EW';
      const uFactor = isEW ? EW_PER_EM : 1;
      const uLabel = isEW ? 'EW' : 'EM';
      const ev = evalLocal(dr, d.engineers, d.multipliers);
      const editable = dr.id ? (dr.canEdit !== false && d.canManage) : d.canManage;

      const projOpts = d.projects.map(p =>
        '<option value="' + p.id + '"' + (p.id === dr.id ? ' selected' : '') + '>' + esc(p.name) + ' [' + esc(p.scenario) + '] (' + esc(p.period) + ')</option>'
      ).join('');

      const cmpHtml = plState.compare && d.projects.length
        ? '<div class="card"><h3>Scenario comparison</h3><div class="tblw"><table class="pl-cmp"><thead><tr><th class="l">Project</th><th class="l">Scenario</th><th>Period</th><th>Effort</th><th>Target (m)</th><th>Est. Finish (m)</th><th>HC</th><th>Growth</th><th>Risk</th><th></th></tr></thead><tbody>' +
          d.projects.map(p => {
            const ef = p.eval;
            const tot = r2((ef.totalEm || 0) * uFactor);
            return '<tr' + (p.id === dr.id ? ' class="sec"' : '') + '><td class="l">' + esc(p.name) + '</td><td class="l">' + esc(p.scenario) + '</td><td>' + esc(p.period) + '</td><td>' + tot + ' ' + uLabel + '</td><td>' + p.durationMonths + '</td><td>' + (ef.estMonths != null ? r1(ef.estMonths) : 'Unstaffed') + '</td><td>' + ef.headcount + '</td><td>' + ef.growthHits + '</td><td>' + riskBadge(ef.overallRisk) + '</td><td><button class="btn" data-pload="' + p.id + '">Open</button></td></tr>';
          }).join('') + '</tbody></table></div></div>'
        : '';

      const demRows = dr.demands.map((dm, idx) =>
        '<tr><td><select data-dm-sk="' + idx + '"' + (editable ? '' : ' disabled') + '>' +
          d.skills.map(k => '<option value="' + esc(k.code) + '"' + (k.code === dm.skillCode ? ' selected' : '') + '>' + esc(k.code) + '</option>').join('') +
        '</select></td>' +
        '<td><input type="number" class="n" step="0.5" min="0.5" data-dm-eff="' + idx + '" value="' + r2(dm.effortEm * uFactor) + '"' + (editable ? '' : ' disabled') + '></td>' +
        '<td><select data-dm-lead="' + idx + '"' + (editable ? '' : ' disabled') + '>' +
          [5, 4, 3, 2, 1].map(lv => '<option value="' + lv + '"' + (lv === dm.minLeadLevel ? ' selected' : '') + '>L' + lv + '+</option>').join('') +
        '</select></td>' +
        (editable ? '<td><button class="btn" data-dm-del="' + idx + '">&times;</button></td>' : '') +
        '</tr>'
      ).join('');

      const activeSkills = dr.demands.map(x => x.skillCode);
      const rosByKey = new Map(dr.roster.map(r => [r.employeeId + '|' + r.skillCode, r.allocPct]));
      const candHtml = activeSkills.map(sk => {
        const list = d.engineers.filter(e => {
          if (dr.department && dr.department !== 'All' && e.department !== dr.department) return false;
          if (dr.section && dr.section !== 'All' && e.section !== dr.section) return false;
          return true;
        }).sort((a, b) => (b.skills[sk] || 0) - (a.skills[sk] || 0) || b.freePct - a.freePct).slice(0, 14);
        return '<div class="pl-skgrp"><b>' + esc(sk) + '</b><div class="pl-cands">' +
          list.map(e => {
            const cur = rosByKey.get(e.id + '|' + sk) || 0;
            const lv = e.skills[sk];
            const g = e.goals && e.goals[sk];
            const tag = lv >= 4 ? '<span class="pl-risk r-ok">L' + lv + ' Lead</span>'
              : lv === 3 ? '<span class="pl-risk r-blu">L3 Ready</span>'
              : (lv != null && lv <= 2 && g > lv ? '<span class="pl-risk r-amb">L' + lv + '&rarr;L' + g + ' Growth</span>'
              : '<span class="pl-risk r-gry">' + (lv != null ? 'L' + lv : '-') + '</span>');
            const busy = e.freePct < cur ? ' <small class="bad">busy (' + e.freePct + '% free)</small>' : ' <small class="nv">' + e.freePct + '% free</small>';
            return '<div class="pl-cand' + (cur ? ' on' : '') + '">' +
              '<span><b>' + esc(e.name) + '</b> ' + tag + busy + '</span>' +
              '<select data-ros-e="' + e.id + '" data-ros-s="' + esc(sk) + '"' + (editable ? '' : ' disabled') + '>' +
                [0, 25, 50, 75, 100].map(p => '<option value="' + p + '"' + (p === cur ? ' selected' : '') + '>' + (p ? p + '%' : '-') + '</option>').join('') +
              '</select></div>';
          }).join('') + '</div></div>';
      }).join('');

      const covHtml = ev.bySkill.map(s => {
        const pct = s.reqSpeed > 0 ? Math.min(140, Math.round(100 * s.effSpeed / s.reqSpeed)) : 0;
        const barCls = s.risk === 'red' ? 'b-red' : s.risk === 'amber' ? 'b-amb' : 'b-ok';
        return '<div class="pl-cov">' +
          '<div class="pl-cov-h"><b>' + esc(s.skillCode) + '</b><span>' + r2(s.effortEm * uFactor) + ' ' + uLabel + ' &middot; est. <b>' + (s.estMonths != null ? r1(s.estMonths) + 'm' : 'Unstaffed') + '</b> / ' + r1(ev.durationMonths) + 'm</span>' + riskBadge(s.risk) + '</div>' +
          '<div class="pl-bar"><i class="' + barCls + '" style="width:' + Math.min(100, pct) + '%"></i></div>' +
          '<small class="nv">Speed ' + r2(s.effSpeed) + ' / ' + r2(s.reqSpeed) + ' EM/mo' + (s.mentorOverhead ? ' (mentor overhead -' + r2(s.mentorOverhead) + ')' : '') + (s.growthCount ? ' &middot; ' + s.growthCount + ' growth pick(s)' : '') + (s.flags.length ? ' &middot; <b>' + esc(s.flags.join(', ')) + '</b>' : '') + '</small>' +
        '</div>';
      }).join('');

      $('#view').innerHTML =
        '<h2 class="pg">Resource planning &mdash; Project Estimator</h2>' +
        '<p class="lead">Estimate skill-adjusted duration, check mentoring overhead &amp; lead coverage, pair L2 growth picks with seniors, and compare scenarios.</p>' +
        plTabs('estimator') +
        '<div class="flt">' +
          '<label>Saved plan <select id="peSel"><option value="">(new draft)</option>' + projOpts + '</select></label>' +
          (d.canManage ? '<button class="btn" id="peNew">+ New</button>' : '') +
          (dr.id && d.canManage ? '<button class="btn" id="peClone">Clone scenario</button>' : '') +
          '<button class="btn' + (plState.compare ? ' pri' : '') + '" id="peCmp">Compare (' + d.projects.length + ')</button>' +
          '<span class="pl-unit"><button type="button" class="btn' + (!isEW ? ' pri' : '') + '" data-unit="EM">EM</button><button type="button" class="btn' + (isEW ? ' pri' : '') + '" data-unit="EW">EW</button></span>' +
          '<span class="sp"></span>' +
          '<button class="btn" id="peXlsx">Excel</button>' +
          '<button class="btn" id="pePrint">PDF / Print</button>' +
        '</div>' +
        cmpHtml +
        '<div class="pl-grid">' +
          '<div class="card pl-panel"><h3>1. Project &amp; demand (' + uLabel + ')</h3>' +
            '<div class="pl-form">' +
              '<label>Project name<input id="peName" type="text" maxlength="80" placeholder="e.g. RCAR-X5H FE Tape-out" value="' + esc(dr.name) + '"' + (editable ? '' : ' disabled') + '></label>' +
              '<label>Scenario<input id="peScen" type="text" maxlength="40" value="' + esc(dr.scenario) + '"' + (editable ? '' : ' disabled') + '></label>' +
              '<label>Quarter<select id="pePer"' + (editable ? '' : ' disabled') + '>' + d.periods.map(p => '<option' + (p === dr.period ? ' selected' : '') + '>' + esc(p) + '</option>').join('') + '</select></label>' +
              '<label>Target duration (months)<input id="peDur" type="number" step="0.5" min="0.25" max="60" value="' + dr.durationMonths + '"' + (editable ? '' : ' disabled') + '></label>' +
              '<label>Status<select id="peSt"' + (editable ? '' : ' disabled') + '>' + ['Draft', 'Active', 'Archived'].map(s => '<option' + (s === dr.status ? ' selected' : '') + '>' + s + '</option>').join('') + '</select></label>' +
            '</div>' +
            '<table class="pl-dtbl"><thead><tr><th>Skill</th><th>Effort (' + uLabel + ')</th><th>Min lead</th>' + (editable ? '<th></th>' : '') + '</tr></thead><tbody>' + demRows + '</tbody></table>' +
            (editable ? '<div class="tabs" style="margin-top:8px"><button class="btn" id="peAddSk">+ Add skill</button></div>' : '') +
            '<label class="mf" style="margin-top:10px"><span>Notes</span><textarea id="peNotes" rows="2" maxlength="1000"' + (editable ? '' : ' disabled') + '>' + esc(dr.notes || '') + '</textarea></label>' +
            '<small class="nv">1 EM (engineer-month) = ' + EW_PER_EM + ' EW (engineer-weeks) at L3 baseline (1.00x).</small>' +
          '</div>' +
          '<div class="card pl-panel"><h3>2. Team picker</h3>' +
            (editable ? '<div class="tabs" style="margin-bottom:8px"><button class="btn pri" id="peSuggest">Auto-suggest balanced team</button> <button class="btn" id="peClearRos">Clear team</button></div>' : '') +
            (candHtml || '<p class="nv">Add at least one skill on the left to pick candidates.</p>') +
          '</div>' +
          '<div class="card pl-panel"><h3>3. Feasibility &amp; risk</h3>' +
            '<div class="pl-sum">' +
              '<div><span>Total effort</span><b>' + r2(ev.totalEm * uFactor) + ' ' + uLabel + '</b></div>' +
              '<div><span>Est. finish</span><b>' + (ev.estMonths != null ? r1(ev.estMonths) + ' m' : 'Unstaffed') + '</b></div>' +
              '<div><span>Headcount</span><b>' + ev.headcount + '</b></div>' +
              '<div><span>Growth picks</span><b>' + ev.growthHits + '</b></div>' +
            '</div>' +
            '<div style="margin:8px 0 12px">Overall: ' + riskBadge(ev.overallRisk) + (ev.bottleneckSkill ? ' <small class="nv">Bottleneck: <b>' + esc(ev.bottleneckSkill) + '</b></small>' : '') + '</div>' +
            covHtml +
            (editable ? '<div class="tabs" style="margin-top:14px"><button class="btn pri" id="peSave">Save plan</button>' + (dr.id ? ' <button class="btn" id="peDel">Delete</button>' : '') + '</div>' : '') +
          '</div>' +
        '</div>';

      // Bindings
      $('#peSel').onchange = e => {
        const id = Number(e.target.value);
        if (!id) { plState.est = blankDraft(d); plState.estId = null; }
        else { const p = d.projects.find(x => x.id === id); if (p) { plState.est = structuredClone(p); plState.estId = p.id; } }
        draw();
      };
      if ($('#peNew')) $('#peNew').onclick = () => { plState.est = blankDraft(d); plState.estId = null; draw(); };
      $('#peCmp').onclick = () => { plState.compare = !plState.compare; draw(); };
      document.querySelectorAll('[data-pload]').forEach(b => {
        b.onclick = () => { const p = d.projects.find(x => x.id === Number(b.dataset.pload)); if (p) { plState.est = structuredClone(p); plState.estId = p.id; draw(); } };
      });
      document.querySelectorAll('[data-unit]').forEach(b => {
        b.onclick = () => { dr.unit = b.dataset.unit; draw(); };
      });
      if ($('#peName')) $('#peName').oninput = e => { dr.name = e.target.value; };
      if ($('#peScen')) $('#peScen').oninput = e => { dr.scenario = e.target.value; };
      if ($('#pePer')) $('#pePer').onchange = e => { dr.period = e.target.value; };
      if ($('#peDur')) $('#peDur').onchange = e => { dr.durationMonths = Number(e.target.value) || 1; draw(); };
      if ($('#peSt')) $('#peSt').onchange = e => { dr.status = e.target.value; };
      if ($('#peNotes')) $('#peNotes').oninput = e => { dr.notes = e.target.value; };
      document.querySelectorAll('[data-dm-sk]').forEach(s => {
        s.onchange = () => {
          const idx = Number(s.dataset.dmSk), old = dr.demands[idx].skillCode, nw = s.value;
          dr.demands[idx].skillCode = nw;
          dr.roster.forEach(r => { if (r.skillCode === old) r.skillCode = nw; });
          draw();
        };
      });
      document.querySelectorAll('[data-dm-eff]').forEach(inp => {
        inp.onchange = () => {
          const idx = Number(inp.dataset.dmEff);
          const v = Math.max(0.1, Number(inp.value) || 0.5);
          dr.demands[idx].effortEm = r2(dr.unit === 'EW' ? v / EW_PER_EM : v);
          draw();
        };
      });
      document.querySelectorAll('[data-dm-lead]').forEach(s => {
        s.onchange = () => { dr.demands[Number(s.dataset.dmLead)].minLeadLevel = Number(s.value); draw(); };
      });
      document.querySelectorAll('[data-dm-del]').forEach(b => {
        b.onclick = () => {
          const idx = Number(b.dataset.dmDel), code = dr.demands[idx].skillCode;
          dr.demands.splice(idx, 1);
          dr.roster = dr.roster.filter(r => r.skillCode !== code);
          draw();
        };
      });
      if ($('#peAddSk')) $('#peAddSk').onclick = () => {
        const used = new Set(dr.demands.map(x => x.skillCode));
        const next = d.skills.find(k => !used.has(k.code));
        if (!next) return note('All skills are already added', false);
        dr.demands.push({ skillCode: next.code, effortEm: 4, minLeadLevel: 3 });
        draw();
      };
      document.querySelectorAll('[data-ros-e]').forEach(s => {
        s.onchange = () => {
          const eid = Number(s.dataset.rosE), sk = s.dataset.rosS, pct = Number(s.value);
          dr.roster = dr.roster.filter(r => !(Number(r.employeeId) === eid && r.skillCode === sk));
          if (pct > 0) dr.roster.push({ employeeId: eid, skillCode: sk, allocPct: pct });
          draw();
        };
      });
      if ($('#peClearRos')) $('#peClearRos').onclick = () => { dr.roster = []; draw(); };
      if ($('#peSuggest')) $('#peSuggest').onclick = async () => {
        if (!dr.demands.length) return note('Add at least one skill first', false);
        try {
          const r = await post('/api/planning/projects/suggest', {
            demands: dr.demands, durationMonths: dr.durationMonths,
            department: dr.department, section: dr.section, period: dr.period, includeGrowth: true,
          });
          dr.roster = r.roster;
          draw();
          note('Suggested ' + r.roster.length + ' assignment(s) (leads first, growth picks paired)', true);
        } catch (e) { note(e.message, false); }
      };
      if ($('#peSave')) $('#peSave').onclick = async () => {
        try {
          const r = await post('/api/planning/projects/save', {
            id: dr.id, name: dr.name, scenario: dr.scenario, department: dr.department,
            section: dr.section, period: dr.period, durationMonths: dr.durationMonths,
            unit: dr.unit, status: dr.status, notes: dr.notes, demands: dr.demands, roster: dr.roster,
          });
          plState.est = structuredClone(r.project);
          plState.estId = r.project.id;
          note('Saved plan "' + r.project.name + '" (' + r.project.scenario + ')', true);
          await pageEstimator();
        } catch (e) { note(e.message, false); }
      };
      if ($('#peClone')) $('#peClone').onclick = async () => {
        const rv = await mDialog({ title: 'Clone scenario', text: 'Create an alternative staffing scenario for "' + dr.name + '".', ok: 'Clone', fields: [{ id: 'sc', label: 'New scenario name', value: dr.scenario + ' B', required: true }] });
        if (!rv) return;
        try {
          const r = await post('/api/planning/projects/clone', { id: dr.id, scenario: rv.sc });
          plState.est = structuredClone(r.project); plState.estId = r.project.id;
          note('Cloned scenario "' + rv.sc + '"', true);
          await pageEstimator();
        } catch (e) { note(e.message, false); }
      };
      if ($('#peDel')) $('#peDel').onclick = async () => {
        if (!(await mConfirm('Delete plan', 'Delete "' + dr.name + ' (' + dr.scenario + ')"?', 'Delete'))) return;
        try {
          await post('/api/planning/projects/delete', { id: dr.id });
          plState.est = null; plState.estId = null;
          note('Plan deleted', true);
          await pageEstimator();
        } catch (e) { note(e.message, false); }
      };
      $('#pePrint').onclick = () => window.print();
      $('#peXlsx').onclick = () => {
        const sumRows = [
          ['Project', 'Scenario', 'Period', 'Status', 'Target Months', 'Est. Months', 'Total Effort (' + uLabel + ')', 'Headcount', 'Growth Picks', 'Risk', 'Bottleneck', 'Notes'],
          [dr.name || 'Draft', dr.scenario, dr.period, dr.status, dr.durationMonths, ev.estMonths != null ? r1(ev.estMonths) : 'Unstaffed', r2(ev.totalEm * uFactor), ev.headcount, ev.growthHits, ev.overallRisk, ev.bottleneckSkill || '-', dr.notes || ''],
        ];
        const covRows = [['Skill', 'Effort (' + uLabel + ')', 'Min Lead', 'Req Speed (EM/mo)', 'Raw Speed', 'Mentor Overhead', 'Eff Speed', 'Est. Months', 'Has Lead', 'Risk', 'Flags']];
        ev.bySkill.forEach(s => covRows.push([s.skillCode, r2(s.effortEm * uFactor), 'L' + s.minLeadLevel, s.reqSpeed, s.rawSpeed, s.mentorOverhead, s.effSpeed, s.estMonths != null ? r1(s.estMonths) : 'Unstaffed', s.hasLead ? 'Yes' : 'No', s.risk, s.flags.join('; ')]));
        const rosRows = [['Skill', 'Code', 'Name', 'Level', 'Alloc %', 'Speed Contrib (EM/mo)', 'Growth Pick', 'Goal']];
        ev.bySkill.forEach(s => s.assigned.forEach(a => rosRows.push([s.skillCode, a.code, a.name, a.level != null ? 'L' + a.level : '-', a.allocPct, a.contrib, a.isGrowth ? 'Yes' : 'No', a.goal != null ? 'L' + a.goal : '-'])));
        const fname = 'plan_' + (dr.name || 'draft').replace(/[^a-zA-Z0-9_-]+/g, '_') + '_' + dr.period + '.xlsx';
        dlBlob(XL.blobSheets([{ name: 'Summary', rows: sumRows }, { name: 'Skill Coverage', rows: covRows }, { name: 'Assigned Team', rows: rosRows }]), fname);
      };
    };
    draw();
  }

  // ---------- TAB 3: ALLOCATIONS & SELF-UPDATE WORKFLOW ----------
  function editAllocModal(title, initialItems, opts) {
    let items = (initialItems && initialItems.length ? initialItems.map(x => ({ project: x.project, pct: x.pct })) : [{ project: '', pct: 50 }]);
    const renderRows = box => {
      box.innerHTML = items.map((it, i) =>
        '<div class="pl-arow">' +
          '<input type="text" placeholder="Project name (e.g. RCAR-X5H)" data-ai-p="' + i + '" value="' + esc(it.project) + '">' +
          '<div class="pl-presets">' + [0, 25, 50, 75, 100].map(p =>
            '<button type="button" class="btn' + (it.pct === p ? ' pri' : '') + '" data-ai-pre="' + i + ':' + p + '">' + p + '%</button>'
          ).join('') + '</div>' +
          '<button type="button" class="btn" data-ai-del="' + i + '">&times;</button>' +
        '</div>'
      ).join('') + '<div class="pl-atfoot"><button type="button" class="btn" id="aiAdd">+ Add project</button> <span>Total: <b id="aiTot">' + items.reduce((s, x) => s + (Number(x.pct) || 0), 0) + '%</b></span></div>';
      box.querySelectorAll('[data-ai-p]').forEach(inp => { inp.oninput = () => { items[Number(inp.dataset.aiP)].project = inp.value; }; });
      box.querySelectorAll('[data-ai-pre]').forEach(b => {
        b.onclick = () => {
          const [i, p] = b.dataset.aiPre.split(':').map(Number);
          items[i].pct = p; renderRows(box);
        };
      });
      box.querySelectorAll('[data-ai-del]').forEach(b => {
        b.onclick = () => { items.splice(Number(b.dataset.aiDel), 1); renderRows(box); };
      });
      box.querySelector('#aiAdd').onclick = () => { if (items.length < 10) { items.push({ project: '', pct: 25 }); renderRows(box); } };
    };
    let boxEl = null;
    return mDialog({
      title,
      text: opts.text || 'Pick quick % presets per project. Total up to 150% allowed (over 100% flags overbooked).',
      html: '<div id="aiBox"></div>',
      fields: opts.withComment ? [{ id: 'comment', label: opts.commentLabel || 'Comment', type: 'textarea' }] : [],
      ok: opts.ok || 'Save',
      onOpen: ov => { boxEl = ov.querySelector('#aiBox'); renderRows(boxEl); },
      submit: v => opts.onSubmit(items.filter(x => x.project.trim() && x.pct > 0), v.comment || ''),
    });
  }

  async function pageAllocations() {
    const qs = new URLSearchParams();
    if (plState.period) qs.set('period', plState.period);
    if (plState.dept !== 'All') qs.set('department', plState.dept);
    if (plState.section !== 'All') qs.set('section', plState.section);
    const d = await api('/api/planning/allocations?' + qs.toString());
    plState.period = d.period;

    // Non-manager Engineer view
    if (d.selfOnly) {
      const own = d.engineers[0];
      const req = own ? own.request : null;
      const canSub = req && (req.status === 'Requested' || req.status === 'Rejected');
      const curHtml = own && own.allocations.length
        ? own.allocations.map(a => '<span class="pl-chip">' + esc(a.project) + ' <b>' + a.pct + '%</b></span>').join(' ')
        : '<span class="nv">No allocation recorded yet for ' + esc(d.period) + '.</span>';
      let reqHtml = '';
      if (canSub) {
        const bCls = req.status === 'Rejected' ? 'sent' : 'gfb';
        reqHtml = '<div class="' + bCls + '">' +
          (req.status === 'Rejected' ? '<b>Returned by manager:</b> ' + esc(req.decisionComment) : '<b>Manager requested your ' + esc(d.period) + ' allocation update</b>' + (req.note ? ' — ' + esc(req.note) : '')) +
          '</div><button class="btn pri" id="alSelfBtn">' + (req.status === 'Rejected' ? 'Revise &amp; resubmit' : 'Submit allocation update') + '</button>';
      } else if (req && req.status === 'Submitted') {
        reqHtml = '<div class="gfb">Submitted for manager approval on ' + esc(req.submittedAt || '') + '.</div>';
      } else if (req && req.status === 'Approved') {
        reqHtml = '<p class="lead">Latest update approved on ' + esc(req.decidedAt || '') + (req.decisionComment ? ' (' + esc(req.decisionComment) + ')' : '') + '.</p>';
      } else {
        reqHtml = '<p class="lead">Your manager updates allocations directly and will send a request here if they need your input.</p>';
      }
      $('#view').innerHTML =
        '<h2 class="pg">My Allocation &mdash; ' + esc(d.period) + '</h2>' +
        plTabs('allocations') +
        '<div class="flt"><label>Quarter <select id="alPer">' + d.periods.map(p => '<option' + (p === d.period ? ' selected' : '') + '>' + esc(p) + '</option>').join('') + '</select></label></div>' +
        '<div class="card"><h3>Current projects (' + (own ? own.allocPct : 0) + '%)</h3><p>' + curHtml + '</p>' + reqHtml + '</div>';
      $('#alPer').onchange = e => { plState.period = e.target.value; pageAllocations(); };
      if ($('#alSelfBtn')) $('#alSelfBtn').onclick = () => {
        const seed = (req && req.submittedItems && req.submittedItems.length) ? req.submittedItems : (own ? own.allocations : []);
        editAllocModal('Submit ' + d.period + ' allocation', seed, {
          text: 'Select your current projects and approximate % share for ' + d.period + '. Your manager will review and approve.',
          withComment: true, commentLabel: 'Note to manager (optional)', ok: 'Submit for approval',
          onSubmit: (items, comment) => post('/api/planning/allocations/submit-self', { period: d.period, items, note: comment }),
        }).then(v => { if (v) { note('Allocation update submitted to your manager', true); pageAllocations(); } });
      };
      return;
    }

    // Manager / DeptHead / Admin view
    const pendHtml = d.pendingApprovals.length
      ? '<div class="card"><h3>Pending self-update approvals (' + d.pendingApprovals.length + ')</h3>' +
        d.pendingApprovals.map(p =>
          '<div class="pl-pend"><div><b>' + esc(p.name) + '</b> <small class="nv">(' + esc(p.section) + ' &middot; ' + esc(p.submittedAt || '') + ')</small><div>' +
            (p.submittedItems.map(a => '<span class="pl-chip">' + esc(a.project) + ' <b>' + a.pct + '%</b></span>').join(' ') || '<span class="nv">0%</span>') +
            (p.note ? ' <small class="nv">&ldquo;' + esc(p.note) + '&rdquo;</small>' : '') +
          '</div></div><div class="pl-pact">' +
            '<button class="btn pri" data-papp="' + esc(p.code) + '">Approve</button>' +
            '<button class="btn" data-pedit="' + esc(p.code) + '">Edit &amp; Approve</button>' +
            '<button class="btn" data-prej="' + esc(p.code) + '">Return</button>' +
          '</div></div>'
        ).join('') + '</div>'
      : '';

    const rowsHtml = d.engineers.map(e => {
      const chips = e.allocations.map(a => '<span class="pl-chip">' + esc(a.project) + ' <b>' + a.pct + '%</b></span>').join(' ') || '<span class="nv">Free (0%)</span>';
      const bCls = e.allocPct > 100 ? 'b-red' : e.allocPct >= 75 ? 'b-ok' : 'b-blu';
      const reqSt = e.request ? '<span class="pl-risk ' + (e.request.status === 'Submitted' ? 'r-blu' : e.request.status === 'Rejected' ? 'r-red' : e.request.status === 'Requested' ? 'r-amb' : 'r-ok') + '">' + esc(e.request.status) + '</span>' : '';
      return '<tr><td class="l"><b>' + esc(e.name) + '</b> <small class="nv">(' + esc(e.code) + ')</small></td>' +
        '<td>' + esc(e.department === 'Default' ? e.section : e.department + '/' + e.section) + '</td>' +
        '<td class="l">' + chips + '</td>' +
        '<td><div class="pl-bar"><i class="' + bCls + '" style="width:' + Math.min(100, e.allocPct) + '%"></i></div><small><b>' + e.allocPct + '%</b>' + (e.allocPct > 100 ? ' <span class="bad">over</span>' : ' (' + e.freePct + '% free)') + '</small></td>' +
        '<td>' + reqSt + '</td>' +
        '<td>' + (e.canEdit ? '<button class="btn" data-aled="' + esc(e.code) + '">Edit</button> <button class="btn" data-alrq="' + esc(e.code) + '">Request update</button>' : '') + '</td></tr>';
    }).join('');

    const sdHtml = d.supplyDemand.length
      ? '<div class="card"><h3>Supply vs. Demand &mdash; ' + esc(d.period) + ' <span>(EM per quarter, Active + Draft plans)</span></h3>' +
        d.supplyDemand.map(s => {
          const mx = Math.max(1, s.supplyEm, s.demandEm);
          const dCls = s.demandEm > s.supplyEm ? 'b-red' : s.utilPct >= 80 ? 'b-amb' : 'b-ok';
          return '<div class="pl-sdrow"><b class="pl-sdsk">' + esc(s.skill) + '</b>' +
            '<div class="pl-sdbars">' +
              '<div class="pl-bar"><i class="b-blu" style="width:' + Math.round(100 * s.supplyEm / mx) + '%"></i></div>' +
              '<div class="pl-bar"><i class="' + dCls + '" style="width:' + Math.round(100 * s.demandEm / mx) + '%"></i></div>' +
            '</div>' +
            '<span class="pl-sdnum">Supply ' + r1(s.supplyEm) + ' / Demand ' + r1(s.demandEm) + ' (' + s.utilPct + '%)</span></div>';
        }).join('') +
        '<div class="legend"><span><i style="background:#38bdf8"></i>Effective Supply (EM)</span><span><i style="background:#059669"></i>Demand (&lt;80%)</span><span><i style="background:#f59e0b"></i>Demand (80–100%)</span><span><i style="background:#e11d48"></i>Over capacity (&gt;100%)</span></div></div>'
      : '';

    $('#view').innerHTML =
      '<h2 class="pg">Resource planning &mdash; Allocations</h2>' +
      '<p class="lead">Lightweight quarterly % allocation (no timesheets). Update directly, copy from last quarter, import CSV, or click <b>Request update</b> to ask engineers to self-report for your approval.</p>' +
      plTabs('allocations') +
      '<div class="flt">' +
        '<label>Quarter <select id="alPer">' + d.periods.map(p => '<option' + (p === d.period ? ' selected' : '') + '>' + esc(p) + '</option>').join('') + '</select></label>' +
        (d.departments.length > 1 ? '<label>Department <select id="alDep"><option>All</option>' + d.departments.map(x => '<option' + (x === plState.dept ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label>' : '') +
        '<label>Section <select id="alSec"><option>All</option>' + d.sections.map(x => '<option' + (x === plState.section ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label>' +
        '<span class="sp"></span>' +
        '<button class="btn" id="alCopy">Copy from ' + esc(d.prevPeriod) + '</button>' +
        '<button class="btn" id="alImp">Import CSV</button><input type="file" id="alImpFile" accept=".csv,text/csv" hidden>' +
        '<button class="btn pri" id="alReqAll">Request team update</button>' +
      '</div>' +
      pendHtml +
      '<div class="tblw"><table><thead><tr><th class="l">Engineer</th><th>Scope</th><th class="l">Projects (%)</th><th>Total</th><th>Update status</th><th></th></tr></thead><tbody>' +
      (rowsHtml || '<tr><td colspan="6" class="nv">No engineers in scope</td></tr>') +
      '</tbody></table></div>' +
      '<div style="margin-top:16px">' + sdHtml + '</div>';

    $('#alPer').onchange = e => { plState.period = e.target.value; pageAllocations(); };
    if ($('#alDep')) $('#alDep').onchange = e => { plState.dept = e.target.value; plState.section = 'All'; pageAllocations(); };
    $('#alSec').onchange = e => { plState.section = e.target.value; pageAllocations(); };
    $('#alCopy').onclick = async () => {
      if (!(await mConfirm('Copy allocations', 'Copy ' + d.prevPeriod + ' allocations into ' + d.period + ' for engineers with no ' + d.period + ' entries yet?', 'Copy'))) return;
      try { const r = await post('/api/planning/allocations/copy-prev', { fromPeriod: d.prevPeriod, period: d.period, overwrite: false }); note('Copied ' + r.copied + ' engineer(s)', true); pageAllocations(); } catch (e) { note(e.message, false); }
    };
    $('#alImp').onclick = () => $('#alImpFile').click();
    $('#alImpFile').onchange = async ev => {
      const f = ev.target.files[0]; ev.target.value = ''; if (!f) return;
      try {
        const csv = await f.text();
        const pv = await post('/api/planning/allocations/import', { csv, period: d.period, apply: false });
        if (pv.errors.length) return mConfirm('CSV import errors', pv.errors.join('\n'), 'OK');
        if (!(await mConfirm('Import allocations', 'Update ' + pv.groups + ' engineer-period group(s) from ' + pv.rows + ' rows?', 'Import'))) return;
        const r = await post('/api/planning/allocations/import', { csv, period: d.period, apply: true });
        note('Imported ' + r.groups + ' group(s)', true); pageAllocations();
      } catch (e) { note(e.message, false); }
    };
    $('#alReqAll').onclick = async () => {
      const rv = await mDialog({ title: 'Request allocation update', text: 'Send a bell To-do request to all engineers in your scope for ' + d.period + '.', ok: 'Send requests', fields: [{ id: 'n', label: 'Message (optional)', type: 'textarea' }] });
      if (!rv) return;
      try { const r = await post('/api/planning/allocations/request-update', { period: d.period, all: true, note: rv.n }); note('Requested update from ' + r.requested + ' engineer(s)', true); pageAllocations(); } catch (e) { note(e.message, false); }
    };
    document.querySelectorAll('[data-alrq]').forEach(b => {
      b.onclick = async () => {
        const code = b.dataset.alrq;
        const rv = await mDialog({ title: 'Request update — ' + code, text: 'Ask this engineer to report their ' + d.period + ' allocation.', ok: 'Send request', fields: [{ id: 'n', label: 'Message (optional)', type: 'textarea' }] });
        if (!rv) return;
        try { await post('/api/planning/allocations/request-update', { period: d.period, codes: [code], note: rv.n }); note('Request sent to ' + code, true); pageAllocations(); } catch (e) { note(e.message, false); }
      };
    });
    document.querySelectorAll('[data-aled]').forEach(b => {
      b.onclick = () => {
        const eng = d.engineers.find(x => x.code === b.dataset.aled);
        if (!eng) return;
        editAllocModal('Edit allocation — ' + eng.name + ' (' + d.period + ')', eng.allocations, {
          ok: 'Save allocation',
          onSubmit: items => post('/api/planning/allocations/save', { code: eng.code, period: d.period, items }),
        }).then(v => { if (v) { note('Updated allocation for ' + eng.name, true); pageAllocations(); } });
      };
    });
    document.querySelectorAll('[data-papp]').forEach(b => {
      b.onclick = async () => {
        const code = b.dataset.papp;
        try { await post('/api/planning/allocations/decide', { code, period: d.period, decision: 'Approved' }); note('Approved allocation for ' + code, true); pageAllocations(); } catch (e) { note(e.message, false); }
      };
    });
    document.querySelectorAll('[data-pedit]').forEach(b => {
      b.onclick = () => {
        const p = d.pendingApprovals.find(x => x.code === b.dataset.pedit);
        if (!p) return;
        editAllocModal('Edit & Approve — ' + p.name + ' (' + d.period + ')', p.submittedItems, {
          withComment: true, commentLabel: 'Comment (optional)', ok: 'Approve',
          onSubmit: (items, comment) => post('/api/planning/allocations/decide', { code: p.code, period: d.period, decision: 'Approved', items, comment }),
        }).then(v => { if (v) { note('Approved allocation for ' + p.name, true); pageAllocations(); } });
      };
    });
    document.querySelectorAll('[data-prej]').forEach(b => {
      b.onclick = async () => {
        const code = b.dataset.prej;
        const rv = await mDialog({ title: 'Return allocation update — ' + code, text: 'The engineer will see your comment in their bell and can revise & resubmit.', ok: 'Return', fields: [{ id: 'c', label: 'Comment', type: 'textarea', required: true }] });
        if (!rv) return;
        try { await post('/api/planning/allocations/decide', { code, period: d.period, decision: 'Rejected', comment: rv.c }); note('Returned allocation update to ' + code, true); pageAllocations(); } catch (e) { note(e.message, false); }
      };
    });
  }

  async function pagePlanning(tab) {
    const t = canSeeCap() ? (tab || 'capacity') : 'allocations';
    if (t === 'estimator') return pageEstimator();
    if (t === 'allocations') return pageAllocations();
    return pageCapacity();
  }

  window.SDX = Object.assign(window.SDX || {}, { planning: pagePlanning });
})();
