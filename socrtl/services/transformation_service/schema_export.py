"""JSON Schema of the transformation request (the semantic operations) and of change-plan.json.

    python -m socrtl.services.transformation_service.schema_export > socrtl/schemas/transformation.schema.json

A test keeps the committed file in sync with the models.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import TypeAdapter

from .models import Operation, TransformationPlan


def transformation_schema() -> dict[str, Any]:
    ops = TypeAdapter(list[Operation]).json_schema(ref_template="#/$defs/{model}")
    plan = TransformationPlan.model_json_schema(ref_template="#/$defs/{model}")
    defs = {**ops.pop("$defs", {}), **plan.pop("$defs", {})}
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://socrtl.dev/schemas/transformation.schema.json",
        "title": "socrtl transformation request / change plan",
        "description": "`operations` is what a client sends (semantic operations, never raw RTL); `plan` is the "
                       "change-plan.json the engine produces from it.",
        "type": "object",
        "properties": {"operations": ops, "plan": plan},
        "$defs": defs,
    }
    return json.loads(json.dumps(schema, sort_keys=True))


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(transformation_schema(), indent=2, sort_keys=True))
