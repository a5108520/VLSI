"""Regenerate schemas/design-model.schema.json from the Pydantic model.

    python -m socrtl.model.schema.export_schema
"""

from __future__ import annotations

import json
from pathlib import Path

from .design_model import DesignModel


def design_model_json_schema() -> dict:
    schema = DesignModel.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://socrtl.dev/schemas/design-model.schema.json"
    schema["title"] = "socrtl design model (one immutable snapshot)"
    return schema


def schema_path() -> Path:
    return Path(__file__).resolve().parents[2] / "schemas" / "design-model.schema.json"


def main() -> None:
    schema_path().write_text(json.dumps(design_model_json_schema(), indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    print(f"wrote {schema_path()}")


if __name__ == "__main__":
    main()
