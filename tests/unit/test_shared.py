"""Unit tests for WinterConnect shared core utilities."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from shared.auth import Actor, assert_ngo_access, require_actor, resolve_optional_actor
from shared.db import execute_transaction, from_decimal, get_table, to_decimal
from shared.errors import AuthenticationError, ConflictError, ForbiddenError, ValidationError
from shared.geo import haversine_km
from shared.idempotency import (
    build_idempotency_put_item,
    extract_idempotency_key,
    get_idempotent_snapshot,
)
from shared.responses import created, error_response, ok
from shared.validation import (
    optional_float_range,
    parse_json_body,
    require_enum,
    require_positive_int,
    require_str,
    validate_e164_phone,
)


def _cognito_event(sub: str, groups: list[str], ngo_id: str | None = None) -> dict:
    claims = {"sub": sub, "email": f"{sub}@example.org", "cognito:groups": groups}
    if ngo_id:
        claims["custom:ngo_id"] = ngo_id
    return {"requestContext": {"authorizer": {"claims": claims}}}


def test_rbac_enforcement_and_ngo_isolation(aws_mock):
    users = get_table("WinterConnect_Users_test")
    users.put_item(
        Item={
            "PK": "USER#coord-1",
            "SK": "META",
            "user_id": "coord-1",
            "email": "coord-1@ngo.org",
            "role": "coordinator",
            "ngo_id": "NGO-A",
            "name": "Coordinator One",
            "active": True,
        }
    )

    # Unauthenticated fails
    with pytest.raises(AuthenticationError):
        require_actor({})

    assert resolve_optional_actor({}) is None

    # Role check enforced
    ev = _cognito_event("coord-1", ["coordinator"], ngo_id="NGO-A")
    actor = require_actor(ev, allowed_roles={"coordinator", "admin"})
    assert actor.role == "coordinator"
    assert actor.ngo_id == "NGO-A"

    with pytest.raises(ForbiddenError):
        require_actor(ev, allowed_roles={"admin"})

    # Cross-NGO access blocked
    assert_ngo_access(actor, "NGO-A")
    with pytest.raises(ForbiddenError):
        assert_ngo_access(actor, "NGO-B")

    # Admin bypasses NGO isolation
    admin = Actor(user_id="adm-1", email="a@x.org", role="admin", ngo_id=None, name="Admin", active=True)
    assert_ngo_access(admin, "NGO-B")


def test_rbac_rejects_deactivated_or_mismatched_group(aws_mock):
    users = get_table("WinterConnect_Users_test")
    users.put_item(
        Item={
            "PK": "USER#vol-1",
            "SK": "META",
            "user_id": "vol-1",
            "role": "volunteer",
            "ngo_id": "NGO-A",
            "active": False,
        }
    )
    with pytest.raises(ForbiddenError):
        require_actor(_cognito_event("vol-1", ["volunteer"]))

    # Mismatch between Cognito claims and DB role
    users.put_item(
        Item={
            "PK": "USER#vol-2",
            "SK": "META",
            "user_id": "vol-2",
            "role": "volunteer",
            "ngo_id": "NGO-A",
            "active": True,
        }
    )
    with pytest.raises(ForbiddenError):
        require_actor(_cognito_event("vol-2", ["admin"]))


def test_idempotency_transaction_blocks_duplicate_execution(aws_mock):
    snapshot = {"allocation_id": "AL-1", "allocated_qty": 20}
    put_item = build_idempotency_put_item("ALLOC", "op-123", snapshot)
    execute_transaction([put_item])

    fetched = get_idempotent_snapshot("ALLOC", "op-123")
    assert fetched == snapshot

    # Re-executing the exact same transaction must raise ConflictError
    with pytest.raises(ConflictError):
        execute_transaction([put_item])


def test_extract_idempotency_key_case_insensitive():
    key = extract_idempotency_key({"headers": {"idempotency-key": "abc-123"}})
    assert key == "abc-123"
    key2 = extract_idempotency_key({}, {"operation_id": "op-999"})
    assert key2 == "op-999"
    with pytest.raises(ValidationError):
        extract_idempotency_key({}, {}, required=True)


def test_decimal_and_response_serialization():
    converted = to_decimal({"lat": 28.6619, "nested": [1.5, {"qty": 10}]})
    assert isinstance(converted["lat"], Decimal)
    assert from_decimal(converted) == {"lat": 28.6619, "nested": [1.5, {"qty": 10}]}

    resp = created({"qty": Decimal("20"), "ratio": Decimal("0.5")})
    assert resp["statusCode"] == 201
    assert json.loads(resp["body"]) == {"qty": 20, "ratio": 0.5}

    err_resp = error_response(ValidationError("bad input"), request_id="req-1")
    assert err_resp["statusCode"] == 400
    assert json.loads(err_resp["body"])["error"]["code"] == "VALIDATION_ERROR"

    ok_resp = ok({"ok": True})
    assert ok_resp["statusCode"] == 200


def test_validation_and_geo_helpers():
    body = parse_json_body({"body": '{"category": "blankets", "qty": 5}'})
    assert require_enum(body, "category", {"BLANKETS", "FOOD"}) == "BLANKETS"
    assert require_positive_int(body, "qty") == 5
    assert require_str({"loc": " Shelter "}, "loc") == "Shelter"
    assert optional_float_range({"lat": 28.6}, "lat", min_val=-90, max_val=90) == 28.6
    assert validate_e164_phone("+919876543210") == "+919876543210"

    with pytest.raises(ValidationError):
        validate_e164_phone("9876543210")

    dist = haversine_km(28.6619, 77.2465, 28.6353, 77.2250)
    assert 3.0 <= dist <= 4.0
