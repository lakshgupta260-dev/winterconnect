"""Dynamic shelter demand changes, physical-receipt-gated returns, and zero-double-count transfers."""

from __future__ import annotations

import uuid
from typing import Any

from boto3.dynamodb.conditions import Key

from deliveries.service import get_allocation, get_delivery, transition_delivery_status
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
    to_decimal,
    utc_now_iso,
)
from shared.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from shared.idempotency import build_idempotency_put_item, get_idempotent_snapshot
from shared.logging_utils import log_event
from shared.validation import optional_str, require_enum, require_non_negative_int, require_positive_int, require_str


def report_demand_change(
    delivery_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
) -> dict[str, Any]:
    """Record a proposed shelter demand change without mutating stock until coordinator approval."""
    norm_id = delivery_id.strip().upper()
    deliv = get_delivery(norm_id)
    if not deliv:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    if actor.role == "volunteer":
        if deliv["volunteer_id"] != actor.user_id:
            raise ForbiddenError("Volunteers can only report demand changes for their own deliveries.")
    else:
        assert_ngo_access(actor, deliv["ngo_id"])

    if deliv["status"] in {"DELIVERED", "RETURNED", "DELIVERY_CANCELLED"}:
        raise ConflictError(f"Cannot report demand change for terminal delivery '{deliv['status']}'.")

    req = get_request_meta(deliv["request_id"])
    if not req:
        raise NotFoundError(f"Request '{deliv['request_id']}' not found.")

    new_required_qty = require_non_negative_int(payload, "new_required_qty", max_val=50_000)
    reason = require_str(payload, "reason", max_len=500)
    prev_required_qty = int(req["required_qty"])
    excess_qty = max(0, int(deliv["quantity"]) - max(0, new_required_qty - int(req.get("delivered_qty", 0))))

    now = utc_now_iso()
    dc_id = f"DC-{uuid.uuid4().hex[:10].upper()}"
    dc_item = {
        "PK": f"DC#{dc_id}",
        "SK": "META",
        "demand_change_id": dc_id,
        "request_id": req["request_id"],
        "delivery_id": norm_id,
        "allocation_id": deliv["allocation_id"],
        "ngo_id": deliv["ngo_id"],
        "reported_by": actor.user_id,
        "reported_role": actor.role,
        "previous_required_qty": prev_required_qty,
        "new_required_qty": new_required_qty,
        "excess_qty": excess_qty,
        "delivery_status_at_report": deliv["status"],
        "reason": reason,
        "status": "PENDING_APPROVAL",
        "status_created_sk": f"PENDING_APPROVAL#{now}",
        "resolution_path": None,
        "created_at": now,
        "updated_at": now,
    }
    get_table(settings.demand_changes_table).put_item(Item=to_decimal(dc_item))
    log_event("INFO", "demand_change_reported", demand_change_id=dc_id, delivery_id=norm_id, new_required_qty=new_required_qty)
    return dc_item


def approve_demand_change(
    demand_change_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Coordinator approves/rejects a demand change; NEVER auto-restores already picked-up stock."""
    if actor.role not in {"coordinator", "admin"}:
        raise ForbiddenError("Only NGO coordinators or admins can approve demand changes.")

    norm_dc = demand_change_id.strip().upper()
    replay = get_idempotent_snapshot(f"DC_APP#{norm_dc}", operation_id)
    if replay is not None:
        return replay

    dc_raw = get_table(settings.demand_changes_table).get_item(Key={"PK": f"DC#{norm_dc}", "SK": "META"}).get("Item")
    if not dc_raw:
        raise NotFoundError(f"Demand change '{demand_change_id}' not found.")
    dc = from_decimal(dc_raw)
    assert_ngo_access(actor, dc["ngo_id"])

    if dc["status"] != "PENDING_APPROVAL":
        raise ConflictError(f"Demand change '{norm_dc}' is already '{dc['status']}'.")

    decision = require_enum(payload, "decision", {"APPROVE", "REJECT"})
    now = utc_now_iso()

    if decision == "REJECT":
        snapshot = {"demand_change_id": norm_dc, "status": "REJECTED", "reviewed_by": actor.user_id, "reviewed_at": now}
        execute_transaction(
            [
                build_idempotency_put_item(f"DC_APP#{norm_dc}", operation_id, snapshot),
                {
                    "Update": {
                        "TableName": settings.demand_changes_table,
                        "Key": serialize_item({"PK": f"DC#{norm_dc}", "SK": "META"}),
                        "UpdateExpression": "SET #st = :rej, status_created_sk = :nsk, reviewed_by = :by, reviewed_at = :ts, updated_at = :ts",
                        "ConditionExpression": "#st = :pend",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": serialize_values(
                            {":rej": "REJECTED", ":nsk": f"REJECTED#{dc['created_at']}", ":by": actor.user_id, ":ts": now, ":pend": "PENDING_APPROVAL"}
                        ),
                    }
                },
            ]
        )
        return snapshot

    deliv = get_delivery(dc["delivery_id"])
    req = get_request_meta(dc["request_id"])
    inv = get_inventory_item(deliv["inventory_id"]) if deliv else None
    if not deliv or not req or not inv:
        raise NotFoundError("Linked delivery, request, or inventory missing.")

    new_req_qty = int(dc["new_required_qty"])
    excess_qty = int(dc["excess_qty"])
    deliv_status = deliv["status"]

    # Determine safe resolution path based on physical possession
    if deliv_status == "ASSIGNED" and excess_qty > 0:
        # Stock has NOT been picked up yet -> safe to release undelivered excess back to qty_available
        resolution_path = "ADJUST_UNDELIVERED"
        prev_snap = snapshot_buckets(inv)
        release_qty = min(excess_qty, int(deliv["quantity"]), prev_snap["qty_allocated"])
        new_snap = dict(prev_snap)
        new_snap["qty_allocated"] -= release_qty
        new_snap["qty_available"] += release_qty

        new_deliv_qty = int(deliv["quantity"]) - release_qty
        new_deliv_st = "DELIVERY_CANCELLED" if new_deliv_qty == 0 else "ASSIGNED"
        new_req_alloc = max(0, int(req.get("allocated_qty", 0)) - release_qty)
        new_req_rem = max(0, new_req_qty - new_req_alloc)
        new_req_st = "DELIVERED" if new_req_qty == 0 else ("ALLOCATED" if new_req_rem == 0 else "PARTIALLY_ALLOCATED")

        snapshot = {
            "demand_change_id": norm_dc,
            "status": "APPROVED",
            "resolution_path": resolution_path,
            "released_undelivered_qty": release_qty,
            "inventory": new_snap,
            "delivery_status": new_deliv_st,
            "operation_id": operation_id,
        }
        transact_items = [
            build_idempotency_put_item(f"DC_APP#{norm_dc}", operation_id, snapshot),
            {
                "Update": {
                    "TableName": settings.demand_changes_table,
                    "Key": serialize_item({"PK": f"DC#{norm_dc}", "SK": "META"}),
                    "UpdateExpression": "SET #st = :app, status_created_sk = :nsk, resolution_path = :rp, reviewed_by = :by, reviewed_at = :ts, updated_at = :ts",
                    "ConditionExpression": "#st = :pend",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":app": "APPROVED", ":nsk": f"APPROVED#{dc['created_at']}", ":rp": resolution_path, ":by": actor.user_id, ":ts": now, ":pend": "PENDING_APPROVAL"}
                    ),
                }
            },
            {
                "Update": {
                    "TableName": settings.requests_table,
                    "Key": serialize_item({"PK": f"REQ#{req['request_id']}", "SK": "META"}),
                    "UpdateExpression": "SET required_qty = :rq, allocated_qty = :aq, remaining_qty = :rem, #st = :rst, ngo_status_sk = :rnsk, updated_at = :ts",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":rq": new_req_qty, ":aq": new_req_alloc, ":rem": new_req_rem, ":rst": new_req_st, ":rnsk": f"{new_req_st}#{req['created_at']}", ":ts": now}
                    ),
                }
            },
            {
                "Update": {
                    "TableName": settings.deliveries_table,
                    "Key": serialize_item({"PK": f"DELIV#{deliv['delivery_id']}", "SK": "META"}),
                    "UpdateExpression": "SET quantity = :dq, #st = :dst, status_created_sk = :dsc, version = version + :one, updated_at = :ts",
                    "ConditionExpression": "#st = :exp_st AND version = :exp_ver",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":dq": new_deliv_qty, ":dst": new_deliv_st, ":dsc": f"{new_deliv_st}#{deliv['created_at']}", ":one": 1, ":ts": now, ":exp_st": deliv_status, ":exp_ver": int(deliv["version"])}
                    ),
                }
            },
        ]
        if release_qty > 0:
            transact_items.extend(
                [
                    {
                        "Update": {
                            "TableName": settings.inventory_table,
                            "Key": serialize_item({"PK": f"INV#{inv['inventory_id']}", "SK": "META"}),
                            "UpdateExpression": "SET qty_available = :qa, qty_allocated = :qal, avail_inv_sk = :ask, version = version + :one, updated_at = :ts",
                            "ConditionExpression": "version = :exp_ver AND qty_allocated >= :rq",
                            "ExpressionAttributeValues": serialize_values(
                                {
                                    ":qa": new_snap["qty_available"],
                                    ":qal": new_snap["qty_allocated"],
                                    ":ask": avail_inv_sk(new_snap["qty_available"], inv["inventory_id"]),
                                    ":one": 1,
                                    ":ts": now,
                                    ":exp_ver": int(inv["version"]),
                                    ":rq": release_qty,
                                }
                            ),
                        }
                    },
                    build_movement_put_item(
                        operation_id=operation_id,
                        inventory_id=inv["inventory_id"],
                        movement_type="CANCELLATION",
                        quantity=release_qty,
                        previous_state=prev_snap,
                        new_state=new_snap,
                        actor_id=actor.user_id,
                        actor_role=actor.role,
                        reason=f"Demand change {norm_dc} adjusted undelivered allocation",
                        request_id=req["request_id"],
                        allocation_id=deliv["allocation_id"],
                        delivery_id=deliv["delivery_id"],
                        timestamp=now,
                    ),
                ]
            )
        execute_transaction(transact_items, conflict_message="Concurrent change during demand approval.")
        return snapshot

    # Delivery is already PICKED_UP or OUT_FOR_DELIVERY!
    # NEVER auto-restore qty_available: route to RETURN_PENDING or TRANSFER_PENDING.
    requested_path = optional_str(payload, "resolution_path", max_len=40)
    resolution_path = (requested_path or "RETURN_REQUIRED").upper()
    if resolution_path not in {"RETURN_REQUIRED", "TRANSFER_REQUIRED", "NONE"}:
        raise ValidationError("Invalid resolution_path for picked-up/in-transit demand change.")

    new_req_rem = max(0, new_req_qty - int(req.get("allocated_qty", 0)))
    prev_snap = snapshot_buckets(inv)
    new_snap = dict(prev_snap)
    target_deliv_st = deliv_status

    transact_items = [
        {
            "Update": {
                "TableName": settings.demand_changes_table,
                "Key": serialize_item({"PK": f"DC#{norm_dc}", "SK": "META"}),
                "UpdateExpression": "SET #st = :app, status_created_sk = :nsk, resolution_path = :rp, reviewed_by = :by, reviewed_at = :ts, updated_at = :ts",
                "ConditionExpression": "#st = :pend",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {":app": "APPROVED", ":nsk": f"APPROVED#{dc['created_at']}", ":rp": resolution_path, ":by": actor.user_id, ":ts": now, ":pend": "PENDING_APPROVAL"}
                ),
            }
        },
        {
            "Update": {
                "TableName": settings.requests_table,
                "Key": serialize_item({"PK": f"REQ#{req['request_id']}", "SK": "META"}),
                "UpdateExpression": "SET required_qty = :rq, remaining_qty = :rem, updated_at = :ts",
                "ExpressionAttributeValues": serialize_values({":rq": new_req_qty, ":rem": new_req_rem, ":ts": now}),
            }
        },
    ]

    if resolution_path == "RETURN_REQUIRED" and deliv_status in {"PICKED_UP", "OUT_FOR_DELIVERY"}:
        q = int(deliv["quantity"])
        src_bucket = "qty_picked_up" if deliv_status == "PICKED_UP" else "qty_in_transit"
        new_snap[src_bucket] -= q
        new_snap["qty_return_pending"] += q
        target_deliv_st = "RETURN_PENDING"
        transact_items.extend(
            [
                {
                    "Update": {
                        "TableName": settings.deliveries_table,
                        "Key": serialize_item({"PK": f"DELIV#{deliv['delivery_id']}", "SK": "META"}),
                        "UpdateExpression": "SET #st = :rp, status_created_sk = :dsc, version = version + :one, updated_at = :ts",
                        "ConditionExpression": "#st = :exp_st AND version = :exp_ver",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": serialize_values(
                            {":rp": "RETURN_PENDING", ":dsc": f"RETURN_PENDING#{deliv['created_at']}", ":one": 1, ":ts": now, ":exp_st": deliv_status, ":exp_ver": int(deliv["version"])}
                        ),
                    }
                },
                {
                    "Update": {
                        "TableName": settings.inventory_table,
                        "Key": serialize_item({"PK": f"INV#{inv['inventory_id']}", "SK": "META"}),
                        "UpdateExpression": f"SET {src_bucket} = :sb, qty_return_pending = :qrp, version = version + :one, updated_at = :ts",
                        "ConditionExpression": f"version = :exp_ver AND {src_bucket} >= :q",
                        "ExpressionAttributeValues": serialize_values(
                            {":sb": new_snap[src_bucket], ":qrp": new_snap["qty_return_pending"], ":one": 1, ":ts": now, ":exp_ver": int(inv["version"]), ":q": q}
                        ),
                    }
                },
                build_movement_put_item(
                    operation_id=operation_id,
                    inventory_id=inv["inventory_id"],
                    movement_type="RETURN_INITIATED",
                    quantity=q,
                    previous_state=prev_snap,
                    new_state=new_snap,
                    actor_id=actor.user_id,
                    actor_role=actor.role,
                    reason=f"Demand change {norm_dc} initiated return pending physical receipt",
                    request_id=req["request_id"],
                    allocation_id=deliv["allocation_id"],
                    delivery_id=deliv["delivery_id"],
                    timestamp=now,
                ),
            ]
        )
    elif resolution_path == "TRANSFER_REQUIRED" and deliv_status in {"PICKED_UP", "OUT_FOR_DELIVERY"}:
        target_deliv_st = "TRANSFER_PENDING"
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.deliveries_table,
                    "Key": serialize_item({"PK": f"DELIV#{deliv['delivery_id']}", "SK": "META"}),
                    "UpdateExpression": "SET #st = :tp, status_created_sk = :dsc, version = version + :one, updated_at = :ts",
                    "ConditionExpression": "#st = :exp_st AND version = :exp_ver",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":tp": "TRANSFER_PENDING", ":dsc": f"TRANSFER_PENDING#{deliv['created_at']}", ":one": 1, ":ts": now, ":exp_st": deliv_status, ":exp_ver": int(deliv["version"])}
                    ),
                }
            }
        )

    snapshot = {
        "demand_change_id": norm_dc,
        "status": "APPROVED",
        "resolution_path": resolution_path,
        "delivery_status": target_deliv_st,
        "inventory": new_snap,
        "operation_id": operation_id,
    }
    transact_items.insert(0, build_idempotency_put_item(f"DC_APP#{norm_dc}", operation_id, snapshot))
    execute_transaction(transact_items, conflict_message="Concurrent update during demand change approval.")
    return snapshot


def handle_return(
    delivery_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Initiate a return (RETURN_PENDING) or confirm physical return receipt (RETURNED)."""
    action = require_enum(payload, "action", {"INITIATE", "CONFIRM_RECEIPT"})
    reason = optional_str(payload, "reason", max_len=500) or f"Return action: {action}"
    target_status = "RETURN_PENDING" if action == "INITIATE" else "RETURNED"
    return transition_delivery_status(
        delivery_id,
        {"status": target_status, "reason": reason},
        actor=actor,
        operation_id=operation_id,
    )


def transfer_delivery(
    delivery_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Transfer picked-up/in-transit/return-pending resources to another approved request without double-counting."""
    if actor.role not in {"coordinator", "admin"}:
        raise ForbiddenError("Only NGO coordinators or admins can execute resource transfers.")

    norm_id = delivery_id.strip().upper()
    replay = get_idempotent_snapshot(f"DELIV_XFER#{norm_id}", operation_id)
    if replay is not None:
        return replay

    target_request_id = require_str(payload, "target_request_id", max_len=32).upper()
    target_volunteer_id = optional_str(payload, "volunteer_id", max_len=128)
    reason = optional_str(payload, "reason", max_len=500) or f"Transferred from {norm_id} to {target_request_id}"

    deliv = get_delivery(norm_id)
    if not deliv:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")
    assert_ngo_access(actor, deliv["ngo_id"])

    if deliv["status"] not in {"PICKED_UP", "OUT_FOR_DELIVERY", "RETURN_PENDING", "TRANSFER_PENDING"}:
        raise ConflictError(f"Delivery '{norm_id}' in status '{deliv['status']}' cannot be transferred.")

    target_req = get_request_meta(target_request_id)
    if not target_req:
        raise NotFoundError(f"Target request '{target_request_id}' not found.")
    if target_req["status"] not in {"APPROVED", "PARTIALLY_ALLOCATED"}:
        raise ConflictError(f"Target request '{target_request_id}' must be APPROVED or PARTIALLY_ALLOCATED.")
    if target_req["category"] != deliv["category"]:
        raise ValidationError("Transfer target request category must match delivery category.")

    transfer_qty = int(deliv["quantity"])
    if int(target_req.get("remaining_qty", 0)) < transfer_qty:
        raise ConflictError("Target request remaining demand is smaller than delivery transfer quantity.")

    inv = get_inventory_item(deliv["inventory_id"])
    src_req = get_request_meta(deliv["request_id"])
    src_alloc = get_allocation(deliv["allocation_id"])
    if not inv or not src_req or not src_alloc:
        raise NotFoundError("Source inventory, request, or allocation not found.")

    # Map current inventory bucket cleanly -> moves directly to qty_allocated for target request (zero double counting!)
    status_to_bucket = {
        "PICKED_UP": "qty_picked_up",
        "OUT_FOR_DELIVERY": "qty_in_transit",
        "RETURN_PENDING": "qty_return_pending",
        "TRANSFER_PENDING": "qty_in_transit" if int(inv.get("qty_in_transit", 0)) >= transfer_qty else "qty_picked_up",
    }
    src_bucket = status_to_bucket[deliv["status"]]
    prev_snap = snapshot_buckets(inv)
    if prev_snap[src_bucket] < transfer_qty:
        raise ConflictError(f"Insufficient stock in {src_bucket} to complete transfer.")

    new_snap = dict(prev_snap)
    new_snap[src_bucket] -= transfer_qty
    new_snap["qty_allocated"] += transfer_qty
    # Total stock strictly preserved!

    now = utc_now_iso()
    new_alloc_id = f"AL-{uuid.uuid4().hex[:10].upper()}"
    new_alloc_item = {
        "PK": f"ALLOC#{new_alloc_id}",
        "SK": "META",
        "allocation_id": new_alloc_id,
        "request_id": target_request_id,
        "inventory_id": inv["inventory_id"],
        "ngo_id": inv["ngo_id"],
        "warehouse_id": inv["warehouse_id"],
        "warehouse_name": inv.get("warehouse_name"),
        "category": inv["category"],
        "allocated_qty": transfer_qty,
        "assigned_qty": 0,
        "picked_up_qty": 0,
        "delivered_qty": 0,
        "returned_qty": 0,
        "cancelled_qty": 0,
        "status": "RESERVED",
        "ngo_status_sk": f"RESERVED#{now}",
        "is_partial": (int(target_req["remaining_qty"]) - transfer_qty) > 0,
        "transferred_from_delivery_id": norm_id,
        "approved_by": actor.user_id,
        "approved_at": now,
        "created_at": now,
        "updated_at": now,
    }

    target_rem = int(target_req["remaining_qty"]) - transfer_qty
    target_alloc = int(target_req.get("allocated_qty", 0)) + transfer_qty
    target_st = "ALLOCATED" if target_rem == 0 else "PARTIALLY_ALLOCATED"

    src_alloc_q = max(0, int(src_req.get("allocated_qty", 0)) - transfer_qty)
    src_rem_q = int(src_req.get("remaining_qty", 0))

    snapshot = {
        "source_delivery_id": norm_id,
        "source_delivery_status": "DELIVERY_CANCELLED",
        "target_request_id": target_request_id,
        "new_allocation": new_alloc_item,
        "inventory": new_snap,
        "target_volunteer_id": target_volunteer_id,
        "operation_id": operation_id,
    }

    transact_items = [
        build_idempotency_put_item(f"DELIV_XFER#{norm_id}", operation_id, snapshot),
        {
            "Update": {
                "TableName": settings.deliveries_table,
                "Key": serialize_item({"PK": f"DELIV#{norm_id}", "SK": "META"}),
                "UpdateExpression": "SET #st = :canc, status_created_sk = :sc, transferred_to_allocation_id = :ta, version = version + :one, updated_at = :ts",
                "ConditionExpression": "#st = :exp_st AND version = :exp_ver",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {":canc": "DELIVERY_CANCELLED", ":sc": f"DELIVERY_CANCELLED#{deliv['created_at']}", ":ta": new_alloc_id, ":one": 1, ":ts": now, ":exp_st": deliv["status"], ":exp_ver": int(deliv["version"])}
                ),
            }
        },
        {
            "Update": {
                "TableName": settings.users_table,
                "Key": serialize_item({"PK": f"USER#{deliv['volunteer_id']}", "SK": "META"}),
                "UpdateExpression": "SET active_deliveries_count = active_deliveries_count - :one, updated_at = :ts",
                "ConditionExpression": "active_deliveries_count >= :one",
                "ExpressionAttributeValues": serialize_values({":one": 1, ":ts": now}),
            }
        },
        {
            "Update": {
                "TableName": settings.inventory_table,
                "Key": serialize_item({"PK": f"INV#{inv['inventory_id']}", "SK": "META"}),
                "UpdateExpression": f"SET {src_bucket} = :sb, qty_allocated = :qal, version = version + :one, updated_at = :ts",
                "ConditionExpression": f"version = :exp_ver AND {src_bucket} >= :q",
                "ExpressionAttributeValues": serialize_values(
                    {":sb": new_snap[src_bucket], ":qal": new_snap["qty_allocated"], ":one": 1, ":ts": now, ":exp_ver": int(inv["version"]), ":q": transfer_qty}
                ),
            }
        },
        build_movement_put_item(
            operation_id=f"{operation_id}-OUT",
            inventory_id=inv["inventory_id"],
            movement_type="TRANSFER_OUT",
            quantity=transfer_qty,
            previous_state=prev_snap,
            new_state=new_snap,
            actor_id=actor.user_id,
            actor_role=actor.role,
            reason=reason,
            request_id=deliv["request_id"],
            allocation_id=deliv["allocation_id"],
            delivery_id=norm_id,
            timestamp=now,
        ),
        {
            "Put": {
                "TableName": settings.allocations_table,
                "Item": serialize_item(new_alloc_item),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        },
        {
            "Update": {
                "TableName": settings.requests_table,
                "Key": serialize_item({"PK": f"REQ#{deliv['request_id']}", "SK": "META"}),
                "UpdateExpression": "SET allocated_qty = :aq, remaining_qty = :rq, updated_at = :ts",
                "ExpressionAttributeValues": serialize_values({":aq": src_alloc_q, ":rq": src_rem_q, ":ts": now}),
            }
        },
        {
            "Update": {
                "TableName": settings.requests_table,
                "Key": serialize_item({"PK": f"REQ#{target_request_id}", "SK": "META"}),
                "UpdateExpression": "SET allocated_qty = :aq, remaining_qty = :rq, #st = :tst, assigned_ngo_id = :ngo, ngo_status_sk = :nsk, updated_at = :ts",
                "ConditionExpression": "#st IN (:app, :part) AND remaining_qty >= :q",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":aq": target_alloc,
                        ":rq": target_rem,
                        ":tst": target_st,
                        ":ngo": inv["ngo_id"],
                        ":nsk": f"{target_st}#{target_req['created_at']}",
                        ":ts": now,
                        ":app": "APPROVED",
                        ":part": "PARTIALLY_ALLOCATED",
                        ":q": transfer_qty,
                    }
                ),
            }
        },
    ]

    execute_transaction(transact_items, conflict_message="Concurrent conflict during resource transfer.")
    log_event("INFO", "delivery_transferred", source_delivery_id=norm_id, target_request_id=target_request_id, quantity=transfer_qty)
    return snapshot


def list_demand_changes(*, actor: Actor, status: str | None = None, ngo_id: str | None = None) -> dict[str, Any]:
    """List demand-change reports scoped to an NGO."""
    target_ngo = actor.ngo_id if actor.role == "coordinator" else (ngo_id or actor.ngo_id)
    if not target_ngo:
        raise ValidationError("Parameter 'ngo_id' is required for admin demand-change listing.")
    assert_ngo_access(actor, target_ngo)

    kce = Key("ngo_id").eq(target_ngo)
    if status:
        kce = kce & Key("status_created_sk").begins_with(f"{status.strip().upper()}#")
    resp = get_table(settings.demand_changes_table).query(
        IndexName="GSI1_NgoDemandChanges",
        KeyConditionExpression=kce,
    )
    items = from_decimal(resp.get("Items", []))
    return {"items": items, "count": len(items)}
