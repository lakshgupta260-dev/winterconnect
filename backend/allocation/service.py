"""Transaction-safe allocation reservation and listing service."""

from __future__ import annotations

import uuid
from typing import Any

from boto3.dynamodb.conditions import Key

from inventory.constants import avail_inv_sk, snapshot_buckets
from inventory.ledger import build_movement_put_item
from inventory.service import get_inventory_item
from relief_requests.repository import get_request_meta
from shared.auth import Actor, assert_ngo_access
from shared.config import settings
from shared.db import (
    execute_transaction,
    from_decimal,
    get_table,
    serialize_item,
    serialize_values,
    utc_now_iso,
)
from shared.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from shared.idempotency import build_idempotency_put_item, get_idempotent_snapshot
from shared.logging_utils import log_event
from shared.validation import optional_str, require_positive_int, require_str


def reserve_allocation(
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Atomically reserve inventory for an approved request via DynamoDB TransactWriteItems."""
    replay = get_idempotent_snapshot("ALLOC", operation_id)
    if replay is not None:
        return replay

    request_id = require_str(payload, "request_id", max_len=32).upper()
    inventory_id = require_str(payload, "inventory_id", max_len=128)
    quantity = require_positive_int(payload, "quantity", max_val=100_000)
    is_override = bool(payload.get("is_override", False))
    override_reason = optional_str(payload, "override_reason", max_len=500)
    if is_override and not override_reason:
        raise ValidationError("Field 'override_reason' is required when overriding a recommendation.")

    req = get_request_meta(request_id)
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    if req["status"] not in {"APPROVED", "PARTIALLY_ALLOCATED"}:
        raise ConflictError(f"Request '{request_id}' is in status '{req['status']}' and cannot be allocated.")

    remaining_qty = int(req.get("remaining_qty", 0))
    if quantity > remaining_qty:
        raise ValidationError(
            f"Requested allocation quantity ({quantity}) exceeds remaining demand ({remaining_qty}).",
            details={"remaining_qty": remaining_qty, "requested_qty": quantity},
        )

    inv = get_inventory_item(inventory_id)
    if not inv:
        raise NotFoundError(f"Inventory '{inventory_id}' not found.")

    assert_ngo_access(actor, inv["ngo_id"])
    if req.get("assigned_ngo_id"):
        assert_ngo_access(actor, req["assigned_ngo_id"])

    if inv["category"] != req["category"]:
        raise ValidationError(
            f"Inventory category '{inv['category']}' does not match request category '{req['category']}'."
        )

    prev_snap = snapshot_buckets(inv)
    if prev_snap["qty_available"] < quantity:
        raise ConflictError(
            f"Insufficient available stock in '{inv['warehouse_name']}' ({prev_snap['qty_available']} available, {quantity} requested).",
            details={"available_qty": prev_snap["qty_available"], "requested_qty": quantity},
        )

    new_avail = prev_snap["qty_available"] - quantity
    new_alloc = prev_snap["qty_allocated"] + quantity
    new_snap = dict(prev_snap)
    new_snap["qty_available"] = new_avail
    new_snap["qty_allocated"] = new_alloc

    new_req_allocated = int(req.get("allocated_qty", 0)) + quantity
    new_req_remaining = remaining_qty - quantity
    new_req_status = "ALLOCATED" if new_req_remaining == 0 else "PARTIALLY_ALLOCATED"

    now = utc_now_iso()
    allocation_id = f"AL-{uuid.uuid4().hex[:10].upper()}"
    is_partial = new_req_remaining > 0

    allocation_item = {
        "PK": f"ALLOC#{allocation_id}",
        "SK": "META",
        "allocation_id": allocation_id,
        "request_id": request_id,
        "inventory_id": inventory_id,
        "ngo_id": inv["ngo_id"],
        "warehouse_id": inv["warehouse_id"],
        "warehouse_name": inv["warehouse_name"],
        "category": inv["category"],
        "allocated_qty": quantity,
        "picked_up_qty": 0,
        "delivered_qty": 0,
        "returned_qty": 0,
        "cancelled_qty": 0,
        "status": "RESERVED",
        "ngo_status_sk": f"RESERVED#{now}",
        "is_partial": is_partial,
        "is_override": is_override,
        "override_reason": override_reason,
        "recommendation_snapshot": payload.get("recommendation_snapshot"),
        "approved_by": actor.user_id,
        "approved_at": now,
        "idempotency_key": operation_id,
        "created_at": now,
        "updated_at": now,
    }

    snapshot = {
        "allocation": allocation_item,
        "request_status": new_req_status,
        "request_remaining_qty": new_req_remaining,
        "inventory_available_after": new_avail,
        "operation_id": operation_id,
    }

    expected_ver = int(inv["version"])
    new_avail_sk = avail_inv_sk(new_avail, inventory_id)
    req_ngo = req.get("assigned_ngo_id") or inv["ngo_id"]

    transact_items = [
        build_idempotency_put_item("ALLOC", operation_id, snapshot),
        {
            "Update": {
                "TableName": settings.inventory_table,
                "Key": serialize_item({"PK": f"INV#{inventory_id}", "SK": "META"}),
                "UpdateExpression": (
                    "SET qty_available = qty_available - :q, "
                    "qty_allocated = qty_allocated + :q, "
                    "avail_inv_sk = :avail_sk, "
                    "version = version + :one, "
                    "updated_at = :ts"
                ),
                "ConditionExpression": "qty_available >= :q AND version = :exp_ver",
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":q": quantity,
                        ":avail_sk": new_avail_sk,
                        ":one": 1,
                        ":ts": now,
                        ":exp_ver": expected_ver,
                    }
                ),
            }
        },
        {
            "Put": {
                "TableName": settings.allocations_table,
                "Item": serialize_item(allocation_item),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        },
        build_movement_put_item(
            operation_id=operation_id,
            inventory_id=inventory_id,
            movement_type="RESERVATION",
            quantity=quantity,
            previous_state=prev_snap,
            new_state=new_snap,
            actor_id=actor.user_id,
            actor_role=actor.role,
            reason=override_reason or f"Reserved {quantity} units for {request_id}",
            request_id=request_id,
            allocation_id=allocation_id,
            timestamp=now,
        ),
        {
            "Update": {
                "TableName": settings.requests_table,
                "Key": serialize_item({"PK": f"REQ#{request_id}", "SK": "META"}),
                "UpdateExpression": (
                    "SET allocated_qty = :alloc_q, remaining_qty = :rem_q, "
                    "#st = :new_st, assigned_ngo_id = :ngo, ngo_status_sk = :ngo_sk, updated_at = :ts"
                ),
                "ConditionExpression": "#st IN (:approved, :partial) AND remaining_qty >= :q",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":alloc_q": new_req_allocated,
                        ":rem_q": new_req_remaining,
                        ":new_st": new_req_status,
                        ":ngo": req_ngo,
                        ":ngo_sk": f"{new_req_status}#{req['created_at']}",
                        ":ts": now,
                        ":approved": "APPROVED",
                        ":partial": "PARTIALLY_ALLOCATED",
                        ":q": quantity,
                    }
                ),
            }
        },
    ]

    execute_transaction(
        transact_items,
        conflict_message="Concurrent allocation or stock change detected; please refresh recommendations.",
        conflict_details={"request_id": request_id, "inventory_id": inventory_id},
    )

    log_event(
        "INFO",
        "allocation_reserved",
        allocation_id=allocation_id,
        request_id=request_id,
        inventory_id=inventory_id,
        quantity=quantity,
        is_partial=is_partial,
        is_override=is_override,
    )
    return snapshot


def list_allocations(
    *,
    actor: Actor,
    request_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """List allocations by request_id or NGO scope."""
    table = get_table(settings.allocations_table)
    if request_id:
        norm_req = request_id.strip().upper()
        resp = table.query(
            IndexName="GSI1_RequestAllocations",
            KeyConditionExpression=Key("request_id").eq(norm_req),
        )
        items = from_decimal(resp.get("Items", []))
        if actor.role == "coordinator":
            items = [it for it in items if it.get("ngo_id") == actor.ngo_id]
    elif actor.role == "coordinator":
        if not actor.ngo_id:
            raise ForbiddenError("Coordinator account is not linked to an NGO.")
        kce = Key("ngo_id").eq(actor.ngo_id)
        if status:
            kce = kce & Key("ngo_status_sk").begins_with(f"{status.strip().upper()}#")
        resp = table.query(IndexName="GSI2_NgoAllocations", KeyConditionExpression=kce)
        items = from_decimal(resp.get("Items", []))
    else:
        raise ValidationError("Admin query requires 'request_id' filter.")

    return {"items": items, "count": len(items)}
