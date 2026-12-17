"""AWS Lambda handlers for request intake, S3 upload URLs, tracking, duplicates, and NGO review."""

from __future__ import annotations

from typing import Any

from relief_requests.approval import (
    get_request_detail,
    list_requests_for_staff,
    review_request_status,
)
from relief_requests.duplicates import (
    list_duplicate_candidates,
    review_duplicate_candidate,
)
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


def list_requests_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        qs = event.get("queryStringParameters") or {}
        limit = int(qs.get("limit", 50)) if str(qs.get("limit", "")).isdigit() else 50
        return ok(
            list_requests_for_staff(
                actor=actor,
                status=qs.get("status"),
                category=qs.get("category"),
                limit=limit,
            )
        )
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "list_requests_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def get_request_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin", "volunteer"})
        path_params = event.get("pathParameters") or {}
        request_id = path_params.get("id")
        if not request_id:
            raise ValidationError("Path parameter 'id' is required.")
        return ok(get_request_detail(request_id, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "get_request_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def review_request_status_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        path_params = event.get("pathParameters") or {}
        request_id = path_params.get("id")
        if not request_id:
            raise ValidationError("Path parameter 'id' is required.")
        body = parse_json_body(event)
        return ok(review_request_status(request_id, body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "review_request_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def get_duplicate_candidates_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        path_params = event.get("pathParameters") or {}
        request_id = path_params.get("id")
        if not request_id:
            raise ValidationError("Path parameter 'id' is required.")
        return ok(list_duplicate_candidates(request_id, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "get_duplicates_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))


def review_duplicate_candidate_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        actor = require_actor(event, allowed_roles={"coordinator", "admin"})
        path_params = event.get("pathParameters") or {}
        request_id = path_params.get("id")
        candidate_id = path_params.get("candidate_id")
        if not request_id or not candidate_id:
            raise ValidationError("Path parameters 'id' and 'candidate_id' are required.")
        body = parse_json_body(event)
        return ok(review_duplicate_candidate(request_id, candidate_id, body, actor=actor))
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "review_duplicate_error", error=str(exc))
        return error_response(exc, request_id=_gw_req_id(event))
