"""Meta WhatsApp Cloud API integration: OTP phone verification, signed webhooks, and deduplication."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from deliveries.service import get_delivery_detail, transition_delivery_status
from shared.auth import Actor
from shared.config import get_integration_secret, settings
from shared.db import from_decimal, get_table, utc_now_iso
from shared.errors import (
    AppError,
    AuthenticationError,
    ExternalServiceError,
    ForbiddenError,
    ValidationError,
)
from shared.logging_utils import log_event
from shared.validation import require_str, validate_e164_phone


def _hash_otp(otp: str) -> str:
    return hashlib.sha256(otp.strip().encode("utf-8")).hexdigest()


def _normalize_e164(raw_phone: str) -> str:
    cleaned = raw_phone.strip()
    if not cleaned.startswith("+"):
        cleaned = f"+{cleaned}"
    return validate_e164_phone(cleaned, field="phone_number")


def send_whatsapp_text(
    to_e164: str,
    text: str,
    *,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a WhatsApp Cloud API text message when live Meta credentials are configured."""
    token = get_integration_secret("META_ACCESS_TOKEN", "")
    phone_id = get_integration_secret("META_PHONE_NUMBER_ID", "")
    if not token or not phone_id or token == "REPLACE_ME" or phone_id == "REPLACE_ME":
        return {"sent": False, "mode": "MOCKED_NO_CREDENTIALS", "to": to_e164}

    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_e164.lstrip("+"),
        "type": "text",
        "text": {"body": text[:4000]},
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    if http_post is not None:
        resp = http_post(url, headers, payload)
        return {"sent": True, "mode": "LIVE", "response": resp}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            body = json.loads(res.read().decode("utf-8"))
            return {"sent": True, "mode": "LIVE", "response": body}
    except urllib.error.URLError as exc:
        raise ExternalServiceError(f"Failed to send WhatsApp message: {exc}") from exc


def start_whatsapp_connect(
    payload: dict[str, Any],
    *,
    actor: Actor,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Initiate OTP verification for an authenticated volunteer's WhatsApp number."""
    if actor.role != "volunteer":
        raise ForbiddenError("Only authenticated volunteers can connect a WhatsApp number.")

    phone = _normalize_e164(require_str(payload, "phone_number", max_len=20))
    otp = f"{secrets.randbelow(900000) + 100000}"
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()

    get_table(settings.users_table).update_item(
        Key={"PK": f"USER#{actor.user_id}", "SK": "META"},
        UpdateExpression=(
            "SET pending_whatsapp_number = :p, whatsapp_otp_hash = :h, "
            "whatsapp_otp_expires_at = :exp, updated_at = :ts"
        ),
        ExpressionAttributeValues={
            ":p": phone,
            ":h": _hash_otp(otp),
            ":exp": expires_at,
            ":ts": utc_now_iso(),
        },
    )

    delivery = send_whatsapp_text(
        phone,
        f"WinterConnect verification code: {otp} (valid for 10 minutes).",
        http_post=http_post,
    )
    log_event("INFO", "whatsapp_otp_issued", user_id=actor.user_id, mode=delivery["mode"])
    result: dict[str, Any] = {
        "status": "OTP_ISSUED",
        "phone_number": phone,
        "expires_at": expires_at,
        "delivery_mode": delivery["mode"],
    }
    if delivery["mode"] != "LIVE":
        # Only expose debug OTP in non-live / local mock mode for testing
        result["dev_otp"] = otp
    return result


def verify_whatsapp_connect(payload: dict[str, Any], *, actor: Actor) -> dict[str, Any]:
    """Verify OTP and bind the verified WhatsApp number to the volunteer's account."""
    if actor.role != "volunteer":
        raise ForbiddenError("Only authenticated volunteers can verify a WhatsApp number.")

    otp = require_str(payload, "otp", max_len=12)
    users_table = get_table(settings.users_table)
    user_item = users_table.get_item(Key={"PK": f"USER#{actor.user_id}", "SK": "META"}).get("Item")
    if not user_item:
        raise ForbiddenError("Volunteer profile not found.")

    pending_num = user_item.get("pending_whatsapp_number")
    expected_hash = user_item.get("whatsapp_otp_hash")
    expires_at = user_item.get("whatsapp_otp_expires_at")
    if not pending_num or not expected_hash or not expires_at:
        raise ValidationError("No pending WhatsApp verification found. Start verification first.")

    if datetime.now(timezone.utc) > datetime.fromisoformat(str(expires_at)):
        raise ValidationError("Verification code has expired. Please request a new OTP.")

    if not hmac.compare_digest(str(expected_hash), _hash_otp(otp)):
        raise ForbiddenError("Invalid WhatsApp verification code.")

    now = utc_now_iso()
    users_table.update_item(
        Key={"PK": f"USER#{actor.user_id}", "SK": "META"},
        UpdateExpression=(
            "SET whatsapp_number = :num, whatsapp_verified = :true, updated_at = :ts "
            "REMOVE pending_whatsapp_number, whatsapp_otp_hash, whatsapp_otp_expires_at"
        ),
        ExpressionAttributeValues={
            ":num": pending_num,
            ":true": True,
            ":ts": now,
        },
    )
    log_event("INFO", "whatsapp_verified", user_id=actor.user_id)
    return {
        "status": "VERIFIED",
        "whatsapp_number": pending_num,
        "whatsapp_verified": True,
        "verified_at": now,
    }


def verify_meta_webhook_challenge(query_params: dict[str, Any]) -> str:
    """Validate Meta webhook GET subscription verification challenge."""
    mode = query_params.get("hub.mode")
    token = str(query_params.get("hub.verify_token") or "")
    challenge = str(query_params.get("hub.challenge") or "")
    expected = get_integration_secret("META_VERIFY_TOKEN", "")
    if not expected or expected == "REPLACE_ME":
        raise AuthenticationError("Meta webhook verify token is not configured.")
    if mode != "subscribe" or not hmac.compare_digest(token, expected):
        raise ForbiddenError("Invalid Meta webhook verification token.")
    return challenge


def verify_meta_signature(raw_body: str, headers: dict[str, Any]) -> None:
    """Validate X-Hub-Signature-256 HMAC-SHA256 signature from Meta."""
    app_secret = get_integration_secret("META_APP_SECRET", "")
    if not app_secret or app_secret == "REPLACE_ME":
        raise AuthenticationError("Meta app secret is not configured.")

    sig_header = ""
    for k, v in (headers or {}).items():
        if k.lower() == "x-hub-signature-256" and v:
            sig_header = str(v).strip()
            break
    if not sig_header.startswith("sha256="):
        raise ForbiddenError("Missing or malformed X-Hub-Signature-256 header.")

    expected_sig = "sha256=" + hmac.new(
        app_secret.encode("utf-8"),
        raw_body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(sig_header, expected_sig):
        raise ForbiddenError("Invalid Meta webhook signature.")


def _claim_webhook_event(event_id: str) -> bool:
    """Return True if event_id is newly claimed; False if duplicate."""
    ttl_epoch = int(time.time()) + 7 * 86400
    try:
        get_table(settings.system_control_table).put_item(
            Item={
                "PK": f"WEBHOOK#META#{event_id}",
                "SK": "META",
                "event_id": event_id,
                "provider": "META",
                "processed_at": utc_now_iso(),
                "ttl": ttl_epoch,
            },
            ConditionExpression="attribute_not_exists(PK)",
        )
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def _lookup_verified_volunteer(sender_phone: str) -> dict[str, Any] | None:
    """Identify volunteer strictly from stored verified phone number associations."""
    try:
        e164 = _normalize_e164(sender_phone)
    except ValidationError:
        return None

    resp = get_table(settings.users_table).query(
        IndexName="GSI1_WhatsAppLookup",
        KeyConditionExpression=Key("whatsapp_number").eq(e164),
    )
    for user in from_decimal(resp.get("Items", [])):
        if (
            user.get("whatsapp_verified") is True
            and user.get("active") is True
            and str(user.get("role", "")).lower() == "volunteer"
        ):
            return user
    return None


def _list_volunteer_tasks_summary(volunteer_id: str) -> list[dict[str, Any]]:
    resp = get_table(settings.deliveries_table).query(
        IndexName="GSI1_VolunteerDeliveries",
        KeyConditionExpression=Key("volunteer_id").eq(volunteer_id),
    )
    items = from_decimal(resp.get("Items", []))
    return [
        {
            "delivery_id": d["delivery_id"],
            "request_id": d["request_id"],
            "status": d["status"],
            "quantity": d["quantity"],
            "dropoff_location": d.get("dropoff_location"),
        }
        for d in items
        if d.get("status") in {"ASSIGNED", "PICKED_UP", "OUT_FOR_DELIVERY", "RETURN_PENDING"}
    ]


def _format_whatsapp_reply(result: dict[str, Any]) -> str:
    """Format a concise human-readable WhatsApp message for a processed webhook command."""
    outcome = result.get("outcome", "")
    if outcome == "TASKS_LISTED":
        tasks = result.get("tasks") or []
        if not tasks:
            return "WinterConnect: You have no active deliveries assigned right now."
        lines = ["WinterConnect Assigned Deliveries:"]
        for t in tasks[:10]:
            lines.append(
                f"- {t['delivery_id']} ({t['status']}): {t['quantity']} units -> {t.get('dropoff_location') or 'Shelter'}"
            )
        return "\n".join(lines)
    if outcome == "DETAILS_FETCHED":
        d = result.get("delivery") or {}
        return (
            f"Delivery {d.get('delivery_id')}: {d.get('quantity')} {d.get('category')} "
            f"[{d.get('status')}]\nDrop-off: {d.get('dropoff_location')}\n"
            f"Pickup: {d.get('pickup_instructions')}"
        )
    if outcome == "STATUS_UPDATED":
        d = (result.get("delivery") or {}).get("delivery") or result.get("delivery") or {}
        return f"Delivery {d.get('delivery_id')} updated to {d.get('status')}."
    if outcome == "MENU_SENT":
        menu = result.get("menu") or []
        return "WinterConnect Volunteer Menu:\n" + "\n".join(menu)
    if result.get("error"):
        return f"WinterConnect: {result['error']}"
    return str(result.get("reply") or "WinterConnect command processed.")


def handle_meta_webhook(
    raw_body: str,
    headers: dict[str, Any],
    *,
    status_updater: Callable[[str, str, Actor], dict[str, Any]] | None = None,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify signature, deduplicate webhook events, authenticate volunteer, and route menu commands."""
    verify_meta_signature(raw_body, headers)

    try:
        payload = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError as exc:
        raise ValidationError("Invalid Meta webhook JSON payload.") from exc

    processed: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                msg_id = str(msg.get("id") or "")
                sender = str(msg.get("from") or "")
                if not msg_id:
                    continue

                if not _claim_webhook_event(msg_id):
                    processed.append({"message_id": msg_id, "outcome": "DUPLICATE_IGNORED"})
                    continue

                volunteer = _lookup_verified_volunteer(sender)
                if not volunteer:
                    log_event("WARNING", "whatsapp_unregistered_sender_blocked", message_id=msg_id)
                    result: dict[str, Any] = {
                        "message_id": msg_id,
                        "outcome": "UNREGISTERED_REJECTED",
                        "reply": "Your number is not registered or verified on WinterConnect.",
                    }
                else:
                    text_body = ((msg.get("text") or {}).get("body") or "").strip()
                    cmd = text_body.upper()
                    vol_id = volunteer["user_id"]
                    vol_actor = Actor(
                        user_id=vol_id,
                        email=str(volunteer.get("email", "")),
                        role="volunteer",
                        ngo_id=volunteer.get("ngo_id"),
                        name=str(volunteer.get("name", vol_id)),
                        active=True,
                    )

                    if cmd in {"1", "TASKS", "VIEW ASSIGNED TASKS", "VIEW_TASKS"}:
                        tasks = _list_volunteer_tasks_summary(vol_id)
                        result = {
                            "message_id": msg_id,
                            "outcome": "TASKS_LISTED",
                            "volunteer_id": vol_id,
                            "tasks": tasks,
                        }
                    elif cmd.startswith("DETAILS "):
                        parts = cmd.split()
                        if len(parts) == 2:
                            try:
                                detail = get_delivery_detail(parts[1], actor=vol_actor)
                                result = {
                                    "message_id": msg_id,
                                    "outcome": "DETAILS_FETCHED",
                                    "delivery": detail,
                                }
                            except AppError as exc:
                                result = {
                                    "message_id": msg_id,
                                    "outcome": "DETAILS_REJECTED",
                                    "error": exc.message,
                                }
                        else:
                            result = {
                                "message_id": msg_id,
                                "outcome": "DETAILS_COMMAND_HELP",
                                "reply": "Use: DETAILS <DELIVERY_ID>",
                            }
                    elif cmd.startswith("STATUS "):
                        # Format: STATUS <DELIVERY_ID> <NEW_STATUS>
                        parts = cmd.split()
                        if len(parts) == 3:
                            try:
                                if status_updater is not None:
                                    updated = status_updater(parts[1], parts[2], vol_actor)
                                else:
                                    updated = transition_delivery_status(
                                        parts[1],
                                        {"status": parts[2]},
                                        actor=vol_actor,
                                        operation_id=f"WA-{msg_id}",
                                    )
                                result = {
                                    "message_id": msg_id,
                                    "outcome": "STATUS_UPDATED",
                                    "delivery": updated,
                                }
                            except AppError as exc:
                                result = {
                                    "message_id": msg_id,
                                    "outcome": "STATUS_UPDATE_REJECTED",
                                    "error": exc.message,
                                }
                        else:
                            result = {
                                "message_id": msg_id,
                                "outcome": "STATUS_COMMAND_HELP",
                                "reply": "Use: STATUS <DELIVERY_ID> <PICKED_UP|OUT_FOR_DELIVERY|DELIVERED>",
                            }
                    elif cmd in {"4", "AI", "ASSISTANT", "CONTACT AI ASSISTANT"}:
                        result = {
                            "message_id": msg_id,
                            "outcome": "AI_ASSISTANT_INFO",
                            "reply": "Use the WinterConnect app to request an AI phone assistant call on your verified number.",
                        }
                    else:
                        result = {
                            "message_id": msg_id,
                            "outcome": "MENU_SENT",
                            "volunteer_id": vol_id,
                            "menu": [
                                "1. View Assigned Tasks",
                                "2. Check Delivery Details (DETAILS <ID>)",
                                "3. Update Delivery Status (STATUS <ID> <STATE>)",
                                "4. Contact AI Assistant",
                            ],
                        }

                reply_text = _format_whatsapp_reply(result)
                result["reply_text"] = reply_text
                try:
                    target_e164 = _normalize_e164(sender)
                    delivery = send_whatsapp_text(target_e164, reply_text, http_post=http_post)
                    result["reply_delivery_mode"] = delivery["mode"]
                except (ValidationError, ExternalServiceError) as exc:
                    log_event("WARNING", "whatsapp_reply_send_failed", message_id=msg_id, error=str(exc))
                    result["reply_delivery_mode"] = "FAILED"

                processed.append(result)

    return {"processed": processed, "count": len(processed)}
