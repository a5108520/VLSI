"""Waivers: findings that were reviewed and accepted, with the reason, kept in ``waivers.yaml`` next to the project.

Waivers are applied when findings are *viewed* (CLI ``check``, REST, GUI, reports), never stored in a snapshot: a snapshot
stays immutable and a new waiver needs no recompile. A waived finding is still listed (marked, with the reason) when asked
for, it just no longer fails ``socbuilder check``. Waivers that match nothing any more are reported as stale, expired
ones are not applied, and a malformed file is refused with the reason - never silently ignored.

```yaml
waivers:
  - check: CONN007                 # check id, or a glob / regex over check ids (required)
    where: soc_top.u_cpu           # instance / endpoint scope: a path covers itself and everything below; glob / regex ok
    fingerprint: 3f2a...           # optional: exactly this one finding (stable across unrelated edits)
    reason: tie-offs by design     # required
    by: reviewer                   # optional
    until: 2027-06-30              # optional expiry date (YYYY-MM-DD); after it the waiver is not applied
```
"""

from __future__ import annotations

import datetime as _dt
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml

from socrtl.services.pattern import PatternError, compile_pattern, scope_matcher

FILE_NAME = "waivers.yaml"
DIR_NAME = "waivers"   # <project>/waivers/waivers.yaml: an INPUT (re-applied on every delivery), never in out/


class WaiverError(ValueError):
    """The waivers file (or a new waiver) is malformed."""


@dataclass
class Waiver:
    index: int
    check: str
    reason: str
    where: str | None = None
    fingerprint: str | None = None
    by: str | None = None
    until: str | None = None
    file: str | None = None
    file_index: int | None = None
    _check_m: Any = field(default=None, repr=False)
    _where_m: Any = field(default=None, repr=False)

    @property
    def expired(self) -> bool:
        return bool(self.until) and _dt.date.fromisoformat(str(self.until)) < _dt.date.today()

    def matches(self, f: Any) -> bool:
        if self.fingerprint and f.fingerprint != self.fingerprint:
            return False
        if not self._check_m(f.check_id):
            return False
        if self.where:
            paths = [p for p in (f.endpoint_path, f.instance_path) if p]
            if not any(self._where_m(p) for p in paths):
                return False
        return True

    def as_dict(self) -> dict[str, Any]:
        d = {"check": self.check, "where": self.where, "fingerprint": self.fingerprint, "reason": self.reason,
             "by": self.by, "until": self.until}
        return {k: v for k, v in d.items() if v is not None}


def default_path(root_dir: str | os.PathLike | None) -> Path | None:
    """``$SOCBUILDER_WAIVERS``, else ``<project root>/waivers/waivers.yaml``. A project that still has the older
    ``<project root>/waivers.yaml`` keeps using it until the new file exists."""
    env = os.environ.get("SOCBUILDER_WAIVERS")
    if env:
        return Path(env)
    if not root_dir:
        return None
    new, old = Path(root_dir) / DIR_NAME / FILE_NAME, Path(root_dir) / FILE_NAME
    return old if old.is_file() and not new.is_file() else new


def listed(root_dir: str | os.PathLike | None, manifest: str | os.PathLike | None = None) -> list[Path]:
    """The files project.yaml names under ``waivers:`` (``${VAR}`` expanded, relative = from the project folder)."""
    mp = Path(manifest) if manifest else (Path(root_dir) / "project.yaml" if root_dir else None)
    if mp is None or not mp.is_file():
        return []
    try:
        data = yaml.safe_load(mp.read_text("utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    items = data.get("waivers") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    from types import SimpleNamespace

    from socrtl.services.project_service.filelist import _expand
    from socrtl.services.project_service.loader import manifest_env

    try:
        env = manifest_env(SimpleNamespace(manifest_path=mp))
        out = []
        for it in items:
            p = Path(_expand(str(it), str(mp), env))
            out.append(p if p.is_absolute() else mp.parent / p)
        return out
    except Exception as exc:  # noqa: BLE001 - an undefined ${VAR}: reported with the waivers, never silent
        raise WaiverError(f"{mp}: waivers: {exc}") from None


def sources(root_dir: str | os.PathLike | None, manifest: str | os.PathLike | None = None) -> list[Path]:
    """Every waivers file in effect, in order: ``$SOCBUILDER_WAIVERS`` alone if set; else the files of project.yaml
    ``waivers:`` followed by the default file (``waivers/waivers.yaml``) when it exists."""
    env = os.environ.get("SOCBUILDER_WAIVERS")
    if env:
        return [Path(env)] if Path(env).is_file() else []
    out = listed(root_dir, manifest)
    d = default_path(root_dir)
    if d is not None and d.is_file() and d not in out:
        out.append(d)
    return out


def _make(i: int, raw: Any) -> Waiver:
    if not isinstance(raw, dict):
        raise WaiverError(f"waiver #{i + 1}: expected a mapping with check / reason, got {raw!r}")
    unknown = set(raw) - {"check", "where", "fingerprint", "reason", "by", "until"}
    if unknown:
        raise WaiverError(f"waiver #{i + 1}: unknown key(s) {', '.join(sorted(unknown))}")
    check, reason = str(raw.get("check") or "").strip(), str(raw.get("reason") or "").strip()
    if not check:
        raise WaiverError(f"waiver #{i + 1}: 'check' is required (a check id like CONN007, or a pattern)")
    if not reason:
        raise WaiverError(f"waiver #{i + 1} ({check}): 'reason' is required - say why the finding is acceptable")
    until = raw.get("until")
    if until is not None:
        try:
            _dt.date.fromisoformat(str(until))
        except ValueError:
            raise WaiverError(f"waiver #{i + 1} ({check}): 'until' must be a date YYYY-MM-DD, got {until!r}") from None
    w = Waiver(index=i, check=check, reason=reason, where=(str(raw["where"]).strip() if raw.get("where") else None),
               fingerprint=(str(raw["fingerprint"]).strip() if raw.get("fingerprint") else None),
               by=(str(raw["by"]) if raw.get("by") else None), until=(str(until) if until is not None else None))
    try:
        w._check_m = compile_pattern(check, "exact")
        w._where_m = scope_matcher(w.where) if w.where else None
    except PatternError as exc:
        raise WaiverError(f"waiver #{i + 1} ({check}): {exc}") from None
    return w


def load(path: Path | None) -> list[Waiver]:
    """The waivers of ``path``; none if the file does not exist. Raises :class:`WaiverError` on a malformed file."""
    if path is None or not Path(path).is_file():
        return []
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text("utf-8")) or {}
    except yaml.YAMLError as exc:
        raise WaiverError(f"{p}: not valid YAML ({exc})") from None
    items = data.get("waivers") if isinstance(data, dict) else None
    if items is None:
        items = []
    if not isinstance(items, list):
        raise WaiverError(f"{p}: 'waivers' must be a list")
    out = []
    p_str = str(p)
    for i, raw in enumerate(items):
        w = _make(i, raw)
        w.file = p_str
        w.file_index = i
        out.append(w)
    return out


def load_all(paths: Iterable[Path]) -> list[Waiver]:
    """The waivers of several files, in order (numbered across them). A listed file that is missing or malformed is an
    error that names the file."""
    out: list[Waiver] = []
    for p in paths:
        if not Path(p).is_file():
            raise WaiverError(f"{p}: waivers file not found (listed in project.yaml)")
        try:
            ws = load(p)
        except WaiverError as exc:
            raise WaiverError(str(exc) if str(p) in str(exc) else f"{p}: {exc}") from None
        p_str = str(Path(p))
        for file_idx, w in enumerate(ws):
            w.file = p_str
            w.file_index = file_idx
            w.index = len(out)
            out.append(w)
    return out


@dataclass
class Applied:
    """Every finding with the waiver that covers it (None = active), plus the waivers that cover nothing."""

    rows: list[tuple[Any, Waiver | None]]
    stale: list[Waiver]
    expired: list[Waiver]

    @property
    def active(self) -> list[Any]:
        return [f for f, w in self.rows if w is None]

    @property
    def waived(self) -> list[tuple[Any, Waiver]]:
        return [(f, w) for f, w in self.rows if w is not None]


def apply(findings: Iterable[Any], waivers: list[Waiver]) -> Applied:
    live = [w for w in waivers if not w.expired]
    used: set[int] = set()
    rows = []
    for f in findings:
        w = next((w for w in live if w.matches(f)), None)
        if w is not None:
            used.add(w.index)
        rows.append((f, w))
    return Applied(rows=rows, stale=[w for w in live if w.index not in used], expired=[w for w in waivers if w.expired])


def _format_entry(w: Waiver) -> str:
    block = yaml.safe_dump([w.as_dict()], sort_keys=False, allow_unicode=True, default_flow_style=False)
    return "\n".join("  " + ln if ln else ln for ln in block.rstrip("\n").split("\n")) + "\n"


def _write_waivers(path: Path, waivers: list[Waiver]) -> None:
    """Write ``waivers`` to ``path``, preserving any leading comment header above ``waivers:``, and re-validate."""
    p = Path(path)
    header: list[str] = []
    if p.is_file():
        for ln in p.read_text("utf-8").splitlines():
            stripped = ln.strip()
            if stripped.startswith("waivers:"):
                break
            if not stripped or stripped.startswith("#"):
                header.append(ln)
            else:
                break
    prefix = ("\n".join(header) + "\n") if header else (
        "# Reviewed findings (socbuilder check / GUI Problems). Format: see README 'Waivers'.\n")
    if not waivers:
        body = "waivers: []\n"
    else:
        body = "waivers:\n" + "".join(_format_entry(w) for w in waivers)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(prefix + body, encoding="utf-8")
    load(p)  # written file must still parse and validate cleanly


def add(path: Path, entry: dict[str, Any]) -> Waiver:
    """Append one waiver to ``path`` (created if missing) after validating it; existing entries and comments are kept."""
    w = _make(len(load(path)), {k: v for k, v in entry.items() if v not in (None, "")})
    block = _format_entry(w)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = p.read_text("utf-8") if p.is_file() else ""
    if not text.strip():
        text = "# Reviewed findings (socbuilder check / GUI Problems). Format: see README 'Waivers'.\nwaivers:\n"
    elif not any(ln.rstrip() == "waivers:" or ln.rstrip() == "waivers: []" for ln in text.splitlines()):
        raise WaiverError(f"{p}: no top-level 'waivers:' list to append to")
    if not text.endswith("\n"):
        text += "\n"
    if text.rstrip().endswith("waivers: []"):
        text = text.rstrip()[: -len(" []")] + "\n"
    p.write_text(text + block, encoding="utf-8")
    load(p)  # the result must still be a valid file
    w.file = str(p)
    w.file_index = w.index
    return w


def remove_waiver(path: Path, index: int) -> Waiver:
    """Remove the waiver at 0-based ``index`` from ``path`` and validate the resulting file."""
    p = Path(path)
    if not p.is_file():
        raise WaiverError(f"{p}: waivers file not found")
    ws = load(p)
    if index < 0 or index >= len(ws):
        raise WaiverError(f"{p}: waiver index {index} out of range (0..{len(ws) - 1})")
    removed = ws.pop(index)
    _write_waivers(p, ws)
    return removed


def update_waiver(path: Path, index: int, patch: dict[str, Any]) -> Waiver:
    """Update fields on the waiver at 0-based ``index`` in ``path`` (``None`` / ``""`` clears optional fields)."""
    p = Path(path)
    if not p.is_file():
        raise WaiverError(f"{p}: waivers file not found")
    ws = load(p)
    if index < 0 or index >= len(ws):
        raise WaiverError(f"{p}: waiver index {index} out of range (0..{len(ws) - 1})")
    unknown = set(patch) - {"check", "where", "fingerprint", "reason", "by", "until"}
    if unknown:
        raise WaiverError(f"unknown waiver field(s): {', '.join(sorted(unknown))}")
    merged = ws[index].as_dict()
    for k, v in patch.items():
        if v is None or (isinstance(v, str) and not v.strip()):
            if k in ("check", "reason"):
                merged[k] = ""  # let _make raise the standard required-field error
            else:
                merged.pop(k, None)
        else:
            merged[k] = v
    updated = _make(index, merged)
    updated.file = str(p)
    updated.file_index = index
    ws[index] = updated
    _write_waivers(p, ws)
    return updated


def prune_stale(path: Path, stale_indices: Iterable[int]) -> list[Waiver]:
    """Remove all waivers at the given 0-based ``stale_indices`` in ``path`` in one atomic write."""
    p = Path(path)
    if not p.is_file():
        raise WaiverError(f"{p}: waivers file not found")
    ws = load(p)
    drop = sorted(set(int(i) for i in stale_indices))
    bad = [i for i in drop if i < 0 or i >= len(ws)]
    if bad:
        raise WaiverError(f"{p}: waiver index(es) out of range: {bad}")
    if not drop:
        return []
    drop_set = set(drop)
    removed = [w for i, w in enumerate(ws) if i in drop_set]
    kept = [w for i, w in enumerate(ws) if i not in drop_set]
    _write_waivers(p, kept)
    return removed


def finding_row(f: Any, w: Waiver | None) -> dict[str, Any]:
    d = f.model_dump(mode="json")
    d["waived"] = w is not None
    if w is not None:
        d["waiver"] = w.as_dict()
    return d
