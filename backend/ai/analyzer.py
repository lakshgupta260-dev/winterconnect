"""Amazon Bedrock request analyzer with deterministic fallback.

IMPORTANT:
- Bedrock only assists NGO decision-making; it never approves or rejects requests.
- Requests are always preserved even if Bedrock is unavailable or fails.
"""

from __future__ import annotations

import json
import re
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from shared.config import settings
from shared.db import utc_now_iso
from shared.logging_utils import log_event

ALLOWED_CATEGORIES = {"BLANKETS", "WARM_CLOTHES", "FOOD", "TEMPORARY_SHELTER", "OTHER"}
ALLOWED_URGENCIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}

_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "BLANKETS": ("blanket", "blankets", "quilt", "quilts", "razai", "bedding", "duvet"),
    "WARM_CLOTHES": ("clothes", "clothing", "jacket", "sweater", "coat", "woollen", "socks", "shawl", "hoodie"),
    "FOOD": ("food", "meal", "meals", "ration", "hungry", "starving", "milk", "soup", "grocery"),
    "TEMPORARY_SHELTER": ("shelter", "tent", "tents", "tarpaulin", "roof", "homeless", "night shelter", "rain basera"),
}

_CRITICAL_KEYWORDS = ("hypothermia", "freezing", "frostbite", "infant", "newborn", "elderly", "critical", "life-threatening", "dying")
_HIGH_KEYWORDS = ("urgent", "urgently", "immediately", "tonight", "severe", "dropping", "cold wave", "children", "sick", "emergency")
_QTY_PATTERN = re.compile(r"\b(\d{1,5})\s+(?:blankets?|jackets?|coats?|sweaters?|meals?|packets?|tents?|people|residents)\b", re.I)


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_bedrock_json(raw_text: str) -> dict[str, Any]:
    cleaned = _strip_code_fences(raw_text)
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Bedrock response JSON is not an object.")

    cat = str(parsed.get("category", "")).upper().strip()
    if cat not in ALLOWED_CATEGORIES:
        raise ValueError(f"Unsupported AI category: {cat}")

    urg = str(parsed.get("suggested_urgency", "")).upper().strip()
    if urg not in ALLOWED_URGENCIES:
        raise ValueError(f"Unsupported AI urgency: {urg}")

    ext_qty = parsed.get("extracted_qty")
    if ext_qty is not None:
        if isinstance(ext_qty, bool) or not isinstance(ext_qty, (int, float)) or int(ext_qty) <= 0:
            ext_qty = None
        else:
            ext_qty = int(ext_qty)

    summary = str(parsed.get("summary", "")).strip()
    reason = str(parsed.get("reason", "")).strip()
    if not summary or not reason:
        raise ValueError("Bedrock response missing summary or reason.")

    return {
        "category": cat,
        "extracted_qty": ext_qty,
        "suggested_urgency": urg,
        "summary": summary[:500],
        "reason": reason[:500],
    }


def deterministic_fallback(
    *,
    description: str,
    category_hint: str,
    required_qty: int,
    people_affected: int,
    urgency_reported: str,
    location_text: str,
    fallback_reason: str = "bedrock_unavailable",
) -> dict[str, Any]:
    """Rule-based decision-support analysis used when Bedrock cannot be reached."""
    lower = description.lower()

    inferred_category = category_hint if category_hint in ALLOWED_CATEGORIES and category_hint != "OTHER" else "OTHER"
    if inferred_category == "OTHER":
        for cat, keywords in _CATEGORY_KEYWORDS.items():
            if any(kw in lower for kw in keywords):
                inferred_category = cat
                break

    extracted_qty = required_qty
    match = _QTY_PATTERN.search(description)
    if match:
        extracted_qty = int(match.group(1))

    if any(kw in lower for kw in _CRITICAL_KEYWORDS) or people_affected >= 50:
        suggested_urgency = "CRITICAL"
        reason = "Large affected group or severe cold-exposure indicators detected in description."
    elif any(kw in lower for kw in _HIGH_KEYWORDS) or people_affected >= 15 or urgency_reported in {"HIGH", "CRITICAL"}:
        suggested_urgency = "HIGH"
        reason = "Immediate winter protection requested for multiple vulnerable people."
    elif urgency_reported == "MEDIUM" or people_affected >= 5:
        suggested_urgency = "MEDIUM"
        reason = "Moderate winter assistance need reported; standard NGO review recommended."
    else:
        suggested_urgency = "LOW"
        reason = "No acute emergency indicators detected; verify standard fulfilment timeline."

    cat_label = inferred_category.replace("_", " ").lower()
    summary = (
        f"Request for {required_qty} {cat_label} for {people_affected} "
        f"person(s) near {location_text}."
    )[:500]

    return {
        "status": "FALLBACK",
        "model_id": "deterministic-fallback-v1",
        "category": inferred_category,
        "extracted_qty": extracted_qty,
        "suggested_urgency": suggested_urgency,
        "summary": summary,
        "reason": reason,
        "fallback_reason": fallback_reason,
        "analyzed_at": utc_now_iso(),
    }


def _get_bedrock_client():
    return boto3.client("bedrock-runtime", region_name=settings.aws_region)


def analyze_request(
    *,
    description: str,
    category_hint: str,
    required_qty: int,
    people_affected: int,
    urgency_reported: str,
    location_text: str,
    bedrock_client: Any | None = None,
) -> dict[str, Any]:
    """Analyze a winter-relief request via Amazon Bedrock Converse, falling back safely on error."""
    prompt = (
        "You are an AI triage assistant for WinterConnect, a winter-relief coordination platform.\n"
        "Analyze the request below and reply with STRICT JSON ONLY (no markdown, no extra text) "
        "containing these exact keys:\n"
        '- "category": one of ["BLANKETS", "WARM_CLOTHES", "FOOD", "TEMPORARY_SHELTER", "OTHER"]\n'
        '- "extracted_qty": integer or null\n'
        '- "suggested_urgency": one of ["LOW", "MEDIUM", "HIGH", "CRITICAL"]\n'
        '- "summary": concise 1-sentence summary of the need\n'
        '- "reason": concise explanation for the suggested urgency\n\n'
        f"Submitted Category: {category_hint}\n"
        f"Required Quantity: {required_qty}\n"
        f"People Affected: {people_affected}\n"
        f"Reported Urgency: {urgency_reported}\n"
        f"Location: {location_text}\n"
        f"Description: {description}\n"
    )

    try:
        client = bedrock_client or _get_bedrock_client()
        response = client.converse(
            modelId=settings.bedrock_model_id,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 300, "temperature": 0.1},
        )
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        raw_text = "".join(block.get("text", "") for block in blocks if isinstance(block, dict))
        parsed = _parse_bedrock_json(raw_text)
        return {
            "status": "COMPLETED",
            "model_id": settings.bedrock_model_id,
            **parsed,
            "analyzed_at": utc_now_iso(),
        }
    except (
        ClientError,
        BotoCoreError,
        NotImplementedError,
        ValueError,
        json.JSONDecodeError,
        KeyError,
        TypeError,
    ) as exc:
        log_event(
            "WARNING",
            "bedrock_fallback_triggered",
            model_id=settings.bedrock_model_id,
            error_type=type(exc).__name__,
            error_detail=str(exc)[:200],
        )
        return deterministic_fallback(
            description=description,
            category_hint=category_hint,
            required_qty=required_qty,
            people_affected=people_affected,
            urgency_reported=urgency_reported,
            location_text=location_text,
            fallback_reason=type(exc).__name__,
        )
