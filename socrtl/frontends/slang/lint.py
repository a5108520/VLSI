"""Lint hints for the RTL editor from the compiler's own syntax tree of a buffer (pyslang lives only in this package).

  L001 blocking `=` in a clocked block (always_ff / always @(posedge ...))  -> `<=`
  L002 nonblocking `<=` in a combinational block (always_comb / always @*)  -> `=`
  L003 case without default in a combinational block (latch risk)          -> add `default: ;`
  L004 `always @*` in a SystemVerilog file                                 -> `always_comb`
  L005 `always @(posedge ...)` in a SystemVerilog file                     -> `always_ff`
"""

from __future__ import annotations

import re
from typing import Any


class _Pos:
    """byte offset (what the compiler reports) -> 1-based line / column (characters)"""

    def __init__(self, text: str) -> None:
        self.data = text.encode("utf-8")
        self.starts = [0] + [m.end() for m in re.finditer(rb"\n", self.data)]

    def at(self, off: int) -> tuple[int, int]:
        import bisect
        i = bisect.bisect_right(self.starts, off) - 1
        col = len(self.data[self.starts[i]:off].decode("utf-8", "replace")) + 1
        return i + 1, col


def _block_kind(node: Any) -> str | None:
    """'seq' / 'comb' for the procedural block holding ``node``; None outside one (or inside a function / task, an
    initial / final block, or a for-loop header)."""
    child, n = node, node.parent
    while n is not None:
        k = str(n.kind)
        if k.endswith(("FunctionDeclaration", "TaskDeclaration", "InitialBlock", "FinalBlock")):
            return None
        if k.endswith("ForLoopStatement"):
            try:
                if node.sourceRange.start.offset < n.statement.sourceRange.start.offset:
                    return None                                   # for (i = 0; i < N; i = i + 1): the loop header
            except Exception:  # noqa: BLE001
                pass
        if k.endswith("AlwaysFFBlock"):
            return "seq"
        if k.endswith(("AlwaysCombBlock", "AlwaysLatchBlock")):
            return "comb"
        if k.endswith("AlwaysBlock"):
            tc = getattr(n.statement, "timingControl", None)
            if tc is None:
                return None
            tk = str(tc.kind)
            if tk.endswith("ImplicitEventControl"):
                return "comb"
            if tk.endswith("EventControlWithExpression"):
                return "seq" if re.search(r"\b(posedge|negedge)\b", str(tc)) else "comb"
            return None
        child, n = n, n.parent
    del child
    return None


def style_hints(text: str, rel_path: str) -> list[dict[str, Any]]:
    from pyslang import parsing, syntax

    sv = rel_path.lower().endswith((".sv", ".svh"))
    tree = syntax.SyntaxTree.fromText(text)
    pos = _Pos(text)
    out: list[dict[str, Any]] = []

    def hint(code: str, sev: str, a: int, b: int, msg: str, fix: tuple[int, int, str, str] | None = None) -> None:
        (l1, c1), (l2, c2) = pos.at(a), pos.at(b)
        h: dict[str, Any] = {"code": code, "severity": sev, "line": l1, "col": c1, "end_line": l2, "end_col": c2,
                             "message": msg, "source": "hint"}
        if fix:
            (f1, g1), (f2, g2) = pos.at(fix[0]), pos.at(fix[1])
            h["fix"] = {"title": fix[3], "line": f1, "col": g1, "end_line": f2, "end_col": g2, "text": fix[2]}
        out.append(h)

    def visit(n: Any) -> None:
        if isinstance(n, parsing.Token):
            return
        k = str(n.kind)
        if k.endswith("SyntaxKind.AssignmentExpression") or k.endswith("NonblockingAssignmentExpression"):
            blk = _block_kind(n)
            op = n.operatorToken.range
            a, b = op.start.offset, op.end.offset
            if blk == "seq" and k.endswith("SyntaxKind.AssignmentExpression"):
                hint("L001", "warning", a, b, "blocking '=' in a clocked block: use '<=' (simulation races / mismatches "
                     "with synthesis)", (a, b, "<=", "Use a nonblocking assignment '<='"))
            elif blk == "comb" and k.endswith("NonblockingAssignmentExpression"):
                hint("L002", "warning", a, b, "nonblocking '<=' in a combinational block: use '='",
                     (a, b, "=", "Use a blocking assignment '='"))
        elif k.endswith("CaseStatement"):
            if _block_kind(n) == "comb" and not str(n.uniqueOrPriority).strip() \
                    and not any(str(i.kind).endswith("DefaultCaseItem") for i in n.items):
                kw = n.caseKeyword.range
                e = n.endcase.range.start.offset
                line_start = text.encode("utf-8").rfind(b"\n", 0, e) + 1
                indent = text.encode("utf-8")[line_start:e].decode("utf-8", "replace")
                ins = "default: ;\n" + indent if indent.strip() == "" else "default: ; "
                hint("L003", "info", kw.start.offset, kw.end.offset,
                     "case without default in a combinational block: values not listed keep the old value (a latch)",
                     (e, e, ("\t" if indent.strip() == "" else "") + ins, "Add 'default: ;'"))
        elif k.endswith("AlwaysBlock") and sv:
            tc = getattr(n.statement, "timingControl", None)
            kw = n.keyword.range
            if tc is not None and str(tc.kind).endswith("ImplicitEventControl"):
                hint("L004", "info", kw.start.offset, tc.sourceRange.end.offset, "SystemVerilog: 'always_comb' instead of "
                     "'always @*' (checked by tools, runs at time 0)",
                     (kw.start.offset, tc.sourceRange.end.offset, "always_comb", "Use always_comb"))
            elif tc is not None and re.search(r"\b(posedge|negedge)\b", str(tc)):
                hint("L005", "info", kw.start.offset, kw.end.offset, "SystemVerilog: 'always_ff' states the intent "
                     "(tools check it is a flip-flop)",
                     (kw.start.offset, kw.end.offset, "always_ff", "Use always_ff"))

    tree.root.visit(visit)
    return out


