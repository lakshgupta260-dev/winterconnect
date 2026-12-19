"""Shared outbound HTTP client with bounded retries for Meta WhatsApp and Vapi."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from shared.errors import ExternalServiceError
from shared.logging_utils import log_event

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _extract_http_error_detail(raw_err: str, fallback: str) -> str:
    if not raw_err:
        return fallback
    try:
        parsed = json.loads(raw_err)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if err:
                return str(err)
            if parsed.get("message"):
                return str(parsed["message"])
    except json.JSONDecodeError:
        pass
    return raw_err[:300] or fallback


def post_json_with_retries(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    *,
    service_name: str,
    max_attempts: int = 3,
    retry_delay_s: float = 0.25,
    timeout_s: float = 10.0,
    http_post: Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """POST JSON payload with bounded exponential-backoff retries on transient 429/5xx/network errors."""
    attempts = max(1, max_attempts)
    last_exc: Exception | None = None

    for attempt in range(attempts):
        try:
            if http_post is not None:
                resp = http_post(url, headers, payload)
                if isinstance(resp, dict) and resp.get("error"):
                    err_obj = resp["error"]
                    detail = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                    raise ExternalServiceError(f"{service_name} API error: {detail}")
                return resp if isinstance(resp, dict) else {"raw": resp}

            req_headers = dict(headers or {})
            if not any(k.lower() == "user-agent" for k in req_headers):
                req_headers["User-Agent"] = "WinterConnect/1.0"
            if not any(k.lower() == "accept" for k in req_headers):
                req_headers["Accept"] = "application/json"

            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=req_headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout_s) as res:
                raw = res.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            detail = _extract_http_error_detail(raw_err, str(exc.reason or "HTTP error"))
            last_exc = ExternalServiceError(
                f"{service_name} API error (HTTP {exc.code}): {detail}",
                details={"status_code": exc.code, "service": service_name},
            )
            if exc.code in RETRYABLE_STATUS_CODES and attempt + 1 < attempts:
                log_event(
                    "WARNING",
                    "integration_http_retry",
                    service=service_name,
                    status_code=exc.code,
                    attempt=attempt + 1,
                )
                time.sleep(retry_delay_s * (2**attempt))
                continue
            raise last_exc from exc
        except urllib.error.URLError as exc:
            last_exc = ExternalServiceError(
                f"{service_name} network error: {exc.reason}",
                details={"service": service_name},
            )
            if attempt + 1 < attempts:
                log_event(
                    "WARNING",
                    "integration_network_retry",
                    service=service_name,
                    attempt=attempt + 1,
                    error=str(exc.reason)[:150],
                )
                time.sleep(retry_delay_s * (2**attempt))
                continue
            raise last_exc from exc

    assert last_exc is not None
    raise last_exc
