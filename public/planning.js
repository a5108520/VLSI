'use strict';
// Resource Planning & Estimation UI: Capacity & Risk, Project Estimator (EM/EW, General Lead, scenarios, Excel export),
// and lightweight quarterly Allocations + Manager-requested self-update approval workflow.
(function () {
  const EW_PER_EM = 4;
  const r2 = v => (v == null || !Number.isFinite(v) ? 0 : Math.round(v * 100) / 100);
  const r1 = v => (v == null || !Number.isFinite(v) ? '-' : (Math.round(v * 10) / 10).toFixed(1));
  const plEngAv = nm => (typeof engAv === 'function' ? engAv(nm) : '');
  const plSecAv = (lbl, kind) => (typeof secAv === 'function' ? secAv(lbl, kind) : '');
  const plState = {
    period: '',
    dept: 'All',
    section: 'All',
    showFree: false,
    includeUnapproved: false,
    capUnit: 'EM',
    capCompact: false,
    capExp: new Set(),
    est: null,
    estId: null,
    planPresets: null,
    planPresetPicked: null,
    compare: false,
    candQ: '',
    candOnlyAssigned: false,
    expPlans: new Set(),
    savedView: 'table',
    savedFilter: 'active_draft',
    ownerFilter: 'all',
    otherPlansMode: 'active_draft',
    planMode: 'active_draft',
    rmStatus: 'active_draft',
    rmQuarters: 6,
    rmStart: '',
    rmExp: new Set(),
    rmCollapsedGrp: new Set(),
  };

  const rolesOfMe = () => (M && M.me ? (M.me.roles || [M.me.role]) : []);
  const canSeeCap = () => rolesOfMe().some(r => ['Admin', 'DeptHead', 'Approver', 'Reviewer'].includes(r));

  function shiftQ(p, delta) {
    const m = /^(\d{4})-Q([1-4])$/.exec(p || '');
    const d = new Date();
    const y = m ? Number(m[1]) : d.getFullYear();
    const q = m ? Number(m[2]) : (Math.floor(d.getMonth() / 3) + 1);
    const idx = y * 4 + (q - 1) + delta;
    return Math.floor(idx / 4) + '-Q' + ((idx % 4 + 4) % 4 + 1);
  }

  function quarterControl(selId, period, periods) {
    const list = periods.includes(period) ? periods : periods.concat(period).sort();
    return '<span class="pl-qctl">' +
      '<button type="button" class="btn pl-qbtn" data-qstep="-1" data-qcur="' + esc(period) + '" title="Previous quarter">&#9664;</button>' +
      '<select id="' + selId + '">' + list.map(p => '<option' + (p === period ? ' selected' : '') + '>' + esc(p) + '</option>').join('') + '</select>' +
      '<button type="button" class="btn pl-qbtn" data-qstep="1" data-qcur="' + esc(period) + '" title="Next quarter">&#9654;</button>' +
      '<button type="button" class="btn pl-qbtn" data-qadd="1" data-qcur="' + esc(period) + '" title="Jump to any quarter (past or future)">+ Quarter</button>' +
    '</span>';
  }

  function bindQuarterControl(curPeriod, onChange) {
    document.querySelectorAll('[data-qstep]').forEach(b => {
      b.onclick = () => onChange(shiftQ(curPeriod, Number(b.dataset.qstep)));
    });
    document.querySelectorAll('[data-qadd]').forEach(b => {
      b.onclick = async () => {
        const yNow = Number((curPeriod || '').slice(0, 4)) || new Date().getFullYear();
        const qNow = (curPeriod || '').slice(5) || 'Q1';
        const yrs = [];
        for (let y = yNow - 2; y <= yNow + 6; y++) yrs.push({ v: String(y), l: String(y) });
        const rv = await mDialog({
          title: 'Select / add quarter',
          text: 'Jump to any quarter. It is automatically added to the dropdown once you save a plan or allocation in it.',
          ok: 'Go to quarter',
          fields: [
            { id: 'y', label: 'Year', type: 'select', value: String(yNow), options: yrs },
            { id: 'q', label: 'Quarter', type: 'select', value: qNow, options: ['Q1', 'Q2', 'Q3', 'Q4'].map(x => ({ v: x, l: x })) },
          ],
        });
        if (rv) onChange(rv.y + '-' + rv.q);
      };
    });
  }

  function plTabs(cur) {
    const tabs = canSeeCap()
      ? [['capacity', 'Capacity & Risk'], ['estimator', 'Project Estimator'], ['allocations', 'Allocations']]
      : [['allocations', 'My Allocation']];
    return '<div class="tabs">' + tabs.map(t =>
      '<a class="tab' + (t[0] === cur ? ' on' : '') + '" href="#planning/' + t[0] + '">' + esc(t[1]) + '</a>'
    ).join('') + '</div>';
  }

  const riskLabel = r => (r === 'red' ? 'Critical' : r === 'amber' ? 'Watch' : 'Healthy');
  const riskBadge = (risk, label) => {
    const cls = risk === 'red' ? 'r-red' : risk === 'amber' ? 'r-amb' : 'r-ok';
    return '<span class="pl-risk ' + cls + '">' + esc(label || riskLabel(risk)) + '</span>';
  };
  const projLabel = p => {
    if (!p) return '(Unsaved draft)';
    const n = String(p.name || '').trim();
    const s = String(p.subproject || '').trim();
    return s ? ((n || '(Untitled)') + ' / ' + s) : (n || '(Unsaved draft)');
  };
  function detectSplitCandidate(name, subproject) {
    if (String(subproject || '').trim()) return null;
    const raw = String(name || '').trim();
    if (!raw || raw === '(Unsaved draft)') return null;
    const m1 = /^(.+?)\s*[/:]\s*(.+)$/.exec(raw);
    if (m1 && m1[1].trim() && m1[2].trim()) return { parent: m1[1].trim(), sub: m1[2].trim() };
    const m2 = /^([A-Za-z0-9_]*[-0-9][A-Za-z0-9_-]*)\s+(.+)$/.exec(raw);
    if (m2 && m2[1].trim() && m2[2].trim()) return { parent: m2[1].trim(), sub: m2[2].trim() };
    return null;
  }
  function resolveHierarchy(projects) {
    const list = Array.isArray(projects) ? projects : [];
    const explicitParents = new Map();
    const bareParents = [];
    const candCounts = new Map();
    for (const p of list) {
      const n = String((p && p.name) || '').trim();
      const s = String((p && p.subproject) || '').trim();
      if (!n || n === '(Unsaved draft)') continue;
      if (s) {
        if (!explicitParents.has(n.toLowerCase())) explicitParents.set(n.toLowerCase(), n);
      } else {
        if (!explicitParents.has(n.toLowerCase())) bareParents.push(n);
        const c = detectSplitCandidate(n, '');
        if (c) {
          const k = c.parent.toLowerCase();
          candCounts.set(k, (candCounts.get(k) || 0) + 1);
        }
      }
    }
    const bareSorted = [...new Set(bareParents)].sort((a, b) => b.length - a.length);
    const out = new Map();
    for (const p of list) {
      const n = String((p && p.name) || '').trim();
      const s = String((p && p.subproject) || '').trim();
      if (s) {
        out.set(p.id, { parentName: n || '(Unsaved draft)', subLabel: s, inferred: false });
        continue;
      }
      if (!n || n === '(Unsaved draft)') {
        out.set(p.id, { parentName: n || '(Unsaved draft)', subLabel: '', inferred: false });
        continue;
      }
      const m1 = /^(.+?)\s*[/:]\s*(.+)$/.exec(n);
      if (m1 && m1[1].trim() && m1[2].trim()) {
        out.set(p.id, { parentName: m1[1].trim(), subLabel: m1[2].trim(), inferred: true });
        continue;
      }
      const nLow = n.toLowerCase();
      let matched = null;
      for (const bp of bareSorted) {
        const bpLow = bp.toLowerCase();
        if (bpLow === nLow) continue;
        if (nLow.startsWith(bpLow)) {
          const rest = n.slice(bp.length);
          const rm = /^[\s\-/:_]+(.+)$/.exec(rest);
          if (rm && rm[1].trim()) {
            matched = { parentName: explicitParents.get(bpLow) || bp, subLabel: rm[1].trim(), inferred: true };
            break;
          }
        }
      }
      if (matched) { out.set(p.id, matched); continue; }
      const c = detectSplitCandidate(n, '');
      if (c) {
        const ck = c.parent.toLowerCase();
        if (explicitParents.has(ck) || (candCounts.get(ck) || 0) >= 2) {
          out.set(p.id, { parentName: explicitParents.get(ck) || c.parent, subLabel: c.sub, inferred: true });
          continue;
        }
      }
      out.set(p.id, { parentName: n, subLabel: '', inferred: false });
    }
    return out;
  }
  const unappSegHtml = () =>
    '<span class="pl-seg soft" title="Skill level data source: Approved only (default) or include non-approved Self/Reviewed ratings">' +
      '<button type="button" data-unapp="0" class="' + (!plState.includeUnapproved ? 'on' : '') + '">Approved</button>' +
      '<button type="button" data-unapp="1" class="' + (plState.includeUnapproved ? 'on warn' : '') + '">+ Unapproved</button>' +
    '</span>';
  const bindUnappSeg = reloadFn => {
    document.querySelectorAll('[data-unapp]').forEach(b => {
      b.onclick = () => {
        const next = b.dataset.unapp === '1';
        if (next === plState.includeUnapproved) return;
        plState.includeUnapproved = next;
        reloadFn();
      };
    });
  };
  const srcBadge = src => {
    if (src === 'reviewed') return '<span class="pl-risk r-amb" title="Uses non-approved Reviewed rating">Reviewed</span>';
    if (src === 'self') return '<span class="pl-risk r-amb" title="Uses non-approved Self-evaluated rating">Self</span>';
    if (src === 'final') return '<span class="pl-risk r-amb" title="Uses non-approved draft Final rating">Draft</span>';
    return '';
  };
  const provisionalBannerHtml = d => {
    if (!plState.includeUnapproved) return '';
    const cnt = d.provisionalCount || 0;
    return '<div class="pl-provbar">&#9888; <b>Provisional mode:</b> Including non-approved ' + esc(d.year) + ' ratings (Draft Final &rarr; Reviewed &rarr; Self) where not yet Approved &mdash; ' +
      (cnt ? ('<b>' + cnt + '</b> engineer(s) using non-approved data.') : 'all engineers in scope already use approved ratings.') + '</div>';
  };
  const dataSrcLabel = () => (plState.includeUnapproved ? 'Approved + Unapproved (provisional)' : 'Approved only');

  const planModeSegHtml = () =>
    '<span class="pl-seg soft" title="Include saved Project Estimator plans alongside human-filled Actual allocations">' +
      '<button type="button" data-pmode="active_draft" class="' + (plState.planMode === 'active_draft' ? 'on' : '') + '">Actual + Plan</button>' +
      '<button type="button" data-pmode="active" class="' + (plState.planMode === 'active' ? 'on' : '') + '">Actual + Active</button>' +
      '<button type="button" data-pmode="none" class="' + (plState.planMode === 'none' ? 'on' : '') + '">Actual only</button>' +
    '</span>';
  const bindPlanModeSeg = reloadFn => {
    document.querySelectorAll('[data-pmode]').forEach(b => {
      b.onclick = () => {
        const next = b.dataset.pmode;
        if (next === plState.planMode) return;
        plState.planMode = next;
        reloadFn();
      };
    });
  };
  const actualChipHtml = a => {
    const meta = [a.updatedBy ? ('Updated by ' + a.updatedBy) : '', a.updatedAt || ''].filter(Boolean).join(' · ');
    const tip = 'Actual (human-filled)|' + a.project + ': ' + a.pct + '%' + (meta ? '|' + meta : '');
    return '<span class="pl-chip is-actual" data-tip="' + esc(tip) + '"><span class="pl-src src-act">Actual</span>' + esc(a.project) + ' <b>' + a.pct + '%</b></span>';
  };
  const Q_MONTHS = { 1: ['Jan', 'Feb', 'Mar'], 2: ['Apr', 'May', 'Jun'], 3: ['Jul', 'Aug', 'Sep'], 4: ['Oct', 'Nov', 'Dec'] };
  const quarterMonths = period => {
    const m = /^\d{4}-Q([1-4])$/.exec(period || '');
    return Q_MONTHS[m ? Number(m[1]) : 1] || Q_MONTHS[1];
  };
  const normStartM = v => { const n = Number(v); return n === 2 || n === 3 ? n : 1; };
  const START_PART_OFF = { B: 0, M: 1 / 3, E: 2 / 3 };
  const START_PART_DESC = { B: 'Beginning (days 1\u201310)', M: 'Middle (days 11\u201320)', E: 'End (days 21\u201331)' };
  const TIME_EPS = 1e-6;
  const normStartP = v => { const s = String(v || '').trim().toUpperCase(); return s === 'M' || s === 'E' ? s : 'B'; };
  const planStartM = (period, startMonth, startPart) => periodToM(period) + (normStartM(startMonth) - 1) + (START_PART_OFF[normStartP(startPart)] || 0);
  const startLabel = (period, startMonth, startPart) => (period || '') + ' \u00b7 ' + quarterMonths(period)[normStartM(startMonth) - 1] + '/' + normStartP(startPart);
  const isPriv = p => !!(p && p.visibility === 'private');
  const myEmailLow = () => String((M && M.me && M.me.email) || '').toLowerCase();
  const ownerEmail = p => String((p && p.createdBy) || (M && M.me && M.me.email) || '').trim();
  const ownerName = p => String((p && (p.createdByName || p.createdBy)) || (M && M.me && (M.me.name || M.me.email)) || '').trim();
  const isMine = p => { const em = ownerEmail(p); return !!em && em.toLowerCase() === myEmailLow(); };
  const ownerPillHtml = p => {
    const nm = ownerName(p);
    if (!nm) return '<span class="nv">-</span>';
    const em = ownerEmail(p);
    const tip = 'Plan owner (estimator)|' + nm + (em && em !== nm ? ' (' + em + ')' : '') + (isMine(p) ? '|Created by you' : '');
    return '<span class="pl-ownpill' + (isMine(p) ? ' me' : '') + '" data-tip="' + esc(tip) + '">' + esc(nm) + '</span>';
  };
  const matchesOwnerFlt = p => {
    const f = plState.ownerFilter || 'all';
    if (f === 'all') return true;
    if (f === 'mine') return isMine(p);
    return ownerEmail(p).toLowerCase() === f;
  };
  const visBadgeHtml = (p, canToggle) => {
    const priv = isPriv(p);
    const tip = priv
      ? 'Private (sandbox)|Visible only to you & Admin. Does NOT occupy resources, appear in Allocations, or cause overbooking.' + (canToggle ? '|Click to switch to Public' : '')
      : 'Public (occupies resources)|Shared with your team. Reserves assigned engineers in Capacity & Risk, Allocations, Roadmap load, and overbooking.' + (canToggle ? '|Click to switch to Private' : '');
    const cls = 'pl-visbtn ' + (priv ? 'prv' : 'pub');
    const lbl = priv ? 'Private' : 'Public';
    if (canToggle && !p.isDraft && p.id != null) {
      return '<button type="button" class="' + cls + '" data-pvis="' + p.id + '" data-tip="' + esc(tip) + '">' + lbl + '</button>';
    }
    return '<span class="' + cls + '" data-tip="' + esc(tip) + '">' + lbl + '</span>';
  };

  const planChipHtml = (p, clickable) => {
    const isDraft = p.status === 'Draft';
    const srcLbl = isDraft ? 'Plan · Draft' : 'Plan · Active';
    const srcCls = isDraft ? 'src-draft' : 'src-plan';
    const winTxt = p.startPeriod ? startLabel(p.startPeriod, p.startMonth, p.startPart) : '';
    const tip = 'Saved Plan (auto-synced)|' + p.project + ': ' + p.pct + '%' +
      '|Scenario: ' + (p.scenario || 'Baseline') + ' · Status: ' + (p.status || 'Active') +
      '|Window: ' + winTxt + ' (' + (p.durationMonths || 3) + ' mo)' +
      ((p.createdByName || p.createdBy) ? '|Owner: ' + (p.createdByName || p.createdBy) + (p.createdByName && p.createdBy && p.createdByName !== p.createdBy ? ' (' + p.createdBy + ')' : '') : '') +
      (clickable && p.projectId != null ? '|Click to open in Project Estimator' : '');
    const attr = clickable && p.projectId != null ? ' data-open-plan="' + p.projectId + '"' : '';
    return '<span class="pl-chip is-plan' + (isDraft ? ' is-draft' : '') + (clickable && p.projectId != null ? ' clk' : '') + '"' + attr + ' data-tip="' + esc(tip) + '"><span class="pl-src ' + srcCls + '">' + srcLbl + '</span>' + esc(p.project) + ' <b>' + p.pct + '%</b></span>';
  };
  const allocLegendHtml = () =>
    '<div class="pl-srcleg">' +
      '<span><span class="pl-src src-act">Actual</span> Human-filled allocation (editable)</span>' +
      '<span><span class="pl-src src-plan">Plan · Active</span> Auto-synced Active plan</span>' +
      '<span><span class="pl-src src-draft">Plan · Draft</span> Auto-synced Draft plan</span>' +
      '<span class="nv">Click <b>Edit</b> on any quarter to enter Actual % &mdash; matching project names replace the Saved Plan chip (no double-counting).</span>' +
    '</div>';
  const stackedAllocBarHtml = (actualPct, planPct) => {
    const a = Math.max(0, Number(actualPct) || 0);
    const p = Math.max(0, Number(planPct) || 0);
    const tot = a + p;
    const isOver = tot > 100;
    const aW = Math.min(100, a);
    const pW = Math.min(Math.max(0, 100 - aW), p);
    return '<div class="pl-bar stacked">' +
      (aW > 0 ? '<i class="b-act" style="width:' + aW + '%"></i>' : '') +
      (pW > 0 ? '<i class="' + (isOver ? 'b-plan-over' : 'b-plan') + '" style="width:' + pW + '%"></i>' : '') +
    '</div>';
  };
  const allocBreakdownText = (actualPct, planPct, freePct) => {
    const a = Math.max(0, Number(actualPct) || 0);
    const p = Math.max(0, Number(planPct) || 0);
    const tot = a + p;
    const fr = freePct != null ? freePct : Math.max(0, 100 - tot);
    const parts = [];
    if (a > 0) parts.push(a + '% actual');
    if (p > 0) parts.push(p + '% plan');
    const detail = parts.length > 1 ? (parts.join(' + ') + ' &middot; ') : (p > 0 ? (p + '% plan &middot; ') : '');
    return '<small><b>' + tot + '%</b>' + (tot > 100 ? ' <span class="bad">over</span>' : ' (' + detail + fr + '% free)') + '</small>';
  };

  const normKey = s => String(s || '').trim().toLowerCase().replace(/\s+/g, ' ');
  function computeCrossPlanLoads(allProjects, targetPlan, engs, mode) {
    const out = new Map();
    const m = mode || 'active_draft';
    if (m === 'none' || !targetPlan) return out;
    const tStart = planStartM(targetPlan.period, targetPlan.startMonth, targetPlan.startPart);
    if (!Number.isFinite(tStart)) return out;
    const tEnd = tStart + Math.max(0.25, Number(targetPlan.durationMonths) || 3);
    const exId = targetPlan.id != null && targetPlan.id !== '__draft__' ? Number(targetPlan.id) : null;
    const exNameN = normKey(targetPlan.name);
    const exPair = exNameN ? exNameN + '|' + normKey(targetPlan.subproject) : null;
    const sorted = (allProjects || []).slice().filter(p => {
      if (!p || p.isDraft || isPriv(p)) return false;
      if (m === 'active' && p.status !== 'Active') return false;
      if (m === 'active_draft' && p.status !== 'Active' && p.status !== 'Draft') return false;
      return true;
    }).sort((a, b) => {
      const ra = a.status === 'Active' ? 0 : 1, rb = b.status === 'Active' ? 0 : 1;
      if (ra !== rb) return ra - rb;
      return String(b.updatedAt || '').localeCompare(String(a.updatedAt || '')) || (Number(b.id) || 0) - (Number(a.id) || 0);
    });
    const engMap = new Map((engs || []).map(e => [Number(e.id), e]));
    const seenPairs = new Set();
    for (const p of sorted) {
      if (exId != null && Number(p.id) === exId) continue;
      const pair = normKey(p.name) + '|' + normKey(p.subproject);
      if (exPair && pair === exPair) continue;
      if (seenPairs.has(pair)) continue;
      seenPairs.add(pair);
      const pStart = planStartM(p.period, p.startMonth, p.startPart);
      if (!Number.isFinite(pStart)) continue;
      const pEnd = pStart + Math.max(0.25, Number(p.durationMonths) || 3);
      if (!(pStart < tEnd - TIME_EPS && tStart < pEnd - TIME_EPS)) continue;
      const lbl = projLabel(p);
      const lblN = normKey(lbl), nmN = normKey(p.name);
      const byEmp = new Map();
      for (const r of (p.roster || [])) {
        const eid = Number(r.employeeId), pct = Number(r.allocPct) || 0;
        if (pct > 0) byEmp.set(eid, (byEmp.get(eid) || 0) + pct);
      }
      for (const [eid, pct] of byEmp.entries()) {
        const e = engMap.get(eid);
        if (e && Array.isArray(e.allocations) && e.allocations.length) {
          const allocNames = new Set(e.allocations.map(a => normKey(a.project)));
          if (allocNames.has(lblN) || (!String(p.subproject || '').trim() && allocNames.has(nmN))) continue;
        }
        let cur = out.get(eid);
        if (!cur) { cur = { otherPlanPct: 0, items: [] }; out.set(eid, cur); }
        cur.otherPlanPct += pct;
        cur.items.push({ id: p.id, label: lbl, scenario: p.scenario || 'Baseline', status: p.status, period: p.period, pct });
      }
    }
    return out;
  }

  function buildConsolidatedTeam(plan, ev, engs, otherLoads) {
    const byId = new Map();
    const engMap = new Map((engs || []).map(e => [Number(e.id), e]));
    const ensure = (id, fallback) => {
      const nid = Number(id);
      if (!byId.has(nid)) {
        const e = engMap.get(nid) || fallback || {};
        const ol = otherLoads && otherLoads.get(nid);
        byId.set(nid, {
          employeeId: nid,
          code: e.code || '',
          name: e.name || ('#' + nid),
          section: e.section || '',
          exp: e.exp != null ? e.exp : null,
          isGeneralLead: plan.generalLeadId != null && Number(plan.generalLeadId) === nid,
          assignments: [],
          planPct: 0,
          existingAllocPct: e.allocPct != null ? Number(e.allocPct) : 0,
          otherPlanPct: ol ? ol.otherPlanPct : 0,
          otherPlans: ol ? ol.items : [],
          freePct: e.freePct != null ? Number(e.freePct) : 100,
          totalContrib: 0,
          isSkillLead: false,
          isGrowth: false,
        });
      }
      return byId.get(nid);
    };
    if (plan.generalLeadId != null) ensure(plan.generalLeadId, plan.generalLead);
    (ev.bySkill || []).forEach(s => {
      const minLead = Number(s.minLeadLevel) || 3;
      (s.assigned || []).forEach(a => {
        const m = ensure(a.employeeId, a);
        m.assignments.push({ skillCode: s.skillCode, allocPct: a.allocPct, level: a.level, contrib: a.contrib, isGrowth: !!a.isGrowth, goal: a.goal });
        m.planPct += Number(a.allocPct) || 0;
        m.totalContrib += Number(a.contrib) || 0;
        if (a.level != null && a.level >= minLead) m.isSkillLead = true;
        if (a.isGrowth) m.isGrowth = true;
      });
    });
    const list = [...byId.values()].map(m => {
      const committedPct = m.existingAllocPct + m.otherPlanPct;
      const effFreePct = Math.max(0, 100 - committedPct);
      const projectedTotalPct = committedPct + m.planPct;
      let status = 'OK';
      if (m.planPct > 100 || projectedTotalPct > 100) status = 'Overbooked';
      else if (m.isGeneralLead && m.planPct === 0) status = 'Lead only (0%)';
      else if (projectedTotalPct === 100) status = 'Full (100%)';
      return { ...m, totalContrib: r2(m.totalContrib), committedPct, effFreePct, projectedTotalPct, status };
    });
    return list.sort((a, b) => (b.isGeneralLead ? 1 : 0) - (a.isGeneralLead ? 1 : 0) || b.planPct - a.planPct || b.totalContrib - a.totalContrib || a.name.localeCompare(b.name));
  }

  function renderConsolidatedTeamTable(plan, ev, engs, opts) {
    const o = opts || {};
    const consTeam = buildConsolidatedTeam(plan, ev, engs, o.otherLoads);
    const totPlanFte = r2(consTeam.reduce((s, m) => s + m.planPct, 0) / 100);
    const totPace = r2(consTeam.reduce((s, m) => s + m.totalContrib, 0));
    const overCnt = consTeam.filter(m => m.status === 'Overbooked').length;
    const syncBtn = (!plan.isDraft && o.canSync && plan.id != null && consTeam.some(m => m.planPct > 0))
      ? (isPriv(plan)
        ? '<span class="pl-visbtn prv" data-tip="Private plan (no occupancy)|Switch visibility to Public before syncing to Allocations.">Private (no occupancy)</span>'
        : '<button type="button" class="btn" data-psync="' + plan.id + '" title="Commit this plan&#39;s team percentages as Actual (human-confirmed) allocations for ' + esc(plan.period) + '">Sync to Allocations</button>')
      : '';
    const openBtn = (!o.isCurrent && o.canOpen && plan.id != null)
      ? '<button type="button" class="btn pri" data-pload="' + plan.id + '">Edit in Estimator</button>'
      : '';
    return '<div class="pl-expbox">' +
      '<div class="pl-mhead"><h3>Consolidated Assigned Team <span>(' + consTeam.length + ' unique member' + (consTeam.length === 1 ? '' : 's') + ')</span></h3>' +
        '<div class="pl-tsum">' +
          '<span>Plan FTE: <b>' + totPlanFte.toFixed(2) + '</b></span>' +
          '<span>Raw pace: <b>' + totPace.toFixed(2) + ' EM/mo</b></span>' +
          (overCnt ? '<span class="pl-risk r-red">' + overCnt + ' overbooked</span>' : '<span class="pl-risk r-ok">No overbooking</span>') +
          syncBtn + openBtn +
        '</div>' +
      '</div>' +
      (consTeam.length
        ? '<div class="tblw"><table><thead><tr><th class="l">Engineer</th><th>Sec</th><th class="l">Skills &amp; Alloc %</th><th>Plan %</th><th>Committed / Free</th><th>Projected</th><th>Pace Contrib</th><th class="l">Roles</th><th></th></tr></thead><tbody>' +
          consTeam.map(m => {
            const bCls = m.projectedTotalPct > 100 ? 'b-red' : m.projectedTotalPct === 100 ? 'b-amb' : 'b-ok';
            const stCls = m.status === 'Overbooked' ? 'r-red' : m.status === 'Full (100%)' ? 'r-amb' : m.status === 'Lead only (0%)' ? 'r-blu' : 'r-ok';
            const skillsTxt = m.assignments.length
              ? m.assignments.map(a => '<span class="pl-chip">' + esc(a.skillCode) + ' <b>' + a.allocPct + '%</b>' + (a.level != null ? ' <small>L' + a.level + '</small>' : '') + '</span>').join('')
              : '<span class="nv">No skill allocation yet</span>';
            const roleTags = (m.isGeneralLead ? '<span class="pl-gbadge">General Lead</span> ' : '') +
              (m.isSkillLead ? '<span class="pl-risk r-ok">Skill Lead</span> ' : '') +
              (m.isGrowth ? '<span class="pl-risk r-amb">Growth pick</span>' : '');
            const opTip = m.otherPlans.length
              ? m.name + ' — overlapping saved plans|' + m.otherPlans.map(x => x.label + ' (' + x.status + ', ' + x.period + '): ' + x.pct + '%').join('|')
              : '';
            const commHtml = '<small>' + m.existingAllocPct + '% actual' +
              (m.otherPlanPct > 0 ? ' &middot; <b class="pl-oplan" data-tip="' + esc(opTip) + '">+' + m.otherPlanPct + '% other plans</b>' : '') +
              ' &middot; ' + m.effFreePct + '% free</small>';
            const projTone = m.projectedTotalPct > 100 ? 'lo' : m.projectedTotalPct === 100 ? 'mid' : 'hi';
            return '<tr>' +
              '<td class="l">' + plEngAv(m.name) + '<b>' + esc(m.name) + '</b> <small class="nv">(' + esc(m.code) + ')</small></td>' +
              '<td>' + esc(m.section) + '</td>' +
              '<td class="l">' + skillsTxt + '</td>' +
              '<td><b>' + m.planPct + '%</b></td>' +
              '<td>' + commHtml + '</td>' +
              '<td><div class="prg ' + projTone + '"><b class="pctn">' + m.projectedTotalPct + '%</b><div class="pb"><i style="width:' + Math.min(100, m.projectedTotalPct) + '%"></i></div></div><div style="margin-top:3px"><span class="pl-risk ' + stCls + '">' + esc(m.status) + '</span></div></td>' +
              '<td><b>' + m.totalContrib.toFixed(2) + '</b> <small class="nv">EM/mo</small></td>' +
              '<td class="l">' + (roleTags || '<span class="nv">Member</span>') + '</td>' +
              '<td>' + (o.editable && m.assignments.length ? '<button type="button" class="btn" data-rm-emp="' + m.employeeId + '">Remove</button>' : '') + '</td>' +
            '</tr>';
          }).join('') +
          '<tr class="tot"><td class="l" colspan="3">Total (' + consTeam.length + ' member' + (consTeam.length === 1 ? '' : 's') + ')</td><td>' + totPlanFte.toFixed(2) + ' FTE</td><td colspan="2"></td><td>' + totPace.toFixed(2) + ' EM/mo</td><td colspan="2"></td></tr>' +
          '</tbody></table></div>'
        : '<p class="lead" style="margin:4px 0 0">No members assigned yet. Pick engineers manually or click <b>Auto-suggest balanced team</b> in the Estimator below.</p>') +
    '</div>';
  }

  function exportProjectXlsx(plan, ev, curGl, allProjects, engs) {
    const isEW = plan.unit === 'EW';
    const uFactor = isEW ? EW_PER_EM : 1;
    const uLabel = isEW ? 'EW' : 'EM';
    const sumRows = [
      ['Project Name', plan.name || 'Draft'],
      ['Sub-project', plan.subproject || ''],
      ['Scenario', plan.scenario || 'Baseline'],
      ['Owner (Planner)', ownerName(plan)],
      ['Start', startLabel(plan.period, plan.startMonth, plan.startPart)],
      ['Visibility', isPriv(plan) ? 'Private (no occupancy)' : 'Public (occupies resources)'],
      ['Status', plan.status || 'Draft'],
      ['General Lead', curGl ? curGl.name : 'Unassigned'],
      ['Target Duration (months)', plan.durationMonths],
      ['Estimated Finish (months)', ev.estMonths != null ? r1(ev.estMonths) : 'Unstaffed'],
      ['Total Effort (' + uLabel + ')', r2(ev.totalEm * uFactor)],
      ['Headcount (unique engineers)', ev.headcount],
      ['Growth Picks (L1-L2)', ev.growthHits],
      ['Overall Risk', riskLabel(ev.overallRisk)],
      ['Bottleneck Skill', ev.bottleneckSkill || ''],
      ['Notes', plan.notes || ''],
    ];
    const kvIdx = Array.from({ length: sumRows.length }, (_, i) => i);
    const defStart = sumRows.length + 1;
    const defs = [
      ['Effort (EM / EW)', 'Baseline work for 1 standard L3 engineer full-time (1 EM = 4 EW).'],
      ['Required Pace (EM/mo)', 'Monthly output needed to meet Target Duration = Effort / Target months.'],
      ['Raw Pace (EM/mo)', 'Combined output of assigned engineers before mentoring = sum(multiplier x alloc%).'],
      ['Mentor Overhead (EM/mo)', 'Senior time spent guiding L1-L2 juniors (full cost if juniors > L4-5 cap; half otherwise).'],
      ['Net Pace (EM/mo)', 'Real delivery speed = Raw Pace - Mentor Overhead.'],
      ['Est. Finish (months)', 'Effort / Net Pace per skill. Project finish = slowest (bottleneck) skill.'],
    ];
    sumRows.push([], ['Metric Definitions', 'Plain-English Formula / Meaning']);
    defs.forEach((d, i) => { sumRows.push(d); kvIdx.push(defStart + 1 + i); });
    const covRows = [['Skill', 'Effort (' + uLabel + ')', 'Min Lead', 'Required Pace (EM/mo)', 'Raw Pace (EM/mo)', 'Mentor Overhead (EM/mo)', 'Net Pace (EM/mo)', 'Est. Finish (months)', 'Lead Covered', 'Risk', 'Notes / Flags']];
    ev.bySkill.forEach(s => covRows.push([
      s.skillCode, r2(s.effortEm * uFactor), 'L' + s.minLeadLevel + '+',
      s.reqSpeed, s.rawSpeed, s.mentorOverhead, s.effSpeed,
      s.estMonths != null ? r1(s.estMonths) : 'Unstaffed',
      s.hasLead ? 'Yes' : 'No', riskLabel(s.risk), s.flags.join('; '),
    ]));
    const rosRows = [['Skill', 'Code', 'Name', 'Skill Level', 'Allocation %', 'Speed Contrib (EM/mo)', 'Growth Pick', 'Personal Goal']];
    ev.bySkill.forEach(s => s.assigned.forEach(a => rosRows.push([
      s.skillCode, a.code, a.name, a.level != null ? a.level : '',
      a.allocPct, a.contrib, a.isGrowth ? 'Yes' : 'No', a.goal != null ? a.goal : '',
    ])));
    const otherLoads = computeCrossPlanLoads(allProjects, plan, engs, plState.otherPlansMode);
    const cons = buildConsolidatedTeam(plan, ev, engs, otherLoads);
    const teamSumRows = [['Code', 'Name', 'Section', 'General Lead', 'Assigned Skills', 'Plan %', 'Existing Alloc %', 'Other Plans %', 'Free %', 'Projected Total %', 'Pace Contrib (EM/mo)', 'Status']];
    cons.forEach(m => teamSumRows.push([
      m.code, m.name, m.section, m.isGeneralLead ? 'Yes' : 'No',
      m.assignments.map(a => a.skillCode + ' ' + a.allocPct + '%' + (a.level != null ? ' (L' + a.level + ')' : '')).join(', ') || '-',
      m.planPct, m.existingAllocPct, m.otherPlanPct, m.effFreePct, m.projectedTotalPct, m.totalContrib,
      m.status === 'Overbooked' ? 'Critical' : m.status === 'Full (100%)' ? 'Watch' : m.status === 'Lead only (0%)' ? 'Lead only' : 'Healthy',
    ]));
    const sub = 'Scenario: ' + (plan.scenario || 'Baseline') + '  |  Start: ' + startLabel(plan.period, plan.startMonth, plan.startPart) + '  |  Visibility: ' + (isPriv(plan) ? 'Private' : 'Public') + '  |  Data: ' + dataSrcLabel() + '  |  Exported ' + new Date().toLocaleString();
    const sheets = [
      { name: 'Summary', title: 'Project Resource Plan — ' + projLabel(plan), subtitle: sub, rows: sumRows, kvRows: kvIdx, headerRows: [defStart], autoFilter: false },
      { name: 'Team Summary', title: 'Consolidated Assigned Team', subtitle: sub + '  |  ' + cons.length + ' unique member(s)', rows: teamSumRows },
      { name: 'Skill Coverage', title: 'Skill Coverage & Bottleneck Analysis', subtitle: sub, rows: covRows },
      { name: 'Assigned Team', title: 'Assigned Team Roster (by Skill)', subtitle: sub, rows: rosRows },
    ];
    if (Array.isArray(allProjects) && allProjects.length > 1) {
      const scRows = [['Project', 'Sub-project', 'Scenario', 'Start', 'Visibility', 'Owner', 'Status', 'General Lead', 'Effort (' + uLabel + ')', 'Target (m)', 'Est. Finish (m)', 'Headcount', 'Growth Picks', 'Risk']];
      allProjects.forEach(p => {
        const ef = p.eval;
        scRows.push([p.name, p.subproject || '', p.scenario, startLabel(p.period, p.startMonth, p.startPart), isPriv(p) ? 'Private' : 'Public', ownerName(p), p.status, p.generalLead ? p.generalLead.name : 'Unassigned', r2((ef.totalEm || 0) * uFactor), p.durationMonths, ef.estMonths != null ? r1(ef.estMonths) : 'Unstaffed', ef.headcount, ef.growthHits, riskLabel(ef.overallRisk)]);
      });
      sheets.push({ name: 'All Scenarios', title: 'Saved Plans & Scenario Comparison', subtitle: 'Units: ' + uLabel + '  |  ' + allProjects.length + ' saved plan(s)', rows: scRows });
    }
    const fname = 'plan_' + projLabel(plan).replace(/[^a-zA-Z0-9_-]+/g, '_') + '_' + plan.period + '.xlsx';
    dlBlob(XL.blobSheets(sheets), fname);
  }

  function printProjectBrief(plan, ev, curGl, engs, allProjects) {
    const isEW = plan.unit === 'EW';
    const uFactor = isEW ? EW_PER_EM : 1;
    const uLabel = isEW ? 'EW' : 'EM';
    const old = document.getElementById('printProfile'); if (old) old.remove();
    const el = document.createElement('div');
    el.id = 'printProfile';
    el.className = 'print-profile';
    const covRows = ev.bySkill.map(s =>
      '<tr><td class="l"><b>' + esc(s.skillCode) + '</b></td><td>' + r2(s.effortEm * uFactor) + ' ' + uLabel + '</td><td>L' + s.minLeadLevel + '+</td><td>' + r2(s.effSpeed) + ' / ' + r2(s.reqSpeed) + '</td><td>' + (s.mentorOverhead ? '-' + r2(s.mentorOverhead) : '-') + '</td><td>' + (s.estMonths != null ? r1(s.estMonths) + 'm' : 'Unstaffed') + '</td><td>' + (s.hasLead ? 'Yes' : 'No') + '</td><td>' + riskLabel(s.risk) + '</td><td class="l">' + esc(s.flags.join('; ') || '-') + '</td></tr>'
    ).join('');
    const otherLoads = computeCrossPlanLoads(allProjects || [], plan, engs, plState.otherPlansMode);
    const cons = buildConsolidatedTeam(plan, ev, engs, otherLoads);
    const consRows = cons.map(m =>
      '<tr><td>' + esc(m.code) + '</td><td class="l"><b>' + esc(m.name) + '</b>' + (m.isGeneralLead ? ' (General Lead)' : '') + '</td><td>' + esc(m.section) + '</td><td class="l">' + esc(m.assignments.map(a => a.skillCode + ' ' + a.allocPct + '%' + (a.level != null ? ' (L' + a.level + ')' : '')).join(', ') || '-') + '</td><td>' + m.planPct + '%</td><td>' + m.existingAllocPct + '% alloc' + (m.otherPlanPct ? ' +' + m.otherPlanPct + '% other' : '') + ' / ' + m.effFreePct + '% free</td><td>' + m.projectedTotalPct + '%</td><td>' + r2(m.totalContrib) + '</td><td>' + esc(m.status) + '</td></tr>'
    ).join('');
    const rosRows = [];
    ev.bySkill.forEach(s => s.assigned.forEach(a => {
      rosRows.push('<tr><td class="l">' + esc(s.skillCode) + '</td><td>' + esc(a.code) + '</td><td class="l">' + esc(a.name) + '</td><td>' + (a.level != null ? 'L' + a.level : '-') + '</td><td>' + a.allocPct + '%</td><td>' + r2(a.contrib) + '</td><td>' + (a.isGrowth ? 'Yes (Goal L' + a.goal + ')' : '-') + '</td></tr>');
    }));
    el.innerHTML =
      '<div class="pp-head"><div class="pp-title"><h1>Project Resource Brief &mdash; ' + esc(projLabel(plan)) + '</h1><span class="badge" style="background:' + (ev.overallRisk === 'red' ? '#dc2626' : ev.overallRisk === 'amber' ? '#d97706' : '#059669') + '">' + riskLabel(ev.overallRisk) + '</span></div>' +
      '<div class="pp-meta">' +
        '<div><b>Scenario</b>' + esc(plan.scenario || 'Baseline') + '</div><div><b>Owner</b>' + esc(ownerName(plan) || '-') + '</div><div><b>Start</b>' + esc(startLabel(plan.period, plan.startMonth, plan.startPart)) + '</div><div><b>Visibility</b>' + (isPriv(plan) ? 'Private (no occupancy)' : 'Public') + '</div><div><b>Status</b>' + esc(plan.status) + '</div><div><b>General Lead</b>' + esc(curGl ? curGl.name : 'Unassigned') + '</div>' +
        '<div><b>Total Effort</b>' + r2(ev.totalEm * uFactor) + ' ' + uLabel + '</div><div><b>Target / Est. Finish</b>' + r1(ev.durationMonths) + 'm / ' + (ev.estMonths != null ? r1(ev.estMonths) + 'm' : 'Unstaffed') + '</div><div><b>Headcount</b>' + ev.headcount + ' engineers</div><div><b>Growth Picks</b>' + ev.growthHits + '</div>' +
      '</div></div>' +
      '<div class="pp-sec"><h2>Skill Coverage &amp; Risk Breakdown</h2><table class="pp-tbl"><thead><tr><th class="l">Skill</th><th>Effort</th><th>Min Lead</th><th>Net Pace (Net/Req EM/mo)</th><th>Mentor OH</th><th>Est. Finish</th><th>Lead?</th><th>Risk</th><th class="l">Notes / Flags</th></tr></thead><tbody>' + (covRows || '<tr><td colspan="9">No skills added</td></tr>') + '</tbody></table></div>' +
      '<div class="pp-sec"><h2>Consolidated Team Summary</h2><table class="pp-tbl"><thead><tr><th>Code</th><th class="l">Name</th><th>Sec</th><th class="l">Skills &amp; Alloc %</th><th>Plan %</th><th>Existing / Free</th><th>Projected</th><th>Contrib</th><th>Status</th></tr></thead><tbody>' + (consRows || '<tr><td colspan="9">No engineers assigned</td></tr>') + '</tbody></table></div>' +
      '<div class="pp-sec"><h2>Assigned Team Roster (by Skill)</h2><table class="pp-tbl"><thead><tr><th class="l">Skill</th><th>Code</th><th class="l">Name</th><th>Level</th><th>Alloc %</th><th>Contrib (EM/mo)</th><th>Growth Pick</th></tr></thead><tbody>' + (rosRows.join('') || '<tr><td colspan="7">No engineers assigned</td></tr>') + '</tbody></table></div>' +
      (plan.notes ? '<div class="pp-sec"><h2>Notes</h2><p style="font-size:10.5px;margin:0;white-space:pre-wrap">' + esc(plan.notes) + '</p></div>' : '') +
      '<div class="pp-foot">Data: ' + esc(dataSrcLabel()) + ' &middot; Required pace = Effort / Target months &middot; Raw pace = sum(mult &times; alloc%) &middot; Net pace = Raw &minus; Mentor OH &middot; Est. finish = Effort / Net pace &middot; Generated ' + esc(new Date().toLocaleString()) + '</div>';
    document.body.appendChild(el);
    document.body.classList.add('printing-profile');
    const cleanup = () => {
      document.body.classList.remove('printing-profile');
      const p = document.getElementById('printProfile'); if (p) p.remove();
      window.removeEventListener('afterprint', cleanup);
    };
    window.addEventListener('afterprint', cleanup);
    window.print();
  }

  function recommendGeneralLeadsLocal(demands, engs) {
    const dems = (demands || []).filter(d => d && d.skillCode && Number(d.effortEm) > 0);
    const totEff = dems.reduce((s, d) => s + Number(d.effortEm), 0);
    return engs.map(e => {
      let weightedLv = 0, covered = 0, l45 = 0;
      if (dems.length && totEff > 0) {
        for (const d of dems) {
          const lv = e.skills[d.skillCode] != null ? Number(e.skills[d.skillCode]) : 0;
          weightedLv += lv * Number(d.effortEm);
          if (lv >= 3) covered++;
          if (lv >= 4) l45++;
        }
        weightedLv /= totEff;
      } else {
        const vals = Object.values(e.skills || {}).map(Number).filter(v => v > 0);
        weightedLv = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : 0;
        covered = vals.filter(v => v >= 3).length;
        l45 = vals.filter(v => v >= 4).length;
      }
      const covBonus = dems.length ? (covered / dems.length) * 1.2 : Math.min(1.2, covered * 0.25);
      const score = weightedLv + covBonus + l45 * 0.45 + Math.min(1, (Number(e.exp) || 0) / 15) * 0.4 + ((Number(e.freePct) || 0) / 100) * 0.5;
      const parts = [dems.length ? covered + '/' + dems.length + ' L3+' : covered + ' L3+'];
      if (l45) parts.push(l45 + '\u00d7L4+');
      if (e.exp != null) parts.push(e.exp + 'y');
      parts.push((e.freePct || 0) + '% free');
      return { employeeId: e.id, code: e.code, name: e.name, section: e.section, score: r2(score), reason: parts.join(', ') };
    }).sort((a, b) => b.score - a.score || a.name.localeCompare(b.name)).slice(0, 3);
  }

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
    if (plState.includeUnapproved) qs.set('unapproved', '1');
    qs.set('planMode', plState.planMode);
    const d = await api('/api/planning/capacity?' + qs.toString());
    plState.period = d.period;
    const sum = d.summary;
    const multTxt = d.multipliers.map(m => 'L' + m.level + ': ' + m.mult.toFixed(2) + 'x').join(' · ');
    const ewPerEm = d.ewPerEm || EW_PER_EM;
    const capUnit = plState.capUnit || 'EM';
    const uMult = capUnit === 'EW' ? ewPerEm : capUnit === 'HC' ? (1 / 3) : 1;
    const uLbl = capUnit === 'EW' ? 'EW' : capUnit === 'HC' ? 'HC' : 'EM';
    const uQtr = capUnit === 'EW' ? 'EW/qtr' : capUnit === 'HC' ? 'EM/mo' : 'EM/qtr';
    const rdyLabelMap = {
      ready: ['ok', 'Ready'],
      capable: ['blu', 'L3 only'],
      watch: ['amb', '1 ready'],
      busy: ['amb', 'Busy'],
      not_ready: ['red', '0 ready'],
    };
    const teamStMap = {
      ready: ['ok', 'Ready'],
      watch: ['amb', 'Watch'],
      busy: ['amb', 'Busy'],
      gap: ['red', 'Gap'],
    };

    const cellHtml = (c, scope, skCode, isTot) => {
      const estEm = c.estEm != null ? c.estEm : (c.effHc * 3);
      const freeEstEm = c.freeEstEm != null ? c.freeEstEm : (c.freeEffHc * 3);
      const netEstEm = c.netEstEm != null ? c.netEstEm : estEm;
      const freeNetEstEm = c.freeNetEstEm != null ? c.freeNetEstEm : freeEstEm;
      const readyEstEm = c.readyEstEm != null ? c.readyEstEm : 0;
      const freeReadyEstEm = c.freeReadyEstEm != null ? c.freeReadyEstEm : 0;
      const mainVal = (plState.showFree ? freeEstEm : estEm) * uMult;
      const totVal = estEm * uMult;
      const freeVal = freeEstEm * uMult;
      const netVal = (plState.showFree ? freeNetEstEm : netEstEm) * uMult;
      const rdyVal = (plState.showFree ? freeReadyEstEm : readyEstEm) * uMult;
      const subFree = plState.showFree ? ('of ' + r1(totVal)) : (r1(freeVal) + ' free');
      const freeCls = c.readiness === 'not_ready' ? 'mut' : (freeEstEm < estEm * 0.3 ? 'low' : '');
      const cls = c.busRisk === 'red' ? 'pl-cell-red' : c.busRisk === 'amber' ? 'pl-cell-amb' : '';
      const totR = Math.max(1, c.l45 + c.l3 + c.l12);
      const pL = Math.round(100 * c.l45 / totR), pR = Math.round(100 * c.l3 / totR), pJ = Math.max(0, 100 - pL - pR);
      const mixBar = '<div class="pl-mix"><i class="m-l" style="width:' + pL + '%"></i><i class="m-r" style="width:' + pR + '%"></i><i class="m-j" style="width:' + pJ + '%"></i></div>';
      const [rCls, rTxt] = rdyLabelMap[c.readiness] || (c.busRisk === 'red' ? ['red', '0 ready'] : c.busRisk === 'amber' ? ['amb', '1 ready'] : ['ok', 'Ready']);
      const rdyZero = (plState.showFree ? freeReadyEstEm : readyEstEm) <= 0.005;
      const demLine = (isTot && c.plannedDemandEm > 0) ? ('|Planned demand (' + d.period + '): ' + r1(c.plannedDemandEm) + ' EM') : '';
      const tip = skCode + ' (' + scope + ')' +
        '|Raw Est. EM/qtr: ' + r1(estEm) + ' total / ' + r1(freeEstEm) + ' free' +
        '|Net Est. EM/qtr (after mentor OH): ' + r1(netEstEm) + ' total / ' + r1(freeNetEstEm) + ' free' + (c.mentorOverheadEm ? ' (-' + r1(c.mentorOverheadEm) + ' EM mentor OH)' : '') +
        '|Ready-only (L3+) EM/qtr: ' + r1(readyEstEm) + ' total / ' + r1(freeReadyEstEm) + ' free' +
        '|Eff. HC (EM/mo): ' + r1(c.effHc) + ' total / ' + r1(c.freeEffHc) + ' free' +
        '|Leads (L4-5): ' + c.l45 + ' | Ready (L3): ' + c.l3 + ' | Junior (L1-2): ' + c.l12 +
        demLine + '|Click to open Talent Finder';
      if (plState.capCompact) {
        return '<td class="pl-c ' + cls + '" data-tf-scope="' + esc(scope) + '" data-tf-skill="' + esc(skCode) + '" data-tip="' + esc(tip) + '">' +
          '<div class="pl-ctop"><span><b>' + r1(mainVal) + '</b> <small>' + uLbl + '</small></span><span class="pl-bf ' + rCls + '">' + rTxt + '</span></div>' +
          mixBar +
        '</td>';
      }
      return '<td class="pl-c ' + cls + '" data-tf-scope="' + esc(scope) + '" data-tf-skill="' + esc(skCode) + '" data-tip="' + esc(tip) + '">' +
        '<div class="pl-ctop"><span><b>' + r1(mainVal) + '</b> <small>' + uLbl + '</small></span><span class="pl-free-pill ' + freeCls + '">' + subFree + '</span></div>' +
        '<div class="pl-cmid">Net ' + r1(netVal) + ' &middot; <span class="' + (rdyZero ? 'bad' : '') + '">L3+ ' + r1(rdyVal) + '</span></div>' +
        mixBar +
        '<div class="pl-cbot"><span>' + c.l45 + 'L &middot; ' + c.l3 + 'R &middot; ' + c.l12 + 'J</span>' +
        '<span class="pl-bf ' + rCls + '">' + rTxt + '</span></div>' +
      '</td>';
    };

    const scopeRow = (g, isTot) => {
      const label = g.scope, count = g.count, freeFte = g.freeFte;
      const pct = count > 0 ? Math.round(100 * freeFte / count) : 0;
      const bCls = pct < 30 ? 'b-red' : pct < 60 ? 'b-amb' : 'b-ok';
      const [tsCls, tsTxt] = teamStMap[g.teamStatus] || ['amb', 'Watch'];
      const freeEmScaled = (g.freeEstEmQtr != null ? g.freeEstEmQtr : 0) * uMult;
      const totEmScaled = (g.estEmQtr != null ? g.estEmQtr : 0) * uMult;
      const isExp = !isTot && plState.capExp.has(label);
      const scTip = label + '|Team quarterly capacity (non-double-counted, avg skill mult per engineer): ~' + r1(totEmScaled) + ' total / ~' + r1(freeEmScaled) + ' free ' + uQtr + '|Skills with 2+ L3+: ' + (g.readySkills || 0) + '/' + (g.totalSkills || d.skills.length) + ' | Leads (any L4+): ' + (g.leads || 0) + (isTot ? '' : '|Click to expand/collapse engineers');
      const expAttr = isTot ? '' : (' data-cap-exp="' + esc(label) + '"');
      return '<td class="l' + (isTot ? '' : ' pl-scexp') + '"' + expAttr + ' data-tip="' + esc(scTip) + '">' +
        '<div class="pl-sctop">' +
          (isTot ? plSecAv('ALL', 'tot') + '<b class="pl-scname">' + esc(label) + '</b>' : '<span class="pl-chev">' + (isExp ? '&#9662;' : '&#9656;') + '</span>' + plSecAv(label.split('/').pop() || label, 'sec') + '<b class="pl-scname">' + esc(label) + '</b>') +
          '<span class="pl-bf ' + tsCls + '">' + tsTxt + '</span></div>' +
        '<div class="pl-scsub">' + count + ' HC &middot; <span class="pl-frtxt">' + r1(freeFte) + ' free (' + pct + '%)</span></div>' +
        '<div class="pl-scem">~' + r1(freeEmScaled) + ' free ' + uQtr + ' &middot; ' + (g.readySkills || 0) + '/' + (g.totalSkills || d.skills.length) + ' ready &middot; ' + (g.leads ? (g.leads + 'L') : '<span class="pl-warn-txt">0 leads</span>') + '</div>' +
        '<div class="pl-bar" style="height:4px;margin-top:5px;max-width:140px"><i class="' + bCls + '" style="width:' + Math.min(100, pct) + '%"></i></div></td>';
    };

    const multInfoByLv = Object.fromEntries(d.multipliers.map(m => [m.level, m]));
    const engRdyMap = {
      lead: ['ok', 'Lead'],
      ready: ['blu', 'Ready'],
      junior: ['amb', 'Junior'],
      unrated: ['gry', 'Unrated'],
    };
    const engRdyRank = { lead: 3, ready: 2, junior: 1, unrated: 0 };
    const engRowsHtml = g => {
      const list = d.engineers
        .filter(e => (e.department === 'Default' ? e.section : e.department + '/' + e.section) === g.scope)
        .sort((a, b) => (b.freeEstEmQtr || 0) - (a.freeEstEmQtr || 0) || (engRdyRank[b.readiness] || 0) - (engRdyRank[a.readiness] || 0) || a.name.localeCompare(b.name));
      return list.map(e => {
        const [erCls, erTxt] = engRdyMap[e.readiness] || ['gry', 'Unrated'];
        const eFreeScaled = (e.freeEstEmQtr != null ? e.freeEstEmQtr : 0) * uMult;
        const eTotScaled = (e.estEmQtr != null ? e.estEmQtr : 0) * uMult;
        const actItems = (e.allocations || []).map(a => '[Actual] ' + a.project + ' ' + a.pct + '%');
        const plItems = (e.planAllocations || []).map(p => '[Plan · ' + p.status + '] ' + p.project + ' ' + p.pct + '%');
        const loadLines = actItems.concat(plItems);
        const eActPct = e.actualAllocPct != null ? e.actualAllocPct : e.allocPct;
        const ePlPct = e.planAllocPct || 0;
        const eTip = e.name + ' (' + e.code + ')|Avg mult: ' + (e.avgMult != null ? e.avgMult.toFixed(2) + 'x' : '-') + '|Est. ' + uQtr + ' (avg mult): ~' + r1(eTotScaled) + ' total / ~' + r1(eFreeScaled) + ' free|Free: ' + e.freePct + '% (' + eActPct + '% actual' + (ePlPct > 0 ? ' + ' + ePlPct + '% plan' : '') + ')' + (loadLines.length ? '|' + loadLines.join('|') : '');
        const subBreakdown = ePlPct > 0 ? (' &middot; <span class="pl-oplan">' + eActPct + '% act + ' + ePlPct + '% plan</span>') : '';
        const nameCell = '<td class="l pl-esc" data-tip="' + esc(eTip) + '">' +
          '<div class="pl-sctop">' + plEngAv(e.name) + '<b>' + esc(e.name) + '</b> <small class="nv">(' + esc(e.code) + ')</small> <span class="pl-bf ' + erCls + '">' + erTxt + '</span> ' + srcBadge(e.skillSource) + '</div>' +
          '<div class="pl-scsub">' + e.freePct + '% free' + subBreakdown + ' &middot; ~' + r1(eFreeScaled) + ' free ' + uQtr + '</div></td>';
        const skCells = d.skills.map(k => {
          const lv = e.skills[k.code];
          if (lv == null) return '<td class="pl-ec nv">-</td>';
          const mi = multInfoByLv[lv] || { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 };
          const se = (e.skillEm && e.skillEm[k.code]) || { mult: mi.mult, estEm: r2(mi.mult * 3), freeEstEm: r2(mi.mult * 3 * ((e.freePct || 0) / 100)) };
          const mainV = (plState.showFree ? se.freeEstEm : se.estEm) * uMult;
          const subV = plState.showFree ? ('of ' + r1(se.estEm * uMult)) : (r1(se.freeEstEm * uMult) + ' free');
          const gl = e.goals && e.goals[k.code];
          const tileHtml = '<span class="htile l' + Math.min(5, Math.max(1, Math.round(lv))) + ' sm">L' + lv + '</span>';
          const goalNote = (gl != null && gl > lv) ? ' &middot; <span class="pl-oplan">&rarr;L' + gl + '</span>' : '';
          const mLine = lv >= 4 ? ('|Can mentor ' + mi.mentor_cap + ' junior(s)') : lv <= 2 ? ('|Needs mentor (-' + r2(mi.mentor_need * 3 * uMult) + ' ' + uLbl + '/qtr)') : '';
          const tip = e.name + ' · ' + k.code + '|Level: L' + lv + ' (' + se.mult.toFixed(2) + 'x mult)|Est. ' + uQtr + ': ' + r1(se.estEm * uMult) + ' total / ' + r1(se.freeEstEm * uMult) + ' free' + mLine + (gl != null ? '|Personal goal: L' + gl : '') + '|Free: ' + e.freePct + '%';
          if (plState.capCompact) {
            return '<td class="pl-ec" data-tip="' + esc(tip) + '"><div class="pl-ectop"><span><b>' + r1(mainV) + '</b> <small>' + uLbl + '</small></span>' + tileHtml + '</div></td>';
          }
          return '<td class="pl-ec" data-tip="' + esc(tip) + '">' +
            '<div class="pl-ectop"><span><b>' + r1(mainV) + '</b> <small>' + uLbl + '</small></span>' + tileHtml + '</div>' +
            '<div class="pl-ecbot"><span class="pl-ecsub">' + subV + goalNote + '</span></div></td>';
        }).join('');
        return '<tr class="pl-engrow">' + nameCell + skCells + '</tr>';
      }).join('');
    };

    const allCapExp = d.matrix.length > 0 && d.matrix.every(g => plState.capExp.has(g.scope));
    const rowsHtml = d.matrix.map(g =>
      '<tr>' + scopeRow(g, false) +
      d.skills.map(k => cellHtml(g.skills[k.code], g.scope, k.code, false)).join('') + '</tr>' +
      (plState.capExp.has(g.scope) ? engRowsHtml(g) : '')
    ).join('') + '<tr class="tot">' + scopeRow(d.total, true) +
      d.skills.map(k => cellHtml(d.total.skills[k.code], 'All', k.code, true)).join('') + '</tr>';

    const bottleneckItems = d.skills.map(k => {
      const c = d.total.skills[k.code];
      if (!c) return null;
      const rdyVal = (plState.showFree ? (c.freeReadyEstEm || 0) : (c.readyEstEm || 0)) * uMult;
      if (c.readiness === 'not_ready') return { code: k.code, rank: 0, cls: 'red', reason: '0 ready', rdyVal };
      if (c.readiness === 'watch') return { code: k.code, rank: 1, cls: 'amb', reason: '1 ready', rdyVal };
      if (c.readiness === 'busy') return { code: k.code, rank: 2, cls: 'amb', reason: 'Busy', rdyVal };
      if (c.l45 === 0) return { code: k.code, rank: 3, cls: 'amb', reason: 'No L4+ lead \u00b7 ' + c.l3 + 'R', rdyVal };
      return null;
    }).filter(Boolean).sort((a, b) => a.rank - b.rank || a.rdyVal - b.rdyVal);
    const riskInlineHtml = bottleneckItems.length
      ? '<div class="pl-mwarn"><span class="pl-rlbl">&#9888; Bottlenecks (' + bottleneckItems.length + ')</span>' +
          bottleneckItems.map(it =>
            '<button type="button" class="pl-rchip ' + it.cls + '" data-tf-scope="All" data-tf-skill="' + esc(it.code) + '" title="Click to open Talent Finder for ' + esc(it.code) + '">' +
              '<b>' + esc(it.code) + '</b> <span>' + esc(it.reason) + '</span> <small>L3+ ' + r1(it.rdyVal) + ' ' + uLbl + '</small>' +
            '</button>'
          ).join('') +
        '</div>'
      : '';
    const allOkBadge = !bottleneckItems.length ? '<span class="pl-bf ok">&#10004; All covered</span>' : '';

    const subBySk = new Map();
    d.subRisk.forEach(s => { if (!subBySk.has(s.skill)) subBySk.set(s.skill, []); subBySk.get(s.skill).push(s); });
    const subHtml = d.subRisk.length
      ? '<div class="card pl-mcard"><div class="pl-mhead"><h3>Sub-skill bus-factor watch <span>(&lt; 2 engineers rated L3+)</span></h3><span class="nv">' + d.subRisk.length + ' sub-skill(s) at risk</span></div>' +
        [...subBySk.entries()].map(([sk, list]) =>
          '<div class="pl-srgrp"><span class="pl-srsk">' + esc(sk) + ' <small>(' + list.length + ')</small></span><div class="pl-tags">' +
          list.map(s => '<span class="pl-tag ' + (s.risk === 'red' ? 'red' : 'amb') + '">' + esc(s.name) + ' <b>' + s.ready + ' ready</b></span>').join('') +
          '</div></div>'
        ).join('') + '</div>'
      : '';

    const helpHtml =
      '<details class="pl-help"><summary>How these stats &amp; formulas are calculated</summary><div class="pl-hgrid">' +
        '<div><b>Est. EM / quarter (3 months)</b><p><code>Est. EM = Eff. HC &times; 3</code>, where Eff. HC is the sum of each engineer&rsquo;s multiplier (<code>' + esc(multTxt) + '</code>) vs L3 (<code>1.00x</code>). Switch to <b>Est. EW</b> (&times;' + ewPerEm + ') or <b>Eff. HC</b> (EM/mo) anytime.</p></div>' +
        '<div><b>Net EM (mentor-adjusted)</b><p>Subtracts junior mentoring overhead from raw Est. EM using the same rules as Project Estimator (full cost when juniors exceed L4&ndash;5 cap; half otherwise).</p></div>' +
        '<div><b>Ready (L3+) EM</b><p>Counts <b>only L3&ndash;L5</b> engineers&rsquo; quarterly EM so junior-only teams do not look falsely ready to lead delivery.</p></div>' +
        '<div><b>Team Est. EM (Scope column)</b><p>Uses each engineer&rsquo;s <i>average</i> multiplier across rated skills (&times;3 months) so the section total does <b>not</b> double-count engineers across multiple skills.</p></div>' +
        '<div><b>Team &amp; Skill Readiness</b><p><b>Ready</b> = L4+ lead &amp; 2+ L3+ ready (team: &ge;50% skills ready &amp; &ge;1 lead). <b>L3 only</b> = 2+ L3s, no L4+ lead. <b>1 ready / Watch</b> = bus-factor risk. <b>Busy</b> = no free ready capacity. <b>0 ready / Gap</b> = critical shortage.</p></div>' +
        '<div><b>Free resource &amp; Planned Demand</b><p><code>Free FTE = &Sigma;(free % / 100)</code> for ' + esc(d.period) + '. Combines human-filled <b>Actual</b> allocations with overlapping <b>Saved Plans</b> based on the <i>Actual + Plan</i> / <i>Actual + Active</i> / <i>Actual only</i> toggle. Quarter-crossing plans show each engineer&rsquo;s active % in every overlapping quarter, while <b>Planned demand EM</b> (hover Total row) is pro-rated by exact overlapping months using <code>B/M/E</code> thirds.</p></div>' +
      '</div></details>';

    const freeBarPct = Math.min(100, Math.max(0, sum.freePctAvg || 0));
    const freeEmTot = (sum.freeEstEmQtr != null ? sum.freeEstEmQtr : 0) * uMult;
    const totEmTot = (sum.estEmQtr != null ? sum.estEmQtr : 0) * uMult;
    const demandNote = sum.plannedDemandEm > 0 ? ('|Planned demand (' + d.period + '): ' + r1(sum.plannedDemandEm * uMult) + ' ' + uQtr) : '';
    const freeKpiTip = 'Sum of (free % / 100) across all engineers in ' + d.period + '.|Actual booked: ' + r1(sum.actualBookedFte || 0) + ' FTE | Saved plans (auto-synced): ' + r1(sum.planBookedFte || 0) + ' FTE (' + (sum.planBookedCount || 0) + ' eng)|Free: ' + r1(sum.freeFte) + ' FTE (Actual-only free: ' + r1(sum.actualFreeFte != null ? sum.actualFreeFte : sum.freeFte) + ' FTE)|Team Est. capacity (avg mult, no double-count): ~' + r1(totEmTot) + ' total / ~' + r1(freeEmTot) + ' free ' + uQtr + demandNote;
    const hasNonDefOpt = plState.includeUnapproved || (plState.planMode && plState.planMode !== 'active_draft');
    $('#view').innerHTML =
      '<h2 class="pg">Resource planning &mdash; Capacity &amp; Risk</h2>' +
      '<p class="lead">Skill-weighted quarterly capacity (<b>' + uQtr + '</b>), free resource, and team readiness for <b>' + esc(d.period) + '</b>.</p>' +
      plTabs('capacity') +
      '<div class="pl-barcard">' +
        '<div class="pl-bgrp"><label>Quarter ' + quarterControl('plPer', d.period, d.periods) + '</label>' +
        (d.departments.length > 1 ? '<label>Department <select id="plDep"><option>All</option>' + d.departments.map(x => '<option' + (x === plState.dept ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label>' : '') +
        '<label>Section <select id="plSec"><option>All</option>' + d.sections.map(x => '<option' + (x === plState.section ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label></div>' +
        '<div class="pl-bgrp">' +
          '<span class="pl-seg">' +
            '<button type="button" data-cunit="EM" class="' + (capUnit === 'EM' ? 'on' : '') + '">Est. EM</button>' +
            '<button type="button" data-cunit="EW" class="' + (capUnit === 'EW' ? 'on' : '') + '">Est. EW</button>' +
            '<button type="button" data-cunit="HC" class="' + (capUnit === 'HC' ? 'on' : '') + '">Eff. HC</button>' +
          '</span>' +
          '<span class="pl-seg soft"><button type="button" data-pfree="0" class="' + (!plState.showFree ? 'on' : '') + '">Total + Free</button><button type="button" data-pfree="1" class="' + (plState.showFree ? 'on' : '') + '">Free only</button></span>' +
          '<details class="pl-optpop">' +
            '<summary class="btn">Options' + (hasNonDefOpt ? '<i class="pl-optdot"></i>' : '') + ' &#9662;</summary>' +
            '<div class="pl-optbox">' +
              '<div class="pl-optrow"><small>Skill data</small>' + unappSegHtml() + '</div>' +
              '<div class="pl-optrow"><small>Workload source</small>' + planModeSegHtml() + '</div>' +
              (d.canEditMult ? '<div class="pl-optrow pl-optfoot"><a class="linkbtn" href="#admin/planning">Configure L1&ndash;L5 multipliers (Admin) &rarr;</a></div>' : '') +
            '</div>' +
          '</details>' +
          '<button class="btn" id="plCapXlsx">Excel</button>' +
        '</div>' +
      '</div>' +
      provisionalBannerHtml(d) +
      '<div class="kpis pl-kpis">' +
        '<div class="kpi" data-tip="Total active engineers in the selected scope."><div><span>Engineers</span><b>' + sum.engineers + '</b><small>active in scope</small></div><div class="kic">&#128101;</div></div>' +
        '<div class="kpi ok" data-tip="' + esc(freeKpiTip) + '"><div><span>Free resource</span><b class="pl-knum">' + r1(sum.freeFte) + '<span class="pl-kden"> / ' + sum.engineers + '</span></b><small>' + sum.freePctAvg + '% free &middot; <span class="pl-ksub">~' + r1(freeEmTot) + ' ' + uQtr + '</span></small><div class="pl-kbar"><i style="width:' + freeBarPct + '%"></i></div></div><div class="kic">&#9989;</div></div>' +
        '<div class="kpi" data-tip="Average productivity multiplier across all rated engineer-skill cells.|' + esc(multTxt) + '"><div><span>Avg multiplier</span><b>' + (sum.avgMultiplier != null ? sum.avgMultiplier.toFixed(2) + 'x' : '-') + '</b><small>L3 = 1.00x baseline</small></div><div class="kic">&#9889;</div></div>' +
        '<div class="kpi ' + (sum.criticalSkills ? 'bad' : 'ok') + '" data-tip="Skills with 0 engineers rated L3 or higher.|Watch = skills with only 1 engineer at L3+."><div><span>Critical skills</span><b>' + sum.criticalSkills + '</b><small>0 engineers L3+ (' + sum.warnSkills + ' watch)</small></div><div class="kic">&#9888;</div></div>' +
        '<div class="kpi ok" data-tip="Count of engineers who hold L4 or L5 in at least one skill."><div><span>Ready leads</span><b>' + sum.readyLeads + '</b><small>with any skill L4/L5</small></div><div class="kic">&#9733;</div></div>' +
      '</div>' +
      '<div class="card pl-mcard">' +
        '<div class="pl-mhead"><h3>Skill Capacity Matrix &mdash; ' + esc(d.period) + ' ' + allOkBadge + '</h3>' +
        '<div class="pl-bgrp">' +
          '<div class="pl-mleg"><span><i class="m-l"></i>Lead (L4&ndash;5)</span><span><i class="m-r"></i>Ready (L3)</span><span><i class="m-j"></i>Junior (L1&ndash;2)</span></div>' +
          '<span class="pl-seg soft"><button type="button" data-ccomp="0" class="' + (!plState.capCompact ? 'on' : '') + '">Detailed</button><button type="button" data-ccomp="1" class="' + (plState.capCompact ? 'on' : '') + '">Compact</button></span>' +
          '<button type="button" class="btn" id="plCapExpAll" style="padding:4px 10px;font-size:.74rem">' + (allCapExp ? 'Collapse engineers' : 'Expand engineers') + '</button>' +
        '</div></div>' +
        riskInlineHtml +
        '<div class="tblw"><table class="pl-tbl' + (plState.capCompact ? ' compact' : '') + '"><thead><tr><th class="l">Scope</th>' +
          d.skills.map(k => {
            const tc = d.total.skills[k.code];
            const hv = tc ? ((plState.showFree ? tc.freeEstEm : tc.estEm) * uMult) : 0;
            return '<th class="pl-skth" data-tf-scope="All" data-tf-skill="' + esc(k.code) + '" title="' + esc(k.name) + ' — click to open Talent Finder (all engineers)">' + esc(k.code) + '<small>' + r1(hv) + ' ' + uLbl + (plState.showFree ? ' free' : '') + '</small></th>';
          }).join('') +
        '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>' +
      '</div>' +
      (() => {
        const iconSvg = (cls, label) => '<svg class="pl-picto-ico ' + cls + '" width="16" height="20" viewBox="0 0 24 28" data-tip="' + esc(label) + '"><circle cx="12" cy="6" r="4.2"/><path d="M5 24v-6a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v6"/></svg>';
        const capIcons = 12;
        const pRows = d.skills.map(k => {
          const tc = d.total.skills[k.code];
          if (!tc) return '';
          const total = tc.l45 + tc.l3 + tc.l12;
          const items = [];
          for (let i = 0; i < tc.l45; i++) items.push(iconSvg('p-l', k.code + '|Lead (L4–L5)'));
          for (let i = 0; i < tc.l3; i++) items.push(iconSvg('p-r', k.code + '|Ready (L3)'));
          for (let i = 0; i < tc.l12; i++) items.push(iconSvg('p-j', k.code + '|Junior (L1–L2)'));
          const shown = items.slice(0, capIcons).join('');
          const extra = items.length > capIcons ? '<span class="pl-picto-more">+' + (items.length - capIcons) + '</span>' : '';
          const rCls = tc.busRisk === 'red' ? 'red' : tc.busRisk === 'amber' ? 'amb' : 'ok';
          const tip = k.name + '|Leads (L4–L5): ' + tc.l45 + '|Ready (L3): ' + tc.l3 + '|Junior (L1–L2): ' + tc.l12 + '|Click to open Talent Finder';
          return '<div class="pl-picto-row" data-tf-scope="All" data-tf-skill="' + esc(k.code) + '" data-tip="' + esc(tip) + '">' +
            '<div class="pl-picto-sk"><b>' + esc(k.code) + '</b><small>' + total + ' eng</small></div>' +
            '<div class="pl-picto-icons">' + (shown || '<span class="nv">Unstaffed</span>') + extra + '</div>' +
            '<span class="pl-bf ' + rCls + '">' + tc.l45 + 'L &middot; ' + tc.l3 + 'R &middot; ' + tc.l12 + 'J</span>' +
          '</div>';
        }).join('');
        return pRows ? '<div class="card pl-picto-card"><h3>Talent Depth Pictogram <span>Click any skill to open Talent Finder</span></h3><div class="pl-picto-grid">' + pRows + '</div><div class="pl-picto-leg"><span><i class="p-l"></i>Lead (L4&ndash;L5)</span><span><i class="p-r"></i>Ready (L3)</span><span><i class="p-j"></i>Junior (L1&ndash;L2)</span></div></div>' : '';
      })() +
      subHtml +
      helpHtml;

    $('#plPer').onchange = ev => { plState.period = ev.target.value; pageCapacity(); };
    bindQuarterControl(d.period, p => { plState.period = p; pageCapacity(); });
    if ($('#plDep')) $('#plDep').onchange = ev => { plState.dept = ev.target.value; plState.section = 'All'; pageCapacity(); };
    $('#plSec').onchange = ev => { plState.section = ev.target.value; pageCapacity(); };
    document.querySelectorAll('[data-cunit]').forEach(b => {
      b.onclick = () => { plState.capUnit = b.dataset.cunit; pageCapacity(); };
    });
    bindUnappSeg(() => pageCapacity());
    bindPlanModeSeg(() => pageCapacity());
    document.querySelectorAll('[data-pfree]').forEach(b => {
      b.onclick = () => { plState.showFree = b.dataset.pfree === '1'; pageCapacity(); };
    });
    document.querySelectorAll('[data-ccomp]').forEach(b => {
      b.onclick = () => { plState.capCompact = b.dataset.ccomp === '1'; pageCapacity(); };
    });
    document.querySelectorAll('[data-cap-exp]').forEach(td => {
      td.onclick = () => {
        const sc = td.dataset.capExp;
        if (plState.capExp.has(sc)) plState.capExp.delete(sc);
        else plState.capExp.add(sc);
        pageCapacity();
      };
    });
    const capTbl = document.querySelector('.pl-mcard .pl-tbl');
    if (capTbl) {
      let curCol = -1;
      const clearCol = () => { if (curCol >= 0) { capTbl.querySelectorAll('.col-hl').forEach(x => x.classList.remove('col-hl')); curCol = -1; } };
      capTbl.addEventListener('mouseover', ev => {
        const td = ev.target.closest('td.pl-c, td.pl-ec');
        if (!td || !capTbl.contains(td)) { clearCol(); return; }
        const ci = td.cellIndex;
        if (ci === curCol) return;
        clearCol(); curCol = ci;
        const ths = capTbl.querySelectorAll('thead tr:first-child th');
        if (ths[ci]) ths[ci].classList.add('col-hl');
        capTbl.querySelectorAll('tbody tr').forEach(tr => { if (tr.children[ci]) tr.children[ci].classList.add('col-hl'); });
      });
      capTbl.addEventListener('mouseleave', clearCol);
    }
    if ($('#plCapExpAll')) $('#plCapExpAll').onclick = () => {
      if (allCapExp) plState.capExp.clear();
      else d.matrix.forEach(g => plState.capExp.add(g.scope));
      pageCapacity();
    };
    $('#plCapXlsx').onclick = () => {
      const mRows = [['Scope', 'Headcount', 'Free FTE', 'Est EM/qtr', 'Free Est EM/qtr', 'Ready Skills', 'Leads', 'Team Status'].concat(d.skills.flatMap(k => [k.code + ' Eff HC', k.code + ' Free Eff HC', k.code + ' Est EM', k.code + ' Free Est EM', k.code + ' Net Est EM', k.code + ' Ready (L3+) EM', k.code + ' L4-5', k.code + ' L3', k.code + ' L1-2', k.code + ' Readiness', k.code + ' Risk']))];
      const pushRow = g => mRows.push([g.scope, g.count, r2(g.freeFte), r2(g.estEmQtr || 0), r2(g.freeEstEmQtr || 0), g.readySkills || 0, g.leads || 0, (teamStMap[g.teamStatus] || ['', ''])[1]].concat(d.skills.flatMap(k => {
        const c = g.skills[k.code];
        return [c.effHc, c.freeEffHc, c.estEm != null ? c.estEm : r2(c.effHc * 3), c.freeEstEm != null ? c.freeEstEm : r2(c.freeEffHc * 3), c.netEstEm != null ? c.netEstEm : r2(c.effHc * 3), c.readyEstEm != null ? c.readyEstEm : 0, c.l45, c.l3, c.l12, (rdyLabelMap[c.readiness] || ['', ''])[1], riskLabel(c.busRisk)];
      })));
      d.matrix.forEach(pushRow); pushRow(d.total);
      const eRows = [['Code', 'Name', 'Department', 'Section', 'Exp (yrs)', 'Skill Year', 'Readiness', 'Avg Mult', 'Est EM/qtr', 'Free Est EM/qtr', 'Actual Alloc %', 'Saved Plan %', 'Allocated %', 'Free %'].concat(d.skills.flatMap(k => [k.code + ' Lv', k.code + ' Est EM', k.code + ' Free Est EM']))];
      d.engineers.forEach(e => eRows.push([
        e.code, e.name, e.department, e.section, e.exp == null ? '' : e.exp, e.skillYear || '',
        (engRdyMap[e.readiness] || ['', ''])[1], e.avgMult != null ? e.avgMult : '', e.estEmQtr != null ? e.estEmQtr : '', e.freeEstEmQtr != null ? e.freeEstEmQtr : '',
        e.actualAllocPct != null ? e.actualAllocPct : e.allocPct, e.planAllocPct || 0, e.allocPct, e.freePct,
      ].concat(d.skills.flatMap(k => {
        const lv = e.skills[k.code];
        const se = e.skillEm && e.skillEm[k.code];
        return [lv == null ? '' : lv, se ? se.estEm : '', se ? se.freeEstEm : ''];
      }))));
      dlBlob(XL.blobSheets([
        { name: 'Capacity Matrix', title: 'Skill Capacity, Est. EM & Readiness (' + d.period + ')', subtitle: 'Data: ' + dataSrcLabel() + '  |  Exported ' + new Date().toLocaleString() + '  |  ' + d.summary.engineers + ' engineers  |  ' + r1(d.summary.freeFte) + ' free FTE  |  ~' + r1(d.summary.freeEstEmQtr || 0) + ' free EM/qtr', rows: mRows },
        { name: 'Engineers', title: 'Engineers Skill, Est. EM & Availability (' + d.period + ')', subtitle: 'Data: ' + dataSrcLabel() + '  |  L1-L5 levels and per-skill quarterly Est. EM (Skill Year shown per engineer)', rows: eRows },
      ]), 'capacity_' + d.period + '.xlsx');
    };

    document.querySelectorAll('[data-tf-skill]').forEach(td => {
      td.onclick = () => {
        const sc = td.dataset.tfScope, sk = td.dataset.tfSkill;
        const cell = sc === 'All' ? d.total.skills[sk] : ((d.matrix.find(m => m.scope === sc) || { skills: {} }).skills[sk]);
        const sumStrip = cell
          ? '<div class="pl-tsum">' +
              '<span>Est. ' + uLbl + ': <b>' + r1((cell.estEm || 0) * uMult) + '</b></span>' +
              '<span>Free: <b>' + r1((cell.freeEstEm || 0) * uMult) + '</b></span>' +
              '<span>Net: <b>' + r1((cell.netEstEm || 0) * uMult) + '</b></span>' +
              '<span>Ready (L3+): <b>' + r1((cell.readyEstEm || 0) * uMult) + '</b></span>' +
              '<span><b>' + cell.l45 + 'L</b> &middot; <b>' + cell.l3 + 'R</b> &middot; <b>' + cell.l12 + 'J</b></span>' +
              (d.canManage ? '<button type="button" class="btn pri" id="tfPlanSkill" style="margin-left:auto;padding:4px 11px;font-size:.75rem">Plan this skill &rarr;</button>' : '') +
            '</div>'
          : '';
        const avCols = ['#2563eb', '#0891b2', '#7c3aed', '#059669', '#d97706', '#e11d48'];
        const initials = nm => String(nm || '?').trim().split(/\s+/).map(p => p[0]).slice(0, 2).join('').toUpperCase();
        const avCol = nm => { let h = 0; const s = String(nm || ''); for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return avCols[Math.abs(h) % avCols.length]; };
        const list = d.engineers.filter(e => {
          const eSc = e.department === 'Default' ? e.section : e.department + '/' + e.section;
          return sc === 'All' || eSc === sc;
        }).sort((a, b) => (b.skills[sk] || 0) - (a.skills[sk] || 0) || b.freePct - a.freePct);
        const tfBar = '<div class="pl-tfbar">' +
          '<div class="pl-tfflt">' +
            '<button type="button" class="on" data-tff="all">All (' + list.length + ')</button>' +
            '<button type="button" data-tff="lead">Leads (L4&ndash;5)</button>' +
            '<button type="button" data-tff="ready">Ready (L3)</button>' +
            '<button type="button" data-tff="jr">Junior (L1&ndash;2)</button>' +
            '<button type="button" data-tff="free">Free &gt; 0%</button>' +
          '</div>' +
          '<input type="search" id="tfSearch" placeholder="Search engineer..." aria-label="Search engineer"/>' +
        '</div>';
        const rows = list.map(e => {
          const lv = e.skills[sk];
          const g = e.goals && e.goals[sk];
          const mi = lv != null ? (multInfoByLv[lv] || { mult: 0.35, mentor_need: 0.25, mentor_cap: 0 }) : null;
          const eTot = mi ? (mi.mult * 3 * uMult) : 0;
          const eFree = eTot * ((e.freePct || 0) / 100);
          const mentorNote = !mi ? '' : lv >= 4 ? ('Cap ' + mi.mentor_cap + ' jr') : lv <= 2 ? ('-' + r2(mi.mentor_need * 3 * uMult) + ' ' + uLbl + ' mentor') : '';
          const roleKey = lv >= 4 ? 'lead' : lv === 3 ? 'ready' : (lv != null && lv <= 2 ? 'jr' : 'none');
          const tag = lv >= 4
            ? '<span class="pl-rfit rf-lead">Lead</span>'
            : lv === 3
              ? '<span class="pl-rfit rf-ready">Ready</span>'
              : (lv != null && lv <= 2 && g > lv
                ? '<span class="pl-rfit rf-grow">Growth &rarr; L' + g + '</span>'
                : (lv != null && lv <= 2 ? '<span class="pl-rfit rf-jr">Junior</span>' : '<span class="nv">-</span>'));
          const fp = Math.max(0, Math.min(100, e.freePct || 0));
          const pTone = fp >= 60 ? 'hi' : fp >= 25 ? 'mid' : 'lo';
          const eActPct = e.actualAllocPct != null ? e.actualAllocPct : e.allocPct;
          const ePlPct = e.planAllocPct || 0;
          const freeSub = ePlPct > 0 ? ('<div class="pl-tfsub">' + (eActPct > 0 ? eActPct + '% act + ' : '') + ePlPct + '% plan</div>') : '';
          const lvHtml = lv != null
            ? '<span class="ldm-badge l' + lv + '">L' + lv + '</span> <small class="nv">' + mi.mult.toFixed(2) + 'x</small>' + (e.skillYear && e.skillYear !== d.year ? ' <small class="nv">(' + e.skillYear + ')</small>' : '')
            : '<span class="nv">-</span>';
          const q = (e.name + ' ' + e.code + ' ' + e.section).toLowerCase();
          return '<tr data-role="' + roleKey + '" data-free="' + fp + '" data-q="' + esc(q) + '">' +
            '<td class="l"><div class="pl-engcell"><span class="pl-av" style="background:' + avCol(e.name) + '">' + esc(initials(e.name)) + '</span><div><b>' + esc(e.name) + '</b> ' + srcBadge(e.skillSource) + '<div class="pl-tfsub">' + esc(e.code) + ' &middot; ' + esc(e.section) + '</div></div></div></td>' +
            '<td>' + lvHtml + '</td>' +
            '<td>' + (g != null ? 'L' + g : '<span class="nv">-</span>') + '</td>' +
            '<td><div class="prg ' + pTone + '"><b class="pctn">' + fp + '%</b><div class="pb"><i style="width:' + fp + '%"></i></div></div>' + freeSub + '</td>' +
            '<td>' + (lv != null ? ('<b>' + r1(eFree) + '</b> <small class="nv">/ ' + r1(eTot) + '</small>' + (mentorNote ? '<div class="pl-tfsub">' + esc(mentorNote) + '</div>' : '')) : '<span class="nv">-</span>') + '</td>' +
            '<td>' + tag + '</td></tr>';
        }).join('');
        mDialog({
          title: 'Talent Finder — ' + sk + ' (' + sc + ')',
          text: 'Period ' + d.period + ' · sorted by approved skill level, then free capacity.',
          html: sumStrip + tfBar + '<div class="tblw" style="max-height:50vh"><table id="tfTbl"><thead><tr><th class="l">Engineer</th><th>Level</th><th>Goal</th><th>Availability</th><th>Est. ' + uLbl + ' (free / tot)</th><th>Role fit</th></tr></thead><tbody>' + (rows || '<tr><td colspan="6" class="nv">No engineers</td></tr>') + '</tbody></table></div>',
          ok: 'Close',
          onOpen: ov => {
            let curFilter = 'all';
            const applyTfFilter = () => {
              const q = ((ov.querySelector('#tfSearch') || {}).value || '').trim().toLowerCase();
              ov.querySelectorAll('#tfTbl tbody tr[data-role]').forEach(tr => {
                const role = tr.dataset.role;
                const free = Number(tr.dataset.free || 0);
                const hay = tr.dataset.q || '';
                const okF = curFilter === 'all' ? true : curFilter === 'free' ? free > 0 : role === curFilter;
                const okQ = !q || hay.includes(q);
                tr.style.display = (okF && okQ) ? '' : 'none';
              });
            };
            ov.querySelectorAll('[data-tff]').forEach(btn => {
              btn.onclick = () => {
                curFilter = btn.dataset.tff;
                ov.querySelectorAll('[data-tff]').forEach(b => b.classList.toggle('on', b === btn));
                applyTfFilter();
              };
            });
            const sInp = ov.querySelector('#tfSearch');
            if (sInp) sInp.oninput = applyTfFilter;
            const pb = ov.querySelector('#tfPlanSkill');
            if (!pb) return;
            pb.onclick = () => {
              const rowObj = sc !== 'All' ? d.matrix.find(m => m.scope === sc) : null;
              let dept = rowObj ? rowObj.department : 'All';
              let sec = rowObj ? rowObj.section : 'All';
              if (d.myDept) dept = d.myDept;
              if (d.mySection) sec = d.mySection;
              plState.est = {
                id: null, name: '', subproject: '', scenario: 'Baseline',
                department: dept, section: sec, period: d.period,
                durationMonths: 3, unit: capUnit === 'EW' ? 'EW' : 'EM', status: 'Draft',
                notes: '', generalLeadId: null, generalLead: null,
                demands: [{ skillCode: sk, effortEm: 3, minLeadLevel: cell && cell.l45 > 0 ? 4 : 3 }],
                roster: [], canEdit: d.canManage,
              };
              plState.estId = null;
              ov.remove();
              location.hash = '#planning/estimator';
              note('Started draft for ' + sk + ' in Project Estimator', true);
            };
          },
        });
      };
    });
  }

  // ---------- TAB 2: PROJECT ESTIMATOR ----------
  function blankDraft(d) {
    const firstSkill = d.skills && d.skills[0] ? d.skills[0].code : '';
    return {
      id: null, name: '', subproject: '', scenario: 'Baseline',
      department: d.myDept || 'All', section: d.mySection || 'All',
      period: plState.period || d.period, startMonth: 1, startPart: 'B', visibility: 'public', durationMonths: 6, unit: 'EM', status: 'Draft',
      notes: '', generalLeadId: null, generalLead: null,
      demands: firstSkill ? [{ skillCode: firstSkill, effortEm: 6, minLeadLevel: 4 }] : [],
      roster: [], canEdit: d.canManage,
    };
  }

  async function pageEstimator() {
    const qs = new URLSearchParams();
    if (plState.period) qs.set('period', plState.period);
    if (plState.includeUnapproved) qs.set('unapproved', '1');
    const d = await api('/api/planning/projects' + (qs.toString() ? '?' + qs.toString() : ''));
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

      const curOtherLoads = computeCrossPlanLoads(d.projects, dr, d.engineers, plState.otherPlansMode);
      const drPlanByEmp = new Map();
      dr.roster.forEach(r => { const eid = Number(r.employeeId); drPlanByEmp.set(eid, (drPlanByEmp.get(eid) || 0) + (Number(r.allocPct) || 0)); });
      const scopePool = d.engineers.filter(e => {
        if (dr.department && dr.department !== 'All' && e.department !== dr.department) return false;
        if (dr.section && dr.section !== 'All' && e.section !== dr.section) return false;
        return true;
      });
      const glRecs = recommendGeneralLeadsLocal(dr.demands, scopePool.map(e => ({ ...e, freePct: Math.max(0, e.freePct - ((curOtherLoads.get(e.id) || {}).otherPlanPct || 0)) })));
      const curGl = dr.generalLeadId != null ? d.engineers.find(e => e.id === Number(dr.generalLeadId)) || dr.generalLead : null;
      const glOpts = scopePool.slice().sort((a, b) => a.name.localeCompare(b.name))
        .map(e => {
          const ef = Math.max(0, e.freePct - ((curOtherLoads.get(e.id) || {}).otherPlanPct || 0));
          return '<option value="' + e.id + '"' + (Number(dr.generalLeadId) === e.id ? ' selected' : '') + '>' + esc(e.name) + ' (' + esc(e.section) + ' &middot; ' + ef + '% free)</option>';
        }).join('');
      const glChips = glRecs.length
        ? '<div class="pl-glbox"><span class="nv">Suggested general leads:</span>' + glRecs.map(g =>
            '<button type="button" class="pl-glchip' + (Number(dr.generalLeadId) === g.employeeId ? ' on' : '') + '" data-glpick="' + g.employeeId + '"' + (editable ? '' : ' disabled') + ' data-tip="' + esc(g.name + ' (score ' + g.score + ')|' + g.reason + '|Click to set as General Lead') + '">' +
            esc(g.name) + ' <small>' + esc(g.reason) + '</small></button>'
          ).join('') + '</div>'
        : '';

      const projOpts = d.projects.map(p =>
        '<option value="' + p.id + '"' + (p.id === dr.id ? ' selected' : '') + '>' + esc(projLabel(p)) + ' [' + esc(p.scenario) + '] (' + esc(startLabel(p.period, p.startMonth, p.startPart)) + (isPriv(p) ? ' · Private' : '') + ')</option>'
      ).join('');

      const hasDraftRow = !dr.id && (dr.roster.length > 0 || dr.generalLeadId != null);
      const savedView = plState.savedView === 'roadmap' ? 'roadmap' : 'table';
      const draftRowHtml = hasDraftRow
        ? (() => {
            const isExp = plState.expPlans.has('__draft__');
            const tot = r2((ev.totalEm || 0) * uFactor);
            return '<tr class="go sec' + (isExp ? ' exp' : '') + '" data-prow="__draft__" title="Click to expand/collapse consolidated team">' +
              '<td class="l"><span class="pl-chev">' + (isExp ? '&#9662;' : '&#9656;') + '</span><b>' + esc(dr.name || '(Unsaved draft)') + '</b></td>' +
              '<td class="l">' + esc(dr.scenario || 'Baseline') + '</td>' +
              '<td>' + esc(startLabel(dr.period, dr.startMonth, dr.startPart)) + '</td>' +
              '<td><span class="pl-risk r-gry">Unsaved</span></td>' +
              '<td>' + visBadgeHtml({ ...dr, isDraft: true }, false) + '</td>' +
              '<td>' + ownerPillHtml(dr) + '</td>' +
              '<td class="l">' + esc(curGl ? curGl.name : 'Unassigned') + '</td>' +
              '<td>' + tot + ' ' + uLabel + '</td>' +
              '<td>' + dr.durationMonths + 'm / ' + (ev.estMonths != null ? r1(ev.estMonths) + 'm' : 'Unstaffed') + '</td>' +
              '<td>' + ev.headcount + '</td>' +
              '<td>' + ev.growthHits + '</td>' +
              '<td>' + riskBadge(ev.overallRisk) + '</td>' +
              '<td class="l"><span class="pl-curbadge">Editing</span></td></tr>' +
              (isExp ? '<tr class="pl-exprow"><td colspan="13">' + renderConsolidatedTeamTable(dr, ev, d.engineers, { editable, isCurrent: true, canOpen: false, otherLoads: curOtherLoads, canSync: false }) + '</td></tr>' : '');
          })()
        : '';

      const closedCnt = d.projects.filter(p => p.status === 'Closed' || p.status === 'Archived').length;
      const ownerMap = new Map();
      d.projects.forEach(p => {
        const em = ownerEmail(p).toLowerCase();
        if (em && !ownerMap.has(em)) ownerMap.set(em, ownerName(p));
      });
      const ownerOpts = [...ownerMap.entries()].sort((a, b) => a[1].localeCompare(b[1]));
      const ownerSelHtml = '<select id="plOwnFlt" class="pl-rmst" title="Filter saved plans by plan owner (estimator)">' +
        '<option value="all"' + (plState.ownerFilter === 'all' ? ' selected' : '') + '>All owners</option>' +
        '<option value="mine"' + (plState.ownerFilter === 'mine' ? ' selected' : '') + '>My plans</option>' +
        ownerOpts.map(([em, nm]) => '<option value="' + esc(em) + '"' + (plState.ownerFilter === em ? ' selected' : '') + '>' + esc(nm) + '</option>').join('') +
      '</select>';
      const savedToggleHtml = '<span class="pl-shead-r">' +
        ownerSelHtml +
        (savedView === 'table'
          ? '<span class="pl-seg soft" title="Filter saved plans in table view">' +
              '<button type="button" data-sflt="active_draft" class="' + (plState.savedFilter === 'active_draft' ? 'on' : '') + '">Active + Draft</button>' +
              '<button type="button" data-sflt="all" class="' + (plState.savedFilter === 'all' ? 'on' : '') + '">All' + (closedCnt ? ' (+' + closedCnt + ')' : '') + '</button>' +
            '</span>'
          : '') +
        '<span class="pl-seg soft">' +
          '<button type="button" data-sview="table" class="' + (savedView === 'table' ? 'on' : '') + '">Table</button>' +
          '<button type="button" data-sview="roadmap" class="' + (savedView === 'roadmap' ? 'on' : '') + '">Roadmap</button>' +
        '</span>' +
      '</span>';

      let savedBodyHtml = '';
      let estRm = null;
      if (!(d.projects.length || hasDraftRow)) {
        savedBodyHtml = '<p class="lead" style="margin:8px 0 0">No saved plans yet. Fill in your project below and click <b>Save plan</b> to store it and compare scenarios side by side.</p>';
      } else if (savedView === 'roadmap') {
        const liveList = d.projects.map(p => p.id === dr.id
          ? { ...p, ...dr, id: p.id, name: dr.name || p.name, subproject: dr.subproject != null ? dr.subproject : (p.subproject || ''), scenario: dr.scenario || p.scenario, eval: ev, generalLead: curGl || null }
          : p);
        if (hasDraftRow) liveList.unshift({ ...dr, id: '__draft__', name: dr.name || '(Unsaved draft)', subproject: dr.subproject || '', scenario: dr.scenario || 'Baseline', status: 'Draft', eval: ev, generalLead: curGl || null, isDraft: true });
        const rmList = liveList.filter(p => {
          if (p.isDraft || p.id === dr.id) return true;
          if (!matchesOwnerFlt(p)) return false;
          if (plState.rmStatus === 'active' && p.status !== 'Active') return false;
          if (plState.rmStatus === 'active_draft' && p.status !== 'Active' && p.status !== 'Draft') return false;
          return true;
        });
        const startP = plState.rmStart || rmList.map(p => p.period).filter(Boolean).sort()[0] || d.period;
        estRm = computeRoadmapData(rmList, d.engineers, startP, plState.rmQuarters || 6);
        const rmConf = estRm.summary.conflictEngQtrs;
        const engLoadTableHtml = estRm.engRows.length
          ? '<div class="tblw" style="margin-top:8px"><table class="pl-rmtbl"><thead><tr><th class="l pl-rmproj">Engineer</th>' +
              estRm.quarters.map(q => '<th class="pl-rmqth">' + esc(q) + '</th>').join('') +
            '</tr></thead><tbody>' +
            estRm.engRows.map(er => {
              const e = er.employee;
              return '<tr><td class="l pl-rmproj">' + plEngAv(e.name) + '<b>' + esc(e.name) + '</b> <small class="nv">(' + esc(e.code) + ' &middot; ' + esc(e.section) + ')</small>' +
                (er.isConflict ? ' <span class="pl-bf red">Overbooked</span>' : '') +
                '<div class="pl-rmpsub"><small class="nv">Peak load: ' + er.peakPct + '%</small></div></td>' +
                er.cells.map(c => {
                  if (!c.totalPct) return '<td class="pl-rmcell nv">-</td>';
                  const pCls = c.totalPct > 100 ? 'r-red' : c.totalPct >= 80 ? 'r-amb' : 'r-ok';
                  const chips = c.items.map(it => '<div class="pl-rmpchip" title="' + esc(it.name + ' (' + it.scenario + '): ' + it.pct + '%') + '"><span>' + esc(it.name) + '</span><b>' + it.pct + '%</b></div>').join('');
                  return '<td class="pl-rmcell' + (c.totalPct > 100 ? ' over' : '') + '"><span class="pl-risk ' + pCls + '">' + c.totalPct + '%</span>' + chips + '</td>';
                }).join('') + '</tr>';
            }).join('') +
            '</tbody></table></div>'
          : '<p class="nv" style="margin:6px 0 0">No engineers assigned to projects in this filter yet.</p>';
        savedBodyHtml = '<div style="margin-top:10px">' +
          '<div class="pl-rmmini">' +
            '<div class="pl-bgrp">' +
              '<span class="pl-qctl">' +
                '<button type="button" class="btn pl-qbtn" data-rmpan="-1" title="Shift timeline earlier">&#9664;</button>' +
                '<span class="pl-rmwin">' + esc(estRm.quarters[0]) + ' &ndash; ' + esc(estRm.quarters[estRm.quarters.length - 1]) + '</span>' +
                '<button type="button" class="btn pl-qbtn" data-rmpan="1" title="Shift timeline later">&#9654;</button>' +
                '<button type="button" class="btn pl-qbtn" id="rmFit" title="Jump to earliest project">Fit</button>' +
              '</span>' +
              '<span class="pl-seg soft">' +
                [4, 6, 8].map(n => '<button type="button" data-rmspan="' + n + '" class="' + (estRm.quarters.length === n ? 'on' : '') + '">' + n + 'Q</button>').join('') +
              '</span>' +
              '<select id="rmSt" class="pl-rmst">' +
                '<option value="active_draft"' + (plState.rmStatus === 'active_draft' ? ' selected' : '') + '>Active + Draft</option>' +
                '<option value="active"' + (plState.rmStatus === 'active' ? ' selected' : '') + '>Active only</option>' +
                '<option value="all"' + (plState.rmStatus === 'all' ? ' selected' : '') + '>All (incl. Closed/Archived)</option>' +
              '</select>' +
            '</div>' +
            '<div class="pl-bgrp">' +
              '<span class="pl-rmstat">' + estRm.summary.count + ' plan' + (estRm.summary.count === 1 ? '' : 's') + '</span>' +
              '<span class="pl-rmstat">Peak <b>' + estRm.summary.peakFte.toFixed(1) + '</b> / ' + d.engineers.length + ' FTE</span>' +
              (rmConf > 0
                ? '<span class="pl-risk r-red">' + rmConf + ' conflict' + (rmConf === 1 ? '' : 's') + ' (&gt;100%)</span>'
                : '<span class="pl-risk r-ok">0 conflicts</span>') +
              '<button type="button" class="btn pl-qbtn" id="rmXlsx">Roadmap Excel</button>' +
              '<button type="button" class="btn pl-qbtn" id="rmPrint">Roadmap PDF</button>' +
            '</div>' +
          '</div>' +
          renderRoadmapGantt(estRm, d.engineers, {
            expSet: plState.expPlans,
            curId: dr.id != null ? dr.id : (hasDraftRow ? '__draft__' : null),
            curEditable: editable,
            unitFactor: uFactor,
            unitLabel: uLabel,
            totalHc: d.engineers.length,
          rmProjects: rmList,
            canAddSub: d.canManage,
          }) +
          roadmapLegendHtml() +
          '<details class="pl-resload"' + (rmConf > 0 ? ' open' : '') + '>' +
            '<summary><span>Resource Load by Engineer <small class="nv">(' + estRm.engRows.length + ' assigned &middot; summed across overlapping plans)</small></span>' +
              (rmConf > 0 ? '<span class="pl-risk r-red">' + estRm.summary.conflictEngCount + ' overbooked</span>' : '<span class="pl-risk r-ok">No overbooking</span>') +
            '</summary>' +
            engLoadTableHtml +
          '</details>' +
        '</div>';
      } else {
        const allForHier = [];
        if (hasDraftRow) allForHier.push({ ...dr, id: '__draft__', name: dr.name || '(Unsaved draft)', subproject: dr.subproject || '', status: 'Unsaved', eval: ev, generalLead: curGl || null, isDraft: true });
        const visProjects = d.projects.filter(p => {
          if (p.id === dr.id) return true;
          if (!matchesOwnerFlt(p)) return false;
          if (plState.savedFilter === 'active_draft' && (p.status === 'Closed' || p.status === 'Archived')) return false;
          return true;
        });
        visProjects.forEach(p => {
          const isCur = p.id === dr.id;
          allForHier.push(isCur
            ? { ...p, ...dr, id: p.id, name: dr.name || p.name, subproject: dr.subproject != null ? dr.subproject : (p.subproject || ''), eval: ev, generalLead: curGl || null }
            : p);
        });
        const hier = resolveHierarchy(allForHier);
        const grpMap = new Map();
        allForHier.forEach(p => {
          const h = hier.get(p.id) || { parentName: p.name || '(Unsaved draft)', subLabel: p.subproject || '', inferred: false };
          const gk = h.parentName.toLowerCase();
          if (!grpMap.has(gk)) grpMap.set(gk, { key: gk, parentName: h.parentName, items: [] });
          grpMap.get(gk).items.push({ p, h });
        });
        const rnk = x => (x === 'red' ? 2 : x === 'amber' ? 1 : 0);
        const stBadgeCls = s => (s === 'Active' ? 'r-ok' : s === 'Closed' ? 'r-blu' : s === 'Archived' ? 'r-gry' : 'r-amb');
        const renderItemRow = (p, h, indented) => {
          const isDraft = !!p.isDraft;
          const isCur = isDraft || p.id === dr.id;
          const isExp = plState.expPlans.has(p.id);
          const ef = p.eval || { totalEm: 0, headcount: 0, growthHits: 0, overallRisk: 'ok', estMonths: null };
          const tot = r2((ef.totalEm || 0) * uFactor);
          const canEd = !isDraft && p.canEdit !== false && d.canManage;
          const glName = p.generalLead ? p.generalLead.name : 'Unassigned';
          const dispName = indented
            ? '<span class="pl-subind">&#8627;</span><b>' + esc(h.subLabel || '(Main)') + '</b>'
            : '<b>' + esc(p.name || '(Unsaved draft)') + '</b>';
          const stCls = isDraft ? 'r-gry' : stBadgeCls(p.status);
          const stCell = canEd
            ? '<select class="pl-stsel st-' + esc(String(p.status || 'Draft').toLowerCase()) + '" data-pstat="' + p.id + '" data-prev="' + esc(p.status) + '" title="Change project status (Closed/Archived flush resources &amp; keep history)">' +
                ['Draft', 'Active', 'Closed', 'Archived'].map(s => '<option value="' + s + '"' + (s === p.status ? ' selected' : '') + '>' + s + '</option>').join('') +
              '</select>'
            : '<span class="pl-risk ' + stCls + '">' + esc(isDraft ? 'Unsaved' : p.status) + '</span>';
          const isOpenSt = p.status === 'Active' || p.status === 'Draft';
          const acts = isDraft
            ? '<span class="pl-curbadge">Editing</span>'
            : (isCur ? '<span class="pl-curbadge">Editing</span>' : '<button class="btn" data-pload="' + p.id + '">Open</button>') +
              (d.canManage && !indented ? '<button class="btn" data-add-sub="' + esc(h.parentName) + '" title="Add sub-project under ' + esc(h.parentName) + '">+ Sub</button>' : '') +
              (canEd && isOpenSt ? '<button class="btn" data-pclose="' + p.id + '" title="Close project and optionally flush its synced Allocations">Close</button>' : '') +
              (canEd && !isOpenSt ? '<button class="btn" data-preopen="' + p.id + '" title="Reopen project to Active">Reopen</button>' : '') +
              (d.canManage ? '<button class="btn" data-pclone="' + p.id + '">Clone</button>' : '') +
              '<button class="btn" data-pxlsx="' + p.id + '">Excel</button>' +
              (canEd ? '<button class="btn" data-pdel="' + p.id + '">Delete</button>' : '');
          const rowHtml = '<tr class="go' + (isCur ? ' sec' : '') + (isExp ? ' exp' : '') + '" data-prow="' + p.id + '" title="Click to expand/collapse consolidated team"><td class="l"><span class="pl-chev">' + (isExp ? '&#9662;' : '&#9656;') + '</span>' + dispName + '</td><td class="l">' + esc(p.scenario || 'Baseline') + '</td><td>' + esc(startLabel(p.period, p.startMonth, p.startPart)) + '</td><td>' + stCell + '</td><td>' + visBadgeHtml(p, canEd) + '</td><td>' + ownerPillHtml(p) + '</td><td class="l">' + esc(glName) + '</td><td>' + tot + ' ' + uLabel + '</td><td>' + p.durationMonths + 'm / ' + (ef.estMonths != null ? r1(ef.estMonths) + 'm' : 'Unstaffed') + '</td><td>' + ef.headcount + '</td><td>' + ef.growthHits + '</td><td>' + riskBadge(ef.overallRisk) + '</td><td class="l">' + acts + '</td></tr>';
          if (!isExp) return rowHtml;
          const expBody = isCur
            ? renderConsolidatedTeamTable(dr, ev, d.engineers, { editable, isCurrent: true, canOpen: false, otherLoads: curOtherLoads, canSync: !isDraft && d.canManage && p.canEdit !== false })
            : renderConsolidatedTeamTable(p, p.eval, d.engineers, { editable: false, isCurrent: false, canOpen: true, otherLoads: computeCrossPlanLoads(d.projects, p, d.engineers, plState.otherPlansMode), canSync: !isDraft && d.canManage && p.canEdit !== false });
          return rowHtml + '<tr class="pl-exprow"><td colspan="13">' + expBody + '</td></tr>';
        };
        const tRows = [];
        for (const g of grpMap.values()) {
          const isMulti = g.items.length > 1 || g.items.some(x => x.h.subLabel);
          if (!isMulti) {
            tRows.push(renderItemRow(g.items[0].p, g.items[0].h, false));
          } else {
            const totEm = r2(g.items.reduce((s, x) => s + ((x.p.eval && x.p.eval.totalEm) || 0), 0) * uFactor);
            const totGr = g.items.reduce((s, x) => s + ((x.p.eval && x.p.eval.growthHits) || 0), 0);
            const empSet = new Set();
            g.items.forEach(x => (x.p.roster || []).forEach(r => empSet.add(Number(r.employeeId))));
            const pers = g.items.map(x => x.p.period).filter(Boolean).sort();
            const spanTxt = pers.length > 1 && pers[0] !== pers[pers.length - 1] ? (pers[0] + ' \u2013 ' + pers[pers.length - 1]) : (pers[0] || '');
            let worst = 'ok';
            g.items.forEach(x => { const rk = (x.p.eval && x.p.eval.overallRisk) || 'ok'; if (rnk(rk) > rnk(worst)) worst = rk; });
            const collapsed = plState.rmCollapsedGrp.has(g.key);
            const openIds = g.items.filter(x => !x.p.isDraft && x.p.canEdit !== false && (x.p.status === 'Active' || x.p.status === 'Draft')).map(x => x.p.id);
            const gOwners = [...new Set(g.items.map(x => ownerName(x.p)).filter(Boolean))];
            const gOwnCell = gOwners.length === 1 ? ownerPillHtml(g.items[0].p) : (gOwners.length > 1 ? '<span class="pl-ownpill" data-tip="' + esc('Owners|' + gOwners.join('|')) + '">' + gOwners.length + ' owners</span>' : '<span class="nv">-</span>');
            tRows.push('<tr class="pl-pgrp" data-rm-grp="' + esc(g.key) + '">' +
              '<td class="l" colspan="2"><span class="pl-chev">' + (collapsed ? '&#9656;' : '&#9662;') + '</span><b>' + esc(g.parentName) + '</b> <span class="pl-subcnt">' + g.items.length + ' sub-project' + (g.items.length === 1 ? '' : 's') + '</span></td>' +
              '<td>' + esc(spanTxt) + '</td><td class="nv">Rollup</td><td class="nv">-</td><td>' + gOwnCell + '</td><td class="nv">-</td>' +
              '<td><b>' + totEm + ' ' + uLabel + '</b></td><td class="nv">-</td><td><b>' + empSet.size + '</b></td><td>' + totGr + '</td><td>' + riskBadge(worst) + '</td>' +
              '<td class="l">' + (d.canManage ? '<button type="button" class="btn pl-addsub" data-add-sub="' + esc(g.parentName) + '">+ Sub-project</button>' + (openIds.length ? ' <button type="button" class="btn pl-addsub" data-pclose-grp="' + openIds.join(',') + '" data-pclose-name="' + esc(g.parentName) + '" title="Close all open sub-projects under ' + esc(g.parentName) + '">Close all</button>' : '') : '') + '</td></tr>');
            if (!collapsed) g.items.forEach(x => tRows.push(renderItemRow(x.p, x.h, true)));
          }
        }
        savedBodyHtml = '<div class="tblw"><table class="pl-cmp"><thead><tr><th class="l">Project / Sub-project</th><th class="l">Scenario</th><th>Start</th><th>Status</th><th>Visibility</th><th>Owner</th><th class="l">General Lead</th><th>Effort</th><th>Target / Est.</th><th>HC</th><th>Growth</th><th>Risk</th><th class="l">Actions</th></tr></thead><tbody>' +
          tRows.join('') + '</tbody></table></div>';
      }

      const savedHtml = '<details class="card pl-saved" open><summary><span>Saved plans (' + d.projects.length + ')</span>' + savedToggleHtml + '</summary>' + savedBodyHtml + '</details>';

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
      const candQ = (plState.candQ || '').trim().toLowerCase();
      const candHtml = activeSkills.map(sk => {
        const assignedIds = new Set(dr.roster.filter(r => r.skillCode === sk && r.allocPct > 0).map(r => Number(r.employeeId)));
        // Include scope pool + any manually added engineer from outside the default section
        const poolMap = new Map(scopePool.map(e => [e.id, e]));
        d.engineers.forEach(e => { if (assignedIds.has(e.id) && !poolMap.has(e.id)) poolMap.set(e.id, e); });
        const list = [...poolMap.values()].filter(e => {
          if (plState.candOnlyAssigned && !assignedIds.has(e.id)) return false;
          if (candQ && !((e.name || '').toLowerCase().includes(candQ) || (e.code || '').toLowerCase().includes(candQ) || (e.section || '').toLowerCase().includes(candQ))) return false;
          return true;
        }).sort((a, b) => (assignedIds.has(b.id) ? 1 : 0) - (assignedIds.has(a.id) ? 1 : 0) || (b.skills[sk] || 0) - (a.skills[sk] || 0) || b.freePct - a.freePct);
        return '<div class="pl-skgrp"><b>' + esc(sk) + ' <small class="nv">(' + assignedIds.size + ' assigned / ' + list.length + ' shown)</small></b><div class="pl-cands">' +
          (list.length ? list.map(e => {
            const cur = rosByKey.get(e.id + '|' + sk) || 0;
            const lv = e.skills[sk];
            const g = e.goals && e.goals[sk];
            const tag = lv >= 4 ? '<span class="pl-risk r-ok">L' + lv + ' Lead</span>'
              : lv === 3 ? '<span class="pl-risk r-blu">L3 Ready</span>'
              : (lv != null && lv <= 2 && g > lv ? '<span class="pl-risk r-amb">L' + lv + '&rarr;L' + g + ' Growth</span>'
              : '<span class="pl-risk r-gry">' + (lv != null ? 'L' + lv : '-') + '</span>');
            const ol = curOtherLoads.get(e.id);
            const otherPct = ol ? ol.otherPlanPct : 0;
            const effFree = Math.max(0, e.freePct - otherPct);
            const projTot = (e.allocPct || 0) + otherPct + (drPlanByEmp.get(e.id) || 0);
            const opTip = otherPct > 0
              ? e.name + ' — overlapping saved plans|' + ol.items.map(x => x.label + ' (' + x.status + ', ' + x.period + '): ' + x.pct + '%').join('|') + '|Total incl. current plan: ' + projTot + '%'
              : '';
            const firstLbl = ol && ol.items[0] ? ol.items[0].label : '';
            const busy = projTot > 100
              ? ' <small class="bad"' + (opTip ? ' data-tip="' + esc(opTip) + '"' : '') + '>Overbooked (' + projTot + '% total)</small>'
              : otherPct > 0
                ? ' <small class="' + (effFree < 25 ? 'bad' : 'pl-oplan') + '"' + (opTip ? ' data-tip="' + esc(opTip) + '"' : '') + '>' + effFree + '% free (' + otherPct + '% in ' + esc(firstLbl) + (ol.items.length > 1 ? ' +' + (ol.items.length - 1) : '') + ')</small>'
                : effFree < cur
                  ? ' <small class="bad">busy (' + effFree + '% free)</small>'
                  : ' <small class="nv">' + effFree + '% free</small>';
            return '<div class="pl-cand' + (cur ? ' on' : '') + (editable ? ' clk' : '') + '"' + (editable ? ' data-cand-e="' + e.id + '" data-cand-s="' + esc(sk) + '" data-cand-free="' + effFree + '" title="Click to add/remove (or pick exact % on the right)"' : '') + '>' +
              '<span class="pl-cand-l"><input type="checkbox" class="pl-cand-ck"' + (cur ? ' checked' : '') + (editable ? '' : ' disabled') + ' data-cand-ck="1"><span><b>' + esc(e.name) + '</b> <small class="nv">(' + esc(e.section) + ')</small> ' + tag + ' ' + srcBadge(e.skillSource) + busy + '</span></span>' +
              '<select data-ros-e="' + e.id + '" data-ros-s="' + esc(sk) + '"' + (editable ? '' : ' disabled') + '>' +
                [0, 25, 50, 75, 100].map(p => '<option value="' + p + '"' + (p === cur ? ' selected' : '') + '>' + (p ? p + '%' : '-') + '</option>').join('') +
              '</select></div>';
          }).join('') : '<div class="nv" style="padding:4px 2px">No matching engineers.</div>') + '</div></div>';
      }).join('');

      const manualAddHtml = editable && activeSkills.length
        ? '<div class="pl-cflt pl-madd">' +
            '<select id="peAddEmp" title="Pick any visible engineer"><option value="">+ Add person manually...</option>' +
              d.engineers.slice().sort((a, b) => a.name.localeCompare(b.name)).map(e => {
                const ol = curOtherLoads.get(e.id), op = ol ? ol.otherPlanPct : 0, ef = Math.max(0, e.freePct - op);
                const note = op > 0 ? (ef === 0 ? ' · overbooked' : ' · ' + op + '% other plans') : '';
                return '<option value="' + e.id + '">' + esc(e.name) + ' (' + esc(e.section) + ' &middot; ' + ef + '% free' + note + ')</option>';
              }).join('') +
            '</select>' +
            '<select id="peAddSkSel">' + activeSkills.map(sk => '<option>' + esc(sk) + '</option>').join('') + '</select>' +
            '<select id="peAddPct"><option value="25">25%</option><option value="50" selected>50%</option><option value="75">75%</option><option value="100">100%</option></select>' +
            '<button type="button" class="btn pri" id="peAddBtn">Add</button>' +
          '</div>'
        : '';

      const covHtml = ev.bySkill.map(s => {
        const pct = s.reqSpeed > 0 ? Math.min(140, Math.round(100 * s.effSpeed / s.reqSpeed)) : 0;
        const barCls = s.risk === 'red' ? 'b-red' : s.risk === 'amber' ? 'b-amb' : 'b-ok';
        const tip = s.skillCode + ' step-by-step math' +
          '|1. Work needed: ' + r2(s.effortEm) + ' EM in ' + r1(ev.durationMonths) + 'm -> need ' + r2(s.reqSpeed) + ' EM/mo' +
          '|2. Team raw pace: ' + r2(s.rawSpeed) + ' EM/mo (sum of multiplier x alloc %)' +
          '|3. Mentor overhead: -' + r2(s.mentorOverhead) + ' EM/mo (' + s.juniors + ' jr vs ' + s.mentorCap + ' L4+ cap)' +
          '|4. Net pace: ' + r2(s.effSpeed) + ' EM/mo (raw minus mentor cost)' +
          '|5. Est. finish: ' + (s.estMonths != null ? r2(s.effortEm) + ' / ' + r2(s.effSpeed) + ' = ' + r1(s.estMonths) + ' months' : 'Unstaffed');
        const paceLine = 'Net pace: <b>' + r2(s.effSpeed) + '</b> / ' + r2(s.reqSpeed) + ' EM/mo needed' +
          (s.mentorOverhead ? ' (raw ' + r2(s.rawSpeed) + ' &minus; mentor ' + r2(s.mentorOverhead) + ')' : '');
        return '<div class="pl-cov" data-tip="' + esc(tip) + '">' +
          '<div class="pl-cov-h"><b>' + esc(s.skillCode) + '</b><span>' + r2(s.effortEm * uFactor) + ' ' + uLabel + ' &middot; est. <b>' + (s.estMonths != null ? r1(s.estMonths) + 'm' : 'Unstaffed') + '</b> / ' + r1(ev.durationMonths) + 'm</span>' + riskBadge(s.risk) + '</div>' +
          '<div class="pl-bar"><i class="' + barCls + '" style="width:' + Math.min(100, pct) + '%"></i></div>' +
          '<small class="nv">' + paceLine + (s.growthCount ? ' &middot; ' + s.growthCount + ' growth pick(s)' : '') + (s.flags.length ? ' &middot; <b>' + esc(s.flags.join(', ')) + '</b>' : '') + '</small>' +
        '</div>';
      }).join('');

      const estHelp =
        '<details class="pl-help" style="margin-top:14px" open><summary>Metric glossary &amp; how numbers are calculated</summary>' +
          '<div class="pl-gloss">' +
            '<div><b>Effort (EM / EW)</b><span>Total work for 1 standard L3 engineer working full-time (<code>1 EM = ' + EW_PER_EM + ' EW</code>).</span></div>' +
            '<div><b>Required pace (EM/mo)</b><span>Monthly output needed to finish on time: <code>Effort &divide; Target months</code>.</span></div>' +
            '<div><b>Raw pace (EM/mo)</b><span>Team&rsquo;s combined monthly output <i>before</i> mentoring: <code>&Sigma;(multiplier &times; alloc %)</code>.</span></div>' +
            '<div><b>Mentor overhead (&minus;EM/mo)</b><span>Senior time spent coaching L1&ndash;L2 juniors. Full cost applies if juniors exceed L4/L5 mentor capacity (L4=2, L5=3); half applies otherwise.</span></div>' +
            '<div><b>Net pace (EM/mo)</b><span>Actual delivery speed: <code>Raw pace &minus; Mentor overhead</code>. Compare this against Required pace.</span></div>' +
            '<div><b>Est. finish (months)</b><span>Expected time to finish that skill: <code>Effort &divide; Net pace</code>. The overall project finishes when its <b>slowest (bottleneck) skill</b> finishes.</span></div>' +
            '<div><b>General Lead</b><span>Suggested overall technical project owner ranked by effort-weighted skill level, L3+ breadth, L4/L5 count, experience, and free %.</span></div>' +
            '<div><b>Owner (Planner)</b><span>The manager/planner who created and owns the estimate (stored as <code>created_by</code>). Shown as a rounded pill inside each Roadmap bar, in the Saved plans Table &amp; filter, in Allocations tooltips, and in Excel/PDF exports.</span></div>' +
            '<div><b>Growth pick</b><span>An L1/L2 engineer whose Personal Goal is higher than their current level in that skill (pair them with a lead).</span></div>' +
            '<div><b>Cross-plan overbooking</b><span>Controls which other overlapping public saved plans reduce free %, trigger Overbooked warnings, and guide Auto-suggest / Best-Typical-Worst: <i>Active + Draft</i> (default), <i>Active only</i> (ignores drafts), or <i>Ignore other plans</i> (clean-slate / top-priority what-if checking human <b>Actual</b> allocations only; never modifies or deletes saved plans). Sibling scenarios of the same project/sub-project and plans already committed to <b>Actual</b> are never double-counted.</span></div>' +
            '<div><b>Sync to Allocations</b><span>Saved plans auto-sync into <b>Capacity &amp; Risk</b> and <b>Allocations</b> with a dashed <b>Plan</b> label. To commit a plan to <b>Actual</b> in any quarter (e.g. Q2), open <b>Allocations</b>, switch to that quarter, click <b>Edit</b>, and add the matching project name (replaces the Plan chip). On a saved plan&rsquo;s expanded team, <b>Sync to Allocations</b> commits the <b>start quarter</b> in one click.</span></div>' +
            '<div><b>Start timing (Month &amp; B/M/E)</b><span>Pick <b>M1/M2/M3</b> within the start quarter plus <b>B</b> (Beginning, days 1&ndash;10, +0 mo), <b>M</b> (Middle, days 11&ndash;20, +0.33 mo), or <b>E</b> (End, days 21&ndash;31, +0.67 mo) to stagger tasks on the Roadmap and compute exact month-fraction overlaps across quarters.</span></div>' +
            '<div><b>Quarter-crossing &amp; pro-rating</b><span>Example: a 3-month <b>6 EM</b> task starting <b>Feb/M</b> ends <b>May/M</b> (<code>1.67 mo</code> in Q1 + <code>1.33 mo</code> in Q2). <b>Planned Demand &amp; Supply vs. Demand EM</b> pro-rate by exact overlap (<code>6 &times; 1.67/3 = 3.33 EM</code> in Q1, <code>2.67 EM</code> in Q2). <b>Allocations &amp; Capacity &amp; Risk</b> show each engineer&rsquo;s active % in every overlapping quarter, while <b>Estimator overbooking</b> checks exact <code>Mon/B|M|E</code> dates.</span></div>' +
            '<div><b>Best / Typical / Worst plans</b><span>Click <b>Compare Best / Typical / Worst</b> in Team Picker to auto-generate 3 staffing options: <b>Best</b> (senior-led, fastest, low mentoring), <b>Typical</b> (balanced + growth pick), and <b>Worst</b> (constrained/junior-heavy schedule-risk baseline). Quick-select any plan and optionally adopt its estimated finish as your Target duration.</span></div>' +
            '<div><b>Public vs. Private</b><span><b>Public</b> plans are shared with your team and occupy resources across Capacity &amp; Risk, Allocations, Roadmap load, and overbooking checks. <b>Private</b> plans are visible only to you and Admin and do <b>not</b> occupy any resources &mdash; switch anytime before or after saving.</span></div>' +
            '<div><b>Project statuses &amp; resource flush</b><span><b>Closed</b> = completed project kept for history; <b>Archived</b> = cancelled/superseded scenario. Both immediately flush load from overbooking, Auto-suggest, Planned demand, and default views &mdash; and optionally remove synced rows from the <b>Allocations</b> tab.</span></div>' +
          '</div>' +
        '</details>';

      const parentNames = [...new Set(d.projects.map(p => String(p.name || '').trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b));
      const splitCand = editable ? detectSplitCandidate(dr.name, dr.subproject) : null;
      const splitHtml = splitCand
        ? '<button type="button" class="pl-splitbtn" id="peSplitBtn">Split &rarr; Project &ldquo;' + esc(splitCand.parent) + '&rdquo; + Sub-project &ldquo;' + esc(splitCand.sub) + '&rdquo;</button>'
        : '';
      const presetsHtml = plState.planPresets
        ? (() => {
            const keys = ['best', 'typical', 'worst'];
            const cards = keys.map(k => {
              const pr = plState.planPresets[k];
              if (!pr) return '';
              const pEv = pr.eval || { estMonths: null, headcount: 0, growthHits: 0, overallRisk: 'ok', bySkill: [] };
              const mentorOh = r2((pEv.bySkill || []).reduce((s, x) => s + (Number(x.mentorOverhead) || 0), 0));
              const dVal = pEv.estMonths != null ? r1(pEv.estMonths - ev.durationMonths) : null;
              const deltaTxt = pEv.estMonths == null ? 'Unstaffed' : (Number(dVal) > 0 ? ('+' + dVal + 'm vs target') : (Number(dVal) < 0 ? (dVal + 'm ahead') : 'on target'));
              const uniq = new Map();
              (pr.roster || []).forEach(x => { uniq.set(Number(x.employeeId), { name: x.name, pct: (uniq.get(Number(x.employeeId))?.pct || 0) + (Number(x.allocPct) || 0) }); });
              const memList = [...uniq.values()];
              const chips = memList.slice(0, 6).map(m => '<span class="pl-chip" style="font-size:.66rem;padding:2px 6px">' + esc(m.name) + ' <b>' + m.pct + '%</b></span>').join('') +
                (memList.length > 6 ? '<span class="pl-risk r-gry">+' + (memList.length - 6) + ' more</span>' : '');
              const adoptDur = pEv.estMonths != null ? Math.max(0.5, Math.ceil(pEv.estMonths * 2) / 2) : null;
              const showAdopt = adoptDur != null && Math.abs(adoptDur - Number(dr.durationMonths)) >= 0.25;
              const isPicked = plState.planPresetPicked === k;
              return '<div class="pl-btcard k-' + k + (isPicked ? ' on' : '') + '">' +
                '<div class="pl-bttop"><h4>' + esc(pr.label) + (k === 'typical' ? ' <span class="pl-risk r-blu">Recommended</span>' : '') + '</h4>' + riskBadge(pEv.overallRisk) + '</div>' +
                '<p class="pl-bttag">' + esc(pr.tagline) + '</p>' +
                '<div class="pl-btmet">' +
                  '<span>Est. finish: <b>' + (pEv.estMonths != null ? r1(pEv.estMonths) + 'm' : 'Unstaffed') + '</b><br><small class="nv">' + esc(deltaTxt) + '</small></span>' +
                  '<span>Team: <b>' + pEv.headcount + ' HC</b><br><small class="nv">' + (pr.planFte != null ? pr.planFte.toFixed(1) : '0.0') + ' FTE</small></span>' +
                  '<span>Mentor OH: <b>' + (mentorOh > 0 ? '-' + mentorOh.toFixed(2) : '0') + '</b><br><small class="nv">EM/mo</small></span>' +
                  '<span>Growth: <b>' + pEv.growthHits + '</b><br><small class="nv">Lead: ' + esc(pr.generalLead ? pr.generalLead.name : 'None') + '</small></span>' +
                '</div>' +
                '<div class="pl-btchips">' + (chips || '<span class="nv">No available engineers</span>') + '</div>' +
                '<div class="pl-btact">' +
                  '<button type="button" class="btn' + (isPicked ? ' pri' : '') + '" data-pick-preset="' + k + '">Select plan</button>' +
                  (showAdopt ? '<button type="button" class="btn" data-pick-preset-dur="' + k + '">Select + set ' + r1(adoptDur) + 'm target</button>' : '') +
                '</div>' +
              '</div>';
            }).join('');
            return '<div class="pl-btwrap"><div class="pl-bthead"><b>Auto-estimated Plan Options (Best / Typical / Worst) &mdash; target ' + r1(ev.durationMonths) + 'm, ' + r2(ev.totalEm * uFactor) + ' ' + uLabel + '</b><button type="button" class="btn" id="peClose3">&times; Close</button></div><div class="pl-btgrid">' + cards + '</div></div>';
          })()
        : '';
      $('#view').innerHTML =
        '<h2 class="pg">Resource planning &mdash; Project Estimator</h2>' +
        '<p class="lead">Estimate skill-adjusted duration, propose a <b>General Lead</b>, pair L2 growth picks with seniors, and compare scenarios.</p>' +
        plTabs('estimator') +
        '<div class="pl-barcard">' +
          '<div class="pl-bgrp"><label>Editing <select id="peSel"><option value="">(new draft)</option>' + projOpts + '</select></label>' +
          (d.canManage ? '<button class="btn" id="peNew">+ New</button>' : '') +
          (dr.id && d.canManage ? '<button class="btn" id="peClone">Clone scenario</button>' : '') +
          '<span class="pl-seg"><button type="button" class="' + (!isEW ? 'on' : '') + '" data-unit="EM">EM</button><button type="button" class="' + (isEW ? 'on' : '') + '" data-unit="EW">EW</button></span>' +
          '<span class="pl-seg soft">' +
            '<button type="button" data-opm="active_draft" class="' + (plState.otherPlansMode === 'active_draft' ? 'on' : '') + '" data-tip="Count Active + Draft plans|Subtracts engineers&#39; % from both Active and Draft overlapping public plans (plus human Actual allocations) for free %, Overbooked warnings, and Auto-suggest.">Active + Draft</button>' +
            '<button type="button" data-opm="active" class="' + (plState.otherPlansMode === 'active' ? 'on' : '') + '" data-tip="Count Active plans only|Subtracts only Active overlapping public plans (ignores Draft plans; still counts human Actual allocations).">Active only</button>' +
            '<button type="button" data-opm="none" class="' + (plState.otherPlansMode === 'none' ? 'on' : '') + '" data-tip="Clean-slate / top-priority estimation|Ignores all other saved plans and checks only human-confirmed Actual allocations. Useful to see how fast this project could finish if it gets priority — does not change or delete any saved plans.">Ignore other plans</button>' +
          '</span>' +
          unappSegHtml() + '</div>' +
          '<div class="pl-bgrp"><button class="btn" id="peXlsx">Excel</button><button class="btn" id="pePrint">PDF / Print</button></div>' +
        '</div>' +
        provisionalBannerHtml(d) +
        savedHtml +
        presetsHtml +
        '<datalist id="peProjList">' + parentNames.map(n => '<option value="' + esc(n) + '">').join('') + '</datalist>' +
        '<div class="pl-grid">' +
          '<div class="card pl-panel"><h3>1. Project &amp; demand (' + uLabel + ')</h3>' +
            (dr.id ? '<div class="pl-meta-own"><span>Owner:</span> ' + ownerPillHtml(dr) + (dr.updatedAt ? ' <small class="nv">&middot; Updated ' + esc(dr.updatedAt) + '</small>' : '') + '</div>' : '') +
            '<div class="pl-form">' +
              '<label>Project<input id="peName" list="peProjList" type="text" maxlength="80" placeholder="e.g. RCAR-X5H" value="' + esc(dr.name) + '"' + (editable ? '' : ' disabled') + '></label>' +
              '<label>Sub-project / task (optional)<input id="peSub" type="text" maxlength="80" placeholder="e.g. SYNTHESIS, RTL, UPF (blank = top-level)" value="' + esc(dr.subproject || '') + '"' + (editable ? '' : ' disabled') + '></label>' +
              splitHtml +
              '<label>Scenario<input id="peScen" type="text" maxlength="40" value="' + esc(dr.scenario) + '"' + (editable ? '' : ' disabled') + '></label>' +
              '<label>General Lead (project owner)<select id="peGL"' + (editable ? '' : ' disabled') + '><option value="">(unassigned)</option>' + glOpts + '</select></label>' +
              glChips +
              '<label>Start (Quarter &middot; Month / B-M-E)<span class="pl-startrow">' + quarterControl('pePer', dr.period, d.periods) +
                '<select id="peStartM" title="Start month inside the selected quarter"' + (editable ? '' : ' disabled') + '>' +
                  quarterMonths(dr.period).map((mn, i) => '<option value="' + (i + 1) + '"' + (normStartM(dr.startMonth) === (i + 1) ? ' selected' : '') + '>' + mn + ' (M' + (i + 1) + ')</option>').join('') +
                '</select>' +
                '<span class="pl-seg soft" title="Beginning (days 1-10) / Middle (days 11-20) / End (days 21-31) of the start month">' +
                  ['B', 'M', 'E'].map(pt => '<button type="button" data-pepart="' + pt + '" class="' + (normStartP(dr.startPart) === pt ? 'on' : '') + '" title="' + esc(START_PART_DESC[pt]) + '"' + (editable ? '' : ' disabled') + '>' + pt + '</button>').join('') +
                '</span></span>' +
                '<span class="pl-startnote">Starts: <b>' + esc(quarterMonths(dr.period)[normStartM(dr.startMonth) - 1] + '/' + normStartP(dr.startPart)) + '</b> &mdash; ' + esc(START_PART_DESC[normStartP(dr.startPart)]) + ' of ' + esc(quarterMonths(dr.period)[normStartM(dr.startMonth) - 1]) + ', ' + esc(dr.period) + '</span></label>' +
              '<label>Target duration (months)<input id="peDur" type="number" step="0.5" min="0.25" max="60" value="' + dr.durationMonths + '"' + (editable ? '' : ' disabled') + '></label>' +
              '<label>Status<select id="peSt"' + (editable ? '' : ' disabled') + '>' + ['Draft', 'Active', 'Closed', 'Archived'].map(s => '<option' + (s === dr.status ? ' selected' : '') + '>' + s + '</option>').join('') + '</select></label>' +
              '<label>Visibility (resource occupancy)<span class="pl-seg soft" style="margin-top:2px">' +
                '<button type="button" data-pevis="public" class="' + (!isPriv(dr) ? 'on' : '') + '"' + (editable ? '' : ' disabled') + '>Public</button>' +
                '<button type="button" data-pevis="private" class="' + (isPriv(dr) ? 'on warn' : '') + '"' + (editable ? '' : ' disabled') + '>Private</button>' +
              '</span>' +
              (isPriv(dr)
                ? '<div class="pl-vishelp is-prv"><b>Private (sandbox &mdash; no resource occupancy):</b> Visible only to you (and Admin). Does <b>not</b> occupy engineers&rsquo; capacity, appear in Allocations, or trigger overbooking. Switch to Public anytime when ready to reserve resources.</div>'
                : '<div class="pl-vishelp is-pub"><b>Public (occupies resources):</b> Shared with your team. Automatically reserves assigned engineers in Capacity &amp; Risk, Allocations, Roadmap load, and cross-project overbooking.</div>') +
              '</label>' +
            '</div>' +
            '<table class="pl-dtbl"><thead><tr><th>Skill</th><th>Effort (' + uLabel + ')</th><th>Min lead</th>' + (editable ? '<th></th>' : '') + '</tr></thead><tbody>' + demRows + '</tbody></table>' +
            (editable ? '<div class="tabs" style="margin-top:8px"><button class="btn" id="peAddSk">+ Add skill</button></div>' : '') +
            '<label class="mf" style="margin-top:10px"><span>Notes</span><textarea id="peNotes" rows="2" maxlength="1000"' + (editable ? '' : ' disabled') + '>' + esc(dr.notes || '') + '</textarea></label>' +
            '<small class="nv">1 EM (engineer-month) = ' + EW_PER_EM + ' EW (engineer-weeks) at L3 baseline (1.00x).</small>' +
          '</div>' +
          '<div class="card pl-panel"><h3>2. Team picker</h3>' +
            (editable ? '<div class="tabs" style="margin-bottom:8px"><button class="btn pri" id="peSuggest">Auto-suggest balanced team</button> <button class="btn" id="peCompare3" title="Auto-estimate Best, Typical, and Worst staffing plans to compare and quick-select">Compare Best / Typical / Worst</button> <button class="btn" id="peClearRos">Clear team</button></div>' : '') +
            '<div class="pl-cflt"><input id="peCandQ" type="text" placeholder="Search name, code, section..." value="' + esc(plState.candQ || '') + '"><label class="pl-chk"><input type="checkbox" id="peCandOn"' + (plState.candOnlyAssigned ? ' checked' : '') + '> Assigned only</label></div>' +
            manualAddHtml +
            (candHtml || '<p class="nv">Add at least one skill on the left to pick candidates.</p>') +
          '</div>' +
          '<div class="card pl-panel"><h3>3. Feasibility &amp; risk</h3>' +
            '<div class="pl-sum">' +
              '<div data-tip="Sum of baseline L3 effort across all demanded skills."><span>Total effort</span><b>' + r2(ev.totalEm * uFactor) + ' ' + uLabel + '</b><small>L3-equivalent work</small></div>' +
              '<div data-tip="Longest estimated duration among all demanded skills (the slowest skill / bottleneck sets the finish date)."><span>Est. finish</span><b>' + (ev.estMonths != null ? r1(ev.estMonths) + ' m' : 'Unstaffed') + '</b><small>vs ' + r1(ev.durationMonths) + 'm target (slowest skill)</small></div>' +
              '<div data-tip="Unique engineers assigned across all skills in this plan."><span>Headcount</span><b>' + ev.headcount + '</b><small>unique engineers</small></div>' +
              '<div data-tip="L1/L2 engineers assigned to a skill where their Personal Goal is higher than their current level."><span>Growth picks</span><b>' + ev.growthHits + '</b><small>L1&ndash;L2 upskilling</small></div>' +
            '</div>' +
            '<div class="pl-glsum">General Lead: ' + (curGl ? '<b>' + esc(curGl.name) + '</b>' : '<span class="pl-risk r-amb">Unassigned</span>') + '</div>' +
            '<div style="margin:6px 0 12px">Overall: ' + riskBadge(ev.overallRisk) + (ev.bottleneckSkill ? ' <small class="nv">Bottleneck: <b>' + esc(ev.bottleneckSkill) + '</b></small>' : '') + '</div>' +
            covHtml +
            (editable ? '<div class="tabs" style="margin-top:14px"><button class="btn pri" id="peSave">Save plan</button>' + (dr.id ? ' <button class="btn" id="peDel">Delete</button>' : '') + '</div>' : '') +
          '</div>' +
        '</div>' +
        estHelp;

      // Bindings
      $('#peSel').onchange = e => {
        const id = Number(e.target.value);
        plState.planPresets = null; plState.planPresetPicked = null;
        if (!id) { plState.est = blankDraft(d); plState.estId = null; }
        else { const p = d.projects.find(x => x.id === id); if (p) { plState.est = structuredClone(p); plState.estId = p.id; if (p.period) plState.period = p.period; } }
        draw();
      };
      if ($('#peNew')) $('#peNew').onclick = () => { plState.planPresets = null; plState.planPresetPicked = null; plState.est = blankDraft(d); plState.estId = null; draw(); };
      document.querySelectorAll('[data-pload]').forEach(b => {
        b.onclick = () => {
          const p = d.projects.find(x => x.id === Number(b.dataset.pload));
          if (p) { plState.planPresets = null; plState.planPresetPicked = null; plState.est = structuredClone(p); plState.estId = p.id; if (p.period) plState.period = p.period; plState.expPlans.add(p.id); draw(); }
        };
      });
      document.querySelectorAll('[data-prow]').forEach(tr => {
        tr.onclick = ev => {
          if (ev.target && ev.target.closest && ev.target.closest('button, a, input, select')) return;
          const raw = tr.dataset.prow;
          const key = raw === '__draft__' ? '__draft__' : Number(raw);
          if (plState.expPlans.has(key)) plState.expPlans.delete(key);
          else plState.expPlans.add(key);
          draw();
        };
      });
      document.querySelectorAll('[data-pclone]').forEach(b => {
        b.onclick = async () => {
          const p = d.projects.find(x => x.id === Number(b.dataset.pclone)); if (!p) return;
          const rv = await mDialog({ title: 'Clone scenario', text: 'Create an alternative staffing scenario for "' + p.name + '".', ok: 'Clone', fields: [{ id: 'sc', label: 'New scenario name', value: p.scenario + ' B', required: true }] });
          if (!rv) return;
          try { const r = await post('/api/planning/projects/clone', { id: p.id, scenario: rv.sc, includeUnapproved: plState.includeUnapproved }); plState.est = structuredClone(r.project); plState.estId = r.project.id; note('Cloned "' + rv.sc + '"', true); await pageEstimator(); } catch (e) { note(e.message, false); }
        };
      });
      document.querySelectorAll('[data-pxlsx]').forEach(b => {
        b.onclick = () => { const p = d.projects.find(x => x.id === Number(b.dataset.pxlsx)); if (p) exportProjectXlsx(p, p.eval, p.generalLead, d.projects, d.engineers); };
      });
      document.querySelectorAll('[data-pdel]').forEach(b => {
        b.onclick = async () => {
          const p = d.projects.find(x => x.id === Number(b.dataset.pdel)); if (!p) return;
          if (!(await mConfirm('Delete plan', 'Delete "' + p.name + ' (' + p.scenario + ')"?', 'Delete'))) return;
          try { await post('/api/planning/projects/delete', { id: p.id }); plState.expPlans.delete(p.id); if (plState.estId === p.id) { plState.est = null; plState.estId = null; } note('Plan deleted', true); await pageEstimator(); } catch (e) { note(e.message, false); }
        };
      });
      const promptProjectStatusChange = async (ids, label, targetStatus) => {
        let flushAllocations = false;
        if (targetStatus === 'Closed' || targetStatus === 'Archived') {
          const verb = targetStatus === 'Closed' ? 'Close' : 'Archive';
          const rv = await mDialog({
            title: verb + ' ' + label,
            text: 'Sets status to ' + targetStatus + '. Historical team and effort stay intact.\nLoad is immediately removed from overbooking, Auto-suggest, Planned demand, and default views.',
            ok: verb + (ids.length > 1 ? ' (' + ids.length + ')' : ''),
            fields: [{
              id: 'flush',
              label: 'Flush matching rows from the Allocations tab?',
              type: 'select',
              options: [
                { v: 'yes', l: 'Yes — flush synced rows from Allocations tab (recommended)' },
                { v: 'no', l: 'No — keep existing Allocations tab rows' },
              ],
            }],
          });
          if (!rv) { draw(); return; }
          flushAllocations = rv.flush === 'yes';
        }
        try {
          const res = await post('/api/planning/projects/status', { ids, status: targetStatus, flushAllocations });
          if (dr.id != null && ids.includes(Number(dr.id))) dr.status = targetStatus;
          const parts = ['Updated ' + res.updated + ' plan(s) to ' + res.status];
          if (res.flushedRows > 0) parts.push('flushed ' + res.flushedRows + ' allocation row(s) across ' + res.flushedEngineers + ' engineer(s)');
          if (res.skipped && res.skipped.length) parts.push(res.skipped.length + ' skipped');
          note(parts.join(' · '), true);
          await pageEstimator();
        } catch (err) {
          note(err.message, false);
          draw();
        }
      };
      document.querySelectorAll('[data-sflt]').forEach(b => {
        b.onclick = ev2 => { ev2.preventDefault(); ev2.stopPropagation(); plState.savedFilter = b.dataset.sflt; draw(); };
      });
      if ($('#plOwnFlt')) {
        $('#plOwnFlt').onclick = ev2 => ev2.stopPropagation();
        $('#plOwnFlt').onchange = ev2 => { ev2.stopPropagation(); plState.ownerFilter = ev2.target.value; draw(); };
      }
      document.querySelectorAll('[data-pstat]').forEach(sel => {
        sel.onclick = ev2 => ev2.stopPropagation();
        sel.onchange = ev2 => {
          ev2.stopPropagation();
          const p = d.projects.find(x => x.id === Number(sel.dataset.pstat)); if (!p) return;
          promptProjectStatusChange([p.id], '"' + projLabel(p) + ' (' + p.scenario + ')"', sel.value);
        };
      });
      document.querySelectorAll('[data-pclose]').forEach(b => {
        b.onclick = ev2 => {
          ev2.stopPropagation();
          const p = d.projects.find(x => x.id === Number(b.dataset.pclose)); if (!p) return;
          promptProjectStatusChange([p.id], '"' + projLabel(p) + ' (' + p.scenario + ')"', 'Closed');
        };
      });
      document.querySelectorAll('[data-preopen]').forEach(b => {
        b.onclick = ev2 => {
          ev2.stopPropagation();
          const p = d.projects.find(x => x.id === Number(b.dataset.preopen)); if (!p) return;
          promptProjectStatusChange([p.id], '"' + projLabel(p) + ' (' + p.scenario + ')"', 'Active');
        };
      });
      document.querySelectorAll('[data-pclose-grp]').forEach(b => {
        b.onclick = ev2 => {
          ev2.stopPropagation();
          const ids = String(b.dataset.pcloseGrp || '').split(',').map(Number).filter(Boolean);
          if (!ids.length) return;
          promptProjectStatusChange(ids, ids.length + ' open sub-project(s) of "' + (b.dataset.pcloseName || '') + '"', 'Closed');
        };
      });
      document.querySelectorAll('[data-unit]').forEach(b => {
        b.onclick = () => { dr.unit = b.dataset.unit; draw(); };
      });
      document.querySelectorAll('[data-opm]').forEach(b => {
        b.onclick = () => { plState.otherPlansMode = b.dataset.opm; draw(); };
      });
      document.querySelectorAll('[data-psync]').forEach(b => {
        b.onclick = async ev2 => {
          ev2.stopPropagation();
          const p = d.projects.find(x => x.id === Number(b.dataset.psync)); if (!p) return;
          if (!(await mConfirm('Sync to Allocations', 'Push "' + projLabel(p) + '" roster into the Allocations tab for ' + p.period + '?\n\nExisting rows for the same project name are updated; other projects on each engineer are preserved (up to 150% max).', 'Sync'))) return;
          try {
            const res = await post('/api/planning/projects/apply-allocations', { id: p.id });
            const parts = ['Synced ' + res.updated + ' engineer(s) to Allocations (' + res.period + ')'];
            if (res.overbooked && res.overbooked.length) parts.push(res.overbooked.length + ' overbooked (>100%): ' + res.overbooked.slice(0, 3).map(x => x.name + ' ' + x.totalPct + '%').join(', '));
            if (res.skipped && res.skipped.length) parts.push(res.skipped.length + ' skipped');
            note(parts.join(' · '), true);
            await pageEstimator();
          } catch (err) { note(err.message, false); }
        };
      });
      bindUnappSeg(() => { plState.est = null; pageEstimator(); });
      if ($('#peName')) $('#peName').oninput = e => { dr.name = e.target.value; };
      if ($('#peSub')) $('#peSub').oninput = e => { dr.subproject = e.target.value; };
      if ($('#peSplitBtn')) $('#peSplitBtn').onclick = () => {
        const c = detectSplitCandidate(dr.name, dr.subproject);
        if (!c) return;
        dr.name = c.parent;
        dr.subproject = c.sub;
        draw();
        note('Split into Project "' + c.parent + '" + Sub-project "' + c.sub + '" (click Save plan to keep)', true);
      };
      if ($('#peScen')) $('#peScen').oninput = e => { dr.scenario = e.target.value; };
      if ($('#peGL')) $('#peGL').onchange = e => { dr.generalLeadId = e.target.value ? Number(e.target.value) : null; draw(); };
      document.querySelectorAll('[data-glpick]').forEach(b => {
        b.onclick = () => { dr.generalLeadId = Number(b.dataset.glpick); draw(); };
      });
      document.querySelectorAll('[data-pevis]').forEach(b => {
        b.onclick = () => {
          dr.visibility = b.dataset.pevis === 'private' ? 'private' : 'public';
          draw();
        };
      });
      document.querySelectorAll('[data-pvis]').forEach(b => {
        b.onclick = async ev2 => {
          ev2.stopPropagation();
          const p = d.projects.find(x => x.id === Number(b.dataset.pvis));
          if (!p) return;
          const nextVis = isPriv(p) ? 'public' : 'private';
          let flushAllocations = false;
          if (nextVis === 'private') {
            const rv = await mDialog({
              title: 'Switch "' + projLabel(p) + '" to Private?',
              text: 'Private plans are visible only to you (and Admin) and do NOT occupy resources.\nAuto-synced load is released immediately from Capacity & Risk, Allocations, Roadmap load, and overbooking.',
              ok: 'Switch to Private',
              fields: [{
                id: 'flush',
                label: 'Flush matching rows from the Allocations tab?',
                type: 'select',
                options: [
                  { v: 'yes', l: 'Yes — flush synced rows from Allocations tab (recommended)' },
                  { v: 'no', l: 'No — keep existing Allocations tab rows' },
                ],
              }],
            });
            if (!rv) return;
            flushAllocations = rv.flush === 'yes';
          }
          try {
            const res = await post('/api/planning/projects/visibility', { id: p.id, visibility: nextVis, flushAllocations });
            if (dr.id === p.id) dr.visibility = nextVis;
            if (nextVis === 'public' && p.period) plState.period = p.period;
            const parts = [nextVis === 'public'
              ? ('Switched "' + projLabel(p) + '" to Public — resources are now occupied')
              : ('Switched "' + projLabel(p) + '" to Private — resource occupancy released')];
            if (res.flushedRows > 0) parts.push('flushed ' + res.flushedRows + ' allocation row(s)');
            note(parts.join(' · '), true);
            await pageEstimator();
          } catch (err) { note(err.message, false); }
        };
      });
      if ($('#pePer')) $('#pePer').onchange = e => { dr.period = e.target.value; plState.period = e.target.value; draw(); };
      if ($('#peStartM')) $('#peStartM').onchange = e => { dr.startMonth = normStartM(e.target.value); draw(); };
      document.querySelectorAll('[data-pepart]').forEach(b => {
        b.onclick = () => { dr.startPart = normStartP(b.dataset.pepart); draw(); };
      });
      bindQuarterControl(dr.period, p => { dr.period = p; plState.period = p; pageEstimator(); });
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
        s.onclick = ev => ev.stopPropagation();
        s.onchange = () => {
          const eid = Number(s.dataset.rosE), sk = s.dataset.rosS, pct = Number(s.value);
          dr.roster = dr.roster.filter(r => !(Number(r.employeeId) === eid && r.skillCode === sk));
          if (pct > 0) dr.roster.push({ employeeId: eid, skillCode: sk, allocPct: pct });
          draw();
        };
      });
      document.querySelectorAll('[data-cand-e]').forEach(row => {
        row.onclick = ev => {
          if (ev.target && ev.target.closest && ev.target.closest('select')) return;
          const eid = Number(row.dataset.candE), sk = row.dataset.candS, free = Number(row.dataset.candFree) || 0;
          const exists = dr.roster.some(r => Number(r.employeeId) === eid && r.skillCode === sk);
          if (exists) {
            dr.roster = dr.roster.filter(r => !(Number(r.employeeId) === eid && r.skillCode === sk));
          } else {
            const pct = free >= 25 && free < 50 ? 25 : 50;
            dr.roster.push({ employeeId: eid, skillCode: sk, allocPct: pct });
          }
          draw();
        };
      });
      if ($('#peCandQ')) $('#peCandQ').oninput = e => {
        const pos = e.target.selectionStart;
        plState.candQ = e.target.value;
        draw();
        const nq = $('#peCandQ'); if (nq) { nq.focus(); try { nq.setSelectionRange(pos, pos); } catch (_) {} }
      };
      if ($('#peCandOn')) $('#peCandOn').onchange = e => { plState.candOnlyAssigned = e.target.checked; draw(); };
      if ($('#peAddBtn')) $('#peAddBtn').onclick = () => {
        const eid = Number($('#peAddEmp').value), sk = $('#peAddSkSel').value, pct = Number($('#peAddPct').value);
        if (!eid) return note('Select an engineer first', false);
        dr.roster = dr.roster.filter(r => !(Number(r.employeeId) === eid && r.skillCode === sk));
        dr.roster.push({ employeeId: eid, skillCode: sk, allocPct: pct });
        draw();
      };
      document.querySelectorAll('[data-rm-emp]').forEach(b => {
        b.onclick = () => {
          const eid = Number(b.dataset.rmEmp);
          dr.roster = dr.roster.filter(r => Number(r.employeeId) !== eid);
          draw();
        };
      });
      if ($('#peClearRos')) $('#peClearRos').onclick = () => { dr.roster = []; plState.planPresetPicked = null; draw(); };
      if ($('#peClose3')) $('#peClose3').onclick = () => { plState.planPresets = null; plState.planPresetPicked = null; draw(); };
      const applyPreset = (key, withDur) => {
        const pr = plState.planPresets && plState.planPresets[key];
        if (!pr) return;
        dr.roster = (pr.roster || []).map(x => ({ employeeId: x.employeeId, skillCode: x.skillCode, allocPct: x.allocPct }));
        if (pr.generalLeadId != null) dr.generalLeadId = pr.generalLeadId;
        if (!dr.id && ['Baseline', 'Best', 'Typical', 'Worst', ''].includes(dr.scenario || '')) {
          dr.scenario = key.charAt(0).toUpperCase() + key.slice(1);
        }
        if (withDur && pr.eval && pr.eval.estMonths != null) {
          dr.durationMonths = Math.max(0.5, Math.ceil(pr.eval.estMonths * 2) / 2);
        }
        plState.planPresetPicked = key;
        draw();
        note('Applied ' + pr.label + (withDur ? (' (target set to ' + r1(dr.durationMonths) + 'm)') : ''), true);
      };
      document.querySelectorAll('[data-pick-preset]').forEach(b => { b.onclick = () => applyPreset(b.dataset.pickPreset, false); });
      document.querySelectorAll('[data-pick-preset-dur]').forEach(b => { b.onclick = () => applyPreset(b.dataset.pickPresetDur, true); });
      if ($('#peCompare3')) $('#peCompare3').onclick = async () => {
        if (!dr.demands.length) return note('Add at least one skill first', false);
        try {
          const r = await post('/api/planning/projects/suggest-plans', {
            demands: dr.demands, durationMonths: dr.durationMonths,
            department: dr.department, section: dr.section, period: dr.period, startMonth: normStartM(dr.startMonth), startPart: normStartP(dr.startPart), includeGrowth: true,
            includeUnapproved: plState.includeUnapproved,
            excludeProjectId: dr.id, name: dr.name || '', subproject: dr.subproject || '',
            otherPlansMode: plState.otherPlansMode,
          });
          plState.planPresets = r.plans;
          plState.planPresetPicked = null;
          draw();
          note('Generated Best / Typical / Worst plan options — click a card to apply', true);
        } catch (e) { note(e.message, false); }
      };
      if ($('#peSuggest')) $('#peSuggest').onclick = async () => {
        if (!dr.demands.length) return note('Add at least one skill first', false);
        try {
          const r = await post('/api/planning/projects/suggest', {
            demands: dr.demands, durationMonths: dr.durationMonths,
            department: dr.department, section: dr.section, period: dr.period, startMonth: normStartM(dr.startMonth), startPart: normStartP(dr.startPart), includeGrowth: true,
            includeUnapproved: plState.includeUnapproved,
            excludeProjectId: dr.id, name: dr.name || '', subproject: dr.subproject || '',
            otherPlansMode: plState.otherPlansMode,
          });
          dr.roster = r.roster;
          if (!dr.generalLeadId && r.generalLeadId) dr.generalLeadId = r.generalLeadId;
          draw();
          note('Suggested ' + r.roster.length + ' assignment(s)' + (r.generalLeadSuggestions && r.generalLeadSuggestions[0] ? ' · top General Lead: ' + r.generalLeadSuggestions[0].name : ''), true);
        } catch (e) { note(e.message, false); }
      };
      if ($('#peSave')) $('#peSave').onclick = async () => {
        try {
          const r = await post('/api/planning/projects/save', {
            id: dr.id, name: dr.name, subproject: dr.subproject || '', scenario: dr.scenario, department: dr.department,
            section: dr.section, period: dr.period, startMonth: normStartM(dr.startMonth), startPart: normStartP(dr.startPart), visibility: dr.visibility || 'public', durationMonths: dr.durationMonths,
            unit: dr.unit, status: dr.status, notes: dr.notes, generalLeadId: dr.generalLeadId,
            demands: dr.demands, roster: dr.roster, includeUnapproved: plState.includeUnapproved,
          });
          plState.expPlans.delete('__draft__');
          plState.expPlans.add(r.project.id);
          plState.est = structuredClone(r.project);
          plState.estId = r.project.id;
          if (r.project.period) plState.period = r.project.period;
          note('Saved plan "' + r.project.name + '" (' + r.project.scenario + ')', true);
          await pageEstimator();
        } catch (e) { note(e.message, false); }
      };
      if ($('#peClone')) $('#peClone').onclick = async () => {
        const rv = await mDialog({ title: 'Clone scenario', text: 'Create an alternative staffing scenario for "' + dr.name + '".', ok: 'Clone', fields: [{ id: 'sc', label: 'New scenario name', value: dr.scenario + ' B', required: true }] });
        if (!rv) return;
        try {
          const r = await post('/api/planning/projects/clone', { id: dr.id, scenario: rv.sc, includeUnapproved: plState.includeUnapproved });
          plState.est = structuredClone(r.project); plState.estId = r.project.id;
          note('Cloned scenario "' + rv.sc + '"', true);
          await pageEstimator();
        } catch (e) { note(e.message, false); }
      };
      if ($('#peDel')) $('#peDel').onclick = async () => {
        if (!(await mConfirm('Delete plan', 'Delete "' + dr.name + ' (' + dr.scenario + ')"?', 'Delete'))) return;
        try {
          await post('/api/planning/projects/delete', { id: dr.id });
          plState.expPlans.delete(dr.id);
          plState.est = null; plState.estId = null;
          note('Plan deleted', true);
          await pageEstimator();
        } catch (e) { note(e.message, false); }
      };
      $('#pePrint').onclick = () => printProjectBrief(dr, ev, curGl, d.engineers, d.projects);
      $('#peXlsx').onclick = () => exportProjectXlsx(dr, ev, curGl, d.projects, d.engineers);
      document.querySelectorAll('[data-sview]').forEach(b => {
        b.onclick = ev2 => {
          ev2.preventDefault();
          ev2.stopPropagation();
          plState.savedView = b.dataset.sview;
          draw();
        };
      });
      document.querySelectorAll('[data-rmpan]').forEach(b => {
        b.onclick = () => {
          const base = estRm ? estRm.quarters[0] : (plState.rmStart || d.period);
          plState.rmStart = shiftQ(base, Number(b.dataset.rmpan));
          draw();
        };
      });
      if ($('#rmFit')) $('#rmFit').onclick = () => { plState.rmStart = ''; draw(); };
      document.querySelectorAll('[data-rmspan]').forEach(b => {
        b.onclick = () => { plState.rmQuarters = Number(b.dataset.rmspan); draw(); };
      });
      if ($('#rmSt')) $('#rmSt').onchange = e => { plState.rmStatus = e.target.value; draw(); };
      if ($('#rmXlsx') && estRm) $('#rmXlsx').onclick = () => exportRoadmapXlsx(estRm, d);
      if ($('#rmPrint') && estRm) $('#rmPrint').onclick = () => printRoadmapBrief(estRm, d);
      document.querySelectorAll('[data-rm-row]').forEach(tr => {
        tr.onclick = ev2 => {
          if (ev2.target && ev2.target.closest && ev2.target.closest('button, a, input, select')) return;
          const raw = tr.dataset.rmRow;
          const key = raw === '__draft__' ? '__draft__' : Number(raw);
          if (plState.expPlans.has(key)) plState.expPlans.delete(key);
          else plState.expPlans.add(key);
          draw();
        };
      });
      document.querySelectorAll('[data-rm-jump]').forEach(b => {
        b.onclick = ev2 => { ev2.stopPropagation(); plState.rmStart = b.dataset.rmJump; draw(); };
      });
      document.querySelectorAll('[data-rm-open]').forEach(b => {
        b.onclick = ev2 => {
          ev2.stopPropagation();
          const p = d.projects.find(x => x.id === Number(b.dataset.rmOpen));
          if (p) { plState.planPresets = null; plState.planPresetPicked = null; plState.est = structuredClone(p); plState.estId = p.id; if (p.period) plState.period = p.period; plState.expPlans.add(p.id); draw(); }
        };
      });
      document.querySelectorAll('[data-rm-grp]').forEach(tr => {
        tr.onclick = ev2 => {
          if (ev2.target && ev2.target.closest && ev2.target.closest('button, a, input, select')) return;
          const k = tr.dataset.rmGrp;
          if (plState.rmCollapsedGrp.has(k)) plState.rmCollapsedGrp.delete(k);
          else plState.rmCollapsedGrp.add(k);
          draw();
        };
      });
      document.querySelectorAll('[data-add-sub]').forEach(b => {
        b.onclick = ev2 => {
          ev2.stopPropagation();
          plState.planPresets = null; plState.planPresetPicked = null;
          plState.est = { ...blankDraft(d), name: b.dataset.addSub, subproject: '' };
          plState.estId = null;
          draw();
          const subInp = $('#peSub'); if (subInp) subInp.focus();
        };
      });
    };
    draw();
  }

  // ---------- TAB 3: PROJECT ROADMAP & RESOURCE TIMELINE ----------
  const periodToM = p => {
    const m = /^(\d{4})-Q([1-4])$/.exec(p || '');
    const d = new Date();
    const y = m ? Number(m[1]) : d.getFullYear();
    const q = m ? Number(m[2]) : (Math.floor(d.getMonth() / 3) + 1);
    return y * 12 + (q - 1) * 3;
  };
  const planFteOf = p => r2(((p && p.roster) || []).reduce((s, r) => s + (Number(r.allocPct) || 0), 0) / 100);

  function computeRoadmapData(projects, engs, startPeriod, qCount) {
    const count = Math.max(2, Number(qCount) || 6);
    const quarters = [];
    for (let i = 0; i < count; i++) quarters.push(shiftQ(startPeriod, i));
    const winStartM = periodToM(quarters[0]);
    const winSpanM = count * 3;
    const winEndM = winStartM + winSpanM;
    const now = new Date();
    const todayM = now.getFullYear() * 12 + now.getMonth() + (now.getDate() - 1) / 30;
    const todayPct = todayM >= winStartM && todayM <= winEndM ? r2(((todayM - winStartM) / winSpanM) * 100) : null;

    const engMap = new Map((engs || []).map(e => [Number(e.id), e]));
    const hier = resolveHierarchy(projects || []);
    const rows = (projects || []).slice().sort((a, b) => planStartM(a.period, a.startMonth, a.startPart) - planStartM(b.period, b.startMonth, b.startPart) || (a.name || '').localeCompare(b.name || '')).map(p => {
      const startM = planStartM(p.period, p.startMonth, p.startPart);
      const targetDur = Math.max(0.25, Number(p.durationMonths) || 3);
      const estDur = p.eval && p.eval.estMonths != null ? Number(p.eval.estMonths) : null;
      const targetEndM = startM + targetDur;
      const estEndM = estDur != null ? startM + estDur : targetEndM;
      const spanEndM = Math.max(targetEndM, estEndM);
      const outDir = spanEndM <= winStartM ? 'before' : startM >= winEndM ? 'after' : null;
      const cT0 = Math.max(winStartM, startM), cT1 = Math.min(winEndM, targetEndM);
      const tLeftPct = cT1 > cT0 ? r2(((cT0 - winStartM) / winSpanM) * 100) : 0;
      const tWidthPct = cT1 > cT0 ? r2(((cT1 - cT0) / winSpanM) * 100) : 0;
      const hasSlip = estDur != null && estDur > targetDur + 0.05;
      const cS0 = Math.max(winStartM, targetEndM), cS1 = Math.min(winEndM, estEndM);
      const sLeftPct = hasSlip && cS1 > cS0 ? r2(((cS0 - winStartM) / winSpanM) * 100) : 0;
      const sWidthPct = hasSlip && cS1 > cS0 ? r2(((cS1 - cS0) / winSpanM) * 100) : 0;
      const clippedLeft = startM < winStartM;
      const clippedRight = spanEndM > winEndM;
      const h = hier.get(p.id) || { parentName: p.name || '(Unsaved draft)', subLabel: p.subproject || '', inferred: false };
      return {
        project: p, parentName: h.parentName, subLabel: h.subLabel, inferred: h.inferred,
        startM, targetDur, estDur, targetEndM, estEndM, spanEndM,
        outDir, tLeftPct, tWidthPct, hasSlip, sLeftPct, sWidthPct, clippedLeft, clippedRight,
        planFte: planFteOf(p),
      };
    });

    const gMap = new Map();
    for (const row of rows) {
      const gk = row.parentName.toLowerCase();
      if (!gMap.has(gk)) gMap.set(gk, { key: gk, parentName: row.parentName, children: [] });
      gMap.get(gk).children.push(row);
    }
    const rnk = x => (x === 'red' ? 2 : x === 'amber' ? 1 : 0);
    const groups = [...gMap.values()].map(g => {
      const ch = g.children;
      const isMulti = ch.length > 1 || ch.some(c => c.subLabel);
      const startM = Math.min(...ch.map(c => c.startM));
      const targetEndM = Math.max(...ch.map(c => c.targetEndM));
      const estEndM = Math.max(...ch.map(c => c.estEndM));
      const spanEndM = Math.max(targetEndM, estEndM);
      const outDir = spanEndM <= winStartM ? 'before' : startM >= winEndM ? 'after' : null;
      const cT0 = Math.max(winStartM, startM), cT1 = Math.min(winEndM, targetEndM);
      const tLeftPct = cT1 > cT0 ? r2(((cT0 - winStartM) / winSpanM) * 100) : 0;
      const tWidthPct = cT1 > cT0 ? r2(((cT1 - cT0) / winSpanM) * 100) : 0;
      const hasSlip = estEndM > targetEndM + 0.05;
      const cS0 = Math.max(winStartM, targetEndM), cS1 = Math.min(winEndM, estEndM);
      const sLeftPct = hasSlip && cS1 > cS0 ? r2(((cS0 - winStartM) / winSpanM) * 100) : 0;
      const sWidthPct = hasSlip && cS1 > cS0 ? r2(((cS1 - cS0) / winSpanM) * 100) : 0;
      const empSet = new Set();
      let worstRisk = 'ok';
      for (const c of ch) {
        if (!isPriv(c.project)) (c.project.roster || []).forEach(r => empSet.add(Number(r.employeeId)));
        const rk = (c.project.eval && c.project.eval.overallRisk) || 'ok';
        if (rnk(rk) > rnk(worstRisk)) worstRisk = rk;
      }
      const startPeriod = ch.slice().sort((a, b) => a.startM - b.startM)[0].project.period;
      const owners = [...new Set(ch.map(c => ownerName(c.project)).filter(Boolean))];
      return {
        key: g.key, parentName: g.parentName, children: ch, isMulti, owners,
        startM, targetEndM, estEndM, spanEndM, hasSlip, outDir,
        tLeftPct, tWidthPct, sLeftPct, sWidthPct,
        clippedLeft: startM < winStartM, clippedRight: spanEndM > winEndM,
        totalEm: r2(ch.reduce((s, c) => s + ((c.project.eval && c.project.eval.totalEm) || 0), 0)),
        uniqueHc: empSet.size,
        totalFte: r2(ch.reduce((s, c) => s + (isPriv(c.project) ? 0 : c.planFte), 0)),
        worstRisk, startPeriod,
      };
    }).sort((a, b) => a.startM - b.startM || a.parentName.localeCompare(b.parentName));

    const engLoad = new Map();
    const qFte = new Array(count).fill(0);
    const qActive = new Array(count).fill(0);
    const qConflicts = new Array(count).fill(0);

    for (let qi = 0; qi < count; qi++) {
      const qs = winStartM + qi * 3, qe = qs + 3;
      for (const row of rows) {
        if (isPriv(row.project)) continue;
        if (!(row.startM < qe - TIME_EPS && row.spanEndM > qs + TIME_EPS)) continue;
        qActive[qi]++;
        const byEmp = new Map();
        for (const r of (row.project.roster || [])) {
          const eid = Number(r.employeeId);
          byEmp.set(eid, (byEmp.get(eid) || 0) + (Number(r.allocPct) || 0));
        }
        for (const [eid, pct] of byEmp.entries()) {
          if (pct <= 0) continue;
          if (!engLoad.has(eid)) engLoad.set(eid, Array.from({ length: count }, () => ({ totalPct: 0, items: [] })));
          const cell = engLoad.get(eid)[qi];
          cell.totalPct += pct;
          cell.items.push({ projId: row.project.id, name: projLabel(row.project), scenario: row.project.scenario || '', pct });
          qFte[qi] += pct / 100;
        }
      }
    }

    let conflictEngQtrs = 0, conflictEngCount = 0;
    const engRows = [];
    for (const [eid, cells] of engLoad.entries()) {
      const e = engMap.get(eid) || { id: eid, code: '', name: '#' + eid, section: '' };
      let peakPct = 0, isConflict = false;
      for (let qi = 0; qi < count; qi++) {
        const tot = cells[qi].totalPct;
        if (tot > peakPct) peakPct = tot;
        if (tot > 100) { qConflicts[qi]++; conflictEngQtrs++; isConflict = true; }
      }
      if (isConflict) conflictEngCount++;
      engRows.push({ employee: e, cells, peakPct, isConflict });
    }
    engRows.sort((a, b) => (b.isConflict ? 1 : 0) - (a.isConflict ? 1 : 0) || b.peakPct - a.peakPct || (a.employee.name || '').localeCompare(b.employee.name || ''));

    const totalEm = r2(rows.reduce((s, r) => s + ((r.project.eval && r.project.eval.totalEm) || 0), 0));
    const qFteR = qFte.map(v => r2(v));
    const peakFte = r2(Math.max(0, ...qFteR));
    return {
      quarters, winStartM, winEndM, winSpanM, todayPct,
      rows, groups, engRows,
      qFte: qFteR, qActive, qConflicts,
      summary: {
        count: rows.length,
        activeCount: rows.filter(r => r.project.status === 'Active').length,
        draftCount: rows.filter(r => r.project.status === 'Draft' || r.project.isDraft).length,
        totalEm, peakFte, conflictEngQtrs, conflictEngCount,
      },
    };
  }

  function roadmapLegendHtml() {
    return '<div class="pl-rmleg">' +
      '<span><i class="lg-ok"></i>Healthy</span>' +
      '<span><i class="lg-amb"></i>Watch</span>' +
      '<span><i class="lg-red"></i>Critical</span>' +
      '<span><i class="lg-dft"></i>Draft plan</span>' +
      '<span><i class="lg-prv"></i>Private (no load)</span>' +
      '<span><i class="lg-slp"></i>Est. slip overrun</span>' +
      '<span><i class="lg-tdy"></i>Today</span>' +
    '</div>';
  }

  function renderRoadmapGantt(rm, allEngs, opts) {
    const o = opts || {};
    const expSet = o.expSet || new Set();
    const uFactor = o.unitFactor || 1;
    const uLabel = o.unitLabel || 'EM';
    const qCnt = rm.quarters.length;
    const totalHc = o.totalHc || Math.max(1, (allEngs || []).length);

    const gridHead = rm.quarters.map(q =>
      '<th class="pl-rmqth">' + esc(q) + '<small>' + quarterMonths(q).join(' &middot; ') + '</small></th>'
    ).join('');

    const renderChildRow = (row, indented) => {
      const p = row.project;
      const ef = p.eval || { totalEm: 0, headcount: 0, overallRisk: 'ok' };
      const isCur = o.curId != null && p.id === o.curId;
      const isExp = expSet.has(p.id);
      const isDraft = p.status === 'Draft' || p.isDraft;
      const rCls = ef.overallRisk === 'red' ? 'red' : ef.overallRisk === 'amber' ? 'amb' : 'ok';
      const stCls = p.status === 'Active' ? 'r-ok' : p.status === 'Closed' ? 'r-blu' : p.status === 'Archived' ? 'r-gry' : 'r-amb';
      const effDisp = r2((ef.totalEm || 0) * uFactor);
      const barTxt = effDisp + ' ' + uLabel + ' · ' + row.planFte.toFixed(1) + ' FTE · ' + (row.estDur != null ? ('est ' + r1(row.estDur) + 'm / ' + r1(row.targetDur) + 'm') : 'unstaffed');
      const slipTxt = row.hasSlip ? ('+' + r1(row.estDur - row.targetDur) + 'm') : '';
      const priv = isPriv(p);
      const oNm = ownerName(p);
      const oEm = ownerEmail(p);
      const tip = projLabel(p) + ' [' + (p.scenario || 'Baseline') + ']' +
        (oNm ? '|Owner (Planner): ' + oNm + (oEm && oEm !== oNm ? ' (' + oEm + ')' : '') : '') +
        '|Status: ' + (p.isDraft ? 'Unsaved draft' : p.status) + ' · ' + (priv ? 'Private sandbox (does NOT occupy resources)' : 'Public (occupies resources)') + ' · Risk: ' + riskLabel(ef.overallRisk) +
        '|Start: ' + startLabel(p.period, p.startMonth, p.startPart) + ' · Target: ' + r1(row.targetDur) + 'm · Est. finish: ' + (row.estDur != null ? r1(row.estDur) + 'm' : 'Unstaffed') +
        '|Effort: ' + effDisp + ' ' + uLabel + ' · Plan FTE: ' + row.planFte.toFixed(2) + ' · HC: ' + (ef.headcount || 0) +
        '|General Lead: ' + (p.generalLead ? p.generalLead.name : 'Unassigned') +
        (ef.bottleneckSkill ? '|Bottleneck: ' + ef.bottleneckSkill : '') +
        '|Click row to expand Consolidated Assigned Team';

      let trackInner = '';
      if (rm.todayPct != null) trackInner += '<i class="pl-rmtoday" style="left:' + rm.todayPct + '%"></i>';
      if (row.outDir) {
        trackInner += '<button type="button" class="pl-rmjump ' + row.outDir + '" data-rm-jump="' + esc(p.period) + '">' +
          (row.outDir === 'before' ? '&larr; ' : '') + 'Starts ' + esc(startLabel(p.period, p.startMonth, p.startPart)) + (row.outDir === 'after' ? ' &rarr;' : '') + '</button>';
      } else {
        if (row.tWidthPct > 0) {
          trackInner += '<div class="pl-rmbar ' + (priv ? 'priv' : (rCls + (isDraft ? ' draft' : ''))) + (row.clippedLeft ? ' cl' : '') + (row.clippedRight && !row.hasSlip ? ' cr' : '') + (row.hasSlip && row.sWidthPct > 0 ? ' has-slip' : '') +
            '" style="left:' + row.tLeftPct + '%;width:' + Math.max(2, row.tWidthPct) + '%" data-tip="' + esc(tip) + '">' +
            (oNm ? '<span class="pl-rmown">' + esc(oNm) + '</span>' : '') +
            '<span class="pl-rmbtxt">' + esc(barTxt) + '</span></div>';
        }
        if (row.hasSlip && row.sWidthPct > 0) {
          trackInner += '<div class="pl-rmslip" style="left:' + row.sLeftPct + '%;width:' + Math.max(1.5, row.sWidthPct) + '%" data-tip="' + esc('Estimated overrun: ' + slipTxt + ' past ' + r1(row.targetDur) + 'm target' + (ef.bottleneckSkill ? ' (bottleneck: ' + ef.bottleneckSkill + ')' : '')) + '">' +
            (row.sWidthPct >= 5 ? ('<span>' + esc(slipTxt) + '</span>') : '') + '</div>';
        }
      }

      const openBtn = !p.isDraft && p.id != null
        ? '<button type="button" class="btn pl-rmopen" data-rm-open="' + p.id + '" title="Edit in Project Estimator">' + (isCur ? 'Editing' : 'Open') + '</button>'
        : '<span class="pl-curbadge">Draft</span>';
      const addSubBtn = (!indented && !p.isDraft && o.canAddSub !== false)
        ? '<button type="button" class="btn pl-addsub" data-add-sub="' + esc(row.parentName) + '" title="Add sub-project under ' + esc(row.parentName) + '">+ Sub</button>'
        : '';
      const dispTitle = indented
        ? ('<span class="pl-subind">&#8627;</span><b>' + esc(row.subLabel || '(Main)') + '</b>')
        : ('<b>' + esc(p.name || '(Unsaved draft)') + '</b>');

      const mainTr = '<tr class="go' + (indented ? ' pl-rmchild' : '') + (isCur ? ' sec' : '') + (isExp ? ' exp' : '') + '" data-rm-row="' + p.id + '" title="Click to expand consolidated team">' +
        '<td class="l pl-rmproj">' +
          '<div class="pl-rmptop"><span class="pl-chev">' + (isExp ? '&#9662;' : '&#9656;') + '</span>' + dispTitle + openBtn + addSubBtn + '</div>' +
          '<div class="pl-rmpsub"><span class="pl-risk r-gry">' + esc(p.scenario || 'Baseline') + '</span> <span class="pl-risk ' + stCls + '">' + esc(p.isDraft ? 'Unsaved' : p.status) + '</span> ' + visBadgeHtml(p, !p.isDraft && p.canEdit !== false && !!o.canAddSub) + ' ' + ownerPillHtml(p) +
            ' <small class="nv">' + esc(startLabel(p.period, p.startMonth, p.startPart)) + ' &middot; ' + esc(p.generalLead ? p.generalLead.name : 'No lead') + ' &middot; ' + (ef.headcount || 0) + ' HC &middot; ' + row.planFte.toFixed(1) + ' FTE</small></div>' +
        '</td>' +
        '<td class="pl-rmtrack" colspan="' + qCnt + '" style="--qcnt:' + qCnt + '">' + trackInner + '</td>' +
      '</tr>';

      if (!isExp) return mainTr;
      const teamHtml = renderConsolidatedTeamTable(p, ef, allEngs, {
        editable: isCur && !!o.curEditable,
        isCurrent: isCur,
        canOpen: !isCur && !p.isDraft,
        otherLoads: computeCrossPlanLoads(o.rmProjects || [], p, allEngs, plState.otherPlansMode),
        canSync: !p.isDraft && p.canEdit !== false && !!o.canAddSub,
      });
      return mainTr + '<tr class="pl-exprow"><td colspan="' + (qCnt + 1) + '">' + teamHtml + '</td></tr>';
    };

    const bodyRows = (rm.groups || []).map(g => {
      if (!g.isMulti) return renderChildRow(g.children[0], false);
      const collapsed = plState.rmCollapsedGrp.has(g.key);
      const gEff = r2(g.totalEm * uFactor);
      const gOwners = g.owners || [];
      const gOwnLbl = gOwners.length === 1 ? gOwners[0] : (gOwners.length > 1 ? gOwners.length + ' owners' : '');
      const gTip = g.parentName + ' (' + g.children.length + ' sub-projects)' + (gOwners.length ? '|Owners: ' + gOwners.join(', ') : '') + '|Total effort: ' + gEff + ' ' + uLabel + ' · Unique HC: ' + g.uniqueHc + ' · Sum FTE: ' + g.totalFte.toFixed(1) + '|Worst risk: ' + riskLabel(g.worstRisk) + '|Click to expand/collapse sub-projects';
      let gTrack = '';
      if (rm.todayPct != null) gTrack += '<i class="pl-rmtoday" style="left:' + rm.todayPct + '%"></i>';
      if (g.outDir) {
        gTrack += '<button type="button" class="pl-rmjump ' + g.outDir + '" data-rm-jump="' + esc(g.startPeriod) + '">' +
          (g.outDir === 'before' ? '&larr; ' : '') + 'Starts ' + esc(g.startPeriod) + (g.outDir === 'after' ? ' &rarr;' : '') + '</button>';
      } else {
        if (g.tWidthPct > 0) {
          gTrack += '<div class="pl-rmpbar' + (g.clippedLeft ? ' cl' : '') + (g.clippedRight && !g.hasSlip ? ' cr' : '') + (g.hasSlip && g.sWidthPct > 0 ? ' has-slip' : '') +
            '" style="left:' + g.tLeftPct + '%;width:' + Math.max(2, g.tWidthPct) + '%" data-tip="' + esc(gTip) + '">' +
            (gOwnLbl ? '<span class="pl-rmown">' + esc(gOwnLbl) + '</span>' : '') +
            '<span class="pl-rmbtxt">' + esc(g.parentName + ' · ' + gEff + ' ' + uLabel + ' · ' + g.uniqueHc + ' HC') + '</span></div>';
        }
        if (g.hasSlip && g.sWidthPct > 0) {
          gTrack += '<div class="pl-rmslip" style="left:' + g.sLeftPct + '%;width:' + Math.max(1.5, g.sWidthPct) + '%;top:14px;height:20px" data-tip="' + esc('Sub-project estimated slip extends past target') + '"></div>';
        }
      }
      const pRow = '<tr class="pl-rmgrp" data-rm-grp="' + esc(g.key) + '" title="Click to expand/collapse sub-projects">' +
        '<td class="l pl-rmproj">' +
          '<div class="pl-rmptop"><span class="pl-chev">' + (collapsed ? '&#9656;' : '&#9662;') + '</span><b>' + esc(g.parentName) + '</b> ' +
          '<span class="pl-subcnt">' + g.children.length + ' sub</span>' +
          (o.canAddSub !== false ? '<button type="button" class="btn pl-addsub pl-rmopen" data-add-sub="' + esc(g.parentName) + '" title="Add sub-project under ' + esc(g.parentName) + '">+ Sub</button>' : '') + '</div>' +
          '<div class="pl-rmpsub">' + riskBadge(g.worstRisk) + ' <small class="nv">' + gEff + ' ' + uLabel + ' &middot; ' + g.uniqueHc + ' HC &middot; ' + g.totalFte.toFixed(1) + ' FTE</small></div>' +
        '</td>' +
        '<td class="pl-rmtrack" colspan="' + qCnt + '" style="--qcnt:' + qCnt + '">' + gTrack + '</td></tr>';
      return pRow + (collapsed ? '' : g.children.map(ch => renderChildRow(ch, true)).join(''));
    }).join('');

    const loadFoot = '<tr class="tot"><td class="l pl-rmproj"><b>Quarterly Load</b><div class="pl-rmpsub"><small class="nv">Overlapping plans (FTE vs ' + totalHc + ' HC)</small></div></td>' +
      rm.quarters.map((q, qi) => {
        const fte = rm.qFte[qi], pct = Math.min(100, Math.round((100 * fte) / Math.max(1, totalHc)));
        const conf = rm.qConflicts[qi], act = rm.qActive[qi];
        const bCls = conf > 0 ? 'b-red' : pct >= 80 ? 'b-amb' : 'b-ok';
        return '<td class="pl-rmload"><b>' + fte.toFixed(1) + '</b> <small class="nv">/ ' + totalHc + ' FTE</small>' +
          '<div class="pl-bar" style="height:5px;margin:4px 0"><i class="' + bCls + '" style="width:' + pct + '%"></i></div>' +
          '<div class="pl-rmlsub"><span>' + act + ' plan' + (act === 1 ? '' : 's') + '</span>' +
            (conf > 0 ? '<span class="pl-bf red">' + conf + ' conflict' + (conf === 1 ? '' : 's') + '</span>' : '<span class="pl-bf ok">OK</span>') +
          '</div></td>';
      }).join('') +
    '</tr>';

    return '<div class="tblw" style="box-shadow:none;border:1px solid #e2e8f0;border-radius:10px">' +
      '<table class="pl-rmtbl"><thead><tr><th class="l pl-rmproj">Project / Scenario</th>' + gridHead + '</tr></thead>' +
      '<tbody>' + (bodyRows || '<tr><td colspan="' + (qCnt + 1) + '" class="nv" style="padding:18px;text-align:center">No matching saved plans.</td></tr>') + loadFoot + '</tbody></table></div>';
  }

  function exportRoadmapXlsx(rm, d) {
    const rRows = [['Project', 'Sub-project', 'Scenario', 'Visibility', 'Owner', 'Status', 'Start', 'Target (m)', 'Est. Finish (m)', 'Slip (m)', 'Effort (EM)', 'Plan FTE', 'Headcount', 'General Lead', 'Risk', 'Bottleneck'].concat(rm.quarters)];
    rm.rows.forEach(row => {
      const p = row.project, ef = p.eval || {};
      const qMarks = rm.quarters.map(q => {
        const qs = periodToM(q), qe = qs + 3;
        if (row.startM < qe && row.targetEndM > qs) return 'Target';
        if (row.hasSlip && row.targetEndM < qe && row.estEndM > qs) return 'Slip';
        return '';
      });
      rRows.push([
        row.parentName || p.name, row.subLabel || p.subproject || '', p.scenario, isPriv(p) ? 'Private' : 'Public', ownerName(p), p.status, startLabel(p.period, p.startMonth, p.startPart), row.targetDur,
        row.estDur != null ? r1(row.estDur) : 'Unstaffed',
        row.hasSlip ? r1(row.estDur - row.targetDur) : 0,
        ef.totalEm || 0, row.planFte, ef.headcount || 0,
        p.generalLead ? p.generalLead.name : 'Unassigned', riskLabel(ef.overallRisk), ef.bottleneckSkill || '',
      ].concat(qMarks));
    });
    const lRows = [['Code', 'Name', 'Section', 'Peak %', 'Conflict?'].concat(rm.quarters.map(q => q + ' %'))];
    rm.engRows.forEach(er => lRows.push([
      er.employee.code, er.employee.name, er.employee.section, er.peakPct, er.isConflict ? 'Yes' : 'No',
    ].concat(er.cells.map(c => c.totalPct))));
    const sub = 'Window: ' + rm.quarters[0] + ' to ' + rm.quarters[rm.quarters.length - 1] + '  |  Data: ' + dataSrcLabel() + '  |  Exported ' + new Date().toLocaleString();
    dlBlob(XL.blobSheets([
      { name: 'Project Roadmap', title: 'Project Roadmap & Timeline', subtitle: sub, rows: rRows },
      { name: 'Resource Load', title: 'Concurrent Engineer Load Across Plans (%)', subtitle: sub, rows: lRows },
    ]), 'roadmap_' + rm.quarters[0] + '_' + rm.quarters[rm.quarters.length - 1] + '.xlsx');
  }

  function printRoadmapBrief(rm, d) {
    const old = document.getElementById('printProfile'); if (old) old.remove();
    const el = document.createElement('div');
    el.id = 'printProfile';
    el.className = 'print-profile';
    const rRows = rm.rows.map(row => {
      const p = row.project, ef = p.eval || {};
      const qCells = rm.quarters.map(q => {
        const qs = periodToM(q), qe = qs + 3;
        if (row.startM < qe && row.targetEndM > qs) return '<td style="background:#dbeafe;font-weight:700">Plan</td>';
        if (row.hasSlip && row.targetEndM < qe && row.estEndM > qs) return '<td style="background:#fee2e2;color:#b91c1c;font-weight:700">Slip</td>';
        return '<td></td>';
      }).join('');
      return '<tr><td class="l"><b>' + esc(row.parentName || p.name) + '</b></td><td class="l">' + esc(row.subLabel || p.subproject || '-') + '</td><td>' + (isPriv(p) ? 'Private' : 'Public') + '</td><td class="l">' + esc(ownerName(p) || '-') + '</td><td>' + esc(p.status) + '</td><td>' + esc(startLabel(p.period, p.startMonth, p.startPart)) + '</td><td>' + r1(row.targetDur) + 'm / ' + (row.estDur != null ? r1(row.estDur) + 'm' : '-') + '</td><td>' + row.planFte.toFixed(1) + '</td><td>' + riskLabel(ef.overallRisk) + '</td>' + qCells + '</tr>';
    }).join('');
    const lRows = rm.engRows.map(er =>
      '<tr><td>' + esc(er.employee.code) + '</td><td class="l"><b>' + esc(er.employee.name) + '</b></td><td>' + esc(er.employee.section) + '</td><td>' + er.peakPct + '%</td>' +
      er.cells.map(c => '<td' + (c.totalPct > 100 ? ' style="background:#fee2e2;color:#b91c1c;font-weight:700"' : '') + '>' + (c.totalPct ? c.totalPct + '%' : '-') + '</td>').join('') + '</tr>'
    ).join('');
    el.innerHTML =
      '<div class="pp-head"><div class="pp-title"><h1>Project Roadmap &amp; Resource Load (' + esc(rm.quarters[0]) + ' &ndash; ' + esc(rm.quarters[rm.quarters.length - 1]) + ')</h1></div>' +
      '<div class="pp-meta"><div><b>Projects</b>' + rm.summary.count + ' (' + rm.summary.activeCount + ' active)</div><div><b>Total Effort</b>' + rm.summary.totalEm + ' EM</div><div><b>Peak Load</b>' + rm.summary.peakFte.toFixed(1) + ' FTE</div><div><b>Conflicts (&gt;100%)</b>' + rm.summary.conflictEngQtrs + ' eng-qtrs</div></div></div>' +
      '<div class="pp-sec"><h2>Project Timeline</h2><table class="pp-tbl"><thead><tr><th class="l">Project</th><th class="l">Sub-project</th><th>Visibility</th><th class="l">Owner</th><th>Status</th><th>Start</th><th>Target / Est.</th><th>FTE</th><th>Risk</th>' + rm.quarters.map(q => '<th>' + esc(q) + '</th>').join('') + '</tr></thead><tbody>' + (rRows || '<tr><td colspan="' + (9 + rm.quarters.length) + '">No projects</td></tr>') + '</tbody></table></div>' +
      '<div class="pp-sec"><h2>Resource Load by Engineer (%)</h2><table class="pp-tbl"><thead><tr><th>Code</th><th class="l">Name</th><th>Sec</th><th>Peak</th>' + rm.quarters.map(q => '<th>' + esc(q) + '</th>').join('') + '</tr></thead><tbody>' + (lRows || '<tr><td colspan="' + (4 + rm.quarters.length) + '">No assigned engineers</td></tr>') + '</tbody></table></div>' +
      '<div class="pp-foot">Data: ' + esc(dataSrcLabel()) + ' &middot; Generated ' + esc(new Date().toLocaleString()) + '</div>';
    document.body.appendChild(el);
    document.body.classList.add('printing-profile');
    const cleanup = () => {
      document.body.classList.remove('printing-profile');
      const p = document.getElementById('printProfile'); if (p) p.remove();
      window.removeEventListener('afterprint', cleanup);
    };
    window.addEventListener('afterprint', cleanup);
    window.print();
  }

  // ---------- TAB 3: ALLOCATIONS & SELF-UPDATE WORKFLOW ----------
  function editAllocModal(title, initialItems, opts) {
    let items = (initialItems && initialItems.length ? initialItems.map(x => ({ project: x.project, pct: x.pct })) : [{ project: '', pct: 50 }]);
    const listId = 'plProjList';
    const known = opts.knownProjects || [];
    const dlHtml = '<datalist id="' + listId + '">' + known.map(n => '<option value="' + esc(n) + '">').join('') + '</datalist>';
    const renderRows = box => {
      const tot = items.reduce((s, x) => s + (Number(x.pct) || 0), 0);
      const free = Math.max(0, 100 - tot);
      box.innerHTML = dlHtml + (opts.previewBanner || '') + items.map((it, i) =>
        '<div class="pl-arow">' +
          '<input type="text" list="' + listId + '" placeholder="Project name (e.g. RCAR-X5H)" data-ai-p="' + i + '" value="' + esc(it.project) + '"' + (opts.readOnly ? ' disabled' : '') + '>' +
          '<div class="pl-presets">' + [0, 25, 50, 75, 100].map(p =>
            '<button type="button" class="btn' + (it.pct === p ? ' pri' : '') + '" data-ai-pre="' + i + ':' + p + '"' + (opts.readOnly ? ' disabled' : '') + '>' + p + '%</button>'
          ).join('') + '</div>' +
          (opts.readOnly ? '' : '<button type="button" class="btn" data-ai-del="' + i + '">&times;</button>') +
        '</div>'
      ).join('') + '<div class="pl-atfoot">' + (opts.readOnly ? '<span></span>' : '<button type="button" class="btn" id="aiAdd">+ Add project</button>') +
        ' <span>Total: <b class="' + (tot > 100 ? 'bad' : '') + '">' + tot + '%</b> &middot; Free: <b>' + free + '%</b></span></div>';
      if (opts.readOnly) return;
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
    return mDialog({
      title,
      text: opts.text || 'Pick quick % presets per project. Total up to 150% allowed (over 100% flags overbooked).',
      html: '<div id="aiBox"></div>',
      fields: opts.withComment ? [{ id: 'comment', label: opts.commentLabel || 'Comment', type: 'textarea', placeholder: opts.commentPh || '' }] : [],
      ok: opts.ok || 'Save',
      onOpen: ov => renderRows(ov.querySelector('#aiBox')),
      submit: v => opts.readOnly ? null : opts.onSubmit(items.filter(x => x.project.trim() && x.pct > 0), v.comment || ''),
    });
  }

  function openCsvImportModal(d, onDone) {
    const e1 = d.engineers[0] ? d.engineers[0].email : 'engineer1@renesas.com';
    const e2 = d.engineers[1] ? d.engineers[1].email : 'engineer2@renesas.com';
    const p1 = (d.knownProjects && d.knownProjects[0]) || 'RCAR-X5H';
    const sample = 'email,project,period,pct\n' + e1 + ',' + p1 + ',' + d.period + ',75\n' + e1 + ',Support,' + d.period + ',25\n' + e2 + ',' + p1 + ',' + d.period + ',50\n';
    const html =
      '<div class="pl-csvbox">' +
        '<div><b>Required columns:</b> <code>email</code>, <code>project</code>, <code>pct</code> &nbsp;·&nbsp; <b>Optional:</b> <code>period</code> (defaults to <code>' + esc(d.period) + '</code>)</div>' +
        '<div><b>Rules:</b> comma (<code>,</code>) or semicolon (<code>;</code>) separated · max 500 rows · <code>pct</code> 0–100 (total &le; 150% per person) · replaces that person&rsquo;s allocation for the specified quarter · only engineers in your scope.</div>' +
        '<pre>' + esc(sample.trim()) + '</pre>' +
        '<div class="tabs"><button type="button" class="btn" id="csvDlTpl">Download template CSV</button> <button type="button" class="btn pri" id="csvPickBtn">Choose CSV file...</button></div>' +
        '<div id="csvMsg" class="nv" style="margin-top:6px"></div>' +
      '</div>';
    mDialog({
      title: 'Import Allocations CSV',
      text: 'Upload a CSV to bulk-update quarterly allocations. You will see a preview before anything is saved.',
      html, ok: 'Close',
      onOpen: ov => {
        ov.querySelector('#csvDlTpl').onclick = () => dlBlob(new Blob([sample], { type: 'text/csv;charset=utf-8' }), 'allocations_template_' + d.period + '.csv');
        ov.querySelector('#csvPickBtn').onclick = () => {
          const inp = $('#alImpFile');
          const msg = ov.querySelector('#csvMsg');
          inp.onchange = async ev => {
            const f = ev.target.files[0]; ev.target.value = ''; if (!f) return;
            try {
              const csv = await f.text();
              const pv = await post('/api/planning/allocations/import', { csv, period: d.period, apply: false });
              if (pv.errors.length) { msg.innerHTML = '<span class="bad">' + esc(pv.errors.join(' | ')) + '</span>'; return; }
              if (!(await mConfirm('Confirm CSV import', 'Update ' + pv.groups + ' engineer-period group(s) from ' + pv.rows + ' row(s)?', 'Import'))) return;
              const r = await post('/api/planning/allocations/import', { csv, period: d.period, apply: true });
              ov.remove();
              note('Imported ' + r.groups + ' engineer-period group(s)', true);
              onDone();
            } catch (e) { msg.innerHTML = '<span class="bad">' + esc(e.message) + '</span>'; }
          };
          inp.click();
        };
      },
    });
  }

  function assignedQuartersStripHtml(assignedPeriods, curPeriod, label) {
    const list = Array.isArray(assignedPeriods) ? assignedPeriods : [];
    if (!list.length) return '';
    return '<div class="pl-qstrip"><span class="pl-qlbl">' + esc(label) + '</span>' +
      list.map(q => {
        const parts = [];
        if (q.actualCount > 0) parts.push(q.actualCount + ' actual');
        if (q.planCount > 0) parts.push(q.planCount + ' ' + (q.planCount === 1 ? 'plan' : 'plans'));
        const tip = q.period + '|Actual: ' + q.actualCount + ' (' + q.actualPct + '%)|Saved plans: ' + q.planCount + (q.draftCount ? ' (' + q.draftCount + ' draft)' : '') + ' (' + q.planPct + '%)|Total: ' + q.totalPct + '%|Click to view';
        const cls = 'pl-qpill' + (q.period === curPeriod ? ' on' : (q.isUpcoming ? ' up' : ''));
        return '<button type="button" class="' + cls + '" data-aqjump="' + esc(q.period) + '" data-tip="' + esc(tip) + '">' +
          '<b>' + esc(q.period) + '</b> ' +
          (q.isUpcoming && q.period !== curPeriod ? '<span class="pl-qpup">Upcoming</span> ' : '') +
          '<span>' + esc(parts.join(' + ')) + ' &middot; ' + q.totalPct + '%</span></button>';
      }).join('') +
      '</div>';
  }

  async function pageAllocations() {
    const qs = new URLSearchParams();
    if (plState.period) qs.set('period', plState.period);
    if (plState.dept !== 'All') qs.set('department', plState.dept);
    if (plState.section !== 'All') qs.set('section', plState.section);
    if (plState.includeUnapproved) qs.set('unapproved', '1');
    qs.set('planMode', plState.planMode);
    const d = await api('/api/planning/allocations?' + qs.toString());
    plState.period = d.period;

    // Non-manager Engineer view
    if (d.selfOnly) {
      const own = d.engineers[0];
      const req = own ? own.request : null;
      const canSub = req && (req.status === 'Requested' || req.status === 'Rejected');
      const ownPlans = (own && own.planAllocations) || [];
      const curChips = []
        .concat(((own && own.allocations) || []).map(actualChipHtml))
        .concat(ownPlans.map(p => planChipHtml(p, false)));
      const otherUp = (d.assignedPeriods || []).filter(x => x.period !== d.period);
      const otherHint = !curChips.length && otherUp.length
        ? '<p class="lead" style="margin-top:6px">You have assignments in <b>' + esc(otherUp.map(x => x.period).join(', ')) + '</b> &mdash; click a quarter pill above to jump there.</p>'
        : '';
      const curHtml = curChips.length
        ? curChips.join(' ')
        : '<span class="nv">No allocation recorded yet for ' + esc(d.period) + '.</span>';
      const ownActPct = own ? (own.actualAllocPct != null ? own.actualAllocPct : own.allocPct) : 0;
      const ownPlPct = own ? (own.planAllocPct || 0) : 0;
      const ownHead = ownPlPct > 0
        ? ('Current projects (' + (own ? own.allocPct : 0) + '% occupied: ' + ownActPct + '% actual + ' + ownPlPct + '% planned &middot; ' + (own ? own.freePct : 100) + '% free)')
        : ('Current projects (' + (own ? own.allocPct : 0) + '% allocated &middot; ' + (own ? own.freePct : 100) + '% free)');
      const hasActPl = ownPlans.some(p => p.status !== 'Draft');
      const hasDrfPl = ownPlans.some(p => p.status === 'Draft');
      const ownLeg = ownPlans.length
        ? '<div class="pl-srcleg" style="margin-top:6px"><span><span class="pl-src src-act">Actual</span> Confirmed allocation</span>' +
          (hasActPl ? '<span><span class="pl-src src-plan">Plan · Active</span> Auto-synced Active project plan</span>' : '') +
          (hasDrfPl ? '<span><span class="pl-src src-draft">Plan · Draft</span> Auto-synced Draft plan (reserves capacity; notifies when Active)</span>' : '') +
          '</div>'
        : '';
      let reqHtml = '';
      if (canSub) {
        const bCls = req.status === 'Rejected' ? 'sent' : 'gfb';
        reqHtml = '<div class="' + bCls + '">' +
          (req.status === 'Rejected' ? '<b>Returned by manager:</b> ' + esc(req.decisionComment) : '<b>Manager requested your ' + esc(d.period) + ' allocation update</b>' + (req.note ? ' — ' + esc(req.note) : '')) +
          '</div><button class="btn pri" id="alSelfBtn">' + (req.status === 'Rejected' ? 'Revise &amp; resubmit' : 'Fill allocation form') + '</button>';
      } else if (req && req.status === 'Submitted') {
        reqHtml = '<div class="gfb">Submitted for manager approval on ' + esc(req.submittedAt || '') + '.</div>';
      } else if (req && req.status === 'Approved') {
        reqHtml = '<p class="lead">Latest update approved on ' + esc(req.decidedAt || '') + (req.decisionComment ? ' (' + esc(req.decisionComment) + ')' : '') + '.</p>';
      } else {
        reqHtml = '<p class="lead">Your manager updates allocations directly and will send a bell request here if they need your input.</p>';
      }
      $('#view').innerHTML =
        '<h2 class="pg">My Allocation &mdash; ' + esc(d.period) + '</h2>' +
        plTabs('allocations') +
        '<div class="flt"><label>Quarter ' + quarterControl('alPer', d.period, d.periods) + '</label></div>' +
        assignedQuartersStripHtml(d.assignedPeriods, d.period, 'Assigned quarters:') +
        '<div class="card"><h3>' + ownHead + '</h3><p>' + curHtml + '</p>' + otherHint + ownLeg + reqHtml + '</div>';
      $('#alPer').onchange = e => { plState.period = e.target.value; pageAllocations(); };
      bindQuarterControl(d.period, p => { plState.period = p; pageAllocations(); });
      document.querySelectorAll('[data-aqjump]').forEach(b => {
        b.onclick = () => { plState.period = b.dataset.aqjump; pageAllocations(); };
      });
      if ($('#alSelfBtn')) $('#alSelfBtn').onclick = () => {
        const seed = (req && req.submittedItems && req.submittedItems.length) ? req.submittedItems : (own ? own.allocations : []);
        editAllocModal('Submit ' + d.period + ' allocation', seed, {
          knownProjects: d.knownProjects,
          text: 'List your projects and % share for ' + d.period + '. Takes ~10 seconds — your manager will review and approve.',
          withComment: true, commentLabel: 'Note to manager (optional)', commentPh: 'e.g. Starting ramp-up on X5H in May', ok: 'Submit for approval',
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
      const actChips = (e.allocations || []).map(actualChipHtml);
      const plChips = (e.planAllocations || []).map(p => planChipHtml(p, true));
      const chips = actChips.concat(plChips).join(' ') || '<span class="nv">Free (0%)</span>';
      const eActPct = e.actualAllocPct != null ? e.actualAllocPct : e.allocPct;
      const ePlPct = e.planAllocPct || 0;
      const reqSt = e.request ? '<span class="pl-risk ' + (e.request.status === 'Submitted' ? 'r-blu' : e.request.status === 'Rejected' ? 'r-red' : e.request.status === 'Requested' ? 'r-amb' : 'r-ok') + '">' + esc(e.request.status) + '</span>' : '';
      return '<tr><td class="l">' + plEngAv(e.name) + '<b>' + esc(e.name) + '</b> <small class="nv">(' + esc(e.code) + ')</small></td>' +
        '<td>' + esc(e.department === 'Default' ? e.section : e.department + '/' + e.section) + '</td>' +
        '<td class="l">' + chips + '</td>' +
        '<td>' + stackedAllocBarHtml(eActPct, ePlPct) + allocBreakdownText(eActPct, ePlPct, e.freePct) + '</td>' +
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
        '<div class="legend"><span><i style="background:#38bdf8"></i>Effective Supply (EM)</span><span><i style="background:#059669"></i>Demand (&lt;80%)</span><span><i style="background:#f59e0b"></i>Demand (80–100%)</span><span><i style="background:#e11d48"></i>Over capacity (&gt;100%)</span></div>' +
        '<details class="pl-help" style="margin-top:10px"><summary>How Supply vs. Demand is calculated</summary><div class="pl-hgrid">' +
          '<div><b>Effective Supply (EM / quarter)</b><p><code>&Sigma;(skill multiplier) &times; 3 months</code> across engineers in the current filter.</p></div>' +
          '<div><b>Demand (EM / quarter)</b><p>Pro-rated effort from overlapping public <b>Active</b> &amp; <b>Draft</b> plans: <code>effortEm &times; (overlapMonths / targetMonths)</code> using <code>B/M/E</code> thirds across quarter boundaries (e.g., <b>Feb/M</b> 3m = <code>1.67m</code> in Q1 + <code>1.33m</code> in Q2).</p></div>' +
          '<div><b>Utilization %</b><p><code>Demand / Supply &times; 100</code>. Above 100% indicates a skill bottleneck requiring re-prioritization, cross-section help, or upskilling.</p></div>' +
        '</div></details></div>'
      : '';

    $('#view').innerHTML =
      '<h2 class="pg">Resource planning &mdash; Allocations</h2>' +
      '<p class="lead">Lightweight quarterly % allocation (no timesheets). Update directly, copy from last quarter, import CSV, or request engineer self-updates for your approval.</p>' +
      plTabs('allocations') +
      '<div class="pl-barcard">' +
        '<div class="pl-bgrp"><label>Quarter ' + quarterControl('alPer', d.period, d.periods) + '</label>' +
        (d.departments.length > 1 ? '<label>Department <select id="alDep"><option>All</option>' + d.departments.map(x => '<option' + (x === plState.dept ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label>' : '') +
        '<label>Section <select id="alSec"><option>All</option>' + d.sections.map(x => '<option' + (x === plState.section ? ' selected' : '') + '>' + esc(x) + '</option>').join('') + '</select></label></div>' +
        '<div class="pl-bgrp">' + unappSegHtml() +
        planModeSegHtml() +
        '<button class="btn" id="alPrevForm">Preview engineer form</button>' +
        '<button class="btn" id="alXlsx">Excel</button>' +
        '<button class="btn" id="alCopy">Copy from ' + esc(d.prevPeriod) + '</button>' +
        '<button class="btn" id="alImp">Import CSV...</button><input type="file" id="alImpFile" accept=".csv,text/csv" hidden>' +
        '<button class="btn pri" id="alReqAll">Request team update</button></div>' +
      '</div>' +
      assignedQuartersStripHtml(d.assignedPeriods, d.period, 'My assigned quarters:') +
      provisionalBannerHtml(d) +
      pendHtml +
      allocLegendHtml() +
      '<div class="tblw"><table><thead><tr><th class="l">Engineer</th><th>Scope</th><th class="l">Projects (%)</th><th>Total</th><th>Update status</th><th></th></tr></thead><tbody>' +
      (rowsHtml || '<tr><td colspan="6" class="nv">No engineers in scope</td></tr>') +
      '</tbody></table></div>' +
      '<div style="margin-top:16px">' + sdHtml + '</div>';

    $('#alPer').onchange = e => { plState.period = e.target.value; pageAllocations(); };
    bindQuarterControl(d.period, p => { plState.period = p; pageAllocations(); });
    document.querySelectorAll('[data-aqjump]').forEach(b => {
      b.onclick = () => { plState.period = b.dataset.aqjump; pageAllocations(); };
    });
    if ($('#alDep')) $('#alDep').onchange = e => { plState.dept = e.target.value; plState.section = 'All'; pageAllocations(); };
    $('#alSec').onchange = e => { plState.section = e.target.value; pageAllocations(); };
    bindUnappSeg(() => pageAllocations());
    bindPlanModeSeg(() => pageAllocations());
    document.querySelectorAll('[data-open-plan]').forEach(el => {
      el.onclick = () => {
        plState.est = null;
        plState.estId = Number(el.dataset.openPlan);
        location.hash = '#planning/estimator';
      };
    });
    $('#alXlsx').onclick = () => {
      const aRows = [['Code', 'Name', 'Email', 'Department', 'Section', 'Source', 'Project', 'Allocation %', 'Actual %', 'Saved Plan %', 'Total %', 'Free %', 'Update Status']];
      d.engineers.forEach(e => {
        const st = e.request ? e.request.status : '';
        const eActPct = e.actualAllocPct != null ? e.actualAllocPct : e.allocPct;
        const ePlPct = e.planAllocPct || 0;
        const acts = e.allocations || [];
        const pls = e.planAllocations || [];
        if (!acts.length && !pls.length) {
          aRows.push([e.code, e.name, e.email || '', e.department, e.section, '', '', 0, 0, 0, 0, 100, st]);
        } else {
          acts.forEach(a => aRows.push([e.code, e.name, e.email || '', e.department, e.section, 'Actual', a.project, a.pct, eActPct, ePlPct, e.allocPct, e.freePct, st]));
          pls.forEach(p => aRows.push([e.code, e.name, e.email || '', e.department, e.section, 'Saved Plan (' + p.status + ')', p.project, p.pct, eActPct, ePlPct, e.allocPct, e.freePct, st]));
        }
      });
      const sdRows = [['Skill', 'Name', 'Effective Supply (EM)', 'Free Supply (EM)', 'Demand (EM)', 'Utilization %', 'Status']];
      d.supplyDemand.forEach(s => sdRows.push([s.skill, s.name, s.supplyEm, s.freeEm, s.demandEm, s.utilPct, s.demandEm > s.supplyEm ? 'Over capacity' : s.utilPct >= 80 ? 'Watch' : 'Healthy']));
      dlBlob(XL.blobSheets([
        { name: 'Allocations ' + d.period, title: 'Quarterly Allocations — ' + d.period, subtitle: 'Exported ' + new Date().toLocaleString() + '  |  ' + d.engineers.length + ' engineer(s)', rows: aRows },
        { name: 'Supply vs Demand', title: 'Supply vs. Demand — ' + d.period, subtitle: 'Effective EM capacity per quarter vs Active + Draft project demand', rows: sdRows },
      ]), 'allocations_' + d.period + '.xlsx');
    };
    $('#alPrevForm').onclick = () => {
      editAllocModal('Preview: Engineer self-update form (' + d.period + ')', [{ project: (d.knownProjects && d.knownProjects[0]) || 'RCAR-X5H', pct: 75 }, { project: 'Support', pct: 25 }], {
        knownProjects: d.knownProjects,
        readOnly: true,
        previewBanner: '<div class="gfb"><b>Preview only:</b> Engineers receive a bell To-do, enter their project names (autocomplete enabled), click quick % presets (0/25/50/75/100%), add an optional note, and click <b>Submit for approval</b>.</div>',
        text: 'Read-only preview of what an engineer sees when you click "Request update".',
        withComment: true, commentLabel: 'Note to manager (optional)', commentPh: 'e.g. Starting ramp-up on X5H in May', ok: 'Close preview',
      });
    };
    $('#alCopy').onclick = async () => {
      if (!(await mConfirm('Copy allocations', 'Copy ' + d.prevPeriod + ' allocations into ' + d.period + ' for engineers with no ' + d.period + ' entries yet?', 'Copy'))) return;
      try { const r = await post('/api/planning/allocations/copy-prev', { fromPeriod: d.prevPeriod, period: d.period, overwrite: false }); note('Copied ' + r.copied + ' engineer(s)', true); pageAllocations(); } catch (e) { note(e.message, false); }
    };
    $('#alImp').onclick = () => openCsvImportModal(d, pageAllocations);
    $('#alReqAll').onclick = async () => {
      const rv = await mDialog({
        title: 'Request allocation update',
        text: 'Sends a bell To-do request to all engineers in your scope for ' + d.period + '.\nEach engineer fills: Project name(s), quick % preset (0/25/50/75/100%), and an optional note — then submits for your approval.',
        ok: 'Send requests',
        fields: [{ id: 'n', label: 'Message to engineers (optional)', type: 'textarea', placeholder: 'e.g. Please confirm your Q2 projects before Friday' }],
      });
      if (!rv) return;
      try { const r = await post('/api/planning/allocations/request-update', { period: d.period, all: true, note: rv.n }); note('Requested update from ' + r.requested + ' engineer(s)', true); pageAllocations(); } catch (e) { note(e.message, false); }
    };
    document.querySelectorAll('[data-alrq]').forEach(b => {
      b.onclick = async () => {
        const code = b.dataset.alrq;
        const rv = await mDialog({
          title: 'Request update — ' + code,
          text: 'Ask this engineer to report their ' + d.period + ' projects & % allocation (with optional note) for your approval.',
          ok: 'Send request',
          fields: [{ id: 'n', label: 'Message (optional)', type: 'textarea' }],
        });
        if (!rv) return;
        try { await post('/api/planning/allocations/request-update', { period: d.period, codes: [code], note: rv.n }); note('Request sent to ' + code, true); pageAllocations(); } catch (e) { note(e.message, false); }
      };
    });
    document.querySelectorAll('[data-aled]').forEach(b => {
      b.onclick = () => {
        const eng = d.engineers.find(x => x.code === b.dataset.aled);
        if (!eng) return;
        const pls = eng.planAllocations || [];
        const planBanner = pls.length
          ? '<div class="pl-planinfo"><b>Auto-synced saved plans (read-only):</b> ' +
              pls.map(p => '<span class="pl-chip is-plan' + (p.status === 'Draft' ? ' is-draft' : '') + '"><span class="pl-src ' + (p.status === 'Draft' ? 'src-draft' : 'src-plan') + '">' + (p.status === 'Draft' ? 'Plan · Draft' : 'Plan · Active') + '</span>' + esc(p.project) + ' <b>' + p.pct + '%</b></span>').join(' ') +
              '<div style="margin-top:4px"><small>Adding the same project name below as <b>Actual</b> replaces its Saved Plan estimate (no double-counting).</small></div></div>'
          : '';
        editAllocModal('Edit Actual allocation — ' + eng.name + ' (' + d.period + ')', eng.allocations, {
          knownProjects: d.knownProjects, ok: 'Save Actual allocation',
          previewBanner: planBanner,
          onSubmit: items => post('/api/planning/allocations/save', { code: eng.code, period: d.period, items }),
        }).then(v => { if (v) { note('Updated Actual allocation for ' + eng.name, true); pageAllocations(); } });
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
          knownProjects: d.knownProjects, withComment: true, commentLabel: 'Comment (optional)', ok: 'Approve',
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
    const raw = String(tab || '');
    const sl = raw.indexOf('/');
    const subTab = sl < 0 ? raw : raw.slice(0, sl);
    const subArg = sl < 0 ? '' : raw.slice(sl + 1).trim();
    if (/^\d{4}-Q[1-4]$/.test(subArg)) plState.period = subArg;
    const t = canSeeCap() ? (subTab || 'capacity') : 'allocations';
    if (t === 'estimator') return pageEstimator();
    if (t === 'roadmap') { plState.savedView = 'roadmap'; return pageEstimator(); }
    if (t === 'allocations') return pageAllocations();
    return pageCapacity();
  }

  window.SDX = Object.assign(window.SDX || {}, { planning: pagePlanning });
})();
