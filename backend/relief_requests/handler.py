"""AWS Lambda handlers for request intake, S3 upload URLs, tracking, and AI analysis."""

from __future__ import annotations

from typing import Any

from relief_requests.service import (
    create_request_upload_url,
    get_public_tracking,
    register_request,
    run_manual_analysis,
)
from shared.auth import require_actor, resolve_optional_actor
from shared.errors import ValidationError
from shared.logging_utils import log_event
from shared.responses import created, error_response, ok
from shared.validation import parse_json_body


def _gw_req_id(event: dict[str, Any]) -> str | None:
    return (event.get("requestContext") or {}).get("requestId")


def upload_url_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        body = parse_json_body(event)
        return ok(create_request_upload_url(body))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "upload_url_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def create_request_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        body = parse_json_body(event)
        actor = resolve_optional_actor(event)
        result = register_request(body, actor=actor)
        return created(result)
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "create_request_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def get_tracking_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        path_params = event.get("pathParameters") or {}
        request_id = path_params.get("id")
        if not request_id:
            raise ValidationError("Path parameter 'id' is required.")
        query_params = event.get("queryStringParameters") or {}
        code = query_params.get("code")
        return ok(get_public_tracking(request_id, code))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "get_tracking_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def analyse_request_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        path_params = event.get("pathParameters") or {}
        request_id = path_params.get("id")
        if not request_id:
            raise ValidationError("Path parameter 'id' is required.")
        return ok(run_manual_analysis(request_id, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "analyse_request_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
