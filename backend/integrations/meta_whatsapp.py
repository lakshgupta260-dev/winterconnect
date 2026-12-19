"""Meta WhatsApp Cloud API integration: template/interactive account linking, signed webhooks, and retry-safe deduplication."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from deliveries.service import get_delivery_detail
from integrations._http import post_json_with_retries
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

CALL_CONSENT_BUTTONS: list[tuple[str, str]] = [
    ("CALL_AI_CONFIRM", "Confirm AI Call"),
    ("CALL_AI_CANCEL", "Cancel"),
]

_GRAPH_VERSION_RE = re.compile(r"^v\d+\.\d+$")
_WEBHOOK_LEASE_SECONDS = 60


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _normalize_e164(raw_phone: str) -> str:
    cleaned = raw_phone.strip()
    if not cleaned.startswith("+"):
        cleaned = f"+{cleaned}"
    return validate_e164_phone(cleaned, field="phone_number")


def _get_meta_graph_api_version() -> str:
    """Resolve and validate configurable Meta Graph API version (defaults to v22.0)."""
    raw = get_integration_secret("META_GRAPH_API_VERSION", "").strip()
    if not raw or raw.startswith("REPLACE_"):
        raw = (settings.meta_graph_api_version or "v22.0").strip()
    if not raw.startswith("v"):
        raw = f"v{raw}"
    if not _GRAPH_VERSION_RE.match(raw):
        raise ValidationError(f"Invalid META_GRAPH_API_VERSION '{raw}'. Expected format like 'v22.0'.")
    return raw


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

    api_version = _get_meta_graph_api_version()
    url = f"https://graph.facebook.com/{api_version}/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_e164.lstrip("+"),
        **body_fields,
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    resp = post_json_with_retries(
        url,
        headers,
        payload,
        service_name="Meta WhatsApp",
        http_post=http_post,
    )
    return {
        "sent": True,
        "mode": "LIVE",
        "api_version": api_version,
        "response": resp,
        "payload": payload,
    }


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


def send_whatsapp_link_template(
    to_e164: str,
    *,
    template_name: str,
    language_code: str = "en",
    volunteer_name: str,
    link_payload: str,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Send an approved Meta Cloud API template message with Quick Reply linking payloads."""
    template_obj: dict[str, Any] = {
        "name": template_name,
        "language": {"code": language_code or "en"},
        "components": [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": (volunteer_name or "Volunteer")[:60]}],
            },
            {
                "type": "button",
                "sub_type": "quick_reply",
                "index": "0",
                "parameters": [{"type": "payload", "payload": link_payload}],
            },
            {
                "type": "button",
                "sub_type": "quick_reply",
                "index": "1",
                "parameters": [{"type": "payload", "payload": "LINK_CANCEL"}],
            },
        ],
    }
    return _send_whatsapp_payload(
        to_e164,
        {"type": "template", "template": template_obj},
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


def send_call_consent_prompt(
    to_e164: str,
    *,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Ask the verified volunteer for explicit consent before placing an outbound AI voice call."""
    return send_whatsapp_interactive_buttons(
        to_e164,
        header_text="Confirm AI Voice Call",
        body_text=(
            f"Do you consent to receive an automated read-only AI voice call at {to_e164}? "
            "Tap Confirm AI Call to start."
        ),
        buttons=CALL_CONSENT_BUTTONS,
        footer_text="Auto Hindi / English / Hinglish",
        http_post=http_post,
    )


def _rollback_pending_link(users_table: Any, user_id: str) -> None:
    users_table.update_item(
        Key={"PK": f"USER#{user_id}", "SK": "META"},
        UpdateExpression=(
            "SET whatsapp_link_status = :unlinked, updated_at = :ts "
            "REMOVE pending_whatsapp_number, whatsapp_link_token_hash, whatsapp_link_expires_at"
        ),
        ExpressionAttributeValues={":unlinked": "UNLINKED", ":ts": utc_now_iso()},
    )


def start_whatsapp_connect(
    payload: dict[str, Any],
    *,
    actor: Actor,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Initiate zero-OTP WhatsApp linking via approved template (or session interactive fallback)."""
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
    link_payload = f"LINK:{actor.user_id}:{link_token}"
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

    template_name = get_integration_secret("META_LINK_TEMPLATE_NAME", "").strip()
    template_lang = get_integration_secret("META_LINK_TEMPLATE_LANGUAGE", "en").strip() or "en"
    use_template = bool(template_name and not template_name.startswith("REPLACE_"))

    try:
        if use_template:
            delivery = send_whatsapp_link_template(
                phone,
                template_name=template_name,
                language_code=template_lang,
                volunteer_name=actor.name,
                link_payload=link_payload,
                http_post=http_post,
            )
            link_message_type = "template"
        else:
            delivery = send_whatsapp_interactive_buttons(
                phone,
                header_text="WinterConnect Account Link",
                body_text=(
                    f"Hi {actor.name}, tap Confirm & Link below to connect this WhatsApp number "
                    "to your WinterConnect volunteer profile."
                ),
                buttons=[
                    (link_payload, "Confirm & Link"),
                    ("LINK_CANCEL", "Ignore"),
                ],
                footer_text="Link expires in 15 minutes",
                http_post=http_post,
            )
            link_message_type = "interactive"
    except ExternalServiceError as exc:
        _rollback_pending_link(users_table, actor.user_id)
        err_lower = exc.message.lower()
        if not use_template and ("131047" in err_lower or "re-engagement" in err_lower or "24 hour" in err_lower):
            raise ExternalServiceError(
                "Meta requires an approved template (META_LINK_TEMPLATE_NAME) for initial outbound messages outside the 24-hour session window.",
                details=exc.details,
            ) from exc
        raise

    log_event(
        "INFO",
        "whatsapp_interactive_link_sent",
        user_id=actor.user_id,
        mode=delivery["mode"],
        link_message_type=link_message_type,
    )
    return {
        "status": "MESSAGE_SENT" if delivery["mode"] == "LIVE" else "MOCKED_NO_CREDENTIALS",
        "message_sent": delivery["mode"] == "LIVE",
        "phone_number": phone,
        "whatsapp_verified": False,
        "whatsapp_link_status": "PENDING",
        "expires_at": expires_at,
        "delivery_mode": delivery["mode"],
        "link_message_type": link_message_type,
        "message": (
            f"WhatsApp message sent to {phone}. Tap 'Confirm & Link' in WhatsApp to link your menu."
            if delivery["mode"] == "LIVE"
            else "Meta credentials are not configured yet; outbound WhatsApp message was simulated."
        ),
    }


def verify_whatsapp_connect(_payload: dict[str, Any], *, actor: Actor) -> dict[str, Any]:
    """Legacy OTP endpoint disabled in favor of interactive WhatsApp webhook confirmation."""
    if actor.role != "volunteer":
        raise ForbiddenError("Only authenticated volunteers can connect a WhatsApp number.")
    raise ValidationError(
        "OTP verification is disabled. Tap 'Confirm & Link' in your WhatsApp confirmation message to finish linking."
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


def _claim_webhook_event(event_id: str, *, lease_seconds: int = _WEBHOOK_LEASE_SECONDS) -> bool:
    """Claim an event for processing; allows safe retry if prior attempt failed or lease expired."""
    now_epoch = int(time.time())
    lease_expires = now_epoch + lease_seconds
    ttl_epoch = now_epoch + 7 * 86400
    try:
        get_table(settings.system_control_table).update_item(
            Key={"PK": f"WEBHOOK#META#{event_id}", "SK": "META"},
            UpdateExpression=(
                "SET event_id = :eid, provider = :prov, #st = :processing, "
                "claimed_at = :ts, lease_expires_at = :lease, #ttl = :ttl "
                "REMOVE last_error, failed_at"
            ),
            ConditionExpression=(
                "attribute_not_exists(PK) OR #st = :failed OR "
                "(#st = :processing AND lease_expires_at < :now_epoch)"
            ),
            ExpressionAttributeNames={"#st": "status", "#ttl": "ttl"},
            ExpressionAttributeValues={
                ":eid": event_id,
                ":prov": "META",
                ":processing": "PROCESSING",
                ":failed": "FAILED",
                ":ts": utc_now_iso(),
                ":lease": lease_expires,
                ":now_epoch": now_epoch,
                ":ttl": ttl_epoch,
            },
        )
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def _mark_webhook_event_processed(event_id: str) -> None:
    """Finalize webhook event as PROCESSED so future replays are deduplicated."""
    get_table(settings.system_control_table).update_item(
        Key={"PK": f"WEBHOOK#META#{event_id}", "SK": "META"},
        UpdateExpression="SET #st = :processed, processed_at = :ts REMOVE lease_expires_at, last_error, failed_at",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":processed": "PROCESSED", ":ts": utc_now_iso()},
    )


def _mark_webhook_event_failed(event_id: str, *, error: str) -> None:
    """Mark webhook event as FAILED so Meta retries can reclaim and reprocess it safely."""
    try:
        get_table(settings.system_control_table).update_item(
            Key={"PK": f"WEBHOOK#META#{event_id}", "SK": "META"},
            UpdateExpression="SET #st = :failed, failed_at = :ts, last_error = :err REMOVE lease_expires_at",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":failed": "FAILED",
                ":ts": utc_now_iso(),
                ":err": error[:300],
            },
        )
    except Exception as cleanup_exc:  # noqa: BLE001
        log_event("WARNING", "whatsapp_webhook_mark_failed_error", event_id=event_id, error=str(cleanup_exc))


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

    token_hash = _hash_token(token)
    # Support safe retry when link succeeded previously but menu delivery failed transiently
    if (
        user.get("whatsapp_verified") is True
        and str(user.get("whatsapp_link_status", "")).upper() == "CONNECTED"
        and str(user.get("whatsapp_number") or "") == e164
        and hmac.compare_digest(str(user.get("whatsapp_last_link_token_hash") or ""), token_hash)
    ):
        return user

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
    if not hmac.compare_digest(expected_hash, token_hash):
        return None

    now = utc_now_iso()
    updated = users_table.update_item(
        Key={"PK": f"USER#{target_user_id}", "SK": "META"},
        UpdateExpression=(
            "SET whatsapp_number = :num, whatsapp_verified = :true, "
            "whatsapp_link_status = :conn, phone_number = :num, "
            "whatsapp_last_link_token_hash = :expected_hash, updated_at = :ts "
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
            "category": d.get("category") or "Relief Supplies",
            "status": d["status"],
            "quantity": d["quantity"],
            "dropoff_location": d.get("dropoff_location"),
            "pickup_instructions": d.get("pickup_instructions"),
        }
        for d in items
        if d.get("status") in {"ASSIGNED", "PICKED_UP", "OUT_FOR_DELIVERY", "RETURN_PENDING"}
    ]


def _extract_message_command(msg: dict[str, Any]) -> str:
    """Extract command ID from interactive replies, template quick-reply buttons, or text."""
    interactive = msg.get("interactive") or {}
    if isinstance(interactive, dict):
        btn_reply = interactive.get("button_reply") or {}
        if isinstance(btn_reply, dict) and btn_reply.get("id"):
            return str(btn_reply["id"]).strip()
        list_reply = interactive.get("list_reply") or {}
        if isinstance(list_reply, dict) and list_reply.get("id"):
            return str(list_reply["id"]).strip()
    button = msg.get("button") or {}
    if isinstance(button, dict):
        if button.get("payload"):
            return str(button["payload"]).strip()
        if button.get("text"):
            return str(button["text"]).strip()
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
            return "✅ *WinterConnect*\nYou have no pending deliveries assigned right now."
        blocks: list[str] = []
        for idx, t in enumerate(tasks[:5], start=1):
            cat = str(t.get("category") or "units").replace("_", " ").title()
            blocks.append(
                "\n".join(
                    [
                        f"*{idx}. {t['delivery_id']}*",
                        f"Status: `{t['status']}`",
                        f"Supply: {t['quantity']} {cat}",
                        f"Drop-off: {t.get('dropoff_location') or 'Shelter'}",
                    ]
                )
            )
        return "\n\n".join(blocks)
    if outcome == "DETAILS_FETCHED":
        d = result.get("delivery") or {}
        cat = str(d.get("category") or "units").replace("_", " ").title()
        lines = [
            f"Status: `{d.get('status')}`",
            f"Supply: {d.get('quantity')} {cat}",
            f"Drop-off: {d.get('dropoff_location') or 'Shelter'}",
        ]
        if d.get("dropoff_landmark"):
            lines.append(f"Landmark: {d.get('dropoff_landmark')}")
        if d.get("pickup_instructions"):
            lines.append(f"Pickup: {d.get('pickup_instructions')}")
        return "\n".join(lines)
    if outcome == "CALL_CONSENT_REQUIRED":
        return "WinterConnect: Confirm below to receive an automated AI voice call on your verified number."
    if outcome == "VAPI_CALL_TRIGGERED":
        vapi = result.get("vapi") or {}
        if vapi.get("called"):
            return "WinterConnect: Calling you now with the read-only AI Voice Assistant (Auto Hindi/English)."
        return str(vapi.get("message") or "WinterConnect: Voice assistant request processed.")
    if outcome == "MENU_SENT":
        return (
            "WinterConnect Volunteer Menu:\n"
            "1. View Assigned Tasks\n"
            "2. Delivery Details\n"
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
    target_e164 = _normalize_e164(sender)
    outcome = result.get("outcome")
    if outcome in {"ACCOUNT_LINKED", "MENU_SENT"}:
        delivery = send_volunteer_interactive_menu(
            target_e164,
            volunteer_name=volunteer_name,
            intro_text=reply_text,
            http_post=http_post,
        )
    elif outcome == "TASKS_LISTED" and (result.get("tasks") or []):
        tasks = result["tasks"]
        buttons: list[tuple[str, str]] = [
            (f"DETAILS:{t['delivery_id']}", f"View {t['delivery_id']}"[:20])
            for t in tasks[:3]
        ]
        if len(buttons) < 3:
            buttons.append(("MENU_CALL_AI", "Call AI Assistant"))
        delivery = send_whatsapp_interactive_buttons(
            target_e164,
            header_text=f"Pending Tasks ({len(tasks)})",
            body_text=reply_text,
            buttons=buttons,
            footer_text="Tap a button below for pickup details",
            http_post=http_post,
        )
    elif outcome == "DETAILS_FETCHED":
        deliv_id = (result.get("delivery") or {}).get("delivery_id") or ""
        delivery = send_whatsapp_interactive_buttons(
            target_e164,
            header_text=f"Delivery {deliv_id}" if deliv_id else "Delivery Details",
            body_text=reply_text,
            buttons=[
                ("MENU_TASKS", "View Assigned Tasks"),
                ("MENU_CALL_AI", "Call AI Assistant"),
            ],
            footer_text="Read-only delivery instructions",
            http_post=http_post,
        )
    elif outcome == "CALL_CONSENT_REQUIRED":
        delivery = send_call_consent_prompt(target_e164, http_post=http_post)
    else:
        delivery = send_whatsapp_text(target_e164, reply_text, http_post=http_post)
    result["reply_delivery_mode"] = delivery["mode"]
    return result


def _process_single_message(
    msg: dict[str, Any],
    *,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
    vapi_http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    msg_id = str(msg.get("id") or "")
    sender = str(msg.get("from") or "")
    raw_cmd = _extract_message_command(msg)
    cmd = raw_cmd.upper()

    # 1. Interactive Account Linking (secure pending token -> CONNECTED + interactive menu)
    if raw_cmd.startswith("LINK:"):
        linked_user = _complete_interactive_link(sender, raw_cmd)
        if not linked_user:
            result = {
                "message_id": msg_id,
                "outcome": "LINK_REJECTED",
                "reply": "Invalid or expired WinterConnect link confirmation. Please reconnect from the dashboard.",
            }
            return _send_webhook_reply(sender, result, http_post=http_post)
        result = {
            "message_id": msg_id,
            "outcome": "ACCOUNT_LINKED",
            "volunteer_id": linked_user["user_id"],
            "whatsapp_verified": True,
            "whatsapp_link_status": "CONNECTED",
        }
        return _send_webhook_reply(
            sender,
            result,
            volunteer_name=str(linked_user.get("name", "Volunteer")),
            http_post=http_post,
        )

    if cmd == "LINK_CANCEL":
        result = {
            "message_id": msg_id,
            "outcome": "LINK_CANCELLED",
            "reply": "Account linking cancelled. No changes were made.",
        }
        return _send_webhook_reply(sender, result, http_post=http_post)

    # 2. Verified Volunteer Read-Only 3-Option Menu Commands
    volunteer = _lookup_verified_volunteer(sender)
    if not volunteer:
        log_event("WARNING", "whatsapp_unregistered_sender_blocked", message_id=msg_id)
        result = {
            "message_id": msg_id,
            "outcome": "UNREGISTERED_REJECTED",
            "reply": "Your number is not linked or verified on WinterConnect.",
        }
        return _send_webhook_reply(sender, result, http_post=http_post)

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
    elif cmd in {"3", "AI", "ASSISTANT", "CONTACT AI ASSISTANT", "CALL AI ASSISTANT", "MENU_CALL_AI"}:
        result = {
            "message_id": msg_id,
            "outcome": "CALL_CONSENT_REQUIRED",
            "volunteer_id": vol_id,
        }
    elif cmd == "CALL_AI_CONFIRM":
        try:
            vapi_res = initiate_vapi_call(
                {"consent": True, "consent_channel": "whatsapp_interactive", "language": "auto"},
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
    elif cmd == "CALL_AI_CANCEL":
        result = {
            "message_id": msg_id,
            "outcome": "MENU_SENT",
            "volunteer_id": vol_id,
            "menu": [label for _, label in INTERACTIVE_MENU_BUTTONS],
        }
    else:
        result = {
            "message_id": msg_id,
            "outcome": "MENU_SENT",
            "volunteer_id": vol_id,
            "menu": [label for _, label in INTERACTIVE_MENU_BUTTONS],
        }

    return _send_webhook_reply(
        sender,
        result,
        volunteer_name=vol_name,
        http_post=http_post,
    )


def handle_meta_webhook(
    raw_body: str,
    headers: dict[str, Any],
    *,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
    vapi_http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify signature, deduplicate safely across failures, link accounts, and route the 3-option menu."""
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
                st_status = str(st.get("status") or "").lower()
                st_errors = st.get("errors") or []
                if st_status == "failed" or st_errors:
                    log_event(
                        "WARNING",
                        "whatsapp_delivery_status_failed",
                        status_id=st.get("id"),
                        errors=st_errors,
                    )
                processed.append(
                    {
                        "status_id": st.get("id"),
                        "status": st.get("status"),
                        "errors": st_errors,
                        "outcome": "STATUS_CALLBACK_ACK",
                    }
                )

            for msg in value.get("messages", []):
                msg_id = str(msg.get("id") or "")
                if not msg_id:
                    continue

                if not _claim_webhook_event(msg_id):
                    processed.append({"message_id": msg_id, "outcome": "DUPLICATE_IGNORED"})
                    continue

                try:
                    item_result = _process_single_message(
                        msg,
                        http_post=http_post,
                        vapi_http_post=vapi_http_post,
                    )
                    _mark_webhook_event_processed(msg_id)
                    processed.append(item_result)
                except Exception as exc:
                    _mark_webhook_event_failed(msg_id, error=str(exc))
                    raise

    return {"processed": processed, "count": len(processed)}
