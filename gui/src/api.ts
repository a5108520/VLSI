import type {
  CandidateList, ConnectOp, DrawProposal, IpDetail, IpSummary, PlanResult,
  EndpointInfo, FileText, Finding, HierarchyRow, InstanceDetail, InterfaceLink, SchGraph, SourceRef,
  Summary, TraceResult, CheckHelp, Waiver, WaiversInfo,
} from "./types";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type ExportOut = { plan: any; validation: any; files: Record<string, string> };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type FilelistOut = { plan: any; text: string; rows: { path: string; kind: string; reason: string; chain: string[] }[]; unresolved: unknown[]; notes: string[] };
export type { ExportOut, FilelistOut };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/* eslint-disable @typescript-eslint/no-explicit-any */
// the snapshot every read shows (undefined = latest); edits and exports are separate calls
let viewSnapshot: string | undefined;
export function setViewSnapshot(id: string | undefined) { viewSnapshot = id; }
export function getViewSnapshot() { return viewSnapshot; }
const SNAP_FREE = new Set(["app/state", "app/browse", "workspace/text", "workspace/skeleton", "snapshots", "snapshots/diff", "selection_sets", "ip", "stale", "edit/history"]);

/** Download URL of the findings report of the snapshot being viewed (html | csv | json). */
export function reportUrl(format: "html" | "csv" | "json") {
  const q = new URLSearchParams({ format });
  if (viewSnapshot) q.set("snapshot", viewSnapshot);
  return `api/report?${q}`;
}

export interface WorkspaceEntry { path: string; dir: boolean; kind?: string; in_project?: boolean; compiled?: boolean; catalog?: boolean; include_dir?: boolean }
export interface Workspace { root: string; project_file: string; entries: WorkspaceEntry[]; truncated: boolean; catalogs: string[];
  manifest_changed: boolean | null; not_in_project: string[] }
export interface WorkspaceText { rel_path: string; text: string; language: string; sha256: string; in_build: boolean }

export interface AppState { app: boolean; current: string | null; recent: { project: string; name: string }[] }
export interface AppBrowse { path: string; parent: string | null; dirs: string[]; files: { name: string; kind: string }[]; roots: string[] }

export interface PathsResult {
  sources: number; destinations: number; sources_truncated: boolean; destinations_truncated: boolean;
  found: number; unconnected_pairs: number; truncated: boolean; paths: TraceResult[];
}

async function get<T>(path: string, params: Record<string, string | number | boolean | undefined> = {}): Promise<T> {
  if (viewSnapshot && params.snapshot === undefined && !SNAP_FREE.has(path) && !path.startsWith("ip/")) params = { ...params, snapshot: viewSnapshot };
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
  const r = await fetch(`api/${path}${q.toString() ? "?" + q : ""}`);
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`api/${path}${path === "waivers" && viewSnapshot ? "?snapshot=" + viewSnapshot : ""}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

export const api = {
  summary: () => get<Summary>("summary"),
  hierarchy: (root: string | undefined, depth: number) =>
    get<HierarchyRow[]>("hierarchy", { root, depth, group: false }),
  instance: (path: string) => get<InstanceDetail>("instance", { path }),
  graph: (scope: string, expand: string[] = [], detail = false) =>
    get<SchGraph>("graph", { scope, expand: expand.join(","), max_nodes: 500, detail }),
  endpoint: (path: string) => get<EndpointInfo>("endpoint", { path }),
  trace: (endpoint: string, direction: string, collapse: boolean, resolved: boolean, depth = 10) =>
    get<TraceResult>("trace", { endpoint, direction, collapse, resolved, depth, max_nodes: 500 }),
  source: (object: string) => get<SourceRef>("source", { object }),
  file: (rel_path: string) => get<FileText>("file", { rel_path }),
  files: () => get<{ rel_path: string; language: string; origin: string; writable: boolean; size_bytes: number }[]>("files"),
  findings: () => get<Finding[]>("findings"),
  checks: () => get<CheckHelp[]>("checks"),
  appState: () => get<AppState>("app/state"),
  appBrowse: (path?: string) => get<AppBrowse>("app/browse", { path }),
  appOpen: (project: string, rebuild = false) => post<{ project: string; compiled: boolean }>("app/open", { project, rebuild }),
  appNew: (b: { filelist: string; top: string; name?: string; folder?: string }) => post<{ project: string; created: string }>("app/new", b),
  waivers: () => get<WaiversInfo>("waivers"),
  addWaiver: (w: Waiver) => post<WaiversInfo>("waivers", w),
  interfaceLinks: () => get<InterfaceLink[]>("interface_links"),
  ipList: (search?: string) => get<{ ips: IpSummary[]; problems: { path: string; message: string }[] }>("ip", { search }),
  ipGet: (name: string, version?: string) => get<IpDetail>(`ip/${encodeURIComponent(name)}`, { version }),
  candidates: (port: string, q?: string) => get<CandidateList>("candidates", { port, limit: 15, q }),
  plan: (op: ConnectOp) => post<PlanResult>("edit/plan", { operations: [op], validate_plan: true }),
  planOps: (operations: Record<string, unknown>[], accept_new_findings = false) =>
    post<PlanResult>("edit/plan", { operations, validate_plan: true, accept_new_findings }),
  propose: (b: { from_pin: string; to_pin: string; scope: string; net_name?: string | null; bits?: string | null;
                 new_pin?: { name?: string; width?: number } | null }) => post<DrawProposal>("connect/propose", b),
  apply: (plan_id: string, override_reason?: string) =>
    post<{ applied: boolean; files: string[]; override?: boolean }>("edit/apply", { plan_id, confirm: true, override_reason }),
  workspace: () => get<Workspace>("workspace"),
  wsFolder: (path: string) => post<{ created: string }>("workspace/folder", { path }),
  wsFile: (path: string, text?: string) => post<{ created: string }>("workspace/file", { path, text: text ?? null }),
  wsText: (path: string) => get<WorkspaceText>("workspace/text", { path }),
  wsSave: (path: string, text: string, base_sha256: string) => post<{ saved: string }>("workspace/save", { path, text, base_sha256 }),
  overrideCheck: (plan_id: string) => get<{ validated: boolean; allowed: boolean; blockers: string[] }>(`edit/plans/${plan_id}/override`),
  recompile: (checkpoint = false) => post<{ snapshot_id: string; status: string; findings: number }>("recompile", { checkpoint }),
  search: (q: string) => get<any>("search", { q, limit: 3000 }),
  /** Write search results to a file and download it (every hit, or only `paths`). Resolves to the row count. */
  exportSearch: async (query: string, format: string, paths: string[] | null, filename: string): Promise<number> => {
    const snapshot = viewSnapshot;
    const r = await fetch(`api/search/export`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, format, paths, filename, ...(snapshot ? { snapshot } : {}) }) });
    if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail ?? m; } catch { /* not json */ } throw new Error(m); }
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = `${filename}.${format}`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    return Number(r.headers.get("X-Row-Count") ?? 0);
  },
  impact: (paths: string[]) => post<any>("search/impact", { paths }),
  saveBulk: (name: string, paths: string[], query: string) => post<{ name: string; count: number }>("bulk_selections", { name, paths, query }),
  completions: (rel_path: string) => get<import("./editorIntel").Completions>("completions", { rel_path }),
  symbol: (rel_path: string, line: number, col: number) => get<any>("symbol", { rel_path, line, col }),
  definitions: () => get<any[]>("definitions"),
  snapDiff: (a: string, b: string) => get<any>("snapshots/diff", { a, b }),
  path: (src: string, dst: string) => get<TraceResult>("path", { src, dst }),
  paths: (src: string, dst: string) => get<PathsResult>("paths", { src, dst }),
  history: () => get<any[]>("edit/history"),
  revert: (plan_id: string) => post<{ reverted: boolean; files: string[] }>("edit/revert", { plan_id, confirm: true }),
  stale: () => get<{ snapshot_id: string; changed: { rel_path: string; state: string }[] }>("stale"),
  snapshots: () => get<{ snapshot_id: string; status: string; project_name: string; top: string; created_at: string; checkpoint?: boolean; checkpoint_at?: string }[]>("snapshots"),
  exportPlan: (b: Record<string, unknown>) => post<ExportOut>("export/plan", b),
  exportRun: (b: Record<string, unknown>) => post<ExportOut>("export/run", b),
  exportValidate: (b: Record<string, unknown>) => post<ExportOut>("export/validate", b),
  filelist: (b: Record<string, unknown>) => post<FilelistOut>("filelist", b),
  selectionSets: () => get<{ name: string; entries: string[] }[]>("selection_sets"),
  saveSet: (name: string, entries: string[]) => post<{ name: string }>("selection_sets", { name, entries }),
  exportExplain: async (file: string, select: string[]) => {
    const q = new URLSearchParams({ file }); select.forEach((s) => q.append("select", s));
    const r = await fetch(`api/export/explain?${q}`);
    if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({}))).detail ?? r.statusText);
    return r.json() as Promise<{ file: string; included: boolean; chain: string[] }>;
  },
};
