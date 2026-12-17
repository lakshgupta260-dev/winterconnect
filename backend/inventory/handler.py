"""AWS Lambda handlers for Inventory management and Movement Ledger."""

from __future__ import annotations

import uuid
from typing import Any

from inventory.ledger import list_inventory_movements
from inventory.service import adjust_inventory, create_inventory, list_inventory
from shared.auth import require_actor
from shared.errors import ValidationError
from shared.idempotency import extract_idempotency_key
from shared.logging_utils import log_event
from shared.responses import created, error_response, ok
from shared.validation import parse_json_body


def _gw_req_id(event: dict[str, Any]) -> str | None:
    return (event.get("requestContext") or {}).get("requestId")


def list_inventory_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        qs = event.get("queryStringParameters") or {}
        return ok(list_inventory(actor=actor, category=qs.get("category"), ngo_id=qs.get("ngo_id")))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_inventory_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def create_inventory_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        body = parse_json_body(event)
        return created(create_inventory(body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "create_inventory_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def adjust_inventory_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        path_params = event.get("pathParameters") or {}
        inventory_id = path_params.get("id")
        if not inventory_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"ADJ-{uuid.uuid4().hex[:12]}"
        return ok(adjust_inventory(inventory_id, body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "adjust_inventory_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_movements_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        path_params = event.get("pathParameters") or {}
        inventory_id = path_params.get("id")
        if not inventory_id:
            raise ValidationError("Path parameter 'id' is required.")
        qs = event.get("queryStringParameters") or {}
        limit = int(qs.get("limit", 50)) if str(qs.get("limit", "")).isdigit() else 50
        return ok(list_inventory_movements(inventory_id, actor=actor, limit=limit))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_movements_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
