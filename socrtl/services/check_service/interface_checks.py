"""IF001..IF007: logical-interface compatibility checks (category ``interface``).

Derived from ``DesignModel.interface_groups`` and the endpoint graph via
``interface_service.find_links``. Each finding is anchored to the initiating (master) side and
carries the full compatibility row in its evidence.
"""

from __future__ import annotations

from socrtl.model.schema import CheckFinding, Severity
from socrtl.services.interface_service import ERROR, WARNING, find_links

from .base import CheckContext, DesignCheck, register


def _links(ctx: CheckContext):
    if not hasattr(ctx, "_if_links"):
        ctx._if_links = find_links(ctx.model)  # type: ignore[attr-defined]
    return ctx._if_links  # type: ignore[attr-defined]


class _LinkCheck(DesignCheck):
    category = "interface"
    rows: tuple[str, ...] = ()  # row names (or prefixes ending in '*') this check reports

    def _match(self, name: str) -> bool:
        return any(name == r or (r.endswith("*") and name.startswith(r[:-1])) for r in self.rows)

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for link in _links(ctx):
            for row in link.rows:
                if row.status not in (ERROR, WARNING) or not self._match(row.check):
                    continue
                a, b = link.a, link.b
                m0 = a.members[0] if a.members else None
                ep = ctx.ep_by_id.get(m0.endpoint_id) if m0 else None
                inst = ctx.inst_by_id[a.instance_id]
                sev = Severity.ERROR if row.status == ERROR else Severity.WARNING
                detail = f" ({row.detail})" if row.detail else ""
                out.append(ctx.finding(
                    self, sev, self.title,
                    f"{a.id.removeprefix('if:')} -> {b.id.removeprefix('if:')}: {row.check} "
                    f"{row.left} vs {row.right}{detail}",
                    instance=inst, endpoint=ep, region_id=ep.region_id if ep else None,
                    evidence={"source_interface": a.id, "target_interface": b.id,
                              "protocol": a.protocol, "check": row.check, "left": row.left,
                              "right": row.right, "status": row.status, "detail": row.detail,
                              "table": [[r.check, r.left, r.right, r.status] for r in link.rows]},
                    actions=("align the parameter on both sides", "insert an adapter/bridge"),
                    key=f"{b.id}:{row.check}"))
        return out


@register
class ProtocolMismatch(_LinkCheck):
    check_id, title, rows = "IF001", "Interface protocol mismatch", ("Protocol",)


@register
class RoleConflict(_LinkCheck):
    check_id, title, rows = "IF002", "Interface role conflict", ("Roles",)


@register
class BusWidthMismatch(_LinkCheck):
    check_id, title, rows = "IF003", "Interface address/data width mismatch", ("ADDR_WIDTH", "DATA_WIDTH")


@register
class IdWidthMismatch(_LinkCheck):
    check_id, title, rows = "IF004", "Interface ID width mismatch", ("ID_WIDTH",)


@register
class OptionalMismatch(_LinkCheck):
    check_id, title, rows = "IF005", "Interface optional member / USER width mismatch", (
        "USER_WIDTH", "Optional member *")


@register
class RequiredNotConnected(_LinkCheck):
    check_id, title, rows = "IF006", "Interface required members not connected", (
        "Required members connected",)


@register
class IncompleteInterface(DesignCheck):
    check_id, category, title = "IF007", "interface", "Incomplete interface"

    def run(self, ctx: CheckContext) -> list[CheckFinding]:
        out = []
        for g in ctx.model.interface_groups:
            if g.kind != "bus" or not g.missing_required:
                continue
            inst = ctx.inst_by_id[g.instance_id]
            m0 = g.members[0] if g.members else None
            ep = ctx.ep_by_id.get(m0.endpoint_id) if m0 else None
            out.append(ctx.finding(
                self, Severity.WARNING, self.title,
                f"{g.protocol} interface '{g.name}' of {inst.path} lacks required member(s): "
                f"{', '.join(g.missing_required)}.",
                instance=inst, endpoint=ep, region_id=ep.region_id if ep else None,
                evidence={"interface": g.id, "protocol": g.protocol, "source": g.source,
                          "missing": list(g.missing_required)},
                actions=("add the missing ports", "declare the interface explicitly if it is not "
                         f"a full {g.protocol} port"),
                key=f"{g.name}:{','.join(g.missing_required)}"))
        return out
