"""Port grouping for display: never show hundreds of individual ports.

Groups: Clock/Reset, Interfaces, Interrupts, DFT, Other. Classification is *advisory,
for display only* (name heuristics + SV interface ports); it never affects connectivity,
checks or edits. Logical-interface grouping proper (protocol, role, members) is built on
the endpoint graph in Phase F and takes precedence where available.
"""

from __future__ import annotations

import re

GROUPS = ("Clock/Reset", "Interfaces", "Interrupts", "DFT", "Other")

_CLK = re.compile(r"(^|_)(clk|clock|pclk|aclk|hclk)(_|$|\d)", re.I)
_RST = re.compile(r"(^|_)(rst|reset|presetn|aresetn|hresetn)(_|$|n$|\d)", re.I)
_IRQ = re.compile(r"(^|_)(irq|intr|interrupt|int)(_|$|\d)", re.I)
_DFT = re.compile(r"(^|_)(scan|dft|test_mode|testmode|jtag|tck|tms|tdi|tdo|trst|bist|mbist)(_|$|\d)", re.I)
# AXI/AHB/APB-style channel prefixes: aw*, w*, b*, ar*, r*, haddr..., paddr...
_BUS = re.compile(r"(^|_)(aw|ar|w|r|b)(addr|valid|ready|data|strb|last|id|len|size|burst|prot|"
                  r"cache|lock|qos|user|resp)(_|$|\d)|(^|_)(h|p)(addr|wdata|rdata|write|sel|enable|"
                  r"ready|resp|trans|size|burst|prot)(_|$|\d)", re.I)


def port_group(name: str, direction: str) -> str:
    if direction == "interface":
        return "Interfaces"
    if _DFT.search(name):
        return "DFT"
    if _CLK.search(name) or _RST.search(name):
        return "Clock/Reset"
    if _IRQ.search(name):
        return "Interrupts"
    if _BUS.search(name):
        return "Interfaces"
    return "Other"
