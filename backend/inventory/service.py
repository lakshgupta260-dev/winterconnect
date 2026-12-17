"""6-bucket Inventory management service with transaction-safe ledger recording."""

from __future__ import annotations

import uuid
from typing import Any

from boto3.dynamodb.conditions import Key

from inventory.constants import avail_inv_sk, snapshot_buckets
from inventory.ledger import build_movement_put_item
from relief_requests.constants import ALLOWED_CATEGORIES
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
from shared.validation import (
    optional_float_range,
    optional_str,
    require_enum,
    require_non_negative_int,
    require_str,
)


def get_inventory_item(inventory_id: str) -> dict[str, Any] | None:
    resp = get_table(settings.inventory_table).get_item(
        Key={"PK": f"INV#{inventory_id}", "SK": "META"}
    )
    item = resp.get("Item")
    return from_decimal(item) if item else None


def _enrich_inventory_item(item: dict[str, Any]) -> dict[str, Any]:
    enriched = dict(item)
    threshold = int(enriched.get("low_stock_threshold", 10))
    enriched["low_stock_alert"] = int(enriched.get("qty_available", 0)) <= threshold
    return enriched


def list_inventory(
    *,
    actor: Actor,
    category: str | None = None,
    ngo_id: str | None = None,
) -> dict[str, Any]:
    """List warehouse inventory items (Coordinators scoped to their NGO)."""
    table = get_table(settings.inventory_table)

    if actor.role == "coordinator":
        if not actor.ngo_id:
            raise ForbiddenError("Coordinator account is not linked to an NGO.")
        target_ngo = actor.ngo_id
        resp = table.query(
            IndexName="GSI2_NgoInventory",
            KeyConditionExpression=Key("ngo_id").eq(target_ngo),
        )
        items = from_decimal(resp.get("Items", []))
        if category:
            cat = category.strip().upper()
            items = [it for it in items if it.get("category") == cat]
    elif ngo_id:
        resp = table.query(
            IndexName="GSI2_NgoInventory",
            KeyConditionExpression=Key("ngo_id").eq(ngo_id.strip()),
        )
        items = from_decimal(resp.get("Items", []))
        if category:
            cat = category.strip().upper()
            items = [it for it in items if it.get("category") == cat]
    elif category:
        resp = table.query(
            IndexName="GSI1_CategoryAvailable",
            KeyConditionExpression=Key("category").eq(category.strip().upper()),
        )
        items = from_decimal(resp.get("Items", []))
    else:
        items = []
        for cat in sorted(ALLOWED_CATEGORIES):
            r = table.query(
                IndexName="GSI1_CategoryAvailable",
                KeyConditionExpression=Key("category").eq(cat),
            )
            items.extend(from_decimal(r.get("Items", [])))

    enriched = [_enrich_inventory_item(it) for it in items]
    return {"items": enriched, "count": len(enriched)}


def create_inventory(payload: dict[str, Any], *, actor: Actor) -> dict[str, Any]:
    """Create a warehouse inventory record and log initial STOCK_INTAKE if qty > 0."""
    if actor.role == "coordinator":
        if not actor.ngo_id:
            raise ForbiddenError("Coordinator account is not linked to an NGO.")
        ngo_id = actor.ngo_id
    elif actor.role == "admin":
        ngo_id = require_str(payload, "ngo_id", max_len=64)
    else:
        raise ForbiddenError("Only coordinators or admins can create inventory records.")

    warehouse_id = require_str(payload, "warehouse_id", max_len=64).upper()
    warehouse_name = require_str(payload, "warehouse_name", max_len=200)
    category = require_enum(payload, "category", ALLOWED_CATEGORIES)
    unit = optional_str(payload, "unit", max_len=40) or "units"
    initial_qty = require_non_negative_int(payload, "initial_qty", max_val=1_000_000) if "initial_qty" in payload else 0
    low_stock_threshold = (
        require_non_negative_int(payload, "low_stock_threshold", max_val=100_000)
        if "low_stock_threshold" in payload
        else 10
    )

    lat = optional_float_range(payload, "lat", min_val=-90.0, max_val=90.0)
    lng = optional_float_range(payload, "lng", min_val=-180.0, max_val=180.0)
    if (lat is None) != (lng is None):
        raise ValidationError("Both 'lat' and 'lng' must be provided together.")

    inventory_id = f"{ngo_id}-{warehouse_id}-{category}"
    now = utc_now_iso()
    inv_item: dict[str, Any] = {
        "PK": f"INV#{inventory_id}",
        "SK": "META",
        "inventory_id": inventory_id,
        "ngo_id": ngo_id,
        "warehouse_id": warehouse_id,
        "warehouse_name": warehouse_name,
        "wh_cat_sk": f"{warehouse_id}#{category}",
        "category": category,
        "avail_inv_sk": avail_inv_sk(initial_qty, inventory_id),
        "unit": unit,
        "lat": lat,
        "lng": lng,
        "qty_available": initial_qty,
        "qty_allocated": 0,
        "qty_picked_up": 0,
        "qty_in_transit": 0,
        "qty_delivered": 0,
        "qty_return_pending": 0,
        "qty_total": initial_qty,
        "low_stock_threshold": low_stock_threshold,
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }

    transact_items: list[dict[str, Any]] = [
        {
            "Put": {
                "TableName": settings.inventory_table,
                "Item": serialize_item(inv_item),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        }
    ]
    if initial_qty > 0:
        prev = {
            "qty_available": 0,
            "qty_allocated": 0,
            "qty_picked_up": 0,
            "qty_in_transit": 0,
            "qty_delivered": 0,
            "qty_return_pending": 0,
            "qty_total": 0,
        }
        new_st = snapshot_buckets(inv_item)
        transact_items.append(
            build_movement_put_item(
                operation_id=f"INIT-{uuid.uuid4().hex[:10]}",
                inventory_id=inventory_id,
                movement_type="STOCK_INTAKE",
                quantity=initial_qty,
                previous_state=prev,
                new_state=new_st,
                actor_id=actor.user_id,
                actor_role=actor.role,
                reason="Initial warehouse inventory setup",
                timestamp=now,
            )
        )

    execute_transaction(
        transact_items,
        conflict_message=f"Inventory record '{inventory_id}' already exists.",
    )
    return _enrich_inventory_item(inv_item)


def adjust_inventory(
    inventory_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    operation_id: str,
) -> dict[str, Any]:
    """Perform an audited, idempotent STOCK_INTAKE or ADJUSTMENT on available stock."""
    replay = get_idempotent_snapshot("INV_ADJ", operation_id)
    if replay is not None:
        return replay

    inv = get_inventory_item(inventory_id)
    if not inv:
        raise NotFoundError(f"Inventory '{inventory_id}' not found.")
    assert_ngo_access(actor, inv.get("ngo_id"))

    raw_delta = payload.get("delta_available")
    if isinstance(raw_delta, bool) or not isinstance(raw_delta, int) or raw_delta == 0:
        raise ValidationError("Field 'delta_available' must be a non-zero integer.")

    reason = require_str(payload, "reason", max_len=500)
    movement_type = "STOCK_INTAKE" if raw_delta > 0 else "ADJUSTMENT"
    if payload.get("movement_type") is not None:
        movement_type = require_enum(payload, "movement_type", {"STOCK_INTAKE", "ADJUSTMENT"})
        if movement_type == "STOCK_INTAKE" and raw_delta < 0:
            raise ValidationError("STOCK_INTAKE requires a positive 'delta_available'.")

    prev_snap = snapshot_buckets(inv)
    new_available = prev_snap["qty_available"] + raw_delta
    new_total = prev_snap["qty_total"] + raw_delta
    if new_available < 0 or new_total < 0:
        raise ConflictError(
            "Adjustment would result in negative available inventory.",
            details={"qty_available": prev_snap["qty_available"], "delta": raw_delta},
        )

    new_snap = dict(prev_snap)
    new_snap["qty_available"] = new_available
    new_snap["qty_total"] = new_total

    now = utc_now_iso()
    expected_version = int(inv["version"])
    new_avail_sk = avail_inv_sk(new_available, inventory_id)

    update_expr = (
        "SET qty_available = :new_avail, qty_total = :new_tot, "
        "avail_inv_sk = :avail_sk, version = version + :one, updated_at = :ts"
    )
    cond_expr = "version = :exp_ver AND qty_available = :exp_avail"
    expr_vals: dict[str, Any] = {
        ":new_avail": new_available,
        ":new_tot": new_total,
        ":avail_sk": new_avail_sk,
        ":one": 1,
        ":ts": now,
        ":exp_ver": expected_version,
        ":exp_avail": prev_snap["qty_available"],
    }
    if "low_stock_threshold" in payload:
        thresh = require_non_negative_int(payload, "low_stock_threshold", max_val=100_000)
        update_expr += ", low_stock_threshold = :thresh"
        expr_vals[":thresh"] = thresh

    updated_preview = _enrich_inventory_item(
        {
            **inv,
            **new_snap,
            "avail_inv_sk": new_avail_sk,
            "version": expected_version + 1,
            "updated_at": now,
            "low_stock_threshold": expr_vals.get(":thresh", inv.get("low_stock_threshold", 10)),
        }
    )
    snapshot = {"inventory": updated_preview, "operation_id": operation_id}

    transact_items = [
        build_idempotency_put_item("INV_ADJ", operation_id, snapshot),
        {
            "Update": {
                "TableName": settings.inventory_table,
                "Key": serialize_item({"PK": f"INV#{inventory_id}", "SK": "META"}),
                "UpdateExpression": update_expr,
                "ConditionExpression": cond_expr,
                "ExpressionAttributeValues": serialize_values(expr_vals),
            }
        },
        build_movement_put_item(
            operation_id=operation_id,
            inventory_id=inventory_id,
            movement_type=movement_type,
            quantity=abs(raw_delta),
            previous_state=prev_snap,
            new_state=new_snap,
            actor_id=actor.user_id,
            actor_role=actor.role,
            reason=reason,
            timestamp=now,
        ),
    ]

    execute_transaction(
        transact_items,
        conflict_message="Concurrent inventory modification detected; please refresh and retry.",
    )
    return snapshot
