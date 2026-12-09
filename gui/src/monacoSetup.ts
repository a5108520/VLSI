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

// editor themes matching the app: "midnight" (navy, blue / pink accents) and a light one - hover, suggestions, selection
// and find highlights in the blue / pink families instead of Monaco's greys
monaco.editor.defineTheme("socb-midnight", {
  base: "vs-dark", inherit: true,
  rules: [
    { token: "keyword", foreground: "ff7ab6" }, { token: "type.identifier", foreground: "74b4ff" },
    { token: "number", foreground: "f0b955" }, { token: "string", foreground: "4fd1a5" },
    { token: "comment", foreground: "6f7f9e", fontStyle: "italic" }, { token: "identifier", foreground: "dbe3f0" },
  ],
  colors: {
    "editor.background": "#161c2b", "editor.foreground": "#dbe3f0", "editorLineNumber.foreground": "#4b5a78",
    "editorLineNumber.activeForeground": "#ff9cc8", "editorCursor.foreground": "#ff7ab6",
    "editor.lineHighlightBackground": "#1c2640", "editor.lineHighlightBorder": "#00000000",
    "editor.selectionBackground": "#2c4a85", "editor.inactiveSelectionBackground": "#24365c",
    "editor.selectionHighlightBackground": "#74b4ff26", "editor.wordHighlightBackground": "#74b4ff22", "editor.wordHighlightStrongBackground": "#ff7ab62a",
    "editor.findMatchBackground": "#ff7ab655", "editor.findMatchHighlightBackground": "#ff7ab62e",
    "editorBracketMatch.background": "#74b4ff2e", "editorBracketMatch.border": "#74b4ff",
    "editorIndentGuide.background1": "#232c44", "editorIndentGuide.activeBackground1": "#3a4d78",
    "editorWidget.background": "#1a2235", "editorWidget.border": "#33405a",
    "editorSuggestWidget.background": "#1a2235", "editorSuggestWidget.border": "#33405a", "editorSuggestWidget.foreground": "#dbe3f0",
    "editorSuggestWidget.selectedBackground": "#23417a", "editorSuggestWidget.highlightForeground": "#ff8cc0", "editorSuggestWidget.focusHighlightForeground": "#ffb3d6",
    "editorHoverWidget.background": "#1a2235", "editorHoverWidget.border": "#3a4d78", "editorHoverWidget.statusBarBackground": "#1f2a44",
    "list.hoverBackground": "#22345a", "list.activeSelectionBackground": "#23417a", "list.focusBackground": "#23417a", "list.highlightForeground": "#ff8cc0",
    "editorError.foreground": "#ff7a85", "editorWarning.foreground": "#f0b955", "editorInfo.foreground": "#74b4ff",
    "editorLightBulb.foreground": "#f0b955", "editorGutter.background": "#161c2b",
    "scrollbarSlider.background": "#7e8ca633", "scrollbarSlider.hoverBackground": "#74b4ff55", "scrollbarSlider.activeBackground": "#74b4ff77",
    "editorStickyScroll.background": "#161c2b", "peekViewEditor.background": "#141a28",
  },
});
monaco.editor.defineTheme("socb-light", {
  base: "vs", inherit: true,
  rules: [
    { token: "keyword", foreground: "c2185b" }, { token: "type.identifier", foreground: "1565c0" },
    { token: "number", foreground: "9a5b00" }, { token: "string", foreground: "00796b" },
    { token: "comment", foreground: "7a869a", fontStyle: "italic" },
  ],
  colors: {
    "editorCursor.foreground": "#d81b60", "editorLineNumber.activeForeground": "#c2185b",
    "editor.lineHighlightBackground": "#eef4ff", "editor.lineHighlightBorder": "#00000000", "editor.selectionBackground": "#cfe0ff",
    "editor.findMatchBackground": "#f8bbd9", "editor.findMatchHighlightBackground": "#fce4ef",
    "editorSuggestWidget.background": "#ffffff", "editorSuggestWidget.border": "#c9d6ef", "editorSuggestWidget.selectedBackground": "#dbe8ff",
    "editorSuggestWidget.highlightForeground": "#c2185b", "editorHoverWidget.background": "#f7faff", "editorHoverWidget.border": "#c9d6ef",
    "list.hoverBackground": "#eaf1ff", "list.activeSelectionBackground": "#dbe8ff", "list.focusBackground": "#dbe8ff", "list.highlightForeground": "#c2185b",
    "editorInfo.foreground": "#1565c0",
  },
});

export { monaco };
