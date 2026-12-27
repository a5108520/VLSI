"""`project new` / `project init`: a project folder with the layout the tools expect.

    my_soc/
      project.yaml          top, sources (a VCS/xrun style filelist), defines, ip: {catalogs}
      filelists/rtl.f       the source list (edit it like any simulator filelist)
      rtl/                  your design
      catalog/              this project's own IP catalog: drop IPs here (`socbuilder ip add`)
      ip/                   IP vendored into the design by `edit add-ip` (<name>/<version>/...)
      README.md             this layout
"""

from __future__ import annotations

import re
from pathlib import Path

from .models import ProjectError

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

README = """# {name}

Created by `socbuilder project new`.

| Path | What |
|---|---|
| `project.yaml` | top module, sources (the filelist), defines, `ip:` catalogs / registered IP |
| `filelists/rtl.f` | source list in VCS/xrun style: files, `+incdir+`, `+define+`, `-y`/`-v`, `-f`/`-F`, `-makelib` |
| `rtl/` | your RTL |
| `catalog/` | this project's own IP catalog: add IPs with `socbuilder ip add <ip-dir> --catalog catalog` |
| `ip/` | IP that `socbuilder edit add-ip` copied into the design (do not edit by hand) |

Work from this folder: `socbuilder compile project.yaml`, then `socbuilder hierarchy`, `check`, `serve`.
"""

EXAMPLE_TOP = """module {top} (
    input  logic clk,
    input  logic rst_n,
    output logic led
);
    logic toggle;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) toggle <= 1'b0;
        else        toggle <= ~toggle;
    end
    assign led = toggle;
endmodule
"""


def new_project(root: Path, name: str, top: str, example: bool = True) -> Path:
    if not IDENT.match(top):
        raise ProjectError(f"'{top}' is not a valid module name")
    if root.exists() and any(root.iterdir()):
        raise ProjectError(f"{root} is not empty: refusing to overwrite")
    for d in ("rtl", "filelists", "catalog", "ip"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "catalog" / ".gitkeep").write_bytes(b"")
    (root / "ip" / ".gitkeep").write_bytes(b"")
    files = ""
    if example:
        (root / "rtl" / f"{top}.sv").write_bytes(EXAMPLE_TOP.format(top=top).encode())
        files = f"rtl/{top}.sv\n"
    (root / "filelists" / "rtl.f").write_bytes(
        ("// Source list (VCS/xrun style). Examples:\n//   +incdir+rtl/include\n//   +define+SYNTHESIS\n"
         "//   -y libs/cells  +libext+.v      (modules found by name)\n//   -f other.f   -F sub/list.f\n" + files).encode())
    (root / "project.yaml").write_bytes((
        f'schema_version: "1.0"\n\nproject:\n  name: {name}\n  top: {top}\n\nsources:\n  - language: systemverilog\n'
        "    filelist: filelists/rtl.f\n\nip:\n  catalogs:\n    - catalog\n").encode())
    (root / "README.md").write_bytes(README.format(name=name).encode())
    return root / "project.yaml"


_VHDL_EXTS = {".vhd", ".vhdl"}
_SV_EXTS = {".sv", ".v", ".svh", ".vh", ".svp", ".vp"}


def _rel_posix(p: Path, root: Path) -> str:
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _scan_filelist_langs(filelist: Path) -> tuple[bool, bool]:
    """Fallback extension scan when parse_filelist cannot resolve an unset $VAR: (has_sv, has_vhdl)."""
    from .filelist import _TOKEN, _blank_block_comments, _strip_comment

    has_sv = has_vhdl = False
    try:
        text = _blank_block_comments(filelist.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False, False
    for raw in text.splitlines():
        line = _strip_comment(raw)
        if not line:
            continue
        for tok in _TOKEN.findall(line):
            t = tok.strip('"')
            if t.startswith(("-", "+")):
                continue
            ext = Path(t).suffix.lower()
            if ext in _VHDL_EXTS:
                has_vhdl = True
            elif ext in _SV_EXTS:
                has_sv = True
    return has_sv, has_vhdl


def _group_by_lib(files: list[Path], file_libs: dict[Path, str], lang: str, root: Path) -> list[dict]:
    """Preserve file order while splitting into source groups whenever library changes."""
    groups: list[dict] = []
    for f in files:
        lib = file_libs.get(f, "work")
        rel = _rel_posix(f, root)
        if groups and groups[-1].get("_lib") == lib:
            groups[-1]["files"].append(rel)
        else:
            entry: dict = {"language": lang, "_lib": lib, "files": [rel]}
            if lib != "work":
                entry["library"] = lib
            groups.append(entry)
    for g in groups:
        g.pop("_lib", None)
    return groups


def init_project(root: Path, name: str, top: str, filelist: Path) -> Path:
    """A project.yaml in an existing tree, pointing at an existing simulator filelist (not copied).
    Auto-detects VHDL-only and mixed SV+VHDL filelists instead of always assuming SystemVerilog."""
    import yaml

    from .filelist import parse_filelist

    if not IDENT.match(top):
        raise ProjectError(f"'{top}' is not a valid module name")
    root.mkdir(parents=True, exist_ok=True)
    target = root / "project.yaml"
    if target.exists():
        raise ProjectError(f"{target} already exists")
    if not filelist.is_file():
        raise ProjectError(f"filelist not found: {filelist}")
    fl = filelist.resolve()
    ref = _rel_posix(fl, root)

    parsed = None
    try:
        parsed = parse_filelist(fl, root.resolve())
    except ProjectError:
        parsed = None

    if parsed is not None:
        vhdl_files = [f for f in parsed.files if f.suffix.lower() in _VHDL_EXTS]
        sv_files = [f for f in parsed.files if f.suffix.lower() not in _VHDL_EXTS]
        if vhdl_files and not sv_files:
            lang = "vhdl"
        elif vhdl_files and sv_files:
            # Mixed SV + VHDL filelist: split into language-typed source groups and carry filelist directives.
            doc: dict = {
                "schema_version": "1.0",
                "project": {"name": name, "top": top},
                "sources": [
                    *_group_by_lib(vhdl_files, parsed.file_libs, "vhdl", root),
                    *_group_by_lib(sv_files, parsed.file_libs, "systemverilog", root),
                ],
            }
            if parsed.include_dirs:
                doc["include_dirs"] = [_rel_posix(d, root) for d in dict.fromkeys(parsed.include_dirs)]
            if parsed.defines:
                doc["defines"] = {k: ("" if v is None else v) for k, v in parsed.defines.items()}
            if parsed.library_dirs:
                doc["library_dirs"] = [_rel_posix(d, root) for d in dict.fromkeys(parsed.library_dirs)]
            if parsed.library_files:
                doc["library_files"] = [_rel_posix(f, root) for f in dict.fromkeys(parsed.library_files)]
            if parsed.library_exts:
                doc["library_exts"] = list(dict.fromkeys(parsed.library_exts))
            header = f"# Split from mixed SystemVerilog + VHDL filelist: {ref}\n"
            target.write_bytes((header + yaml.safe_dump(doc, sort_keys=False)).encode("utf-8"))
            return target
        else:
            lang = "systemverilog"
    else:
        has_sv, has_vhdl = _scan_filelist_langs(fl)
        lang = "vhdl" if (has_vhdl and not has_sv) else "systemverilog"

    target.write_bytes((f'schema_version: "1.0"\n\nproject:\n  name: {name}\n  top: {top}\n\nsources:\n'
                        f"  - language: {lang}\n    filelist: {ref}\n").encode())
    return target
