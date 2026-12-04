#!/usr/bin/env python
"""Phase A demo: compile the regression SoC and show what the connectivity model found.

    python demo_phase_a.py [--db /local/disk/demo.db]

Read-only walk over the compiled snapshot. (Query commands arrive in Phase C; this script
only uses the stored model, never the compiler directly.)
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "socrtl/tests/regression_designs/soc_v1/project.yaml"
SOC, GPU = "soc_top", "soc_top.u_cluster.u_accel.u_gpu"

from socrtl.model.persistence import SnapshotStore  # noqa: E402
from socrtl.model.schema import EdgeKind, MappingKind  # noqa: E402


def title(t: str) -> None:
    print(f"\n=== {t} ===")


def fmt(e) -> str:
    sr = "" if e.source_lsb is None else f"[{e.source_lsb}+:{e.width}]"
    tr = "" if e.target_lsb is None else f"[{e.target_lsb}+:{e.width}]"
    why = f"  ({e.detail})" if e.detail and e.mapping == MappingKind.UNKNOWN else ""
    return (f"{e.source_id[3:]}{sr}  ->  {e.target_id[3:]}{tr}   "
            f"{e.kind.value} / {e.mapping.value}{why}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(Path(tempfile.gettempdir()) / "socbuilder_demo.db"))
    db = ap.parse_args().db

    title("1. Compile + elaborate the SoC (Slang), record an immutable snapshot")
    r = subprocess.run([sys.executable, "-m", "socrtl.apps.cli.main", "compile", str(PROJECT),
                        "--db", db], cwd=ROOT, text=True, capture_output=True)
    print(r.stdout.strip() or r.stderr.strip())
    if r.returncode not in (0,):
        return r.returncode

    with SnapshotStore(db) as s:
        m = s.load(s.latest_snapshot_id())
    edges = m.edges
    ep = {e.id: e for e in m.endpoints}
    summ = {x.endpoint_id: x for x in m.endpoint_summaries}

    def between(src, dst):
        return [e for e in edges if e.source_id == f"ep:{src}" and e.target_id == f"ep:{dst}"]

    title("2. Hierarchy (5 levels)")
    for i in sorted(m.instances, key=lambda i: i.path):
        if "g_gpc[" in i.path and "g_gpc[0]" not in i.path:
            continue
        print(f"{'  ' * i.path.count('.')}{i.name:12} {i.definition_name}")
    print("  (g_gpc[1..3] hidden: identical to g_gpc[0])")

    title("3. dft_en travels through 4 hierarchy levels - every hop is kept")
    hops = [(f"{SOC}.dft_en", f"{SOC}.u_cluster.test_mode"),
            (f"{SOC}.u_cluster.test_mode", f"{SOC}.u_cluster.u_accel.scan_enable"),
            (f"{SOC}.u_cluster.u_accel.scan_enable", f"{GPU}.dft_in"),
            (f"{GPU}.dft_in", f"{GPU}.g_gpc[0].u_gpc.scan_en")]
    for a, b in hops:
        for e in between(a, b):
            print(fmt(e))
    print("shortcut dft_en -> gpc scan_en (must not exist):",
          bool(between(f"{SOC}.dft_en", f"{GPU}.g_gpc[0].u_gpc.scan_en")))

    title("4. Bus slices: ONE ranged edge per generate copy (not one per bit)")
    for i in range(4):
        for e in between(f"{GPU}.bus", f"{GPU}.g_gpc[{i}].u_gpc.data_i"):
            print(fmt(e))
    wide = [e for e in edges if e.width == 128][:1]
    print("a 128-bit bus is one row:", *(fmt(e) for e in wide), sep="\n  ")

    title("5. Intentional defects, as the model sees them")
    for e in between(f"{SOC}.u_cluster.cfg_bus", f"{SOC}.u_cluster.u_accel.cfg_i"):
        print("width mismatch      :", fmt(e))
    sm = summ[f"ep:{GPU}.scan_mode"]
    print(f"unconnected port    : {GPU}.scan_mode  incoming edges={sm.in_edges}  "
          f"(it feeds {sm.out_edges} loads inside the GPU)")
    orphan = summ[f"ep:{SOC}.u_cluster.u_accel.accel_orphan"]
    print(f"undriven signal     : u_accel.accel_orphan  incoming={orphan.in_edges}  "
          f"outgoing={orphan.out_edges}")
    for e in edges:
        if e.kind == EdgeKind.CONSTANT_DRIVE and e.target_id.endswith((".tie_lo", ".bypass")):
            c = ep[e.source_id]
            print(f"constant-tied input : {c.constant_value} -> {e.target_id[3:]}")

    title("6. Honest about what it cannot resolve yet (Phase B)")
    unk = [e for e in edges if e.mapping == MappingKind.UNKNOWN]
    print(f"{len(unk)} of {len(edges)} edges are UNKNOWN (concat / replication / operators / ternary):")
    for e in unk[:3]:
        print("  ", fmt(e))

    title("Totals")
    print(f"{len(m.instances)} instances, {len(m.endpoints)} endpoints, {len(edges)} edges, "
          f"snapshot {m.snapshot_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
