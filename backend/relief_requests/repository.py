"""DynamoDB repository operations for WinterConnect requests."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from relief_requests.constants import PRIORITY_RANK
from shared.config import settings
from shared.db import from_decimal, get_table, to_decimal, utc_now_iso


def hash_tracking_code(tracking_code: str) -> str:
    return hashlib.sha256(tracking_code.strip().upper().encode("utf-8")).hexdigest()


def generate_tracking_code() -> str:
    """Generate a human-friendly 6-character uppercase tracking verification code."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def next_request_id() -> str:
    """Atomically increment the request sequence counter to produce WR-101, WR-102, etc."""
    table = get_table(settings.system_control_table)
    resp = table.update_item(
        Key={"PK": "COUNTER#REQUEST_SEQ", "SK": "META"},
        UpdateExpression="SET seq = if_not_exists(seq, :start) + :inc, updated_at = :ts",
        ExpressionAttributeValues={
            ":start": 100,
            ":inc": 1,
            ":ts": utc_now_iso(),
        },
        ReturnValues="UPDATED_NEW",
    )
    seq_val = int(resp["Attributes"]["seq"])
    return f"WR-{seq_val}"


def create_request_item(
    *,
    request_id: str,
    tracking_code_hash: str,
    source: str,
    created_by_user_id: str | None,
    requester_name: str | None,
    contact_number: str | None,
    location_text: str,
    landmark: str | None,
    lat: float | None,
    lng: float | None,
    category: str,
    required_qty: int,
    people_affected: int,
    urgency_reported: str,
    description: str,
    image_s3_keys: list[str],
    assigned_ngo_id: str | None = None,
) -> dict[str, Any]:
    """Persist a new Request META item in DynamoDB."""
    now = utc_now_iso()
    priority_rank = PRIORITY_RANK[urgency_reported]
    item: dict[str, Any] = {
        "PK": f"REQ#{request_id}",
        "SK": "META",
        "entity_type": "REQUEST_META",
        "request_id": request_id,
        "tracking_code_hash": tracking_code_hash,
        "source": source,
        "created_by_user_id": created_by_user_id,
        "requester_name": requester_name,
        "contact_number": contact_number,
        "location_text": location_text,
        "landmark": landmark,
        "lat": lat,
        "lng": lng,
        "category": category,
        "required_qty": required_qty,
        "people_affected": people_affected,
        "allocated_qty": 0,
        "delivered_qty": 0,
        "remaining_qty": required_qty,
        "urgency_reported": urgency_reported,
        "priority": urgency_reported,
        "priority_created_sk": f"{priority_rank}#{now}",
        "description": description,
        "image_s3_keys": image_s3_keys,
        "status": "RECEIVED",
        "ai_analysis": {"status": "PENDING"},
        "duplicate_warning": False,
        "duplicate_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    if assigned_ngo_id:
        item["assigned_ngo_id"] = assigned_ngo_id
        item["ngo_status_sk"] = f"RECEIVED#{now}"

    get_table(settings.requests_table).put_item(
        Item=to_decimal(item),
        ConditionExpression="attribute_not_exists(PK)",
    )
    return item


def update_request_ai_analysis(request_id: str, ai_analysis: dict[str, Any]) -> dict[str, Any]:
    """Attach AI analysis output and advance RECEIVED -> UNDER_REVIEW when appropriate."""
    table = get_table(settings.requests_table)
    now = utc_now_iso()
    existing = get_request_meta(request_id)
    ngo_update = ""
    extra_vals: dict[str, Any] = {}
    if existing and existing.get("assigned_ngo_id"):
        ngo_update = ", ngo_status_sk = :ngo_sk"
        extra_vals[":ngo_sk"] = f"UNDER_REVIEW#{existing['created_at']}"

    try:
        resp = table.update_item(
            Key={"PK": f"REQ#{request_id}", "SK": "META"},
            UpdateExpression=f"SET ai_analysis = :ai, #st = :under_review, updated_at = :ts{ngo_update}",
            ConditionExpression="#st = :received",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues=to_decimal(
                {
                    ":ai": ai_analysis,
                    ":under_review": "UNDER_REVIEW",
                    ":received": "RECEIVED",
                    ":ts": now,
                    **extra_vals,
                }
            ),
            ReturnValues="ALL_NEW",
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise
        resp = table.update_item(
            Key={"PK": f"REQ#{request_id}", "SK": "META"},
            UpdateExpression="SET ai_analysis = :ai, updated_at = :ts",
            ExpressionAttributeValues=to_decimal({":ai": ai_analysis, ":ts": now}),
            ReturnValues="ALL_NEW",
        )
    return from_decimal(resp["Attributes"])


def get_request_meta(request_id: str) -> dict[str, Any] | None:
    resp = get_table(settings.requests_table).get_item(
        Key={"PK": f"REQ#{request_id}", "SK": "META"}
    )
    item = resp.get("Item")
    return from_decimal(item) if item else None


def list_request_deliveries_summary(request_id: str) -> list[dict[str, Any]]:
    """Fetch minimal delivery status fields for public tracking (no private volunteer/warehouse info)."""
    table = get_table(settings.deliveries_table)
    resp = table.query(
        IndexName="GSI2_RequestDeliveries",
        KeyConditionExpression=Key("request_id").eq(request_id),
    )
    items = from_decimal(resp.get("Items", []))
    return [
        {
            "delivery_id": d["delivery_id"],
            "status": d["status"],
            "quantity": d["quantity"],
            "recipient_confirmation_status": d.get("recipient_confirmation_status", "UNCONFIRMED"),
            "updated_at": d.get("updated_at"),
        }
        for d in items
    ]
