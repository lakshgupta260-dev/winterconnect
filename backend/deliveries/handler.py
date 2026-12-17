"""AWS Lambda handlers for Deliveries, Recipient Confirmation, Demand Changes, Returns & Transfers."""

from __future__ import annotations

import uuid
from typing import Any

from deliveries.demand_changes import (
    approve_demand_change,
    handle_return,
    list_demand_changes,
    report_demand_change,
    transfer_delivery,
)
from deliveries.service import (
    assign_volunteer,
    confirm_recipient_receipt,
    create_delivery_proof_url,
    get_delivery_detail,
    list_my_deliveries,
    list_ngo_deliveries,
    list_ngo_volunteers,
    transition_delivery_status,
)
from shared.auth import require_actor, resolve_optional_actor
from shared.errors import ValidationError
from shared.idempotency import extract_idempotency_key
from shared.logging_utils import log_event
from shared.responses import created, error_response, ok
from shared.validation import parse_json_body


def _gw_req_id(event: dict[str, Any]) -> str | None:
    return (event.get("requestContext") or {}).get("requestId")


def assign_volunteer_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"ASSIGN-{uuid.uuid4().hex[:12]}"
        return created(assign_volunteer(body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "assign_volunteer_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_my_deliveries_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer"})
        qs = event.get("queryStringParameters") or {}
        return ok(list_my_deliveries(actor=actor, status=qs.get("status")))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_my_deliveries_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def get_delivery_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer", "coordinator", "admin"})
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        return ok(get_delivery_detail(delivery_id, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "get_delivery_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def proof_url_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer", "coordinator", "admin"})
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        return ok(create_delivery_proof_url(delivery_id, body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "proof_url_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def transition_delivery_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer", "coordinator", "admin"})
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"TRANS-{uuid.uuid4().hex[:12]}"
        return ok(transition_delivery_status(delivery_id, body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "transition_delivery_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def confirm_receipt_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = resolve_optional_actor(event)
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"CONF-{uuid.uuid4().hex[:12]}"
        return ok(confirm_recipient_receipt(delivery_id, body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "confirm_receipt_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def report_demand_change_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer", "coordinator", "admin"})
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        return created(report_demand_change(delivery_id, body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "report_demand_change_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def approve_demand_change_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        dc_id = (event.get("pathParameters") or {}).get("id")
        if not dc_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"DCAPP-{uuid.uuid4().hex[:12]}"
        return ok(approve_demand_change(dc_id, body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "approve_demand_change_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def return_delivery_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer", "coordinator", "admin"})
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"RET-{uuid.uuid4().hex[:12]}"
        return ok(handle_return(delivery_id, body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "return_delivery_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def transfer_delivery_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        delivery_id = (event.get("pathParameters") or {}).get("id")
        if not delivery_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False) or f"XFER-{uuid.uuid4().hex[:12]}"
        return ok(transfer_delivery(delivery_id, body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "transfer_delivery_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_ngo_deliveries_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        qs = event.get("queryStringParameters") or {}
        return ok(list_ngo_deliveries(actor=actor, status=qs.get("status"), ngo_id=qs.get("ngo_id")))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_ngo_deliveries_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_ngo_volunteers_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        qs = event.get("queryStringParameters") or {}
        return ok(list_ngo_volunteers(actor=actor, ngo_id=qs.get("ngo_id")))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_ngo_volunteers_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_demand_changes_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        qs = event.get("queryStringParameters") or {}
        return ok(list_demand_changes(actor=actor, status=qs.get("status"), ngo_id=qs.get("ngo_id")))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_demand_changes_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
