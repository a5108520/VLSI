"""Group replicated objects (generate-loop / array copies) for display.

``top.g[0].u.scan_en`` ... ``top.g[63].u.scan_en`` -> one group
``top.g[*].u.scan_en`` labelled ``top.g[0:63].u.scan_en`` (64 members), so a client
never has to draw 64 near-identical nodes.
"""

from __future__ import annotations

import re

from .models import Group

_IDX = re.compile(r"\[(\d+)\]")


def group_key(path: str) -> str:
    return _IDX.sub("[*]", path)


def group_paths(paths: list[str], min_size: int = 2) -> tuple[Group, ...]:
    """Groups of >= min_size paths sharing a key that contains at least one index."""
    buckets: dict[str, list[str]] = {}
    for p in paths:
        k = group_key(p)
        if k != p:
            buckets.setdefault(k, []).append(p)
    out: list[Group] = []
    for k, members in sorted(buckets.items()):
        if len(members) < min_size:
            continue
        members = sorted(members, key=_natural)
        out.append(Group(key=k, label=_label(k, members), count=len(members),
                         members=tuple(members)))
    return tuple(out)


def _natural(p: str) -> list[int | str]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p)]


def _label(key: str, members: list[str]) -> str:
    """Replace each [*] by [min:max] over the members' indices at that position."""
    cols = key.count("[*]")
    per_col: list[list[int]] = [[] for _ in range(cols)]
    for m in members:
        for i, v in enumerate(_IDX.findall(m)):
            per_col[i].append(int(v))
    it = iter(per_col)

    def sub(_: re.Match[str]) -> str:
        vals = next(it)
        lo, hi = min(vals), max(vals)
        return f"[{lo}:{hi}]" if lo != hi else f"[{lo}]"

    return re.sub(r"\[\*\]", sub, key)
