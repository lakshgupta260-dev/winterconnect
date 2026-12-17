"""Explainable, deterministic Python allocation scoring engine.

IMPORTANT:
- Strictly decision-support only. Never reserves stock or finalizes allocations on its own.
- NGO coordinators approve or override recommendations.
"""

from __future__ import annotations

from typing import Any

from boto3.dynamodb.conditions import Key

from relief_requests.repository import get_request_meta
from shared.auth import Actor, assert_ngo_access
from shared.config import settings
from shared.db import from_decimal, get_table
from shared.errors import ConflictError, NotFoundError
from shared.geo import haversine_km

_PRIORITY_WEIGHT = {
    "CRITICAL": 10.0,
    "HIGH": 8.0,
    "MEDIUM": 5.0,
    "LOW": 3.0,
}


def _select_best_volunteer(
    ngo_id: str,
    warehouse_lat: float | None,
    warehouse_lng: float | None,
) -> tuple[dict[str, Any] | None, float]:
    """Select most suitable available volunteer in the NGO and return (summary, score_0_to_20)."""
    resp = get_table(settings.users_table).query(
        IndexName="GSI2_NgoUsers",
        KeyConditionExpression=Key("ngo_id").eq(ngo_id) & Key("role_user_sk").begins_with("VOLUNTEER#"),
    )
    volunteers = from_decimal(resp.get("Items", []))
    candidates: list[tuple[float, dict[str, Any]]] = []

    for v in volunteers:
        if not v.get("active", True):
            continue
        availability = str(v.get("availability", "AVAILABLE")).upper()
        if availability == "OFFLINE":
            continue
        active_cnt = int(v.get("active_deliveries_count", 0))
        max_cnt = int(v.get("max_concurrent_deliveries", 3))
        if active_cnt >= max_cnt:
            continue

        dist_km: float | None = None
        if (
            warehouse_lat is not None
            and warehouse_lng is not None
            and v.get("base_lat") is not None
            and v.get("base_lng") is not None
        ):
            dist_km = haversine_km(warehouse_lat, warehouse_lng, float(v["base_lat"]), float(v["base_lng"]))

        # Higher score for AVAILABLE status, fewer active deliveries, closer to warehouse
        v_score = 12.0 if availability == "AVAILABLE" else 6.0
        v_score += max(0.0, 4.0 - active_cnt * 1.5)
        if dist_km is not None:
            v_score += max(0.0, 4.0 * (1.0 - min(dist_km, 25.0) / 25.0))
        else:
            v_score += 2.0

        candidates.append(
            (
                v_score,
                {
                    "volunteer_id": v["user_id"],
                    "name": v.get("name", v["user_id"]),
                    "availability": availability,
                    "active_deliveries": active_cnt,
                    "distance_to_warehouse_km": dist_km,
                },
            )
        )

    if not candidates:
        return None, 0.0

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best_vol = candidates[0]
    return best_vol, round(min(20.0, best_score), 2)


def recommend_allocations(request_id: str, *, actor: Actor) -> dict[str, Any]:
    """Compute ranked, explainable warehouse + volunteer allocation recommendations."""
    norm_id = request_id.strip().upper()
    req = get_request_meta(norm_id)
    if not req:
        raise NotFoundError(f"Request '{request_id}' not found.")

    if req.get("assigned_ngo_id"):
        assert_ngo_access(actor, req["assigned_ngo_id"])

    if req["status"] not in {"APPROVED", "PARTIALLY_ALLOCATED"}:
        raise ConflictError(
            f"Only APPROVED or PARTIALLY_ALLOCATED requests can be allocated (current status: '{req['status']}')."
        )

    remaining_qty = int(req.get("remaining_qty", 0))
    if remaining_qty <= 0:
        raise ConflictError("Request has no remaining unallocated quantity.")

    # Query available stock in the requested category
    inv_resp = get_table(settings.inventory_table).query(
        IndexName="GSI1_CategoryAvailable",
        KeyConditionExpression=Key("category").eq(req["category"]) & Key("avail_inv_sk").gte("000001"),
    )
    inv_items = from_decimal(inv_resp.get("Items", []))

    if actor.role == "coordinator":
        inv_items = [it for it in inv_items if it.get("ngo_id") == actor.ngo_id]

    priority = req.get("priority", req["urgency_reported"])
    urgency_pts = _PRIORITY_WEIGHT.get(priority, 5.0)
    people_affected = int(req.get("people_affected", 1))
    req_lat = float(req["lat"]) if req.get("lat") is not None else None
    req_lng = float(req["lng"]) if req.get("lng") is not None else None

    recommendations: list[dict[str, Any]] = []
    for inv in inv_items:
        avail = int(inv.get("qty_available", 0))
        if avail <= 0:
            continue

        rec_qty = min(avail, remaining_qty)
        is_partial = rec_qty < remaining_qty
        fulfilment_pct = round((rec_qty / remaining_qty) * 100.0, 1)

        # 1. Stock coverage (0-40 pts)
        coverage_pts = round(min(1.0, avail / remaining_qty) * 40.0, 2)

        # 2. Geographic proximity (0-30 pts)
        wh_lat = float(inv["lat"]) if inv.get("lat") is not None else None
        wh_lng = float(inv["lng"]) if inv.get("lng") is not None else None
        distance_km: float | None = None
        if req_lat is not None and req_lng is not None and wh_lat is not None and wh_lng is not None:
            distance_km = haversine_km(req_lat, req_lng, wh_lat, wh_lng)
            proximity_pts = round(max(0.0, 30.0 * (1.0 - min(distance_km, 50.0) / 50.0)), 2)
        else:
            proximity_pts = 15.0

        # 3. Volunteer availability & proximity (0-20 pts)
        best_vol, vol_pts = _select_best_volunteer(inv["ngo_id"], wh_lat, wh_lng)

        total_score = round(coverage_pts + proximity_pts + vol_pts + urgency_pts, 2)

        if best_vol and not is_partial and (distance_km is None or distance_km <= 20.0):
            feasibility = "HIGH"
        elif best_vol or avail > 0:
            feasibility = "MEDIUM" if best_vol else "LOW"
        else:
            feasibility = "LOW"

        # Plain-English explanation
        parts = [f"{inv['warehouse_name']} has {avail} {req['category'].replace('_', ' ').lower()} available"]
        if is_partial:
            parts.append(f"supporting partial fulfilment of {rec_qty}/{remaining_qty} units ({fulfilment_pct}%)")
        else:
            parts.append("covering 100% of remaining demand")
        if distance_km is not None:
            parts.append(f"is {distance_km} km from the shelter")
        if best_vol:
            parts.append(f"and volunteer {best_vol['name']} ({best_vol['volunteer_id']}) is available")
        else:
            parts.append("though no idle volunteer is currently available")

        explanation = f"{parts[0]} ({', '.join(parts[1:])})."

        recommendations.append(
            {
                "inventory_id": inv["inventory_id"],
                "ngo_id": inv["ngo_id"],
                "warehouse_id": inv["warehouse_id"],
                "warehouse_name": inv["warehouse_name"],
                "available_qty": avail,
                "recommended_qty": rec_qty,
                "pending_after_allocation": remaining_qty - rec_qty,
                "fulfilment_percent": fulfilment_pct,
                "is_partial": is_partial,
                "distance_km": distance_km,
                "recommended_volunteer": best_vol,
                "feasibility": feasibility,
                "score": total_score,
                "score_breakdown": {
                    "inventory_coverage": coverage_pts,
                    "proximity": proximity_pts,
                    "volunteer_readiness": vol_pts,
                    "urgency_priority": urgency_pts,
                },
                "explanation": explanation,
            }
        )

    recommendations.sort(key=lambda r: r["score"], reverse=True)
    for idx, rec in enumerate(recommendations, start=1):
        rec["rank"] = idx

    return {
        "request_id": norm_id,
        "category": req["category"],
        "priority": priority,
        "people_affected": people_affected,
        "required_qty": int(req["required_qty"]),
        "allocated_qty": int(req.get("allocated_qty", 0)),
        "remaining_qty": remaining_qty,
        "recommendations": recommendations,
    }
