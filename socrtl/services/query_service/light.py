"""The first screen of a design answered from the per-block rows, without loading the design.

Every method returns None when it cannot give the same answer as the full load (an older database, waiver files, a
failed build, expanded blocks ...): the caller then loads the design as before.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from socrtl.model.persistence import SnapshotStore, StoreError
from socrtl.model.persistence.blocks import load_head_info, load_level, read_blocks
from socrtl.model.schema import Instance
from socrtl.services.query_service.schematic import scope_graph
from socrtl.services.query_service.service import QueryService, _natural


class _Tree(QueryService):
    """``QueryService.hierarchy`` over instances read block by block (only the levels asked for)."""

    def __init__(self, conn: Any, sid: str, tops: list[Instance], depth: int) -> None:  # noqa: D107 - no full model
        self._tops = tops
        kids: dict[str, list[Instance]] = {}
        level = tops
        for _ in range(depth + 1):   # one more than shown: the last rows need their child count
            ids = [i.id for i in level]
            level = read_blocks(conn, sid, "children", ids)
            for i in sorted(level, key=lambda x: x.id):
                kids.setdefault(i.parent_id, []).append(i)
            if not level:
                break
        self._children = kids
        self._cache: dict[str, list[Instance]] = {}

    def get_top(self) -> list[Instance]:
        return self._tops

    def _sorted_children(self, instance_id: str) -> list[Instance]:
        if instance_id not in self._cache:
            self._cache[instance_id] = sorted(self._children.get(instance_id, ()), key=lambda i: _natural(i.path))
        return self._cache[instance_id]


class LightView:
    def __init__(self, db: Path, sid: str) -> None:
        self.db, self.sid = db, sid

    def _open(self) -> tuple[Any, dict[str, Any], Any] | None:
        try:
            store = SnapshotStore(self.db, read_only=True)
        except StoreError:   # e.g. a newer database format: the normal path reports it
            return None
        info = load_head_info(store._conn, self.sid)
        head = store.load_head(self.sid) if info else None
        if head is None or head.compilation.status.value != "ok" or self._has_waivers(head.project):
            store.close()
            return None
        return store, info, head

    @staticmethod
    def _has_waivers(project: Any) -> bool:
        root = Path(project.root_dir)
        manifest = root / "project.yaml"
        listed = manifest.is_file() and "\nwaivers:" in "\n" + manifest.read_text(encoding="utf-8", errors="replace")
        return listed or (root / "waivers" / "waivers.yaml").is_file()

    def summary(self) -> dict[str, Any] | None:
        got = self._open()
        if got is None:
            return None
        store, info, head = got
        store.close()
        issues = {"error": 0, "warning": 0, "note": 0, **info["issues"]}
        return {"snapshot_id": self.sid, "project": head.project.name, "top": head.project.top,
                "status": head.compilation.status.value, "compile_pass": True, "created_at": head.compilation.created_at,
                "counts": {k: info[k] for k in ("instances", "endpoints", "edges", "findings", "errors", "warnings")},
                "issues": issues, "project_dir": str(head.project.root_dir)}

    def hierarchy(self, depth: int, root: str | None, group: bool) -> list[dict] | None:
        got = self._open()
        if got is None:
            return None
        store = got[0]
        try:
            if root or depth > 6:
                return None
            tops = read_blocks(store._conn, self.sid, "children", ["<top>"])
            return _Tree(store._conn, self.sid, tops, depth).hierarchy(depth=depth, group_replicated=group) if tops else None
        finally:
            store.close()

    def files(self) -> list[Any] | None:
        """The compiled source files: what the check for edits made outside the GUI compares with the disk."""
        got = self._open()
        if got is None:
            return None
        store = got[0]
        try:
            return read_blocks(store._conn, self.sid, "files", ["<all>"])
        finally:
            store.close()

    def usable(self) -> bool:
        """Whether this view can still answer (no waiver file has appeared, for one)."""
        got = self._open()
        if got is None:
            return False
        got[0].close()
        return True

    def findings(self) -> list[Any] | None:
        got = self._open()
        if got is None:
            return None
        store = got[0]
        try:
            return read_blocks(store._conn, self.sid, "all_findings", ["<all>"])
        finally:
            store.close()

    def graph(self, scope: str, expand: tuple[str, ...], max_nodes: int, group: bool, detail: bool) -> Any | None:
        if expand:   # grandchildren are not part of a level
            return None
        got = self._open()
        if got is None:
            return None
        store, _info, head = got
        try:
            part = load_level(store._conn, self.sid, scope, head.project, head.compilation)
        except KeyError:
            return None
        finally:
            store.close()
        return scope_graph(part, scope, (), max_nodes, group, detail, active_findings=part.check_findings)