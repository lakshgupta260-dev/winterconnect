"""NGO coordinator request triage, verification, approval, and priority adjustment."""

from __future__ import annotations

import uuid
from typing import Any

from boto3.dynamodb.conditions import Key

from relief_requests.constants import ALLOWED_URGENCIES, PRIORITY_RANK
from relief_requests.repository import get_request_meta
from shared.auth import Actor, assert_ngo_access
from shared.config import settings
from shared.db import execute_transaction, from_decimal, get_table, serialize_item, serialize_values, to_decimal, utc_now_iso
from shared.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from shared.validation import optional_str, require_enum

ALLOWED_REVIEW_DECISIONS = {"APPROVE", "REJECT", "REQUEST_INFO", "ADJUST_PRIORITY"}


def _sanitize_for_staff(item: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(item)
    cleaned.pop("tracking_code_hash", None)
    return cleaned


def list_requests_for_staff(
    *,
    actor: Actor,
    status: str | None = None,
    category: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """List requests using DynamoDB GSIs (enforces NGO scoping for coordinators)."""
    table = get_table(settings.requests_table)
    capped_limit = max(1, min(limit, 100))

    if status:
        norm_status = status.strip().upper()
        resp = table.query(
            IndexName="GSI1_StatusPriority",
            KeyConditionExpression=Key("status").eq(norm_status),
            Limit=capped_limit,
        )
        items = from_decimal(resp.get("Items", []))
    elif category:
        norm_cat = category.strip().upper()
        resp = table.query(
            IndexName="GSI2_CategoryCreated",
            KeyConditionExpression=Key("category").eq(norm_cat),
            ScanIndexForward=False,
            Limit=capped_limit,
        )
        items = from_decimal(resp.get("Items", []))
    elif actor.role == "coordinator" and actor.ngo_id:
        # Combine NGO-assigned requests + unassigned UNDER_REVIEW / RECEIVED queue
        ngo_resp = table.query(
            IndexName="GSI3_NgoStatus",
            KeyConditionExpression=Key("assigned_ngo_id").eq(actor.ngo_id),
            Limit=capped_limit,
        )
        pending_resp = table.query(
            IndexName="GSI1_StatusPriority",
            KeyConditionExpression=Key("status").eq("UNDER_REVIEW"),
            Limit=capped_limit,
        )
        received_resp = table.query(
            IndexName="GSI1_StatusPriority",
            KeyConditionExpression=Key("status").eq("RECEIVED"),
            Limit=capped_limit,
        )
        seen: dict[str, dict[str, Any]] = {}
        for item in (
            from_decimal(ngo_resp.get("Items", []))
            + from_decimal(pending_resp.get("Items", []))
            + from_decimal(received_resp.get("Items", []))
        ):
            seen[item["request_id"]] = item
        items = list(seen.values())
    else:
        # Admin default view: query active triage statuses across GSI1
        items = []
        for st in ("UNDER_REVIEW", "APPROVED", "PARTIALLY_ALLOCATED", "ALLOCATED", "DELIVERY_IN_PROGRESS", "RECEIVED"):
            r = table.query(
                IndexName="GSI1_StatusPriority",
                KeyConditionExpression=Key("status").eq(st),
                Limit=capped_limit,
            )
            items.extend(from_decimal(r.get("Items", [])))
            if len(items) >= capped_limit:
                break
        items = items[:capped_limit]

    # Enforce NGO tenant isolation: coordinators only see unassigned or their own NGO's requests
    if actor.role == "coordinator":
        items = [
            it
            for it in items
            if not it.get("assigned_ngo_id") or it.get("assigned_ngo_id") == actor.ngo_id
        ]

    if category and status:
        norm_cat = category.strip().upper()
        items = [it for it in items if it.get("category") == norm_cat]

    return {
        "items": [_sanitize_for_staff(it) for it in items],
        "count": len(items),
    }


def get_request_detail(request_id: str, *, actor: Actor) -> dict[str, Any]:
    """Return full request metadata, duplicate warnings, and review audit history."""
    norm_id = request_id.strip().upper()
    resp = get_table(settings.requests_table).query(
        KeyConditionExpression=Key("PK").eq(f"REQ#{norm_id}")
    )
    rows = from_decimal(resp.get("Items", []))
    if not rows:
        raise NotFoundError(f"Request '{request_id}' not found.")

    meta = next((r for r in rows if r["SK"] == "META"), None)
    if not meta:
        raise NotFoundError(f"Request '{request_id}' not found.")

    if actor.role == "volunteer":
        if meta.get("created_by_user_id") != actor.user_id:
            raise ForbiddenError("Volunteers can only view full details of requests they registered.")
    elif meta.get("assigned_ngo_id"):
        assert_ngo_access(actor, meta["assigned_ngo_id"])

    duplicates = [r for r in rows if r["SK"].startswith("DUP#")]
    history = sorted([r for r in rows if r["SK"].startswith("HIST#")], key=lambda x: x["SK"])

    return {
        "request": _sanitize_for_staff(meta),
        "duplicate_candidates": duplicates,
        "audit_history": history,
    }


def review_request_status(
    request_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
) -> dict[str, Any]:
    """Execute coordinator/admin decision (Approve, Reject, Request Info, Adjust Priority)."""
    norm_id = request_id.strip().upper()
    decision = require_enum(payload, "decision", ALLOWED_REVIEW_DECISIONS)
    reason = optional_str(payload, "reason", max_len=1000)
    new_priority_raw = payload.get("priority")
    new_priority = require_enum(payload, "priority", ALLOWED_URGENCIES) if new_priority_raw is not None else None

    req = get_request_meta(norm_id)
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    if req.get("assigned_ngo_id"):
        assert_ngo_access(actor, req["assigned_ngo_id"])

    current_status = req["status"]
    current_priority = req.get("priority", req["urgency_reported"])
    now = utc_now_iso()

    target_ngo_id = req.get("assigned_ngo_id")
    if actor.role == "coordinator":
        if not actor.ngo_id:
            raise ForbiddenError("Coordinator account is not linked to an NGO.")
        target_ngo_id = target_ngo_id or actor.ngo_id
    elif payload.get("ngo_id"):
        target_ngo_id = str(payload["ngo_id"]).strip()

    target_status = current_status
    target_priority = new_priority or current_priority

    if decision == "APPROVE":
        if current_status not in {"RECEIVED", "UNDER_REVIEW", "INFO_REQUESTED"}:
            raise ConflictError(f"Cannot approve request in status '{current_status}'.")
        target_status = "APPROVED"
    elif decision == "REJECT":
        if not reason:
            raise ValidationError("A rejection 'reason' is required.")
        if current_status in {"REJECTED", "CANCELLED", "DELIVERED"} or int(req.get("allocated_qty", 0)) > 0:
            raise ConflictError(f"Cannot reject request in status '{current_status}' with active allocations.")
        target_status = "REJECTED"
    elif decision == "REQUEST_INFO":
        if not reason:
            raise ValidationError("A 'reason' explaining what information is needed is required.")
        if current_status not in {"RECEIVED", "UNDER_REVIEW"}:
            raise ConflictError(f"Cannot request info for request in status '{current_status}'.")
        target_status = "INFO_REQUESTED"
    elif decision == "ADJUST_PRIORITY":
        if not new_priority:
            raise ValidationError("Field 'priority' is required when decision is ADJUST_PRIORITY.")
        if current_status in {"REJECTED", "CANCELLED", "DELIVERED"}:
            raise ConflictError(f"Cannot adjust priority for terminal request '{current_status}'.")

    priority_rank = PRIORITY_RANK[target_priority]
    created_at = req["created_at"]
    priority_created_sk = f"{priority_rank}#{created_at}"

    set_parts = [
        "#st = :new_st",
        "priority = :new_pri",
        "priority_created_sk = :p_sk",
        "reviewed_by = :rev_by",
        "reviewed_at = :ts",
        "decision_reason = :reason",
        "updated_at = :ts",
    ]
    expr_values: dict[str, Any] = {
        ":new_st": target_status,
        ":expected_st": current_status,
        ":new_pri": target_priority,
        ":p_sk": priority_created_sk,
        ":rev_by": actor.user_id,
        ":ts": now,
        ":reason": reason,
    }
    if target_ngo_id:
        set_parts.append("assigned_ngo_id = :ngo")
        set_parts.append("ngo_status_sk = :ngo_sk")
        expr_values[":ngo"] = target_ngo_id
        expr_values[":ngo_sk"] = f"{target_status}#{created_at}"

    hist_id = uuid.uuid4().hex[:10]
    hist_item = {
        "PK": f"REQ#{norm_id}",
        "SK": f"HIST#{now}#{hist_id}",
        "entity_type": "REQUEST_AUDIT",
        "request_id": norm_id,
        "decision": decision,
        "reviewer_id": actor.user_id,
        "reviewer_name": actor.name,
        "reviewer_role": actor.role,
        "reason": reason,
        "previous_status": current_status,
        "new_status": target_status,
        "previous_priority": current_priority,
        "new_priority": target_priority,
        "timestamp": now,
    }

    transact_items = [
        {
            "Update": {
                "TableName": settings.requests_table,
                "Key": serialize_item({"PK": f"REQ#{norm_id}", "SK": "META"}),
                "UpdateExpression": "SET " + ", ".join(set_parts),
                "ConditionExpression": "#st = :expected_st",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(expr_values),
            }
        },
        {
            "Put": {
                "TableName": settings.requests_table,
                "Item": serialize_item(hist_item),
                "ConditionExpression": "attribute_not_exists(SK)",
            }
        },
    ]

    execute_transaction(
        transact_items,
        conflict_message="Request status changed concurrently; please refresh and retry.",
    )

    updated = get_request_meta(norm_id)
    return {
        "request": _sanitize_for_staff(updated or {}),
        "audit_entry": hist_item,
    }
