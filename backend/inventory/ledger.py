"""Immutable Inventory Movement Ledger helpers."""

from __future__ import annotations

from typing import Any

from boto3.dynamodb.conditions import Key

from inventory.constants import ALLOWED_MOVEMENT_TYPES, verify_reconciliation_invariant
from shared.auth import Actor, assert_ngo_access
from shared.config import settings
from shared.db import from_decimal, get_table, serialize_item, utc_now_iso
from shared.errors import NotFoundError, ValidationError


def build_movement_put_item(
    *,
    operation_id: str,
    inventory_id: str,
    movement_type: str,
    quantity: int,
    previous_state: dict[str, int],
    new_state: dict[str, int],
    actor_id: str,
    actor_role: str,
    reason: str,
    request_id: str | None = None,
    allocation_id: str | None = None,
    delivery_id: str | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Build a TransactWriteItems Put for an immutable InventoryMovements entry."""
    if movement_type not in ALLOWED_MOVEMENT_TYPES:
        raise ValidationError(f"Unsupported movement_type '{movement_type}'.")
    if quantity <= 0:
        raise ValidationError("Movement quantity must be positive.")
    if not verify_reconciliation_invariant(new_state):
        raise ValidationError(
            "Inventory reconciliation invariant violated in movement new_state.",
            details={"new_state": new_state},
        )

    ts = timestamp or utc_now_iso()
    record: dict[str, Any] = {
        "PK": f"INV#{inventory_id}",
        "SK": f"{ts}#{operation_id}",
        "operation_id": operation_id,
        "inventory_id": inventory_id,
        "movement_type": movement_type,
        "quantity": int(quantity),
        "previous_state": previous_state,
        "new_state": new_state,
        "actor_id": actor_id,
        "actor_role": actor_role,
        "timestamp": ts,
        "reason": reason,
    }
    if request_id:
        record["request_id"] = request_id
    if allocation_id:
        record["allocation_id"] = allocation_id
    if delivery_id:
        record["delivery_id"] = delivery_id

    return {
        "Put": {
            "TableName": settings.movements_table,
            "Item": serialize_item(record),
            "ConditionExpression": "attribute_not_exists(SK)",
        }
    }


def list_inventory_movements(inventory_id: str, *, actor: Actor, limit: int = 50) -> dict[str, Any]:
    """Query the immutable movement ledger for an inventory record."""
    inv = get_table(settings.inventory_table).get_item(
        Key={"PK": f"INV#{inventory_id}", "SK": "META"}
    ).get("Item")
    if not inv:
        raise NotFoundError(f"Inventory '{inventory_id}' not found.")
    assert_ngo_access(actor, inv.get("ngo_id"))

    resp = get_table(settings.movements_table).query(
        KeyConditionExpression=Key("PK").eq(f"INV#{inventory_id}"),
        ScanIndexForward=False,
        Limit=max(1, min(limit, 200)),
    )
    items = from_decimal(resp.get("Items", []))
    return {"inventory_id": inventory_id, "items": items, "count": len(items)}
