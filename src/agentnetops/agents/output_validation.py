"""Bounded structural checks for model outputs; never interprets or executes content."""

from __future__ import annotations

import math

from ..netops.changes import PROPOSAL_SCHEMA
from .prompts import DIAGNOSIS_SCHEMA


def _matches(value: object, schema: dict) -> bool:
    """Check the JSON Schema subset used by the diagnosis and proposal prompts."""
    expected = schema.get("type")
    if isinstance(expected, list):
        if not any(_has_type(value, kind) for kind in expected):
            return False
    elif expected is not None and not _has_type(value, expected):
        return False

    if "enum" in schema and not any(value == item for item in schema["enum"]):
        return False
    if expected == "object" or (isinstance(expected, list) and "object" in expected):
        if not all(isinstance(key, str) for key in value):
            return False
        if any(key not in value for key in schema.get("required", ())):
            return False
        properties = schema.get("properties", {})
        for key, child in properties.items():
            if key in value and not _matches(value[key], child):
                return False
    elif expected == "array" or (isinstance(expected, list) and "array" in expected):
        item_schema = schema.get("items")
        if item_schema is not None and any(not _matches(item, item_schema) for item in value):
            return False
    elif expected == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            return False
        if "minimum" in schema and value < schema["minimum"]:
            return False
        if "maximum" in schema and value > schema["maximum"]:
            return False
    return True


def _has_type(value: object, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, float) and math.isfinite(value) and value.is_integer()
        )
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    return False


def validate_output(role: str, output: object) -> bool:
    """Return whether output matches the schema for diagnosis, remediation, or single."""
    if role == "diagnosis":
        return _matches(output, DIAGNOSIS_SCHEMA)
    if role == "remediation":
        return _matches(output, PROPOSAL_SCHEMA)
    if role == "single":
        return _matches(output, {
            "type": "object",
            "required": ["diagnosis", "proposal"],
            "properties": {
                "diagnosis": DIAGNOSIS_SCHEMA,
                "proposal": PROPOSAL_SCHEMA,
            },
        })
    return False
