"""Frontend registry. Imports are lazy so that a process which only talks to the
isolated worker never imports a compiler binding."""

from __future__ import annotations

from socrtl.frontends.base import HdlFrontend
from socrtl.model.schema.enums import Language

_LANGUAGE_TO_FRONTEND = {
    Language.SYSTEMVERILOG: "slang",
    Language.VERILOG: "slang",
    Language.VHDL: "ghdl",
}


def frontend_name_for(language: Language) -> str:
    return _LANGUAGE_TO_FRONTEND[language]


def create_frontend(name: str) -> HdlFrontend:
    if name == "slang":
        from socrtl.frontends.slang import SlangFrontend

        return SlangFrontend()
    if name == "ghdl":
        from socrtl.frontends.ghdl import GhdlFrontend

        return GhdlFrontend()
    raise KeyError(f"unknown frontend: {name}")
