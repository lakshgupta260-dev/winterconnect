"""Vapi outbound AI phone assistant integration (strictly read-only assistant endpoints)."""

from __future__ import annotations

import hmac
import json
import time
from pathlib import Path
from typing import Any, Callable

from boto3.dynamodb.conditions import Key

from integrations._http import post_json_with_retries
from relief_requests.constants import PUBLIC_STATUS_LABELS
from relief_requests.repository import get_request_meta
from shared.auth import Actor
from shared.config import get_integration_secret, settings
from shared.db import from_decimal, get_table, to_decimal, utc_now_iso
from shared.errors import (
    AuthenticationError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from shared.logging_utils import log_event
from shared.validation import optional_str

_CONFIG_PATH = Path(__file__).resolve().parent / "vapi_assistant_config.json"


def get_vapi_assistant_config() -> dict[str, Any]:
    """Load the exportable Vapi Assistant configuration & read-only tool definitions."""
    return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))


def verify_vapi_secret(headers: dict[str, Any]) -> None:
    """Authenticate incoming Vapi tool and webhook requests using X-Vapi-Secret."""
    expected = get_integration_secret("VAPI_SERVICE_SECRET", "")
    if not expected or expected == "REPLACE_ME":
        raise AuthenticationError("Vapi service secret is not configured.")

    provided = ""
    for k, v in (headers or {}).items():
        if k.lower() in {"x-vapi-secret", "x-vapi-signature"} and v:
            provided = str(v).strip()
            break
    if not provided or not hmac.compare_digest(provided, expected):
        raise ForbiddenError("Invalid Vapi service secret.")


def _save_call_record(
    *,
    call_id: str,
    user_id: str,
    ngo_id: str | None,
    recipient_phone: str,
    language: str,
    status: str,
    mode: str,
) -> dict[str, Any]:
    now = utc_now_iso()
    item = {
        "PK": f"VAPI_CALL#{call_id}",
        "SK": "META",
        "call_id": call_id,
        "user_id": user_id,
        "ngo_id": ngo_id,
        "recipient_phone": recipient_phone,
        "language": language,
        "status": status,
        "mode": mode,
        "created_at": now,
        "updated_at": now,
        "ttl": int(time.time()) + 30 * 86400,
    }
    get_table(settings.system_control_table).put_item(Item=to_decimal(item))
    return item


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
            "ngo_id": actor.ngo_id or "",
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

    resp = post_json_with_retries(
        "https://api.vapi.ai/call/phone",
        req_headers,
        vapi_payload,
        service_name="Vapi",
        http_post=http_post,
    )

    call_id = str(resp.get("id") or "")
    initial_status = str(resp.get("status") or "queued")
    if call_id:
        _save_call_record(
            call_id=call_id,
            user_id=actor.user_id,
            ngo_id=actor.ngo_id,
            recipient_phone=str(phone_number),
            language=language,
            status=initial_status,
            mode="LIVE",
        )

    log_event("INFO", "vapi_call_initiated", user_id=actor.user_id, call_id=call_id, language=language)
    return {
        "status": "CALL_INITIATED",
        "call_status": initial_status,
        "called": True,
        "mode": "LIVE",
        "call_id": call_id,
        "language": language,
        "initiated_at": utc_now_iso(),
    }


def handle_vapi_webhook(raw_body: str, headers: dict[str, Any]) -> dict[str, Any]:
    """Process Vapi server events (status-update, end-of-call-report, hang) securely."""
    verify_vapi_secret(headers)
    try:
        payload = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError as exc:
        raise ValidationError("Invalid Vapi webhook JSON payload.") from exc

    message = payload.get("message") if isinstance(payload.get("message"), dict) else payload
    event_type = str(message.get("type") or "unknown").lower()
    call_obj = message.get("call") if isinstance(message.get("call"), dict) else {}
    call_id = str(call_obj.get("id") or message.get("callId") or "").strip()

    now = utc_now_iso()
    if event_type == "status-update":
        new_status = str(message.get("status") or call_obj.get("status") or "unknown").lower()
        ended_reason = optional_str(message, "endedReason", max_len=200)
        if call_id:
            table = get_table(settings.system_control_table)
            table.update_item(
                Key={"PK": f"VAPI_CALL#{call_id}", "SK": "META"},
                UpdateExpression="SET #st = :st, updated_at = :ts" + (", ended_reason = :er" if ended_reason else ""),
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues=to_decimal(
                    {":st": new_status, ":ts": now, **({":er": ended_reason} if ended_reason else {})}
                ),
            )
        log_event("INFO", "vapi_call_status_update", call_id=call_id, status=new_status, ended_reason=ended_reason)
        return {"handled": True, "event_type": event_type, "call_id": call_id, "status": new_status}

    if event_type == "end-of-call-report":
        ended_reason = optional_str(message, "endedReason", max_len=200)
        duration_s = message.get("durationSeconds")
        summary = optional_str(message, "summary", max_len=1000)
        if call_id:
            table = get_table(settings.system_control_table)
            expr_vals: dict[str, Any] = {":st": "ended", ":ts": now}
            parts = ["#st = :st", "updated_at = :ts"]
            if ended_reason:
                parts.append("ended_reason = :er")
                expr_vals[":er"] = ended_reason
            if duration_s is not None:
                parts.append("duration_seconds = :dur")
                expr_vals[":dur"] = duration_s
            if summary:
                parts.append("call_summary = :sum")
                expr_vals[":sum"] = summary
            table.update_item(
                Key={"PK": f"VAPI_CALL#{call_id}", "SK": "META"},
                UpdateExpression="SET " + ", ".join(parts),
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues=to_decimal(expr_vals),
            )
        log_event("INFO", "vapi_end_of_call_report", call_id=call_id, ended_reason=ended_reason)
        return {"handled": True, "event_type": event_type, "call_id": call_id, "status": "ended"}

    log_event("INFO", "vapi_webhook_event_ignored", event_type=event_type, call_id=call_id)
    return {"handled": True, "event_type": event_type, "call_id": call_id}


def get_vapi_call_status(call_id: str, *, actor: Actor) -> dict[str, Any]:
    """Return tracked status for a Vapi outbound call (enforces caller ownership / NGO access)."""
    norm_id = call_id.strip()
    raw = get_table(settings.system_control_table).get_item(
        Key={"PK": f"VAPI_CALL#{norm_id}", "SK": "META"}
    ).get("Item")
    if not raw:
        raise NotFoundError(f"Vapi call '{call_id}' not found.")
    item = from_decimal(raw)

    if actor.role == "volunteer" and item.get("user_id") != actor.user_id:
        raise ForbiddenError("Volunteers can only view their own Vapi call status.")
    if actor.role == "coordinator" and item.get("ngo_id") and item.get("ngo_id") != actor.ngo_id:
        raise ForbiddenError("Coordinator cannot view Vapi call records from another NGO.")
    return item


# ---------------------------------------------------------------------------
# Strictly Read-Only Assistant Query Services (Authorization-Scoped)
# ---------------------------------------------------------------------------

def _resolve_authorized_volunteer(volunteer_id: str) -> dict[str, Any]:
    """Ensure volunteer_id refers to an active volunteer in UsersTable."""
    vid = volunteer_id.strip()
    raw = get_table(settings.users_table).get_item(
        Key={"PK": f"USER#{vid}", "SK": "META"}
    ).get("Item")
    if not raw:
        raise ForbiddenError("Volunteer is not registered on WinterConnect.")
    user = from_decimal(raw)
    if not user.get("active", True) or str(user.get("role", "")).lower() != "volunteer":
        raise ForbiddenError("Only active volunteers may access assistant field tools.")
    return user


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


def assistant_get_request(request_id: str, *, volunteer_id: str | None = None) -> dict[str, Any]:
    """Read-only sanitized request status for Vapi voice assistant."""
    vol = _resolve_authorized_volunteer(volunteer_id) if volunteer_id else None
    req = get_request_meta(request_id.strip().upper())
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    if vol and req.get("assigned_ngo_id") and req["assigned_ngo_id"] != vol.get("ngo_id"):
        raise ForbiddenError("Volunteer cannot query requests assigned to another NGO.")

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


def assistant_get_inventory(
    category: str | None = None,
    *,
    volunteer_id: str | None = None,
    ngo_id: str | None = None,
) -> dict[str, Any]:
    """Read-only inventory availability summary scoped to the caller's permitted NGO."""
    table = get_table(settings.inventory_table)
    scoped_ngo = ngo_id.strip() if ngo_id else None
    if volunteer_id:
        vol = _resolve_authorized_volunteer(volunteer_id)
        scoped_ngo = vol.get("ngo_id")
        if not scoped_ngo:
            raise ForbiddenError("Volunteer is not linked to an NGO.")

    if scoped_ngo:
        resp = table.query(
            IndexName="GSI2_NgoInventory",
            KeyConditionExpression=Key("ngo_id").eq(scoped_ngo),
        )
        items = from_decimal(resp.get("Items", []))
        if category:
            norm_cat = category.strip().upper()
            items = [i for i in items if i.get("category") == norm_cat]
    elif category:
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
            "ngo_id": i.get("ngo_id"),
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
        "ngo_id": scoped_ngo,
        "items": summary_items,
        "spoken_summary": f"{len(summary_items)} warehouse inventory records found with {total_avail} total units available.",
    }


def assistant_get_deliveries(volunteer_id: str | None = None) -> dict[str, Any]:
    """Read-only pending/active delivery summary strictly scoped to the authorized volunteer."""
    if not volunteer_id or not volunteer_id.strip():
        raise ValidationError("Query parameter 'volunteer_id' is required for assistant delivery lookup.")

    vol = _resolve_authorized_volunteer(volunteer_id)
    table = get_table(settings.deliveries_table)
    resp = table.query(
        IndexName="GSI1_VolunteerDeliveries",
        KeyConditionExpression=Key("volunteer_id").eq(vol["user_id"]),
    )
    items = from_decimal(resp.get("Items", []))

    deliveries = [
        {
            "delivery_id": d["delivery_id"],
            "request_id": d["request_id"],
            "category": d.get("category"),
            "status": d["status"],
            "quantity": d["quantity"],
            "dropoff_location": d.get("dropoff_location"),
            "recipient_confirmation_status": d.get("recipient_confirmation_status", "UNCONFIRMED"),
        }
        for d in items
    ]
    return {
        "read_only": True,
        "volunteer_id": vol["user_id"],
        "deliveries": deliveries,
        "spoken_summary": f"You have {len(deliveries)} assigned delivery record(s).",
    }


def assistant_get_delivery_detail(delivery_id: str, *, volunteer_id: str | None = None) -> dict[str, Any]:
    """Read-only safe delivery instructions for one delivery assigned to the authorized volunteer."""
    if not volunteer_id or not volunteer_id.strip():
        raise ValidationError("Query parameter 'volunteer_id' is required for delivery details.")

    vol = _resolve_authorized_volunteer(volunteer_id)
    norm_id = delivery_id.strip().upper()
    raw = get_table(settings.deliveries_table).get_item(
        Key={"PK": f"DELIV#{norm_id}", "SK": "META"}
    ).get("Item")
    if not raw:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    deliv = from_decimal(raw)
    if deliv.get("volunteer_id") != vol["user_id"]:
        raise ForbiddenError("Volunteers can only inspect deliveries assigned to them.")

    return {
        "read_only": True,
        "delivery_id": deliv["delivery_id"],
        "request_id": deliv["request_id"],
        "category": deliv.get("category"),
        "quantity": deliv.get("quantity"),
        "status": deliv["status"],
        "pickup_instructions": deliv.get("pickup_instructions"),
        "dropoff_location": deliv.get("dropoff_location"),
        "dropoff_landmark": deliv.get("dropoff_landmark"),
        "recipient_confirmation_status": deliv.get("recipient_confirmation_status", "UNCONFIRMED"),
        "spoken_summary": (
            f"Delivery {deliv['delivery_id']} is {deliv['status']} for {deliv.get('quantity')} "
            f"{str(deliv.get('category', '')).lower()}. Pickup at {deliv.get('pickup_instructions')}. "
            f"Drop-off at {deliv.get('dropoff_location')}."
        ),
    }
