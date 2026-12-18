"""Centralized configuration and cached Secrets Manager access."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any

import boto3


class Settings:
    """Reads environment configuration dynamically so tests can override env vars cleanly."""

    @property
    def aws_region(self) -> str:
        return os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))

    @property
    def env_name(self) -> str:
        return os.environ.get("ENV_NAME", "dev")

    @property
    def cors_allowed_origin(self) -> str:
        return os.environ.get("CORS_ALLOWED_ORIGIN", "*")

    @property
    def bedrock_model_id(self) -> str:
        return os.environ.get("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")

    @property
    def requests_table(self) -> str:
        return os.environ.get("REQUESTS_TABLE", "WinterConnect_Requests_dev")

    @property
    def inventory_table(self) -> str:
        return os.environ.get("INVENTORY_TABLE", "WinterConnect_Inventory_dev")

    @property
    def allocations_table(self) -> str:
        return os.environ.get("ALLOCATIONS_TABLE", "WinterConnect_Allocations_dev")

    @property
    def deliveries_table(self) -> str:
        return os.environ.get("DELIVERIES_TABLE", "WinterConnect_Deliveries_dev")

    @property
    def movements_table(self) -> str:
        return os.environ.get("MOVEMENTS_TABLE", "WinterConnect_InventoryMovements_dev")

    @property
    def demand_changes_table(self) -> str:
        return os.environ.get("DEMAND_CHANGES_TABLE", "WinterConnect_DemandChanges_dev")

    @property
    def users_table(self) -> str:
        return os.environ.get("USERS_TABLE", "WinterConnect_Users_dev")

    @property
    def ngos_table(self) -> str:
        return os.environ.get("NGOS_TABLE", "WinterConnect_NGOs_dev")

    @property
    def system_control_table(self) -> str:
        return os.environ.get("SYSTEM_CONTROL_TABLE", "WinterConnect_SystemControl_dev")

    @property
    def uploads_bucket(self) -> str:
        return os.environ.get("UPLOADS_BUCKET", "winterconnect-uploads-dev")

    @property
    def integration_secret_arn(self) -> str:
        return os.environ.get("INTEGRATION_SECRET_ARN", "")

    @property
    def meta_graph_api_version(self) -> str:
        return os.environ.get("META_GRAPH_API_VERSION", "v22.0")


settings = Settings()


@lru_cache(maxsize=4)
def _load_secret_json(secret_arn: str, region: str) -> dict[str, Any]:
    client = boto3.client("secretsmanager", region_name=region)
    resp = client.get_secret_value(SecretId=secret_arn)
    raw = resp.get("SecretString") or "{}"
    return json.loads(raw)


def get_integration_secret(key: str, default: str = "") -> str:
    """Resolve an integration secret from env (local dev/tests) or Secrets Manager."""
    env_val = os.environ.get(key)
    if env_val is not None:
        return env_val
    arn = settings.integration_secret_arn
    if not arn:
        return default
    secrets = _load_secret_json(arn, settings.aws_region)
    return str(secrets.get(key, default))
