"""Minimal, layout-preserving text edits of project.yaml (sources and IP registration).

The patch engine knows nothing about YAML; this module finds the exact insertion offsets with the
YAML parser's node positions, so comments, ordering and the author's indentation survive. Flow
style (``files: [a, b]``) and anything unusual is refused rather than guessed.
"""

from __future__ import annotations

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode


class ProjectFileError(Exception):
    pass


def _root(text: str) -> MappingNode:
    try:
        node = yaml.compose(text)
    except yaml.YAMLError as exc:  # pragma: no cover - the manifest loaded fine before
        raise ProjectFileError(f"project.yaml is not valid YAML: {exc}") from exc
    if not isinstance(node, MappingNode):
        raise ProjectFileError("project.yaml must be a mapping")
    return node


def _get(m: MappingNode, key: str) -> Node | None:
    for k, v in m.value:
        if isinstance(k, ScalarNode) and k.value == key:
            return v
    return None


def _leaf_end(node: Node) -> int:
    if isinstance(node, ScalarNode):
        return node.end_mark.index
    kids = [n for kv in node.value for n in kv] if isinstance(node, MappingNode) else list(node.value)
    return max((_leaf_end(k) for k in kids), default=node.end_mark.index)


def _eol(text: str, idx: int) -> int:
    j = text.find("\n", idx)
    if j < 0:
        return len(text)
    return j - 1 if j > 0 and text[j - 1] == "\r" else j


def _line_start(text: str, idx: int) -> int:
    return text.rfind("\n", 0, idx) + 1


def _block_seq(node: Node | None, what: str) -> SequenceNode:
    if not isinstance(node, SequenceNode):
        raise ProjectFileError(f"{what} is not a list")
    if node.flow_style:
        raise ProjectFileError(f"{what} uses flow style ([...]); rewrite it as a block list first")
    if not node.value:
        raise ProjectFileError(f"{what} is empty")
    return node


def _dash_layout(text: str, seq: SequenceNode) -> tuple[int, int]:
    """(column of '-', column of the item content) of a block sequence."""
    first = seq.value[0]
    start = first.start_mark.index
    prefix = text[_line_start(text, start):start]
    if "-" not in prefix:
        raise ProjectFileError("cannot determine the list layout of project.yaml")
    return prefix.rindex("-"), len(prefix)


def sources_group_edit(text: str, files: list[str], library: str | None,
                       language: str = "systemverilog") -> tuple[int, int, str]:
    """Insertion (start, end, text) of a new source group after the last one."""
    seq = _block_seq(_get(_root(text), "sources"), "'sources'")
    dash, content = _dash_layout(text, seq)
    ind, cind = " " * dash, " " * content
    lines = [f"{ind}- language: {language}"]
    if library and library != "work":
        lines.append(f"{cind}library: {library}")
    lines.append(f"{cind}files:")
    lines += [f"{cind}  - {f}" for f in files]
    at = _eol(text, _leaf_end(seq.value[-1]))
    return at, at, "\n" + "\n".join(lines)


def add_files_edit(text: str, files: list[str], language: str, library: str | None = None) -> tuple[int, int, str]:
    """Insertion (start, end, text) listing ``files``: appended to the LAST direct source group of the same language
    and library that lists files as a block list, else a new group after the last one."""
    seq = _block_seq(_get(_root(text), "sources"), "'sources'")
    lib = library or "work"
    target: SequenceNode | None = None
    for grp in seq.value:
        if not isinstance(grp, MappingNode):
            continue
        lang, glib, origin, lst = (_get(grp, k) for k in ("language", "library", "origin", "files"))
        if not (isinstance(lang, ScalarNode) and lang.value == language):
            continue
        if (glib.value if isinstance(glib, ScalarNode) else "work") != lib:
            continue
        if isinstance(origin, ScalarNode) and origin.value != "direct":
            continue
        if isinstance(lst, SequenceNode) and not lst.flow_style and lst.value:
            target = lst
    if target is None:
        return sources_group_edit(text, files, library, language)
    dash, _ = _dash_layout(text, target)
    at = _eol(text, _leaf_end(target.value[-1]))
    return at, at, "".join(f"\n{' ' * dash}- {f}" for f in files)


def _ip_list_edit(text: str, key: str, value: str) -> tuple[int, int, str] | None:
    """Append ``value`` to the list ``ip.<key>`` (creating the list / the `ip:` block). None if already listed."""
    root = _root(text)
    ip = _get(root, "ip")
    if ip is None:
        sep = "" if text.endswith("\n") or not text else "\n"
        return len(text), len(text), f"{sep}\nip:\n  {key}:\n    - {value}\n"
    if not isinstance(ip, MappingNode) or ip.flow_style:
        raise ProjectFileError("'ip' must be a block mapping to be edited")
    lst = _get(ip, key)
    if lst is None:
        col = ip.start_mark.column
        at = _eol(text, _leaf_end(ip)) if ip.value else _eol(text, ip.start_mark.index)
        ind = " " * col
        return at, at, f"\n{ind}{key}:\n{ind}  - {value}"
    seq = _block_seq(lst, f"'ip.{key}'")
    if any(isinstance(n, ScalarNode) and n.value == value for n in seq.value):
        return None
    dash, _ = _dash_layout(text, seq)
    at = _eol(text, _leaf_end(seq.value[-1]))
    return at, at, f"\n{' ' * dash}- {value}"


def ip_manifest_edit(text: str, manifest_rel: str) -> tuple[int, int, str] | None:
    """Register an IP manifest under ``ip.manifests`` (None if already listed)."""
    return _ip_list_edit(text, "manifests", manifest_rel)


def ip_catalog_edit(text: str, catalog_rel: str) -> tuple[int, int, str] | None:
    """Add a catalog directory under ``ip.catalogs`` (None if already listed)."""
    return _ip_list_edit(text, "catalogs", catalog_rel)


def waivers_file_edit(text: str, rel: str) -> tuple[int, int, str] | None:
    """Append a waiver file to the top-level ``waivers:`` list (created when missing). None if already listed."""
    import re

    item = f'"{rel}"' if re.search(r"[\s:#{}\[\],&*!|>'\"%@`]", rel) else rel
    root = _root(text)
    lst = _get(root, "waivers")
    if lst is None:
        sep = "" if text.endswith("\n") or not text else "\n"
        return len(text), len(text), f"{sep}\nwaivers:\n  - {item}\n"
    seq = _block_seq(lst, "'waivers'")
    if any(isinstance(n, ScalarNode) and n.value == rel for n in seq.value):
        return None
    dash, _ = _dash_layout(text, seq)
    at = _eol(text, _leaf_end(seq.value[-1]))
    return at, at, f"\n{' ' * dash}- {item}"


# ------------------------------------------------------------------------------ removal
def _line_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Whole lines covering [start, end): from the line start to just after the line break."""
    a = _line_start(text, start)
    e = _eol(text, end)
    nl = "\r\n" if text[e:e + 2] == "\r\n" else "\n"
    b = e + len(nl) if text[e:e + len(nl)] == nl else e
    return a, b


def remove_sources_edits(text: str, listed_equal) -> list[tuple[int, int]]:
    """Deletions (start, end) that unlist source files for which ``listed_equal(path_text)`` is true.
    A group whose files are all removed (and that has no filelist) is removed whole."""
    seq = _block_seq(_get(_root(text), "sources"), "'sources'")
    out: list[tuple[int, int]] = []
    kept_groups = 0
    for grp in seq.value:
        if not isinstance(grp, MappingNode):
            kept_groups += 1
            continue
        files = _get(grp, "files")
        has_other = any(isinstance(k, ScalarNode) and k.value == "filelist" for k, _ in grp.value)
        if not isinstance(files, SequenceNode) or files.flow_style:
            kept_groups += 1
            continue
        gone = [n for n in files.value if isinstance(n, ScalarNode) and listed_equal(n.value)]
        if not gone:
            kept_groups += 1
        elif len(gone) == len(files.value) and not has_other:
            out.append(_line_span(text, _line_start(text, grp.start_mark.index), _leaf_end(grp)))
            # the group's own '- ' dash lives on its first line, which _line_span covers
        else:
            kept_groups += 1
            out += [_line_span(text, n.start_mark.index, n.end_mark.index) for n in gone]
    if kept_groups == 0:
        raise ProjectFileError("this would leave the project without any source file")
    return out


def remove_manifest_edits(text: str, listed_equal) -> list[tuple[int, int]]:
    root = _root(text)
    ip = _get(root, "ip")
    if not isinstance(ip, MappingNode):
        return []
    man = _get(ip, "manifests")
    if not isinstance(man, SequenceNode) or man.flow_style:
        return []
    gone = [n for n in man.value if isinstance(n, ScalarNode) and listed_equal(n.value)]
    if not gone:
        return []
    if len(gone) == len(man.value):  # nothing left in the list: drop the key (an empty list is invalid)
        keys = [k for k, _ in ip.value]
        if len(keys) == 1:  # ... and the whole `ip:` block if it held nothing else
            key = next(k for k, v in root.value if v is ip)
            a, b = _line_span(text, key.start_mark.index, _leaf_end(ip))
            if a > 0 and not text[b:].strip():  # the block ends the file: a blank separator line goes with it
                pa = _line_start(text, a - 1)
                if not text[pa:a].strip():
                    a = pa
            return [(a, b)]
        key = next(k for k, v in ip.value if v is man)
        return [_line_span(text, key.start_mark.index, _leaf_end(man))]
    return [_line_span(text, n.start_mark.index, n.end_mark.index) for n in gone]


def top_edit(text: str, new_top: str) -> tuple[int, int, str]:
    """Replacement (start, end, text) of ``project.top`` (layout and comments around it are kept)."""
    proj = _get(_root(text), "project")
    if not isinstance(proj, MappingNode):
        raise ProjectFileError("project.yaml has no 'project:' block")
    top = _get(proj, "top")
    if not isinstance(top, ScalarNode):
        raise ProjectFileError("project.top is not a plain value")
    return top.start_mark.index, top.end_mark.index, new_top
