"""AWS Lambda handlers for strictly Admin-only management, analytics, and audit logs."""

from __future__ import annotations

from typing import Any

from admin.service import (
    approve_coordinator_registration,
    get_platform_analytics,
    list_audit_logs,
    list_ngos,
    list_users,
    provision_user,
    register_ngo,
    update_user,
)
from shared.auth import require_actor
from shared.errors import ValidationError
from shared.logging_utils import log_event
from shared.responses import created, error_response, ok
from shared.validation import parse_json_body


def _gw_req_id(event: dict[str, Any]) -> str | None:
    return (event.get("requestContext") or {}).get("requestId")


def list_users_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        require_actor(event, allowed_roles={"admin"})
        qs = event.get("queryStringParameters") or {}
        return ok(list_users(role=qs.get("role"), ngo_id=qs.get("ngo_id")))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_list_users_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def create_user_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"admin"})
        body = parse_json_body(event)
        return created(provision_user(body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_create_user_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def update_user_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"admin"})
        user_id = (event.get("pathParameters") or {}).get("id")
        if not user_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        return ok(update_user(user_id, body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_update_user_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def list_ngos_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        require_actor(event, allowed_roles={"admin"})
        return ok(list_ngos())
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_list_ngos_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def create_ngo_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"admin"})
        body = parse_json_body(event)
        return created(register_ngo(body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_create_ngo_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def analytics_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        require_actor(event, allowed_roles={"admin"})
        return ok(get_platform_analytics())
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_analytics_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def audit_logs_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        require_actor(event, allowed_roles={"admin"})
        qs = event.get("queryStringParameters") or {}
        limit = int(qs.get("limit", 100)) if str(qs.get("limit", "")).isdigit() else 100
        return ok(list_audit_logs(date_str=qs.get("date"), limit=limit))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_audit_logs_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def approve_coordinator_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"admin"})
        user_id = (event.get("pathParameters") or {}).get("id")
        if not user_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        return ok(approve_coordinator_registration(user_id, body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "admin_approve_coordinator_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
