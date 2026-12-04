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


def init_project(root: Path, name: str, top: str, filelist: Path) -> Path:
    """A project.yaml in an existing tree, pointing at an existing simulator filelist (not copied)."""
    if not IDENT.match(top):
        raise ProjectError(f"'{top}' is not a valid module name")
    root.mkdir(parents=True, exist_ok=True)
    target = root / "project.yaml"
    if target.exists():
        raise ProjectError(f"{target} already exists")
    if not filelist.is_file():
        raise ProjectError(f"filelist not found: {filelist}")
    fl = filelist.resolve()
    try:
        ref = fl.relative_to(root.resolve()).as_posix()
    except ValueError:
        ref = fl.as_posix()
    target.write_bytes((f'schema_version: "1.0"\n\nproject:\n  name: {name}\n  top: {top}\n\nsources:\n'
                        f"  - language: systemverilog\n    filelist: {ref}\n").encode())
    return target
