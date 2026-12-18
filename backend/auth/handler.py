"""AWS Lambda handlers for Cognito self-registered profiles and authoritative session lookup.

SECURITY:
- Protected by API Gateway CognitoAuthorizer (`sub` comes strictly from verified JWT).
- Public Admin self-registration is strictly blocked (HTTP 403).
- Volunteer self-registration requires Cognito OTP verification and assigns `volunteer` group.
- NGO Coordinator self-registration validates NGO existence, creates `PENDING_APPROVAL`,
  does NOT assign the `coordinator` Cognito group until an Admin approves it.
- Prevents role escalation on already-provisioned user records.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import boto3

from shared.auth import _extract_claims, _parse_groups, require_actor
from shared.config import settings
from shared.db import from_decimal, get_table, to_decimal, utc_now_iso
from shared.errors import AuthenticationError, ConflictError, ForbiddenError, NotFoundError, ValidationError
from shared.logging_utils import log_event
from shared.responses import created, error_response, ok
from shared.validation import optional_str, parse_json_body, require_str, validate_e164_phone

SELF_REGISTER_ROLES = {"volunteer", "coordinator"}
PENDING_COORDINATOR_MSG = "Your coordinator registration is awaiting Admin approval."


def _verify_ngo_exists(ngo_id: str) -> dict[str, Any]:
    ngo_item = get_table(settings.ngos_table).get_item(Key={"PK": f"NGO#{ngo_id}", "SK": "META"}).get("Item")
    if not ngo_item:
        raise NotFoundError(f"NGO '{ngo_id}' does not exist. Ask an Admin to register the NGO first.")
    if ngo_item.get("verified") is False:
        raise ForbiddenError(f"NGO '{ngo_id}' is not verified.")
    return from_decimal(ngo_item)


def complete_self_registration(
    *,
    claims: dict[str, Any],
    payload: dict[str, Any],
    cognito_client: Any | None = None,
) -> tuple[dict[str, Any], bool]:
    """Finalize DynamoDB profile (and Cognito group for volunteers only).

    Returns (profile_dict, newly_created).
    """
    user_id = str(claims["sub"]).strip()
    email = str(claims.get("email", "")).strip().lower()
    if not email:
        raise ValidationError("Verified Cognito email claim is required.")

    groups = _parse_groups(claims.get("cognito:groups"))
    if "admin" in groups:
        raise ForbiddenError("Provisioned admin accounts cannot be modified via self-registration.")

    raw_role = require_str(payload, "role", max_len=32).lower()
    if raw_role == "admin":
        raise ForbiddenError("Public admin self-registration is disabled.")
    if raw_role not in SELF_REGISTER_ROLES:
        raise ValidationError(
            "Field 'role' must be one of: volunteer, coordinator.",
            details={"allowed_roles": sorted(SELF_REGISTER_ROLES)},
        )

    ngo_id = require_str(payload, "ngo_id", max_len=64).upper()
    name = optional_str(payload, "name", max_len=200) or str(claims.get("name", "")).strip() or email
    phone = optional_str(payload, "phone_number", max_len=20)
    if phone:
        phone = validate_e164_phone(phone, field="phone_number")

    # Verify target NGO exists before modifying Cognito or UsersTable
    _verify_ngo_exists(ngo_id)

    users_table = get_table(settings.users_table)
    existing = users_table.get_item(Key={"PK": f"USER#{user_id}", "SK": "META"}).get("Item")
    if existing:
        existing_role = str(existing.get("role", "")).lower()
        if existing_role == "admin" or existing_role != raw_role:
            raise ConflictError("Account already exists with a different operational role.")
        sanitized = from_decimal(dict(existing))
        sanitized.pop("whatsapp_otp_hash", None)
        if existing_role == "coordinator" and str(sanitized.get("approval_status", "")).upper() == "PENDING_APPROVAL":
            sanitized["message"] = PENDING_COORDINATOR_MSG
        return sanitized, False

    pool_id = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
    cognito_username = str(claims.get("cognito:username") or email)

    # Only volunteers receive immediate Cognito group assignment after OTP verification.
    # Coordinators MUST wait for Admin approval before receiving the coordinator group.
    assign_group_now = raw_role == "volunteer"
    cognito_synced = False
    if assign_group_now and pool_id:
        client = cognito_client or boto3.client("cognito-idp", region_name=settings.aws_region)
        client.admin_add_user_to_group(
            UserPoolId=pool_id,
            Username=cognito_username,
            GroupName="volunteer",
        )
        cognito_synced = True

    is_coordinator = raw_role == "coordinator"
    approval_status = "PENDING_APPROVAL" if is_coordinator else "APPROVED"
    is_active = not is_coordinator

    now = utc_now_iso()
    item: dict[str, Any] = {
        "PK": f"USER#{user_id}",
        "SK": "META",
        "user_id": user_id,
        "email": email,
        "cognito_username": cognito_username,
        "name": name,
        "role": raw_role,
        "ngo_id": ngo_id,
        "role_user_sk": f"{raw_role.upper()}#{user_id}",
        "phone_number": phone,
        "active": is_active,
        "approval_status": approval_status,
        "availability": "AVAILABLE" if raw_role == "volunteer" else None,
        "active_deliveries_count": 0,
        "max_concurrent_deliveries": 3,
        "cognito_provisioned": cognito_synced,
        "self_registered": True,
        "created_at": now,
        "updated_at": now,
    }
    users_table.put_item(Item=to_decimal(item), ConditionExpression="attribute_not_exists(PK)")

    audit_id = uuid.uuid4().hex[:10]
    audit_action = "COORDINATOR_REGISTRATION_REQUESTED" if is_coordinator else "VOLUNTEER_SELF_REGISTERED"
    get_table(settings.system_control_table).put_item(
        Item=to_decimal(
            {
                "PK": f"AUDIT#{now[:10]}",
                "SK": f"{now}#{audit_id}",
                "audit_id": audit_id,
                "action": audit_action,
                "target_id": user_id,
                "actor_id": user_id,
                "actor_role": raw_role,
                "details": {"role": raw_role, "ngo_id": ngo_id, "approval_status": approval_status},
                "timestamp": now,
            }
        )
    )
    log_event("INFO", audit_action.lower(), user_id=user_id, role=raw_role, ngo_id=ngo_id)

    response_payload = dict(item)
    if is_coordinator:
        response_payload["message"] = PENDING_COORDINATOR_MSG
    return response_payload, True


def complete_profile_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    try:
        claims = _extract_claims(event)
        if not claims:
            raise AuthenticationError("Valid Cognito authentication is required.")
        body = parse_json_body(event)
        profile, is_new = complete_self_registration(claims=claims, payload=body)
        return created(profile) if is_new else ok(profile)
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "complete_profile_error", error=str(exc))
        return error_response(exc, request_id=(event.get("requestContext") or {}).get("requestId"))


def get_me_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """Return authoritative authenticated user profile (blocks pending/inactive/mismatched accounts)."""
    try:
        actor = require_actor(event)
        user_item = get_table(settings.users_table).get_item(
            Key={"PK": f"USER#{actor.user_id}", "SK": "META"}
        ).get("Item") or {}
        whatsapp_verified = bool(user_item.get("whatsapp_verified", False))
        whatsapp_link_status = str(
            user_item.get("whatsapp_link_status")
            or ("CONNECTED" if whatsapp_verified else "UNLINKED")
        ).upper()
        return ok(
            {
                "user_id": actor.user_id,
                "email": actor.email,
                "name": actor.name,
                "role": actor.role,
                "ngo_id": actor.ngo_id,
                "active": actor.active,
                "approval_status": "APPROVED",
                "phone_number": user_item.get("phone_number"),
                "pending_whatsapp_number": user_item.get("pending_whatsapp_number"),
                "whatsapp_number": user_item.get("whatsapp_number"),
                "whatsapp_verified": whatsapp_verified,
                "whatsapp_link_status": whatsapp_link_status,
            }
        )
    except Exception as exc:  # noqa: BLE001
        log_event("WARNING", "get_me_error", error=str(exc))
        return error_response(exc, request_id=(event.get("requestContext") or {}).get("requestId"))
