import type { LogicResp } from "./logicTypes";
import type {
  CandidateList, ConnectOp, DrawProposal, FsBrowseResult, IpDetail, IpSummary, PlanResult,
  EndpointInfo, FileText, FindingsPage, FindingsQuery, FindingsSummary, HierarchyRow, InstanceDetail, InterfaceLink, SchGraph, SourceRef,
  Summary, TraceResult, CheckHelp, Waiver, WaiversInfo,
} from "./types";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type ExportOut = { plan: any; validation: any; files: Record<string, string> };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type FilelistOut = { plan: any; text: string; rows: { path: string; kind: string; reason: string; chain: string[] }[]; unresolved: unknown[]; notes: string[];
  paths?: { style: string; variables: Record<string, string>; unmapped: string[]; suggestion: { name: string; folder: string } | null; written_variables: Record<string, string> } | null };
export type { ExportOut, FilelistOut };

export interface IoCell { value: string | null; source: string; status: string; rule: string | null; note: string; candidates: any[] }
export interface IoRow { port: string; direction: string | null; width: number | null; in_rtl: boolean; new_in_rtl?: boolean; reach?: number; cells: Record<string, IoCell> }
export interface IoLevel { id?: string; name: string; kind: string; copies: string[]; rtl: string | null; columns?: string; column_names?: string[]; depth?: number | null }
export interface IoStructure { mode: "rtl" | "virtual"; levels: IoLevel[]; module_names: string[]; module?: string; prototype?: string;
  instances?: IoInstance[]; rtl_parents?: string[]; selected?: string[]; module_instances?: string[] }
export interface IoInstance { path: string; suffix: string; real?: string | null; copies?: Record<string, string> }
export interface IoLink { port: string; name: string; direction: string; width: number | null; net: string | null;
  peers: { instance: string; rel?: string; port: string; direction: string; direct: boolean }[]; parent_port: string | null; tied: string | null;
  bound_bits: number; status: string[]; logic?: { drives: boolean; reads: boolean };
  trace?: IoHop[]; levels?: number; ends?: string[]; top_pin?: string | null }
export interface IoReach { levels: { level: number; id: string | null; name: string; kind: string; cols: string; label: string; fill: string[]; top: string[] }[];
  rtl: Record<string, { level: number; exact: boolean; how: string }>; set: Record<string, number> }
export interface IoHop { level: number; instance: string; port: string; scope: string | null; net: string | null;
  peers: { instance: string; rel?: string; port: string; direction: string; direct: boolean }[]; parent_port: string | null;
  tied: string | null; status: string[] }
export interface IoState { module: string; instances: IoInstance[]; columns: string[]; rows: IoRow[]; structure?: IoStructure | null;
  baseline: { path: string; problems: string[] } | null; rulesets: any[]; boundaries: Record<string, { kind: string; name: string }>;
  handoff: Record<string, string>[]; skipped: { port: string; reason: string }[]; snapshot: string }
export interface IoOut { state: IoState; summary: any; stale_snapshot: boolean; new_ports?: string[]; rtl_differences?: Record<string, number>; result?: any }
export interface IoDiff { kind: string; port: string | null; message: string; to?: string; column?: string; rtl?: any }
export interface IoFinding { layer: number; severity: string; row: string | null; column: string | null; message: string; rule: string | null }
export interface IoValidation { ok: boolean; counts: Record<string, number>; findings: IoFinding[]; layers: Record<string, Record<string, number>> }
export interface IoModule { module: string; instances: string[]; ancestors: string[]; has_state: boolean; snapshot: string }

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
const SNAP_FREE = new Set(["help", "app/state", "app/browse", "fs/browse", "workspace/text", "workspace/skeleton", "snapshots", "snapshots/diff", "selection_sets", "ip", "stale", "edit/history", "review/reports", "ecr"]);

/** A review report (POST /api/review): every change since a build, each file by SoC Builder / outside SoC Builder. */
export interface ReviewResult {
  folder: string; html: string; title: string;
  compared: { from: { snapshot: string; built: string; what: string }; to: string };
  summary: { files: number; by_socbuilder: number; outside_socbuilder: number; added_lines: number; removed_lines: number };
  files: { path: string; status: string; added: number; removed: number; source: string; diff: string }[];
  by_ref?: { ref: string; change_sets: string[]; files: string[]; link: string | null }[];
  equivalence?: { summary: EquivResult["summary"]; folder: string; scope: string; modules: EquivModule[] };
}
/** POST /api/equiv: each changed module compared before / now (its sub-instances as black boxes). */
export interface EquivModule { module: string; language: string; verdict: "EQUIVALENT" | "NOT PROVEN" | "INTERFACE CHANGED" | "NOT CHECKED";
  reason: string; params: Record<string, string>; instances: string[]; black_boxes: string[]; differences: string[]; seconds: number; log?: string | null }
export interface EquivResult { scope: string; folder: string; seconds: number; notes: string[];
  compared: { from: { snapshot: string; what: string } };
  summary: { EQUIVALENT: number; "NOT PROVEN": number; "INTERFACE CHANGED": number; "NOT CHECKED": number; unchanged: number };
  modules: EquivModule[] }
export interface ReviewRow { name: string; folder: string; title?: string; created?: string; summary?: Partial<ReviewResult["summary"]> }
/** The report.html of a change report folder, served by the API (add ?ecr=ECR0001 to open it filtered). */
export function reviewPageUrl(folder: string) { return `api/review/page?folder=${encodeURIComponent(folder)}`; }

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

/** Some RTL is missing: undefined modules (with where they are instantiated) / listed files not on disk. */
/** VHDL-93 case statements GHDL rejects: option 1 (fix the RTL) or option 2 (the designer agrees to SoC Builder's rewrite). */
export interface NeedsCompat { case_statements: string[]; suggestions: string[] }
export interface NeedsBlackbox {
  modules: { name: string; used_at: string[] }[]; missing_files: string[];
  other_errors?: { count: number; first: string[] };   // errors black boxes do not fix
}
export interface AppOpened {
  project: string; compiled: boolean; stale?: InputStale | null; needs_blackbox?: NeedsBlackbox | null; log?: string | null;
  needs_compat?: NeedsCompat | null;
}

/** The design changed since its last build (POST /api/app/open on a project with a database). */
export interface InputStale { up_to_date: boolean; reason: string; changed: string[]; changed_count: number }

/** GET /api/app/progress: the running (or last) compile of File > Open / New project. */
export interface AppProgress {
  running: boolean; project: string | null; stage: string; lines: string[];
  log: string | null; error: string | null; elapsed: number; cancelled?: boolean;
  needs_compat?: NeedsCompat | null;   // found by the VHDL step of the running compile: asked at once
}

export interface AppState { app: boolean; current: string | null; demo?: string | null; recent: { project: string; name: string }[] }
export interface AppBrowse { path: string; parent: string | null; dirs: string[]; files: { name: string; kind: string }[]; roots: string[] }

export interface PathsResult {
  sources: number; destinations: number; sources_truncated: boolean; destinations_truncated: boolean;
  found: number; unconnected_pairs: number; truncated: boolean; paths: TraceResult[];
}

/** A design snapshot: checkpoint (Build & Check, kept), auto (an applied change, auto snapshot on), working (replaced by the next compile). */
/** A stored time (UTC, ISO) in this computer's time zone, as everywhere in the app: 2026-12-12 09:04:46. */
export function localTime(iso: string | null | undefined, seconds = true): string {
  if (!iso) return "";
  const d = new Date(iso); const p = (n: number) => String(n).padStart(2, "0");
  if (isNaN(d.getTime())) return iso;
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}${seconds ? `:${p(d.getSeconds())}` : ""}`;
}
/** When a snapshot was made, as the toolbar's Snapshot list shows it. */
export function snapTime(s: { checkpoint_at?: string; at?: string; created_at: string }): string { return localTime(s.checkpoint_at ?? s.at ?? s.created_at); }

export interface SnapRow { snapshot_id: string; status: string; project_name: string; top: string; created_at: string;
  kind: "checkpoint" | "auto" | "working"; checkpoint?: boolean; checkpoint_at?: string; at?: string; recipe?: string; protected?: string | null; bytes?: number }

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

async function post<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const r = await fetch(`api/${path}${path === "waivers" && viewSnapshot ? "?snapshot=" + viewSnapshot : ""}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

async function put<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`api/${path}`, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

async function del<T>(path: string, params: Record<string, string | number | boolean | undefined> = {}): Promise<T> {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
  const r = await fetch(`api/${path}${q.toString() ? "?" + q : ""}`, { method: "DELETE" });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not json */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return r.json() as Promise<T>;
}

/** New IP wizard: files (none = an empty template), top module, identity, the edited ip.yaml, the catalog folder */
export interface IpNewBody { rtl_text?: string | null; files: string[]; module: string; name: string; version: string; vendor: string | null;
  description: string; manifest_text: string | null; catalog: string | null }
export interface IpNewInfo { text: string; key: string; name: string; version: string; module: string; files: string[];
  ports: number; parameters: number; interfaces: string[]; required: number;
  issues: { severity: string; code: string; message: string }[]; ok: boolean }

/** The output run of the Export window (out/out_<what>_<date>/), shared with the Change report / Equivalence panels. */
let currentRun: string | null = null;
export const outputRun = { get: () => currentRun, set: (p: string | null) => { currentRun = p; } };

export const api = {
  summary: () => get<Summary>("summary"),
  hierarchy: (root: string | undefined, depth: number) =>
    get<HierarchyRow[]>("hierarchy", { root, depth, group: false }),
  hierarchySearch: (q: string, limit = 300) =>
    get<{ rows: HierarchyRow[]; matches: number; truncated: boolean }>("hierarchy/search", { q, limit }),
  instance: (path: string) => get<InstanceDetail>("instance", { path }),
  instanceConnectivity: (
    path: string,
    mode: "resolved" | "direct" = "resolved",
    opts?: { max_rows?: number; max_peers_per_port?: number; ignore_clk_rst?: boolean },
  ) =>
    get<import("./types").InstanceConnectivity>("instance/connectivity", {
      path,
      mode,
      max_rows: opts?.max_rows,
      max_peers_per_port: opts?.max_peers_per_port,
      ignore_clk_rst: opts?.ignore_clk_rst ? true : undefined,
    }),
  graph: (scope: string, expand: string[] = [], detail = false) =>
    get<SchGraph>("graph", { scope, expand: expand.join(","), max_nodes: 500, detail }),
  /** The operator-level logic graph of one instance (extracted on demand, cached on the server). `only` continues after a boundary. */
  logic: (instance: string, opts: { maxOps?: number; only?: string[]; skip?: string[] } = {}) =>
    get<LogicResp>("logic", { instance, max_ops: opts.maxOps, only: opts.only?.join(","), skip: opts.skip?.join(",") }),
  endpoint: (path: string) => get<EndpointInfo>("endpoint", { path }),
  trace: (
    endpoint: string,
    direction: string,
    collapse: boolean,
    resolved: boolean,
    depth = 10,
    max_nodes = 500,
    opts?: { bits?: string; stop_at_ff?: boolean; ignore_clk_rst?: boolean },
  ) =>
    get<TraceResult>("trace", {
      endpoint,
      direction,
      collapse,
      resolved,
      depth,
      max_nodes,
      bits: opts?.bits || undefined,
      stop_at_ff: opts?.stop_at_ff ? true : undefined,
      ignore_clk_rst: opts?.ignore_clk_rst ? true : undefined,
    }),
  source: (object: string) => get<SourceRef>("source", { object }),
  file: (rel_path: string) => get<FileText>("file", { rel_path }),
  files: () => get<{ rel_path: string; language: string; origin: string; writable: boolean; size_bytes: number }[]>("files"),
  findingsSummary: () => get<FindingsSummary>("findings/summary"),
  findingsPage: (opts: FindingsQuery) => get<FindingsPage>("findings/page", { ...opts }),
  checks: () => get<CheckHelp[]>("checks"),
  appState: () => get<AppState>("app/state"),
  appBrowse: (path?: string) => get<AppBrowse>("app/browse", { path }),
  fsBrowse: (opts?: { path?: string; mode?: "dir" | "file"; exts?: string[] }) =>
    get<FsBrowseResult>("fs/browse", {
      path: opts?.path,
      mode: opts?.mode ?? "dir",
      exts: opts?.exts?.length ? opts.exts.join(",") : undefined,
    }),
  appProgress: () => get<AppProgress>("app/progress"),
  appCancel: () => post<{ cancelled: boolean; running: boolean }>("app/cancel", {}),
  appOpen: (project: string, rebuild = false) => post<AppOpened>("app/open", { project, rebuild }),
  appCompat: (project: string) => post<{ project: string; agreed_by: string; agreed_at: string }>("app/compat", { project }),
  appBlackbox: (b: { project: string; modules: string[]; missing_files: string[] }) => post<{ project: string; modules: string[]; missing_files: string[] }>("app/blackbox", b),
  appNew: (b: { filelist: string; top: string; name?: string; folder?: string }) => post<AppOpened & { created: string }>("app/new", b),
  appNewEmpty: (b: { folder: string; top?: string; name?: string }) => post<AppOpened & { created: string }>("app/new-empty", b),
  waivers: () => get<WaiversInfo>("waivers"),
  addWaiver: (w: Waiver) => post<WaiversInfo>("waivers", w),
  deleteWaiver: (index: number) => del<WaiversInfo>(`waivers/${index}`),
  updateWaiver: (index: number, patch: { reason?: string; where?: string; until?: string; by?: string }) =>
    put<WaiversInfo>(`waivers/${index}`, patch),
  pruneWaivers: () => post<WaiversInfo>("waivers/prune", {}),
  addWaiverFile: (path: string, idempotent = false) => post<WaiversInfo>("waivers/files", { path, idempotent }),
  deleteWaiverFile: (path: string) => del<WaiversInfo>("waivers/files", { path }),
  interfaceLinks: () => get<InterfaceLink[]>("interface_links"),
  ipList: (search?: string) => get<{ ips: IpSummary[]; problems: { path: string; message: string }[] }>("ip", { search }),
  ipGet: (name: string, version?: string) => get<IpDetail>(`ip/${encodeURIComponent(name)}`, { version }),
  ipNewContext: () => get<{ root: string; catalogs: string[]; default_catalog: string; modules: string[] }>("ip/new/context"),
  ipNewModuleFiles: (module: string) => get<{ module: string; files: string[]; languages: string[] }>("ip/new/module-files", { module }),
  ipNewPreview: (body: IpNewBody) => post<IpNewInfo>("ip/new/preview", body),
  ipNew: (body: IpNewBody) => post<IpNewInfo & { dest: string; catalog: string; registered: boolean }>("ip/new", body),
  candidates: (port: string, q?: string) => get<CandidateList>("candidates", { port, limit: 15, q }),
  plan: (op: ConnectOp) => post<PlanResult>("edit/plan", { operations: [op], validate_plan: true }),
  ecrList: (ips = "") => get<{ ecrs: { id: string; title: string; status: string; owner: string; ips: string[]; matches: boolean; mine: boolean }[] }>("spec/ecr", { ips }),
  ecrOpen: (id: string) => get<{ data: Record<string, unknown>; rationale: string; version: string }>("spec/ecr/open", { id }),
  ecrNew: (id: string, title: string) => post<{ id: string }>("spec/ecr/new", { id, title }),
  ecrSave: (id: string, data: Record<string, unknown>, rationale: string, version: string) => post<{ version: string }>("spec/ecr/save", { id, data, rationale, version }),
  ecrPreview: (id: string) => get<{ html: string }>("spec/ecr/preview", { id }),
  ecrExport: (id: string) => post<{ written: string }>("spec/ecr/export", { id }),
  ecrClone: (source: string, id: string) => post<{ id: string }>("spec/ecr/clone", { source, id }),
  ecrExternal: (path: string) => get<{ html: string; folder: string }>("spec/ecr/external", { path }),
  ecrApplied: (id: string) => get<{ applied: number }>("spec/ecr/applied", { id }),
  ecrDelete: (id: string) => del<{ deleted: string }>(`spec/ecr/${encodeURIComponent(id)}`),
  specDelete: (ip: string) => del<{ deleted: string }>(`spec/folder/${encodeURIComponent(ip)}`),
  reuseItems: (kind: string, name: string) => get<{ items: { id: string; kind: string; title: string }[] }>("spec/reuse", { kind, name }),
  reuseCopy: (kind: string, name: string, id: string, to: string) => post<{ text: string }>("spec/reuse/copy", { kind, name, id, to }),
  ecrBlocks: () => get<{ blocks: string[] }>("spec/ecr/blocks"),
  ecrExternalText: (path: string) => get<{ text: string; version: string }>("spec/ecr/external/text", { path }),
  ecrExternalSave: (path: string, text: string, version: string) => post<{ version: string }>("spec/ecr/external/text", { path, id: "rationale", text, version }),
  ecrOverlaps: (id: string) => get<{ overlaps: { id: string; title: string; status: string; owner: string; ips: string[] }[] }>("spec/ecr/overlaps", { id }),
  specImportRegisters: (name: string, text: string) => post<{ table: string; count: number }>("spec/registers/import", { name, text }),
  specList: () => get<{ details: { name: string; kind: string; about: string; modified: number }[]; folder: string; specs: string[]; drafts: string[] }>("spec"),
  specLists: (ip: string) => get<{ ports: Record<string, unknown>[]; blocks: Record<string, unknown>[]; connections: Record<string, unknown>[]; parameters: Record<string, unknown>[]; interfaces: Record<string, unknown>[]; outer: Record<string, unknown>[]; outer_links: Record<string, unknown>[]; version: string }>("spec/lists", { ip }),
  specPreviewSection: (ip: string, id: string, text: string) => post<{ html: string }>("spec/preview-section", { ip, id, text }),
  specImage: (ip: string, name: string, data: string) => post<{ path: string }>("spec/image", { ip, name, data }),
  ioStates: () => get<{ dir: string; states: { module: string }[] }>("io/states"),
  specFor: (instance: string) => get<{ specs: string[] }>("spec/for", { instance }),
  specRtlModules: () => get<{ modules: string[] }>("spec/rtl-modules"),
  specRtlPins: (module: string) => get<{ pins: { name: string; direction: string; width: string }[]; bus: Record<string, unknown>[]; params: { name: string; type: string; value: string }[] }>("spec/rtl-pins", { module }),
  specSaveLists: (ip: string, lists: { ports: unknown[]; blocks: unknown[]; connections: unknown[]; parameters: unknown[]; interfaces: unknown[]; outer: unknown[]; outer_links: unknown[]; version: string }) => post<{ version: string }>("spec/lists", { ip, ...lists }),
  specNew: (ip: string, instance: string | null, draft = false) => post<{ folder: string }>("spec/new", { ip, instance, draft }),
  specImport: (ip: string, instance: string | null) => post<{ folder: string; notes: string[] }>("spec/import", { ip, instance }),
  specSignals: (ip: string) => get<{ signals: { name: string; label: string }[] }>("spec/signals", { ip }),
  specRegisters: (ip: string) => get<{ registers: { offset: string; name: string; bits: string; access: string; reset: string; block: string }[] }>("spec/registers", { ip }),
  specIpBlocks: () => get<{ blocks: Record<string, unknown>[] }>("spec/ip-blocks"),
  specExternal: (path: string) => get<{ html: string; folder: string }>("spec/external", { path }),
  specExternalSections: (path: string) => get<{ sections: { id: string; text: string; version: string }[] }>("spec/external/sections", { path }),
  specExternalSave: (path: string, id: string, text: string, version: string) => post<{ version: string }>("spec/external/section", { path, id, text, version }),
  specCopyIn: (path: string, ip: string) => post<{ folder: string }>("spec/copy-in", { path, ip }),
  specFindInterfaces: (lists: { blocks: unknown[]; interfaces: unknown[]; connections: unknown[] }) => post<{ interfaces: { block: string; row: { name: string; protocol: string; role: string } & Record<string, unknown> }[]; connections: { from: string; to: string; protocol: string; replaces: [string, string][] }[] }>("spec/find-interfaces", lists),
  specShells: (ip: string, vhdl: boolean) => post<{ written: string }>("spec/shells", { ip, vhdl }),
  specCheck: (ip: string, strict = false) => post<{ problems: string[] }>("spec/check", { ip, strict }),
  specRefresh: (ip: string) => post<{ changes: string[] }>("spec/refresh", { ip }),
  specSections: (ip: string) => get<{ sections: { id: string; title: string; type: string; text: string; version: string }[] }>("spec/sections", { ip }),
  specSave: (ip: string, id: string, text: string, version: string) => post<{ version: string }>("spec/section", { ip, id, text, version }),
  specAddSection: (ip: string, id: string, title: string) => post<{ ok: boolean }>("spec/section/add", { ip, id, title }),
  specRemoveSection: (ip: string, id: string) => post<{ ok: boolean }>("spec/section/remove", { ip, id }),
  specPreview: (ip: string) => get<{ html: string }>("spec/preview", { ip }),
  specExport: (ip: string, schematic: unknown) => post<{ written: string }>("spec/export", { ip, schematic }),
  dossier: (body: Record<string, unknown>) => post<{ html: string; written: string | null; scope: string; bytes: number; run: string | null; run_path: string | null }>("export/dossier", body),
    /** Start an output run: <project>/out/out_<what>_<date_time>/ (export/, filelist/, dossier/ inside). */
    outputsRun: (what: string, scope?: string) => post<{ run: string; path: string; index: string }>("outputs/run", { what, scope }),
    /** The output runs in <project>/out, newest first. */
    outputs: () => get<{ root: string; runs: Record<string, unknown>[] }>("outputs"),
  planOps: (operations: Record<string, unknown>[], accept_new_findings = false, validation_scope?: "auto" | "full") =>
    post<PlanResult>("edit/plan", {
      operations,
      validate_plan: true,
      accept_new_findings,
      ...(validation_scope ? { validation_scope } : {}),
    }),
  /** What a running Preview & validate is doing (answers while it runs). */
  editProgress: () => get<{ running: boolean; started: number | null; stage: string; lines: string[]; elapsed: number | null }>("edit/progress"),
  propose: (b: { from_pin: string; to_pin: string; scope: string; net_name?: string | null; bits?: string | null;
                 new_pin?: { name?: string; width?: number } | null }) => post<DrawProposal>("connect/propose", b),
  apply: (plan_id: string, override_reason?: string, trace?: EcrInput) =>
    post<{ applied: boolean; files: string[]; override?: boolean; trace?: EcrTrace | null }>("edit/apply",
      { plan_id, confirm: true, override_reason, refs: composeRefs(trace) || undefined, reason: trace?.reason || undefined }),
  ecrRecord: (ref?: string) => get<EcrRecord>("ecr", { ref }),
  /** Writes the change report (the same as reviewCreate): one report.html, change-log.csv, report.yaml in its folder. */
  ecrReport: (ref?: string) => post<{ files: { html: string; csv: string; yaml: string; folder: string }; counts: EcrRecord["counts"] }>("ecr/report", { ref }),
  ecrAmend: (plan_id: string, refs: string, reason?: string) => post<{ plan_id: string; trace: EcrTrace }>("ecr/amend", { plan_id, refs, reason }),
  workspace: () => get<Workspace>("workspace"),
  wsFolder: (path: string) => post<{ created: string }>("workspace/folder", { path }),
  wsFile: (path: string, text?: string) => post<{ created: string }>("workspace/file", { path, text: text ?? null }),
  wsText: (path: string) => get<WorkspaceText>("workspace/text", { path }),
  wsSave: (path: string, text: string, base_sha256: string) => post<{ saved: string }>("workspace/save", { path, text, base_sha256 }),
  overrideCheck: (plan_id: string) => get<{ validated: boolean; allowed: boolean; blockers: string[] }>(`edit/plans/${plan_id}/override`),
  recompile: (checkpoint = false) => post<{ snapshot_id: string; status: string; findings: number; kind: string; discarded: string[] }>("recompile", { checkpoint }),
  search: (q: string) => get<any>("search", { q, limit: 3000 }),
  searchGroupPaths: (query: string, group: string) =>
    post<{ query: string; group: string; count: number; paths: string[] }>("search/group-paths", {
      query,
      group,
      ...(viewSnapshot ? { snapshot: viewSnapshot } : {}),
    }),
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
  deleteBulkSelection: (name: string) => del<{ deleted?: string; ok?: boolean }>(`bulk_selections/${encodeURIComponent(name)}`),
  editorLint: (rel_path: string, text: string, compile: boolean) => post<{ hints: import("./editorIntel").LintItem[]; diagnostics: import("./editorIntel").LintItem[];
    compiled: boolean; other_files?: number; reason?: string; status?: string }>("editor/lint", { rel_path, text, compile }),
  completions: (rel_path: string) => get<import("./editorIntel").Completions>("completions", { rel_path }),
  symbol: (rel_path: string, line: number, col: number) => get<any>("symbol", { rel_path, line, col }),
  definitions: () => get<any[]>("definitions"),
  snapDiff: (a: string, b: string) => get<any>("snapshots/diff", { a, b }),
  path: (src: string, dst: string, opts?: { mode?: "resolved" | "direct"; max_depth?: number; max_paths?: number }) =>
    get<TraceResult>("path", { src, dst, mode: opts?.mode, max_depth: opts?.max_depth, max_paths: opts?.max_paths }),
  paths: (src: string, dst: string, opts?: { mode?: "resolved" | "direct"; max_depth?: number }) =>
    get<PathsResult>("paths", { src, dst, mode: opts?.mode, max_depth: opts?.max_depth }),
  history: () => get<any[]>("edit/history"),
    groupNets: (instances: string[]) => post<{ nets: { net: string; direction: string; width: number; pins: string[]; kind: string; promotable: boolean }[]; blockers: string[] }>("group/nets", { instances }),
    editPlan: (id: string) => get<any>(`edit/plans/${encodeURIComponent(id)}`),
    projectRecipes: () => get<{ recipes: any[] }>("project-recipes"),
    projectInputs: () => get<{ waivers: { files: string[]; count: number; stale: number; expired: number } | null; catalog: { ips: number; roots: string[] } | null; recipes: any[] | null; problems: { kind: string; where: string; message: string }[] }>("project-inputs"),
    runProjectRecipes: (dry_run: boolean) => post<{ ok: boolean; results: any[] }>("project-recipes/run", { dry_run }),
  reviewCreate: (b: { since?: string; title?: string; structure?: boolean; equiv?: boolean; ref?: string; run?: string }) => post<ReviewResult>("review", b),
  equivCheck: (b: { scope?: string; since?: string; depth?: number; run?: string }) => post<EquivResult>("equiv", b),
  equivStart: (b: { scope?: string; since?: string; depth?: number; run?: string }) => post<{ job_id: string }>("equiv/start", b),
  equivProgress: () => get<{ running: boolean; done: boolean; progress?: any; result?: EquivResult | null; error?: string | null }>("equiv/progress"),
  equivCancel: () => post<{ cancelled: boolean }>("equiv/cancel", {}),
  reviewReports: () => get<{ folder: string; reports: ReviewRow[] }>("review/reports"),
  recipes: () => get<{ dir: string; root: string; recipes: import("./components/Recipes").RecipeRow[]; io_dir: string;
    io: import("./components/Recipes").IoRecipeRow[] }>("recipes"),
  saveRecipeText: (name: string, text: string) => put<import("./components/Recipes").Recipe>(`recipes/${encodeURIComponent(name)}`, { text }),
  ioSaveRecipeText: (name: string, text: string) => put<import("./components/Recipes").IoRecipeDetail>(`io/recipes/${encodeURIComponent(name)}`, { text }),
  migrateRecipes: () => post<{ moved: { name: string; status: string; file?: string; reason?: string }[] }>("recipes/migrate", {}),
  recipe: (name: string) => get<import("./components/Recipes").Recipe>(`recipes/${encodeURIComponent(name)}`),
  saveRecipe: (body: { name: string; description?: string; plan_ids?: string[]; steps?: { title?: string; operations: unknown[] }[]; overwrite?: boolean }) =>
    post<{ name: string; file: string }>("recipes", body),
  runRecipe: (name: string, body: { from_step?: number; to_step?: number; variables?: Record<string, string>; apply?: boolean; continue_on_error?: boolean; refs?: string; reason?: string }) =>
    post<{ ok: boolean; applied: number; steps: import("./components/Recipes").StepResult[] }>(`recipes/${encodeURIComponent(name)}/run`, body),
  recipeFile: (path: string) => get<import("./components/Recipes").Recipe>("recipe-files", { path }),
  browseRecipes: (path: string) => get<import("./components/Recipes").Browse>("recipe-files/browse", path ? { path } : undefined),
  runRecipeFile: (path: string, body: { from_step?: number; to_step?: number; variables?: Record<string, string>; apply?: boolean; continue_on_error?: boolean; refs?: string; reason?: string }) =>
    post<{ ok: boolean; applied: number; steps: import("./components/Recipes").StepResult[] }>("recipe-files/run", { ...body, path }),
  importRecipe: (path: string, overwrite = false) => post<{ name: string; file: string }>("recipe-files/import", { path, overwrite }),
  setRecipeAutoApply: (name: string, auto_apply: boolean) =>
    post<{ auto_apply: boolean }>(`recipes/${encodeURIComponent(name)}/settings`, { auto_apply }),
  deleteRecipe: async (name: string) => {
    const r = await fetch(`api/recipes/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail ?? m; } catch { /* not json */ } throw new ApiError(r.status, m); }
    return r.json();
  },
  remoteCheck: (url: string, signal?: AbortSignal) => post<{ url: string; version: string; project?: string; top?: string; local_version?: string }>("remote/check", { url }, signal),
  tunnels: () => get<any[]>("remote/tunnels"),
  remoteConnect: (b: { host: string; user: string; project: string; socbuilder: string; folder: string }, signal?: AbortSignal) => post<any>("remote/connect", b, signal),
  openTunnel: (b: { user: string; host: string; remote_port: number; local_port: number | null; command: string | null }) => post<any>("remote/tunnels", b),
  closeTunnel: async (tid: string) => {
    const r = await fetch(`api/remote/tunnels/${encodeURIComponent(tid)}`, { method: "DELETE" });
    if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail ?? m; } catch { /* not json */ } throw new ApiError(r.status, m); }
    return r.json();
  },
  revert: (plan_id: string) => post<{ reverted: boolean; files: string[] }>("edit/revert", { plan_id, confirm: true }),
  stale: () => get<{ snapshot_id: string; changed: { rel_path: string; state: string }[] }>("stale"),
  snapshots: () => get<SnapRow[]>("snapshots"),
  snapshotUsage: () => get<{ bytes: number; free_bytes: number; database: string; settings: { auto: boolean }; snapshots: SnapRow[] }>("snapshots/usage"),
  snapshotSettings: () => get<{ auto: boolean }>("snapshots/settings"),
  setAutoSnapshot: (auto: boolean) => post<{ auto: boolean }>("snapshots/settings", { auto }),
  cleanSnapshots: (b: { keep_last?: number; older_than_days?: number | null; include_checkpoints?: boolean; keep_auto?: boolean; snapshot_ids?: string[]; dry_run: boolean }) =>
    post<{ remove: SnapRow[]; keep: SnapRow[]; bytes: number; file_bytes: number; free_bytes: number; done: boolean; compacted: boolean; file_bytes_after: number | null }>("snapshots/clean", b),
  exportPlan: (b: Record<string, unknown>) => post<ExportOut>("export/plan", b),
  exportRun: (b: Record<string, unknown>) => post<ExportOut>("export/run", b),
  exportValidate: (b: Record<string, unknown>) => post<ExportOut>("export/validate", b),
  filelist: (b: Record<string, unknown>) => post<FilelistOut>("filelist", b),
  selectionSets: () => get<{ name: string; entries: string[] }[]>("selection_sets"),
  saveSet: (name: string, entries: string[]) => post<{ name: string }>("selection_sets", { name, entries }),
  helpList: () => get<{ name: string; title: string }[]>("help"),
  help: (name: string) => get<{ name: string; title: string; markdown: string }>(`help/${encodeURIComponent(name)}`),
  ioModule: (instance: string) => get<IoModule>("io/module", { instance }),
  ioRulesets: () => get<any[]>("io/rulesets"),
  ioState: (module: string) => get<IoOut & { rulesets: any[] }>("io/state", { module }),
  ioDeleteState: (module: string) => del<{ deleted: boolean }>("io/state", { module }),
  ioGenerate: (b: { instances: string[]; rulesets?: any[] | null; connectivity?: boolean }) => post<IoOut>("io/generate", b),
  ioLoad: (b: { instances: string[]; path?: string; text?: string | null }) => post<IoOut & { compare: IoDiff[] }>("io/load", b),
  ioCompare: (module: string) => get<IoDiff[]>("io/compare", { module }),
  ioResolve: (module: string, diff: IoDiff, accept = true) => post<IoOut>("io/resolve", { module, diff, accept }),
  ioCell: (module: string, port: string, column: string, value: string | null, reason = "") => post<IoOut>("io/cell", { module, port, column, value, reason }),
  ioFill: (module: string, column: string, value: string, all = false) => post<IoOut>("io/fill", { module, column, value, all }),
  ioBulkFill: (b: { module: string; value?: string; columns?: string[] | null; all?: boolean }) => post<IoOut>("io/bulk-fill", b),
  ioAccept: (module: string, column?: string) => post<IoOut>("io/accept", { module, column }),
  ioBoundary: (module: string, path: string, kind: string | null) => post<IoOut>("io/boundary", { module, path, kind }),
  ioSuffix: (module: string, path: string, suffix: string) => post<IoOut>("io/suffix", { module, path, suffix }),
  ioStructure: (module: string) => get<IoStructure>("io/structure", { module }),
  ioSetStructure: (module: string, structure: any) => post<IoOut>("io/structure", { module, structure }),
  ioReach: (module: string) => get<IoReach>("io/reach", { module }),
  ioSetReach: (module: string, ports: string[] | null, level: number, match?: string | null, direction?: string | null) =>
    post<IoOut>("io/reach", { module, ports, level, match, direction }),
  ioLinks: (module: string) => get<IoLink[]>("io/links", { module }),
  ioBulk: (b: { module: string; columns: string[]; template: string; ports?: string[] | null; match?: string | null; direction?: string | null; only_empty?: boolean }) =>
    post<IoOut>("io/bulk", b),
  ioColumns: (module: string, columns: string[]) => post<IoOut>("io/columns", { module, columns }),
  ioSetRulesets: (module: string, rulesets: any[], reapply = false) => post<IoOut>("io/rulesets", { module, rulesets, reapply }),
  ioConnectivity: (module: string) => post<IoOut>("io/connectivity", { module }),
  ioValidate: (module: string) => get<IoValidation>("io/validate", { module }),
  ioExport: (b: { module: string; path?: string; overwrite?: boolean; dry_run?: boolean; run?: string | null }) =>
    post<{ path: string; exists: boolean; changed: boolean; diff: string; written: boolean }>("io/export", { run: outputRun.get(), ...b }),
  ioHandoff: (module: string, format: "csv" | "md", path = "") => post<{ path: string; text: string }>("io/handoff", { module, format, path, run: outputRun.get() }),
  ioInstances: (q: string) => get<{ path: string; module: string }[]>("io/instances", { q }),
  vsysList: () => get<any[]>("io/vsys"),
  vsysGet: (name: string) => get<any>(`io/vsys/${encodeURIComponent(name)}`),
  vsysCheck: (spec: any) => post<any>("io/vsys/check", { spec }),
  vsysSave: (spec: any, overwrite = false, rename_from: string | null = null) => post<any>("io/vsys", { spec, overwrite, rename_from }),
  vsysDelete: async (name: string) => {
    const r = await fetch(`api/io/vsys/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({}))).detail ?? r.statusText);
    return r.json();
  },
  vsysDerive: (name: string, spec: any, b: { overwrite?: boolean; dry_run?: boolean; modules?: string[] }) => post<any>(`io/vsys/${encodeURIComponent(name || "_")}/derive`, { spec, ...b }),
  vsysWrappers: (name: string, spec: any, b: { plan?: boolean; prefix?: string | null; directory?: string | null; expose_outputs?: boolean }) =>
    post<any>(`io/vsys/${encodeURIComponent(name || "_")}/wrappers`, { spec, run: outputRun.get(), ...b }),
  vsysAutoconnect: (name: string, spec: any, b: { accept?: string[]; min_confidence?: number }) =>
    post<any>(`io/vsys/${encodeURIComponent(name || "_")}/autoconnect`, { spec, ...b }),
  vsysProject: (name: string, spec: any, b: { folder: string; prefix?: string | null; validate?: boolean; inherit?: boolean }) =>
    post<any>(`io/vsys/${encodeURIComponent(name || "_")}/project`, { spec, ...b }),
  ioRecipes: () => get<{ dir: string; recipes: any[] }>("io/recipes"),
  ioRecipe: (name: string) => get<import("./components/Recipes").IoRecipeDetail>(`io/recipes/${encodeURIComponent(name)}`),
  ioDeleteRecipe: async (name: string) => {
    const r = await fetch(`api/io/recipes/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({}))).detail ?? r.statusText);
    return r.json();
  },
  ioSaveRecipe: (module: string, name: string, description = "", overwrite = false) => post<{ path: string }>("io/recipes", { module, name, description, overwrite }),
  ioRunRecipe: (name: string, apply: boolean, instances?: string[]) =>
    post<IoOut & { items: any[]; counts: Record<string, number>; applied: boolean }>(`io/recipes/${encodeURIComponent(name)}/run`, { apply, instances }),
  exportExplain: async (file: string, select: string[]) => {
    const q = new URLSearchParams({ file }); select.forEach((s) => q.append("select", s));
    const r = await fetch(`api/export/explain?${q}`);
    if (!r.ok) throw new ApiError(r.status, (await r.json().catch(() => ({}))).detail ?? r.statusText);
    return r.json() as Promise<{ file: string; included: boolean; chain: string[] }>;
  },
};

/* ECR / RFQ traceability (project.yaml trace:, GET /api/ecr) */
/* refs: the number(s) as typed; link: the ticket of a single number (sent as ECR0001=http://...) */
export type EcrInput = { refs: string; reason: string; link?: string };
export type EcrTrace = { refs: string[]; urls?: Record<string, string>; reason: string; by?: string; at?: string; amended?: { by?: string; at?: string; count: number } };
/* known: the ticket link of each ECR number, as last given with an apply (GET /api/ecr links) */
export type EcrSettings = { required: boolean; pattern: string; links: Record<string, string>; known?: Record<string, string> };
/** the refs as the server takes them: a link typed for a single number becomes NUMBER=link */
export function composeRefs(v?: EcrInput): string {
  if (!v) return "";
  const refs = v.refs.trim(), link = (v.link ?? "").trim();
  if (!link) return refs;
  const ids = refs.split(/[\s,;]+/).filter(Boolean);
  return ids.length === 1 && !ids[0].includes("=") && !/^https?:/i.test(ids[0]) ? `${ids[0]}=${link}` : `${refs} ${link}`.trim();
}
export type EcrRow = { change_set: string; state: string; applied_at: string; reverted_at: string; refs: string[]; urls: Record<string, string>; reason: string; by: string;
  amended: EcrTrace["amended"] | null; summary: string; files: string[]; validated: boolean; override: string; recipe: string };
export type EcrGroup = { ref: string; link: string | null; change_sets: string[]; applied: number; reverted: number; files: string[]; first: string; last: string; by: string[] };
export type EcrRecord = { settings: EcrSettings; rows: EcrRow[]; by_ref: EcrGroup[]; files: Record<string, string[]>; links: Record<string, string>;
  counts: { change_sets: number; reverted: number; refs: number; without_ref: number } };
