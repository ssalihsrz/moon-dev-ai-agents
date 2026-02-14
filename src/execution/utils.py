"""Helpers for broker adapters."""

from __future__ import annotations

import json
from typing import Any


def as_float(value: Any, default: float = 0.0) -> float:
    """Best-effort conversion to float."""
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def deep_get(payload: Any, path: tuple[str, ...], default: Any = None) -> Any:
    """Safely read a nested dict path."""
    cursor = payload
    for key in path:
        if not isinstance(cursor, dict) or key not in cursor:
            return default
        cursor = cursor[key]
    return cursor


def maybe_to_dict(value: Any) -> dict[str, Any]:
    """Convert SDK objects to a dict where possible."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if hasattr(value, "to_dict"):
        converted = value.to_dict()
        if isinstance(converted, dict):
            return converted
    if hasattr(value, "dict"):
        converted = value.dict()
        if isinstance(converted, dict):
            return converted
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return {"value": str(value)}


def load_json_env(raw: str | None) -> dict[str, Any]:
    """Parse JSON env content and return an object."""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("JSON value must be an object")
    return parsed

