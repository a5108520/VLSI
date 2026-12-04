"""Abstract frontend interface.

    compile(request)    -> CompileResult      parse + build the compilation
    elaborate(compiled) -> ElaborateResult    resolve hierarchy / semantic checks
    export_model(res)   -> FrontendExport     plain-data raw model

Design decision: ``elaborate`` takes the ``CompileResult`` (which carries the
request and an opaque compiler handle) rather than the bare request, so a
frontend never has to re-parse. The handle is opaque to every caller; it is
typed ``object`` so nothing outside the adapter can meaningfully use it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from socrtl.model.schema.enums import Language

from .errors import FrontendUnavailableError  # noqa: F401  (re-export convenience)
from .errors import FrontendNotImplementedError
from .export import FileFacts, FrontendExport, RawDiagnostic
from .requests import CompileRequest


@dataclass
class CompileResult:
    request: CompileRequest
    diagnostics: list[RawDiagnostic] = field(default_factory=list)
    handle: object = field(default=None, repr=False)  # adapter-private

    @property
    def has_errors(self) -> bool:
        return any(d.severity in ("error", "fatal") for d in self.diagnostics)


@dataclass
class ElaborateResult(CompileResult):
    elaborated: bool = False


class HdlFrontend(ABC):
    name: str
    languages: frozenset[Language]

    @abstractmethod
    def version(self) -> str: ...

    @abstractmethod
    def compile(self, request: CompileRequest) -> CompileResult: ...

    @abstractmethod
    def elaborate(self, compiled: CompileResult) -> ElaborateResult: ...

    @abstractmethod
    def export_model(self, result: ElaborateResult) -> FrontendExport: ...

    def file_facts(self, request: CompileRequest) -> list[FileFacts]:
        """Per source file: includes, package references, defined modules (parse only, no elaboration)."""
        raise FrontendNotImplementedError(f"the {self.name} frontend does not provide file dependency facts")
