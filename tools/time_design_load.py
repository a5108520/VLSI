"""Where does the time go for a big design? Read-only: loads the latest snapshot and runs two searches. Prints no design names.

    python tools/time_design_load.py <design.db> [--profile]     (--profile: slowest functions; makes the load slower)
"""

from __future__ import annotations

import cProfile
import os
import pstats
import sys
import time
from pathlib import Path


def _find_code() -> None:
    """The source tree, or the newest code folder inside an installed release."""
    root = Path(__file__).resolve().parents[1]
    if (root / "socrtl" / "__init__.py").is_file():
        sys.path.insert(0, str(root))
        return
    found = sorted(root.rglob("socrtl/__init__.py"), key=lambda p: p.stat().st_mtime)
    if found:
        sys.path.insert(0, str(found[-1].parent.parent))


_find_code()

from socrtl.model.persistence import SnapshotStore  # noqa: E402
from socrtl.services.query_service import QueryService  # noqa: E402
from socrtl.services.search_service import run_search  # noqa: E402


def peak_gb() -> str:
    try:
        import resource   # Linux: ru_maxrss is in KB

        return f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024:.1f} GB"
    except ImportError:
        return "n/a"


def timed(label: str, action):
    print(f"{label} ...", flush=True)
    t = time.perf_counter()
    result = action()
    print(f"RESULT {label}: {time.perf_counter() - t:.1f} s, peak memory {peak_gb()}", flush=True)
    return result


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--profile"]
    if len(args) != 1 or not Path(args[0]).is_file():
        sys.exit(__doc__)
    db = Path(args[0])
    print(f"RESULT database: {os.path.getsize(db) / 1e9:.2f} GB", flush=True)
    store = SnapshotStore(db, read_only=True)
    sid = store.latest_snapshot_id()
    profile = cProfile.Profile() if "--profile" in sys.argv else None
    if profile:
        profile.enable()
    service = timed("load model", lambda: QueryService.from_store(store, sid))
    if profile:
        profile.disable()
        pstats.Stats(profile, stream=sys.stdout).sort_stats("tottime").print_stats(8)
    store.close()
    m = service.model
    print(f"RESULT objects: {len(m.instances)} instances, {len(m.endpoints)} endpoints, {len(m.edges)} edges")
    timed("first search", lambda: run_search(m, "kind:port name:clk*"))
    timed("second search", lambda: run_search(m, "kind:port name:rst*"))


if __name__ == "__main__":
    main()