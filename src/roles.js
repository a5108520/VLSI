'use strict';
// A person may hold several roles: `role` is the primary one, `extra_roles` (comma separated) the others. Rights are the union of all of them.
const ALL = ['Engineer', 'Approver', 'DeptHead', 'Reviewer', 'Admin'];   // order = which role becomes the primary one (Engineer first: engineers are found by role='Engineer')
const rolesOf = p => {
  if (!p) return [];
  if (Array.isArray(p.roles)) return p.roles;
  const s = new Set([p.role]); String(p.extra_roles || '').split(',').filter(Boolean).forEach(x => s.add(x));
  return ALL.filter(r => s.has(r));
};
const hasRole = (p, r) => rolesOf(p).includes(r);
const split = roles => { const set = ALL.filter(r => roles.includes(r)); return { roles: set, role: set[0], extra: set.slice(1).join(',') }; };
const sqlHas = (role, alias) => { const a = alias ? alias + '.' : ''; return "(" + a + "role='" + role + "' OR instr(',' || " + a + "extra_roles || ',', ',' || '" + role + "' || ',')>0)"; };
module.exports = { ALL, rolesOf, hasRole, split, sqlHas };