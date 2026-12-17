"""DynamoDB resource/client helpers and ACID transaction wrappers."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

from shared.config import settings
from shared.errors import ConflictError

_serializer = TypeSerializer()


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def get_dynamodb_resource():
    return boto3.resource("dynamodb", region_name=settings.aws_region)


def get_dynamodb_client():
    return boto3.client("dynamodb", region_name=settings.aws_region)


def get_table(table_name: str):
    return get_dynamodb_resource().Table(table_name)


def to_decimal(value: Any) -> Any:
    """Recursively convert floats to Decimal for DynamoDB compatibility."""
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_decimal(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_decimal(v) for v in value]
    return value


def from_decimal(value: Any) -> Any:
    """Recursively convert DynamoDB Decimals to int/float for Python logic."""
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    if isinstance(value, dict):
        return {k: from_decimal(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_decimal(v) for v in value]
    return value


def serialize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Serialize a Python dict into DynamoDB low-level AttributeValue format."""
    converted = to_decimal(item)
    return {k: _serializer.serialize(v) for k, v in converted.items()}


def serialize_values(values: dict[str, Any]) -> dict[str, Any]:
    """Serialize ExpressionAttributeValues for low-level TransactWriteItems."""
    return serialize_item(values)


def execute_transaction(
    transact_items: list[dict[str, Any]],
    *,
    conflict_message: str = "Concurrent update or precondition failure.",
    conflict_details: dict[str, Any] | None = None,
) -> None:
    """Execute DynamoDB TransactWriteItems and map cancellation to ConflictError."""
    client = get_dynamodb_client()
    try:
        client.transact_write_items(TransactItems=transact_items)
    except ClientError as exc:
        err_code = exc.response.get("Error", {}).get("Code", "")
        if err_code == "TransactionCanceledException":
            reasons = exc.response.get("CancellationReasons", [])
            raise ConflictError(
                conflict_message,
                details={
                    **(conflict_details or {}),
                    "cancellation_reasons": [r.get("Code") for r in reasons if r.get("Code")],
                },
            ) from exc
        raise
