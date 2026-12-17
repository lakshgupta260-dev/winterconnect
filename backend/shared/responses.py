"""Standard API Gateway proxy JSON response builders."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from shared.config import settings
from shared.errors import AppError


class _WinterConnectEncoder(json.JSONEncoder):
    """Serializes DynamoDB Decimals and datetimes cleanly."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)


def _cors_headers() -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "Access-Control-Allow-Origin": settings.cors_allowed_origin,
        "Access-Control-Allow-Headers": "Content-Type,Authorization,Idempotency-Key,X-Vapi-Secret",
        "Access-Control-Allow-Methods": "GET,POST,PATCH,PUT,DELETE,OPTIONS",
    }


def json_response(status_code: int, body: Any) -> dict[str, Any]:
    """Return a formatted API Gateway Lambda proxy response."""
    return {
        "statusCode": status_code,
        "headers": _cors_headers(),
        "body": json.dumps(body, cls=_WinterConnectEncoder),
    }


def ok(body: Any) -> dict[str, Any]:
    return json_response(200, body)


def created(body: Any) -> dict[str, Any]:
    return json_response(201, body)


def error_response(exc: Exception, *, request_id: str | None = None) -> dict[str, Any]:
    """Convert an AppError or unexpected exception into the standard error envelope."""
    if isinstance(exc, AppError):
        payload: dict[str, Any] = {
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        }
        if request_id:
            payload["error"]["request_id"] = request_id
        return json_response(exc.status_code, payload)

    payload = {
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred.",
            "details": {},
        }
    }
    if request_id:
        payload["error"]["request_id"] = request_id
    return json_response(500, payload)
