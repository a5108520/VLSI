"""Protocol knowledge for logical-interface grouping and compatibility checking.

Declarative tables only: member names, which are required, and which direction each member
flows (``m2s`` = from the initiating/master side, ``s2m`` = from the responding/slave side).
Nothing here touches the design; it is shared by naming inference, user declarations and the
compatibility analysis.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Member:
    name: str
    required: bool
    flow: str  # "m2s" | "s2m"


def _m(spec: str, flow: str, required: bool) -> list[Member]:
    return [Member(n, required, flow) for n in spec.split()]


@dataclass(frozen=True)
class Protocol:
    name: str
    members: tuple[Member, ...]
    initiator: tuple[str, ...]  # members whose direction at a port tells master from slave
    width_params: dict[str, tuple[str, ...]] = field(default_factory=dict)  # PARAM -> members (first present)
    min_required_fraction: float = 0.6
    check_links: bool = True

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(m.name for m in self.members if m.required)

    def member(self, name: str) -> Member | None:
        return next((m for m in self.members if m.name == name), None)


# ---- AXI4 / AXI4-Lite ------------------------------------------------------------------
_AXI = (
    _m("awaddr awvalid", "m2s", True) + _m("awready", "s2m", True)
    + _m("awid awlen awsize awburst awlock awcache awprot awqos awregion awuser", "m2s", False)
    + _m("wdata wvalid", "m2s", True) + _m("wready", "s2m", True)
    + _m("wstrb wlast wuser", "m2s", False)
    + _m("bresp bvalid", "s2m", True) + _m("bready", "m2s", True) + _m("bid buser", "s2m", False)
    + _m("araddr arvalid", "m2s", True) + _m("arready", "s2m", True)
    + _m("arid arlen arsize arburst arlock arcache arprot arqos arregion aruser", "m2s", False)
    + _m("rdata rresp rvalid", "s2m", True) + _m("rready", "m2s", True) + _m("rid rlast ruser", "s2m", False)
)
_AXI_PARAMS = {"ADDR_WIDTH": ("awaddr", "araddr"), "DATA_WIDTH": ("wdata", "rdata"),
               "ID_WIDTH": ("awid", "arid"), "USER_WIDTH": ("awuser", "aruser", "wuser")}
# presence of any of these means full AXI4 (otherwise AXI4-Lite)
AXI4_ONLY = frozenset("awid awlen awsize awburst awlock awcache awqos awregion arid arlen arsize "
                      "arburst arlock arcache arqos arregion wlast rlast bid rid".split())

PROTOCOLS: dict[str, Protocol] = {
    "AXI4": Protocol("AXI4", tuple(_AXI), ("awvalid", "arvalid"), _AXI_PARAMS),
    "AXI4-Lite": Protocol("AXI4-Lite", tuple(m for m in _AXI if m.name not in AXI4_ONLY),
                          ("awvalid", "arvalid"), _AXI_PARAMS),
    "APB": Protocol(
        "APB",
        tuple(_m("psel penable pwrite paddr pwdata", "m2s", True) + _m("prdata pready", "s2m", True)
              + _m("pprot pstrb", "m2s", False) + _m("pslverr", "s2m", False)),
        ("psel",), {"ADDR_WIDTH": ("paddr",), "DATA_WIDTH": ("pwdata", "prdata")}, 0.85),
    "AHB": Protocol(
        "AHB",
        tuple(_m("haddr htrans hwrite hwdata", "m2s", True) + _m("hrdata hresp", "s2m", True)
              + _m("hready hreadyout", "s2m", False)
              + _m("hsize hburst hprot hmastlock hsel", "m2s", False)),
        ("htrans",), {"ADDR_WIDTH": ("haddr",), "DATA_WIDTH": ("hwdata", "hrdata")}, 0.8),
    # CHI: detected from channel flit signals; link analysis is not performed (tx<->rx cross-naming).
    "CHI": Protocol(
        "CHI",
        tuple(Member(f"{d}{c}{s}", s in ("flitv", "flit", "lcrdv"), "m2s" if d == "tx" else "s2m")
              for d in ("tx", "rx") for c in ("req", "rsp", "dat", "snp")
              for s in ("flitpend", "flitv", "flit", "lcrdv")),
        ("txreqflitv",), {}, 0.5, check_links=False),
}

# bus protocols tried by naming inference, most specific first
INFERENCE_ORDER = ("AXI4", "AXI4-Lite", "AHB", "APB", "CHI")


def classify_axi(members_present: set[str]) -> str:
    return "AXI4" if members_present & AXI4_ONLY else "AXI4-Lite"


def role_for(protocol: Protocol, directions: dict[str, str]) -> str | None:
    """master/slave from the direction of the initiating signals at the port."""
    seen = {directions[m] for m in protocol.initiator if m in directions}
    if seen == {"output"}:
        return "master"
    if seen == {"input"}:
        return "slave"
    return None


def width_parameters(protocol: Protocol, widths: dict[str, int | None]) -> dict[str, int]:
    out: dict[str, int] = {}
    for param, members in protocol.width_params.items():
        for m in members:
            if widths.get(m):
                out[param] = int(widths[m])  # type: ignore[arg-type]
                break
        else:
            if param in ("ID_WIDTH", "USER_WIDTH"):
                out[param] = 0  # an absent optional signal is width 0
    return out
