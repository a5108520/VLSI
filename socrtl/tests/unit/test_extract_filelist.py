"""extract_filelist: restructure a filelist (nested .f) with a minimal, validated patch (EXPORT acceptance test 6)."""

from __future__ import annotations

import warnings
from pathlib import Path

from typer.testing import CliRunner

from socrtl.apps.cli.main import app as cli

from .test_build_graph import DMA, GPC, GPU, PKG, TOP, tree

warnings.filterwarnings("ignore", category=DeprecationWarning)

FLAT = {
    "project.yaml": 'schema_version: "1.0"\nproject: {name: soc, top: soc_top}\nsources:\n  - language: systemverilog\n    filelist: filelists/flat.f\n',
    "filelists/flat.f": "// the whole SoC\n+define+W=8\n+incdir+${SOC_ROOT}/include\n\n"
                        "${SOC_ROOT}/rtl/gpu_pkg.sv   // package\n"
                        "${SOC_ROOT}/rtl/gpc_top.sv\n"
                        "# the gpu\n"
                        "${SOC_ROOT}/rtl/gpu_top.sv\n"
                        "${SOC_ROOT}/rtl/dma_top.sv\n"
                        "${SOC_ROOT}/rtl/soc_top.sv\n",
    "rtl/gpu_pkg.sv": PKG, "rtl/gpc_top.sv": GPC, "rtl/gpu_top.sv": GPU, "rtl/dma_top.sv": DMA, "rtl/soc_top.sv": TOP,
    "include/gpu_defs.svh": "`define GPU_DEFS 1\n",
}
r = CliRunner()


def run(*a, ok=0):
    x = r.invoke(cli, [str(i) for i in a])
    assert x.exit_code == ok, f"{a} -> {x.exit_code}\n{x.output}"
    return x.output


def setup(tmp_path, monkeypatch):
    root = tmp_path / "soc"
    monkeypatch.setenv("SOC_ROOT", str(root.resolve()))
    tree(root, FLAT)
    db = tmp_path / "d.db"
    run("compile", root / "project.yaml", "--db", db)
    return root, db


def test_extract_is_a_minimal_validated_patch_and_keeps_the_build(tmp_path, monkeypatch):
    root, db = setup(tmp_path, monkeypatch)
    before = (root / "filelists/flat.f").read_text()
    out = run("edit", "extract-filelist", "--source", "gpc_top.sv", "--source", "rtl/gpu_top.sv", "--filelist", "filelists/gpu.f",
              "--db", db, "--project", root / "project.yaml", "--out", tmp_path / "chg")
    assert "VALIDATED" in out
    assert (root / "filelists/flat.f").read_text() == before  # nothing written before apply
    patch = (tmp_path / "chg" / "rtl-change.patch").read_text()
    assert "+-f filelists/gpu.f" in patch and "gpu_pkg" not in patch.replace("filelists/flat.f", "") .split("@@")[-1]
    run("apply", tmp_path / "chg", "--yes", "--db", db, "--project-root", root)
    text = (root / "filelists/flat.f").read_text()
    assert text == ("// the whole SoC\n+define+W=8\n+incdir+${SOC_ROOT}/include\n\n"
                    "${SOC_ROOT}/rtl/gpu_pkg.sv   // package\n-f filelists/gpu.f\n# the gpu\n"
                    "${SOC_ROOT}/rtl/dma_top.sv\n${SOC_ROOT}/rtl/soc_top.sv\n")
    assert (root / "filelists/gpu.f").read_text() == "${SOC_ROOT}/rtl/gpc_top.sv\n${SOC_ROOT}/rtl/gpu_top.sv\n"
    # the real tree compiles to the identical design
    out2 = run("compile", root / "project.yaml", "--db", db, "--json")
    assert '"status": "ok"' in out2.replace("'", '"')


def test_extract_refuses_what_it_cannot_do_safely(tmp_path, monkeypatch):
    root, db = setup(tmp_path, monkeypatch)
    common = ("--db", db, "--project", root / "project.yaml", "--out", tmp_path / "c")

    def plan(*sources, fl="filelists/new.f", ok=2):
        a = ["edit", "extract-filelist", "--filelist", fl, *common]
        for s in sources:
            a += ["--source", s]
        return run(*a, ok=ok)
    assert "compile order" in plan("gpu_pkg.sv", "gpu_top.sv")          # gpc_top.sv sits between them: the order would change
    assert "not found" in plan("nothing.sv")
    assert "refusing to overwrite" in plan("gpc_top.sv", fl="filelists/flat.f")
    assert "relative to the project root" in plan("gpc_top.sv", fl="../escape.f")
    assert "use a .f file name" in plan("gpc_top.sv", fl="filelists/new.txt")
    assert not (root / "filelists/new.f").exists()
