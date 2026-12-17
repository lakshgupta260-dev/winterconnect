"""Tests for Request Intake, S3 Presigned Upload, Public Tracking, and Bedrock AI Analysis."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from ai.analyzer import analyze_request
from relief_requests.handler import (
    analyse_request_handler,
    create_request_handler,
    get_tracking_handler,
    upload_url_handler,
)
from relief_requests.repository import get_request_meta
from relief_requests.service import register_request
from shared.db import get_table


def _auth_event(sub: str, role: str, ngo_id: str | None = None, body: dict | None = None, path_params: dict | None = None) -> dict:
    claims = {"sub": sub, "email": f"{sub}@ngo.org", "cognito:groups": [role]}
    if ngo_id:
        claims["custom:ngo_id"] = ngo_id
    return {
        "requestContext": {"authorizer": {"claims": claims}},
        "body": json.dumps(body or {}),
        "pathParameters": path_params or {},
    }


def _seed_user(user_id: str, role: str, ngo_id: str | None = "NGO-A") -> None:
    get_table("WinterConnect_Users_test").put_item(
        Item={
            "PK": f"USER#{user_id}",
            "SK": "META",
            "user_id": user_id,
            "role": role,
            "ngo_id": ngo_id,
            "name": user_id,
            "active": True,
        }
    )


def test_public_registration_without_contact_info_and_sequential_ids(aws_mock, monkeypatch):
    # Force deterministic fallback by mocking Bedrock client error
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "Model not enabled"}},
        "Converse",
    )
    monkeypatch.setattr("ai.analyzer.boto3.client", lambda *a, **kw: fake_bedrock)

    ev1 = {
        "body": json.dumps(
            {
                "location_text": "Kashmere Gate Night Shelter",
                "landmark": "Near Metro Gate 4",
                "category": "BLANKETS",
                "required_qty": 20,
                "people_affected": 20,
                "urgency_reported": "HIGH",
                "description": "We operate a shelter with 20 people. We urgently need blankets because temperatures are dropping.",
            }
        )
    }
    resp1 = create_request_handler(ev1)
    assert resp1["statusCode"] == 201
    data1 = json.loads(resp1["body"])
    assert data1["request_id"] == "WR-101"
    assert len(data1["tracking_code"]) == 6
    assert data1["status"] == "UNDER_REVIEW"  # Never auto-approved or auto-rejected
    assert data1["ai_analysis"]["status"] == "FALLBACK"
    assert data1["ai_analysis"]["suggested_urgency"] == "HIGH"

    # Second request gets WR-102
    resp2 = create_request_handler(ev1)
    assert resp2["statusCode"] == 201
    assert json.loads(resp2["body"])["request_id"] == "WR-102"

    stored = get_request_meta("WR-101")
    assert stored is not None
    assert stored["requester_name"] is None
    assert stored["contact_number"] is None
    assert stored["remaining_qty"] == 20


def test_bedrock_success_json_parsing_with_code_fences():
    mock_bedrock = MagicMock()
    mock_bedrock.converse.return_value = {
        "output": {
            "message": {
                "content": [
                    {
                        "text": '```json\n{"category": "BLANKETS", "extracted_qty": 20, "suggested_urgency": "HIGH", "summary": "Shelter requires 20 blankets for residents.", "reason": "Multiple people require immediate winter protection."}\n```'
                    }
                ]
            }
        }
    }

    result = analyze_request(
        description="We operate a shelter with 20 people. We urgently need blankets.",
        category_hint="BLANKETS",
        required_qty=20,
        people_affected=20,
        urgency_reported="HIGH",
        location_text="Kashmere Gate",
        bedrock_client=mock_bedrock,
    )
    assert result["status"] == "COMPLETED"
    assert result["category"] == "BLANKETS"
    assert result["extracted_qty"] == 20
    assert result["suggested_urgency"] == "HIGH"


def test_request_preserved_even_if_ai_pipeline_raises_unexpectedly(aws_mock, monkeypatch):
    def _boom(**_kwargs):
        raise RuntimeError("Unexpected AI crash")

    monkeypatch.setattr("relief_requests.service.analyze_request", _boom)

    res = register_request(
        {
            "location_text": "Old Delhi Railway Station",
            "category": "WARM_CLOTHES",
            "required_qty": 15,
            "people_affected": 15,
            "description": "Families sleeping outside need jackets.",
        }
    )
    assert res["request_id"] == "WR-101"
    assert res["status"] == "RECEIVED"
    assert res["ai_analysis"]["status"] == "FAILED"
    assert get_request_meta("WR-101") is not None


def test_ngo_and_volunteer_assisted_registration_rbac(aws_mock, monkeypatch):
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer.boto3.client", lambda *a, **kw: fake_bedrock)

    _seed_user("coord-1", "coordinator", "NGO-A")
    _seed_user("vol-1", "volunteer", "NGO-A")

    base_payload = {
        "location_text": "Yamuna Pushta",
        "category": "FOOD",
        "required_qty": 40,
        "people_affected": 40,
        "description": "Hot meals needed tonight.",
    }

    # Unauthenticated cannot submit VOLUNTEER_ASSISTED or NGO_ASSISTED
    unauth_resp = create_request_handler({"body": json.dumps({**base_payload, "source": "VOLUNTEER_ASSISTED"})})
    assert unauth_resp["statusCode"] == 401

    # Volunteer cannot submit NGO_ASSISTED
    vol_ngo_resp = create_request_handler(_auth_event("vol-1", "volunteer", "NGO-A", {**base_payload, "source": "NGO_ASSISTED"}))
    assert vol_ngo_resp["statusCode"] == 403

    # Volunteer succeeds with VOLUNTEER_ASSISTED
    vol_ok = create_request_handler(_auth_event("vol-1", "volunteer", "NGO-A", {**base_payload, "source": "VOLUNTEER_ASSISTED"}))
    assert vol_ok["statusCode"] == 201
    assert json.loads(vol_ok["body"])["source"] == "VOLUNTEER_ASSISTED"

    # Coordinator succeeds with NGO_ASSISTED and links assigned_ngo_id
    coord_ok = create_request_handler(_auth_event("coord-1", "coordinator", "NGO-A", {**base_payload, "source": "NGO_ASSISTED"}))
    assert coord_ok["statusCode"] == 201
    req_id = json.loads(coord_ok["body"])["request_id"]
    assert get_request_meta(req_id)["assigned_ngo_id"] == "NGO-A"


def test_presigned_upload_url_and_invalid_image_keys(aws_mock):
    ok_resp = upload_url_handler({"body": json.dumps({"content_type": "image/jpeg"})})
    assert ok_resp["statusCode"] == 200
    body = json.loads(ok_resp["body"])
    assert body["s3_key"].startswith("requests/")
    assert body["s3_key"].endswith(".jpg")
    assert "X-Amz-Signature" in body["upload_url"] or "Signature" in body["upload_url"] or "https://" in body["upload_url"]

    bad_type = upload_url_handler({"body": json.dumps({"content_type": "application/x-msdownload"})})
    assert bad_type["statusCode"] == 400

    bad_key_req = create_request_handler(
        {
            "body": json.dumps(
                {
                    "location_text": "Shelter 5",
                    "category": "BLANKETS",
                    "required_qty": 10,
                    "people_affected": 10,
                    "description": "Need blankets.",
                    "image_s3_keys": ["../secret.txt"],
                }
            )
        }
    )
    assert bad_key_req["statusCode"] == 400


def test_public_tracking_sanitization_and_verification(aws_mock, monkeypatch):
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer.boto3.client", lambda *a, **kw: fake_bedrock)

    created_resp = create_request_handler(
        {
            "body": json.dumps(
                {
                    "requester_name": "Ramesh",
                    "contact_number": "+919876543210",
                    "location_text": "Sarai Kale Khan",
                    "category": "TEMPORARY_SHELTER",
                    "required_qty": 5,
                    "people_affected": 12,
                    "description": "Need tents.",
                }
            )
        }
    )
    created_data = json.loads(created_resp["body"])
    req_id = created_data["request_id"]
    code = created_data["tracking_code"]

    # Seed a linked delivery with private volunteer info to ensure tracking does NOT leak it
    get_table("WinterConnect_Deliveries_test").put_item(
        Item={
            "PK": "DELIV#DL-1",
            "SK": "META",
            "delivery_id": "DL-1",
            "request_id": req_id,
            "volunteer_id": "vol-secret-99",
            "status": "DELIVERED",
            "quantity": 5,
            "recipient_confirmation_status": "UNCONFIRMED",
            "created_at": "2026-12-17T09:00:00+00:00",
            "updated_at": "2026-12-17T10:00:00+00:00",
        }
    )

    # Wrong or missing code rejected
    bad_track = get_tracking_handler({"pathParameters": {"id": req_id}, "queryStringParameters": {"code": "WRONG1"}})
    assert bad_track["statusCode"] == 403

    # Valid code returns sanitized tracking
    good_track = get_tracking_handler({"pathParameters": {"id": req_id}, "queryStringParameters": {"code": code}})
    assert good_track["statusCode"] == 200
    payload = json.loads(good_track["body"])
    assert payload["request_id"] == req_id
    assert "contact_number" not in payload
    assert "tracking_code_hash" not in payload
    assert payload["deliveries"][0]["recipient_confirmation_status"] == "UNCONFIRMED"
    assert "volunteer_id" not in payload["deliveries"][0]


def test_manual_reanalyse_requires_coordinator_and_ngo_access(aws_mock, monkeypatch):
    fake_bedrock = MagicMock()
    fake_bedrock.converse.return_value = {
        "output": {
            "message": {
                "content": [
                    {
                        "text": '{"category":"BLANKETS","extracted_qty":10,"suggested_urgency":"HIGH","summary":"10 blankets needed.","reason":"Cold weather."}'
                    }
                ]
            }
        }
    }
    monkeypatch.setattr("ai.analyzer.boto3.client", lambda *a, **kw: fake_bedrock)

    _seed_user("coord-a", "coordinator", "NGO-A")
    _seed_user("coord-b", "coordinator", "NGO-B")
    _seed_user("vol-a", "volunteer", "NGO-A")

    created_resp = create_request_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            {
                "source": "NGO_ASSISTED",
                "location_text": "Sector 12",
                "category": "BLANKETS",
                "required_qty": 10,
                "people_affected": 10,
                "description": "10 blankets needed.",
            },
        )
    )
    req_id = json.loads(created_resp["body"])["request_id"]

    # Volunteer denied
    assert analyse_request_handler(_auth_event("vol-a", "volunteer", "NGO-A", path_params={"id": req_id}))["statusCode"] == 403
    # Other NGO coordinator denied
    assert analyse_request_handler(_auth_event("coord-b", "coordinator", "NGO-B", path_params={"id": req_id}))["statusCode"] == 403
    # Owning NGO coordinator succeeds
    ok_res = analyse_request_handler(_auth_event("coord-a", "coordinator", "NGO-A", path_params={"id": req_id}))
    assert ok_res["statusCode"] == 200
    assert json.loads(ok_res["body"])["ai_analysis"]["status"] == "COMPLETED"
