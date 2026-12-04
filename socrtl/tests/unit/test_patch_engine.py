"""Patch engine: edits, diff, replay. No HDL anywhere in this file either."""

from __future__ import annotations

import random
import shutil
import subprocess

import pytest

from socrtl.source.patch_engine import (
    EditRangeError,
    HashMismatchError,
    OverlappingEditsError,
    PatchApplyError,
    TextEdit,
    apply_edits,
    apply_patch,
    detect_eol,
    make_patch,
    sha256_bytes,
    unified_diff,
)

FILES: dict[str, bytes] = {}


def read(p: str) -> bytes:
    return FILES[p]


def edit(data: bytes, start: int, end: int, text: str, file: str = "a.txt", reason: str = "t"):
    return TextEdit(file=file, start_byte=start, end_byte=end, replacement=text,
                    expected_original_hash=sha256_bytes(data), reason=reason)


@pytest.fixture(autouse=True)
def _files():
    FILES.clear()
    FILES["a.txt"] = b"line one\nline two\nline three\n"
    FILES["b.txt"] = b"alpha\nbeta\n"
    yield


# --------------------------------------------------------------------- edits
def test_replace_insert_delete():
    d = FILES["a.txt"]  # b"line one\nline two\nline three\n"
    out = apply_edits([edit(d, 5, 8, "ONE"), edit(d, 9, 9, "<<"), edit(d, 18, 28, "")], read)
    assert out["a.txt"] == b"line ONE\n<<line two\n\n"


def test_edits_are_exact_and_untouched_bytes_survive():
    d = b"x  =  1;   // keep   spacing\r\n\ty =   2;\n"
    out = apply_edits([edit(d, 6, 7, "42")], read=lambda _: d)
    assert out["a.txt"] == b"x  =  42;   // keep   spacing\r\n\ty =   2;\n"


def test_apply_returns_only_changed_files_and_is_atomic():
    FILES["a.txt"] = b"abc"
    e_ok = edit(FILES["a.txt"], 1, 2, "B", "a.txt")
    e_bad = TextEdit(file="b.txt", start_byte=0, end_byte=1, replacement="X",
                     expected_original_hash="0" * 64, reason="stale")
    with pytest.raises(HashMismatchError, match="b.txt: file changed since"):
        apply_edits([e_ok, e_bad], read)
    assert FILES["a.txt"] == b"abc"  # nothing written (the engine never writes)
    out = apply_edits([e_ok], read)
    assert set(out) == {"a.txt"}
    assert apply_edits([edit(b"abc", 1, 2, "b")], lambda _: b"abc") == {}  # no-op edit => no change


def test_hash_must_match_whole_file():
    d = FILES["a.txt"]
    with pytest.raises(HashMismatchError):
        apply_edits([edit(d + b"x", 0, 1, "L")], read)


def test_overlap_is_rejected_touching_is_not():
    d = b"0123456789"
    with pytest.raises(OverlappingEditsError, match=r"\[0,5\).*\[3,6\)"):
        apply_edits([edit(d, 0, 5, "A"), edit(d, 3, 6, "B")], lambda _: d)
    with pytest.raises(OverlappingEditsError):
        apply_edits([edit(d, 2, 6, "A"), edit(d, 4, 4, "ins")], lambda _: d)  # insertion inside a replaced range
    out = apply_edits([edit(d, 0, 5, "A"), edit(d, 5, 10, "B")], lambda _: d)  # touching
    assert out["a.txt"] == b"AB"


def test_insertions_at_one_point_keep_the_given_order():
    d = b"ab"
    out = apply_edits([edit(d, 1, 1, "1"), edit(d, 1, 1, "2"), edit(d, 1, 1, "3")], lambda _: d)
    assert out["a.txt"] == b"a123b"
    out = apply_edits([edit(d, 1, 1, "3"), edit(d, 1, 1, "2")], lambda _: d)
    assert out["a.txt"] == b"a32b"  # order given, not sorted by content


def test_insertion_before_a_replacement_at_the_same_offset():
    d = b"abcd"
    out = apply_edits([edit(d, 1, 3, "X"), edit(d, 1, 1, "<")], lambda _: d)
    assert out["a.txt"] == b"a<Xd"


def test_range_errors():
    d = b"abc"
    for s, e in ((-1, 1), (0, 9), (2, 1)):
        with pytest.raises((EditRangeError, ValueError)):
            apply_edits([TextEdit.model_construct(file="a.txt", start_byte=s, end_byte=e, replacement="",
                                                  expected_original_hash=sha256_bytes(d), reason="r")],
                        lambda _: d)


def test_negative_offsets_rejected_by_the_model():
    with pytest.raises(ValueError):
        TextEdit(file="a", start_byte=-1, end_byte=0, replacement="", expected_original_hash="0", reason="r")


# ----------------------------------------------------------- line endings
def test_eol_detection():
    assert detect_eol(b"a\r\nb\r\n") == "\r\n"
    assert detect_eol(b"a\nb\n") == "\n"
    assert detect_eol(b"a\nb\r\nc\n") == "\n"
    assert detect_eol(b"no newline") == "\n"


def test_inserted_text_follows_the_file_line_ending():
    crlf = b"one\r\ntwo\r\n"
    out = apply_edits([edit(crlf, 5, 5, "x\ny\n")], lambda _: crlf)
    assert out["a.txt"] == b"one\r\nx\r\ny\r\ntwo\r\n"
    lf = b"one\ntwo\n"
    out = apply_edits([edit(lf, 4, 4, "x\r\ny\n")], lambda _: lf)
    assert out["a.txt"] == b"one\nx\ny\ntwo\n"


def test_non_utf8_bytes_elsewhere_survive():
    d = b"\xff\xfe junk\nreplace me\n\x80\n"
    out = apply_edits([edit(d, d.index(b"replace"), d.index(b"replace") + 7, "KEEP")], lambda _: d)
    assert out["a.txt"] == b"\xff\xfe junk\nKEEP me\n\x80\n"


# --------------------------------------------------------------------- diff
def test_diff_is_minimal_and_standard():
    old = b"module m (\n    input a,\n    input b\n);\nendmodule\n"
    new = old.replace(b"    input b\n", b"    input b,\n    input c\n")
    d = unified_diff("rtl/m.sv", old, new)
    assert d.splitlines() == [
        "diff --git a/rtl/m.sv b/rtl/m.sv", "--- a/rtl/m.sv", "+++ b/rtl/m.sv",
        "@@ -1,5 +1,6 @@", " module m (", "     input a,", "-    input b", "+    input b,", "+    input c", " );", " endmodule"]
    assert unified_diff("x", old, old) == ""


def test_diff_keeps_crlf_and_marks_missing_final_newline():
    old, new = b"a\r\nb\r\nc", b"a\r\nB\r\nc"
    d = unified_diff("f", old, new)
    assert "-b\r\n" in d and "+B\r\n" in d
    assert d.count("\\ No newline at end of file") == 1  # the unchanged, unterminated last line
    assert apply_patch(d, lambda _: old)["f"] == new
    old2, new2 = b"a\nb", b"a\nb\nc"
    d2 = unified_diff("f", old2, new2)
    assert "\\ No newline at end of file" in d2
    assert apply_patch(d2, lambda _: old2)["f"] == new2


def test_form_feed_and_unicode_separators_are_not_line_breaks():
    sep = "\u2028"  # LINE SEPARATOR: str.splitlines() would break here, a patch must not
    old = f"a\x0cb\nc{sep}d\ne\n".encode()
    new = f"a\x0cb\nC{sep}d\ne\n".encode()
    d = unified_diff("f", old, new)
    assert apply_patch(d, lambda _: old)["f"] == new
    removed = [l for l in d.split("\n") if l.startswith("-") and not l.startswith("---")]
    assert removed == [f"-c{sep}d"]  # ONE removed line: neither \x0c nor U+2028 split a line


def test_multi_file_patch_is_sorted_and_replays():
    files = {"b.txt": (b"x\n", b"y\n"), "a.txt": (b"1\n2\n", b"1\n3\n")}
    patch = make_patch(files)
    assert patch.index("a/a.txt") < patch.index("a/b.txt")
    got = apply_patch(patch, lambda p: files[p][0])
    assert got == {p: n for p, (_, n) in files.items()}


# ------------------------------------------------------------- patch replay
def test_apply_patch_rejects_a_drifted_file():
    old, new = b"a\nb\nc\n", b"a\nB\nc\n"
    patch = unified_diff("f", old, new)
    with pytest.raises(PatchApplyError, match="does not match"):
        apply_patch(patch, lambda _: b"a\nDIFFERENT\nc\n")
    with pytest.raises(PatchApplyError):
        apply_patch(patch, lambda _: b"a\n")


def test_roundtrip_property_random_edits():
    """For random edit sets: apply -> diff -> replay must reproduce the edited bytes exactly."""
    rnd = random.Random(1234)
    alphabet = ["foo", "bar", " ", "\n", "\t", "x_y", ";", "(", ")", "\r\n"]
    for trial in range(120):
        n_lines = rnd.randint(1, 25)
        data = "".join(rnd.choice(alphabet) + ("\n" if rnd.random() < 0.7 else "") for _ in range(n_lines)).encode()
        if rnd.random() < 0.3:
            data = data.rstrip(b"\n")
        cuts = sorted(rnd.sample(range(len(data) + 1), k=min(len(data) + 1, rnd.randint(0, 6)))) if data else []
        edits, i = [], 0
        while i + 1 < len(cuts):
            s, e = cuts[i], cuts[i + 1]
            edits.append(edit(data, s, e if rnd.random() < 0.6 else s, rnd.choice(["", "NEW", "A\nB\n", "z"])))
            i += 2
        out = apply_edits(edits, lambda _: data)
        new = out.get("a.txt", data)
        patch = unified_diff("a.txt", data, new)
        replay = apply_patch(patch, lambda _: data).get("a.txt", data) if patch else data
        assert replay == new, (trial, data, new, patch)


# ------------------------------------------------- independent oracle: git apply
@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_patch_is_accepted_by_git_apply(tmp_path):
    old = b"module m (\r\n    input a,\r\n    input b\r\n);\r\nendmodule\r\n"
    new = old.replace(b"    input b\r\n", b"    input b,\r\n    input c\r\n")
    (tmp_path / "rtl").mkdir()
    (tmp_path / "rtl" / "m.sv").write_bytes(old)
    (tmp_path / "p.patch").write_bytes(unified_diff("rtl/m.sv", old, new).encode())
    r = subprocess.run(["git", "apply", "--check", "p.patch"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    subprocess.run(["git", "apply", "--whitespace=nowarn", "p.patch"], cwd=tmp_path, check=True)
    assert (tmp_path / "rtl" / "m.sv").read_bytes() == new
    patch_text = (tmp_path / "p.patch").read_bytes().decode()  # bytes: read_text() would translate CRLF
    assert apply_patch(patch_text, lambda _: old)["rtl/m.sv"] == new


# --------------------------------------------------------------- file creation (Phase K)
def test_creating_files_diff_apply_and_exactness():
    from socrtl.source.patch_engine import FileCreate, apply_patch, make_patch, patch_creations

    text = "module m;\r\nendmodule"  # CRLF, no trailing newline: kept byte-exact
    got = apply_edits([], lambda r: b"", [FileCreate(file="ip/m.sv", content=text, reason="vendor m")],
                      exists=lambda r: False)
    assert got == {"ip/m.sv": text.encode()}
    patch = make_patch({"ip/m.sv": (None, text.encode()), "a.sv": (b"x\n", b"y\n")})
    assert "new file mode 100644\n--- /dev/null\n+++ b/ip/m.sv\n@@ -0,0 +1,2 @@\n" in patch
    assert patch_creations(patch) == {"ip/m.sv"}

    def read(rel):
        if rel == "a.sv":
            return b"x\n"
        raise FileNotFoundError(rel)

    assert apply_patch(patch, read) == {"a.sv": b"y\n", "ip/m.sv": text.encode()}
    # replaying onto a tree that already has the file is refused, never merged
    with pytest.raises(PatchApplyError, match="already exists"):
        apply_patch(patch, lambda rel: b"x\n")


def test_creation_conflicts_are_refused():
    from socrtl.source.patch_engine import PatchError
    from socrtl.source.patch_engine import FileCreate

    c = FileCreate(file="n.sv", content="a", reason="r")
    with pytest.raises(PatchError, match="already exists"):
        apply_edits([], lambda r: b"", [c], exists=lambda r: True)
    with pytest.raises(PatchError, match="created twice"):
        apply_edits([], lambda r: b"", [c, c], exists=lambda r: False)
    e = TextEdit(file="n.sv", start_byte=0, end_byte=0, replacement="x", expected_original_hash="0" * 64, reason="r")
    with pytest.raises(PatchError, match="both created and edited"):
        apply_edits([e], lambda r: b"", [c], exists=lambda r: False)
