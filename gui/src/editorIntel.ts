// VS Code-like editing for the RTL editor: language rules (comments, brackets, auto-close, folding, indentation) and
// completion = keywords + snippets + the DESIGN's own names from the compiled model (ports / signals / parameters of the
// module under the cursor, and every module as an instantiation snippet with named connections). Tab accepts.
import type * as Monaco from "monaco-editor/esm/vs/editor/editor.api";
import { api } from "./api";
import { SV_MORE, V_SNIPPETS } from "./hdlBlocks";

export interface CompPort { name: string; direction: string; width: number | null; type: string }
export interface CompModule { name: string; kind: string; ports: CompPort[]; parameters: { name: string; value: string | null }[] }
export interface CompScope {
  module: string; start_line: number; end_line: number; ports: CompPort[];
  signals: { name: string; width: number | null; type: string }[]; parameters: { name: string; value: string | null; local: boolean }[];
}
export interface Completions { modules: CompModule[]; scopes: CompScope[] }

// model uri -> project-relative path (set by the editor), and per-path completion data (cached per snapshot view)
const paths = new Map<string, string>();
const cache = new Map<string, Promise<Completions>>();
export function bindModelPath(uri: string, rel: string) { paths.set(uri, rel); }
export function resetCompletions() { cache.clear(); }
// an editor with no file yet (the RTL box of New module): its scope comes from the form, the modules from the design
const local = new Map<string, { scope: CompScope; modules: () => Promise<CompModule[]> }>();
export function bindLocalScope(uri: string, scope: CompScope, modules: () => Promise<CompModule[]>) { local.set(uri, { scope, modules }); }
function dataFor(uri: string): Promise<Completions> {
  const own = local.get(uri);
  if (own) return own.modules().catch(() => []).then((modules) => ({ modules, scopes: [own.scope] }));
  const rel = paths.get(uri) ?? "";
  let p = cache.get(rel);
  if (!p) {
    p = api.completions(rel).catch(() => ({ modules: [], scopes: [] }));
    cache.set(rel, p);
  }
  return p;
}

const rng = (w: number | null) => (w && w > 1 ? `[${w - 1}:0] ` : "");

/* Block library. @CLK@ / @RSTEDGE@ / @RSTCOND@ / @RST@ are replaced with the clock / reset of the module under the
   cursor (from the compiled design: its first clock-like and reset-like input, polarity from the name), else clk / rst_n. */
export interface Snip { label: string; body: string; doc: string; group: string }
const sv = (group: string, label: string, doc: string, body: string): Snip => ({ group, label, doc, body });
export const SV_SNIPPETS: Snip[] = [
  sv("Processes", "always_ff", "clocked process, asynchronous reset (the module's clock / reset)",
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) begin\n\t\t${1:q} <= '0;\n\tend else begin\n\t\t${1:q} <= ${2:d};\n\tend\nend"),
  sv("Processes", "always_ff_sync", "clocked process, synchronous reset",
    "always_ff @(posedge @CLK@) begin\n\tif (@RSTCOND@) begin\n\t\t${1:q} <= '0;\n\tend else begin\n\t\t${1:q} <= ${2:d};\n\tend\nend"),
  sv("Processes", "always_ff_noreset", "clocked process without reset (data path)",
    "always_ff @(posedge @CLK@) begin\n\t${1:q} <= ${2:d};\nend"),
  sv("Processes", "always_comb", "combinational process", "always_comb begin\n\t$0\nend"),
  sv("Processes", "always_latch", "latch (intended)", "always_latch begin\n\tif (${1:en}) ${2:q} = ${3:d};\nend"),
  sv("Processes", "assign", "continuous assignment", "assign ${1:lhs} = ${2:rhs};"),
  sv("Processes", "initial", "initial block (simulation)", "initial begin\n\t$0\nend"),
  sv("Statements", "if", "if block", "if (${1:cond}) begin\n\t$0\nend"),
  sv("Statements", "ifelse", "if / else", "if (${1:cond}) begin\n\t$2\nend else begin\n\t$0\nend"),
  sv("Statements", "case", "case statement", "case (${1:sel})\n\t${2:0}: $3;\n\tdefault: $0;\nendcase"),
  sv("Statements", "unique_case", "unique case (parallel, full: checked in simulation)", "unique case (${1:sel})\n\t${2:0}: $3;\n\tdefault: $0;\nendcase"),
  sv("Statements", "casez", "casez with don't-care bits", "casez (${1:sel})\n\t${2:4'b1???}: $3;\n\tdefault: $0;\nendcase"),
  sv("Statements", "for", "procedural for loop", "for (int ${1:i} = 0; ${1:i} < ${2:N}; ${1:i}++) begin\n\t$0\nend"),
  sv("Statements", "begin", "begin / end", "begin\n\t$0\nend"),
  sv("Generate", "forgen", "generate loop (named block)", "for (genvar ${1:i} = 0; ${1:i} < ${2:N}; ${1:i}++) begin : g_${3:name}\n\t$0\nend"),
  sv("Generate", "ifgen", "generate if / else (named blocks)", "if (${1:PARAM}) begin : g_${2:on}\n\t$3\nend else begin : g_${4:off}\n\t$0\nend"),
  sv("Generate", "casegen", "generate case", "case (${1:PARAM})\n\t${2:0}: begin : g_${3:a}\n\t\t$4\n\tend\n\tdefault: begin : g_${5:dflt}\n\t\t$0\n\tend\nendcase"),
  sv("Generate", "generate", "generate region", "generate\n\t$0\nendgenerate"),
  sv("Common blocks", "fsm", "state machine: enum, state register, next-state and output logic",
    "typedef enum logic [${1:1}:0] {\n\t${2:IDLE},\n\t${3:RUN},\n\t${4:DONE}\n} ${5:state}_t;\n${5:state}_t ${5:state}_q, ${5:state}_d;\n\n" +
    "always_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${5:state}_q <= ${2:IDLE};\n\telse ${5:state}_q <= ${5:state}_d;\nend\n\n" +
    "always_comb begin\n\t${5:state}_d = ${5:state}_q;\n\tunique case (${5:state}_q)\n\t\t${2:IDLE}: if (${6:start}) ${5:state}_d = ${3:RUN};\n" +
    "\t\t${3:RUN}:  if (${7:finish}) ${5:state}_d = ${4:DONE};\n\t\t${4:DONE}: ${5:state}_d = ${2:IDLE};\n\t\tdefault: ${5:state}_d = ${2:IDLE};\n\tendcase\nend$0"),
  sv("Common blocks", "counter", "counter with enable and clear",
    "logic [${1:7}:0] ${2:cnt}_q;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@)      ${2:cnt}_q <= '0;\n" +
    "\telse if (${3:clr}) ${2:cnt}_q <= '0;\n\telse if (${4:en})  ${2:cnt}_q <= ${2:cnt}_q + 1'b1;\nend$0"),
  sv("Common blocks", "sync2", "2-flop synchronizer (clock domain crossing of a level)",
    "logic [1:0] ${1:sig}_sync;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${1:sig}_sync <= '0;\n" +
    "\telse ${1:sig}_sync <= {${1:sig}_sync[0], ${2:async_in}};\nend\nassign ${3:sig_s} = ${1:sig}_sync[1];$0"),
  sv("Common blocks", "edge_detect", "rising-edge detect (one-cycle pulse)",
    "logic ${1:sig}_d;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${1:sig}_d <= 1'b0;\n\telse ${1:sig}_d <= ${1:sig};\nend\n" +
    "assign ${2:sig_rise} = ${1:sig} & ~${1:sig}_d;$0"),
  sv("Common blocks", "shift_reg", "shift register",
    "logic [${1:7}:0] ${2:sr}_q;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${2:sr}_q <= '0;\n" +
    "\telse if (${3:shift}) ${2:sr}_q <= {${2:sr}_q[${1:7}-1:0], ${4:din}};\nend$0"),
  sv("Common blocks", "pipe_reg", "pipeline register with valid",
    "logic ${1:p}_vld_q;\nlogic [${2:31}:0] ${1:p}_dat_q;\nalways_ff @(posedge @CLK@ or @RSTEDGE@) begin\n\tif (@RSTCOND@) ${1:p}_vld_q <= 1'b0;\n" +
    "\telse ${1:p}_vld_q <= ${3:in_vld};\nend\nalways_ff @(posedge @CLK@) begin\n\tif (${3:in_vld}) ${1:p}_dat_q <= ${4:in_dat};\nend$0"),
  sv("Declarations", "module", "module skeleton", "module ${1:name} #(\n\tparameter int ${2:W} = ${3:8}\n) (\n\tinput  logic ${4:clk},\n\tinput  logic ${5:rst_n}\n);\n\t$0\nendmodule"),
  sv("Declarations", "logic", "signal declaration", "logic ${1:[${2:7}:0] }${3:name};"),
  sv("Declarations", "localparam", "local parameter", "localparam int ${1:NAME} = ${2:0};"),
  sv("Declarations", "parameter", "parameter", "parameter int ${1:NAME} = ${2:0}"),
  sv("Declarations", "typedef_enum", "enum type", "typedef enum logic [${1:1}:0] {\n\t${2:A},\n\t${3:B}\n} ${4:name}_t;"),
  sv("Declarations", "typedef_struct", "packed struct type", "typedef struct packed {\n\tlogic [${1:7}:0] ${2:field};\n\t$0\n} ${3:name}_t;"),
  sv("Declarations", "function", "function", "function automatic ${1:logic [7:0]} ${2:name}(input ${3:logic [7:0]} ${4:a});\n\treturn ${0:a};\nendfunction"),
  sv("Declarations", "task", "task", "task automatic ${1:name}(input ${2:logic} ${3:a});\n\t$0\nendtask"),
  sv("Declarations", "package", "package", "package ${1:name}_pkg;\n\t$0\nendpackage"),
  sv("Declarations", "interface", "interface with a modport", "interface ${1:name}_if;\n\tlogic ${2:valid};\n\tlogic ${3:ready};\n\tmodport ${4:mst} (output ${2:valid}, input ${3:ready});\n\t$0\nendinterface"),
  sv("Verification", "assert_property", "concurrent assertion",
    "${1:a_name}: assert property (@(posedge @CLK@) disable iff (@RSTCOND@) ${2:req} |-> ##[1:${3:4}] ${4:ack})\n\telse \\$error(\"${5:ack missing}\");"),
  sv("Verification", "assert_final", "immediate assertion in a final / initial block", "assert (${1:cond}) else \\$error(\"${2:message}\");"),
  sv("Preprocessor", "ifdef", "`ifdef / `else / `endif", "`ifdef ${1:MACRO}\n\t$2\n`else\n\t$0\n`endif"),
  sv("Preprocessor", "define", "`define", "`define ${1:NAME} ${2:value}"),
  sv("Preprocessor", "include", "`include", "`include \"${1:file.svh}\""),
];
export const VHDL_SNIPPETS: Snip[] = [
  sv("Processes", "process", "clocked process, asynchronous reset",
    "process (@CLK@, @RST@) begin\n\tif @RST@ = '@RSTLVL@' then\n\t\t${1:q} <= (others => '0');\n\telsif rising_edge(@CLK@) then\n\t\t${1:q} <= ${2:d};\n\tend if;\nend process;"),
  sv("Processes", "process_sync", "clocked process, synchronous reset",
    "process (@CLK@) begin\n\tif rising_edge(@CLK@) then\n\t\tif @RST@ = '@RSTLVL@' then\n\t\t\t${1:q} <= (others => '0');\n\t\telse\n\t\t\t${1:q} <= ${2:d};\n\t\tend if;\n\tend if;\nend process;"),
  sv("Processes", "process_comb", "combinational process (VHDL-2008 all)", "process (all) begin\n\t$0\nend process;"),
  sv("Statements", "ifthen", "if / then", "if ${1:cond} then\n\t$0\nend if;"),
  sv("Statements", "ifelsif", "if / elsif / else", "if ${1:cond} then\n\t$2\nelsif ${3:cond2} then\n\t$4\nelse\n\t$0\nend if;"),
  sv("Statements", "case", "case", "case ${1:sel} is\n\twhen ${2:\"00\"} => $3\n\twhen others => $0\nend case;"),
  sv("Generate", "forgen", "for generate", "g_${1:name}: for ${2:i} in 0 to ${3:N}-1 generate\n\t$0\nend generate;"),
  sv("Generate", "ifgen", "if generate", "g_${1:name}: if ${2:COND} generate\n\t$0\nend generate;"),
  sv("Common blocks", "fsm", "state machine",
    "type ${1:state}_t is (${2:IDLE}, ${3:RUN}, ${4:DONE});\nsignal ${1:state}_q, ${1:state}_d : ${1:state}_t;"),
  sv("Declarations", "entity", "entity", "entity ${1:name} is\n\tport (\n\t\t${2:clk} : in std_logic\n\t);\nend entity;"),
  sv("Declarations", "architecture", "architecture", "architecture ${1:rtl} of ${2:name} is\nbegin\n\t$0\nend architecture;"),
  sv("Declarations", "signal", "signal", "signal ${1:name} : std_logic_vector(${2:7} downto 0);"),
  sv("Declarations", "constant", "constant", "constant ${1:NAME} : integer := ${2:0};"),
  sv("Declarations", "component", "component declaration", "component ${1:name} is\n\tport (\n\t\t${2:clk} : in std_logic\n\t);\nend component;"),
  sv("Declarations", "package", "package", "package ${1:name}_pkg is\n\t$0\nend package;"),
];

/** the block library of a file: VHDL, Verilog-2001 (.v / .vh) or SystemVerilog */
export function libraryFor(rel: string): Snip[] {
  if (/\.vhdl?$/i.test(rel)) return VHDL_SNIPPETS;
  if (/\.(v|vh)$/i.test(rel)) return V_SNIPPETS;
  return [...SV_SNIPPETS, ...SV_MORE];
}

/** the clock / reset of a scope (its first clock-like and reset-like input; active low when the name ends _n / _b / n) */
function clockReset(scope?: CompScope) {
  const ins = (scope?.ports ?? []).filter((p) => p.direction === "input" && (p.width ?? 1) <= 1);
  const clk = ins.find((p) => /(^|_)(clk|clock)/i.test(p.name) || /clk$/i.test(p.name))?.name ?? "clk";
  const rst = ins.find((p) => /(^|_)(rst|reset)/i.test(p.name) || /rst/i.test(p.name))?.name ?? "rst_n";
  const low = /(_n|_b|_l|n)$/i.test(rst);
  return { clk, rst, low };
}
export function expandSnippet(sn: Snip, scope?: CompScope): string {
  const { clk, rst, low } = clockReset(scope);
  return sn.body.replaceAll("@CLK@", clk).replaceAll("@RSTEDGE@", `${low ? "negedge" : "posedge"} ${rst}`)
    .replaceAll("@RSTCOND@", low ? `!${rst}` : rst).replaceAll("@RSTLVL@", low ? "0" : "1").replaceAll("@RST@", rst);
}
/** the compiled scope (module) of a line of an editor model, for snippets inserted from the toolbar */
export async function scopeAt(uri: string, line: number): Promise<CompScope | undefined> {
  return (await dataFor(uri)).scopes.find((s) => s.start_line <= line && line <= s.end_line);
}

/* Inside an instantiation: the statement being typed (text after the last ';' / begin / end, comments removed) starts
   with a module name the design knows -> its ports (not yet connected) / parameters are offered. Lexical, advisory. */
function instanceContext(before: string, modules: Map<string, CompModule>) {
  const seg0 = before.slice(-20000).replace(/\/\*[\s\S]*?\*\//g, " ").replace(/\/\/[^\n]*/g, "");
  const cut = Math.max(seg0.lastIndexOf(";"), ...[...seg0.matchAll(/\b(begin|end|endgenerate|generate)\b/g)].map((m) => (m.index ?? 0) + m[0].length));
  const seg = seg0.slice(cut + 1);
  const m = /^\s*([A-Za-z_][\w$]*)\s*/.exec(seg);
  const mod = m ? modules.get(m[1]) : undefined;
  if (!m || !mod) return null;
  let depth = 0, inParams = false, paramsClosed = false;
  const rest = seg.slice(m[0].length);
  const hash = rest.trimStart().startsWith("#");
  for (const ch of rest) {
    if (ch === "(") { depth++; if (hash && !paramsClosed && depth === 1) inParams = true; }
    else if (ch === ")") { depth--; if (inParams && depth === 0) { inParams = false; paramsClosed = true; } }
  }
  const connected = new Set([...seg.matchAll(/\.\s*([A-Za-z_][\w$]*)\s*\(/g)].map((x) => x[1]));
  return { mod, depth, inParams, connected };
}

function svInstance(m: CompModule): string {
  const params = m.parameters.length ? ` #(\n${m.parameters.map((p, i) => `\t.${p.name}(\${${i + 1}:${p.value ?? ""}})`).join(",\n")}\n)` : "";
  const off = m.parameters.length;
  const ports = m.ports.map((p, i) => `\t.${p.name.padEnd(12)}(\${${off + i + 2}:${p.name}})`).join(",\n");
  return `${m.name}${params} \${${off + 1}:u_${m.name}} (\n${ports}\n);`;
}
function vhdlInstance(m: CompModule): string {
  const ports = m.ports.map((p, i) => `\t\t${p.name.padEnd(12)} => \${${i + 2}:${p.name}}`).join(",\n");
  return `\${1:u_${m.name}} : entity work.${m.name}\n\tport map (\n${ports}\n\t);`;
}

export function installEditorIntel(monaco: typeof Monaco, svKeywords: string[], vhdlKeywords: string[]) {
  const K = monaco.languages.CompletionItemKind;
  const S = monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet;
  monaco.languages.setLanguageConfiguration("systemverilog", {
    comments: { lineComment: "//", blockComment: ["/*", "*/"] },
    brackets: [["{", "}"], ["[", "]"], ["(", ")"]],
    autoClosingPairs: [{ open: "{", close: "}" }, { open: "[", close: "]" }, { open: "(", close: ")" }, { open: "\"", close: "\"", notIn: ["string", "comment"] }],
    surroundingPairs: [{ open: "{", close: "}" }, { open: "[", close: "]" }, { open: "(", close: ")" }, { open: "\"", close: "\"" }],
    wordPattern: /`?[A-Za-z_$][\w$]*/,
    indentationRules: {
      increaseIndentPattern: /^.*(\bbegin\b|\bcase[zx]?\b.*|\bmodule\b.*|\bfunction\b.*|\btask\b.*|\(\s*)$/,
      decreaseIndentPattern: /^\s*(end\b|endmodule|endcase|endfunction|endtask|endgenerate|\))/,
    },
    folding: { markers: { start: /^\s*(\/\/\s*#?region\b|.*\bbegin\b\s*(:\s*\w+)?\s*$|\s*(module|function|task|case[zx]?|generate|interface|package)\b)/,
                          end: /^\s*(\/\/\s*#?endregion\b|end\b|endmodule|endfunction|endtask|endcase|endgenerate|endinterface|endpackage)/ } },
  });
  monaco.languages.setLanguageConfiguration("vhdl", {
    comments: { lineComment: "--" },
    brackets: [["(", ")"]],
    autoClosingPairs: [{ open: "(", close: ")" }, { open: "\"", close: "\"", notIn: ["string", "comment"] }],
    surroundingPairs: [{ open: "(", close: ")" }, { open: "\"", close: "\"" }],
  });

  const provider = (vhdl: boolean): Monaco.languages.CompletionItemProvider => ({
    triggerCharacters: vhdl ? [] : ["."],
    provideCompletionItems: async (model, pos) => {
      const word = model.getWordUntilPosition(pos);
      const range = { startLineNumber: pos.lineNumber, endLineNumber: pos.lineNumber, startColumn: word.startColumn, endColumn: word.endColumn };
      const items: Monaco.languages.CompletionItem[] = [];
      const seen = new Set<string>();
      const add = (it: Omit<Monaco.languages.CompletionItem, "range">) => {
        const key = `${it.label}|${it.kind}`;
        if (!seen.has(key)) { seen.add(key); items.push({ ...it, range } as Monaco.languages.CompletionItem); }
      };
      const d = await dataFor(model.uri.toString());
      const scope = d.scopes.find((s) => s.start_line <= pos.lineNumber && pos.lineNumber <= s.end_line);
      // inside an instantiation: its ports (or parameters) that are not connected yet, first
      if (!vhdl) {
        const before = model.getValueInRange({ startLineNumber: 1, startColumn: 1, endLineNumber: pos.lineNumber, endColumn: word.startColumn });
        const ic = instanceContext(before, new Map(d.modules.map((m) => [m.name, m])));
        const dot = before.endsWith(".");
        if (ic && ic.depth === 1) {
          const names = ic.inParams ? ic.mod.parameters.map((q) => ({ name: q.name, info: `parameter = ${q.value ?? "?"}` }))
            : ic.mod.ports.map((p) => ({ name: p.name, info: `${p.direction} ${rng(p.width)}${p.type || ""}`.trim() }));
          const open = names.filter((n) => !ic.connected.has(n.name));
          open.forEach((n, i) => add({ label: `.${n.name}`, filterText: dot ? n.name : `.${n.name}`, kind: ic.inParams ? K.Constant : K.Field,
            detail: `${n.info} · ${ic.inParams ? "parameter" : "port"} of ${ic.mod.name}`,
            insertText: `${dot ? "" : "."}${n.name}(\${1:${ic.inParams ? "" : n.name}})`, insertTextRules: S, sortText: "00" + String(i).padStart(4, "0") }));
          if (!ic.inParams && open.length > 1)
            add({ label: `(connect all ${open.length} open ports)`, filterText: dot ? "" : ".", kind: K.Snippet, detail: `named connections for every port of ${ic.mod.name} not connected yet`,
                  insertText: open.map((n, i) => `${i === 0 && dot ? "" : "."}${n.name.padEnd(12)}(\${${i + 1}:${n.name}})`).join(",\n"), insertTextRules: S, sortText: "01" });
          if (dot) return { suggestions: items };
        }
      }
      // the design first (sortText "0"), then snippets ("1"), keywords ("2"), the document's words ("3")
      if (scope) {
        for (const p of scope.ports) add({ label: p.name, kind: K.Field, detail: `${p.direction} ${rng(p.width)}${p.type || ""} · port of ${scope.module}`.trim(), insertText: p.name, sortText: "0" + p.name });
        for (const s of scope.signals) add({ label: s.name, kind: K.Variable, detail: `${rng(s.width)}${s.type || ""} · signal of ${scope.module}`.trim(), insertText: s.name, sortText: "0" + s.name });
        for (const q of scope.parameters) add({ label: q.name, kind: K.Constant, detail: `${q.local ? "localparam" : "parameter"} = ${q.value ?? "?"}`, insertText: q.name, sortText: "0" + q.name });
      }
      for (const m of d.modules) {
        if (scope && m.name === scope.module) continue;
        add({ label: m.name, kind: K.Module, detail: `instantiate ${m.name} (${m.ports.length} port${m.ports.length === 1 ? "" : "s"}, named connections)`,
              documentation: m.ports.map((p) => `${p.direction} ${rng(p.width)}${p.name}`).join("\n"),
              insertText: vhdl ? vhdlInstance(m) : svInstance(m), insertTextRules: S, sortText: "0" + m.name });
      }
      // naming style: the counterpart of a register pair (x_d <-> x_q, x_nxt <-> x_r, ...) not declared yet, and
      // "name_" + the style this module uses
      if (scope) {
        const names = new Set([...scope.signals.map((x) => x.name), ...scope.ports.map((x) => x.name)]);
        const PAIRS: [string, string][] = [["_d", "_q"], ["_nxt", "_r"], ["_next", "_reg"], ["_ns", "_cs"], ["_in", "_ff"]];
        for (const n of names) for (const [a, b2] of PAIRS) {
          const [from, to] = n.endsWith(a) ? [a, b2] : n.endsWith(b2) ? [b2, a] : ["", ""];
          if (!from) continue;
          const other = n.slice(0, -from.length) + to;
          if (!names.has(other)) add({ label: other, kind: K.Variable, detail: `naming: the pair of ${n} (not declared yet)`, insertText: other, sortText: "05" + other });
        }
        if (/^[A-Za-z_]\w*_$/.test(word.word) && word.word.length > 1) {
          const counts = PAIRS.map(([a, b2]) => [...names].filter((n) => n.endsWith(a) || n.endsWith(b2)).length);
          const style = PAIRS[counts.indexOf(Math.max(...counts))] ?? PAIRS[0];
          const base = word.word.slice(0, -1);
          for (const sfx of [style[1], style[0]]) add({ label: base + sfx, kind: K.Variable, detail: `naming style of ${scope.module} (${style[0]} / ${style[1]})`, insertText: base + sfx, sortText: "04" + sfx });
        }
      }
      for (const sn of libraryFor(paths.get(model.uri.toString()) ?? "")) {
        const body = expandSnippet(sn, scope);
        add({ label: sn.label, kind: K.Snippet, detail: `${sn.doc} · ${sn.group}`, documentation: { value: "```\n" + body.replace(/\$\{\d+:([^}]*)\}/g, "$1").replace(/\$\d/g, "") + "\n```" },
              insertText: body, insertTextRules: S, sortText: "1" + sn.label });
      }
      for (const k of vhdl ? vhdlKeywords : svKeywords) add({ label: k, kind: K.Keyword, insertText: k, sortText: "2" + k });
      // the document's words, without the line being typed (else the half-typed word itself is offered)
      const lines = model.getLinesContent();
      lines.splice(pos.lineNumber - 1, 1);
      const words = new Set(lines.join(" ").match(/[A-Za-z_][\w$]{2,}/g) ?? []);
      for (const w of words) if (w !== word.word) add({ label: w, kind: K.Text, insertText: w, sortText: "3" + w });
      return { suggestions: items };
    },
  });
  monaco.languages.registerCompletionItemProvider("systemverilog", provider(false));
  monaco.languages.registerCompletionItemProvider("vhdl", provider(true));

  // hover: what a name is in the compiled design (port / signal / parameter of the module under the cursor, a module)
  const hover: Monaco.languages.HoverProvider = {
    provideHover: async (model, pos) => {
      const w = model.getWordAtPosition(pos);
      if (!w) return null;
      const d = await dataFor(model.uri.toString());
      const scope = d.scopes.find((s) => s.start_line <= pos.lineNumber && pos.lineNumber <= s.end_line);
      const range = { startLineNumber: pos.lineNumber, endLineNumber: pos.lineNumber, startColumn: w.startColumn, endColumn: w.endColumn };
      const p = scope?.ports.find((x) => x.name === w.word);
      if (p) return { range, contents: [{ value: `**${p.name}** · port of \`${scope!.module}\`` }, { value: "`" + `${p.direction} ${rng(p.width)}${p.type || ""}`.trim() + "`" }] };
      const sg = scope?.signals.find((x) => x.name === w.word);
      if (sg) return { range, contents: [{ value: `**${sg.name}** · signal of \`${scope!.module}\`` }, { value: "`" + `${rng(sg.width)}${sg.type || ""}`.trim() + "`" }] };
      const q = scope?.parameters.find((x) => x.name === w.word);
      if (q) return { range, contents: [{ value: `**${q.name}** · ${q.local ? "localparam" : "parameter"} of \`${scope!.module}\` = \`${q.value ?? "?"}\`` }] };
      const m = d.modules.find((x) => x.name === w.word);
      if (m) return { range, contents: [{ value: `**${m.name}** · module (${m.ports.length} ports${m.parameters.length ? `, ${m.parameters.length} parameters` : ""})` },
        { value: "```\n" + m.ports.slice(0, 40).map((x) => `${x.direction.padEnd(6)} ${rng(x.width)}${x.name}`).join("\n") + (m.ports.length > 40 ? `\n… ${m.ports.length - 40} more` : "") + "\n```" }] };
      return null;
    },
  };
  monaco.languages.registerHoverProvider("systemverilog", hover);

  // quick fixes of the live lint hints (the light bulb / Ctrl+.)
  monaco.languages.registerCodeActionProvider("systemverilog", {
    provideCodeActions: (model, _range, ctx) => {
      const fx = fixes.get(model.uri.toString());
      const actions: Monaco.languages.CodeAction[] = [];
      for (const mk of ctx.markers) {
        const f = fx?.get(`${mk.code}|${mk.startLineNumber}|${mk.startColumn}`);
        if (!f) continue;
        actions.push({ title: f.title, kind: "quickfix", diagnostics: [mk], isPreferred: true,
          edit: { edits: [{ resource: model.uri, versionId: model.getVersionId(),
            textEdit: { range: { startLineNumber: f.line, startColumn: f.col, endLineNumber: f.end_line, endColumn: f.end_col }, text: f.text } }] } });
      }
      return { actions, dispose: () => {} };
    },
  });
  monaco.languages.registerHoverProvider("vhdl", hover);
}


// =====================================================================================================
// Live checking: lint hints (instant) + the compile of the buffer (slower) as squiggles; hints carry quick fixes.
export interface LintFix { title: string; line: number; col: number; end_line: number; end_col: number; text: string }
export interface LintItem { code: string; severity: string; line: number; col: number; end_line: number; end_col: number; message: string; source: string; fix?: LintFix }
const fixes = new Map<string, Map<string, LintFix>>();

export function showLint(monaco: typeof Monaco, model: Monaco.editor.ITextModel, items: LintItem[]) {
  const S = monaco.MarkerSeverity;
  const fx = new Map<string, LintFix>();
  const markers = items.map((d) => {
    if (d.fix) fx.set(`${d.code}|${d.line}|${d.col}`, d.fix);
    return { severity: d.severity === "error" ? S.Error : d.severity === "warning" ? S.Warning : S.Info, code: d.code,
             message: d.message + (d.fix ? `  (quick fix: ${d.fix.title} - Ctrl+.)` : ""), source: d.source === "compile" ? "compile" : "lint",
             startLineNumber: d.line, startColumn: d.col, endLineNumber: d.end_line, endColumn: Math.max(d.end_col, d.col + 1) };
  });
  fixes.set(model.uri.toString(), fx);
  monaco.editor.setModelMarkers(model, "socbuilder", markers);
}
export function clearLint(monaco: typeof Monaco, model: Monaco.editor.ITextModel) {
  fixes.delete(model.uri.toString());
  monaco.editor.setModelMarkers(model, "socbuilder", []);
}

// =====================================================================================================
// Auto-insert the closer: Enter after `begin` / `case (...)` / `fork` / a module, function, task, class, interface,
// package or generate header / `ifdef adds the matching end... on its own line (Ctrl+Z removes it).
const OPENERS: [RegExp, string, RegExp | null, RegExp | null][] = [
  // line, closer, [opener / closer counted over the file: inserted only when the file has fewer closers]
  [/\bbegin(\s*:\s*\w+)?\s*(\/\/.*)?$/, "end", null, null],
  [/^\s*(unique0?\s+|priority\s+)?case[zx]?\s*\(.*\)\s*(\/\/.*)?$/, "endcase", null, null],
  [/^\s*fork\b\s*(:\s*\w+)?\s*(\/\/.*)?$/, "join", null, null],
  [/^\s*generate\s*(\/\/.*)?$/, "endgenerate", /^\s*generate\b/, /^\s*endgenerate\b/],
  [/^\s*(virtual\s+)?class\b.*;\s*(\/\/.*)?$/, "endclass", /^\s*(virtual\s+)?class\b/, /^\s*endclass\b/],
  [/^\s*(static\s+|protected\s+|local\s+|virtual\s+)*function\b.*;\s*(\/\/.*)?$/, "endfunction", /^\s*(static\s+|protected\s+|local\s+|virtual\s+)*function\b/, /^\s*endfunction\b/],
  [/^\s*(static\s+|protected\s+|local\s+|virtual\s+)*task\b.*;\s*(\/\/.*)?$/, "endtask", /^\s*(static\s+|protected\s+|local\s+|virtual\s+)*task\b/, /^\s*endtask\b/],
  [/^\s*interface\b.*;\s*(\/\/.*)?$/, "endinterface", /^\s*interface\b/, /^\s*endinterface\b/],
  [/^\s*package\b.*;\s*(\/\/.*)?$/, "endpackage", /^\s*package\b/, /^\s*endpackage\b/],
  [/^\s*`(ifdef|ifndef)\b.*$/, "`endif", /^\s*`(ifdef|ifndef)\b/, /^\s*`endif\b/],
];
const indentOf = (s: string) => /^[ \t]*/.exec(s)![0];

export function installAutoClose(editor: Monaco.editor.IStandaloneCodeEditor, monaco: typeof Monaco, enabled: () => boolean) {
  editor.onDidChangeModelContent((e) => {
    if (!enabled() || e.isUndoing || e.isRedoing || e.isFlush) return;
    const ch = e.changes.find((c) => /^\r?\n[ \t]*$/.test(c.text));
    if (!ch || e.changes.length > 2) return;
    setTimeout(() => {
      const model = editor.getModel(), pos = editor.getPosition();
      if (!model || !pos) return;
      const openerNo = ch.range.startLineNumber, cur = pos.lineNumber;
      if (cur !== openerNo + 1 || model.getLineContent(cur).trim() !== "") return;
      const opener = model.getLineContent(openerNo);
      const lines = model.getLinesContent();
      let closer: string | null = null;
      // a module header ending here: `module x (...);` (possibly over several lines)
      if (/;\s*(\/\/.*)?$/.test(opener)) {
        let j = openerNo - 1;
        while (j >= 0 && !/^\s*(macro)?module\b/.test(lines[j])) j--;
        if (j >= 0 && lines.slice(j, openerNo).join("\n").split(";").length === 2) {
          const opens = lines.filter((l) => /^\s*(macro)?module\b/.test(l)).length, closes = lines.filter((l) => /^\s*endmodule\b/.test(l)).length;
          if (opens > closes) closer = "endmodule";
        }
      }
      if (!closer) for (const [re, c, o, k] of OPENERS) {
        if (!re.test(opener)) continue;
        if (o && k) {
          if (lines.filter((l) => o.test(l)).length <= lines.filter((l) => k.test(l)).length) return;
        } else {
          // local: closed already when the next non-empty line is indented deeper, or is the closer at this indent
          const next = lines.slice(cur).find((l) => l.trim() !== "");
          if (next !== undefined && (indentOf(next).length > indentOf(opener).length ||
              (indentOf(next).length === indentOf(opener).length && new RegExp(`^\\s*${c}\\b`).test(next)))) return;
        }
        closer = c; break;
      }
      if (!closer) return;
      // rewrite the cursor line with its indentation (Monaco trims the indentation it inserted on Enter when another edit follows)
      const unit = model.getOptions().insertSpaces ? " ".repeat(model.getOptions().indentSize || 4) : "\t";
      const inner = model.getLineContent(cur).length > indentOf(opener).length ? model.getLineContent(cur) : indentOf(opener) + unit;
      editor.pushUndoStop();
      editor.executeEdits("socbuilder-autoclose", [{ range: new monaco.Range(cur, 1, cur, model.getLineMaxColumn(cur)), text: `${inner}\n${indentOf(opener)}${closer}`, forceMoveMarkers: false }]);
      editor.setPosition({ lineNumber: cur, column: inner.length + 1 });
      editor.pushUndoStop();
    }, 0);
  });
}

// =====================================================================================================
// An IP of the catalog as an instance: parameters with their defaults, clock / reset to this module's, manifest ties.
export interface IpManifestLite {
  module: string; ip: { name: string };
  parameters: { name: string; default: number | string | null }[];
  ports: { name: string; direction: string; role?: string | null }[];
  required_connections: { port: string; kind: string; tie?: string | null; optional?: boolean }[];
}
export async function ipInstanceSnippet(uri: string, line: number, m: IpManifestLite): Promise<{ body: string; inBuild: boolean }> {
  const d = await dataFor(uri);
  const scope = d.scopes.find((s) => s.start_line <= line && line <= s.end_line);
  const { clk, rst } = clockReset(scope);
  const req = new Map(m.required_connections.map((r) => [r.port, r]));
  let n = 1;
  const params = m.parameters.length ? ` #(\n${m.parameters.map((p) => `\t.${p.name}(\${${n++}:${p.default ?? ""}})`).join(",\n")}\n)` : "";
  const inst = `\${${n++}:u_${m.ip.name}}`;
  const ports = m.ports.map((p) => {
    const r = req.get(p.name);
    const conn = r?.kind === "clock" || p.role === "clock" ? clk : r?.kind === "reset" || p.role === "reset" ? rst
      : r?.tie ? r.tie : p.direction === "output" ? `\${${n++}:}` : `\${${n++}:${p.name}}`;
    return `\t.${p.name.padEnd(12)}(${conn})`;
  }).join(",\n");
  return { body: `${m.module}${params} ${inst} (\n${ports}\n);$0`, inBuild: d.modules.some((x) => x.name === m.module) };
}

// Quick fix of a lint hint at the cursor (Ctrl+. / right-click), and all of them; applied from the hint itself (does not
// depend on Monaco's code-action service). No hint under the cursor: Monaco's own quick fix.
export function installLintFix(editor: Monaco.editor.IStandaloneCodeEditor, monaco: typeof Monaco) {
  const fixable = (model: Monaco.editor.ITextModel) => {
    const fx = fixes.get(model.uri.toString());
    return monaco.editor.getModelMarkers({ owner: "socbuilder", resource: model.uri })
      .map((m) => ({ m, f: fx?.get(`${m.code}|${m.startLineNumber}|${m.startColumn}`) })).filter((x) => !!x.f) as { m: Monaco.editor.IMarker; f: LintFix }[];
  };
  const apply = (fs: LintFix[]) => {
    const sorted = [...fs].sort((a, b) => b.line - a.line || b.col - a.col);     // bottom-up: earlier ranges stay valid
    editor.pushUndoStop();
    editor.executeEdits("socbuilder-lint-fix", sorted.map((f) => ({ range: new monaco.Range(f.line, f.col, f.end_line, f.end_col), text: f.text })));
    editor.pushUndoStop();
  };
  editor.addAction({ id: "socb.lint.fix", label: "Quick Fix (lint hint)", keybindings: [monaco.KeyMod.CtrlCmd | monaco.KeyCode.Period],
    contextMenuGroupId: "1_modification", contextMenuOrder: 1,
    run: (ed) => {
      const model = ed.getModel(), p = ed.getPosition();
      if (!model || !p) return;
      const all = fixable(model);
      const inside = (m: Monaco.editor.IMarker) => (m.startLineNumber < p.lineNumber || (m.startLineNumber === p.lineNumber && m.startColumn <= p.column))
        && (m.endLineNumber > p.lineNumber || (m.endLineNumber === p.lineNumber && p.column <= m.endColumn));
      const hit = all.find((x) => inside(x.m)) ?? all.find((x) => x.m.startLineNumber === p.lineNumber);
      if (hit) apply([hit.f]); else ed.trigger("socbuilder", "editor.action.quickFix", null);
    } });
  editor.addAction({ id: "socb.lint.fixAll", label: "Fix All Lint Hints in This File", contextMenuGroupId: "1_modification", contextMenuOrder: 2,
    run: (ed) => { const model = ed.getModel(); if (model) apply(fixable(model).map((x) => x.f)); } });
}
