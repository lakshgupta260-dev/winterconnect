"""Pure-Python input parsing and validation helpers for Lambda handlers."""

from __future__ import annotations

import json
import re
from typing import Any

from shared.errors import ValidationError

_E164_REGEX = re.compile(r"^\+[1-9]\d{7,14}$")


def parse_json_body(event: dict[str, Any]) -> dict[str, Any]:
    """Parse API Gateway JSON body into a dict, raising ValidationError on malformed JSON."""
    raw = event.get("body")
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValidationError("Request body must be valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ValidationError("Request body must be a JSON object.")
    return parsed


def require_str(data: dict[str, Any], field: str, *, max_len: int = 1000) -> str:
    val = data.get(field)
    if not isinstance(val, str) or not val.strip():
        raise ValidationError(f"Field '{field}' is required and must be a non-empty string.")
    cleaned = val.strip()
    if len(cleaned) > max_len:
        raise ValidationError(f"Field '{field}' exceeds max length of {max_len}.")
    return cleaned


def optional_str(data: dict[str, Any], field: str, *, max_len: int = 1000) -> str | None:
    val = data.get(field)
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValidationError(f"Field '{field}' must be a string.")
    cleaned = val.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise ValidationError(f"Field '{field}' exceeds max length of {max_len}.")
    return cleaned


def require_positive_int(data: dict[str, Any], field: str, *, max_val: int = 100_000) -> int:
    val = data.get(field)
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        raise ValidationError(f"Field '{field}' must be a positive integer.")
    if val > max_val:
        raise ValidationError(f"Field '{field}' exceeds max value {max_val}.")
    return val


def require_non_negative_int(data: dict[str, Any], field: str, *, max_val: int = 1_000_000) -> int:
    val = data.get(field)
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValidationError(f"Field '{field}' must be a non-negative integer.")
    if val > max_val:
        raise ValidationError(f"Field '{field}' exceeds max value {max_val}.")
    return val


def require_enum(data: dict[str, Any], field: str, allowed: set[str], *, uppercase: bool = True) -> str:
    raw = require_str(data, field, max_len=100)
    normalized = raw.upper() if uppercase else raw.lower()
    if normalized not in allowed:
        raise ValidationError(
            f"Field '{field}' must be one of: {', '.join(sorted(allowed))}.",
            details={"field": field, "allowed": sorted(allowed)},
        )
    return normalized


def optional_float_range(
    data: dict[str, Any], field: str, *, min_val: float, max_val: float
) -> float | None:
    val = data.get(field)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValidationError(f"Field '{field}' must be a number.")
    fval = float(val)
    if fval < min_val or fval > max_val:
        raise ValidationError(f"Field '{field}' must be between {min_val} and {max_val}.")
    return fval


def validate_e164_phone(phone: str, field: str = "phone_number") -> str:
    cleaned = phone.strip()
    if not _E164_REGEX.match(cleaned):
        raise ValidationError(f"Field '{field}' must be a valid E.164 phone number (e.g. +919876543210).")
    return cleaned
