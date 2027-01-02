// Mirrors the REST API (see /openapi.json). The GUI only consumes these; it never sends RTL.

export interface Summary {
  snapshot_id: string;
  project: string;
  top: string;
  status: string;
  compile_pass: boolean;
  created_at: string;
  counts: Record<string, number>;
  issues: Record<string, number>;
  waived?: number;
  version: string;
  project_dir?: string;       // the folder of project.yaml: export folders default to <project_dir>/out/...
  built_by_older?: boolean;   // built by an older SoC Builder: Build & Check refreshes the results
}

export interface HierarchyRow {
  path: string;
  name: string;
  definition: string;
  depth: number;
  child_count: number;
  group_size: number;
}

export interface PortInfo {
  name: string;
  direction: string;
  width: number | null;
  type_text: string;
  endpoint_id: string | null;
  connected: boolean;
  expression: string | null;
  drivers: number;
  loads: number;
  fully_driven: boolean | null;
}

export interface SourceRef {
  object: string;
  rel_path: string;
  start_line: number;
  start_col: number;
  end_line: number;
  end_col: number;
  origin: string;
  text: string;
  stale: boolean;
}

export interface InstanceDetail {
  path: string;
  name: string;
  definition: string;
  definition_kind: string;
  parameters: Record<string, string>;
  children: number;
  port_count: number;
  is_top: boolean;
  port_groups: { group: string; ports: PortInfo[] }[];
  issues: Record<string, number>;
  source: SourceRef | null;
}

export interface PortGroupInfo {
  group: string;
  count: number;
  inputs: number;
  outputs: number;
  names: string[];
  interfaces: string[];
}

export interface SchPin {
  name: string;
  path: string;
  direction: "input" | "output" | "inout" | "interface";
  width: number | null;
  msb: number | null;
  lsb: number | null;
  group: string;
  connected: boolean;
  expression: string | null;
  issue: string | null;
}

export interface SchNode {
  lang?: string | null;          // SV | V | VHDL
  id: string;
  kind: "instance" | "boundary" | "logic" | "const";
  label: string;
  definition: string | null;
  children: number;
  port_groups: PortGroupInfo[];
  issues: Record<string, number>;
  group_size: number;
  group_label: string | null;
  members: string[];
  expanded: boolean;
  pins: SchPin[]; // detail view only: every port, in declaration order
}

export interface SchSignal {
  name: string;
  width: number | null;
  driver: string;
  load: string;
  driver_range?: string | null; // detail view: exact bits of the terminals and of the net
  load_range?: string | null;
  net_in_range?: string | null;
  net_out_range?: string | null;
  note?: string | null;          // width-adapting binding: what happens to the other bits
}

export interface SchEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  signal_count: number;
  signals: SchSignal[];
  kind: "wire" | "logic" | "const" | "interface";
  issue: string | null;
  width: number | null;
  bidirectional: boolean;
  interfaces: string[];
}

export interface InterfaceLink {
  source: string;
  target: string;
  protocol: string;
  status: "PASS" | "WARNING" | "ERROR";
  connected_members: number;
  rows: { check: string; left: string; right: string; status: string; detail: string }[];
}

export interface SchGraph {
  scope: string;
  nodes: SchNode[];
  edges: SchEdge[];
  truncated: boolean;
  max_nodes: number;
  notes: string[];
}

export interface TraceNode {
  endpoint_id: string;
  path: string;
  kind: string;
  instance_path: string;
  width: number | null;
  depth: number;
  direction: string | null;
  port_direction?: string | null;
}

export interface TraceEdge {
  source: string;
  target: string;
  kind: string;
  layer: string;
  mapping: string;
  source_lsb: number | null;
  target_lsb: number | null;
  width: number | null;
  target_width: number | null;
  hops: number;
  via: string[];
  detail: string | null;
}

export interface TraceResult {
  root: string;
  direction: string;
  mode: string;
  max_depth: number;
  max_nodes: number;
  truncated: boolean;
  nodes: TraceNode[];
  edges: TraceEdge[];
  groups: { key: string; label: string; count: number; members: string[] }[];
  notes: string[];
  /** pins where the trace stopped (depth / node limit) with more behind them: "+" on the pin continues there */
  frontier?: TraceFrontier[];
  /** client side: the pins traced further from the trace schematic (Verdi-like), in order */
  expanded?: TraceFrontier[];
  /** K-shortest simple paths returned by GET /api/path when max_paths > 1 */
  paths?: TraceResult[];
}

export interface TraceFrontier { path: string; direction: string }

export interface Finding {
  id: string;
  check_id: string;
  severity: "note" | "warning" | "error" | "fatal";
  category: string;
  instance_path: string | null;
  endpoint_path: string | null;
  title: string;
  message: string;
  file: string | null;
  line: number | null;
  column: number | null;
  region_id: string | null;
  evidence: Record<string, unknown>;
  suggested_actions: string[];
  fingerprint: string;
  waived?: boolean;
  waiver?: Waiver | null;
}

export interface Waiver { check: string; reason: string; where?: string; fingerprint?: string; by?: string; until?: string; file?: string }
export interface WaiverEntry extends Omit<Waiver, "file"> { index: number; covers: number; expired: boolean; file?: string | null; file_index?: number | null }
export interface FindingsSummary {
  total: number; active: number; waived: number; issues: Record<string, number>;
  by_check: { check_id: string; title: string; severity: Finding["severity"]; category: string; active: number; waived: number }[];
  inst_issues: Record<string, Record<string, number>>;
}
export interface FindingsQuery {
  offset?: number; limit?: number; severity?: string; instance?: string; scope?: string; check?: string;
  category?: string; q?: string; waived?: boolean; group?: string; id?: string;
}
export interface FindingsPage {
  total: number; filtered: number; active_total: number; waived_total: number; offset: number; limit: number;
  items: Finding[]; waivable: number; waivable_checks: string[]; groups: Record<string, number>;
}
export interface WaiversInfo { file: string | null; files?: string[]; error: string | null; waivers: WaiverEntry[]; waived: number; stale: number[]; expired: number[]; covered?: number; added?: string; already_listed?: boolean }
export interface CheckHelp { check: string; title: string; category: string; what: string; why: string; fix: string }

export interface FsBrowseDir { name: string; path: string; hint?: string }
export interface FsBrowseFile { name: string; path: string }
export interface FsBrowseResult {
  path: string;
  parent: string | null;
  project_root: string | null;
  roots: string[];
  dirs: FsBrowseDir[];
  files: FsBrowseFile[];
}

export interface FileText {
  rel_path: string;
  text: string;
  language: string;
  stale: boolean;
  origin: string;
  writable: boolean;
}

export interface EndpointInfo {
  endpoint: {
    id: string;
    path: string;
    kind: string;
    direction: string | null;
    width: number | null;
    msb: number | null;
    lsb: number | null;
  };
  summary: {
    in_edges: number;
    out_edges: number;
    fully_driven: boolean | null;
    driven_ranges: [number, number][];
  } | null;
  instance: string;
}

export type Selection =
  | { type: "instance"; path: string }
  | { type: "endpoint"; path: string }
  | { type: "edge"; edge: SchEdge }
  | null;

// ---- connection assistance + safe editing (Phase I)
export interface Candidate {
  path: string;
  name: string;
  instance_path: string;
  kind: string;
  width: number;
  direction: string | null;
  score: number;
  reasons: string[];
  strategy: "SAME_SCOPE" | "PROMOTE_THROUGH_PORTS";
  boundaries: number;
  width_status: "match" | "wider";
  suggested_bits: string | null;
  driven: boolean;
  usable: boolean;
  problem: string | null;
  request: { operation: string; source: string; destination: string; bits: string | null; strategy: string };
}

export interface CandidateList {
  destination: string;
  destination_width: number | null;
  currently_connected: string | null;
  candidates: Candidate[];
  considered: number;
  excluded: Record<string, number>;
  note: string;
}

export interface PlanResult {
  plan_id: string;
  status: "PLANNED" | "REJECTED" | "VALIDATED" | "FAILED" | "APPLIED";
  preconditions: { id: string; description: string; ok: boolean; detail: string }[];
  files_affected: string[];
  patch: string;
  report: {
    summary?: string[];
    promotions?: {
      name: string; boundaries_crossed: string[];
      ports_added: { module: string; name: string; direction: string }[];
      bindings_added: { instance: string; port: string; expression: string }[];
      signal_added: { module: string; name: string } | null;
      assign_added: { module: string; text: string } | null;
    }[];
  };
  validation: {
    passed: boolean;
    stages: { name: string; status: string; detail: string }[];
    result_snapshot: string | null;
    semantic_failures: string[];
    unexpected_changes: string[];
    new_errors: string[];
    delta: { findings_before?: number; findings_after?: number; findings_resolved?: string[]; findings_added?: string[] };
    validation_scope?: string;
    validation_seconds?: number | null;
  } | null;
}

export interface ConnectOp {
  operation: "connect";
  source: string;
  destination: string;
  bits: string | null;
  strategy: string;
  promoted_name: string | null;
}

export interface IpSummary {
  name: string; version: string; vendor: string | null; module: string; description: string;
  interfaces: string[]; parameters: string[];
}

export interface IpDetail {
  versions: string[];
  manifest: {
    ip: { name: string; version: string; description: string };
    module: string;
    parameters: { name: string; default: number | string | null; min: number | null; max: number | null; description: string }[];
    ports: { name: string; direction: string; width: number | string; role: string | null }[];
    required_connections: { port: string; kind: string; optional: boolean; tie: string | null }[];
  };
}

export interface DrawProposal {
  operations: Record<string, unknown>[];
  summary: string[];
  warnings: string[];
  needs_bits: boolean;
  driver: string;
  load: string;
  driver_width: number | null;
  load_width: number | null;
  scope: string;
  bits_side?: "source" | "destination";   // which end the chosen bits apply to (a narrow child output driving part of a wider boundary output: destination)
  reconnects: boolean;
}

/** One wire drawn between two pins (or a pin and the `+ new pin` placeholder) in a scope. */
export interface DrawnWire {
  scope: string;
  from: string;
  to: string;
}

export const NEW_PIN = "__new__";

export interface InstanceConnPeer {
  instance: string;
  definition: string;
  kind: "instance" | "top_port" | "constant" | "logic" | "unconnected";
  in_count: number;
  out_count: number;
  total_links: number;
  ports: string[];
}

export interface InstanceConnRow {
  target_port: string;
  target_direction: string;
  width: number | null;
  link_direction: "in" | "out" | "inout";
  net: string;
  expression: string;
  peer_kind: "instance" | "top_port" | "constant" | "logic" | "unconnected";
  peer_instance: string;
  peer_definition: string;
  peer_port: string;
  from_instance: string;
  from_port: string;
  to_instance: string;
  to_port: string;
  hops: number;
  via: string[];
  mapping: string;
  target_range?: string | null;
  peer_range?: string | null;
}

export interface TruncatedPortInfo {
  port: string;
  shown: number;
  limit: number;
}

export interface InstanceConnectivity {
  instance: string;
  name: string;
  definition: string;
  is_top: boolean;
  mode: "resolved" | "direct";
  peer_count: number;
  port_count: number;
  peers: InstanceConnPeer[];
  rows: InstanceConnRow[];
  truncated?: boolean;
  truncated_ports?: TruncatedPortInfo[];
  rows_truncated?: boolean;
  max_rows?: number;
  max_peers_per_port?: number;
  ignore_clk_rst?: boolean;
  skipped_clk_rst?: number;
}
