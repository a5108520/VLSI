"""Live checking of the RTL editor buffer: lint hints from the syntax tree (with quick fixes) and the in-memory compile."""

from __future__ import annotations

from fastapi.testclient import TestClient

from socrtl.apps.api import create_app
from socrtl.model.persistence import SnapshotStore
from socrtl.services.compilation_service import CompilationManager
from socrtl.services.navigation_service.lint import style_hints
from socrtl.services.project_service import load_project

SRC = """module m (input logic clk, input logic rst_n, input logic [1:0] s, output logic q, output logic y, output logic z);
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) q <= 1'b0;
    else begin
      for (int i = 0; i < 2; i++) q = s[i];
    end
  end
  always_comb begin
    y <= 1'b0;
    case (s)
      2'd0: y = 1'b1;
    endcase
  end
  always @* z = s[0];
  always @(posedge clk) q <= 1'b1;
  function automatic logic f(input logic a); logic b; b = a; return b; endfunction
endmodule
"""


def apply(text: str, fix: dict) -> str:
    lines = text.split("\n")
    def off(line: int, col: int) -> int:
        return sum(len(x) + 1 for x in lines[:line - 1]) + col - 1
    a, b = off(fix["line"], fix["col"]), off(fix["end_line"], fix["end_col"])
    return text[:a] + fix["text"] + text[b:]


def test_lint_hints_come_from_the_syntax_tree_with_quick_fixes():
    h = style_hints(SRC, "rtl/m.sv")
    by = {}
    for x in h:
        by.setdefault(x["code"], []).append(x)
    # L001: the '=' inside the for body of the always_ff (the loop header and the function are not flagged)
    assert [(x["line"], x["col"]) for x in by["L001"]] == [(5, 37)]
    assert apply(SRC, by["L001"][0]["fix"]).split("\n")[4].endswith("q <= s[i];")
    assert [x["line"] for x in by["L002"]] == [9] and "y = 1'b0;" in apply(SRC, by["L002"][0]["fix"]).split("\n")[8]
    fixed = apply(SRC, by["L003"][0]["fix"]).split("\n")
    assert fixed[11].strip() == "default: ;" and fixed[12].strip() == "endcase"       # inserted above endcase, indented
    assert apply(SRC, by["L004"][0]["fix"]).split("\n")[13].strip() == "always_comb z = s[0];"
    assert [x["line"] for x in by["L005"]] == [15]
    # Verilog files: no SystemVerilog-only advice
    assert not {x["code"] for x in style_hints(SRC, "rtl/m.v")} & {"L004", "L005"}
    assert style_hints("module x; endmodule", "a.sv") == []


def test_editor_lint_compiles_the_buffer_in_memory(tmp_path):
    root = tmp_path / "p"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "top.sv").write_text("module top (input logic a, output logic y);\n  assign y = a;\nendmodule\n")
    (root / "project.yaml").write_text("schema_version: '1.0'\nproject: {name: p, top: top}\n"
                                       "sources:\n  - language: systemverilog\n    files: [rtl/top.sv]\n")
    db = tmp_path / "d.db"
    with SnapshotStore(db) as st:
        CompilationManager(st).compile_project(load_project(root / "project.yaml"))
    c = TestClient(create_app(db, project=root / "project.yaml"))
    ok = c.post("/api/editor/lint", json={"rel_path": "rtl/top.sv", "compile": True,
                                          "text": "module top (input logic a, output logic y);\n  assign y = a;\nendmodule\n"}).json()
    assert ok["compiled"] and not [d for d in ok["diagnostics"] if d["severity"] == "error"]
    bad = c.post("/api/editor/lint", json={"rel_path": "rtl/top.sv", "compile": True,
                                           "text": "module top (input logic a, output logic y);\n  assign y = nosuch;\nendmodule\n"}).json()
    errs = [d for d in bad["diagnostics"] if d["severity"] == "error"]
    assert errs and errs[0]["line"] == 2 and "nosuch" in errs[0]["message"]
    assert "socb-lint" not in errs[0]["message"]                                    # the temporary path is not shown
    assert (root / "rtl" / "top.sv").read_text().count("nosuch") == 0              # nothing written
    hints = c.post("/api/editor/lint", json={"rel_path": "rtl/top.sv", "text": "module t; logic q; always @* q <= 1; endmodule"}).json()
    assert {h["code"] for h in hints["hints"]} == {"L002", "L004"} and hints["compiled"] is False


def _blocks(path, start, end=None):
    """the editor blocks of a TypeScript library: b(...) / sv(...) calls whose arguments are JS string literals"""
    import json
    import re
    from pathlib import Path
    src = (Path(__file__).parents[3] / path).read_text(encoding="utf-8")
    src = src[src.index(start): src.index(end) if end else None]
    lit = r'"(?:[^"\\]|\\.)*"'
    out = []
    for m in re.finditer(rf'\b(?:b|sv)\(\s*({lit})\s*,\s*({lit})\s*,\s*({lit})\s*,\s*((?:{lit}\s*\+?\s*)+)\)', src):
        out.append((json.loads(m.group(2)), "".join(json.loads(x) for x in re.findall(lit, m.group(4)))))
    return out


def test_every_editor_block_parses():
    # the blocks offered by the RTL editor (completion / Insert block...), defaults filled in, parsed by the SystemVerilog
    # parser: no syntax error in any of them
    import re

    from pyslang import syntax
    sv = _blocks("gui/src/editorIntel.ts", "export const SV_SNIPPETS", "export const VHDL_SNIPPETS") + \
        _blocks("gui/src/hdlBlocks.ts", "export const SV_MORE", "export const V_SNIPPETS")
    v = _blocks("gui/src/hdlBlocks.ts", "export const V_SNIPPETS")
    assert len(sv) >= 60 and len(v) >= 30
    top = {"module", "module_header", "package", "interface", "interface_clocking", "timescale", "default_nettype", "define", "ifdef"}
    stmt = {"if", "ifelse", "case", "unique_case", "casez", "for", "begin"}
    bad = []
    for label, body in sv + v:
        if label == "include":
            continue
        body = body.replace("@CLK@", "clk").replace("@RSTEDGE@", "negedge rst_n").replace("@RSTCOND@", "!rst_n")
        prev = None
        while prev != body:
            prev, body = body, re.sub(r"\$\{\d+:([^${}]*)\}", r"\1", body)
        body = re.sub(r"(?<!\\)\$\d+", "", body).replace("\\$", "$")
        text = (body if label in top else f"module t #({body}) ();\nendmodule" if label == "parameter"
                else f"module t;\ninitial begin\n{body}\nend\nendmodule" if label in stmt else f"module t;\n{body}\nendmodule") + "\n"
        errs = [d for d in syntax.SyntaxTree.fromText(text).diagnostics if d.isError()]
        if errs:
            bad.append((label, str(errs[0].code)))
    assert not bad, bad
