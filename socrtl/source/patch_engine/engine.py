"""Byte-exact text edit application, unified-diff generation and patch application.

Zero knowledge of HDL (enforced by an architecture test): files, byte offsets, replacement
text and hashes only.

Guarantees
----------
* every edit names the SHA-256 of the whole file it was computed against; any mismatch aborts;
* overlapping edits are rejected (touching edits and several insertions at one point are fine,
  and insertions keep the order they were given);
* untouched bytes are never rewritten: no reformatting, comments and line endings survive;
* inserted text uses the file's own line ending (CRLF files stay CRLF);
* the diff is standard unified format (``patch -p1`` / ``git apply`` compatible) and
  ``apply_patch`` can replay it with exact-context matching (no fuzz).
"""

from __future__ import annotations

import difflib
import hashlib
import re
from collections.abc import Callable

from .models import FileCreate, TextEdit


class PatchError(Exception):
    """Base class for patch-engine failures."""


class HashMismatchError(PatchError):
    pass


class OverlappingEditsError(PatchError):
    pass


class EditRangeError(PatchError):
    pass


class PatchApplyError(PatchError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def detect_eol(data: bytes) -> str:
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def _normalize_eol(text: str, eol: str) -> str:
    return text.replace("\r\n", "\n").replace("\n", eol)


def apply_edits(edits: list[TextEdit], read: Callable[[str], bytes], creates: list[FileCreate] | tuple = (),
                exists: Callable[[str], bool] | None = None) -> dict[str, bytes]:
    """Apply all edits (and file creations); returns {file: new bytes} for the files that change
    or appear. Atomic: raises before returning anything if any edit is invalid. A created file
    must not exist (``exists``), must not also be edited, and may be created only once."""
    created: dict[str, bytes] = {}
    for c in creates:
        if c.file in created:
            raise PatchError(f"{c.file}: created twice ({c.reason})")
        if exists is not None and exists(c.file):
            raise PatchError(f"{c.file}: already exists, refusing to create it ({c.reason})")
        created[c.file] = c.content.encode("utf-8")
    clash = sorted({e.file for e in edits} & created.keys())
    if clash:
        raise PatchError(f"{clash[0]}: is both created and edited in one plan")
    by_file: dict[str, list[tuple[int, TextEdit]]] = {}
    for i, e in enumerate(edits):
        by_file.setdefault(e.file, []).append((i, e))
    out: dict[str, bytes] = {}
    for file, items in by_file.items():
        data = read(file)
        actual = sha256_bytes(data)
        for _, e in items:
            if e.expected_original_hash != actual:
                raise HashMismatchError(
                    f"{file}: file changed since the edit was planned "
                    f"(expected {e.expected_original_hash[:12]}, found {actual[:12]})")
            if not (0 <= e.start_byte <= e.end_byte <= len(data)):
                raise EditRangeError(f"{file}: edit range [{e.start_byte}, {e.end_byte}) is outside "
                                     f"the file (size {len(data)}) - {e.reason}")
        ordered = sorted(items, key=lambda t: (t[1].start_byte, t[1].end_byte, t[0]))
        for (_, a), (_, b) in zip(ordered, ordered[1:], strict=False):
            if a.end_byte > b.start_byte:
                raise OverlappingEditsError(
                    f"{file}: overlapping edits [{a.start_byte},{a.end_byte}) ({a.reason}) and "
                    f"[{b.start_byte},{b.end_byte}) ({b.reason})")
        eol = detect_eol(data)
        pieces: list[bytes] = []
        cur = 0
        for _, e in ordered:
            pieces.append(data[cur:e.start_byte])
            pieces.append(_normalize_eol(e.replacement, eol).encode("utf-8"))
            cur = e.end_byte
        pieces.append(data[cur:])
        new = b"".join(pieces)
        if new != data:
            out[file] = new
    out.update(created)
    return out


# ------------------------------------------------------------------ unified diff
_LINES = re.compile(r"[^\n]*\n|[^\n]+")


def _lines(data: bytes) -> list[str]:
    """Split on '\\n' only (str.splitlines would also split on form feeds etc.)."""
    return _LINES.findall(data.decode("utf-8", "surrogateescape"))


def unified_diff(rel_path: str, old: bytes | None, new: bytes, context: int = 3) -> str:
    """``old=None`` means the file is created (``--- /dev/null``)."""
    if old == new:
        return ""
    a, b = _lines(old or b""), _lines(new)
    out: list[str] = [f"diff --git a/{rel_path} b/{rel_path}\n"]
    if old is None:
        out.append("new file mode 100644\n")
    gen = difflib.unified_diff(a, b, fromfile="/dev/null" if old is None else f"a/{rel_path}", tofile=f"b/{rel_path}",
                               n=context, lineterm="\n")
    for line in gen:
        out.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return "".join(out)


def make_patch(files: dict[str, tuple[bytes | None, bytes]], context: int = 3) -> str:
    """{rel_path: (old, new)} -> one patch, files in sorted order. ``old=None``: a new file."""
    return "".join(unified_diff(p, o, n, context) for p, (o, n) in sorted(files.items()))


# ------------------------------------------------------------------ patch applier
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_patch(text: str) -> dict[str, list[tuple[int, int, list[str]]]]:
    """-> {path: [(old_start, old_len, body_lines)]} (body lines keep their ' ', '-', '+', '\\\\' tag)."""
    files: dict[str, list[tuple[int, int, list[str]]]] = {}
    cur: str | None = None
    lines = _LINES.findall(text)  # '\\n' only: splitlines() would also split on \\r, \\x0c, \\u2028
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("+++ "):
            path = ln[4:].rstrip("\n").split("\t")[0]
            cur = path[2:] if path.startswith("b/") else path
            files.setdefault(cur, [])
            i += 1
            continue
        m = _HUNK.match(ln)
        if m and cur is not None:
            old_start, old_len = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            new_len = int(m.group(4) if m.group(4) is not None else 1)
            body: list[str] = []
            i += 1
            seen_old = seen_new = 0
            while i < len(lines) and (seen_old < old_len or seen_new < new_len
                                      or (lines[i].startswith("\\"))):
                t = lines[i]
                if t.startswith("\\"):
                    body.append(t)
                elif t[:1] == " ":
                    seen_old += 1
                    seen_new += 1
                    body.append(t)
                elif t[:1] == "-":
                    seen_old += 1
                    body.append(t)
                elif t[:1] == "+":
                    seen_new += 1
                    body.append(t)
                else:
                    break
                i += 1
            files[cur].append((old_start, old_len, body))
            continue
        i += 1
    return files


def patch_creations(patch: str) -> set[str]:
    """Paths the patch creates (``--- /dev/null``)."""
    out: set[str] = set()
    lines = _LINES.findall(patch)
    for i, ln in enumerate(lines[:-1]):
        if ln.startswith("--- /dev/null") and lines[i + 1].startswith("+++ "):
            path = lines[i + 1][4:].rstrip("\n").split("\t")[0]
            out.add(path[2:] if path.startswith("b/") else path)
    return out


def apply_patch(patch: str, read: Callable[[str], bytes]) -> dict[str, bytes]:
    """Replay a unified diff with exact context matching. Raises PatchApplyError on any mismatch.
    A file created by the patch must not exist (``read`` must raise FileNotFoundError/KeyError)."""
    out: dict[str, bytes] = {}
    creations = patch_creations(patch)
    for path, hunks in parse_patch(patch).items():
        if path in creations:
            try:
                read(path)
            except (FileNotFoundError, KeyError):
                src: list[str] = []
            else:
                raise PatchApplyError(f"{path}: the patch creates this file but it already exists")
        else:
            src = _lines(read(path))
        res: list[str] = []
        pos = 0  # index into src
        for old_start, old_len, body in hunks:
            start = old_start - 1 if old_len > 0 else old_start  # `-n,0` means "after line n"
            if start < pos or start > len(src):
                raise PatchApplyError(f"{path}: hunk at line {old_start} is out of order or out of range")
            res.extend(src[pos:start])
            pos = start
            last_tag = ""
            for t in body:
                tag, text = t[:1], t[1:]
                if tag == "\\":  # "\ No newline at end of file" applies to the previous line
                    if last_tag in ("+", " ") and res and res[-1].endswith("\n"):
                        res[-1] = res[-1][:-1]
                    continue
                if tag in (" ", "-"):
                    if pos >= len(src):
                        raise PatchApplyError(f"{path}: patch context runs past the end of the file")
                    have = src[pos]
                    if have != text and have.rstrip("\n") != text.rstrip("\n"):
                        raise PatchApplyError(
                            f"{path}:{pos + 1}: patch does not match the file "
                            f"(expected {text.rstrip()!r}, found {have.rstrip()!r})")
                    if tag == " ":
                        res.append(have)
                    pos += 1
                else:
                    res.append(text)
                last_tag = tag
        res.extend(src[pos:])
        out[path] = "".join(res).encode("utf-8", "surrogateescape")
    return out
