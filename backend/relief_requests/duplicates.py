"""Duplicate request candidate detection and coordinator review outcomes.

IMPORTANT:
- Duplicate warnings NEVER auto-reject requests. Multiple legitimate requests may
  originate from the same shelter.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from boto3.dynamodb.conditions import Key

from relief_requests.repository import get_request_meta
from shared.auth import Actor, assert_ngo_access
from shared.config import settings
from shared.db import from_decimal, get_table, to_decimal, utc_now_iso
from shared.errors import NotFoundError, ValidationError
from shared.geo import haversine_km
from shared.validation import optional_str, require_enum

ALLOWED_DUPLICATE_OUTCOMES = {"CONFIRMED_DUPLICATE", "LEGITIMATE_SEPARATE"}
_STOPWORDS = {"the", "and", "for", "with", "are", "need", "needs", "urgent", "urgently", "near", "people", "shelter"}


def _tokenize(text: str | None) -> set[str]:
    if not text:
        return set()
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) > 2 and w not in _STOPWORDS}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _score_candidate(
    req_a: dict[str, Any],
    req_b: dict[str, Any],
    *,
    max_distance_km: float,
) -> tuple[float, dict[str, Any]]:
    """Compute explainable duplicate similarity score in [0.0, 1.0]."""
    # 1. Geo / location similarity (weight 0.40)
    geo_score = 0.0
    distance_km: float | None = None
    if (
        req_a.get("lat") is not None
        and req_a.get("lng") is not None
        and req_b.get("lat") is not None
        and req_b.get("lng") is not None
    ):
        distance_km = haversine_km(
            float(req_a["lat"]),
            float(req_a["lng"]),
            float(req_b["lat"]),
            float(req_b["lng"]),
        )
        if distance_km <= max_distance_km:
            geo_score = 0.40 * max(0.0, 1.0 - (distance_km / max_distance_km) * 0.5)
    else:
        loc_a = _tokenize(f"{req_a.get('location_text', '')} {req_a.get('landmark', '')}")
        loc_b = _tokenize(f"{req_b.get('location_text', '')} {req_b.get('landmark', '')}")
        geo_score = 0.40 * _jaccard(loc_a, loc_b)

    # 2. Time window closeness (weight 0.20)
    time_score = 0.10
    hours_apart: float | None = None
    try:
        dt_a = datetime.fromisoformat(str(req_a["created_at"]))
        dt_b = datetime.fromisoformat(str(req_b["created_at"]))
        hours_apart = round(abs((dt_a - dt_b).total_seconds()) / 3600.0, 2)
        if hours_apart <= 6:
            time_score = 0.20
        elif hours_apart <= 24:
            time_score = 0.15
    except (ValueError, KeyError, TypeError):
        pass

    # 3. Quantity similarity (weight 0.20)
    q1 = max(1, int(req_a.get("required_qty", 1)))
    q2 = max(1, int(req_b.get("required_qty", 1)))
    qty_score = 0.20 * (min(q1, q2) / max(q1, q2))

    # 4. Description similarity (weight 0.20)
    desc_score = 0.20 * _jaccard(_tokenize(req_a.get("description")), _tokenize(req_b.get("description")))

    total = round(geo_score + time_score + qty_score + desc_score, 3)
    signals = {
        "distance_km": distance_km,
        "hours_apart": hours_apart,
        "geo_score": round(geo_score, 3),
        "time_score": round(time_score, 3),
        "qty_score": round(qty_score, 3),
        "desc_score": round(desc_score, 3),
    }
    return total, signals


def detect_and_record_duplicates(
    req_item: dict[str, Any],
    *,
    window_hours: int = 48,
    max_distance_km: float = 5.0,
    threshold: float = 0.50,
) -> list[dict[str, Any]]:
    """Find potential duplicates in the same category/time window and save warning records."""
    table = get_table(settings.requests_table)
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()

    resp = table.query(
        IndexName="GSI2_CategoryCreated",
        KeyConditionExpression=Key("category").eq(req_item["category"]) & Key("created_at").gte(cutoff),
    )
    candidates_pool = from_decimal(resp.get("Items", []))

    flagged: list[dict[str, Any]] = []
    now = utc_now_iso()

    for other in candidates_pool:
        other_id = other.get("request_id")
        if not other_id or other_id == req_item["request_id"]:
            continue
        if other.get("status") in {"REJECTED", "CANCELLED"}:
            continue

        score, signals = _score_candidate(req_item, other, max_distance_km=max_distance_km)
        if score < threshold:
            continue

        dup_record = {
            "PK": f"REQ#{req_item['request_id']}",
            "SK": f"DUP#{other_id}",
            "entity_type": "DUPLICATE_CANDIDATE",
            "request_id": req_item["request_id"],
            "candidate_request_id": other_id,
            "similarity_score": score,
            "signals": signals,
            "candidate_summary": {
                "location_text": other.get("location_text"),
                "required_qty": other.get("required_qty"),
                "status": other.get("status"),
                "created_at": other.get("created_at"),
            },
            "review_outcome": "PENDING_REVIEW",
            "reviewed_by": None,
            "reviewed_at": None,
            "created_at": now,
        }
        table.put_item(Item=to_decimal(dup_record))
        flagged.append(dup_record)

    if flagged:
        table.update_item(
            Key={"PK": f"REQ#{req_item['request_id']}", "SK": "META"},
            UpdateExpression="SET duplicate_warning = :dw, duplicate_count = :dc, updated_at = :ts",
            ExpressionAttributeValues=to_decimal(
                {":dw": True, ":dc": len(flagged), ":ts": now}
            ),
        )

    return flagged


def list_duplicate_candidates(request_id: str, *, actor: Actor) -> dict[str, Any]:
    """List flagged duplicate candidates for a request (Coordinator/Admin)."""
    norm_id = request_id.strip().upper()
    req = get_request_meta(norm_id)
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")
    if req.get("assigned_ngo_id"):
        assert_ngo_access(actor, req["assigned_ngo_id"])

    resp = get_table(settings.requests_table).query(
        KeyConditionExpression=Key("PK").eq(f"REQ#{norm_id}") & Key("SK").begins_with("DUP#")
    )
    items = from_decimal(resp.get("Items", []))
    return {
        "request_id": norm_id,
        "duplicate_warning": bool(req.get("duplicate_warning", False)),
        "candidates": items,
    }


def review_duplicate_candidate(
    request_id: str,
    candidate_id: str,
    payload: dict[str, Any],
    *,
    actor: Actor,
) -> dict[str, Any]:
    """Record coordinator review outcome on a duplicate candidate (never auto-rejects)."""
    norm_id = request_id.strip().upper()
    cand_id = candidate_id.strip().upper()
    req = get_request_meta(norm_id)
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")
    if req.get("assigned_ngo_id"):
        assert_ngo_access(actor, req["assigned_ngo_id"])

    outcome = require_enum(payload, "outcome", ALLOWED_DUPLICATE_OUTCOMES)
    note = optional_str(payload, "note", max_len=500)
    now = utc_now_iso()

    table = get_table(settings.requests_table)
    existing = table.get_item(Key={"PK": f"REQ#{norm_id}", "SK": f"DUP#{cand_id}"}).get("Item")
    if not existing:
        raise NotFoundError(f"Duplicate candidate '{cand_id}' not found for request '{norm_id}'.")

    resp = table.update_item(
        Key={"PK": f"REQ#{norm_id}", "SK": f"DUP#{cand_id}"},
        UpdateExpression=(
            "SET review_outcome = :out, review_note = :note, "
            "reviewed_by = :by, reviewed_at = :ts"
        ),
        ExpressionAttributeValues={
            ":out": outcome,
            ":note": note,
            ":by": actor.user_id,
            ":ts": now,
        },
        ReturnValues="ALL_NEW",
    )
    return from_decimal(resp["Attributes"])
