"""AWS Lambda handlers for Meta WhatsApp and Vapi integrations."""

from __future__ import annotations

from typing import Any

from integrations.meta_whatsapp import (
    handle_meta_webhook,
    start_whatsapp_connect,
    verify_meta_webhook_challenge,
    verify_whatsapp_connect,
)
from integrations.vapi import (
    assistant_get_deliveries,
    assistant_get_delivery_detail,
    assistant_get_inventory,
    assistant_get_request,
    assistant_get_summary,
    get_vapi_call_status,
    handle_vapi_webhook,
    initiate_vapi_call,
    resolve_trusted_call_actor,
    verify_vapi_secret,
)
from shared.auth import require_actor
from shared.errors import ValidationError
from shared.idempotency import extract_idempotency_key
from shared.logging_utils import log_event
from shared.responses import error_response, json_response, ok
from shared.validation import parse_json_body


def _gw_req_id(event: dict[str, Any]) -> str | None:
    return (event.get("requestContext") or {}).get("requestId")


def meta_connect_start_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer"})
        body = parse_json_body(event)
        return ok(start_whatsapp_connect(body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "meta_connect_start_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def meta_connect_verify_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer"})
        body = parse_json_body(event)
        return ok(verify_whatsapp_connect(body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "meta_connect_verify_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def meta_webhook_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    method = str(event.get("httpMethod") or "POST").upper()
    try:
        if method == "GET":
            challenge = verify_meta_webhook_challenge(event.get("queryStringParameters") or {})
            return {
                "statusCode": 200,
                "headers": {"Content-Type": "text/plain"},
                "body": challenge,
            }
        raw_body = event.get("body") or ""
        return ok(handle_meta_webhook(raw_body, event.get("headers") or {}))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "meta_webhook_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def vapi_call_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer"})
        body = parse_json_body(event)
        op_id = extract_idempotency_key(event, body, required=False)
        return ok(initiate_vapi_call(body, actor=actor, operation_id=op_id))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "vapi_call_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def vapi_call_status_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"volunteer", "coordinator", "admin"})
        call_id = (event.get("pathParameters") or {}).get("id")
        if not call_id:
            raise ValidationError("Path parameter 'id' is required.")
        return ok(get_vapi_call_status(call_id, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "vapi_call_status_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def vapi_webhook_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        raw_body = event.get("body") or ""
        return ok(handle_vapi_webhook(raw_body, event.get("headers") or {}))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "vapi_webhook_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def assistant_readonly_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Strictly read-only GET handler for Vapi assistant endpoints."""
    method = str(event.get("httpMethod") or "GET").upper()
    if method != "GET":
        return json_response(
            405,
            {
                "error": {
                    "code": "READ_ONLY_ASSISTANT",
                    "message": "Vapi assistant endpoints are strictly read-only.",
                }
            },
        )
    try:
        headers = event.get("headers") or {}
        verify_vapi_secret(headers)
        resource = str(event.get("resource") or event.get("path") or "")
        path_params = event.get("pathParameters") or {}
        qs = event.get("queryStringParameters") or {}
        caller = resolve_trusted_call_actor(headers, qs)

        if resource.endswith("/summary"):
            return ok(assistant_get_summary(caller=caller))
        if "/requests/" in resource or (path_params.get("id") and "/deliveries/" not in resource):
            req_id = path_params.get("id")
            if not req_id:
                raise ValidationError("Request ID is required.")
            return ok(assistant_get_request(req_id, caller=caller))
        if "/deliveries/" in resource and path_params.get("id"):
            return ok(assistant_get_delivery_detail(path_params["id"], caller=caller))
        if resource.endswith("/inventory"):
            return ok(assistant_get_inventory(category=qs.get("category"), caller=caller))
        if resource.endswith("/deliveries"):
            include_completed = str(qs.get("include_completed", "")).lower() == "true"
            return ok(assistant_get_deliveries(caller=caller, include_completed=include_completed))

        raise ValidationError("Unknown assistant resource.")
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "assistant_readonly_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
