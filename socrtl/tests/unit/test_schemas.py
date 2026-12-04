import json

from socrtl.model.schema.export_schema import design_model_json_schema, schema_path


def test_checked_in_design_model_schema_is_up_to_date():
    on_disk = json.loads(schema_path().read_text("utf-8"))
    assert on_disk == json.loads(json.dumps(design_model_json_schema(), sort_keys=True)), (
        "run: python -m socrtl.model.schema.export_schema")


def test_design_model_schema_covers_all_core_entities():
    defs = set(design_model_json_schema()["$defs"])
    assert {"Project", "Compilation", "SourceFile", "SourceRegion", "Definition", "Instance",
            "Port", "Parameter", "Signal", "Expression", "Process", "PortConnection",
            "ConnectivityEdge", "Diagnostic", "Endpoint", "DataType", "InstanceParameter",
            "EndpointConnectivitySummary", "CheckFinding"} <= defs


def test_enums_match_spec():
    from socrtl.model.schema import DefinitionKind, EdgeKind, SourceOrigin

    assert {k.value for k in DefinitionKind} == {
        "SV_MODULE", "SV_INTERFACE", "SV_PACKAGE", "VHDL_ENTITY", "VHDL_ARCHITECTURE", "BLACKBOX"}
    assert {k.value for k in EdgeKind} == {
        "PORT_BINDING", "CONTINUOUS_ASSIGNMENT", "PROCEDURAL_ASSIGNMENT", "ALIAS",
        "CONSTANT_DRIVE", "INTERFACE_BINDING", "MODPORT_BINDING", "BIDIRECTIONAL"}
    from socrtl.model.schema import EndpointKind, ExprKind, MappingKind

    assert {k.value for k in EndpointKind} == {
        "PORT", "NET", "VARIABLE", "INTERFACE_INSTANCE", "INTERFACE_MEMBER", "CONSTANT"}
    assert {k.value for k in MappingKind} == {
        "DIRECT", "REVERSED", "TRUNCATED", "ZERO_EXTENDED", "SIGN_EXTENDED", "REPLICATED",
        "CONCATENATED", "CAST", "UNKNOWN"}
    assert {k.value for k in ExprKind} == {
        "ENDPOINT_REFERENCE", "BIT_SELECT", "PART_SELECT", "INDEXED_PART_SELECT", "CONCATENATION",
        "REPLICATION", "UNARY_OPERATOR", "BINARY_OPERATOR", "TERNARY_OPERATOR", "CAST",
        "CONSTANT", "MEMBER_SELECT", "ARRAY_INDEX", "UNKNOWN"}
    assert {k.value for k in SourceOrigin} == {
        "DIRECT_SOURCE", "INCLUDED_SOURCE", "MACRO_EXPANSION", "GENERATED_SOURCE", "VENDOR_SOURCE"}


def test_real_snapshot_validates_against_checked_in_schema(compile_design):
    from jsonschema import Draft202012Validator

    _, out = compile_design("first_usecase")
    schema = json.loads(schema_path().read_text("utf-8"))
    Draft202012Validator(schema).validate(json.loads(out.model.model_dump_json()))


def test_transformation_schema_is_generated_and_in_sync():
    import json
    from pathlib import Path

    from jsonschema import Draft202012Validator

    from socrtl.services.transformation_service.schema_export import transformation_schema

    path = Path(__file__).parents[2] / "schemas" / "transformation.schema.json"
    committed = json.loads(path.read_text(encoding="utf-8"))
    assert committed == transformation_schema(), (
        "regenerate: python -m socrtl.services.transformation_service.schema_export > socrtl/schemas/transformation.schema.json")
    assert "NOT IMPLEMENTED" not in json.dumps(committed)
    ops = committed["properties"]["operations"]
    Draft202012Validator.check_schema(committed)
    v = Draft202012Validator({"$schema": committed["$schema"], "$defs": committed["$defs"], **ops})
    ok = [{"operation": "connect", "source": "a", "destination": "t.u.p", "strategy": "PROMOTE_THROUGH_PORTS"},
          {"operation": "add_ip", "ip": "uart", "parent": "t", "instance_name": "u"},
          {"operation": "remove_ip", "instance": "t.u"},
          {"operation": "change_ip_version", "instance": "t.u", "version": "2.0.0"},
          {"operation": "set_parameter", "instance": "t.u", "name": "W", "value": 4}]
    assert not list(v.iter_errors(ok))
    assert list(v.iter_errors([{"operation": "drop_everything"}]))
    assert list(v.iter_errors([{"operation": "add_port", "module": "m", "name": "1bad", "direction": "input"}]))
    assert list(v.iter_errors([{"operation": "remove_ip", "instance": "t.u", "surprise": 1}]))
