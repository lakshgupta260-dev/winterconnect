"""Meta WhatsApp Cloud API integration: interactive account linking, signed webhooks, and deduplication."""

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
from integrations.vapi import initiate_vapi_call
from shared.auth import Actor
from shared.config import get_integration_secret, settings
from shared.db import from_decimal, get_table, utc_now_iso
from shared.errors import (
    AppError,
    AuthenticationError,
    ConflictError,
    ExternalServiceError,
    ForbiddenError,
    ValidationError,
)
from shared.logging_utils import log_event
from shared.validation import require_str, validate_e164_phone

INTERACTIVE_MENU_BUTTONS: list[tuple[str, str]] = [
    ("MENU_TASKS", "View Assigned Tasks"),
    ("MENU_DETAILS", "Delivery Details"),
    ("MENU_CALL_AI", "Call AI Assistant"),
]


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _normalize_e164(raw_phone: str) -> str:
    cleaned = raw_phone.strip()
    if not cleaned.startswith("+"):
        cleaned = f"+{cleaned}"
    return validate_e164_phone(cleaned, field="phone_number")


def _send_whatsapp_payload(
    to_e164: str,
    body_fields: dict[str, Any],
    *,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a Meta WhatsApp Cloud API message payload when live credentials are configured."""
    token = get_integration_secret("META_ACCESS_TOKEN", "")
    phone_id = get_integration_secret("META_PHONE_NUMBER_ID", "")
    if not token or not phone_id or token == "REPLACE_ME" or phone_id == "REPLACE_ME":
        return {"sent": False, "mode": "MOCKED_NO_CREDENTIALS", "to": to_e164, "payload": body_fields}

    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_e164.lstrip("+"),
        **body_fields,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    if http_post is not None:
        resp = http_post(url, headers, payload)
        if isinstance(resp, dict) and resp.get("error"):
            err_obj = resp["error"]
            err_msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
            raise ExternalServiceError(f"Meta WhatsApp API rejected message: {err_msg}")
        return {"sent": True, "mode": "LIVE", "response": resp, "payload": payload}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            body = json.loads(res.read().decode("utf-8"))
            return {"sent": True, "mode": "LIVE", "response": body, "payload": payload}
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", errors="replace")
        detail = raw_err[:300]
        try:
            parsed = json.loads(raw_err)
            detail = (parsed.get("error") or {}).get("message") or detail
        except json.JSONDecodeError:
            pass
        raise ExternalServiceError(f"Meta WhatsApp API error (HTTP {exc.code}): {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ExternalServiceError(f"Failed to send WhatsApp message: {exc.reason}") from exc


def send_whatsapp_text(
    to_e164: str,
    text: str,
    *,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a WhatsApp Cloud API text message when live Meta credentials are configured."""
    return _send_whatsapp_payload(
        to_e164,
        {"type": "text", "text": {"body": text[:4000]}},
        http_post=http_post,
    )


def send_whatsapp_interactive_buttons(
    to_e164: str,
    *,
    body_text: str,
    buttons: list[tuple[str, str]],
    header_text: str | None = None,
    footer_text: str | None = None,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send a Meta WhatsApp interactive reply-button message (up to 3 buttons)."""
    interactive: dict[str, Any] = {
        "type": "button",
        "body": {"text": body_text[:1024]},
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": btn_id, "title": btn_title[:20]}}
                for btn_id, btn_title in buttons[:3]
            ]
        },
    }
    if header_text:
        interactive["header"] = {"type": "text", "text": header_text[:60]}
    if footer_text:
        interactive["footer"] = {"text": footer_text[:60]}

    return _send_whatsapp_payload(
        to_e164,
        {"type": "interactive", "interactive": interactive},
        http_post=http_post,
    )


def send_volunteer_interactive_menu(
    to_e164: str,
    *,
    volunteer_name: str,
    intro_text: str | None = None,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send the 3-option interactive volunteer menu via Meta WhatsApp."""
    body = intro_text or (
        f"Welcome {volunteer_name}! Your WinterConnect WhatsApp link is active. "
        "Choose an option below:"
    )
    return send_whatsapp_interactive_buttons(
        to_e164,
        header_text="WinterConnect Volunteer Menu",
        body_text=body,
        buttons=INTERACTIVE_MENU_BUTTONS,
        footer_text="Read-only voice AI & live tasks",
        http_post=http_post,
    )


def start_whatsapp_connect(
    payload: dict[str, Any],
    *,
    actor: Actor,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Initiate zero-OTP interactive WhatsApp linking (remains PENDING until WhatsApp reply)."""
    if actor.role != "volunteer":
        raise ForbiddenError("Only authenticated volunteers can connect a WhatsApp number.")

    phone = _normalize_e164(require_str(payload, "phone_number", max_len=20))
    users_table = get_table(settings.users_table)

    # Prevent claiming a WhatsApp number already verified by another volunteer
    existing_resp = users_table.query(
        IndexName="GSI1_WhatsAppLookup",
        KeyConditionExpression=Key("whatsapp_number").eq(phone),
    )
    for other in from_decimal(existing_resp.get("Items", [])):
        if (
            other.get("user_id") != actor.user_id
            and other.get("whatsapp_verified") is True
            and other.get("active", True)
        ):
            raise ConflictError("This WhatsApp number is already linked to another volunteer account.")

    link_token = secrets.token_urlsafe(18)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    now = utc_now_iso()

    # Store pending state WITHOUT marking whatsapp_verified=True or assigning whatsapp_number yet
    users_table.update_item(
        Key={"PK": f"USER#{actor.user_id}", "SK": "META"},
        UpdateExpression=(
            "SET pending_whatsapp_number = :num, whatsapp_verified = :false, "
            "whatsapp_link_status = :pending, whatsapp_link_token_hash = :th, "
            "whatsapp_link_expires_at = :exp, updated_at = :ts "
            "REMOVE whatsapp_otp_hash, whatsapp_otp_expires_at"
        ),
        ExpressionAttributeValues={
            ":num": phone,
            ":false": False,
            ":pending": "PENDING",
            ":th": _hash_token(link_token),
            ":exp": expires_at,
            ":ts": now,
        },
    )

    try:
        delivery = send_whatsapp_interactive_buttons(
            phone,
            header_text="WinterConnect Account Link",
            body_text=(
                f"Hi {actor.name}, tap Confirm & Link below to connect this WhatsApp number "
                "to your WinterConnect volunteer profile."
            ),
            buttons=[
                (f"LINK:{actor.user_id}:{link_token}", "Confirm & Link"),
                ("LINK_CANCEL", "Ignore"),
            ],
            footer_text="Link expires in 15 minutes",
            http_post=http_post,
        )
    except ExternalServiceError:
        # Roll back pending state if Meta rejected/failed the outbound message
        users_table.update_item(
            Key={"PK": f"USER#{actor.user_id}", "SK": "META"},
            UpdateExpression=(
                "SET whatsapp_link_status = :unlinked, updated_at = :ts "
                "REMOVE pending_whatsapp_number, whatsapp_link_token_hash, whatsapp_link_expires_at"
            ),
            ExpressionAttributeValues={":unlinked": "UNLINKED", ":ts": utc_now_iso()},
        )
        raise

    log_event("INFO", "whatsapp_interactive_link_sent", user_id=actor.user_id, mode=delivery["mode"])
    return {
        "status": "PENDING_CONNECTION",
        "phone_number": phone,
        "whatsapp_verified": False,
        "whatsapp_link_status": "PENDING",
        "expires_at": expires_at,
        "delivery_mode": delivery["mode"],
        "message": "Interactive confirmation sent on WhatsApp. Tap 'Confirm & Link' in WhatsApp to activate.",
    }


def verify_whatsapp_connect(_payload: dict[str, Any], *, actor: Actor) -> dict[str, Any]:
    """Legacy OTP endpoint disabled in favor of interactive WhatsApp webhook confirmation."""
    if actor.role != "volunteer":
        raise ForbiddenError("Only authenticated volunteers can connect a WhatsApp number.")
    raise ValidationError(
        "OTP verification is disabled. Tap 'Confirm & Link' in your WhatsApp interactive message to finish linking."
    )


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


def _complete_interactive_link(sender_phone: str, raw_link_payload: str) -> dict[str, Any] | None:
    """Verify pending link token + matching sender phone before marking CONNECTED."""
    parts = raw_link_payload.split(":", 2)
    if len(parts) != 3 or parts[0] != "LINK":
        return None
    target_user_id, token = parts[1].strip(), parts[2].strip()
    if not target_user_id or not token:
        return None

    try:
        e164 = _normalize_e164(sender_phone)
    except ValidationError:
        return None

    users_table = get_table(settings.users_table)
    raw_user = users_table.get_item(Key={"PK": f"USER#{target_user_id}", "SK": "META"}).get("Item")
    if not raw_user:
        return None
    user = from_decimal(raw_user)

    if not user.get("active", True) or str(user.get("role", "")).lower() != "volunteer":
        return None
    if str(user.get("whatsapp_link_status", "")).upper() != "PENDING":
        return None
    if str(user.get("pending_whatsapp_number") or "") != e164:
        # Zero frontend trust: incoming WhatsApp sender MUST match pending number
        return None

    expected_hash = str(user.get("whatsapp_link_token_hash") or "")
    expires_at = str(user.get("whatsapp_link_expires_at") or "")
    if not expected_hash or not expires_at:
        return None
    if datetime.now(timezone.utc) > datetime.fromisoformat(expires_at):
        return None
    if not hmac.compare_digest(expected_hash, _hash_token(token)):
        return None

    now = utc_now_iso()
    updated = users_table.update_item(
        Key={"PK": f"USER#{target_user_id}", "SK": "META"},
        UpdateExpression=(
            "SET whatsapp_number = :num, whatsapp_verified = :true, "
            "whatsapp_link_status = :conn, phone_number = :num, updated_at = :ts "
            "REMOVE pending_whatsapp_number, whatsapp_link_token_hash, whatsapp_link_expires_at"
        ),
        ConditionExpression="whatsapp_link_token_hash = :expected_hash",
        ExpressionAttributeValues={
            ":num": e164,
            ":true": True,
            ":conn": "CONNECTED",
            ":ts": now,
            ":expected_hash": expected_hash,
        },
        ReturnValues="ALL_NEW",
    )
    log_event("INFO", "whatsapp_interactive_linked", user_id=target_user_id)
    return from_decimal(updated["Attributes"])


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


def _extract_message_command(msg: dict[str, Any]) -> str:
    """Extract command ID from interactive button/list replies or plain text fallback."""
    interactive = msg.get("interactive") or {}
    if isinstance(interactive, dict):
        btn_reply = interactive.get("button_reply") or {}
        if isinstance(btn_reply, dict) and btn_reply.get("id"):
            return str(btn_reply["id"]).strip()
        list_reply = interactive.get("list_reply") or {}
        if isinstance(list_reply, dict) and list_reply.get("id"):
            return str(list_reply["id"]).strip()
    return str((msg.get("text") or {}).get("body") or "").strip()


def _format_whatsapp_reply(result: dict[str, Any]) -> str:
    """Format a concise human-readable WhatsApp message for a processed webhook command."""
    outcome = result.get("outcome", "")
    if outcome == "ACCOUNT_LINKED":
        return (
            "WinterConnect: Your WhatsApp account is now connected! "
            "Use the buttons below to view assigned tasks, check delivery details, or call the AI assistant."
        )
    if outcome == "TASKS_LISTED":
        tasks = result.get("tasks") or []
        if not tasks:
            return "WinterConnect: You have no active deliveries assigned right now."
        lines = ["WinterConnect Assigned Deliveries:"]
        for t in tasks[:10]:
            lines.append(
                f"- {t['delivery_id']} ({t['status']}): {t['quantity']} units -> {t.get('dropoff_location') or 'Shelter'}"
            )
        lines.append("Reply 'DETAILS <DELIVERY_ID>' to inspect a delivery.")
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
    if outcome == "VAPI_CALL_TRIGGERED":
        vapi = result.get("vapi") or {}
        if vapi.get("called"):
            return "WinterConnect: Calling you now with the read-only AI Voice Assistant (Auto Hindi/English)."
        return str(vapi.get("message") or "WinterConnect: Voice assistant request processed.")
    if outcome == "MENU_SENT":
        return (
            "WinterConnect Volunteer Menu:\n"
            "1. View Assigned Tasks\n"
            "2. Check Delivery Details\n"
            "3. Call AI Assistant"
        )
    if result.get("error"):
        return f"WinterConnect: {result['error']}"
    return str(result.get("reply") or "WinterConnect command processed.")


def _send_webhook_reply(
    sender: str,
    result: dict[str, Any],
    *,
    volunteer_name: str = "Volunteer",
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send interactive menu or concise text reply back to the sender via Meta Cloud API."""
    reply_text = _format_whatsapp_reply(result)
    result["reply_text"] = reply_text
    try:
        target_e164 = _normalize_e164(sender)
        if result.get("outcome") in {"ACCOUNT_LINKED", "MENU_SENT"}:
            delivery = send_volunteer_interactive_menu(
                target_e164,
                volunteer_name=volunteer_name,
                intro_text=reply_text,
                http_post=http_post,
            )
        else:
            delivery = send_whatsapp_text(target_e164, reply_text, http_post=http_post)
        result["reply_delivery_mode"] = delivery["mode"]
    except (ValidationError, ExternalServiceError) as exc:
        log_event("WARNING", "whatsapp_reply_send_failed", message_id=result.get("message_id"), error=str(exc))
        result["reply_delivery_mode"] = "FAILED"
    return result


def handle_meta_webhook(
    raw_body: str,
    headers: dict[str, Any],
    *,
    status_updater: Callable[[str, str, Actor], dict[str, Any]] | None = None,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
    vapi_http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify signature, deduplicate webhook events, link accounts, and route interactive volunteer commands."""
    verify_meta_signature(raw_body, headers)

    try:
        payload = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError as exc:
        raise ValidationError("Invalid Meta webhook JSON payload.") from exc

    processed: list[dict[str, Any]] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})

            for st in value.get("statuses", []):
                processed.append(
                    {
                        "status_id": st.get("id"),
                        "status": st.get("status"),
                        "outcome": "STATUS_CALLBACK_ACK",
                    }
                )

            for msg in value.get("messages", []):
                msg_id = str(msg.get("id") or "")
                sender = str(msg.get("from") or "")
                if not msg_id:
                    continue

                if not _claim_webhook_event(msg_id):
                    processed.append({"message_id": msg_id, "outcome": "DUPLICATE_IGNORED"})
                    continue

                raw_cmd = _extract_message_command(msg)
                cmd = raw_cmd.upper()

                # 1. Interactive Account Linking (secure pending token -> CONNECTED)
                if raw_cmd.startswith("LINK:"):
                    linked_user = _complete_interactive_link(sender, raw_cmd)
                    if not linked_user:
                        result = {
                            "message_id": msg_id,
                            "outcome": "LINK_REJECTED",
                            "reply": "Invalid or expired WinterConnect link confirmation. Please reconnect from the dashboard.",
                        }
                        processed.append(_send_webhook_reply(sender, result, http_post=http_post))
                    else:
                        result = {
                            "message_id": msg_id,
                            "outcome": "ACCOUNT_LINKED",
                            "volunteer_id": linked_user["user_id"],
                            "whatsapp_verified": True,
                            "whatsapp_link_status": "CONNECTED",
                        }
                        processed.append(
                            _send_webhook_reply(
                                sender,
                                result,
                                volunteer_name=str(linked_user.get("name", "Volunteer")),
                                http_post=http_post,
                            )
                        )
                    continue

                if cmd == "LINK_CANCEL":
                    result = {
                        "message_id": msg_id,
                        "outcome": "LINK_CANCELLED",
                        "reply": "Account linking cancelled. No changes were made.",
                    }
                    processed.append(_send_webhook_reply(sender, result, http_post=http_post))
                    continue

                # 2. Verified Volunteer Commands
                volunteer = _lookup_verified_volunteer(sender)
                if not volunteer:
                    log_event("WARNING", "whatsapp_unregistered_sender_blocked", message_id=msg_id)
                    result = {
                        "message_id": msg_id,
                        "outcome": "UNREGISTERED_REJECTED",
                        "reply": "Your number is not linked or verified on WinterConnect.",
                    }
                    processed.append(_send_webhook_reply(sender, result, http_post=http_post))
                    continue

                vol_id = volunteer["user_id"]
                vol_name = str(volunteer.get("name", vol_id))
                vol_actor = Actor(
                    user_id=vol_id,
                    email=str(volunteer.get("email", "")),
                    role="volunteer",
                    ngo_id=volunteer.get("ngo_id"),
                    name=vol_name,
                    active=True,
                )

                if cmd in {"1", "TASKS", "VIEW ASSIGNED TASKS", "VIEW_TASKS", "MENU_TASKS"}:
                    tasks = _list_volunteer_tasks_summary(vol_id)
                    result = {
                        "message_id": msg_id,
                        "outcome": "TASKS_LISTED",
                        "volunteer_id": vol_id,
                        "tasks": tasks,
                    }
                elif cmd in {"2", "DETAILS", "CHECK DELIVERY DETAILS", "DELIVERY DETAILS", "MENU_DETAILS"} or cmd.startswith("DETAILS ") or cmd.startswith("DETAILS:"):
                    target_id = ""
                    if cmd.startswith("DETAILS:"):
                        target_id = cmd.split(":", 1)[1].strip()
                    elif cmd.startswith("DETAILS "):
                        parts = cmd.split()
                        if len(parts) == 2:
                            target_id = parts[1].strip()

                    if target_id:
                        try:
                            detail = get_delivery_detail(target_id, actor=vol_actor)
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
                        tasks = _list_volunteer_tasks_summary(vol_id)
                        if not tasks:
                            result = {
                                "message_id": msg_id,
                                "outcome": "TASKS_LISTED",
                                "volunteer_id": vol_id,
                                "tasks": [],
                            }
                        elif len(tasks) == 1:
                            detail = get_delivery_detail(tasks[0]["delivery_id"], actor=vol_actor)
                            result = {
                                "message_id": msg_id,
                                "outcome": "DETAILS_FETCHED",
                                "delivery": detail,
                            }
                        else:
                            result = {
                                "message_id": msg_id,
                                "outcome": "TASKS_LISTED",
                                "volunteer_id": vol_id,
                                "tasks": tasks,
                            }
                elif cmd in {"3", "4", "AI", "ASSISTANT", "CONTACT AI ASSISTANT", "CALL AI ASSISTANT", "MENU_CALL_AI"}:
                    try:
                        vapi_res = initiate_vapi_call(
                            {"consent": True, "language": "auto"},
                            actor=vol_actor,
                            http_post=vapi_http_post,
                        )
                        result = {
                            "message_id": msg_id,
                            "outcome": "VAPI_CALL_TRIGGERED",
                            "volunteer_id": vol_id,
                            "vapi": vapi_res,
                        }
                    except AppError as exc:
                        result = {
                            "message_id": msg_id,
                            "outcome": "VAPI_CALL_REJECTED",
                            "error": exc.message,
                        }
                elif cmd.startswith("STATUS "):
                    # Text fallback: STATUS <DELIVERY_ID> <NEW_STATUS>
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
                else:
                    result = {
                        "message_id": msg_id,
                        "outcome": "MENU_SENT",
                        "volunteer_id": vol_id,
                        "menu": [label for _, label in INTERACTIVE_MENU_BUTTONS],
                    }

                processed.append(
                    _send_webhook_reply(
                        sender,
                        result,
                        volunteer_name=vol_name,
                        http_post=http_post,
                    )
                )

    return {"processed": processed, "count": len(processed)}
