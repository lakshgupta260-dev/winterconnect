"""Tests for Meta WhatsApp interactive linking/webhooks and Vapi auto-language/read-only assistant."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from auth.handler import get_me_handler
from integrations.handler import (
    assistant_readonly_handler,
    meta_connect_start_handler,
    meta_connect_verify_handler,
    meta_webhook_handler,
    vapi_call_handler,
    vapi_call_status_handler,
    vapi_webhook_handler,
)
from integrations._http import post_json_with_retries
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


def _seed_volunteer(vol_id: str, phone: str | None = None) -> None:
    item = {
        "PK": f"USER#{vol_id}",
        "SK": "META",
        "user_id": vol_id,
        "role": "volunteer",
        "ngo_id": "NGO-A",
        "name": "Aman Volunteer",
        "active": True,
    }
    if phone:
        item["phone_number"] = phone
    get_table("WinterConnect_Users_test").put_item(Item=item)


def _sign_meta(secret: str, raw_body: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest()


def test_whatsapp_interactive_link_and_signed_webhook_flow(aws_mock, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "test_meta_app_secret")
    monkeypatch.setenv("META_VERIFY_TOKEN", "test_verify_token")
    monkeypatch.setenv("META_ACCESS_TOKEN", "live_meta_token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setenv("VAPI_API_KEY", "vapi_key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_1")

    _seed_volunteer("vol-1")
    vol_actor = Actor(user_id="vol-1", email="vol-1@ngo.org", role="volunteer", ngo_id="NGO-A", name="Aman Volunteer", active=True)

    # 1. Meta webhook GET challenge returns raw text/plain hub.challenge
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

    # 2. Meta API failure during connect rolls back PENDING and never marks connected
    with pytest.raises(ExternalServiceError):
        start_whatsapp_connect(
            {"phone_number": "+919876543210"},
            actor=vol_actor,
            http_post=lambda url, hdrs, body: {"error": {"message": "Invalid phone number"}},
        )
    me_after_fail = json.loads(get_me_handler(_auth_event("vol-1", "volunteer"))["body"])
    assert me_after_fail["whatsapp_verified"] is False
    assert me_after_fail["whatsapp_link_status"] == "UNLINKED"

    # 3. Successful interactive WhatsApp connect starts PENDING (no OTP generated or exposed)
    outbound_msgs = []
    start_res = start_whatsapp_connect(
        {"phone_number": "+919876543210"},
        actor=vol_actor,
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.1"}]},
    )
    assert start_res["status"] == "PENDING_CONNECTION"
    assert start_res["whatsapp_verified"] is False
    assert start_res["whatsapp_link_status"] == "PENDING"
    assert "dev_otp" not in start_res
    assert len(outbound_msgs) == 1
    sent_payload = outbound_msgs[0][1]
    assert sent_payload["type"] == "interactive"
    link_btn_id = sent_payload["interactive"]["action"]["buttons"][0]["reply"]["id"]
    assert link_btn_id.startswith("LINK:vol-1:")

    # Legacy OTP verify endpoint is disabled
    otp_disabled = meta_connect_verify_handler(_auth_event("vol-1", "volunteer", body={"otp": "123456"}))
    assert otp_disabled["statusCode"] == 400

    # Before WhatsApp reply confirmation, /auth/me remains PENDING and sender cannot query tasks
    me_pending = json.loads(get_me_handler(_auth_event("vol-1", "volunteer"))["body"])
    assert me_pending["whatsapp_verified"] is False
    assert me_pending["whatsapp_link_status"] == "PENDING"

    # 4. Spoofed sender trying to confirm someone else's link token is rejected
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
                                        "type": "interactive",
                                        "interactive": {"type": "button_reply", "button_reply": {"id": link_btn_id, "title": "Confirm & Link"}},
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

    # 5. Matching sender taps "Confirm & Link" -> account transitions to CONNECTED and receives 3-button menu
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
                                        "type": "interactive",
                                        "interactive": {"type": "button_reply", "button_reply": {"id": link_btn_id, "title": "Confirm & Link"}},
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

    me_connected = json.loads(get_me_handler(_auth_event("vol-1", "volunteer"))["body"])
    assert me_connected["whatsapp_verified"] is True
    assert me_connected["whatsapp_link_status"] == "CONNECTED"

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

    # 6. Invalid Meta webhook signature rejected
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
                                        "id": "wamid.1",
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
    bad_sig_resp = meta_webhook_handler(
        {"httpMethod": "POST", "headers": {"X-Hub-Signature-256": "sha256=deadbeef"}, "body": tasks_payload}
    )
    assert bad_sig_resp["statusCode"] == 403

    # 7. Valid signature lists tasks for verified volunteer & acks statuses callback
    sig = _sign_meta("test_meta_app_secret", tasks_payload)
    ok_hook = handle_meta_webhook(
        tasks_payload,
        {"X-Hub-Signature-256": sig},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.3"}]},
    )
    assert ok_hook["processed"][0]["outcome"] == "STATUS_CALLBACK_ACK"
    assert ok_hook["processed"][1]["outcome"] == "TASKS_LISTED"
    assert len(ok_hook["processed"][1]["tasks"]) == 1
    assert "DL-10" in outbound_msgs[-1][1]["text"]["body"]

    # 8. Duplicate webhook event ID ignored
    dup_hook = handle_meta_webhook(
        tasks_payload,
        {"X-Hub-Signature-256": sig},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.dup"}]},
    )
    assert dup_hook["processed"][1]["outcome"] == "DUPLICATE_IGNORED"

    # 9. Interactive "Delivery Details" and "Call AI Assistant" replies
    details_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.det.1",
                                        "from": "919876543210",
                                        "type": "interactive",
                                        "interactive": {"type": "button_reply", "button_reply": {"id": "MENU_DETAILS", "title": "Delivery Details"}},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    det_res = handle_meta_webhook(
        details_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", details_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.4"}]},
    )
    assert det_res["processed"][0]["outcome"] == "DETAILS_FETCHED"
    assert det_res["processed"][0]["delivery"]["delivery_id"] == "DL-10"

    vapi_calls = []
    call_ai_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.ai.1",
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
    call_ai_res = handle_meta_webhook(
        call_ai_payload,
        {"X-Hub-Signature-256": _sign_meta("test_meta_app_secret", call_ai_payload)},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.5"}]},
        vapi_http_post=lambda url, hdrs, body: vapi_calls.append(body) or {"id": "call_from_wa_1"},
    )
    assert call_ai_res["processed"][0]["outcome"] == "VAPI_CALL_TRIGGERED"
    assert len(vapi_calls) == 1
    assert vapi_calls[0]["assistantOverrides"]["transcriber"]["language"] == "multi"

    # 10. Unregistered number receives NO operational data
    unreg_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {"id": "wamid.2", "from": "911111111111", "text": {"body": "TASKS"}}
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    unreg_sig = _sign_meta("test_meta_app_secret", unreg_payload)
    unreg_resp = handle_meta_webhook(
        unreg_payload,
        {"X-Hub-Signature-256": unreg_sig},
        http_post=lambda url, hdrs, body: outbound_msgs.append((url, body)) or {"messages": [{"id": "wamid.out.6"}]},
    )
    assert unreg_resp["processed"][0]["outcome"] == "UNREGISTERED_REJECTED"


def test_vapi_outbound_call_auto_language_and_readonly_assistant(aws_mock, monkeypatch):
    monkeypatch.setenv("VAPI_SERVICE_SECRET", "vapi_secret_123")
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)

    _seed_volunteer("vol-2", phone="+919800000001")

    # Requires explicit consent
    no_consent = vapi_call_handler(_auth_event("vol-2", "volunteer", body={"consent": False}))
    assert no_consent["statusCode"] == 400

    # Without live Vapi credentials, clearly reports MOCKED_NO_CREDENTIALS and defaults to auto
    no_creds = vapi_call_handler(_auth_event("vol-2", "volunteer", body={"consent": True}))
    assert no_creds["statusCode"] == 200
    no_creds_body = json.loads(no_creds["body"])
    assert no_creds_body["called"] is False
    assert no_creds_body["mode"] == "MOCKED_NO_CREDENTIALS"
    assert no_creds_body["language"] == "auto"

    # With credentials + mock HTTP client, initiates auto-multilingual outbound call
    monkeypatch.setenv("VAPI_API_KEY", "vapi_key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_1")
    actor = Actor(user_id="vol-2", email="v2@ngo.org", role="volunteer", ngo_id="NGO-A", name="Vol2", active=True)
    captured = []
    call_res = initiate_vapi_call(
        {"consent": True},
        actor=actor,
        http_post=lambda url, hdrs, body: captured.append(body) or {"id": "call_mock_auto"},
    )
    assert call_res["called"] is True
    assert call_res["call_id"] == "call_mock_auto"
    assert call_res["language"] == "auto"
    assert captured[0]["assistantOverrides"]["transcriber"] == {
        "provider": "deepgram",
        "model": "nova-2",
        "language": "multi",
    }
    assert captured[0]["assistantOverrides"]["variableValues"]["auto_language_switch"] is True

    # Vapi HTTP error response raises clear ExternalServiceError
    import io
    import urllib.error
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=10: (_ for _ in ()).throw(
            urllib.error.HTTPError(
                req.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(b'{"message":"Invalid Vapi assistantId"}'),
            )
        ),
    )
    with pytest.raises(ExternalServiceError, match="Invalid Vapi assistantId"):
        initiate_vapi_call({"consent": True}, actor=actor)

    # Create a request and verify read-only assistant endpoints
    req_data = json.loads(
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
    )
    req_id = req_data["request_id"]

    # Rejects missing/bad X-Vapi-Secret
    bad_sec = assistant_readonly_handler({"httpMethod": "GET", "resource": "/assistant/summary", "headers": {}})
    assert bad_sec["statusCode"] == 403

    # Rejects non-GET methods strictly (read-only)
    write_attempt = assistant_readonly_handler(
        {"httpMethod": "POST", "resource": "/assistant/summary", "headers": {"X-Vapi-Secret": "vapi_secret_123"}}
    )
    assert write_attempt["statusCode"] == 405

    # Read-only summary and request status succeed with speech-friendly spoken_summary
    summary_resp = assistant_readonly_handler(
        {"httpMethod": "GET", "resource": "/assistant/summary", "headers": {"X-Vapi-Secret": "vapi_secret_123"}}
    )
    assert summary_resp["statusCode"] == 200
    summary_body = json.loads(summary_resp["body"])
    assert summary_body["read_only"] is True
    assert "spoken_summary" in summary_body

    req_resp = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/requests/{id}",
            "pathParameters": {"id": req_id},
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
        }
    )
    assert req_resp["statusCode"] == 200
    req_body = json.loads(req_resp["body"])
    assert req_body["request_id"] == req_id
    assert "spoken_summary" in req_body


def test_http_retries_vapi_call_status_webhook_and_assistant_authorization(aws_mock, monkeypatch):
    import io
    import urllib.error

    monkeypatch.setenv("VAPI_SERVICE_SECRET", "vapi_secret_123")
    monkeypatch.setenv("VAPI_API_KEY", "vapi_key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_1")

    # 1. Transient HTTP 503 retries and succeeds on 3rd attempt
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

    def _flaky_urlopen(req, timeout=10):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b'{"error":"busy"}'))
        return _FakeResp(b'{"id":"call_retry_ok","status":"queued"}')

    monkeypatch.setattr("urllib.request.urlopen", _flaky_urlopen)
    monkeypatch.setattr("time.sleep", lambda _s: None)
    retry_out = post_json_with_retries(
        "https://api.vapi.ai/call/phone",
        {"Content-Type": "application/json"},
        {"test": True},
        service_name="Vapi",
    )
    assert attempts["count"] == 3
    assert retry_out["id"] == "call_retry_ok"

    # 2. Seed two volunteers in NGO-A and NGO-B, inventory, and a delivery for vol-2
    _seed_volunteer("vol-2", phone="+919800000002")
    get_table("WinterConnect_Users_test").put_item(
        Item={
            "PK": "USER#vol-other",
            "SK": "META",
            "user_id": "vol-other",
            "role": "volunteer",
            "ngo_id": "NGO-B",
            "name": "Other Vol",
            "active": True,
        }
    )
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

    # 3. Call persistence + Vapi webhook status-update & end-of-call-report + ownership check
    actor = Actor(user_id="vol-2", email="v2@ngo.org", role="volunteer", ngo_id="NGO-A", name="Vol2", active=True)
    call_res = initiate_vapi_call(
        {"consent": True},
        actor=actor,
        http_post=lambda url, hdrs, body: {"id": "call_status_1", "status": "queued"},
    )
    assert call_res["call_status"] == "queued"

    # Bad secret rejected on Vapi webhook
    bad_hook = vapi_webhook_handler({"httpMethod": "POST", "headers": {}, "body": "{}"})
    assert bad_hook["statusCode"] == 403

    # status-update updates call status
    st_hook = vapi_webhook_handler(
        {
            "httpMethod": "POST",
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
            "body": json.dumps({"message": {"type": "status-update", "status": "in-progress", "call": {"id": "call_status_1"}}}),
        }
    )
    assert st_hook["statusCode"] == 200
    assert json.loads(st_hook["body"])["status"] == "in-progress"

    # end-of-call-report marks ended with duration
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

    # Owner volunteer can read call status; another volunteer gets 403
    owner_status = vapi_call_status_handler(_auth_event("vol-2", "volunteer") | {"pathParameters": {"id": "call_status_1"}})
    assert owner_status["statusCode"] == 200
    assert json.loads(owner_status["body"])["status"] == "ended"
    assert json.loads(owner_status["body"])["duration_seconds"] == 48

    other_status = vapi_call_status_handler(_auth_event("vol-other", "volunteer") | {"pathParameters": {"id": "call_status_1"}})
    assert other_status["statusCode"] == 403

    # 4. Read-only /assistant/deliveries/{id} & /assistant/inventory enforce volunteer authorization + NGO scoping
    ok_det = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries/{id}",
            "pathParameters": {"id": "DL-22"},
            "queryStringParameters": {"volunteer_id": "vol-2"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
        }
    )
    assert ok_det["statusCode"] == 200
    assert json.loads(ok_det["body"])["dropoff_location"] == "Yamuna Pushta"

    forbidden_det = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries/{id}",
            "pathParameters": {"id": "DL-22"},
            "queryStringParameters": {"volunteer_id": "vol-other"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
        }
    )
    assert forbidden_det["statusCode"] == 403

    scoped_inv = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/inventory",
            "queryStringParameters": {"volunteer_id": "vol-2", "category": "BLANKETS"},
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
        }
    )
    assert scoped_inv["statusCode"] == 200
    inv_items = json.loads(scoped_inv["body"])["items"]
    assert len(inv_items) == 1
    assert inv_items[0]["ngo_id"] == "NGO-A"

    # 5. Exportable Vapi assistant config has multi-language Deepgram + strictly GET tools
    cfg = get_vapi_assistant_config()
    assert cfg["transcriber"]["language"] == "multi"
    assert len(cfg["model"]["tools"]) >= 4
    assert all(tool["method"] == "GET" for tool in cfg["model"]["tools"])
