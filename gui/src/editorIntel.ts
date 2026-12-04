// VS Code-like editing for the RTL editor: language rules (comments, brackets, auto-close, folding, indentation) and
// completion = keywords + snippets + the DESIGN's own names from the compiled model (ports / signals / parameters of the
// module under the cursor, and every module as an instantiation snippet with named connections). Tab accepts.
import type * as Monaco from "monaco-editor/esm/vs/editor/editor.api";
import { api } from "./api";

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
function dataFor(uri: string): Promise<Completions> {
  const rel = paths.get(uri) ?? "";
  let p = cache.get(rel);
  if (!p) {
    p = api.completions(rel).catch(() => ({ modules: [], scopes: [] }));
    cache.set(rel, p);
  }
  return p;
}

const rng = (w: number | null) => (w && w > 1 ? `[${w - 1}:0] ` : "");

const SV_SNIPPETS: [string, string, string][] = [
  ["always_ff", "always_ff @(posedge ${1:clk} or negedge ${2:rst_n}) begin\n\tif (!${2:rst_n}) begin\n\t\t${3:q} <= '0;\n\tend else begin\n\t\t${3:q} <= ${4:d};\n\tend\nend", "clocked process with async reset"],
  ["always_comb", "always_comb begin\n\t$0\nend", "combinational process"],
  ["assign", "assign ${1:lhs} = ${2:rhs};", "continuous assignment"],
  ["module", "module ${1:name} #(\n\tparameter int ${2:W} = ${3:8}\n) (\n\tinput  logic ${4:clk},\n\tinput  logic ${5:rst_n}\n);\n\t$0\nendmodule", "module skeleton"],
  ["if", "if (${1:cond}) begin\n\t$0\nend", "if block"],
  ["ifelse", "if (${1:cond}) begin\n\t$2\nend else begin\n\t$0\nend", "if / else"],
  ["case", "case (${1:sel})\n\t${2:0}: $3;\n\tdefault: $0;\nendcase", "case statement"],
  ["forgen", "for (genvar ${1:i} = 0; ${1:i} < ${2:N}; ${1:i}++) begin : g_${3:name}\n\t$0\nend", "generate loop"],
  ["logic", "logic ${1:[${2:7}:0] }${3:name};", "signal declaration"],
  ["localparam", "localparam int ${1:NAME} = ${2:0};", "local parameter"],
  ["begin", "begin\n\t$0\nend", "begin / end"],
];
const VHDL_SNIPPETS: [string, string, string][] = [
  ["process", "process (${1:clk}) begin\n\tif rising_edge(${1:clk}) then\n\t\t$0\n\tend if;\nend process;", "clocked process"],
  ["entity", "entity ${1:name} is\n\tport (\n\t\t${2:clk} : in std_logic\n\t);\nend entity;", "entity"],
  ["architecture", "architecture ${1:rtl} of ${2:name} is\nbegin\n\t$0\nend architecture;", "architecture"],
  ["signal", "signal ${1:name} : std_logic_vector(${2:7} downto 0);", "signal"],
  ["ifthen", "if ${1:cond} then\n\t$0\nend if;", "if / then"],
];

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
      for (const [label, body, doc] of vhdl ? VHDL_SNIPPETS : SV_SNIPPETS)
        add({ label, kind: K.Snippet, detail: doc, insertText: body, insertTextRules: S, sortText: "1" + label });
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
}
