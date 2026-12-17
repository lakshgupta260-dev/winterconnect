"""Backend Cognito JWT extraction and RBAC enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.config import settings
from shared.db import get_table
from shared.errors import AuthenticationError, ForbiddenError


VALID_ROLES = {"admin", "coordinator", "volunteer"}


@dataclass(frozen=True)
class Actor:
    """Authenticated platform actor resolved from Cognito claims + UsersTable."""

    user_id: str
    email: str
    role: str
    ngo_id: str | None
    name: str
    active: bool


def _extract_claims(event: dict[str, Any]) -> dict[str, Any] | None:
    req_ctx = event.get("requestContext") or {}
    authorizer = req_ctx.get("authorizer") or {}
    claims = authorizer.get("claims")
    if isinstance(claims, dict) and claims.get("sub"):
        return claims
    jwt_ctx = authorizer.get("jwt") or {}
    jwt_claims = jwt_ctx.get("claims")
    if isinstance(jwt_claims, dict) and jwt_claims.get("sub"):
        return jwt_claims
    return None


def _parse_groups(raw_groups: Any) -> list[str]:
    if isinstance(raw_groups, list):
        return [str(g).strip().lower() for g in raw_groups if g]
    if isinstance(raw_groups, str) and raw_groups.strip():
        cleaned = raw_groups.strip().strip("[]")
        return [g.strip().lower() for g in cleaned.split(",") if g.strip()]
    return []


def resolve_optional_actor(event: dict[str, Any]) -> Actor | None:
    """Return Actor if Cognito claims are present; otherwise None for public requests."""
    claims = _extract_claims(event)
    if not claims:
        return None
    return _build_actor_from_claims(claims)


def require_actor(event: dict[str, Any], allowed_roles: set[str] | None = None) -> Actor:
    """Require an authenticated, active user whose role is in allowed_roles."""
    claims = _extract_claims(event)
    if not claims:
        raise AuthenticationError("Valid Cognito authentication is required.")

    actor = _build_actor_from_claims(claims)
    if not actor.active:
        raise ForbiddenError("User account is deactivated.")

    if allowed_roles is not None and actor.role not in allowed_roles:
        raise ForbiddenError(
            f"Role '{actor.role}' is not authorized for this operation.",
            details={"required_roles": sorted(allowed_roles)},
        )
    return actor


def _build_actor_from_claims(claims: dict[str, Any]) -> Actor:
    user_id = str(claims["sub"])
    email = str(claims.get("email", ""))
    groups = _parse_groups(claims.get("cognito:groups"))

    # Authoritative profile check from UsersTable when provisioned
    resp = get_table(settings.users_table).get_item(Key={"PK": f"USER#{user_id}", "SK": "META"})
    user_item = resp.get("Item")

    if user_item:
        role = str(user_item.get("role", "")).lower()
        if role not in VALID_ROLES:
            raise ForbiddenError("User has no valid operational role.")

        approval_status = str(user_item.get("approval_status", "APPROVED")).upper()
        if approval_status == "PENDING_APPROVAL":
            raise ForbiddenError("Your coordinator registration is awaiting Admin approval.")
        if approval_status == "REJECTED":
            raise ForbiddenError("Your registration request was rejected by an administrator.")

        if not bool(user_item.get("active", True)):
            raise ForbiddenError("User account is deactivated.")

        # If Cognito groups are present, ensure DB role matches Cognito group
        if groups and role not in groups:
            raise ForbiddenError("Role mismatch between Cognito token and user directory.")
        # Never grant coordinator/volunteer access if profile is flagged unprovisioned in Cognito
        if user_item.get("self_registered") and not bool(user_item.get("cognito_provisioned", False)):
            raise ForbiddenError("Account has not been assigned an authorized Cognito group.")

        return Actor(
            user_id=user_id,
            email=email or str(user_item.get("email", "")),
            role=role,
            ngo_id=user_item.get("ngo_id"),
            name=str(user_item.get("name", email or user_id)),
            active=True,
        )

    # Fallback when Cognito user exists before UsersTable sync (never grants admin without group)
    role = next((r for r in ("admin", "coordinator", "volunteer") if r in groups), "")
    if role not in VALID_ROLES:
        raise ForbiddenError("User is not assigned to an authorized role group.")

    return Actor(
        user_id=user_id,
        email=email,
        role=role,
        ngo_id=claims.get("custom:ngo_id"),
        name=str(claims.get("name", email or user_id)),
        active=True,
    )


def assert_ngo_access(actor: Actor, target_ngo_id: str | None) -> None:
    """Enforce NGO tenant isolation for coordinators (admins bypass)."""
    if actor.role == "admin":
        return
    if actor.role == "coordinator":
        if not actor.ngo_id or (target_ngo_id and actor.ngo_id != target_ngo_id):
            raise ForbiddenError("Coordinator cannot access resources belonging to another NGO.")
        return
    raise ForbiddenError("Only NGO coordinators or admins may perform this action.")
