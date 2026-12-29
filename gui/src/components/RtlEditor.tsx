/** The RTL box of a form as a real editor: highlighting, completion of the form's ports, the body's signals and the
 *  design's modules, snippets, hover, auto-closed begin/end. Loaded lazily (Monaco). */
import Editor from "@monaco-editor/react";
import { useEffect, useRef } from "react";
import "../monacoSetup";
import { api } from "../api";
import { bindLocalScope, installAutoClose, type CompPort } from "../editorIntel";

export default function RtlEditor({ value, onChange, module, ports }: {
  value: string; onChange: (v: string) => void; module: string; ports: CompPort[];
}) {
  const uri = useRef("");
  const bind = () => {
    if (!uri.current) return;
    const signals = [...value.matchAll(/\b(?:logic|wire|bit|int)\b\s*(?:\[[^\]]*\]\s*)?([A-Za-z_]\w*)/g)]
      .map((m) => ({ name: m[1], width: null, type: "" }));
    bindLocalScope(uri.current, { module: module || "new module", start_line: 1, end_line: 1e9, ports, signals, parameters: [] },
                   () => api.completions("").then((r) => r.modules));
  };
  useEffect(bind);
  return (
    <div data-testid="edit-f-body" onKeyDown={(e) => e.stopPropagation()} style={{ border: "1px solid #33405a", resize: "vertical", overflow: "hidden", height: 260 }}>
      <Editor height="100%" path="new-module-body.sv" language="systemverilog" theme="socb-midnight" value={value}
              onChange={(v) => onChange(v ?? "")}
              options={{ minimap: { enabled: false }, scrollBeyondLastLine: false, fontSize: 12, automaticLayout: true, fixedOverflowWidgets: true,
                         quickSuggestions: { other: true, comments: false, strings: false }, tabCompletion: "on", snippetSuggestions: "inline",
                         wordBasedSuggestions: "off", bracketPairColorization: { enabled: true } }}
              onMount={(e, mon) => { uri.current = e.getModel()?.uri.toString() ?? ""; bind(); installAutoClose(e, mon, () => true); }} />
    </div>
  );
}