"""Plain-language help for every check: what it detects (the check's own docstring), why it matters, how to verify / fix.

Shown by ``socbuilder check --explain``, ``GET /api/checks``, the GUI finding details and the HTML report.
"""

from __future__ import annotations

import inspect

from .base import registered_checks

WHY_FIX: dict[str, tuple[str, str]] = {
    "CONN001": ("A floating input simulates as X and is undefined in silicon (synthesis may tie it to anything).",
                "Connect it to a driver (Connect / Bulk connect), tie it to a constant if that is the intent, or waive it "
                "with the reason when the input is unused by design."),
    "CONN002": ("Logic driving nothing is usually a forgotten connection; synthesis removes it silently.",
                "Connect the output to its consumer, or leave it open on purpose and waive the finding."),
    "CONN003": ("A read net with no driver is X in simulation and floating in silicon.",
                "Trace the net's loads (Trace > loads) and connect a driver, or remove the net if it is not needed."),
    "CONN004": ("Two drivers on the same bits is a short circuit / contention; the value is unknown.",
                "Look at the drivers listed in the evidence and keep one (disconnect the other or split the bits)."),
    "CONN005": ("Bits are silently dropped or zero-filled at the port: classic integration bug.",
                "Compare the port width with the connected expression (evidence), then fix the slice / net width or "
                "the parameter of the instance."),
    "CONN006": ("Some bits of the bus are read but never driven: those bits are X.",
                "Drive the missing bit range shown in the evidence, or narrow the net."),
    "CONN007": ("Tie-offs are normal but they disable functionality; integration check-lists review them.",
                "Confirm the constant is intended; waive the finding (or the whole check for a scope) with the reason."),
    "CONN008": ("Driving an input from inside, or a child output into the parent's input, means two drivers fight.",
                "Fix the direction of the port or the binding shown in the RTL location."),
    "CONN009": ("Two outputs on the same bits is contention.", "Give each output its own net / bit range."),
    "CONN010": ("Its insides are not checked: only its ports are known. Mixed SystemVerilog / VHDL designs are elaborated "
                "across the language boundary (GHDL elaborates a VHDL entity under the SV instance that uses it, Slang an SV "
                "module under a VHDL instance), so this remains only when the other compiler could not elaborate it (the "
                "build warning 'mixed-vhdl-not-elaborated' / 'mixed-sv-not-elaborated' gives the reason, e.g. an entity "
                "without architecture or a generic that is not an integer) or the definition has no source at all.",
                "Mixed language: fix what the build warning names, then Build & Check. No source at all: add the RTL to "
                "the project (Explorer -> Add to project). Intentional black box (a hard macro): waive it with the reason."),
    "CONN011": ("The binding names a port the black box does not declare: a typo or a stale component.",
                "Fix the port name, or update the component / definition."),
    "CONN012": ("An assignment silently truncates or extends: upper bits lost or zero/sign filled.",
                "Make the widths equal or write the slice / extension explicitly."),
    "COMB001": ("A combinational feedback loop oscillates or hangs simulation and fails static timing analysis.",
                "Break the loop with a flip-flop (always_ff) or fix the unintended feedback assignment."),
    "IF001": ("The two sides speak different protocols: the link cannot work as-is.",
              "Connect matching interfaces or insert a bridge."),
    "IF002": ("Both sides are managers (or both subordinates): nobody answers.", "Swap one side or connect a matching role."),
    "IF003": ("Address / data widths differ: addresses or data are truncated.", "Align the parameters or add a width adapter."),
    "IF004": ("ID widths differ: transactions can be routed back to the wrong requester.",
              "Align ID_WIDTH (or widen at the interconnect)."),
    "IF005": ("An optional member / USER width differs: side-band information is lost.",
              "Align the optional members, or waive if the side-band is not used."),
    "IF006": ("A required member is left unconnected on the link: the protocol cannot complete.",
              "Connect the members listed in the evidence."),
    "IF007": ("The interface lacks required members: it may not be the protocol it looks like.",
              "Add the missing ports, or declare the interface explicitly if it is intentionally partial."),
}


def about(check_id: str) -> dict[str, str]:
    """``{check, title, category, what, why, fix}``; ``what`` comes from the check's documentation."""
    c = registered_checks().get(check_id)
    why, fix = WHY_FIX.get(check_id, ("", ""))
    what = " ".join((inspect.getdoc(type(c)) or "").split()) if c is not None else ""
    if c is not None and what == " ".join((inspect.getdoc(type(c).__mro__[1]) or "").split()):
        what = ""  # inherited docstring of the base class: says nothing about this check
    return {"check": check_id, "title": getattr(c, "title", ""), "category": getattr(c, "category", ""),
            "what": what or getattr(c, "title", ""), "why": why, "fix": fix}


def all_checks() -> list[dict[str, str]]:
    return [about(cid) for cid in registered_checks()]
