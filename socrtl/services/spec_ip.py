"""Draft blocks taken from the IP catalog, with the IP's own spec when one is kept beside its ip.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from socrtl.services import spec_interfaces


def ip_spec_folder(root: Path) -> Path | None:
    """``<ip>/spec/`` (spec.yaml + sections/) or ``<ip>/spec/<name>/`` of the IP at ``root``."""
    base = root / "spec"
    if (base / "spec.yaml").is_file():
        return base
    found = sorted(p.parent for p in base.glob("*/spec.yaml")) if base.is_dir() else []
    return found[0] if found else None


def _buses(manifest: Any) -> list[dict[str, Any]]:
    ports = {p.name: p for p in manifest.ports}
    out = []
    for i in manifest.interfaces:
        if i.protocol not in spec_interfaces.PROTOCOLS or i.role not in spec_interfaces.ROLES:
            continue
        standard = [n for n, _w, _f in spec_interfaces.PROTOCOLS[i.protocol]]
        pairs = dict(i.ports or {}) or {n: f"{i.prefix or ''}{n}" for n in standard}
        members = {m.lower(): [pin, ports[pin].width if isinstance(ports[pin].width, int) else 1]
                   for m, pin in pairs.items() if pin in ports}
        row: dict[str, Any] = {"name": i.name, "protocol": i.protocol, "role": i.role, "members": members}
        for key, member in (("addr", "paddr"), ("addr", "awaddr"), ("addr", "haddr"), ("data", "pwdata"),
                            ("data", "wdata"), ("data", "hwdata"), ("id", "awid")):
            if member in members:
                row[key] = members[member][1]
        if members:
            out.append(row)
    return out


def ip_block(loaded: Any) -> dict[str, Any]:
    """One manifest as a block: the same shape as a block taken from RTL."""
    m = loaded.manifest
    spec = ip_spec_folder(Path(loaded.root))
    out = {"name": f"u_{m.ip.name}", "module": m.module, "copies": 1, "state": "real", "review": "ok", "source": "rtl",
           "ip": f"{m.ip.name}@{m.ip.version}", "description": m.ip.description,
           "pins": [{"name": p.name, "direction": p.direction, "width": str(p.width)} for p in m.ports],
           "bus": _buses(m),
           "params": [{"name": p.name, "type": str(getattr(p, "type", "") or ""), "value": str("" if p.default is None else p.default)}
                      for p in m.parameters]}
    if spec is not None:
        out["ip_spec"] = spec.as_posix()
    return out


def ip_spec_notes(block: dict[str, Any]) -> str:
    """The written sections of the IP's own spec, one level down, for the block's part of the design description."""
    folder = Path(str(block.get("ip_spec") or ""))
    if not block.get("ip_spec") or not (folder / "sections").is_dir():
        return ""
    out = []
    for path in sorted((folder / "sections").glob("*.md")):
        lines = [x for x in path.read_text(encoding="utf-8-sig").splitlines() if not x.startswith("<!--")]
        body = [x for x in lines if x.strip() and not x.startswith("#") and x.strip() != "TODO" and not x.startswith("|")]
        if not body:   # nothing written in it
            continue
        title = next((x[2:] for x in lines if x.startswith("# ")), path.stem)
        rest = "\n".join(("#" + x if x.startswith("##") else x) for x in lines if not x.startswith("# "))
        out.append(f"### {title}\n\n{rest.strip()}\n")
    return "\n".join(out)