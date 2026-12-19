"""End-to-end integration test exercising all side-by-side pipelines together."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock

from botocore.exceptions import ClientError

from allocation.handler import create_allocation_handler, recommend_allocation_handler
from deliveries.handler import (
    assign_volunteer_handler,
    confirm_receipt_handler,
    list_demand_changes_handler,
    list_ngo_deliveries_handler,
    list_ngo_volunteers_handler,
    transition_delivery_handler,
)
from integrations.handler import (
    assistant_readonly_handler,
    meta_webhook_handler,
)
from integrations.meta_whatsapp import handle_meta_webhook, start_whatsapp_connect
from shared.auth import Actor
from inventory.constants import verify_reconciliation_invariant
from inventory.handler import create_inventory_handler, list_movements_handler
from inventory.service import get_inventory_item
from relief_requests.handler import (
    create_request_handler,
    get_tracking_handler,
    review_request_status_handler,
)
from shared.db import get_table


def _auth(sub: str, role: str, ngo_id: str = "NGO-A", body: dict | None = None, path_params: dict | None = None, headers: dict | None = None) -> dict:
    return {
        "requestContext": {
            "authorizer": {"claims": {"sub": sub, "email": f"{sub}@ngo.org", "cognito:groups": [role]}}
        },
        "body": json.dumps(body or {}),
        "pathParameters": path_params or {},
        "headers": headers or {},
    }


def _sign_meta(secret: str, raw_body: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest()


def test_full_end_to_end_request_to_whatsapp_delivery_vapi_and_confirmation(aws_mock, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "e2e_meta_secret")
    monkeypatch.setenv("VAPI_SERVICE_SECRET", "e2e_vapi_secret")
    fake_bedrock = MagicMock()
    fake_bedrock.converse.return_value = {
        "output": {
            "message": {
                "content": [
                    {
                        "text": '{"category":"BLANKETS","extracted_qty":15,"suggested_urgency":"HIGH","summary":"Shelter needs 15 blankets.","reason":"Dropping night temperatures."}'
                    }
                ]
            }
        }
    }
    monkeypatch.setattr("ai.analyzer._get_bedrock_client", lambda: fake_bedrock)

    # Seed coordinator + volunteer
    for uid, role in (("coord-1", "coordinator"), ("vol-1", "volunteer")):
        get_table("WinterConnect_Users_test").put_item(
            Item={
                "PK": f"USER#{uid}",
                "SK": "META",
                "user_id": uid,
                "role": role,
                "ngo_id": "NGO-A",
                "role_user_sk": f"{role.upper()}#{uid}",
                "name": uid,
                "active": True,
                "availability": "AVAILABLE",
                "active_deliveries_count": 0,
                "max_concurrent_deliveries": 3,
            }
        )

    # 1. Volunteer connects & confirms WhatsApp via interactive link (no OTP)
    monkeypatch.setenv("META_ACCESS_TOKEN", "e2e_meta_token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "123456789")
    sent_wa = []
    vol_actor = Actor(user_id="vol-1", email="vol-1@ngo.org", role="volunteer", ngo_id="NGO-A", name="vol-1", active=True)
    start_res = start_whatsapp_connect(
        {"phone_number": "+919811112222"},
        actor=vol_actor,
        http_post=lambda url, hdrs, body: sent_wa.append(body) or {"messages": [{"id": "wamid.out.0"}]},
    )
    assert start_res["status"] == "MESSAGE_SENT"
    assert start_res["whatsapp_link_status"] == "PENDING"
    assert start_res["whatsapp_verified"] is False
    link_btn_id = sent_wa[0]["interactive"]["action"]["buttons"][0]["reply"]["id"]
    link_hook_body = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "messages": [
                                    {
                                        "id": "wamid.e2e.link",
                                        "from": "919811112222",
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
    link_res = handle_meta_webhook(
        link_hook_body,
        {"X-Hub-Signature-256": _sign_meta("e2e_meta_secret", link_hook_body)},
        http_post=lambda url, hdrs, body: sent_wa.append(body) or {"messages": [{"id": "wamid.out.1"}]},
    )
    assert link_res["processed"][0]["outcome"] == "ACCOUNT_LINKED"
    # Switch back to non-live credentials so subsequent handler calls stay 100% offline
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("META_PHONE_NUMBER_ID", raising=False)

    # 2. Coordinator creates warehouse inventory (25 blankets)
    inv_id = json.loads(
        create_inventory_handler(
            _auth("coord-1", "coordinator", body={"warehouse_id": "WH01", "warehouse_name": "Central Hub", "category": "BLANKETS", "initial_qty": 25})
        )["body"]
    )["inventory_id"]

    # 3. Public beneficiary registers request without contact info
    req_res = json.loads(
        create_request_handler(
            {"body": json.dumps({"location_text": "Seelampur Shelter", "category": "BLANKETS", "required_qty": 15, "people_affected": 15, "description": "Need 15 blankets."})}
        )["body"]
    )
    req_id, track_code = req_res["request_id"], req_res["tracking_code"]

    # 4. Coordinator approves request
    assert review_request_status_handler(_auth("coord-1", "coordinator", body={"decision": "APPROVE"}, path_params={"id": req_id}))["statusCode"] == 200

    # 5. Allocation recommendation + atomic reservation
    recs = json.loads(recommend_allocation_handler(_auth("coord-1", "coordinator", body={"request_id": req_id}))["body"])
    assert recs["recommendations"][0]["recommended_qty"] == 15
    alloc_id = json.loads(
        create_allocation_handler(_auth("coord-1", "coordinator", body={"request_id": req_id, "inventory_id": inv_id, "quantity": 15}))["body"]
    )["allocation"]["allocation_id"]

    # 6. Coordinator assigns volunteer
    asg = json.loads(assign_volunteer_handler(_auth("coord-1", "coordinator", body={"allocation_id": alloc_id, "volunteer_id": "vol-1"}))["body"])
    deliv_id = asg["delivery"]["delivery_id"]
    conf_code = asg["confirmation_code"]

    # 7. Volunteer uses Meta WhatsApp webhook to inspect DETAILS (read-only) and progresses delivery via API
    raw_det = json.dumps(
        {"entry": [{"changes": [{"value": {"messages": [{"id": "wamid.e2e.1", "from": "919811112222", "text": {"body": f"DETAILS {deliv_id}"}}]}}]}]}
    )
    hook_resp = meta_webhook_handler(
        {"httpMethod": "POST", "headers": {"X-Hub-Signature-256": _sign_meta("e2e_meta_secret", raw_det)}, "body": raw_det}
    )
    assert hook_resp["statusCode"] == 200
    assert json.loads(hook_resp["body"])["processed"][0]["outcome"] == "DETAILS_FETCHED"

    for next_status in ("PICKED_UP", "OUT_FOR_DELIVERY"):
        tr_resp = transition_delivery_handler(
            _auth("vol-1", "volunteer", body={"status": next_status}, path_params={"id": deliv_id})
        )
        assert tr_resp["statusCode"] == 200

    # 8. Vapi read-only assistant inspects live pending deliveries via trusted verified phone context
    vapi_pending = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "headers": {"X-Vapi-Secret": "e2e_vapi_secret", "X-Customer-Phone": "+919811112222"},
        }
    )
    assert vapi_pending["statusCode"] == 200
    assert json.loads(vapi_pending["body"])["deliveries"][0]["status"] == "OUT_FOR_DELIVERY"

    tr_deliv = transition_delivery_handler(
        _auth("vol-1", "volunteer", body={"status": "DELIVERED"}, path_params={"id": deliv_id})
    )
    assert tr_deliv["statusCode"] == 200

    # Completed DELIVERED deliveries are excluded from default pending deliveries list
    vapi_after_deliv = assistant_readonly_handler(
        {
            "httpMethod": "GET",
            "resource": "/assistant/deliveries",
            "headers": {"X-Vapi-Secret": "e2e_vapi_secret", "X-Customer-Phone": "+919811112222"},
        }
    )
    assert vapi_after_deliv["statusCode"] == 200
    assert json.loads(vapi_after_deliv["body"])["deliveries"] == []

    # 9. Recipient confirms receipt independently
    assert (
        confirm_receipt_handler(
            {"pathParameters": {"id": deliv_id}, "body": json.dumps({"method": "CONFIRMATION_CODE", "confirmation_code": conf_code})}
        )["statusCode"]
        == 200
    )

    # 10. Public tracking + ledger + reconciliation all match
    track = json.loads(get_tracking_handler({"pathParameters": {"id": req_id}, "queryStringParameters": {"code": track_code}})["body"])
    assert track["status"] == "DELIVERED"
    assert track["deliveries"][0]["recipient_confirmation_status"] == "CONFIRMED"

    movements = json.loads(list_movements_handler(_auth("coord-1", "coordinator", path_params={"id": inv_id}))["body"])
    # STOCK_INTAKE, RESERVATION, PICKUP, TRANSIT, DELIVERY
    assert movements["count"] == 5

    inv_final = get_inventory_item(inv_id)
    assert inv_final["qty_available"] == 10
    assert inv_final["qty_delivered"] == 15
    assert inv_final["qty_total"] == 25
    assert verify_reconciliation_invariant(inv_final)

    # 11. Coordinator listing endpoints (deliveries, volunteers, demand-changes)
    assert json.loads(list_ngo_deliveries_handler(_auth("coord-1", "coordinator"))["body"])["count"] == 1
    assert json.loads(list_ngo_volunteers_handler(_auth("coord-1", "coordinator"))["body"])["count"] == 1
    assert json.loads(list_demand_changes_handler(_auth("coord-1", "coordinator"))["body"])["count"] == 0
