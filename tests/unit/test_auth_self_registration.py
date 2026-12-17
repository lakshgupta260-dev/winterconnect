"""Unit tests for Volunteer & Coordinator registration, Admin approval, and RBAC guardrails."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from admin.handler import (
    analytics_handler,
    approve_coordinator_handler,
    create_user_handler,
    list_users_handler,
)
from auth.handler import complete_profile_handler, complete_self_registration, get_me_handler
from inventory.handler import list_inventory_handler
from relief_requests.handler import list_requests_handler, review_request_status_handler
from shared.db import get_table


def _seed_ngo(ngo_id: str = "NGO-DELHI-01", *, verified: bool = True) -> None:
    get_table("WinterConnect_NGOs_test").put_item(
        Item={"PK": f"NGO#{ngo_id}", "SK": "META", "ngo_id": ngo_id, "name": "Delhi Relief", "verified": verified}
    )


def _seed_admin(sub: str = "sub-admin") -> None:
    get_table("WinterConnect_Users_test").put_item(
        Item={"PK": f"USER#{sub}", "SK": "META", "user_id": sub, "role": "admin", "name": "Admin", "active": True}
    )


def _jwt_event(sub: str, email: str, body: dict | None = None, groups: list[str] | None = None, path_params: dict | None = None) -> dict:
    claims: dict = {"sub": sub, "email": email, "cognito:username": email, "name": "Test User"}
    if groups is not None:
        claims["cognito:groups"] = groups
    return {
        "requestContext": {"authorizer": {"claims": claims}},
        "body": json.dumps(body or {}),
        "pathParameters": path_params or {},
    }


def test_volunteer_registration_and_rbac(aws_mock, monkeypatch):
    _seed_ngo("NGO-DELHI-01")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "us-east-1_TestPool")
    fake_cognito = MagicMock()
    monkeypatch.setattr("auth.handler.boto3.client", lambda *_args, **_kwargs: fake_cognito)

    # Admin self-registration is blocked
    assert complete_profile_handler(
        _jwt_event("sub-1", "bad@ngo.org", {"role": "admin", "ngo_id": "NGO-DELHI-01"})
    )["statusCode"] == 403

    # Unregistered NGO is rejected
    assert complete_profile_handler(
        _jwt_event("sub-vol-1", "riya@ngo.org", {"role": "volunteer", "ngo_id": "NGO-FAKE"})
    )["statusCode"] == 404

    # Volunteer registration succeeds & grants volunteer group
    resp = complete_profile_handler(
        _jwt_event("sub-vol-1", "riya@ngo.org", {"role": "volunteer", "ngo_id": "NGO-DELHI-01", "name": "Riya"})
    )
    assert resp["statusCode"] == 201
    data = json.loads(resp["body"])
    assert data["role"] == "volunteer"
    assert data["approval_status"] == "APPROVED"
    assert data["active"] is True
    fake_cognito.admin_add_user_to_group.assert_called_once_with(
        UserPoolId="us-east-1_TestPool", Username="riya@ngo.org", GroupName="volunteer"
    )

    # Idempotent replay (200) & escalation attempt (409)
    assert complete_profile_handler(
        _jwt_event("sub-vol-1", "riya@ngo.org", {"role": "volunteer", "ngo_id": "NGO-DELHI-01"})
    )["statusCode"] == 200
    assert complete_profile_handler(
        _jwt_event("sub-vol-1", "riya@ngo.org", {"role": "coordinator", "ngo_id": "NGO-DELHI-01"})
    )["statusCode"] == 409

    # Volunteer can fetch /auth/me, but cannot access Coordinator or Admin APIs
    assert get_me_handler(_jwt_event("sub-vol-1", "riya@ngo.org", groups=["volunteer"]))["statusCode"] == 200
    assert analytics_handler(_jwt_event("sub-vol-1", "riya@ngo.org", groups=["volunteer"]))["statusCode"] == 403
    assert list_users_handler(_jwt_event("sub-vol-1", "riya@ngo.org", groups=["volunteer"]))["statusCode"] == 403
    assert create_user_handler(
        _jwt_event("sub-vol-1", "riya@ngo.org", {"email": "x@y.org", "name": "X", "role": "admin"}, groups=["volunteer"])
    )["statusCode"] == 403


def test_pending_coordinator_registration_blocked_until_admin_approval(aws_mock, monkeypatch):
    _seed_ngo("NGO-DELHI-01")
    _seed_admin("sub-admin")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "us-east-1_TestPool")
    fake_cognito = MagicMock()
    monkeypatch.setattr("auth.handler.boto3.client", lambda *_args, **_kwargs: fake_cognito)
    monkeypatch.setattr("admin.service.boto3.client", lambda *_args, **_kwargs: fake_cognito)

    # Coordinator registration creates PENDING_APPROVAL without assigning Cognito group
    resp = complete_profile_handler(
        _jwt_event(
            "sub-coord-pending",
            "coord.new@ngo.org",
            {"role": "coordinator", "ngo_id": "NGO-DELHI-01", "name": "Pending Coord"},
        )
    )
    assert resp["statusCode"] == 201
    data = json.loads(resp["body"])
    assert data["approval_status"] == "PENDING_APPROVAL"
    assert data["active"] is False
    assert data["cognito_provisioned"] is False
    assert data["message"] == "Your coordinator registration is awaiting Admin approval."
    fake_cognito.admin_add_user_to_group.assert_not_called()

    # Idempotent replay stays PENDING_APPROVAL
    replay = complete_profile_handler(
        _jwt_event(
            "sub-coord-pending",
            "coord.new@ngo.org",
            {"role": "coordinator", "ngo_id": "NGO-DELHI-01"},
        )
    )
    assert replay["statusCode"] == 200
    assert json.loads(replay["body"])["approval_status"] == "PENDING_APPROVAL"

    # Pending coordinator CANNOT access /auth/me or operational NGO APIs (even with spoofed group claim)
    for bad_groups in ([], ["coordinator"]):
        assert get_me_handler(_jwt_event("sub-coord-pending", "coord.new@ngo.org", groups=bad_groups))["statusCode"] == 403
        assert list_requests_handler(_jwt_event("sub-coord-pending", "coord.new@ngo.org", groups=bad_groups))["statusCode"] == 403
        assert list_inventory_handler(_jwt_event("sub-coord-pending", "coord.new@ngo.org", groups=bad_groups))["statusCode"] == 403
        assert review_request_status_handler(
            _jwt_event("sub-coord-pending", "coord.new@ngo.org", {"decision": "APPROVE"}, groups=bad_groups, path_params={"id": "WR-101"})
        )["statusCode"] == 403

    # Volunteer or non-admin CANNOT approve coordinator
    get_table("WinterConnect_Users_test").put_item(
        Item={"PK": "USER#sub-vol-x", "SK": "META", "user_id": "sub-vol-x", "role": "volunteer", "ngo_id": "NGO-DELHI-01", "active": True}
    )
    assert approve_coordinator_handler(
        _jwt_event("sub-vol-x", "v@ngo.org", {"decision": "APPROVE"}, groups=["volunteer"], path_params={"id": "sub-coord-pending"})
    )["statusCode"] == 403

    # Admin approves coordinator -> Cognito group added & profile activated
    app_resp = approve_coordinator_handler(
        _jwt_event("sub-admin", "admin@wc.org", {"decision": "APPROVE"}, groups=["admin"], path_params={"id": "sub-coord-pending"})
    )
    assert app_resp["statusCode"] == 200
    app_data = json.loads(app_resp["body"])
    assert app_data["approval_status"] == "APPROVED"
    assert app_data["active"] is True
    assert app_data["cognito_provisioned"] is True
    fake_cognito.admin_add_user_to_group.assert_called_once_with(
        UserPoolId="us-east-1_TestPool", Username="coord.new@ngo.org", GroupName="coordinator"
    )

    # Idempotent approval replay returns 200 with already_approved=True
    app_replay = approve_coordinator_handler(
        _jwt_event("sub-admin", "admin@wc.org", {"decision": "APPROVE"}, groups=["admin"], path_params={"id": "sub-coord-pending"})
    )
    assert app_replay["statusCode"] == 200
    assert json.loads(app_replay["body"])["already_approved"] is True

    # Approved coordinator can access /auth/me & operational APIs, but STILL cannot access Admin APIs
    me_resp = get_me_handler(_jwt_event("sub-coord-pending", "coord.new@ngo.org", groups=["coordinator"]))
    assert me_resp["statusCode"] == 200
    assert json.loads(me_resp["body"])["role"] == "coordinator"
    assert list_requests_handler(_jwt_event("sub-coord-pending", "coord.new@ngo.org", groups=["coordinator"]))["statusCode"] == 200
    assert analytics_handler(_jwt_event("sub-coord-pending", "coord.new@ngo.org", groups=["coordinator"]))["statusCode"] == 403
    assert approve_coordinator_handler(
        _jwt_event("sub-coord-pending", "coord.new@ngo.org", {"decision": "APPROVE"}, groups=["coordinator"], path_params={"id": "sub-coord-pending"})
    )["statusCode"] == 403


def test_self_registration_blocks_modifying_existing_admin(aws_mock):
    _seed_ngo("NGO-DELHI-01")
    _seed_admin("sub-adm")
    profile_err = None
    try:
        complete_self_registration(
            claims={"sub": "sub-adm", "email": "admin@wc.org", "cognito:groups": ["admin"]},
            payload={"role": "volunteer", "ngo_id": "NGO-DELHI-01"},
        )
    except Exception as exc:  # noqa: BLE001
        profile_err = exc
    assert profile_err is not None and profile_err.status_code == 403
