"""Name / path patterns, one syntax for every search-like feature (pattern search, path finder, CLI, GUI filters).

    plain text     the feature's literal meaning: an exact name, a scope prefix, or a substring for free words
    glob           ``*`` = any characters inside ONE hierarchy level (never a ``.``), ``**`` = across levels,
                   ``?`` = one character. ``[`` ``]`` are literal, so ``g_gpc[3]`` matches the generate copy itself.
    regex          ``re:<expr>`` or ``/<expr>/`` (Python syntax), searched anywhere in the text (anchor with ^ $)

Matching is case-insensitive. A bad regex raises :class:`PatternError` (never silently matches nothing).
"""

from __future__ import annotations

import re
from collections.abc import Callable

Matcher = Callable[[str], bool]


class PatternError(ValueError):
    pass


def _regex_body(text: str) -> str | None:
    if text.startswith("re:"):
        return text[3:]
    if len(text) >= 2 and text.startswith("/") and text.endswith("/"):
        return text[1:-1]
    return None


def is_pattern(text: str) -> bool:
    """True when ``text`` is a glob or a regex (not a literal name / path)."""
    return _regex_body(text) is not None or "*" in text or "?" in text


def glob_regex(text: str) -> str:
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == "*":
            if text.startswith("**", i):
                out.append(".*")
                i += 2
                continue
            out.append(r"[^.]*")
        elif c == "?":
            out.append(r"[^.]")
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def compile_pattern(text: str, plain: str = "exact") -> Matcher:
    """``plain``: what a literal means - ``exact`` (whole text), ``prefix`` (hierarchy prefix) or ``substring``."""
    body = _regex_body(text)
    if body is not None:
        try:
            rx = re.compile(body, re.I)
        except re.error as exc:
            raise PatternError(f"bad regular expression '{body}': {exc}") from None
        return lambda s: rx.search(s) is not None
    if "*" in text or "?" in text:
        rx = re.compile(glob_regex(text), re.I)
        return lambda s: rx.fullmatch(s) is not None
    low = text.lower()
    if plain == "substring":
        return lambda s: low in s.lower()
    if plain == "prefix":
        return lambda s: (t := s.lower()) == low or t.startswith(low + ".") or t.startswith(low + "[")
    return lambda s: s.lower() == low


def scope_matcher(text: str) -> Matcher:
    """A hierarchy scope: a literal is a prefix; a pattern matches the path or any of its ancestors."""
    if not is_pattern(text):
        return compile_pattern(text, "prefix")
    m = compile_pattern(text)

    def in_scope(path: str) -> bool:
        parts = path.split(".")
        return any(m(".".join(parts[:k])) for k in range(1, len(parts) + 1))
    return in_scope
