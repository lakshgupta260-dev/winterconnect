"""AWS Lambda handlers for Allocation recommendations and atomic reservations."""

from __future__ import annotations

import uuid
from typing import Any

from allocation.engine import recommend_allocations
from allocation.service import list_allocations, reserve_allocation
from shared.auth import require_actor
from shared.errors import ValidationError
from shared.idempotency import extract_idempotency_key
from shared.logging_utils import log_event
from shared.responses import created, error_response, ok
from shared.validation import parse_json_body, require_str


def _gw_req_id(event: dict[str, Any]) -> str | None:
    return (event.get("requestContext") or {}).get("requestId")


def recommend_allocation_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        body = parse_json_body(event)
        request_id = require_str(body, "request_id", max_len=32)
        return ok(recommend_allocations(request_id, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "recommend_allocation_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def create_allocation_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"ALLOC-{uuid.uuid4().hex[:12]}"
        return created(reserve_allocation(body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "create_allocation_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_allocations_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        qs = event.get("queryStringParameters") or {}
        return ok(
            list_allocations(
                actor=actor,
                request_id=qs.get("request_id"),
                status=qs.get("status"),
            )
        )
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_allocations_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
