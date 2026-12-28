"""Scoped validation: the guard that compares stub port shapes with the full design."""

from __future__ import annotations

from socrtl.model.schema import EndpointKind
from socrtl.services.validation_service.scoped import _stub_mismatch


def test_stub_shapes_must_exist_in_the_full_design(compile_design):
    _root, out = compile_design("showcase_soc")
    m = out.model
    port = next(e for e in m.endpoints if e.kind == EndpointKind.PORT and e.width)
    inst = next(i for i in m.instances if i.id == port.instance_id)
    name = next(d.name for d in m.definitions if d.id == inst.definition_id)
    stubs = frozenset({name})
    assert _stub_mismatch(m, m, stubs) is None
    wrong = port.model_copy(update={"width": port.width + 1, "msb": port.width, "lsb": 0})
    bad = m.model_copy(update={"endpoints": [wrong if e.id == port.id else e for e in m.endpoints]})
    assert port.name in _stub_mismatch(bad, m, stubs)