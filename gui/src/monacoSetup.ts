// Monaco is bundled locally (no CDN): the server this runs on may have no internet access.
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
// every editor contribution (suggest widget, find / replace, multi-cursor, line operations such as Ctrl+Shift+Enter,
// Alt+Up/Down, Ctrl+/, folding, bracket matching ...): editor.api alone is only the bare editor
import "monaco-editor/esm/vs/editor/editor.all.js";
import { installEditorIntel } from "./editorIntel";
import editorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import { loader } from "@monaco-editor/react";

(self as unknown as { MonacoEnvironment: unknown }).MonacoEnvironment = {
  getWorker: () => new editorWorker(),
};
loader.config({ monaco });

const KEYWORDS = [
  "module", "endmodule", "interface", "endinterface", "package", "endpackage", "program", "endprogram",
  "input", "output", "inout", "ref", "logic", "wire", "reg", "bit", "int", "integer", "byte", "shortint",
  "longint", "signed", "unsigned", "parameter", "localparam", "genvar", "generate", "endgenerate", "for",
  "if", "else", "case", "casez", "casex", "endcase", "default", "begin", "end", "assign", "always",
  "always_ff", "always_comb", "always_latch", "initial", "final", "posedge", "negedge", "or", "and",
  "function", "endfunction", "task", "endtask", "typedef", "struct", "enum", "union", "packed", "modport",
  "import", "export", "return", "automatic", "static", "var", "const", "while", "do", "foreach",
];

monaco.languages.register({ id: "systemverilog", extensions: [".sv", ".svh", ".v", ".vh"] });
monaco.languages.setMonarchTokensProvider("systemverilog", {
  keywords: KEYWORDS,
  tokenizer: {
    root: [
      [/\/\/.*$/, "comment"],
      [/\/\*/, "comment", "@comment"],
      [/`\w+/, "type.identifier"],
      [/\d*'[sS]?[bBoOdDhH][0-9a-fA-FxXzZ_?]+/, "number"],
      [/\d+/, "number"],
      [/"([^"\\]|\\.)*"/, "string"],
      [/[a-zA-Z_$][\w$]*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
    ],
    comment: [[/[^/*]+/, "comment"], [/\*\//, "comment", "@pop"], [/[/*]/, "comment"]],
  },
} as monaco.languages.IMonarchLanguage);

const VHDL_KEYWORDS = [
  "library", "use", "entity", "is", "port", "generic", "map", "end", "architecture", "of", "begin", "signal", "variable",
  "constant", "component", "process", "if", "then", "elsif", "else", "case", "when", "others", "for", "loop", "while",
  "generate", "in", "out", "inout", "buffer", "to", "downto", "package", "body", "type", "subtype", "function", "procedure",
  "return", "wait", "until", "after", "open", "all", "and", "or", "not", "nand", "nor", "xor", "xnor", "mod", "rem", "null",
  "assert", "report", "severity", "block", "configuration", "range", "array", "record", "attribute", "alias",
];
monaco.languages.register({ id: "vhdl", extensions: [".vhd", ".vhdl"], aliases: ["VHDL"] });
monaco.languages.setMonarchTokensProvider("vhdl", {
  ignoreCase: true,
  keywords: VHDL_KEYWORDS,
  tokenizer: {
    root: [
      [/--.*$/, "comment"],
      [/'[^']'/, "string"],
      [/x?"[^"]*"/, "string"],
      [/\d+(\.\d+)?/, "number"],
      [/[a-zA-Z_][\w]*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
    ],
  },
} as monaco.languages.IMonarchLanguage);

installEditorIntel(monaco, KEYWORDS, VHDL_KEYWORDS);

export { monaco };
