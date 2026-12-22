// Types of GET /api/logic (the operator-level logic graph of one instance). Mirrors socrtl/services/logic_service/ir.py.

export type LogicOp = string;   // Op enum value: AND, MUX, EQ, DFF, ROR, SIGNAL, CONST, PROCESS, DYN_SELECT, EXPAND, ...

export interface LPin { name: string; src: string | null; lo: number; width: number | null }

export interface LNode {
  id: string;
  op: LogicOp;
  label: string;
  width: number | null;
  signed: boolean;
  pins: LPin[];
  instance_path: string;
  language: string;
  endpoint_id: string | null;
  const: string | null;
  params: Record<string, string>;
  expression_ids: string[];
  region_id: string | null;
  expr_text: string | null;
  process_tree_id: string | null;
  reason: string | null;
  param_context: Record<string, string>;
  is_output: boolean;
  is_input: boolean;
}

export interface LBoundary { id: string; node_id: string; pending: string[]; reason: string }

export interface LGraph {
  graph_id: string;
  snapshot_id: string;
  instance_path: string;
  nodes: LNode[];
  boundaries: LBoundary[];
  partial: boolean;
  notes: string[];
  limits: Record<string, number>;
}

/** Where a node came from in the RTL (only nodes that have a region get one: nothing is made up). */
export interface LRegion { file: string; start_line: number; start_col: number; end_line: number; end_col: number; origin: string; macro: string | null }

export interface LogicResp { graph: LGraph; regions: Record<string, LRegion>; cached: boolean; ms: number }