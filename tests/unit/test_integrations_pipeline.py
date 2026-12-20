"""Tests for Meta WhatsApp template/interactive linking, retryable webhooks, and Vapi trusted-context assistant."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import urllib.error
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from auth.handler import get_me_handler
from integrations._http import post_json_with_retries
from integrations.handler import (
    assistant_readonly_handler,
    meta_connect_start_handler,
    meta_connect_verify_handler,
    meta_webhook_handler,
    vapi_call_handler,
    vapi_call_status_handler,
    vapi_webhook_handler,
)
from integrations.meta_whatsapp import handle_meta_webhook, start_whatsapp_connect
from integrations.vapi import get_vapi_assistant_config, initiate_vapi_call
from relief_requests.handler import create_request_handler
from shared.auth import Actor
from shared.db import get_table
from shared.errors import ExternalServiceError


def _auth_event(sub: str, role: str, ngo_id: str = "NGO-A", body: dict | None = None) -> dict:
    return {
        "requestContext": {
            "authorizer": {"claims": {"sub": sub, "email": f"{sub}@ngo.org", "cognito:groups": [role]}}
        },
        "body": json.dumps(body or {}),
    }


def _seed_volunteer(
    vol_id: str,
    *,
    ngo_id: str = "NGO-A",
    phone: str | None = None,
    verified: bool = False,
) -> None:
    item: dict = {
        "PK": f"USER#{vol_id}",
        "SK": "META",
        "user_id": vol_id,
        "role": "volunteer",
        "ngo_id": ngo_id,
        "name": f"Volunteer {vol_id}",
        "active": True,
    }
    if phone:
        item["phone_number"] = phone
        if verified:
            item["whatsapp_number"] = phone
            item["whatsapp_verified"] = True
            item["whatsapp_link_status"] = "CONNECTED"
    get_table("WinterConnect_Users_test").put_item(Item=item)


def _sign_meta(secret: str, raw_body: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest()


def test_whatsapp_template_link_retryable_dedup_and_readonly_menu(aws_mock, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "test_meta_app_secret")
    monkeypatch.setenv("META_VERIFY_TOKEN", "test_verify_token")
    monkeypatch.setenv("META_ACCESS_TOKEN", "live_meta_token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("META_LINK_TEMPLATE_NAME", "winterconnect_account_link")
    monkeypatch.setenv("META_LINK_TEMPLATE_LANGUAGE", "en")
    monkeypatch.setenv("VAPI_API_KEY", "vapi_key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_1")

    _seed_volunteer("vol-1")
    vol_actor = Actor(user_id="vol-1", email="vol-1@ngo.org", role="volunteer", ngo_id="NGO-A", name="Aman Volunteer", active=True)

    # 1. Meta webhook GET challenge validation
    bad_challenge = meta_webhook_handler(
        {
            "httpMethod": "GET",
            "queryStringParameters": {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "123"},
        }
    )
    assert bad_challenge["statusCode"] == 403

    good_challenge = meta_webhook_handler(
        {
            "httpMethod": "GET",
            "queryStringParameters": {"hub.mode": "subscribe", "hub.verify_token": "test_verify_token", "hub.challenge": "9988"},
        }
    )
    assert good_challenge["statusCode"] == 200
    assert good_challenge["headers"]["Content-Type"] == "text/plain"
    assert good_challenge["body"] == "9988"

    # Unauthenticated & invalid destination number checks for Meta WhatsApp connect
    unauth_wa = meta_connect_start_handler(
        {"httpMethod": "POST", "body": json.dumps({"phone_number": "+919876543210"})}
    )
    assert unauth_wa["statusCode"] == 401

    invalid_wa = meta_connect_start_handler(
        _auth_event("vol-1", "volunteer", body={"phone_number": "not-a-phone"})
    )
    assert invalid_wa["statusCode"] == 400

    # 2. Meta API failure during connect rolls back PENDING and never marks connected
    with pytest.raises(ExternalServiceError):
        start_whatsapp_connect(
            {"phone_number": "+919876543210"},
            actor=vol_actor,
            http_post=lambda url, hdrs, body: {"error": {"message": "Invalid template parameter"}},
        )
    me_after_fail = json.loads(get_me_handler(_auth_event("vol-1", "volunteer"))["body"])
    assert me_after_fail["whatsapp_verified"] is False
    assert me_after_fail["whatsapp_link_status"] == "UNLINKED"

    # Without template configured, Meta 24h window error (131047) surfaces actionable template requirement
    monkeypatch.delenv("META_LINK_TEMPLATE_NAME", raising=False)
    with pytest.raises(ExternalServiceError, match="META_LINK_TEMPLATE_NAME"):
        start_whatsapp_connect(
            {"phone_number": "+919876543210"},
            actor=vol_actor,
            http_post=lambda url, hdrs, body: {"error": {"message": "(#131047) Re-engagement message"}},
        )
    monkeypatch.setenv("META_LINK_TEMPLATE_NAME", "winterconnect_account_link")

    # 3. Template-based initial outbound WhatsApp connect uses configurable Graph API version (default v22.0)
    outbound_msgs = []
    start_res = start_whatsapp_connect(
        {"phone_number": "+919876543210"},
        actor=vol_actor,
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.1"}]},
    )
    assert start_res["status"] == "MESSAGE_SENT"
    assert start_res["message_sent"] is True
    assert start_res["link_message_type"] == "template"
    assert start_res["whatsapp_verified"] is False
    assert "dev_otp" not in start_res
    me_after_send = json.loads(get_me_handler(_auth_event("vol-1", "volunteer"))["body"])
    assert me_after_send["whatsapp_verified"] is False
    assert outbound_msgs[0][0] == "https://graph.facebook.com/v22.0/123456789/messages"
    sent_payload = outbound_msgs[0][1]
    assert sent_payload["type"] == "template"
    assert sent_payload["template"]["name"] == "winterconnect_account_link"
    link_btn_id = sent_payload["template"]["components"][1]["parameters"][0]["payload"]
    assert link_btn_id.startswith("LINK:vol-1:")

    # Configurable Graph API version override
    monkeypatch.setenv("META_GRAPH_API_VERSION", "v23.0")
    override_urls = []
    start_whatsapp_connect(
        {"phone_number": "+919876543210"},
        actor=vol_actor,
        http_post=lambda url, hdrs, body: override_urls.append((url, body)) or {"messages": [{"id": "wamid.out.1b"}]},
    )
    assert override_urls[0][0] == "https://graph.facebook.com/v23.0/123456789/messages"
    link_btn_id = override_urls[0][1]["template"]["components"][1]["parameters"][0]["payload"]

    # Legacy OTP verify endpoint stays disabled
    otp_disabled = meta_connect_verify_handler(_auth_event("vol-1", "volunteer", body={"otp": "123456"}))
    assert otp_disabled["statusCode"] == 400

    # 4. Spoofed sender trying to confirm link token is rejected
    spoof_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.spoof",
                                        "from": "911111111111",
                                        "type": "button",
                                        "button": {"payload": link_btn_id, "text": "Confirm & Link"},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    spoof_res = handle_meta_webhook(
        spoof_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", spoof_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.spoof"}]},
    )
    assert spoof_res["processed"][0]["outcome"] == "LINK_REJECTED"

    # 5. Matching sender taps Quick Reply button on template -> CONNECTED and receives 3-button interactive menu
    confirm_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.link.1",
                                        "from": "919876543210",
                                        "type": "button",
                                        "button": {"payload": link_btn_id, "text": "Confirm & Link"},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    confirm_res = handle_meta_webhook(
        confirm_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", confirm_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.2"}]},
    )
    assert confirm_res["processed"][0]["outcome"] == "ACCOUNT_LINKED"
    assert confirm_res["processed"][0]["whatsapp_link_status"] == "CONNECTED"
    menu_buttons = outbound_msgs[-1][1]["interactive"]["action"]["buttons"]
    assert [b["reply"]["title"] for b in menu_buttons] == ["View Assigned Tasks", "Delivery Details", "Call AI Assistant"]

    # Seed one assigned delivery for vol-1
    get_table("WinterConnect_Deliveries_test").put_item(
        Item={
            "PK": "DELIV#DL-10",
            "SK": "META",
            "delivery_id": "DL-10",
            "request_id": "WR-101",
            "volunteer_id": "vol-1",
            "category": "BLANKETS",
            "status": "ASSIGNED",
            "status_created_sk": "ASSIGNED#2026-12-17T00:00:00+00:00",
            "quantity": 10,
            "dropoff_location": "Kashmere Gate",
            "pickup_instructions": "Gate 2 Warehouse",
            "created_at": "2026-12-17T00:00:00+00:00",
        }
    )

    # 6. Retry-safe webhook deduplication: transient failure marks FAILED and allows safe retry
    tasks_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "statuses": [{"id": "wamid.out.2", "status": "delivered"}],
                                "messages": [
                                    {
                                        "id": "wamid.retry.1",
                                        "from": "919876543210",
                                        "type": "interactive",
                                        "interactive": {"type": "button_reply", "button_reply": {"id": "MENU_TASKS", "title": "View Assigned Tasks"}},
                                    }
                                ],
                            }
                        }
                    ]
                }
            ]
        }
    )
    tasks_sig = _sign_meta("test_meta_app_secret", tasks_payload)

    with pytest.raises(ExternalServiceError):
        handle_meta_webhook(
            tasks_payload,
            {"X-Hub-Signature-256": tasks_sig},
            http_post=lambda url, hdrs, body: (_ for _ in ()).throw(ExternalServiceError("Meta temporary 503")),
        )

    # Retry succeeds and processes the event cleanly
    retry_ok = handle_meta_webhook(
        tasks_payload,
        {"X-Hub-Signature-256": tasks_sig},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.3"}]},
    )
    assert retry_ok["processed"][0]["outcome"] == "STATUS_CALLBACK_ACK"
    assert retry_ok["processed"][1]["outcome"] == "TASKS_LISTED"
    tasks_interactive = outbound_msgs[-1][1]["interactive"]
    assert "DL-10" in tasks_interactive["body"]["text"]
    assert tasks_interactive["action"]["buttons"][0]["reply"]["id"] == "DETAILS:DL-10"
    assert tasks_interactive["action"]["buttons"][0]["reply"]["title"] == "View DL-10"

    # Replay of a successfully PROCESSED event is deduplicated
    dup_hook = handle_meta_webhook(
        tasks_payload,
        {"X-Hub-Signature-256": tasks_sig},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.dup"}]},
    )
    assert dup_hook["processed"][1]["outcome"] == "DUPLICATE_IGNORED"

    # 7. Old STATUS command no longer mutates delivery status; returns 3-button interactive menu
    status_cmd_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {"id": "wamid.status.blocked", "from": "919876543210", "text": {"body": "STATUS DL-10 DELIVERED"}}
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    status_res = handle_meta_webhook(
        status_cmd_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", status_cmd_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.menu"}]},
    )
    assert status_res["processed"][0]["outcome"] == "MENU_SENT"
    deliv_item = get_table("WinterConnect_Deliveries_test").get_item(Key={"PK": "DELIV#DL-10", "SK": "META"})["Item"]
    assert deliv_item["status"] == "ASSIGNED"

    # 8. "Call AI Assistant" prompts explicit WhatsApp consent first; "Confirm AI Call" initiates call
    call_prompt_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.ai.prompt",
                                        "from": "919876543210",
                                        "type": "interactive",
                                        "interactive": {"type": "button_reply", "button_reply": {"id": "MENU_CALL_AI", "title": "Call AI Assistant"}},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    prompt_res = handle_meta_webhook(
        call_prompt_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", call_prompt_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.consent"}]},
    )
    assert prompt_res["processed"][0]["outcome"] == "CALL_CONSENT_REQUIRED"
    assert outbound_msgs[-1][1]["interactive"]["action"]["buttons"][0]["reply"]["id"] == "CALL_AI_CONFIRM"

    vapi_calls = []
    call_confirm_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.ai.confirm",
                                        "from": "919876543210",
                                        "type": "interactive",
                                        "interactive": {"type": "button_reply", "button_reply": {"id": "CALL_AI_CONFIRM", "title": "Confirm AI Call"}},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    call_confirm_res = handle_meta_webhook(
        call_confirm_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", call_confirm_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.callok"}]},
        vapi_http_post=lambda url, hdrs, body: vapi_calls.append((url, body)) or {"id": "call_from_wa_1"},
    )
    assert call_confirm_res["processed"][0]["outcome"] == "VAPI_CALL_TRIGGERED"
    assert vapi_calls[0][0] == "https://api.vapi.ai/call"
    assert vapi_calls[0][1]["assistantOverrides"]["transcriber"]["language"] == "multi"


def test_vapi_verified_phone_consent_post_call_and_trusted_context_auth(aws_mock, monkeypatch):
    monkeypatch.setenv("VAPI_SERVICE_SECRET", "vapi_secret_123")
    monkeypatch.setenv("VAPI_API_KEY", "vapi_key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_1")

    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)

    # Unauthenticated & unauthorized callers cannot initiate Vapi calls
    unauth_vapi = vapi_call_handler(
        {"httpMethod": "POST", "body": json.dumps({"phone_number": "+919800000099", "consent": True})}
    )
    assert unauth_vapi["statusCode"] == 401
    coord_vapi = vapi_call_handler(
        _auth_event("coord-1", "coordinator", body={"phone_number": "+919800000099", "consent": True})
    )
    assert coord_vapi["statusCode"] == 403

    # Unverified volunteer with valid entered destination number CAN request a Vapi call (without WhatsApp verification)
    _seed_volunteer("vol-unverified", phone="+919800000099", verified=False)
    bad_num_vapi = vapi_call_handler(
        _auth_event("vol-unverified", "volunteer", body={"phone_number": "123", "consent": True})
    )
    assert bad_num_vapi["statusCode"] == 400

    unverified_captured = []
    unverified_call = initiate_vapi_call(
        {"phone_number": "+919800000099", "consent": True},
        actor=Actor(
            user_id="vol-unverified",
            email="vol-unverified@ngo.org",
            role="volunteer",
            ngo_id="NGO-A",
            name="Unverified Vol",
            active=True,
        ),
        operation_id="op-vapi-unverified-1",
        http_post=lambda url, hdrs, body: unverified_captured.append((url, body))
        or {"id": "call_unverified_1", "status": "queued"},
    )
    assert unverified_call["called"] is True
    assert unverified_call["recipient_phone"] == "+919800000099"
    assert len(unverified_captured) == 1

    # Duplicate Idempotency-Key replays cached response without calling Vapi twice
    replay_call = initiate_vapi_call(
        {"phone_number": "+919800000099", "consent": True},
        actor=Actor(
            user_id="vol-unverified",
            email="vol-unverified@ngo.org",
            role="volunteer",
            ngo_id="NGO-A",
            name="Unverified Vol",
            active=True,
        ),
        operation_id="op-vapi-unverified-1",
        http_post=lambda url, hdrs, body: (_ for _ in ()).throw(AssertionError("Should not call Vapi twice")),
    )
    assert replay_call["call_id"] == "call_unverified_1"

    # Unverified destination number stays unverified in UsersTable and cannot authenticate X-Customer-Phone alone
    unverified_user_rec = get_table("WinterConnect_Users_test").get_item(Key={"PK": "USER#vol-unverified", "SK": "META"})["Item"]
    assert unverified_user_rec.get("whatsapp_verified") is not True
    unverified_phone_only = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Customer-Phone": "+919800000099"},
        }
    )
    assert unverified_phone_only["statusCode"] == 403

    # Trusted server-created X-Call-Id grants read-only access for that initiated call
    unverified_by_call_id = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "headers": {
                "X-Vapi-Secret": "vapi_secret_123",
                "X-Call-Id": "call_unverified_1",
                "X-Customer-Phone": "+919800000099",
            },
        }
    )
    assert unverified_by_call_id["statusCode"] == 200

    # Verified volunteer requires explicit consent=true
    _seed_volunteer("vol-2", ngo_id="NGO-A", phone="+919800000002", verified=True)
    _seed_volunteer("vol-other", ngo_id="NGO-B", phone="+919800000003", verified=True)

    no_consent = vapi_call_handler(_auth_event("vol-2", "volunteer", body={"consent": False}))
    assert no_consent["statusCode"] == 400

    # Transient HTTP 503 retries against Vapi POST /call
    attempts = {"count": 0}

    class _FakeResp:
        def __init__(self, body: bytes):
            self._body = body

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    seen_ua: list[str | None] = []

    def _flaky_urlopen(req, timeout=10):
        attempts["count"] += 1
        seen_ua.append(req.get_header("User-agent"))
        if attempts["count"] < 3:
            raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b'{"error":"busy"}'))
        return _FakeResp(b'{"id":"call_retry_ok","status":"queued"}')

    monkeypatch.setattr("urllib.request.urlopen", _flaky_urlopen)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    retry_out = post_json_with_retries(
        "https://api.vapi.ai/call",
        {"Content-Type": "application/json"},
        {"test": True},
        service_name="Vapi",
    )
    assert attempts["count"] == 3
    assert seen_ua[0] == "WinterConnect/1.0"
    assert retry_out["id"] == "call_retry_ok"

    # Seed inventory for NGO-A & NGO-B, plus a delivery for vol-2 and an open request
    get_table("WinterConnect_Inventory_test").put_item(
        Item={
            "PK": "INV#NGO-A-WH01-BLANKETS",
            "SK": "META",
            "inventory_id": "NGO-A-WH01-BLANKETS",
            "ngo_id": "NGO-A",
            "warehouse_id": "WH01",
            "warehouse_name": "Hub A",
            "wh_cat_sk": "WH01#BLANKETS",
            "category": "BLANKETS",
            "avail_inv_sk": "000040#NGO-A-WH01-BLANKETS",
            "qty_available": 40,
            "qty_allocated": 0,
        }
    )
    get_table("WinterConnect_Inventory_test").put_item(
        Item={
            "PK": "INV#NGO-B-WH01-BLANKETS",
            "SK": "META",
            "inventory_id": "NGO-B-WH01-BLANKETS",
            "ngo_id": "NGO-B",
            "warehouse_id": "WH01",
            "warehouse_name": "Hub B",
            "wh_cat_sk": "WH01#BLANKETS",
            "category": "BLANKETS",
            "avail_inv_sk": "000099#NGO-B-WH01-BLANKETS",
            "qty_available": 99,
            "qty_allocated": 0,
        }
    )
    get_table("WinterConnect_Deliveries_test").put_item(
        Item={
            "PK": "DELIV#DL-22",
            "SK": "META",
            "delivery_id": "DL-22",
            "request_id": "WR-202",
            "volunteer_id": "vol-2",
            "ngo_id": "NGO-A",
            "category": "BLANKETS",
            "quantity": 15,
            "status": "PICKED_UP",
            "status_created_sk": "PICKED_UP#2026-12-18T00:00:00+00:00",
            "pickup_instructions": "Gate 1",
            "dropoff_location": "Yamuna Pushta",
            "dropoff_landmark": "Iron Bridge",
            "recipient_confirmation_status": "UNCONFIRMED",
        }
    )
    get_table("WinterConnect_Deliveries_test").put_item(
        Item={
            "PK": "DELIV#DL-11",
            "SK": "META",
            "delivery_id": "DL-11",
            "request_id": "WR-101",
            "volunteer_id": "vol-2",
            "ngo_id": "NGO-A",
            "category": "BLANKETS",
            "quantity": 10,
            "status": "DELIVERED",
            "status_created_sk": "DELIVERED#2026-12-17T00:00:00+00:00",
            "pickup_instructions": "Gate 1",
            "dropoff_location": "Old Shelter",
            "dropoff_landmark": "Gate 2",
            "recipient_confirmation_status": "CONFIRMED",
        }
    )
    # Non-volunteer callers (coordinator/admin) MUST NOT trigger outbound volunteer calls or assistant context
    get_table("WinterConnect_Users_test").put_item(
        Item={
            "PK": "USER#coord-a",
            "SK": "META",
            "user_id": "coord-a",
            "role": "coordinator",
            "ngo_id": "NGO-A",
            "name": "Coord A",
            "active": True,
            "whatsapp_number": "+919800000077",
            "whatsapp_verified": True,
        }
    )
    coord_call_resp = vapi_call_handler(_auth_event("coord-a", "coordinator", ngo_id="NGO-A", body={"consent": True}))
    assert coord_call_resp["statusCode"] == 403
    coord_asst_resp = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/summary",
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Customer-Phone": "+919800000077"},
        }
    )
    assert coord_asst_resp["statusCode"] == 403

    # Seed one unassigned request, one NGO-A critical/approved request, and one NGO-B critical/approved request
    unassigned_req_id = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Anand Vihar",
                        "category": "BLANKETS",
                        "required_qty": 12,
                        "people_affected": 12,
                        "urgency_reported": "CRITICAL",
                        "description": "Freezing cold tonight.",
                    }
                )
            }
        )["body"]
    )["request_id"]
    ngo_a_req_id = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Kashmere Gate",
                        "category": "BLANKETS",
                        "required_qty": 20,
                        "people_affected": 20,
                        "urgency_reported": "CRITICAL",
                        "description": "Urgent blankets needed.",
                    }
                )
            }
        )["body"]
    )["request_id"]
    ngo_b_req_id = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Rohini Camp",
                        "category": "BLANKETS",
                        "required_qty": 30,
                        "people_affected": 30,
                        "urgency_reported": "CRITICAL",
                        "description": "Urgent shelter blankets.",
                    }
                )
            }
        )["body"]
    )["request_id"]
    req_table = get_table("WinterConnect_Requests_test")
    req_table.update_item(
        Key={"PK": f"REQ#{ngo_a_req_id}", "SK": "META"},
        UpdateExpression="SET assigned_ngo_id = :ngo, #st = :st, ngo_status_sk = :nsk",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":ngo": "NGO-A", ":st": "APPROVED", ":nsk": "APPROVED#2026-12-18T00:00:00+00:00"},
    )
    req_table.update_item(
        Key={"PK": f"REQ#{ngo_b_req_id}", "SK": "META"},
        UpdateExpression="SET assigned_ngo_id = :ngo, #st = :st, ngo_status_sk = :nsk",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":ngo": "NGO-B", ":st": "UNDER_REVIEW", ":nsk": "UNDER_REVIEW#2026-12-18T00:00:00+00:00"},
    )

    # Initiate outbound Vapi call -> calls POST https://api.vapi.ai/call and saves trusted call context
    captured = []
    actor_vol2 = Actor(user_id="vol-2", email="v2@ngo.org", role="volunteer", ngo_id="NGO-A", name="Vol2", active=True)
    call_res = initiate_vapi_call(
        {"consent": True},
        actor=actor_vol2,
        http_post=lambda url, hdrs, body: captured.append((url, body)) or {"id": "call_status_1", "status": "queued"},
    )
    assert call_res["called"] is True
    assert call_res["consent_confirmed"] is True
    assert captured[0][0] == "https://api.vapi.ai/call"

    # Untrusted query params (?volunteer_id= / ?ngo_id=) or missing call context are rejected (403)
    no_ctx = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
        }
    )
    assert no_ctx["statusCode"] == 403

    spoof_qs = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "queryStringParameters": {"volunteer_id": "vol-2"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert spoof_qs["statusCode"] == 403

    spoof_user_qs = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "queryStringParameters": {"user_id": "vol-2"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert spoof_user_qs["statusCode"] == 403

    spoof_ngo_qs = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/inventory",
            "queryStringParameters": {"ngo_id": "NGO-B"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert spoof_ngo_qs["statusCode"] == 403

    # Non-GET requests stay strictly rejected (405 READ_ONLY_ASSISTANT)
    write_attempt = assistant_readonly_handler(
        {"httpMethod": "POST", "resource": "/assistant/summary", "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"}}
    )
    assert write_attempt["statusCode"] == 405

    # Trusted X-Call-Id derives vol-2 / NGO-A and excludes completed DELIVERED tasks from pending tasks
    ok_list = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert ok_list["statusCode"] == 200
    listed_body = json.loads(ok_list["body"])
    listed_ids = [d["delivery_id"] for d in listed_body["deliveries"]]
    assert listed_ids == ["DL-22"]
    assert listed_body["deliveries"][0]["pickup_instructions"] == "Gate 1"
    assert listed_body["deliveries"][0]["dropoff_landmark"] == "Iron Bridge"
    assert "Gate 1" in listed_body["spoken_summary"]

    ok_det = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries/{id}",
            "pathParameters": {"id": "DL-22"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert ok_det["statusCode"] == 200
    assert json.loads(ok_det["body"])["dropoff_location"] == "Yamuna Pushta"

    # Verified X-Customer-Phone for vol-other (NGO-B) cannot read vol-2's delivery DL-22
    other_det = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries/{id}",
            "pathParameters": {"id": "DL-22"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Customer-Phone": "+919800000003"},
        }
    )
    assert other_det["statusCode"] == 403

    # Inventory is strictly scoped to caller's NGO via GSI2_NgoInventory
    scoped_inv = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/inventory",
            "queryStringParameters": {"category": "BLANKETS"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert scoped_inv["statusCode"] == 200
    inv_items = json.loads(scoped_inv["body"])["items"]
    assert len(inv_items) == 1
    assert inv_items[0]["ngo_id"] == "NGO-A"

    # Summary is strictly scoped to caller's NGO (NGO-A: 0 critical under_review, 1 approved; excludes unassigned & NGO-B)
    summary_resp = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/summary",
            "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
        }
    )
    assert summary_resp["statusCode"] == 200
    summary_data = json.loads(summary_resp["body"])
    assert summary_data["ngo_id"] == "NGO-A"
    assert summary_data["critical_under_review_count"] == 0
    assert summary_data["approved_awaiting_allocation_count"] == 1

    # Unassigned & cross-NGO requests are denied (403); assigned NGO-A request returns 200
    assert (
        assistant_readonly_handler(
            {
                "httpMethod": "GET",
                "resource": "/assistant/requests/{id}",
                "pathParameters": {"id": unassigned_req_id},
                "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
            }
        )["statusCode"]
        == 403
    )
    assert (
        assistant_readonly_handler(
            {
                "httpMethod": "GET",
                "resource": "/assistant/requests/{id}",
                "pathParameters": {"id": ngo_b_req_id},
                "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
            }
        )["statusCode"]
        == 403
    )
    assert (
        assistant_readonly_handler(
            {
                "httpMethod": "GET",
                "resource": "/assistant/requests/{id}",
                "pathParameters": {"id": ngo_a_req_id},
                "headers": {"X-Vapi-Secret": "vapi_secret_123", "X-Call-Id": "call_status_1"},
            }
        )["statusCode"]
        == 200
    )

    # Vapi webhook lifecycle & call status endpoint ownership
    st_hook = vapi_webhook_handler(
        {
            "httpMethod": "POST",
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
            "body": json.dumps({"message": {"type": "status-update", "status": "in-progress", "call": {"id": "call_status_1"}}}),
        }
    )
    assert st_hook["statusCode"] == 200
    end_hook = vapi_webhook_handler(
        {
            "httpMethod": "POST",
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
            "body": json.dumps(
                {
                    "message": {
                        "type": "end-of-call-report",
                        "endedReason": "customer-ended-call",
                        "durationSeconds": 48,
                        "call": {"id": "call_status_1"},
                    }
                }
            ),
        }
    )
    assert end_hook["statusCode"] == 200

    owner_status = vapi_call_status_handler(_auth_event("vol-2", "volunteer") | {"pathParameters": {"id": "call_status_1"}})
    assert owner_status["statusCode"] == 200
    assert json.loads(owner_status["body"])["status"] == "ended"
    other_status = vapi_call_status_handler(_auth_event("vol-other", "volunteer") | {"pathParameters": {"id": "call_status_1"}})
    assert other_status["statusCode"] == 403

    # Exportable assistant config uses trusted X-Call-Id / X-Customer-Phone headers and strictly GET tools
    cfg = get_vapi_assistant_config()
    assert cfg["transcriber"]["language"] == "multi"
    assert all(tool["method"] == "GET" for tool in cfg["model"]["tools"])
    assert all("volunteer_id=" not in tool["url"] for tool in cfg["model"]["tools"])
    assert all(tool["headers"].get("X-Call-Id") == "{{call.id}}" for tool in cfg["model"]["tools"])
