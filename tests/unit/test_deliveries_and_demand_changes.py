"""Tests for Volunteer Assignment, Delivery Lifecycle, Recipient Confirmation, Demand Changes, Returns & Transfers."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from allocation.handler import create_allocation_handler
from deliveries.handler import (
    approve_demand_change_handler,
    assign_volunteer_handler,
    confirm_receipt_handler,
    get_delivery_handler,
    list_my_deliveries_handler,
    proof_url_handler,
    report_demand_change_handler,
    return_delivery_handler,
    transfer_delivery_handler,
    transition_delivery_handler,
)
from deliveries.service import get_delivery
from inventory.constants import verify_reconciliation_invariant
from inventory.handler import create_inventory_handler
from inventory.service import get_inventory_item
from relief_requests.handler import (
    create_request_handler,
    get_tracking_handler,
    review_request_status_handler,
)
from relief_requests.repository import get_request_meta
from shared.db import get_table


def _auth_event(
    sub: str,
    role: str,
    ngo_id: str | None = None,
    body: dict | None = None,
    path_params: dict | None = None,
    qs: dict | None = None,
    headers: dict | None = None,
) -> dict:
    claims = {"sub": sub, "email": f"{sub}@ngo.org", "cognito:groups": [role]}
    if ngo_id:
        claims["custom:ngo_id"] = ngo_id
    return {
        "requestContext": {"authorizer": {"claims": claims}},
        "body": json.dumps(body or {}),
        "pathParameters": path_params or {},
        "queryStringParameters": qs or {},
        "headers": headers or {},
    }


def _seed_user(user_id: str, role: str, ngo_id: str = "NGO-A") -> None:
    get_table("WinterConnect_Users_test").put_item(
        Item={
            "PK": f"USER#{user_id}",
            "SK": "META",
            "user_id": user_id,
            "role": role,
            "ngo_id": ngo_id,
            "role_user_sk": f"{role.upper()}#{user_id}",
            "name": f"Name {user_id}",
            "active": True,
            "availability": "AVAILABLE",
            "active_deliveries_count": 0,
            "max_concurrent_deliveries": 3,
        }
    )


def _mock_bedrock_fallback(monkeypatch):
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)


def _setup_request_and_allocation(monkeypatch, *, qty: int = 20, stock: int = 30) -> tuple[str, str, str, str]:
    _mock_bedrock_fallback(monkeypatch)
    _seed_user("coord-a", "coordinator", "NGO-A")
    _seed_user("vol-1", "volunteer", "NGO-A")
    _seed_user("vol-2", "volunteer", "NGO-A")

    inv_id = json.loads(
        create_inventory_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={
                    "warehouse_id": "WH01",
                    "warehouse_name": "Warehouse A",
                    "category": "BLANKETS",
                    "initial_qty": stock,
                },
            )
        )["body"]
    )["inventory_id"]

    req_res = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Kashmere Gate Shelter",
                        "category": "BLANKETS",
                        "required_qty": qty,
                        "people_affected": qty,
                        "description": f"Need {qty} blankets.",
                    }
                )
            }
        )["body"]
    )
    req_id = req_res["request_id"]
    tracking_code = req_res["tracking_code"]

    review_request_status_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "APPROVE", "reason": "Approved"},
            path_params={"id": req_id},
        )
    )
    alloc_res = json.loads(
        create_allocation_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={"request_id": req_id, "inventory_id": inv_id, "quantity": qty},
            )
        )["body"]
    )
    alloc_id = alloc_res["allocation"]["allocation_id"]
    return req_id, tracking_code, inv_id, alloc_id


def test_delivery_lifecycle_guardrails_proof_and_recipient_confirmation(aws_mock, monkeypatch):
    req_id, track_code, inv_id, alloc_id = _setup_request_and_allocation(monkeypatch, qty=20, stock=30)

    # Assign vol-1
    assign_resp = assign_volunteer_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"allocation_id": alloc_id, "volunteer_id": "vol-1"},
            headers={"Idempotency-Key": "asg-1"},
        )
    )
    assert assign_resp["statusCode"] == 201
    asg_data = json.loads(assign_resp["body"])
    deliv_id = asg_data["delivery"]["delivery_id"]
    conf_code = asg_data["confirmation_code"]

    # Vol-2 cannot view or modify Vol-1's delivery
    assert get_delivery_handler(_auth_event("vol-2", "volunteer", "NGO-A", path_params={"id": deliv_id}))["statusCode"] == 403
    assert (
        transition_delivery_handler(
            _auth_event("vol-2", "volunteer", "NGO-A", body={"status": "PICKED_UP"}, path_params={"id": deliv_id})
        )["statusCode"]
        == 403
    )

    # Cannot jump directly ASSIGNED -> DELIVERED
    assert (
        transition_delivery_handler(
            _auth_event("vol-1", "volunteer", "NGO-A", body={"status": "DELIVERED"}, path_params={"id": deliv_id})
        )["statusCode"]
        == 409
    )

    # Cannot confirm receipt before DELIVERED
    assert (
        confirm_receipt_handler(
            {"pathParameters": {"id": deliv_id}, "body": json.dumps({"method": "CONFIRMATION_CODE", "confirmation_code": conf_code})}
        )["statusCode"]
        == 409
    )

    # Vol-1 sees task in /volunteers/me/deliveries (without confirmation_code_hash)
    my_list = json.loads(list_my_deliveries_handler(_auth_event("vol-1", "volunteer", "NGO-A"))["body"])
    assert my_list["count"] == 1
    assert "confirmation_code_hash" not in my_list["items"][0]

    # Proof URL generation
    proof_resp = proof_url_handler(
        _auth_event("vol-1", "volunteer", "NGO-A", body={"content_type": "image/jpeg"}, path_params={"id": deliv_id})
    )
    assert proof_resp["statusCode"] == 200
    proof_key = json.loads(proof_resp["body"])["s3_key"]

    # ASSIGNED -> PICKED_UP -> OUT_FOR_DELIVERY -> DELIVERED
    for idx, st in enumerate(("PICKED_UP", "OUT_FOR_DELIVERY", "DELIVERED"), start=1):
        body = {"status": st}
        if st == "DELIVERED":
            body["proof_s3_keys"] = [proof_key]
        t_resp = transition_delivery_handler(
            _auth_event(
                "vol-1",
                "volunteer",
                "NGO-A",
                body=body,
                path_params={"id": deliv_id},
                headers={"Idempotency-Key": f"tr-{idx}"},
            )
        )
        assert t_resp["statusCode"] == 200

    # Delivered by volunteer, but recipient confirmation MUST remain UNCONFIRMED!
    deliv_after = get_delivery(deliv_id)
    assert deliv_after["status"] == "DELIVERED"
    assert deliv_after["recipient_confirmation_status"] == "UNCONFIRMED"
    assert deliv_after["proof_s3_keys"] == [proof_key]

    # Cannot complete delivery a second time
    assert (
        transition_delivery_handler(
            _auth_event("vol-1", "volunteer", "NGO-A", body={"status": "DELIVERED"}, path_params={"id": deliv_id})
        )["statusCode"]
        == 409
    )

    # Wrong confirmation code rejected
    assert (
        confirm_receipt_handler(
            {"pathParameters": {"id": deliv_id}, "body": json.dumps({"method": "CONFIRMATION_CODE", "confirmation_code": "BAD000"})}
        )["statusCode"]
        == 403
    )

    # Public recipient confirms with valid confirmation_code
    conf_ok = confirm_receipt_handler(
        {
            "pathParameters": {"id": deliv_id},
            "body": json.dumps({"method": "CONFIRMATION_CODE", "confirmation_code": conf_code, "confirmed_by_name": "Shelter Warden"}),
            "headers": {"Idempotency-Key": "conf-1"},
        }
    )
    assert conf_ok["statusCode"] == 200
    assert json.loads(conf_ok["body"])["recipient_confirmation_status"] == "CONFIRMED"

    # Public tracking reflects DELIVERED & CONFIRMED
    track = json.loads(get_tracking_handler({"pathParameters": {"id": req_id}, "queryStringParameters": {"code": track_code}})["body"])
    assert track["status"] == "DELIVERED"
    assert track["deliveries"][0]["recipient_confirmation_status"] == "CONFIRMED"

    inv_final = get_inventory_item(inv_id)
    assert inv_final["qty_available"] == 10
    assert inv_final["qty_delivered"] == 20
    assert verify_reconciliation_invariant(inv_final)


def test_demand_change_after_pickup_and_physical_return_restoration(aws_mock, monkeypatch):
    req_id, _code, inv_id, alloc_id = _setup_request_and_allocation(monkeypatch, qty=20, stock=20)
    deliv_id = json.loads(
        assign_volunteer_handler(
            _auth_event("coord-a", "coordinator", "NGO-A", body={"allocation_id": alloc_id, "volunteer_id": "vol-1"})
        )["body"]
    )["delivery"]["delivery_id"]

    # Volunteer picks up the 20 blankets
    assert (
        transition_delivery_handler(
            _auth_event("vol-1", "volunteer", "NGO-A", body={"status": "PICKED_UP"}, path_params={"id": deliv_id})
        )["statusCode"]
        == 200
    )

    # Shelter reports demand dropped from 20 -> 0 (or excess)
    dc_resp = report_demand_change_handler(
        _auth_event(
            "vol-1",
            "volunteer",
            "NGO-A",
            body={"new_required_qty": 0, "reason": "Residents relocated to municipal hall"},
            path_params={"id": deliv_id},
        )
    )
    assert dc_resp["statusCode"] == 201
    dc_id = json.loads(dc_resp["body"])["demand_change_id"]

    # Coordinator approves demand change -> routes to RETURN_PENDING, NEVER auto-restores qty_available!
    app_resp = approve_demand_change_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "APPROVE", "resolution_path": "RETURN_REQUIRED"},
            path_params={"id": dc_id},
        )
    )
    assert app_resp["statusCode"] == 200
    inv_mid = get_inventory_item(inv_id)
    assert inv_mid["qty_available"] == 0
    assert inv_mid["qty_return_pending"] == 20
    assert verify_reconciliation_invariant(inv_mid)

    # Volunteer CANNOT confirm physical return receipt themselves
    vol_ret = return_delivery_handler(
        _auth_event(
            "vol-1",
            "volunteer",
            "NGO-A",
            body={"action": "CONFIRM_RECEIPT"},
            path_params={"id": deliv_id},
        )
    )
    assert vol_ret["statusCode"] == 403

    # Coordinator confirms physical receipt -> qty_available restored to 20
    coord_ret = return_delivery_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"action": "CONFIRM_RECEIPT", "reason": "20 blankets checked back into Warehouse A"},
            path_params={"id": deliv_id},
        )
    )
    assert coord_ret["statusCode"] == 200
    inv_after = get_inventory_item(inv_id)
    assert inv_after["qty_return_pending"] == 0
    assert inv_after["qty_available"] == 20
    assert inv_after["qty_total"] == 20
    assert verify_reconciliation_invariant(inv_after)


def test_demand_change_before_pickup_and_resource_transfer_no_double_count(aws_mock, monkeypatch):
    req_id, _code, inv_id, alloc_id = _setup_request_and_allocation(monkeypatch, qty=20, stock=20)
    deliv_id = json.loads(
        assign_volunteer_handler(
            _auth_event("coord-a", "coordinator", "NGO-A", body={"allocation_id": alloc_id, "volunteer_id": "vol-1"})
        )["body"]
    )["delivery"]["delivery_id"]

    # Case A: Demand change BEFORE pickup (still ASSIGNED) safely adjusts undelivered stock
    dc1 = json.loads(
        report_demand_change_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={"new_required_qty": 12, "reason": "Updated headcount before dispatch"},
                path_params={"id": deliv_id},
            )
        )["body"]
    )["demand_change_id"]
    app1 = json.loads(
        approve_demand_change_handler(
            _auth_event("coord-a", "coordinator", "NGO-A", body={"decision": "APPROVE"}, path_params={"id": dc1})
        )["body"]
    )
    assert app1["resolution_path"] == "ADJUST_UNDELIVERED"
    assert app1["released_undelivered_qty"] == 8
    assert get_inventory_item(inv_id)["qty_available"] == 8
    assert get_inventory_item(inv_id)["qty_allocated"] == 12

    # Case B: Volunteer picks up remaining 12, then coordinator transfers them to a second approved request
    transition_delivery_handler(
        _auth_event("vol-1", "volunteer", "NGO-A", body={"status": "PICKED_UP"}, path_params={"id": deliv_id})
    )
    req2_id = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Mayur Vihar Camp",
                        "category": "BLANKETS",
                        "required_qty": 12,
                        "people_affected": 12,
                        "description": "Emergency blankets needed.",
                    }
                )
            }
        )["body"]
    )["request_id"]
    review_request_status_handler(
        _auth_event("coord-a", "coordinator", "NGO-A", body={"decision": "APPROVE", "reason": "Verified"}, path_params={"id": req2_id})
    )

    xfer_resp = transfer_delivery_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"target_request_id": req2_id, "reason": "Re-routing surplus blankets in transit"},
            path_params={"id": deliv_id},
            headers={"Idempotency-Key": "xfer-1"},
        )
    )
    assert xfer_resp["statusCode"] == 200
    inv_after = get_inventory_item(inv_id)
    # Zero double-counting: total remains strictly 20 (8 available + 12 allocated to req2)
    assert inv_after["qty_available"] == 8
    assert inv_after["qty_allocated"] == 12
    assert inv_after["qty_picked_up"] == 0
    assert inv_after["qty_total"] == 20
    assert verify_reconciliation_invariant(inv_after)
    assert get_request_meta(req2_id)["status"] == "ALLOCATED"
