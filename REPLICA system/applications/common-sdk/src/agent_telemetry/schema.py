"""JSON schema and validation for the public REPLICA event representation."""

import json
from pathlib import Path
from typing import Any

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["layer", "at"],
    "properties": {
        "layer": {"enum": ["metadata", "input", "action"]},
        "at": {"type": "number", "minimum": 0},
        "kind": {"type": "string"},
        "name": {"type": "string"},
        "detail": {"type": "object"},
    },
    "allOf": [
        {"if": {"properties": {"layer": {"const": "input"}}},
         "then": {"required": ["kind"]}},
        {"if": {"properties": {"layer": {"const": "action"}}},
         "then": {"required": ["name", "detail"],
                  "properties": {"detail": {"required": ["actionId", "category", "actionSource"]}}}},
    ],
    "additionalProperties": True,
}


def validate_record(record: dict[str, Any]) -> None:
    layer = record.get("layer")
    if layer not in {"metadata", "input", "action"}:
        raise ValueError(f"unsupported event layer: {layer}")
    if not isinstance(record.get("at"), (int, float)) or record["at"] < 0:
        raise ValueError("event at must be a non-negative number")
    if layer == "input" and not isinstance(record.get("kind"), str):
        raise ValueError("Input event requires kind")
    if layer == "action":
        if record.get("name") != "invoked":
            raise ValueError("Action event name must be invoked")
        detail = record.get("detail")
        if not isinstance(detail, dict):
            raise ValueError("Action event requires detail")
        for field in ("actionId", "category", "actionSource"):
            if not isinstance(detail.get(field), str) or not detail[field]:
                raise ValueError(f"Action detail requires {field}")


def validate_jsonl(path: str | Path) -> int:
    count = 0
    with Path(path).open() as handle:
        for line in handle:
            if line.strip():
                validate_record(json.loads(line))
                count += 1
    return count
