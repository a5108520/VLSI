"""Static enforcement of the hard component boundaries (imports only; no execution)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2]  # .../socrtl
SRC = [p for p in PKG.rglob("*.py") if "tests" not in p.relative_to(PKG).parts]


def imports(path: Path) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.add(node.module)
    return out


def under(*parts: str):
    d = PKG.joinpath(*parts)
    return [p for p in SRC if d in p.parents or p == d]


def test_only_the_slang_adapter_imports_pyslang():
    offenders = [str(p.relative_to(PKG)) for p in SRC
                 if any(m == "pyslang" or m.startswith("pyslang.") for m in imports(p))
                 and PKG / "frontends" / "slang" not in p.parents]
    assert offenders == []


@pytest.mark.parametrize("forbidden", ["socrtl.model", "socrtl.services", "socrtl.frontends",
                                       "socrtl.apps", "socrtl.workers", "socrtl.source.source_map"])
def test_patch_engine_has_zero_hdl_knowledge(forbidden):
    bad = [(p.name, m) for p in under("source", "patch_engine") for m in imports(p)
           if m == forbidden or m.startswith(forbidden + ".")]
    assert bad == []


def test_frontends_know_nothing_of_services_apps_persistence_or_normalizer():
    banned = ("socrtl.services", "socrtl.apps", "socrtl.model.persistence",
              "socrtl.model.normalizer", "socrtl.source", "socrtl.workers", "fastapi", "typer")
    bad = [(p.name, m) for p in under("frontends") for m in imports(p)
           if m.startswith(banned)]
    assert bad == []


def test_frontends_depend_on_the_model_only_for_enums():
    allowed = ("socrtl.model.schema.enums",)
    bad = [(p.name, m) for p in under("frontends") for m in imports(p)
           if m.startswith("socrtl.model") and not m.startswith(allowed)]
    assert bad == []


def test_model_layer_does_not_import_compilers_or_services():
    banned = ("pyslang", "socrtl.services", "socrtl.apps", "socrtl.workers")
    bad = [(p.name, m) for p in under("model") for m in imports(p) if m.startswith(banned)]
    assert bad == []
    # the normalizer may use the frontend *DTOs*, never an adapter
    adapter_use = [(p.name, m) for p in under("model") for m in imports(p)
                   if m.startswith(("socrtl.frontends.slang", "socrtl.frontends.ghdl",
                                    "socrtl.frontends.registry"))]
    assert adapter_use == []


def test_query_services_never_reach_a_compiler():
    bad = [(p.name, m) for p in under("services", "query_service") for m in imports(p)
           if m.startswith(("pyslang", "socrtl.frontends"))]
    assert bad == []


def test_cli_and_api_do_not_touch_compilers_directly():
    bad = [(p.name, m) for p in under("apps") for m in imports(p)
           if m.startswith(("pyslang", "socrtl.frontends.slang", "socrtl.frontends.ghdl"))]
    assert bad == []


def test_core_process_never_imports_pyslang_when_using_the_worker():
    """The compile manager may only reach pyslang lazily (via the registry)."""
    for p in under("services", "compilation_service"):
        assert not any(m.startswith("pyslang") or m.startswith("socrtl.frontends.slang")
                       for m in imports(p))
