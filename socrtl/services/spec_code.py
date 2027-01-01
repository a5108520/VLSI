"""Fenced code blocks of spec and ECR text: line numbers, a language badge, colour for diffs and simple highlighting.

Self-contained: no external script or style. The line numbers come from CSS, so copied text has none."""

from __future__ import annotations

import html
import re

_HASH = r"(?m:(?<![$\\])#.*$)"
_SLASH = r"//[^\n]*|/\*(?s:.*?)\*/"
_DASH = r"--[^\n]*"
_STRING = r'"(?:\\.|[^"\\\n])*"'
_LANGUAGES: dict[str, tuple[str, str]] = {   # comment pattern, keywords
    "sv": (_SLASH, "module endmodule input output inout logic wire reg assign always always_ff always_comb posedge negedge "
                   "begin end if else case endcase for generate endgenerate parameter localparam typedef enum struct "
                   "interface endinterface package endpackage import function endfunction"),
    "vhdl": (_DASH, "entity architecture is port in out inout signal begin end process if then elsif else case when for "
                    "generate library use component map downto to constant type of others"),
    "tcl": (_HASH, "proc set if else elseif foreach for while return expr puts source namespace global upvar switch"),
    "perl": (_HASH, "sub my our use if elsif else unless foreach for while return print push shift defined"),
    "python": (_HASH, "def class import from as if elif else for while return with try except raise lambda None True False"),
    "bash": (_HASH, "if then else elif fi for do done while case esac function echo export local return source"),
    "yaml": (_HASH, "true false null"),
}
_LANGUAGES["verilog"] = _LANGUAGES["sv"]
_LANGUAGES["sdc"] = _LANGUAGES["upf"] = _LANGUAGES["tcl"]


def _highlight(lang: str, source: str) -> list[str]:
    """The lines of ``source`` as escaped HTML, comments, strings and keywords marked."""
    if lang == "diff":
        kinds = (("@@", "hunk"), ("+++", "file"), ("---", "file"), ("+", "add"), ("-", "del"))
        out = []
        for line in source.split("\n"):
            kind = next((k for start, k in kinds if line.startswith(start)), "")
            text = html.escape(line)
            out.append(f'<span class="d-{kind}">{text}</span>' if kind else text)
        return out
    if lang not in _LANGUAGES:
        return [html.escape(x) for x in source.split("\n")]
    comment, words = _LANGUAGES[lang]
    keywords = set(words.split())
    token = re.compile(rf"(?P<s>{_STRING})|(?P<c>{comment})|(?P<w>[A-Za-z_]\w*)")
    out, at = "", 0
    for m in token.finditer(source):
        kind = "k" if m.lastgroup == "w" and m[0] in keywords else "" if m.lastgroup == "w" else str(m.lastgroup)
        if not kind:
            continue
        out += html.escape(source[at:m.start()])
        out += "\n".join(f'<span class="c-{kind}">{html.escape(part)}</span>' for part in m[0].split("\n"))
        at = m.end()
    return (out + html.escape(source[at:])).split("\n")


def block(lang: str, source: str) -> str:
    rows = "".join(f'<span class="ln">{line}\n</span>' for line in _highlight(lang, source))
    badge = f'<span class="lang">{html.escape(lang)}</span>' if lang else ""
    copy = ('<button type="button" title="Copy" onclick="navigator.clipboard.writeText(this.nextElementSibling.textContent)">'
            "copy</button>")
    return f'<div class="codebox">{badge}{copy}<pre class="code">{rows}</pre></div>'


CSS = """
.codebox{position:relative;margin:10px 0}.codebox pre.code{counter-reset:ln;overflow:auto;padding:10px 12px;background:#f8fafc;color:#1a1a1a;border:1px solid #e3e8ef;border-radius:6px;font:12px/1.5 Consolas,monospace}
.codebox .ln::before{counter-increment:ln;content:counter(ln);display:inline-block;width:3em;margin-right:10px;text-align:right;color:#94a3b8;user-select:none}
.codebox .lang{position:absolute;right:56px;top:4px;font-size:11px;color:#64748b}.codebox button{position:absolute;right:6px;top:3px;font-size:11px}
.c-k{color:#1d4ed8;font-weight:600}.c-c{color:#15803d}.c-s{color:#b45309}
.d-add{background:#e4f6e7;color:#1f6b33}.d-del{background:#fde8e8;color:#b42318}.d-hunk{color:#1d4ed8}.d-file{font-weight:600}
@media print{.codebox button{display:none}}
"""