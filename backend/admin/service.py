"""Admin-only user/NGO management, real DB analytics, and audit logs.

NOTE: All analytics are computed strictly from DynamoDB tables (never hardcoded).
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key

from relief_requests.constants import ALLOWED_CATEGORIES
from shared.auth import Actor, VALID_ROLES
from shared.config import settings
from shared.db import from_decimal, get_table, to_decimal, utc_now_iso
from shared.errors import ConflictError, NotFoundError, ValidationError
from shared.logging_utils import log_event
from shared.validation import optional_float_range, optional_str, require_enum, require_str, validate_e164_phone


def _write_audit_log(*, actor: Actor, action: str, target_id: str, details: dict[str, Any]) -> dict[str, Any]:
    now = utc_now_iso()
    date_part = now[:10]
    audit_id = uuid.uuid4().hex[:10]
    item = {
        "PK": f"AUDIT#{date_part}",
        "SK": f"{now}#{audit_id}",
        "audit_id": audit_id,
        "action": action,
        "target_id": target_id,
        "actor_id": actor.user_id,
        "actor_role": actor.role,
        "details": details,
        "timestamp": now,
    }
    get_table(settings.system_control_table).put_item(Item=to_decimal(item))
    return item


def _scan_all(table_name: str, *, filter_expr: Any = None) -> list[dict[str, Any]]:
    table = get_table(table_name)
    kwargs: dict[str, Any] = {}
    if filter_expr is not None:
        kwargs["FilterExpression"] = filter_expr
    items: list[dict[str, Any]] = []
    while True:
        resp = table.scan(**kwargs)
        items.extend(from_decimal(resp.get("Items", [])))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key
    return items


def list_users(*, role: str | None = None, ngo_id: str | None = None) -> dict[str, Any]:
    """List platform users (Admins, Coordinators, Volunteers)."""
    table = get_table(settings.users_table)
    if ngo_id:
        kce = Key("ngo_id").eq(ngo_id.strip())
        if role:
            kce = kce & Key("role_user_sk").begins_with(f"{role.strip().upper()}#")
        items = from_decimal(table.query(IndexName="GSI2_NgoUsers", KeyConditionExpression=kce).get("Items", []))
    else:
        items = _scan_all(settings.users_table)
        if role:
            norm_role = role.strip().lower()
            items = [u for u in items if str(u.get("role", "")).lower() == norm_role]

    sanitized = []
    for u in items:
        c = dict(u)
        c.pop("whatsapp_otp_hash", None)
        sanitized.append(c)
    return {"items": sanitized, "count": len(sanitized)}


def provision_user(
    payload: dict[str, Any],
    *,
    actor: Actor,
    cognito_client: Any | None = None,
) -> dict[str, Any]:
    """Securely provision a Coordinator, Volunteer, or Admin user record."""
    user_id = optional_str(payload, "user_id", max_len=128) or f"usr-{uuid.uuid4().hex[:10]}"
    email = require_str(payload, "email", max_len=200).lower()
    name = require_str(payload, "name", max_len=200)
    role = require_enum(payload, "role", VALID_ROLES, uppercase=False)
    ngo_id = optional_str(payload, "ngo_id", max_len=64)
    if role in {"coordinator", "volunteer"} and not ngo_id:
        raise ValidationError(f"Field 'ngo_id' is required for role '{role}'.")

    phone = optional_str(payload, "phone_number", max_len=20)
    if phone:
        phone = validate_e164_phone(phone, field="phone_number")

    users_table = get_table(settings.users_table)
    existing = users_table.get_item(Key={"PK": f"USER#{user_id}", "SK": "META"}).get("Item")
    if existing:
        raise ConflictError(f"User '{user_id}' already exists.")

    cognito_provisioned = False
    pool_id = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
    should_provision_cognito = (
        payload.get("provision_cognito") is True
        if "provision_cognito" in payload
        else bool(pool_id)
    )
    if should_provision_cognito and pool_id:
        client = cognito_client or boto3.client("cognito-idp", region_name=settings.aws_region)
        attrs = [{"Name": "email", "Value": email}, {"Name": "name", "Value": name}]
        if ngo_id:
            attrs.append({"Name": "custom:ngo_id", "Value": ngo_id})
        resp = client.admin_create_user(UserPoolId=pool_id, Username=email, UserAttributes=attrs)
        cognito_sub = next(
            (a["Value"] for a in resp.get("User", {}).get("Attributes", []) if a["Name"] == "sub"),
            None,
        )
        if cognito_sub:
            user_id = cognito_sub
        client.admin_add_user_to_group(UserPoolId=pool_id, Username=email, GroupName=role)
        cognito_provisioned = True

    now = utc_now_iso()
    item: dict[str, Any] = {
        "PK": f"USER#{user_id}",
        "SK": "META",
        "user_id": user_id,
        "email": email,
        "name": name,
        "role": role,
        "ngo_id": ngo_id,
        "role_user_sk": f"{role.upper()}#{user_id}",
        "phone_number": phone,
        "active": bool(payload.get("active", True)),
        "availability": "AVAILABLE" if role == "volunteer" else None,
        "active_deliveries_count": 0,
        "max_concurrent_deliveries": int(payload.get("max_concurrent_deliveries", 3)),
        "cognito_provisioned": cognito_provisioned,
        "created_at": now,
        "updated_at": now,
    }
    if ngo_id is None:
        item.pop("ngo_id")
    users_table.put_item(Item=to_decimal(item), ConditionExpression="attribute_not_exists(PK)")
    _write_audit_log(actor=actor, action="USER_PROVISIONED", target_id=user_id, details={"role": role, "ngo_id": ngo_id})
    log_event("INFO", "admin_user_provisioned", user_id=user_id, role=role)
    return item


def update_user(user_id: str, payload: dict[str, Any], *, actor: Actor) -> dict[str, Any]:
    """Update user role, NGO association, or active status."""
    table = get_table(settings.users_table)
    existing = table.get_item(Key={"PK": f"USER#{user_id}", "SK": "META"}).get("Item")
    if not existing:
        raise NotFoundError(f"User '{user_id}' not found.")

    set_parts = ["updated_at = :ts"]
    vals: dict[str, Any] = {":ts": utc_now_iso()}

    if "role" in payload:
        new_role = require_enum(payload, "role", VALID_ROLES, uppercase=False)
        set_parts.extend(["#rl = :role", "role_user_sk = :rusk"])
        vals[":role"] = new_role
        vals[":rusk"] = f"{new_role.upper()}#{user_id}"
    if "ngo_id" in payload:
        ngo_val = optional_str(payload, "ngo_id", max_len=64)
        if ngo_val:
            set_parts.append("ngo_id = :ngo")
            vals[":ngo"] = ngo_val
    if "active" in payload:
        if not isinstance(payload["active"], bool):
            raise ValidationError("Field 'active' must be a boolean.")
        set_parts.append("active = :act")
        vals[":act"] = payload["active"]
    if "availability" in payload:
        avail = require_enum(payload, "availability", {"AVAILABLE", "BUSY", "OFFLINE"})
        set_parts.append("availability = :av")
        vals[":av"] = avail

    kwargs: dict[str, Any] = {
        "Key": {"PK": f"USER#{user_id}", "SK": "META"},
        "UpdateExpression": "SET " + ", ".join(set_parts),
        "ExpressionAttributeValues": to_decimal(vals),
        "ReturnValues": "ALL_NEW",
    }
    if ":role" in vals:
        kwargs["ExpressionAttributeNames"] = {"#rl": "role"}

    updated = from_decimal(table.update_item(**kwargs)["Attributes"])
    updated.pop("whatsapp_otp_hash", None)
    _write_audit_log(actor=actor, action="USER_UPDATED", target_id=user_id, details=payload)
    return updated


def approve_coordinator_registration(
    user_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
    cognito_client: Any | None = None,
) -> dict[str, Any]:
    """Admin-only approval/rejection of a pending NGO Coordinator registration."""
    normalized_payload = dict(payload or {})
    if not normalized_payload.get("decision"):
        normalized_payload["decision"] = "APPROVE"
    decision = require_enum(normalized_payload, "decision", {"APPROVE", "REJECT"})
    reason = optional_str(normalized_payload, "reason", max_len=500)

    table = get_table(settings.users_table)
    existing = table.get_item(Key={"PK": f"USER#{user_id}", "SK": "META"}).get("Item")
    if not existing:
        raise NotFoundError(f"User '{user_id}' not found.")

    role = str(existing.get("role", "")).lower()
    if role != "coordinator":
        raise ValidationError("Only NGO coordinator registrations can be processed by this endpoint.")

    ngo_id = str(existing.get("ngo_id") or "").strip().upper()
    if not ngo_id:
        raise ValidationError("Coordinator account does not have a valid ngo_id.")

    current_status = str(existing.get("approval_status", "APPROVED")).upper()
    now = utc_now_iso()

    if decision == "APPROVE":
        ngo_item = get_table(settings.ngos_table).get_item(Key={"PK": f"NGO#{ngo_id}", "SK": "META"}).get("Item")
        if not ngo_item:
            raise NotFoundError(f"NGO '{ngo_id}' must be registered before approving coordinator.")

        # Idempotent replay if already approved
        if current_status == "APPROVED" and bool(existing.get("active", False)) and bool(
            existing.get("cognito_provisioned", False)
        ):
            sanitized = from_decimal(dict(existing))
            sanitized.pop("whatsapp_otp_hash", None)
            sanitized["already_approved"] = True
            return sanitized

        pool_id = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
        cognito_username = str(existing.get("cognito_username") or existing.get("email") or user_id)
        cognito_synced = bool(existing.get("cognito_provisioned", False))
        if pool_id:
            client = cognito_client or boto3.client("cognito-idp", region_name=settings.aws_region)
            client.admin_add_user_to_group(
                UserPoolId=pool_id,
                Username=cognito_username,
                GroupName="coordinator",
            )
            cognito_synced = True

        updated = from_decimal(
            table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": "META"},
                UpdateExpression=(
                    "SET approval_status = :st, active = :act, cognito_provisioned = :cp, "
                    "approved_by = :by, approved_at = :ts, updated_at = :ts"
                ),
                ExpressionAttributeValues=to_decimal(
                    {
                        ":st": "APPROVED",
                        ":act": True,
                        ":cp": cognito_synced,
                        ":by": actor.user_id,
                        ":ts": now,
                    }
                ),
                ReturnValues="ALL_NEW",
            )["Attributes"]
        )
        updated.pop("whatsapp_otp_hash", None)
        _write_audit_log(
            actor=actor,
            action="COORDINATOR_APPROVED",
            target_id=user_id,
            details={"ngo_id": ngo_id, "reason": reason},
        )
        log_event("INFO", "admin_coordinator_approved", user_id=user_id, ngo_id=ngo_id, admin_id=actor.user_id)
        return updated

    # REJECT path (idempotent if already rejected)
    if current_status == "REJECTED":
        sanitized = from_decimal(dict(existing))
        sanitized.pop("whatsapp_otp_hash", None)
        return sanitized

    updated = from_decimal(
        table.update_item(
            Key={"PK": f"USER#{user_id}", "SK": "META"},
            UpdateExpression=(
                "SET approval_status = :st, active = :act, rejected_by = :by, "
                "rejected_at = :ts, rejection_reason = :rs, updated_at = :ts"
            ),
            ExpressionAttributeValues=to_decimal(
                {
                    ":st": "REJECTED",
                    ":act": False,
                    ":by": actor.user_id,
                    ":ts": now,
                    ":rs": reason,
                }
            ),
            ReturnValues="ALL_NEW",
        )["Attributes"]
    )
    updated.pop("whatsapp_otp_hash", None)
    _write_audit_log(
        actor=actor,
        action="COORDINATOR_REJECTED",
        target_id=user_id,
        details={"ngo_id": ngo_id, "reason": reason},
    )
    return updated


def list_ngos() -> dict[str, Any]:
    items = _scan_all(settings.ngos_table)
    return {"items": items, "count": len(items)}


def register_ngo(payload: dict[str, Any], *, actor: Actor) -> dict[str, Any]:
    """Create/register an NGO profile or warehouse location."""
    ngo_id = require_str(payload, "ngo_id", max_len=64).upper()
    name = require_str(payload, "name", max_len=200)
    address = optional_str(payload, "address", max_len=500)
    lat = optional_float_range(payload, "lat", min_val=-90.0, max_val=90.0)
    lng = optional_float_range(payload, "lng", min_val=-180.0, max_val=180.0)
    now = utc_now_iso()

    item = {
        "PK": f"NGO#{ngo_id}",
        "SK": "META",
        "ngo_id": ngo_id,
        "name": name,
        "verified": bool(payload.get("verified", True)),
        "address": address,
        "lat": lat,
        "lng": lng,
        "created_at": now,
        "updated_at": now,
    }
    get_table(settings.ngos_table).put_item(Item=to_decimal(item))
    _write_audit_log(actor=actor, action="NGO_REGISTERED", target_id=ngo_id, details={"name": name})
    return item


def get_platform_analytics() -> dict[str, Any]:
    """Compute real database-driven analytics across Requests, Inventory, Deliveries, and Users."""
    # 1. Requests metrics
    req_metas = [r for r in _scan_all(settings.requests_table) if r.get("SK") == "META"]
    total_requests = len(req_metas)
    pending_requests = sum(1 for r in req_metas if r.get("status") in {"RECEIVED", "UNDER_REVIEW", "INFO_REQUESTED"})
    approved_requests = sum(1 for r in req_metas if r.get("status") in {"APPROVED", "PARTIALLY_ALLOCATED", "ALLOCATED", "DELIVERY_IN_PROGRESS"})
    rejected_requests = sum(1 for r in req_metas if r.get("status") == "REJECTED")
    delivered_requests = sum(1 for r in req_metas if r.get("status") == "DELIVERED")
    partially_fulfilled_requests = sum(1 for r in req_metas if r.get("status") in {"PARTIALLY_ALLOCATED", "PARTIALLY_FULFILLED"})
    high_priority_requests = sum(1 for r in req_metas if r.get("priority", r.get("urgency_reported")) in {"HIGH", "CRITICAL"})

    # 2. Inventory metrics
    inv_items = _scan_all(settings.inventory_table)
    available_supplies = sum(int(i.get("qty_available", 0)) for i in inv_items)
    allocated_supplies = sum(int(i.get("qty_allocated", 0)) for i in inv_items)
    picked_up_supplies = sum(int(i.get("qty_picked_up", 0)) for i in inv_items)
    in_transit_supplies = sum(int(i.get("qty_in_transit", 0)) for i in inv_items)
    delivered_supplies = sum(int(i.get("qty_delivered", 0)) for i in inv_items)
    return_pending_supplies = sum(int(i.get("qty_return_pending", 0)) for i in inv_items)
    total_supplies = sum(int(i.get("qty_total", 0)) for i in inv_items)
    low_stock_alerts = sum(
        1 for i in inv_items if int(i.get("qty_available", 0)) <= int(i.get("low_stock_threshold", 10))
    )

    # 3. Deliveries & Volunteer metrics
    deliveries = _scan_all(settings.deliveries_table)
    pending_deliveries = sum(1 for d in deliveries if d.get("status") == "ASSIGNED")
    deliveries_in_progress = sum(1 for d in deliveries if d.get("status") in {"PICKED_UP", "OUT_FOR_DELIVERY"})
    completed_deliveries = sum(1 for d in deliveries if d.get("status") == "DELIVERED")
    recipient_confirmations = sum(
        1 for d in deliveries if d.get("recipient_confirmation_status") in {"CONFIRMED", "ALTERNATIVE_CONFIRMED"}
    )

    users = _scan_all(settings.users_table)
    volunteers = [u for u in users if str(u.get("role", "")).lower() == "volunteer" and u.get("active", True)]
    volunteers_assigned = sum(1 for v in volunteers if int(v.get("active_deliveries_count", 0)) > 0)

    # 4. Impact Dashboard metrics (strictly DB-derived)
    blankets_distributed = sum(
        int(d.get("quantity", 0))
        for d in deliveries
        if d.get("status") == "DELIVERED" and d.get("category") == "BLANKETS"
    )
    delivered_req_ids = {d["request_id"] for d in deliveries if d.get("status") == "DELIVERED"}
    people_assisted = sum(
        int(r.get("people_affected", 0))
        for r in req_metas
        if r.get("request_id") in delivered_req_ids or int(r.get("delivered_qty", 0)) > 0
    )

    return {
        "generated_at": utc_now_iso(),
        "requests": {
            "total_requests": total_requests,
            "pending_requests": pending_requests,
            "approved_requests": approved_requests,
            "rejected_requests": rejected_requests,
            "high_priority_requests": high_priority_requests,
            "delivered_requests": delivered_requests,
            "partially_fulfilled_requests": partially_fulfilled_requests,
        },
        "inventory": {
            "total_supplies": total_supplies,
            "available_supplies": available_supplies,
            "allocated_supplies": allocated_supplies,
            "picked_up_supplies": picked_up_supplies,
            "in_transit_supplies": in_transit_supplies,
            "delivered_supplies": delivered_supplies,
            "return_pending_supplies": return_pending_supplies,
            "low_stock_alerts": low_stock_alerts,
        },
        "deliveries": {
            "volunteers_total": len(volunteers),
            "volunteers_assigned": volunteers_assigned,
            "pending_deliveries": pending_deliveries,
            "deliveries_in_progress": deliveries_in_progress,
            "completed_deliveries": completed_deliveries,
            "recipient_confirmations": recipient_confirmations,
        },
        "impact": {
            "requests_received": total_requests,
            "requests_fulfilled": delivered_requests,
            "pending_requests": pending_requests,
            "blankets_distributed": blankets_distributed,
            "people_assisted": people_assisted,
        },
    }


def list_audit_logs(*, date_str: str | None = None, limit: int = 100) -> dict[str, Any]:
    """Query Admin audit logs for a given UTC date (default today)."""
    target_date = date_str.strip() if date_str else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resp = get_table(settings.system_control_table).query(
        KeyConditionExpression=Key("PK").eq(f"AUDIT#{target_date}"),
        ScanIndexForward=False,
        Limit=max(1, min(limit, 200)),
    )
    items = from_decimal(resp.get("Items", []))
    return {"date": target_date, "items": items, "count": len(items)}
