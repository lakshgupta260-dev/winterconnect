"""Tests for Admin RBAC, User/NGO Provisioning, Database-Driven Analytics & Audit Logs."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from admin.handler import (
    analytics_handler,
    audit_logs_handler,
    create_ngo_handler,
    create_user_handler,
    list_ngos_handler,
    list_users_handler,
    update_user_handler,
)
from admin.service import provision_user
from allocation.handler import create_allocation_handler
from deliveries.handler import assign_volunteer_handler, confirm_receipt_handler, transition_delivery_handler
from inventory.handler import create_inventory_handler
from relief_requests.handler import create_request_handler, review_request_status_handler
from shared.auth import Actor
from shared.db import get_table


def _auth(sub: str, role: str, ngo_id: str | None = None, body: dict | None = None, path_params: dict | None = None) -> dict:
    claims = {"sub": sub, "email": f"{sub}@wc.org", "cognito:groups": [role]}
    if ngo_id:
        claims["custom:ngo_id"] = ngo_id
    return {
        "requestContext": {"authorizer": {"claims": claims}},
        "body": json.dumps(body or {}),
        "pathParameters": path_params or {},
    }


def _seed_admin_and_staff():
    users = get_table("WinterConnect_Users_test")
    users.put_item(
        Item={"PK": "USER#admin-1", "SK": "META", "user_id": "admin-1", "role": "admin", "name": "Admin", "active": True}
    )
    users.put_item(
        Item={"PK": "USER#coord-1", "SK": "META", "user_id": "coord-1", "role": "coordinator", "ngo_id": "NGO-A", "role_user_sk": "COORDINATOR#coord-1", "name": "Coord", "active": True}
    )


def test_admin_rbac_blocks_non_admins(aws_mock):
    _seed_admin_and_staff()
    # Unauthenticated -> 401
    assert analytics_handler({})["statusCode"] == 401
    # Coordinator -> 403
    assert analytics_handler(_auth("coord-1", "coordinator", "NGO-A"))["statusCode"] == 403
    assert list_users_handler(_auth("coord-1", "coordinator", "NGO-A"))["statusCode"] == 403
    assert create_user_handler(_auth("coord-1", "coordinator", "NGO-A", body={"email": "x@y.org", "name": "X", "role": "admin"}))["statusCode"] == 403
    assert audit_logs_handler(_auth("coord-1", "coordinator", "NGO-A"))["statusCode"] == 403


def test_admin_user_ngo_provisioning_and_db_driven_analytics(aws_mock, monkeypatch):
    _seed_admin_and_staff()
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)

    # Register NGO & provision volunteer
    ngo_resp = create_ngo_handler(_auth("admin-1", "admin", body={"ngo_id": "NGO-A", "name": "WinterAid Delhi"}))
    assert ngo_resp["statusCode"] == 201
    assert json.loads(list_ngos_handler(_auth("admin-1", "admin"))["body"])["count"] == 1

    vol_resp = create_user_handler(
        _auth(
            "admin-1",
            "admin",
            body={"user_id": "vol-1", "email": "vol1@ngo.org", "name": "Vol One", "role": "volunteer", "ngo_id": "NGO-A"},
        )
    )
    assert vol_resp["statusCode"] == 201

    upd_resp = update_user_handler(
        _auth("admin-1", "admin", body={"availability": "AVAILABLE"}, path_params={"id": "vol-1"})
    )
    assert upd_resp["statusCode"] == 200

    # Create real DB operations: inventory 25, request 15 blankets (20 people affected), deliver & confirm
    inv_id = json.loads(
        create_inventory_handler(
            _auth("coord-1", "coordinator", "NGO-A", body={"warehouse_id": "WH01", "warehouse_name": "Hub 1", "category": "BLANKETS", "initial_qty": 25, "low_stock_threshold": 15})
        )["body"]
    )["inventory_id"]

    req_id = json.loads(
        create_request_handler(
            {"body": json.dumps({"location_text": "Shelter 1", "category": "BLANKETS", "required_qty": 15, "people_affected": 20, "urgency_reported": "HIGH", "description": "Need 15 blankets."})}
        )["body"]
    )["request_id"]
    review_request_status_handler(_auth("coord-1", "coordinator", "NGO-A", body={"decision": "APPROVE"}, path_params={"id": req_id}))
    alloc_id = json.loads(
        create_allocation_handler(_auth("coord-1", "coordinator", "NGO-A", body={"request_id": req_id, "inventory_id": inv_id, "quantity": 15}))["body"]
    )["allocation"]["allocation_id"]
    asg = json.loads(
        assign_volunteer_handler(_auth("coord-1", "coordinator", "NGO-A", body={"allocation_id": alloc_id, "volunteer_id": "vol-1"}))["body"]
    )
    deliv_id, conf_code = asg["delivery"]["delivery_id"], asg["confirmation_code"]

    for st in ("PICKED_UP", "OUT_FOR_DELIVERY", "DELIVERED"):
        transition_delivery_handler(_auth("vol-1", "volunteer", "NGO-A", body={"status": st}, path_params={"id": deliv_id}))
    confirm_receipt_handler({"pathParameters": {"id": deliv_id}, "body": json.dumps({"method": "CONFIRMATION_CODE", "confirmation_code": conf_code})})

    # Verify DB-driven analytics reflect exact numbers
    analytics = json.loads(analytics_handler(_auth("admin-1", "admin"))["body"])
    assert analytics["requests"]["total_requests"] == 1
    assert analytics["requests"]["delivered_requests"] == 1
    assert analytics["requests"]["high_priority_requests"] == 1
    assert analytics["inventory"]["total_supplies"] == 25
    assert analytics["inventory"]["available_supplies"] == 10
    assert analytics["inventory"]["delivered_supplies"] == 15
    assert analytics["inventory"]["low_stock_alerts"] == 1  # 10 <= threshold 15
    assert analytics["deliveries"]["completed_deliveries"] == 1
    assert analytics["deliveries"]["recipient_confirmations"] == 1
    assert analytics["impact"]["blankets_distributed"] == 15
    assert analytics["impact"]["people_assisted"] == 20

    # Verify audit logs recorded provisioning & NGO registration
    audits = json.loads(audit_logs_handler(_auth("admin-1", "admin"))["body"])
    assert audits["count"] >= 3


def test_provision_user_auto_syncs_cognito_when_pool_configured(aws_mock, monkeypatch):
    _seed_admin_and_staff()
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "us-east-1_testpool")
    fake_cognito = MagicMock()
    fake_cognito.admin_create_user.return_value = {
        "User": {"Attributes": [{"Name": "sub", "Value": "cog-sub-123"}]}
    }
    admin_actor = Actor(user_id="admin-1", email="admin@wc.org", role="admin", ngo_id=None, name="Admin", active=True)

    # Without explicit provision_cognito flag, defaults to True when COGNITO_USER_POOL_ID is set
    created = provision_user(
        {"email": "coord2@ngo.org", "name": "Coord Two", "role": "coordinator", "ngo_id": "NGO-A"},
        actor=admin_actor,
        cognito_client=fake_cognito,
    )
    assert created["user_id"] == "cog-sub-123"
    assert created["cognito_provisioned"] is True
    fake_cognito.admin_create_user.assert_called_once()
    fake_cognito.admin_add_user_to_group.assert_called_once_with(
        UserPoolId="us-east-1_testpool",
        Username="coord2@ngo.org",
        GroupName="coordinator",
    )

    # Explicit provision_cognito=False skips Cognito even when pool is configured
    local_only = provision_user(
        {
            "user_id": "vol-local-only",
            "email": "vollocal@ngo.org",
            "name": "Local Vol",
            "role": "volunteer",
            "ngo_id": "NGO-A",
            "provision_cognito": False,
        },
        actor=admin_actor,
        cognito_client=fake_cognito,
    )
    assert local_only["cognito_provisioned"] is False
    assert fake_cognito.admin_create_user.call_count == 1
