"""Business logic for WinterConnect request intake, upload URLs, tracking, and AI triggering."""

from __future__ import annotations

import hmac
import uuid
from typing import Any

import boto3

from ai.analyzer import analyze_request
from relief_requests.duplicates import detect_and_record_duplicates
from relief_requests.constants import (
    ALLOWED_CATEGORIES,
    ALLOWED_IMAGE_CONTENT_TYPES,
    ALLOWED_SOURCES,
    ALLOWED_URGENCIES,
    PUBLIC_STATUS_LABELS,
)
from relief_requests.repository import (
    create_request_item,
    generate_tracking_code,
    get_request_meta,
    hash_tracking_code,
    list_request_deliveries_summary,
    next_request_id,
    update_request_ai_analysis,
)
from shared.auth import Actor, assert_ngo_access
from shared.config import settings
from shared.errors import AuthenticationError, ForbiddenError, NotFoundError, ValidationError
from shared.logging_utils import log_event
from shared.validation import (
    optional_float_range,
    optional_str,
    require_enum,
    require_positive_int,
    require_str,
)


def create_request_upload_url(payload: dict[str, Any], *, s3_client: Any | None = None) -> dict[str, Any]:
    """Create a short-lived S3 presigned PUT URL for an optional supporting request image."""
    content_type = require_str(payload, "content_type", max_len=100).lower()
    if content_type not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise ValidationError(
            "Unsupported image content_type.",
            details={"allowed": sorted(ALLOWED_IMAGE_CONTENT_TYPES)},
        )

    ext = ALLOWED_IMAGE_CONTENT_TYPES[content_type]
    s3_key = f"requests/{uuid.uuid4().hex}.{ext}"

    client = s3_client or boto3.client("s3", region_name=settings.aws_region)
    upload_url = client.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": settings.uploads_bucket,
            "Key": s3_key,
            "ContentType": content_type,
        },
        ExpiresIn=300,
    )
    return {
        "upload_url": upload_url,
        "s3_key": s3_key,
        "content_type": content_type,
        "expires_in_seconds": 300,
    }


def _validate_image_keys(raw_keys: Any) -> list[str]:
    if raw_keys is None:
        return []
    if not isinstance(raw_keys, list):
        raise ValidationError("Field 'image_s3_keys' must be a list of S3 keys.")
    if len(raw_keys) > 5:
        raise ValidationError("At most 5 supporting images are allowed per request.")
    cleaned: list[str] = []
    for k in raw_keys:
        if not isinstance(k, str) or not k.startswith("requests/") or ".." in k:
            raise ValidationError("Invalid image_s3_keys entry; keys must originate from /requests/upload-url.")
        cleaned.append(k.strip())
    return cleaned


def _authorize_request_source(source: str, actor: Actor | None) -> str | None:
    if source == "WEBSITE":
        return actor.user_id if actor else None
    if not actor:
        raise AuthenticationError(f"Authentication is required for '{source}' request registration.")
    if source == "NGO_ASSISTED" and actor.role not in {"coordinator", "admin"}:
        raise ForbiddenError("Only NGO coordinators or admins can register NGO_ASSISTED requests.")
    if source == "VOLUNTEER_ASSISTED" and actor.role not in {"volunteer", "coordinator", "admin"}:
        raise ForbiddenError("Only volunteers, coordinators, or admins can register VOLUNTEER_ASSISTED requests.")
    return actor.user_id


def register_request(
    payload: dict[str, Any],
    *,
    actor: Actor | None = None,
    bedrock_client: Any | None = None,
) -> dict[str, Any]:
    """Validate, persist, and analyze a winter-relief request. Preserves request even if AI fails."""
    source = "WEBSITE"
    if payload.get("source") is not None:
        source = require_enum(payload, "source", ALLOWED_SOURCES)
    created_by_user_id = _authorize_request_source(source, actor)

    requester_name = optional_str(payload, "requester_name", max_len=200)
    contact_number = optional_str(payload, "contact_number", max_len=30)
    location_text = require_str(payload, "location_text", max_len=500)
    landmark = optional_str(payload, "landmark", max_len=300)
    lat = optional_float_range(payload, "lat", min_val=-90.0, max_val=90.0)
    lng = optional_float_range(payload, "lng", min_val=-180.0, max_val=180.0)
    if (lat is None) != (lng is None):
        raise ValidationError("Both 'lat' and 'lng' must be provided together when specifying coordinates.")

    category = require_enum(payload, "category", ALLOWED_CATEGORIES)
    required_qty = require_positive_int(payload, "required_qty", max_val=50_000)
    people_affected = require_positive_int(payload, "people_affected", max_val=50_000)

    urgency_reported = "MEDIUM"
    if payload.get("urgency_reported") is not None:
        urgency_reported = require_enum(payload, "urgency_reported", ALLOWED_URGENCIES)

    description = require_str(payload, "description", max_len=2000)
    image_s3_keys = _validate_image_keys(payload.get("image_s3_keys"))

    request_id = next_request_id()
    tracking_code = generate_tracking_code()
    tracking_code_hash = hash_tracking_code(tracking_code)

    assigned_ngo_id = actor.ngo_id if (actor and actor.role == "coordinator" and source == "NGO_ASSISTED") else None

    item = create_request_item(
        request_id=request_id,
        tracking_code_hash=tracking_code_hash,
        source=source,
        created_by_user_id=created_by_user_id,
        requester_name=requester_name,
        contact_number=contact_number,
        location_text=location_text,
        landmark=landmark,
        lat=lat,
        lng=lng,
        category=category,
        required_qty=required_qty,
        people_affected=people_affected,
        urgency_reported=urgency_reported,
        description=description,
        image_s3_keys=image_s3_keys,
        assigned_ngo_id=assigned_ngo_id,
    )

    ai_status = "PENDING"
    ai_analysis = item["ai_analysis"]
    final_status = item["status"]
    try:
        ai_analysis = analyze_request(
            description=description,
            category_hint=category,
            required_qty=required_qty,
            people_affected=people_affected,
            urgency_reported=urgency_reported,
            location_text=location_text,
            bedrock_client=bedrock_client,
        )
        updated = update_request_ai_analysis(request_id, ai_analysis)
        final_status = updated["status"]
        ai_status = ai_analysis["status"]
    except Exception as exc:  # noqa: BLE001 — guarantee request is preserved if AI pipeline fails
        log_event(
            "ERROR",
            "request_ai_pipeline_failed_preserved",
            request_id=request_id,
            error_type=type(exc).__name__,
            error_detail=str(exc)[:200],
        )
        ai_analysis = {"status": "FAILED"}
        ai_status = "FAILED"

    duplicate_count = 0
    try:
        flagged = detect_and_record_duplicates(item)
        duplicate_count = len(flagged)
    except Exception as exc:  # noqa: BLE001 — duplicate warning is non-blocking
        log_event(
            "WARNING",
            "duplicate_detection_failed",
            request_id=request_id,
            error_type=type(exc).__name__,
        )

    log_event(
        "INFO",
        "request_registered",
        request_id=request_id,
        source=source,
        category=category,
        ai_status=ai_status,
        duplicate_count=duplicate_count,
    )

    return {
        "request_id": request_id,
        "tracking_code": tracking_code,
        "status": final_status,
        "status_label": PUBLIC_STATUS_LABELS.get(final_status, final_status),
        "source": source,
        "category": category,
        "required_qty": required_qty,
        "people_affected": people_affected,
        "duplicate_warning": duplicate_count > 0,
        "duplicate_count": duplicate_count,
        "ai_analysis": ai_analysis,
        "created_at": item["created_at"],
        "message": f"Request {request_id} registered. Save your tracking code to check progress.",
    }


def get_public_tracking(request_id: str, tracking_code: str | None) -> dict[str, Any]:
    """Return sanitized request tracking status after verifying tracking_code."""
    if not tracking_code or not tracking_code.strip():
        raise ForbiddenError("A valid tracking verification code is required.")

    req = get_request_meta(request_id.strip().upper())
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    expected_hash = str(req.get("tracking_code_hash", ""))
    provided_hash = hash_tracking_code(tracking_code)
    if not expected_hash or not hmac.compare_digest(expected_hash, provided_hash):
        raise ForbiddenError("Invalid tracking verification code.")

    deliveries = list_request_deliveries_summary(req["request_id"])
    status = req["status"]
    return {
        "request_id": req["request_id"],
        "status": status,
        "status_label": PUBLIC_STATUS_LABELS.get(status, status),
        "category": req["category"],
        "required_qty": req["required_qty"],
        "allocated_qty": req.get("allocated_qty", 0),
        "delivered_qty": req.get("delivered_qty", 0),
        "remaining_qty": req.get("remaining_qty", req["required_qty"]),
        "location_text": req["location_text"],
        "created_at": req["created_at"],
        "updated_at": req["updated_at"],
        "deliveries": deliveries,
    }


def run_manual_analysis(
    request_id: str,
    *,
    actor: Actor,
    bedrock_client: Any | None = None,
) -> dict[str, Any]:
    """Re-run Bedrock AI decision-support analysis for an existing request (Coordinator/Admin)."""
    req = get_request_meta(request_id.strip().upper())
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    if req.get("assigned_ngo_id"):
        assert_ngo_access(actor, req["assigned_ngo_id"])

    ai_analysis = analyze_request(
        description=req["description"],
        category_hint=req["category"],
        required_qty=int(req["required_qty"]),
        people_affected=int(req["people_affected"]),
        urgency_reported=req["urgency_reported"],
        location_text=req["location_text"],
        bedrock_client=bedrock_client,
    )
    updated = update_request_ai_analysis(req["request_id"], ai_analysis)
    return {
        "request_id": updated["request_id"],
        "status": updated["status"],
        "ai_analysis": updated["ai_analysis"],
    }
