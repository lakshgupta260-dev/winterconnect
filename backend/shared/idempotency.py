"""Idempotency helpers backed by WinterConnect_SystemControl."""

from __future__ import annotations

import time
from typing import Any

from shared.config import settings
from shared.db import from_decimal, get_table, serialize_item, utc_now_iso
from shared.errors import ValidationError


def extract_idempotency_key(
    event: dict[str, Any],
    body: dict[str, Any] | None = None,
    *,
    required: bool = False,
) -> str | None:
    """Read Idempotency-Key header (case-insensitive) or operation_id from body."""
    headers = event.get("headers") or {}
    key = None
    for h_key, h_val in headers.items():
        if h_key.lower() == "idempotency-key" and h_val:
            key = str(h_val).strip()
            break
    if not key and body and body.get("operation_id"):
        key = str(body["operation_id"]).strip()

    if required and not key:
        raise ValidationError("Idempotency-Key header or operation_id is required.")
    return key


def get_idempotent_snapshot(scope: str, operation_id: str) -> dict[str, Any] | None:
    """Return a previously committed response snapshot if this operation_id already ran."""
    pk = f"IDEMP#{scope}#{operation_id}"
    resp = get_table(settings.system_control_table).get_item(Key={"PK": pk, "SK": "META"})
    item = resp.get("Item")
    if not item:
        return None
    return from_decimal(item.get("response_snapshot", {}))


def build_idempotency_put_item(
    scope: str,
    operation_id: str,
    response_snapshot: dict[str, Any],
    *,
    ttl_days: int = 30,
) -> dict[str, Any]:
    """Build a conditional TransactWriteItems Put ensuring operation_id executes at most once."""
    ttl_epoch = int(time.time()) + ttl_days * 86400
    item = {
        "PK": f"IDEMP#{scope}#{operation_id}",
        "SK": "META",
        "scope": scope,
        "operation_id": operation_id,
        "response_snapshot": response_snapshot,
        "created_at": utc_now_iso(),
        "ttl": ttl_epoch,
    }
    return {
        "Put": {
            "TableName": settings.system_control_table,
            "Item": serialize_item(item),
            "ConditionExpression": "attribute_not_exists(PK)",
        }
    }
