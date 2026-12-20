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
from shared.db import execute_transaction, from_decimal, get_table, serialize_item, to_decimal, utc_now_iso
from shared.errors import (
    AuthenticationError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from shared.idempotency import build_idempotency_put_item, get_idempotent_snapshot
from shared.logging_utils import log_event
from shared.validation import optional_str, validate_e164_phone

_CONFIG_PATH = Path(__file__).resolve().parent / "vapi_assistant_config.json"
VAPI_OUTBOUND_CALL_URL = "https://api.vapi.ai/call"


def get_vapi_assistant_config() -> dict[str, Any]:
    """Load the exportable Vapi Assistant configuration & read-only tool definitions."""
    return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))


def _get_header_ci(headers: dict[str, Any] | None, *names: str) -> str:
    lowered = {n.lower() for n in names}
    for k, v in (headers or {}).items():
        if k.lower() in lowered and v is not None:
            val = str(v).strip()
            if val:
                return val
    return ""


def verify_vapi_secret(headers: dict[str, Any]) -> None:
    """Authenticate incoming Vapi tool and webhook requests using X-Vapi-Secret."""
    expected = get_integration_secret("VAPI_SERVICE_SECRET", "")
    if not expected or expected == "REPLACE_ME":
        raise AuthenticationError("Vapi service secret is not configured.")

    provided = _get_header_ci(headers, "x-vapi-secret", "x-vapi-signature")
    if not provided or not hmac.compare_digest(provided, expected):
        raise ForbiddenError("Invalid Vapi service secret.")


def _get_verified_user_phone(user_item: dict[str, Any]) -> str | None:
    """Return a verified E.164 phone number for outbound voice calls or None."""
    if user_item.get("whatsapp_verified") is True and user_item.get("whatsapp_number"):
        return str(user_item["whatsapp_number"])
    if user_item.get("phone_verified") is True and user_item.get("phone_number"):
        return str(user_item["phone_number"])
    return None


def _normalize_destination_phone(raw_phone: str) -> str:
    cleaned = raw_phone.strip().replace(" ", "")
    if not cleaned.startswith("+"):
        cleaned = f"+{cleaned}"
    return validate_e164_phone(cleaned, field="phone_number")


def _build_call_record_item(
    *,
    call_id: str,
    user_id: str,
    role: str,
    ngo_id: str | None,
    recipient_phone: str,
    verified_phone: bool,
    language: str,
    status: str,
    mode: str,
    consent_channel: str,
    consent_at: str,
) -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "PK": f"VAPI_CALL#{call_id}",
        "SK": "META",
        "call_id": call_id,
        "user_id": user_id,
        "role": role,
        "ngo_id": ngo_id,
        "recipient_phone": recipient_phone,
        "verified_phone": verified_phone,
        "consent_confirmed": True,
        "consent_channel": consent_channel,
        "consent_at": consent_at,
        "language": language,
        "status": status,
        "mode": mode,
        "created_at": now,
        "updated_at": now,
        "ttl": int(time.time()) + 30 * 86400,
    }


def initiate_vapi_call(
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str | None = None,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify explicit consent, destination phone number, and active volunteer profile before calling Vapi POST /call."""
    if str(actor.role or "").lower() != "volunteer":
        raise ForbiddenError("Only authorized volunteers may initiate AI assistant phone calls.")
    if payload.get("consent") is not True:
        raise ValidationError("Explicit user consent (consent=true) is required before initiating an AI phone call.")

    if operation_id:
        replay = get_idempotent_snapshot("VAPI_CALL", operation_id)
        if replay is not None:
            return replay

    consent_channel = (optional_str(payload, "consent_channel", max_len=40) or "web_dashboard").lower()
    language = (optional_str(payload, "language", max_len=20) or "auto").lower()
    if language not in {"auto", "en", "hi", "hinglish"}:
        raise ValidationError("Supported languages are 'auto', 'en', 'hi', and 'hinglish'.")

    raw_user = get_table(settings.users_table).get_item(
        Key={"PK": f"USER#{actor.user_id}", "SK": "META"}
    ).get("Item")
    if not raw_user:
        raise ForbiddenError("Active user profile is required for outbound calls.")
    user_item = from_decimal(raw_user)
    if not user_item.get("active", True):
        raise ForbiddenError("Active user profile is required for outbound calls.")
    if str(user_item.get("role") or "").lower() != "volunteer":
        raise ForbiddenError("Only authorized volunteers may initiate AI assistant phone calls.")
    if str(user_item.get("approval_status", "APPROVED")).upper() != "APPROVED":
        raise ForbiddenError("Volunteer account must be approved before initiating AI assistant calls.")

    raw_dest = optional_str(payload, "phone_number", max_len=24) or optional_str(payload, "destination_phone", max_len=24)
    verified_stored = _get_verified_user_phone(user_item)
    if raw_dest:
        phone_number = _normalize_destination_phone(raw_dest)
    elif verified_stored or user_item.get("phone_number"):
        phone_number = _normalize_destination_phone(str(verified_stored or user_item["phone_number"]))
    else:
        raise ValidationError("A valid destination phone number (E.164, e.g. +919876543210) is required.")

    is_verified_phone = bool(verified_stored and verified_stored == phone_number)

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
            "consent_confirmed": True,
            "message": "Vapi credentials are not configured yet; no live call was placed.",
        }

    resolved_ngo_id = user_item.get("ngo_id") or actor.ngo_id or ""
    assistant_overrides: dict[str, Any] = {
        "variableValues": {
            "ngo_id": resolved_ngo_id,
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
        VAPI_OUTBOUND_CALL_URL,
        req_headers,
        vapi_payload,
        service_name="Vapi",
        http_post=http_post,
    )

    now = utc_now_iso()
    call_id = str(resp.get("id") or "")
    initial_status = str(resp.get("status") or "queued")
    result_snapshot = {
        "status": "CALL_INITIATED",
        "call_status": initial_status,
        "called": True,
        "mode": "LIVE",
        "call_id": call_id,
        "recipient_phone": phone_number,
        "language": language,
        "consent_confirmed": True,
        "initiated_at": now,
    }

    if call_id:
        call_item = _build_call_record_item(
            call_id=call_id,
            user_id=actor.user_id,
            role=str(user_item.get("role") or actor.role).lower(),
            ngo_id=resolved_ngo_id or None,
            recipient_phone=phone_number,
            verified_phone=is_verified_phone,
            language=language,
            status=initial_status,
            mode="LIVE",
            consent_channel=consent_channel,
            consent_at=now,
        )
        if operation_id:
            execute_transaction(
                [
                    build_idempotency_put_item("VAPI_CALL", operation_id, result_snapshot),
                    {
                        "Put": {
                            "TableName": settings.system_control_table,
                            "Item": serialize_item(call_item),
                        }
                    },
                ],
                conflict_message="Duplicate Vapi call request.",
            )
        else:
            get_table(settings.system_control_table).put_item(Item=to_decimal(call_item))

    log_event(
        "INFO",
        "vapi_call_initiated",
        user_id=actor.user_id,
        call_id=call_id,
        language=language,
        consent_channel=consent_channel,
    )
    return result_snapshot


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
# Strictly Read-Only Assistant Query Services (Trusted Call Context Auth)
# ---------------------------------------------------------------------------

def resolve_trusted_call_actor(
    headers: dict[str, Any],
    query_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive active caller & NGO identity exclusively from server-trusted Vapi call context."""
    for untrusted_key in ("volunteer_id", "user_id", "ngo_id"):
        if (query_params or {}).get(untrusted_key):
            raise ForbiddenError(
                "Caller and NGO identity cannot be supplied via query parameters; trusted Vapi call context is required."
            )

    call_id = _get_header_ci(headers, "x-call-id", "x-vapi-call-id")
    if call_id and "{{" not in call_id:
        raw_call = get_table(settings.system_control_table).get_item(
            Key={"PK": f"VAPI_CALL#{call_id}", "SK": "META"}
        ).get("Item")
        if not raw_call:
            raise ForbiddenError("Unknown or expired Vapi call context.")
        call_rec = from_decimal(raw_call)
        if str(call_rec.get("status") or "").lower() in {"failed", "error", "rejected", "ended"}:
            raise ForbiddenError("Call context is no longer active.")

        customer_phone = _get_header_ci(headers, "x-customer-phone", "x-caller-phone")
        if customer_phone and "{{" not in customer_phone:
            try:
                header_e164 = _normalize_destination_phone(customer_phone)
            except ValidationError as exc:
                raise ForbiddenError("Invalid caller phone header.") from exc
            if header_e164 != call_rec.get("recipient_phone"):
                raise ForbiddenError("Caller phone does not match the authenticated call context.")

        uid = str(call_rec.get("user_id") or "").strip()
        raw_user = get_table(settings.users_table).get_item(
            Key={"PK": f"USER#{uid}", "SK": "META"}
        ).get("Item")
        if not raw_user:
            raise ForbiddenError("Caller profile is no longer registered.")
        user = from_decimal(raw_user)
        if not user.get("active", True) or str(user.get("approval_status", "APPROVED")).upper() != "APPROVED":
            raise ForbiddenError("Caller account is inactive.")
        if str(user.get("role", "")).lower() != "volunteer":
            raise ForbiddenError("Trusted assistant access is restricted to authorized volunteers.")
        return user

    customer_phone = _get_header_ci(headers, "x-customer-phone", "x-caller-phone")
    if customer_phone and "{{" not in customer_phone:
        cleaned = customer_phone if customer_phone.startswith("+") else f"+{customer_phone}"
        try:
            e164 = validate_e164_phone(cleaned, field="phone_number")
        except ValidationError as exc:
            raise ForbiddenError("Invalid caller phone header.") from exc

        resp = get_table(settings.users_table).query(
            IndexName="GSI1_WhatsAppLookup",
            KeyConditionExpression=Key("whatsapp_number").eq(e164),
        )
        for user in from_decimal(resp.get("Items", [])):
            if (
                user.get("whatsapp_verified") is True
                and user.get("active", True)
                and str(user.get("approval_status", "APPROVED")).upper() == "APPROVED"
                and str(user.get("role", "")).lower() == "volunteer"
            ):
                return user
        raise ForbiddenError("Caller phone number is not linked to an authorized active volunteer.")

    raise ForbiddenError("Trusted Vapi call context (X-Call-Id or verified X-Customer-Phone) is required.")


def assistant_get_summary(*, caller: dict[str, Any]) -> dict[str, Any]:
    """Read-only operational summary strictly scoped to the volunteer caller's NGO."""
    _require_volunteer_caller(caller)
    caller_ngo = caller.get("ngo_id")
    if not caller_ngo:
        raise ForbiddenError("Caller is not linked to an NGO.")

    req_table = get_table(settings.requests_table)
    under_review_resp = req_table.query(
        IndexName="GSI3_NgoStatus",
        KeyConditionExpression=Key("assigned_ngo_id").eq(caller_ngo)
        & Key("ngo_status_sk").begins_with("UNDER_REVIEW#"),
    )
    crit_count = sum(
        1
        for r in from_decimal(under_review_resp.get("Items", []))
        if str(r.get("priority", "")).upper() == "CRITICAL"
        or str(r.get("priority_created_sk", "")).startswith("1#")
    )
    approved_resp = req_table.query(
        IndexName="GSI3_NgoStatus",
        KeyConditionExpression=Key("assigned_ngo_id").eq(caller_ngo)
        & Key("ngo_status_sk").begins_with("APPROVED#"),
        Select="COUNT",
    )
    app_count = approved_resp.get("Count", 0)
    return {
        "read_only": True,
        "ngo_id": caller_ngo,
        "critical_under_review_count": crit_count,
        "approved_awaiting_allocation_count": app_count,
        "spoken_summary": (
            f"For {caller_ngo}, there are {crit_count} critical requests under review and "
            f"{app_count} approved requests awaiting allocation."
        ),
        "generated_at": utc_now_iso(),
    }


def assistant_get_request(request_id: str, *, caller: dict[str, Any]) -> dict[str, Any]:
    """Read-only sanitized request status strictly scoped to requests assigned to the volunteer's NGO."""
    _require_volunteer_caller(caller)
    caller_ngo = caller.get("ngo_id")
    if not caller_ngo:
        raise ForbiddenError("Caller is not linked to an NGO.")

    req = get_request_meta(request_id.strip().upper())
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    assigned_ngo = req.get("assigned_ngo_id")
    if not assigned_ngo:
        raise ForbiddenError("Unassigned requests cannot be queried via the voice assistant.")
    if assigned_ngo != caller_ngo:
        raise ForbiddenError("Caller cannot query requests assigned to another NGO.")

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


def assistant_get_inventory(category: str | None = None, *, caller: dict[str, Any]) -> dict[str, Any]:
    """Read-only inventory availability summary strictly scoped to the volunteer's permitted NGO."""
    _require_volunteer_caller(caller)
    scoped_ngo = caller.get("ngo_id")
    if not scoped_ngo:
        raise ForbiddenError("Caller is not linked to an NGO.")

    table = get_table(settings.inventory_table)
    resp = table.query(
        IndexName="GSI2_NgoInventory",
        KeyConditionExpression=Key("ngo_id").eq(scoped_ngo),
    )
    items = from_decimal(resp.get("Items", []))
    if category and category.strip() and "{{" not in category:
        norm_cat = category.strip().upper()
        items = [i for i in items if i.get("category") == norm_cat]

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


def _require_volunteer_caller(caller: dict[str, Any]) -> str:
    if str(caller.get("role", "")).lower() != "volunteer":
        raise ForbiddenError("Only active volunteers may access assigned delivery tools.")
    return str(caller["user_id"])


_ACTIVE_DELIVERY_STATUSES = {"ASSIGNED", "PICKED_UP", "OUT_FOR_DELIVERY", "RETURN_PENDING"}


def assistant_get_deliveries(*, caller: dict[str, Any], include_completed: bool = False) -> dict[str, Any]:
    """Read-only pending/active delivery summary strictly scoped to the authenticated call's volunteer."""
    volunteer_id = _require_volunteer_caller(caller)
    table = get_table(settings.deliveries_table)
    resp = table.query(
        IndexName="GSI1_VolunteerDeliveries",
        KeyConditionExpression=Key("volunteer_id").eq(volunteer_id),
    )
    items = from_decimal(resp.get("Items", []))
    if not include_completed:
        items = [d for d in items if d.get("status") in _ACTIVE_DELIVERY_STATUSES]

    deliveries = [
        {
            "delivery_id": d["delivery_id"],
            "request_id": d["request_id"],
            "category": d.get("category"),
            "status": d["status"],
            "quantity": d["quantity"],
            "pickup_instructions": d.get("pickup_instructions"),
            "dropoff_location": d.get("dropoff_location"),
            "dropoff_landmark": d.get("dropoff_landmark"),
            "recipient_confirmation_status": d.get("recipient_confirmation_status", "UNCONFIRMED"),
        }
        for d in items
    ]
    if deliveries:
        details_parts = []
        for d in deliveries[:5]:
            cat = str(d.get("category") or "items").replace("_", " ").lower()
            pickup = d.get("pickup_instructions") or "assigned warehouse"
            dropoff = d.get("dropoff_location") or "shelter"
            landmark = f" (landmark: {d['dropoff_landmark']})" if d.get("dropoff_landmark") else ""
            details_parts.append(
                f"{d['delivery_id']} [{d['status']}]: deliver {d['quantity']} {cat}; pickup: {pickup}; drop-off: {dropoff}{landmark}"
            )
        spoken = f"You have {len(deliveries)} pending delivery task(s). " + " | ".join(details_parts)
    else:
        spoken = "You have no pending delivery tasks assigned right now."
    return {
        "read_only": True,
        "volunteer_id": volunteer_id,
        "deliveries": deliveries,
        "spoken_summary": spoken,
    }


def assistant_get_delivery_detail(delivery_id: str, *, caller: dict[str, Any]) -> dict[str, Any]:
    """Read-only safe delivery instructions for one delivery assigned to the authenticated call's volunteer."""
    volunteer_id = _require_volunteer_caller(caller)
    norm_id = delivery_id.strip().upper()
    raw = get_table(settings.deliveries_table).get_item(
        Key={"PK": f"DELIV#{norm_id}", "SK": "META"}
    ).get("Item")
    if not raw:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    deliv = from_decimal(raw)
    if deliv.get("volunteer_id") != volunteer_id:
        raise ForbiddenError("Volunteers can only inspect deliveries assigned to them.")

    return {
        "read_only": True,
        "delivery_id": deliv["delivery_id"],
        "request_id": deliv["request_id"],
        "category": deliv.get("category"),
        "quantity": deliv["quantity"],
        "status": deliv["status"],
        "pickup_instructions": deliv.get("pickup_instructions"),
        "dropoff_location": deliv.get("dropoff_location"),
        "dropoff_landmark": deliv.get("dropoff_landmark"),
        "recipient_confirmation_status": deliv.get("recipient_confirmation_status", "UNCONFIRMED"),
        "spoken_summary": (
            f"Delivery {deliv['delivery_id']} is currently {deliv['status']} for {deliv['quantity']} "
            f"{str(deliv.get('category') or 'items').lower()} to {deliv.get('dropoff_location')}."
        ),
    }
