"""Delivery assignment, guarded state transitions, S3 proof URLs, and recipient confirmation."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key

from deliveries.constants import ALLOWED_CONFIRMATION_METHODS, ALLOWED_PROOF_CONTENT_TYPES, DELIVERY_TRANSITIONS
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
from shared.validation import optional_str, require_enum, require_positive_int, require_str


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def _generate_confirmation_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def get_delivery(delivery_id: str) -> dict[str, Any] | None:
    resp = get_table(settings.deliveries_table).get_item(
        Key={"PK": f"DELIV#{delivery_id}", "SK": "META"}
    )
    item = resp.get("Item")
    return from_decimal(item) if item else None


def get_allocation(allocation_id: str) -> dict[str, Any] | None:
    resp = get_table(settings.allocations_table).get_item(
        Key={"PK": f"ALLOC#{allocation_id}", "SK": "META"}
    )
    item = resp.get("Item")
    return from_decimal(item) if item else None


def _sanitize_delivery_for_volunteer(item: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(item)
    cleaned.pop("confirmation_code_hash", None)
    return cleaned


def assign_volunteer(
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Create a Delivery record from a reserved Allocation and assign an active Volunteer."""
    if actor.role not in {"coordinator", "admin"}:
        raise ForbiddenError("Only NGO coordinators or admins can assign volunteers.")

    replay = get_idempotent_snapshot("DELIV_ASSIGN", operation_id)
    if replay is not None:
        return replay

    allocation_id = require_str(payload, "allocation_id", max_len=64).upper()
    volunteer_id = require_str(payload, "volunteer_id", max_len=128)
    pickup_instructions = optional_str(payload, "pickup_instructions", max_len=500)

    alloc = get_allocation(allocation_id)
    if not alloc:
        raise NotFoundError(f"Allocation '{allocation_id}' not found.")
    assert_ngo_access(actor, alloc["ngo_id"])

    if alloc["status"] not in {"RESERVED", "PARTIALLY_PICKED_UP", "IN_PROGRESS"}:
        raise ConflictError(f"Allocation '{allocation_id}' in status '{alloc['status']}' cannot accept new deliveries.")

    already_assigned = int(alloc.get("assigned_qty", 0))
    available_to_assign = int(alloc["allocated_qty"]) - already_assigned - int(alloc.get("cancelled_qty", 0))
    quantity = require_positive_int(payload, "quantity") if "quantity" in payload else available_to_assign
    if quantity <= 0 or quantity > available_to_assign:
        raise ConflictError(
            f"Requested delivery quantity ({quantity}) exceeds unassigned allocation ({available_to_assign})."
        )

    vol = get_table(settings.users_table).get_item(Key={"PK": f"USER#{volunteer_id}", "SK": "META"}).get("Item")
    if not vol:
        raise NotFoundError(f"Volunteer '{volunteer_id}' not found.")
    vol = from_decimal(vol)
    if str(vol.get("role", "")).lower() != "volunteer" or not vol.get("active", True):
        raise ValidationError("Target user is not an active volunteer.")
    if vol.get("ngo_id") != alloc["ngo_id"]:
        raise ForbiddenError("Cannot assign a volunteer belonging to a different NGO.")

    active_cnt = int(vol.get("active_deliveries_count", 0))
    max_cnt = int(vol.get("max_concurrent_deliveries", 3))
    if active_cnt >= max_cnt:
        raise ConflictError("Volunteer has reached maximum concurrent deliveries.")

    req = get_request_meta(alloc["request_id"])
    if not req:
        raise NotFoundError(f"Request '{alloc['request_id']}' not found.")

    now = utc_now_iso()
    delivery_id = f"DL-{uuid.uuid4().hex[:10].upper()}"
    confirmation_code = _generate_confirmation_code()

    delivery_item: dict[str, Any] = {
        "PK": f"DELIV#{delivery_id}",
        "SK": "META",
        "delivery_id": delivery_id,
        "allocation_id": allocation_id,
        "request_id": alloc["request_id"],
        "inventory_id": alloc["inventory_id"],
        "ngo_id": alloc["ngo_id"],
        "warehouse_id": alloc["warehouse_id"],
        "warehouse_name": alloc.get("warehouse_name"),
        "volunteer_id": volunteer_id,
        "category": alloc["category"],
        "quantity": quantity,
        "status": "ASSIGNED",
        "status_created_sk": f"ASSIGNED#{now}",
        "pickup_instructions": pickup_instructions or f"Collect {quantity} {alloc['category'].lower()} from {alloc.get('warehouse_name', alloc['warehouse_id'])}.",
        "dropoff_location": req["location_text"],
        "dropoff_landmark": req.get("landmark"),
        "beneficiary_display_name": req.get("requester_name") or "Shelter / Beneficiary",
        "proof_s3_keys": [],
        "recipient_confirmation_status": "UNCONFIRMED",
        "recipient_confirmation_method": None,
        "recipient_confirmed_by": None,
        "recipient_confirmed_at": None,
        "confirmation_code_hash": _hash_code(confirmation_code),
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }

    safe_delivery = _sanitize_delivery_for_volunteer(delivery_item)
    snapshot = {
        "delivery": safe_delivery,
        "confirmation_code": confirmation_code,
        "operation_id": operation_id,
    }

    req_status_update = req["status"]
    if req_status_update in {"ALLOCATED", "PARTIALLY_ALLOCATED"}:
        req_status_update = "DELIVERY_IN_PROGRESS"

    transact_items = [
        build_idempotency_put_item("DELIV_ASSIGN", operation_id, snapshot),
        {
            "Put": {
                "TableName": settings.deliveries_table,
                "Item": serialize_item(delivery_item),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        },
        {
            "Update": {
                "TableName": settings.allocations_table,
                "Key": serialize_item({"PK": f"ALLOC#{allocation_id}", "SK": "META"}),
                "UpdateExpression": "SET assigned_qty = :new_asg, updated_at = :ts",
                "ConditionExpression": "(attribute_not_exists(assigned_qty) AND :exp_asg = :zero) OR assigned_qty = :exp_asg",
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":zero": 0,
                        ":exp_asg": already_assigned,
                        ":new_asg": already_assigned + quantity,
                        ":ts": now,
                    }
                ),
            }
        },
        {
            "Update": {
                "TableName": settings.users_table,
                "Key": serialize_item({"PK": f"USER#{volunteer_id}", "SK": "META"}),
                "UpdateExpression": "SET active_deliveries_count = if_not_exists(active_deliveries_count, :zero) + :one, updated_at = :ts",
                "ConditionExpression": "attribute_not_exists(active_deliveries_count) OR active_deliveries_count < :max_cnt",
                "ExpressionAttributeValues": serialize_values({":zero": 0, ":one": 1, ":max_cnt": max_cnt, ":ts": now}),
            }
        },
        {
            "Update": {
                "TableName": settings.requests_table,
                "Key": serialize_item({"PK": f"REQ#{alloc['request_id']}", "SK": "META"}),
                "UpdateExpression": "SET #st = :new_st, ngo_status_sk = :ngo_sk, updated_at = :ts",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":new_st": req_status_update,
                        ":ngo_sk": f"{req_status_update}#{req['created_at']}",
                        ":ts": now,
                    }
                ),
            }
        },
    ]

    execute_transaction(
        transact_items,
        conflict_message="Concurrent assignment or volunteer capacity conflict.",
    )
    log_event("INFO", "volunteer_assigned", delivery_id=delivery_id, volunteer_id=volunteer_id, request_id=alloc["request_id"])
    return snapshot


def list_my_deliveries(*, actor: Actor, status: str | None = None) -> dict[str, Any]:
    """List deliveries assigned to the authenticated volunteer."""
    kce = Key("volunteer_id").eq(actor.user_id)
    if status:
        kce = kce & Key("status_created_sk").begins_with(f"{status.strip().upper()}#")
    resp = get_table(settings.deliveries_table).query(
        IndexName="GSI1_VolunteerDeliveries",
        KeyConditionExpression=kce,
    )
    items = [_sanitize_delivery_for_volunteer(d) for d in from_decimal(resp.get("Items", []))]
    return {"items": items, "count": len(items)}


def list_ngo_deliveries(*, actor: Actor, status: str | None = None, ngo_id: str | None = None) -> dict[str, Any]:
    """List deliveries scoped to the coordinator's NGO (or specified NGO for Admin)."""
    target_ngo = actor.ngo_id if actor.role == "coordinator" else (ngo_id or actor.ngo_id)
    if not target_ngo:
        raise ValidationError("Parameter 'ngo_id' is required for admin delivery listing.")
    assert_ngo_access(actor, target_ngo)

    kce = Key("ngo_id").eq(target_ngo)
    if status:
        kce = kce & Key("status_created_sk").begins_with(f"{status.strip().upper()}#")
    resp = get_table(settings.deliveries_table).query(
        IndexName="GSI3_NgoDeliveries",
        KeyConditionExpression=kce,
    )
    items = [_sanitize_delivery_for_volunteer(d) for d in from_decimal(resp.get("Items", []))]
    return {"items": items, "count": len(items)}


def list_ngo_volunteers(*, actor: Actor, ngo_id: str | None = None) -> dict[str, Any]:
    """List active volunteers in an NGO for coordinator assignment."""
    target_ngo = actor.ngo_id if actor.role == "coordinator" else (ngo_id or actor.ngo_id)
    if not target_ngo:
        raise ValidationError("Parameter 'ngo_id' is required for admin volunteer listing.")
    assert_ngo_access(actor, target_ngo)

    resp = get_table(settings.users_table).query(
        IndexName="GSI2_NgoUsers",
        KeyConditionExpression=Key("ngo_id").eq(target_ngo) & Key("role_user_sk").begins_with("VOLUNTEER#"),
    )
    items = []
    for v in from_decimal(resp.get("Items", [])):
        if v.get("active", True):
            items.append(
                {
                    "user_id": v["user_id"],
                    "name": v.get("name", v["user_id"]),
                    "availability": v.get("availability", "AVAILABLE"),
                    "active_deliveries_count": int(v.get("active_deliveries_count", 0)),
                    "max_concurrent_deliveries": int(v.get("max_concurrent_deliveries", 3)),
                }
            )
    return {"items": items, "count": len(items)}


def get_delivery_detail(delivery_id: str, *, actor: Actor) -> dict[str, Any]:
    """Retrieve delivery details with strict ownership/NGO isolation."""
    deliv = get_delivery(delivery_id.strip().upper())
    if not deliv:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    if actor.role == "volunteer":
        if deliv["volunteer_id"] != actor.user_id:
            raise ForbiddenError("Volunteers cannot access another volunteer's delivery.")
        return _sanitize_delivery_for_volunteer(deliv)

    assert_ngo_access(actor, deliv["ngo_id"])
    return _sanitize_delivery_for_volunteer(deliv)


def create_delivery_proof_url(
    delivery_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    s3_client: Any | None = None,
) -> dict[str, Any]:
    """Generate a short-lived S3 presigned PUT URL for delivery proof upload."""
    norm_id = delivery_id.strip().upper()
    deliv = get_delivery(norm_id)
    if not deliv:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    if actor.role == "volunteer":
        if deliv["volunteer_id"] != actor.user_id:
            raise ForbiddenError("Volunteers can only upload proof for their own deliveries.")
    else:
        assert_ngo_access(actor, deliv["ngo_id"])

    content_type = require_str(payload, "content_type", max_len=100).lower()
    if content_type not in ALLOWED_PROOF_CONTENT_TYPES:
        raise ValidationError("Unsupported proof image content_type.")
    ext = ALLOWED_PROOF_CONTENT_TYPES[content_type]
    s3_key = f"deliveries/{norm_id}/{uuid.uuid4().hex}.{ext}"

    client = s3_client or boto3.client("s3", region_name=settings.aws_region)
    upload_url = client.generate_presigned_url(
        "put_object",
        Params={"Bucket": settings.uploads_bucket, "Key": s3_key, "ContentType": content_type},
        ExpiresIn=300,
    )
    return {"upload_url": upload_url, "s3_key": s3_key, "expires_in_seconds": 300}


def _validate_proof_keys(delivery_id: str, raw_keys: Any) -> list[str]:
    if raw_keys is None:
        return []
    if not isinstance(raw_keys, list) or len(raw_keys) > 5:
        raise ValidationError("Field 'proof_s3_keys' must be a list of at most 5 keys.")
    prefix = f"deliveries/{delivery_id}/"
    cleaned: list[str] = []
    for k in raw_keys:
        if not isinstance(k, str) or not k.startswith(prefix) or ".." in k:
            raise ValidationError("Invalid proof_s3_keys entry.")
        cleaned.append(k.strip())
    return cleaned


def transition_delivery_status(
    delivery_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Execute a guarded delivery state transition and atomic inventory/ledger update."""
    norm_id = delivery_id.strip().upper()
    replay = get_idempotent_snapshot(f"DELIV_TRANS#{norm_id}", operation_id)
    if replay is not None:
        return replay

    deliv = get_delivery(norm_id)
    if not deliv:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    if actor.role == "volunteer":
        if deliv["volunteer_id"] != actor.user_id:
            raise ForbiddenError("Volunteers cannot modify another volunteer's delivery.")
    else:
        assert_ngo_access(actor, deliv["ngo_id"])

    current_status = deliv["status"]
    next_status = require_str(payload, "status", max_len=40).upper()
    reason = optional_str(payload, "reason", max_len=500)
    proof_keys = _validate_proof_keys(norm_id, payload.get("proof_s3_keys"))

    allowed_next = DELIVERY_TRANSITIONS.get(current_status, set())
    if next_status not in allowed_next:
        raise ConflictError(
            f"Invalid delivery transition from '{current_status}' to '{next_status}'.",
            details={"current_status": current_status, "allowed": sorted(allowed_next)},
        )

    if next_status == "RETURNED" and actor.role not in {"coordinator", "admin"}:
        raise ForbiddenError("Only an NGO coordinator or admin can confirm physical return receipt.")
    if next_status == "TRANSFER_PENDING" and actor.role not in {"coordinator", "admin"}:
        raise ForbiddenError("Only an NGO coordinator or admin can place a delivery into TRANSFER_PENDING.")
    if next_status == "DELIVERY_FAILED" and not reason:
        raise ValidationError("A 'reason' is required when marking DELIVERY_FAILED.")

    inv = get_inventory_item(deliv["inventory_id"])
    if not inv:
        raise NotFoundError(f"Inventory '{deliv['inventory_id']}' not found.")
    alloc = get_allocation(deliv["allocation_id"])
    if not alloc:
        raise NotFoundError(f"Allocation '{deliv['allocation_id']}' not found.")
    req = get_request_meta(deliv["request_id"])
    if not req:
        raise NotFoundError(f"Request '{deliv['request_id']}' not found.")

    q = int(deliv["quantity"])
    prev_snap = snapshot_buckets(inv)
    new_snap = dict(prev_snap)

    # Determine inventory bucket transition & movement type
    movement_type = ""
    release_volunteer = False
    if current_status == "ASSIGNED" and next_status == "PICKED_UP":
        if prev_snap["qty_allocated"] < q:
            raise ConflictError("Insufficient allocated inventory for pickup.")
        new_snap["qty_allocated"] -= q
        new_snap["qty_picked_up"] += q
        movement_type = "PICKUP"
    elif current_status == "PICKED_UP" and next_status == "OUT_FOR_DELIVERY":
        if prev_snap["qty_picked_up"] < q:
            raise ConflictError("Insufficient picked-up inventory for transit.")
        new_snap["qty_picked_up"] -= q
        new_snap["qty_in_transit"] += q
        movement_type = "TRANSIT"
    elif current_status == "OUT_FOR_DELIVERY" and next_status == "DELIVERED":
        if prev_snap["qty_in_transit"] < q:
            raise ConflictError("Insufficient in-transit inventory for delivery.")
        new_snap["qty_in_transit"] -= q
        new_snap["qty_delivered"] += q
        movement_type = "DELIVERY"
        release_volunteer = True
    elif current_status == "ASSIGNED" and next_status == "DELIVERY_CANCELLED":
        if prev_snap["qty_allocated"] < q:
            raise ConflictError("Insufficient allocated inventory for cancellation.")
        new_snap["qty_allocated"] -= q
        new_snap["qty_available"] += q
        movement_type = "CANCELLATION"
        release_volunteer = True
    elif next_status in {"RETURN_PENDING", "DELIVERY_FAILED"}:
        src_bucket = "qty_picked_up" if current_status == "PICKED_UP" else "qty_in_transit"
        if prev_snap[src_bucket] < q:
            raise ConflictError(f"Insufficient inventory in {src_bucket} for return initiation.")
        new_snap[src_bucket] -= q
        new_snap["qty_return_pending"] += q
        movement_type = "RETURN_INITIATED"
    elif current_status == "RETURN_PENDING" and next_status == "RETURNED":
        if prev_snap["qty_return_pending"] < q:
            raise ConflictError("Insufficient return_pending inventory for physical return.")
        new_snap["qty_return_pending"] -= q
        new_snap["qty_available"] += q
        movement_type = "RETURN_CONFIRMED"
        release_volunteer = True
    elif next_status == "TRANSFER_PENDING":
        # Stock stays in volunteer's possession bucket until transfer endpoint executes
        movement_type = "ADJUSTMENT"

    now = utc_now_iso()
    merged_proofs = list(deliv.get("proof_s3_keys", [])) + proof_keys
    updated_delivery_preview = _sanitize_delivery_for_volunteer(
        {
            **deliv,
            "status": next_status,
            "status_created_sk": f"{next_status}#{deliv['created_at']}",
            "proof_s3_keys": merged_proofs,
            "failure_reason": reason if next_status == "DELIVERY_FAILED" else deliv.get("failure_reason"),
            "version": int(deliv["version"]) + 1,
            "updated_at": now,
        }
    )
    snapshot = {"delivery": updated_delivery_preview, "inventory": new_snap, "operation_id": operation_id}

    transact_items: list[dict[str, Any]] = [
        build_idempotency_put_item(f"DELIV_TRANS#{norm_id}", operation_id, snapshot),
        {
            "Update": {
                "TableName": settings.deliveries_table,
                "Key": serialize_item({"PK": f"DELIV#{norm_id}", "SK": "META"}),
                "UpdateExpression": (
                    "SET #st = :new_st, status_created_sk = :sc_sk, "
                    "proof_s3_keys = :proofs, version = version + :one, updated_at = :ts"
                    + (", failure_reason = :reason" if next_status == "DELIVERY_FAILED" else "")
                ),
                "ConditionExpression": "#st = :exp_st AND version = :exp_ver",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":new_st": next_status,
                        ":sc_sk": f"{next_status}#{deliv['created_at']}",
                        ":proofs": merged_proofs,
                        ":one": 1,
                        ":ts": now,
                        ":exp_st": current_status,
                        ":exp_ver": int(deliv["version"]),
                        **({":reason": reason} if next_status == "DELIVERY_FAILED" else {}),
                    }
                ),
            }
        },
    ]

    if new_snap != prev_snap:
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.inventory_table,
                    "Key": serialize_item({"PK": f"INV#{deliv['inventory_id']}", "SK": "META"}),
                    "UpdateExpression": (
                        "SET qty_available = :qa, qty_allocated = :qal, qty_picked_up = :qp, "
                        "qty_in_transit = :qt, qty_delivered = :qd, qty_return_pending = :qrp, "
                        "avail_inv_sk = :ask, version = version + :one, updated_at = :ts"
                    ),
                    "ConditionExpression": "version = :exp_ver",
                    "ExpressionAttributeValues": serialize_values(
                        {
                            ":qa": new_snap["qty_available"],
                            ":qal": new_snap["qty_allocated"],
                            ":qp": new_snap["qty_picked_up"],
                            ":qt": new_snap["qty_in_transit"],
                            ":qd": new_snap["qty_delivered"],
                            ":qrp": new_snap["qty_return_pending"],
                            ":ask": avail_inv_sk(new_snap["qty_available"], deliv["inventory_id"]),
                            ":one": 1,
                            ":ts": now,
                            ":exp_ver": int(inv["version"]),
                        }
                    ),
                }
            }
        )
        transact_items.append(
            build_movement_put_item(
                operation_id=operation_id,
                inventory_id=deliv["inventory_id"],
                movement_type=movement_type,
                quantity=q,
                previous_state=prev_snap,
                new_state=new_snap,
                actor_id=actor.user_id,
                actor_role=actor.role,
                reason=reason or f"Delivery {norm_id}: {current_status} -> {next_status}",
                request_id=deliv["request_id"],
                allocation_id=deliv["allocation_id"],
                delivery_id=norm_id,
                timestamp=now,
            )
        )

    # Update Allocation and Request counters on PICKED_UP, DELIVERED, DELIVERY_CANCELLED, RETURNED
    if next_status == "PICKED_UP":
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.allocations_table,
                    "Key": serialize_item({"PK": f"ALLOC#{deliv['allocation_id']}", "SK": "META"}),
                    "UpdateExpression": "SET picked_up_qty = picked_up_qty + :q, #st = :in_prog, ngo_status_sk = :nsk, updated_at = :ts",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":q": q, ":in_prog": "IN_PROGRESS", ":nsk": f"IN_PROGRESS#{alloc['created_at']}", ":ts": now}
                    ),
                }
            }
        )
    elif next_status == "DELIVERED":
        new_alloc_deliv = int(alloc.get("delivered_qty", 0)) + q
        alloc_done = (new_alloc_deliv + int(alloc.get("returned_qty", 0)) + int(alloc.get("cancelled_qty", 0))) >= int(alloc["allocated_qty"])
        new_alloc_st = "FULFILLED" if alloc_done else "IN_PROGRESS"
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.allocations_table,
                    "Key": serialize_item({"PK": f"ALLOC#{deliv['allocation_id']}", "SK": "META"}),
                    "UpdateExpression": "SET delivered_qty = delivered_qty + :q, #st = :ast, ngo_status_sk = :nsk, updated_at = :ts",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":q": q, ":ast": new_alloc_st, ":nsk": f"{new_alloc_st}#{alloc['created_at']}", ":ts": now}
                    ),
                }
            }
        )
        new_req_deliv = int(req.get("delivered_qty", 0)) + q
        req_rem = int(req.get("remaining_qty", 0))
        if new_req_deliv >= int(req["required_qty"]) and req_rem == 0:
            new_req_st = "DELIVERED"
        elif req_rem > 0:
            new_req_st = "PARTIALLY_ALLOCATED"
        else:
            new_req_st = "PARTIALLY_FULFILLED"
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.requests_table,
                    "Key": serialize_item({"PK": f"REQ#{deliv['request_id']}", "SK": "META"}),
                    "UpdateExpression": "SET delivered_qty = delivered_qty + :q, #st = :rst, ngo_status_sk = :nsk, updated_at = :ts",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":q": q, ":rst": new_req_st, ":nsk": f"{new_req_st}#{req['created_at']}", ":ts": now}
                    ),
                }
            }
        )
    elif next_status in {"DELIVERY_CANCELLED", "RETURNED"}:
        field_name = "cancelled_qty" if next_status == "DELIVERY_CANCELLED" else "returned_qty"
        new_alloc_st = "CANCELLED" if next_status == "DELIVERY_CANCELLED" else "PARTIALLY_RETURNED"
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.allocations_table,
                    "Key": serialize_item({"PK": f"ALLOC#{deliv['allocation_id']}", "SK": "META"}),
                    "UpdateExpression": f"SET {field_name} = {field_name} + :q, #st = :ast, ngo_status_sk = :nsk, updated_at = :ts",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {":q": q, ":ast": new_alloc_st, ":nsk": f"{new_alloc_st}#{alloc['created_at']}", ":ts": now}
                    ),
                }
            }
        )
        # Restore pending demand on Request so it can be reallocated if still needed
        new_req_alloc = max(0, int(req.get("allocated_qty", 0)) - q)
        new_req_rem = int(req.get("remaining_qty", 0)) + q
        new_req_st = "PARTIALLY_ALLOCATED" if new_req_alloc > 0 else "APPROVED"
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.requests_table,
                    "Key": serialize_item({"PK": f"REQ#{deliv['request_id']}", "SK": "META"}),
                    "UpdateExpression": (
                        "SET allocated_qty = :alloc_q, remaining_qty = :rem_q, "
                        "#st = :rst, ngo_status_sk = :nsk, updated_at = :ts"
                    ),
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": serialize_values(
                        {
                            ":alloc_q": new_req_alloc,
                            ":rem_q": new_req_rem,
                            ":rst": new_req_st,
                            ":nsk": f"{new_req_st}#{req['created_at']}",
                            ":ts": now,
                        }
                    ),
                }
            }
        )

    if release_volunteer:
        transact_items.append(
            {
                "Update": {
                    "TableName": settings.users_table,
                    "Key": serialize_item({"PK": f"USER#{deliv['volunteer_id']}", "SK": "META"}),
                    "UpdateExpression": "SET active_deliveries_count = active_deliveries_count - :one, updated_at = :ts",
                    "ConditionExpression": "active_deliveries_count >= :one",
                    "ExpressionAttributeValues": serialize_values({":one": 1, ":ts": now}),
                }
            }
        )

    execute_transaction(
        transact_items,
        conflict_message="Concurrent delivery or inventory update detected; please refresh.",
    )
    log_event("INFO", "delivery_status_transitioned", delivery_id=norm_id, from_status=current_status, to_status=next_status)
    return snapshot


def confirm_recipient_receipt(
    delivery_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor | None,
    operation_id: str,
) -> dict[str, Any]:
    """Separate recipient-side confirmation workflow (distinct from volunteer DELIVERED status)."""
    norm_id = delivery_id.strip().upper()
    replay = get_idempotent_snapshot(f"DELIV_CONFIRM#{norm_id}", operation_id)
    if replay is not None:
        return replay

    deliv = get_delivery(norm_id)
    if not deliv:
        raise NotFoundError(f"Delivery '{delivery_id}' not found.")

    if deliv["status"] != "DELIVERED":
        raise ConflictError(
            f"Recipient confirmation requires delivery status 'DELIVERED' (current: '{deliv['status']}')."
        )
    if deliv.get("recipient_confirmation_status") in {"CONFIRMED", "ALTERNATIVE_CONFIRMED"}:
        raise ConflictError("Delivery has already been recipient-confirmed.")

    method = require_enum(payload, "method", ALLOWED_CONFIRMATION_METHODS)
    confirmed_by = optional_str(payload, "confirmed_by_name", max_len=200)
    note = optional_str(payload, "note", max_len=500)

    if method in {"CONFIRMATION_CODE", "VERIFICATION_LINK"}:
        code = require_str(payload, "confirmation_code", max_len=20)
        expected_hash = str(deliv.get("confirmation_code_hash", ""))
        if not expected_hash or not hmac.compare_digest(expected_hash, _hash_code(code)):
            raise ForbiddenError("Invalid recipient confirmation code.")
        conf_status = "CONFIRMED"
        responsible = confirmed_by or "Recipient / Verification Code"
    else:
        # SHELTER_REP or AUTHORIZED_FALLBACK requires authenticated Coordinator or assigned Volunteer
        if not actor:
            raise ForbiddenError(f"Authentication is required for '{method}' confirmation.")
        if actor.role == "volunteer" and deliv["volunteer_id"] != actor.user_id:
            raise ForbiddenError("Volunteers can only record shelter confirmation for their own deliveries.")
        if actor.role == "coordinator":
            assert_ngo_access(actor, deliv["ngo_id"])
        if not confirmed_by:
            raise ValidationError("Field 'confirmed_by_name' (e.g., shelter representative) is required.")
        conf_status = "CONFIRMED" if method == "SHELTER_REP" else "ALTERNATIVE_CONFIRMED"
        responsible = f"{confirmed_by} (recorded by {actor.user_id})"

    now = utc_now_iso()
    snapshot = {
        "delivery_id": norm_id,
        "recipient_confirmation_status": conf_status,
        "recipient_confirmation_method": method,
        "recipient_confirmed_by": responsible,
        "recipient_confirmed_at": now,
        "confirmation_note": note,
        "operation_id": operation_id,
    }

    transact_items = [
        build_idempotency_put_item(f"DELIV_CONFIRM#{norm_id}", operation_id, snapshot),
        {
            "Update": {
                "TableName": settings.deliveries_table,
                "Key": serialize_item({"PK": f"DELIV#{norm_id}", "SK": "META"}),
                "UpdateExpression": (
                    "SET recipient_confirmation_status = :cs, "
                    "recipient_confirmation_method = :cm, "
                    "recipient_confirmed_by = :cb, "
                    "recipient_confirmed_at = :ca, "
                    "confirmation_note = :cn, "
                    "updated_at = :ca"
                ),
                "ConditionExpression": "#st = :delivered AND recipient_confirmation_status = :unconf",
                "ExpressionAttributeNames": {"#st": "status"},
                "ExpressionAttributeValues": serialize_values(
                    {
                        ":cs": conf_status,
                        ":cm": method,
                        ":cb": responsible,
                        ":ca": now,
                        ":cn": note,
                        ":delivered": "DELIVERED",
                        ":unconf": "UNCONFIRMED",
                    }
                ),
            }
        },
    ]

    execute_transaction(
        transact_items,
        conflict_message="Delivery confirmation was already recorded concurrently.",
    )
    log_event("INFO", "recipient_confirmed", delivery_id=norm_id, method=method, status=conf_status)
    return snapshot
