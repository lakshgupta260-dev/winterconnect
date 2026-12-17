"""Tests for Meta WhatsApp and Vapi Integration Pipelines."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from integrations.handler import (
    assistant_readonly_handler,
    meta_connect_start_handler,
    meta_connect_verify_handler,
    meta_webhook_handler,
    vapi_call_handler,
)
from integrations.meta_whatsapp import handle_meta_webhook
from integrations.vapi import initiate_vapi_call
from relief_requests.handler import create_request_handler
from shared.auth import Actor
from shared.db import get_table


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


def test_whatsapp_otp_verification_and_signed_webhook_flow(aws_mock, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "test_meta_app_secret")
    monkeypatch.setenv("META_VERIFY_TOKEN", "test_verify_token")

    _seed_volunteer("vol-1")

    # 1. Meta webhook GET challenge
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
    assert good_challenge["body"] == "9988"

    # 2. Volunteer connects & verifies WhatsApp number via OTP
    start_resp = meta_connect_start_handler(
        _auth_event("vol-1", "volunteer", body={"phone_number": "+919876543210"})
    )
    assert start_resp["statusCode"] == 200
    otp = json.loads(start_resp["body"])["dev_otp"]

    bad_otp = meta_connect_verify_handler(_auth_event("vol-1", "volunteer", body={"otp": "000000"}))
    assert bad_otp["statusCode"] == 403

    ok_verify = meta_connect_verify_handler(_auth_event("vol-1", "volunteer", body={"otp": otp}))
    assert ok_verify["statusCode"] == 200
    assert json.loads(ok_verify["body"])["whatsapp_verified"] is True

    # Seed one assigned delivery for vol-1
    get_table("WinterConnect_Deliveries_test").put_item(
        Item={
            "PK": "DELIV#DL-10",
            "SK": "META",
            "delivery_id": "DL-10",
            "request_id": "WR-101",
            "volunteer_id": "vol-1",
            "status": "ASSIGNED",
            "status_created_sk": "ASSIGNED#2026-12-17T00:00:00+00:00",
            "quantity": 10,
            "dropoff_location": "Kashmere Gate",
            "created_at": "2026-12-17T00:00:00+00:00",
        }
    )

    # 3. Invalid Meta webhook signature rejected
    webhook_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {"id": "wamid.1", "from": "919876543210", "text": {"body": "TASKS"}}
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    bad_sig_resp = meta_webhook_handler(
        {"httpMethod": "POST", "headers": {"X-Hub-Signature-256": "sha256=deadbeef"}, "body": webhook_payload}
    )
    assert bad_sig_resp["statusCode"] == 403

    # 4. Valid signature lists tasks for verified volunteer
    sig = _sign_meta("test_meta_app_secret", webhook_payload)
    ok_hook = meta_webhook_handler(
        {"httpMethod": "POST", "headers": {"X-Hub-Signature-256": sig}, "body": webhook_payload}
    )
    assert ok_hook["statusCode"] == 200
    proc = json.loads(ok_hook["body"])["processed"]
    assert proc[0]["outcome"] == "TASKS_LISTED"
    assert len(proc[0]["tasks"]) == 1

    # 5. Duplicate webhook event ID ignored
    dup_hook = meta_webhook_handler(
        {"httpMethod": "POST", "headers": {"X-Hub-Signature-256": sig}, "body": webhook_payload}
    )
    assert json.loads(dup_hook["body"])["processed"][0]["outcome"] == "DUPLICATE_IGNORED"

    # 6. Unregistered number receives NO operational data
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
    unreg_resp = meta_webhook_handler(
        {"httpMethod": "POST", "headers": {"X-Hub-Signature-256": unreg_sig}, "body": unreg_payload}
    )
    assert json.loads(unreg_resp["body"])["processed"][0]["outcome"] == "UNREGISTERED_REJECTED"

    # 7. When live Meta credentials are set, webhook sends formatted outbound WhatsApp reply
    monkeypatch.setenv("META_ACCESS_TOKEN", "live_meta_token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "123456789")
    sent_messages = []
    menu_payload = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {"id": "wamid.3", "from": "919876543210", "text": {"body": "TASKS"}}
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    )
    menu_sig = _sign_meta("test_meta_app_secret", menu_payload)
    live_res = handle_meta_webhook(
        menu_payload,
        {"X-Hub-Signature-256": menu_sig},
        http_post=lambda url, hdrs, body: sent_messages.append((url, body)) or {"messages": [{"id": "out.1"}]},
    )
    assert live_res["processed"][0]["reply_delivery_mode"] == "LIVE"
    assert len(sent_messages) == 1
    assert sent_messages[0][1]["to"] == "919876543210"
    assert "DL-10" in sent_messages[0][1]["text"]["body"]


def test_vapi_outbound_call_validation_and_readonly_assistant(aws_mock, monkeypatch):
    monkeypatch.setenv("VAPI_SERVICE_SECRET", "vapi_secret_123")
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)

    _seed_volunteer("vol-2", phone="+919800000001")

    # Requires explicit consent
    no_consent = vapi_call_handler(_auth_event("vol-2", "volunteer", body={"consent": False}))
    assert no_consent["statusCode"] == 400

    # Without live Vapi credentials, clearly reports MOCKED_NO_CREDENTIALS (never claims real call placed)
    no_creds = vapi_call_handler(_auth_event("vol-2", "volunteer", body={"consent": True, "language": "hinglish"}))
    assert no_creds["statusCode"] == 200
    assert json.loads(no_creds["body"])["called"] is False
    assert json.loads(no_creds["body"])["mode"] == "MOCKED_NO_CREDENTIALS"

    # With credentials + mock HTTP client, initiates outbound call
    monkeypatch.setenv("VAPI_API_KEY", "vapi_key")
    monkeypatch.setenv("VAPI_ASSISTANT_ID", "asst_1")
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "ph_1")
    actor = Actor(user_id="vol-2", email="v2@ngo.org", role="volunteer", ngo_id="NGO-A", name="Vol2", active=True)
    call_res = initiate_vapi_call(
        {"consent": True, "language": "hi"},
        actor=actor,
        http_post=lambda url, hdrs, body: {"id": "call_mock_1"},
    )
    assert call_res["called"] is True
    assert call_res["call_id"] == "call_mock_1"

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

    # Read-only summary and request status succeed
    summary_resp = assistant_readonly_handler(
        {"httpMethod": "GET", "resource": "/assistant/summary", "headers": {"X-Vapi-Secret": "vapi_secret_123"}}
    )
    assert summary_resp["statusCode"] == 200
    assert json.loads(summary_resp["body"])["read_only"] is True

    req_resp = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/requests/{id}",
            "pathParameters": {"id": req_id},
            "headers": {"X-Vapi-Secret": "vapi_secret_123"},
        }
    )
    assert req_resp["statusCode"] == 200
    assert json.loads(req_resp["body"])["request_id"] == req_id
