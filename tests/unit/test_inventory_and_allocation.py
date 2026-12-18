"""Tests for 6-Bucket Inventory, Movement Ledger, Explainable Allocation Engine & Concurrency."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from allocation.handler import (
    create_allocation_handler,
    list_allocations_handler,
    recommend_allocation_handler,
)
from integrations.handler import assistant_readonly_handler
from inventory.constants import verify_reconciliation_invariant
from inventory.handler import (
    adjust_inventory_handler,
    create_inventory_handler,
    list_inventory_handler,
    list_movements_handler,
)
from inventory.service import get_inventory_item
from relief_requests.handler import create_request_handler, review_request_status_handler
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


def _seed_user(
    user_id: str,
    role: str,
    ngo_id: str = "NGO-A",
    *,
    availability: str = "AVAILABLE",
    lat: float | None = None,
    lng: float | None = None,
) -> None:
    item = {
        "PK": f"USER#{user_id}",
        "SK": "META",
        "user_id": user_id,
        "role": role,
        "ngo_id": ngo_id,
        "role_user_sk": f"{role.upper()}#{user_id}",
        "name": f"Name {user_id}",
        "active": True,
        "availability": availability,
        "active_deliveries_count": 0,
        "max_concurrent_deliveries": 3,
    }
    if lat is not None and lng is not None:
        item["base_lat"] = str(lat)
        item["base_lng"] = str(lng)
    get_table("WinterConnect_Users_test").put_item(Item=item)


def _mock_bedrock_fallback(monkeypatch):
    fake_bedrock = MagicMock()
    fake_bedrock.converse.side_effect = ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse")
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)


def _create_approved_request(monkeypatch, *, qty: int = 30, lat: float = 28.6619, lng: float = 77.2465) -> str:
    _mock_bedrock_fallback(monkeypatch)
    r = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Yamuna Pushta Shelter",
                        "lat": lat,
                        "lng": lng,
                        "category": "BLANKETS",
                        "required_qty": qty,
                        "people_affected": qty,
                        "urgency_reported": "HIGH",
                        "description": f"Urgently need {qty} blankets.",
                    }
                )
            }
        )["body"]
    )
    req_id = r["request_id"]
    review_request_status_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"decision": "APPROVE", "reason": "Verified shelter"},
            path_params={"id": req_id},
        )
    )
    return req_id


def test_inventory_lifecycle_ledger_negative_guard_and_vapi_inventory(aws_mock, monkeypatch):
    monkeypatch.setenv("VAPI_SERVICE_SECRET", "vapi_sec")
    _seed_user("coord-a", "coordinator", "NGO-A")
    _seed_user("coord-b", "coordinator", "NGO-B")

    # Create warehouse inventory with initial 25 units
    c_resp = create_inventory_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={
                "warehouse_id": "WH01",
                "warehouse_name": "NGO Warehouse A",
                "category": "BLANKETS",
                "initial_qty": 25,
                "low_stock_threshold": 10,
                "lat": 28.6500,
                "lng": 77.2300,
            },
        )
    )
    assert c_resp["statusCode"] == 201
    inv_id = json.loads(c_resp["body"])["inventory_id"]

    # Adjust +15 stock
    adj_resp = adjust_inventory_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"delta_available": 15, "reason": "Donor batch received"},
            path_params={"id": inv_id},
            headers={"Idempotency-Key": "adj-op-1"},
        )
    )
    assert adj_resp["statusCode"] == 200
    assert json.loads(adj_resp["body"])["inventory"]["qty_available"] == 40

    # Idempotent replay does not double-add
    adj_replay = adjust_inventory_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"delta_available": 15, "reason": "Donor batch received"},
            path_params={"id": inv_id},
            headers={"Idempotency-Key": "adj-op-1"},
        )
    )
    assert adj_replay["statusCode"] == 200
    assert get_inventory_item(inv_id)["qty_available"] == 40

    # Cannot adjust below zero
    neg_resp = adjust_inventory_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"delta_available": -50, "reason": "Write-off"},
            path_params={"id": inv_id},
            headers={"Idempotency-Key": "adj-op-neg"},
        )
    )
    assert neg_resp["statusCode"] == 409

    # Cross-NGO coordinator blocked
    assert list_movements_handler(_auth_event("coord-b", "coordinator", "NGO-B", path_params={"id": inv_id}))["statusCode"] == 403

    # Movement ledger has 2 immutable entries (initial + adjustment)
    movs = json.loads(list_movements_handler(_auth_event("coord-a", "coordinator", "NGO-A", path_params={"id": inv_id}))["body"])
    assert movs["count"] == 2
    assert verify_reconciliation_invariant(get_inventory_item(inv_id))

    # Side-by-side Vapi read-only /assistant/inventory enforces trusted call context & NGO scoping
    get_table("WinterConnect_Users_test").put_item(
        Item={
            "PK": "USER#vol-a",
            "SK": "META",
            "user_id": "vol-a",
            "role": "volunteer",
            "ngo_id": "NGO-A",
            "name": "Vol A",
            "active": True,
            "whatsapp_number": "+919877777771",
            "whatsapp_verified": True,
        }
    )
    vapi_inv = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/inventory",
            "headers": {"X-Vapi-Secret": "vapi_sec", "X-Customer-Phone": "+919877777771"},
        }
    )
    assert vapi_inv["statusCode"] == 200
    assert json.loads(vapi_inv["body"])["items"][0]["qty_available"] == 40

    # List inventory scoped to NGO
    list_a = json.loads(list_inventory_handler(_auth_event("coord-a", "coordinator", "NGO-A"))["body"])
    list_b = json.loads(list_inventory_handler(_auth_event("coord-b", "coordinator", "NGO-B"))["body"])
    assert list_a["count"] == 1
    assert list_b["count"] == 0


def test_explainable_recommendation_partial_fulfilment_and_multi_allocation(aws_mock, monkeypatch):
    _seed_user("coord-a", "coordinator", "NGO-A")
    _seed_user("vol-04", "volunteer", "NGO-A", lat=28.6550, lng=77.2350)

    # Unapproved request cannot be recommended
    _mock_bedrock_fallback(monkeypatch)
    unapproved = json.loads(
        create_request_handler(
            {
                "body": json.dumps(
                    {
                        "location_text": "Pending Shelter",
                        "category": "BLANKETS",
                        "required_qty": 10,
                        "people_affected": 10,
                        "description": "Need blankets.",
                    }
                )
            }
        )["body"]
    )["request_id"]
    assert recommend_allocation_handler(
        _auth_event("coord-a", "coordinator", "NGO-A", body={"request_id": unapproved})
    )["statusCode"] == 409

    # Create two warehouses: WH01 (closer, 20 units) and WH02 (farther, 15 units)
    inv1 = json.loads(
        create_inventory_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={
                    "warehouse_id": "WH01",
                    "warehouse_name": "NGO Warehouse A",
                    "category": "BLANKETS",
                    "initial_qty": 20,
                    "lat": 28.6600,
                    "lng": 77.2450,
                },
            )
        )["body"]
    )["inventory_id"]
    inv2 = json.loads(
        create_inventory_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={
                    "warehouse_id": "WH02",
                    "warehouse_name": "NGO Warehouse B",
                    "category": "BLANKETS",
                    "initial_qty": 15,
                    "lat": 28.5500,
                    "lng": 77.1500,
                },
            )
        )["body"]
    )["inventory_id"]

    req_id = _create_approved_request(monkeypatch, qty=30)

    rec_resp = recommend_allocation_handler(
        _auth_event("coord-a", "coordinator", "NGO-A", body={"request_id": req_id})
    )
    assert rec_resp["statusCode"] == 200
    recs = json.loads(rec_resp["body"])["recommendations"]
    assert len(recs) == 2
    assert recs[0]["inventory_id"] == inv1
    assert recs[0]["recommended_qty"] == 20
    assert recs[0]["is_partial"] is True
    assert recs[0]["recommended_volunteer"]["volunteer_id"] == "vol-04"
    assert "NGO Warehouse A" in recs[0]["explanation"]
    # Engine must NOT reserve stock on its own
    assert get_inventory_item(inv1)["qty_available"] == 20

    # Approve partial allocation of 20 from WH01
    alloc1 = create_allocation_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"request_id": req_id, "inventory_id": inv1, "quantity": 20},
            headers={"Idempotency-Key": "alloc-op-1"},
        )
    )
    assert alloc1["statusCode"] == 201
    a1_data = json.loads(alloc1["body"])
    assert a1_data["request_status"] == "PARTIALLY_ALLOCATED"
    assert a1_data["request_remaining_qty"] == 10
    assert get_inventory_item(inv1)["qty_available"] == 0
    assert get_inventory_item(inv1)["qty_allocated"] == 20
    assert verify_reconciliation_invariant(get_inventory_item(inv1))

    # Override requires override_reason
    bad_override = create_allocation_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={"request_id": req_id, "inventory_id": inv2, "quantity": 10, "is_override": True},
            headers={"Idempotency-Key": "alloc-op-bad"},
        )
    )
    assert bad_override["statusCode"] == 400

    # Second allocation (with coordinator override) fulfils remaining 10 from WH02
    alloc2 = create_allocation_handler(
        _auth_event(
            "coord-a",
            "coordinator",
            "NGO-A",
            body={
                "request_id": req_id,
                "inventory_id": inv2,
                "quantity": 10,
                "is_override": True,
                "override_reason": "Splitting dispatch across WH02",
            },
            headers={"Idempotency-Key": "alloc-op-2"},
        )
    )
    assert alloc2["statusCode"] == 201
    a2_data = json.loads(alloc2["body"])
    assert a2_data["request_status"] == "ALLOCATED"
    assert a2_data["request_remaining_qty"] == 0

    # Both allocations linked to the single request
    listed = json.loads(
        list_allocations_handler(_auth_event("coord-a", "coordinator", "NGO-A", qs={"request_id": req_id}))["body"]
    )
    assert listed["count"] == 2


def test_concurrent_allocations_prevent_oversell(aws_mock, monkeypatch):
    _seed_user("coord-a", "coordinator", "NGO-A")
    inv_id = json.loads(
        create_inventory_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={
                    "warehouse_id": "WH-CONC",
                    "warehouse_name": "Shared Warehouse",
                    "category": "BLANKETS",
                    "initial_qty": 20,
                },
            )
        )["body"]
    )["inventory_id"]

    req1 = _create_approved_request(monkeypatch, qty=15)
    req2 = _create_approved_request(monkeypatch, qty=15)

    def _attempt(req_id: str, op_key: str) -> int:
        resp = create_allocation_handler(
            _auth_event(
                "coord-a",
                "coordinator",
                "NGO-A",
                body={"request_id": req_id, "inventory_id": inv_id, "quantity": 15},
                headers={"Idempotency-Key": op_key},
            )
        )
        return resp["statusCode"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_attempt, req1, "conc-1")
        f2 = pool.submit(_attempt, req2, "conc-2")
        statuses = sorted([f1.result(), f2.result()])

    # Exactly one succeeds (201) and the competing transaction fails safely (409)
    assert statuses == [201, 409]
    inv_after = get_inventory_item(inv_id)
    assert inv_after["qty_available"] == 5
    assert inv_after["qty_allocated"] == 15
    assert inv_after["qty_total"] == 20
    assert verify_reconciliation_invariant(inv_after)
