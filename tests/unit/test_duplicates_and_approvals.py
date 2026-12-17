"""Tests for Duplicate Detection and NGO Coordinator Verification/Approval Workflow."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from relief_requests.handler import (
    create_request_handler,
    get_duplicate_candidates_handler,
    get_request_handler,
    list_requests_handler,
    review_duplicate_candidate_handler,
    review_request_status_handler,
)
from shared.db import get_table


def _auth_event(
    sub: str,
    role: str,
    ngo_id: str | None = None,
    body: dict | None = None,
    path_params: dict | None = None,
    qs: dict | None = None,
) -> dict:
    claims = {"sub": sub, "email": f"{sub}@ngo.org", "cognito:groups": [role]}
    if ngo_id:
        claims["custom:ngo_id"] = ngo_id
    return {
        "requestContext": {"authorizer": {"claims": claims}},
        "body": json.dumps(body or {}),
        "pathParameters": path_params or {},
        "queryStringParameters": qs or {},
    }


def _seed_user(user_id: str, role: str, ngo_id: str | None = "NGO-A") -> None:
    get_table("WinterConnect_Users_test").put_item(
        Item={
            "PK": f"USER#{user_id}",
            "SK": "META",
            "user_id": user_id,
            "role": role,
            "ngo_id": ngo_id,
            "name": f"User {user_id}",
            "active": True,
        }
    )


def _mock_bedrock_fallback(monkeypatch):
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)


def test_duplicate_detection_flags_warning_without_auto_rejecting(aws_mock, monkeypatch):
    _mock_bedrock_fallback(monkeypatch)
    _seed_user("coord-a", "coordinator", "NGO-A")

    base = {
        "location_text": "Kashmere Gate Night Shelter",
        "landmark": "Gate 2",
        "lat": 28.6675,
        "lng": 77.2282,
        "category": "BLANKETS",
        "required_qty": 25,
        "people_affected": 25,
        "urgency_reported": "HIGH",
        "description": "Night shelter residents need heavy woollen blankets tonight.",
    }
    r1 = json.loads(create_request_handler({"body": json.dumps(base)})["body"])
    assert r1["request_id"] == "WR-101"
    assert r1["duplicate_warning"] is False

    # Similar nearby request within 48h -> flagged as duplicate candidate, still UNDER_REVIEW
    similar = {**base, "required_qty": 24, "lat": 28.6680, "lng": 77.2285}
    r2 = json.loads(create_request_handler({"body": json.dumps(similar)})["body"])
    assert r2["request_id"] == "WR-102"
    assert r2["duplicate_warning"] is True
    assert r2["duplicate_count"] == 1
    assert r2["status"] == "UNDER_REVIEW"  # Never auto-rejected!

    # Coordinator inspects and marks as LEGITIMATE_SEPARATE (same shelter, second wing)
    cand_resp = get_duplicate_candidates_handler(
        _auth_event("coord-a", "coordinator", "NGO-A", path_params={"id": "WR-102"})
    )
    assert cand_resp["statusCode"] == 200
    cands = json.loads(cand_resp["body"])["candidates"]
    assert len(cands) == 1
    assert cands[0]["candidate_request_id"] == "WR-101"

    review_resp = review_duplicate_candidate_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"outcome": "LEGITIMATE_SEPARATE", "note": "Second shelter wing confirmed"},
            path_params={"id": "WR-102", "candidate_id": "WR-101"},
        )
    )
    assert review_resp["statusCode"] == 200
    assert json.loads(review_resp["body"])["review_outcome"] == "LEGITIMATE_SEPARATE"


def test_ngo_approval_rejection_priority_and_audit_history(aws_mock, monkeypatch):
    _mock_bedrock_fallback(monkeypatch)
    _seed_user("coord-a", "coordinator", "NGO-A")
    _seed_user("coord-b", "coordinator", "NGO-B")

    req1 = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "ISBT Shelter",
                        "category": "BLANKETS",
                        "required_qty": 30,
                        "people_affected": 30,
                        "urgency_reported": "MEDIUM",
                        "description": "Need 30 blankets.",
                    }
                )
            }
        )["body"]
    )["request_id"]

    # Request info -> adjust priority -> approve
    info_resp = review_request_status_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "REQUEST_INFO", "reason": "Confirm exact shelter gate number."},
            path_params={"id": req1},
        )
    )
    assert info_resp["statusCode"] == 200
    assert json.loads(info_resp["body"])["request"]["status"] == "INFO_REQUESTED"

    # Cross-NGO coordinator cannot modify NGO-A's claimed request
    cross_resp = review_request_status_handler(
        _auth_event(
            "coord-b",
            "coordinator",
            "NGO-B",
            body={"decision": "APPROVE"},
            path_params={"id": req1},
        )
    )
    assert cross_resp["statusCode"] == 403

    pri_resp = review_request_status_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "ADJUST_PRIORITY", "priority": "CRITICAL", "reason": "Temp dropped below 4C"},
            path_params={"id": req1},
        )
    )
    assert pri_resp["statusCode"] == 200
    pri_data = json.loads(pri_resp["body"])
    assert pri_data["request"]["priority"] == "CRITICAL"
    assert pri_data["audit_entry"]["previous_priority"] == "MEDIUM"
    assert pri_data["audit_entry"]["new_priority"] == "CRITICAL"

    approve_resp = review_request_status_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "APPROVE", "reason": "Verified with shelter warden"},
            path_params={"id": req1},
        )
    )
    assert approve_resp["statusCode"] == 200
    assert json.loads(approve_resp["body"])["request"]["status"] == "APPROVED"

    # Full detail shows 3 audit entries and hides tracking_code_hash
    detail = json.loads(
        get_request_handler(_auth_event("coord-a", "coordinator", "NGO-A", path_params={"id": req1}))["body"]
    )
    assert "tracking_code_hash" not in detail["request"]
    assert len(detail["audit_history"]) == 3

    # Coordinator B list does not expose NGO-A's claimed request
    list_b = json.loads(list_requests_handler(_auth_event("coord-b", "coordinator", "NGO-B"))["body"])
    assert all(it["request_id"] != req1 for it in list_b["items"])

    # Rejection requires a reason
    req2 = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Nizamuddin",
                        "category": "FOOD",
                        "required_qty": 10,
                        "people_affected": 10,
                        "description": "Need meals.",
                    }
                )
            }
        )["body"]
    )["request_id"]
    bad_reject = review_request_status_handler(
        _auth_event("coord-a", "coordinator", "NGO-A", body={"decision": "REJECT"}, path_params={"id": req2})
    )
    assert bad_reject["statusCode"] == 400
    ok_reject = review_request_status_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "REJECT", "reason": "Duplicate test entry confirmed by caller"},
            path_params={"id": req2},
        )
    )
    assert ok_reject["statusCode"] == 200
    assert json.loads(ok_reject["body"])["request"]["status"] == "REJECTED"
