"""Vapi outbound AI phone assistant integration (strictly read-only assistant endpoints)."""

from __future__ import annotations

import hmac
import json
import urllib.error
import urllib.request
from typing import Any, Callable

from boto3.dynamodb.conditions import Key

from relief_requests.constants import PUBLIC_STATUS_LABELS
from relief_requests.repository import get_request_meta
from shared.auth import Actor
from shared.config import get_integration_secret, settings
from shared.db import from_decimal, get_table, utc_now_iso
from shared.errors import AuthenticationError, ExternalServiceError, ForbiddenError, NotFoundError, ValidationError
from shared.logging_utils import log_event
from shared.validation import optional_str


def verify_vapi_secret(headers: dict[str, Any]) -> None:
    """Authenticate incoming Vapi tool requests using X-Vapi-Secret."""
    expected = get_integration_secret("VAPI_SERVICE_SECRET", "")
    if not expected or expected == "REPLACE_ME":
        raise AuthenticationError("Vapi service secret is not configured.")

    provided = ""
    for k, v in (headers or {}).items():
        if k.lower() == "x-vapi-secret" and v:
            provided = str(v).strip()
            break
    if not provided or not hmac.compare_digest(provided, expected):
        raise ForbiddenError("Invalid Vapi service secret.")


def initiate_vapi_call(
    payload: dict[str, Any],
    *,
    actor: Actor,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify consent, registered phone number, and permissions before calling Vapi outbound API."""
    if payload.get("consent") is not True:
        raise ValidationError("Explicit user consent (consent=true) is required before initiating an AI phone call.")

    language = (optional_str(payload, "language", max_len=20) or "auto").lower()
    if language not in {"auto", "en", "hi", "hinglish"}:
        raise ValidationError("Supported languages are 'auto', 'en', 'hi', and 'hinglish'.")

    user_item = get_table(settings.users_table).get_item(
        Key={"PK": f"USER#{actor.user_id}", "SK": "META"}
    ).get("Item")
    if not user_item or not user_item.get("active", True):
        raise ForbiddenError("Active user profile is required for outbound calls.")

    phone_number = user_item.get("whatsapp_number") if user_item.get("whatsapp_verified") else None
    phone_number = phone_number or user_item.get("phone_number")
    if not phone_number:
        raise ValidationError("No registered phone number found on your account. Connect a phone number first.")

    api_key = get_integration_secret("VAPI_API_KEY", "")
    assistant_id = get_integration_secret("VAPI_ASSISTANT_ID", "")
    phone_number_id = get_integration_secret("VAPI_PHONE_NUMBER_ID", "")

    if (
        not api_key
        or not assistant_id
        or not phone_number_id
        or "REPLACE_ME" in {api_key, assistant_id, phone_number_id}
    ):
        log_event("WARNING", "vapi_call_skipped_unconfigured", user_id=actor.user_id)
        return {
            "status": "NOT_CONFIGURED",
            "called": False,
            "mode": "MOCKED_NO_CREDENTIALS",
            "recipient_phone": phone_number,
            "language": language,
            "message": "Vapi credentials are not configured yet; no live call was placed.",
        }

    assistant_overrides: dict[str, Any] = {
        "variableValues": {
            "user_id": actor.user_id,
            "role": actor.role,
            "language": language,
            "auto_language_switch": language == "auto",
            "supported_languages": "English, Hindi, Hinglish",
            "language_instruction": (
                "Automatically detect whether the caller speaks English, Hindi, or Hinglish "
                "and seamlessly switch to match their language mid-call."
            ),
        },
    }
    if language == "auto":
        assistant_overrides["transcriber"] = {
            "provider": "deepgram",
            "model": "nova-2",
            "language": "multi",
        }

    vapi_payload = {
        "assistantId": assistant_id,
        "phoneNumberId": phone_number_id,
        "customer": {"number": phone_number},
        "assistantOverrides": assistant_overrides,
    }
    req_headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    if http_post is not None:
        resp = http_post("https://api.vapi.ai/call/phone", req_headers, vapi_payload)
        if isinstance(resp, dict) and resp.get("error"):
            raise ExternalServiceError(f"Vapi outbound call rejected: {resp['error']}")
    else:
        req = urllib.request.Request(
            "https://api.vapi.ai/call/phone",
            data=json.dumps(vapi_payload).encode("utf-8"),
            headers=req_headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                resp = json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            detail = raw_err[:300]
            try:
                parsed = json.loads(raw_err)
                detail = parsed.get("message") or parsed.get("error") or detail
            except json.JSONDecodeError:
                pass
            raise ExternalServiceError(f"Vapi outbound call failed (HTTP {exc.code}): {detail or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise ExternalServiceError(f"Vapi outbound call failed: {exc.reason}") from exc

    log_event("INFO", "vapi_call_initiated", user_id=actor.user_id, call_id=resp.get("id"), language=language)
    return {
        "status": "CALL_INITIATED",
        "called": True,
        "mode": "LIVE",
        "call_id": resp.get("id"),
        "language": language,
        "initiated_at": utc_now_iso(),
    }


# ---------------------------------------------------------------------------
# Strictly Read-Only Assistant Query Services
# ---------------------------------------------------------------------------

def assistant_get_summary() -> dict[str, Any]:
    """Read-only operational summary across requests, inventory, and deliveries."""
    req_table = get_table(settings.requests_table)
    urgent_resp = req_table.query(
        IndexName="GSI1_StatusPriority",
        KeyConditionExpression=Key("status").eq("UNDER_REVIEW") & Key("priority_created_sk").begins_with("1#"),
        Select="COUNT",
    )
    approved_resp = req_table.query(
        IndexName="GSI1_StatusPriority",
        KeyConditionExpression=Key("status").eq("APPROVED"),
        Select="COUNT",
    )
    crit_count = urgent_resp.get("Count", 0)
    app_count = approved_resp.get("Count", 0)
    return {
        "read_only": True,
        "critical_under_review_count": crit_count,
        "approved_awaiting_allocation_count": app_count,
        "spoken_summary": (
            f"There are {crit_count} critical requests under review and "
            f"{app_count} approved requests awaiting allocation."
        ),
        "generated_at": utc_now_iso(),
    }


def assistant_get_request(request_id: str) -> dict[str, Any]:
    """Read-only sanitized request status for Vapi voice assistant."""
    req = get_request_meta(request_id.strip().upper())
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    status = req["status"]
    label = PUBLIC_STATUS_LABELS.get(status, status)
    return {
        "read_only": True,
        "request_id": req["request_id"],
        "status": status,
        "status_label": label,
        "category": req["category"],
        "priority": req.get("priority", req["urgency_reported"]),
        "required_qty": req["required_qty"],
        "allocated_qty": req.get("allocated_qty", 0),
        "delivered_qty": req.get("delivered_qty", 0),
        "remaining_qty": req.get("remaining_qty", req["required_qty"]),
        "location_text": req["location_text"],
        "spoken_summary": (
            f"Request {req['request_id']} for {req['required_qty']} {req['category'].lower()} "
            f"at {req['location_text']} is currently {label}, with {req.get('delivered_qty', 0)} delivered."
        ),
    }


def assistant_get_inventory(category: str | None = None) -> dict[str, Any]:
    """Read-only inventory availability summary for Vapi voice assistant."""
    table = get_table(settings.inventory_table)
    if category:
        resp = table.query(
            IndexName="GSI1_CategoryAvailable",
            KeyConditionExpression=Key("category").eq(category.strip().upper()),
        )
        items = from_decimal(resp.get("Items", []))
    else:
        items = []
        for cat in ("BLANKETS", "WARM_CLOTHES", "FOOD", "TEMPORARY_SHELTER", "OTHER"):
            r = table.query(
                IndexName="GSI1_CategoryAvailable",
                KeyConditionExpression=Key("category").eq(cat),
            )
            items.extend(from_decimal(r.get("Items", [])))

    summary_items = [
        {
            "inventory_id": i["inventory_id"],
            "warehouse_name": i.get("warehouse_name"),
            "category": i["category"],
            "qty_available": i.get("qty_available", 0),
            "qty_allocated": i.get("qty_allocated", 0),
        }
        for i in items
    ]
    total_avail = sum(int(i["qty_available"]) for i in summary_items)
    return {
        "read_only": True,
        "items": summary_items,
        "spoken_summary": f"{len(summary_items)} warehouse inventory records found with {total_avail} total units available.",
    }


def assistant_get_deliveries(volunteer_id: str | None = None) -> dict[str, Any]:
    """Read-only pending/active delivery summary for Vapi voice assistant."""
    table = get_table(settings.deliveries_table)
    if volunteer_id:
        resp = table.query(
            IndexName="GSI1_VolunteerDeliveries",
            KeyConditionExpression=Key("volunteer_id").eq(volunteer_id.strip()),
        )
        items = from_decimal(resp.get("Items", []))
    else:
        items = []

    deliveries = [
        {
            "delivery_id": d["delivery_id"],
            "request_id": d["request_id"],
            "status": d["status"],
            "quantity": d["quantity"],
            "recipient_confirmation_status": d.get("recipient_confirmation_status", "UNCONFIRMED"),
        }
        for d in items
    ]
    return {
        "read_only": True,
        "deliveries": deliveries,
        "spoken_summary": f"{len(deliveries)} delivery record(s) found.",
    }
