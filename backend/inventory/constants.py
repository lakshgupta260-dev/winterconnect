"""Inventory constants, 6-bucket invariants, and GSI key helpers."""

from __future__ import annotations

from typing import Any

BUCKETS = (
    "qty_available",
    "qty_allocated",
    "qty_picked_up",
    "qty_in_transit",
    "qty_delivered",
    "qty_return_pending",
)

ALLOWED_MOVEMENT_TYPES = {
    "STOCK_INTAKE",
    "RESERVATION",
    "PICKUP",
    "TRANSIT",
    "DELIVERY",
    "RETURN_INITIATED",
    "RETURN_CONFIRMED",
    "TRANSFER_OUT",
    "TRANSFER_IN",
    "CANCELLATION",
    "ADJUSTMENT",
}


def avail_inv_sk(qty_available: int, inventory_id: str) -> str:
    """Zero-padded sort key for GSI1_CategoryAvailable."""
    return f"{max(0, int(qty_available)):06d}#{inventory_id}"


def snapshot_buckets(inv_item: dict[str, Any]) -> dict[str, int]:
    """Return a clean dict of all 6 mutually exclusive inventory buckets + total."""
    snap = {b: int(inv_item.get(b, 0)) for b in BUCKETS}
    snap["qty_total"] = int(inv_item.get("qty_total", sum(snap.values())))
    return snap


def verify_reconciliation_invariant(inv_item: dict[str, Any]) -> bool:
    """Verify no negative buckets and Total = sum of the 6 mutually exclusive buckets."""
    values = [int(inv_item.get(b, 0)) for b in BUCKETS]
    if any(v < 0 for v in values):
        return False
    return sum(values) == int(inv_item.get("qty_total", -1))
