"""Structured JSON CloudWatch logger."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

_logger = logging.getLogger("winterconnect")
if not _logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_handler)
_logger.setLevel(logging.INFO)


def log_event(level: str, event_name: str, **fields: Any) -> None:
    """Emit a structured JSON log line suitable for CloudWatch Logs Insights."""
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "level": level.upper(),
        "event": event_name,
        **fields,
    }
    line = json.dumps(record, default=str)
    lvl = level.upper()
    if lvl == "ERROR":
        _logger.error(line)
    elif lvl == "WARNING":
        _logger.warning(line)
    else:
        _logger.info(line)
