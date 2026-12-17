"""Shared pytest fixtures for moto-backed AWS unit and integration tests."""

from __future__ import annotations

import os
from collections.abc import Iterator

import boto3
import pytest
from moto import mock_aws


@pytest.fixture(autouse=True)
def aws_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure deterministic test AWS environment variables."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("ENV_NAME", "test")
    monkeypatch.setenv("REQUESTS_TABLE", "WinterConnect_Requests_test")
    monkeypatch.setenv("INVENTORY_TABLE", "WinterConnect_Inventory_test")
    monkeypatch.setenv("ALLOCATIONS_TABLE", "WinterConnect_Allocations_test")
    monkeypatch.setenv("DELIVERIES_TABLE", "WinterConnect_Deliveries_test")
    monkeypatch.setenv("MOVEMENTS_TABLE", "WinterConnect_InventoryMovements_test")
    monkeypatch.setenv("DEMAND_CHANGES_TABLE", "WinterConnect_DemandChanges_test")
    monkeypatch.setenv("USERS_TABLE", "WinterConnect_Users_test")
    monkeypatch.setenv("NGOS_TABLE", "WinterConnect_NGOs_test")
    monkeypatch.setenv("SYSTEM_CONTROL_TABLE", "WinterConnect_SystemControl_test")
    monkeypatch.setenv("UPLOADS_BUCKET", "winterconnect-uploads-test")


@pytest.fixture()
def aws_mock() -> Iterator[None]:
    """Spin up mocked DynamoDB tables and S3 bucket matching infrastructure/template.yaml."""
    with mock_aws():
        ddb = boto3.client("dynamodb", region_name="us-east-1")
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="winterconnect-uploads-test")

        def _create_table(name: str, extra_attrs=None, gsis=None):
            attrs = [
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
            ] + (extra_attrs or [])
            kwargs = {
                "TableName": name,
                "BillingMode": "PAY_PER_REQUEST",
                "AttributeDefinitions": attrs,
                "KeySchema": [
                    {"AttributeName": "PK", "KeyType": "HASH"},
                    {"AttributeName": "SK", "KeyType": "RANGE"},
                ],
            }
            if gsis:
                kwargs["GlobalSecondaryIndexes"] = gsis
            ddb.create_table(**kwargs)

        _create_table(
            "WinterConnect_Requests_test",
            extra_attrs=[
                {"AttributeName": "status", "AttributeType": "S"},
                {"AttributeName": "priority_created_sk", "AttributeType": "S"},
                {"AttributeName": "category", "AttributeType": "S"},
                {"AttributeName": "created_at", "AttributeType": "S"},
                {"AttributeName": "assigned_ngo_id", "AttributeType": "S"},
                {"AttributeName": "ngo_status_sk", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_StatusPriority",
                    "KeySchema": [
                        {"AttributeName": "status", "KeyType": "HASH"},
                        {"AttributeName": "priority_created_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI2_CategoryCreated",
                    "KeySchema": [
                        {"AttributeName": "category", "KeyType": "HASH"},
                        {"AttributeName": "created_at", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI3_NgoStatus",
                    "KeySchema": [
                        {"AttributeName": "assigned_ngo_id", "KeyType": "HASH"},
                        {"AttributeName": "ngo_status_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table(
            "WinterConnect_Inventory_test",
            extra_attrs=[
                {"AttributeName": "category", "AttributeType": "S"},
                {"AttributeName": "avail_inv_sk", "AttributeType": "S"},
                {"AttributeName": "ngo_id", "AttributeType": "S"},
                {"AttributeName": "wh_cat_sk", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_CategoryAvailable",
                    "KeySchema": [
                        {"AttributeName": "category", "KeyType": "HASH"},
                        {"AttributeName": "avail_inv_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI2_NgoInventory",
                    "KeySchema": [
                        {"AttributeName": "ngo_id", "KeyType": "HASH"},
                        {"AttributeName": "wh_cat_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table(
            "WinterConnect_Allocations_test",
            extra_attrs=[
                {"AttributeName": "request_id", "AttributeType": "S"},
                {"AttributeName": "created_at", "AttributeType": "S"},
                {"AttributeName": "ngo_id", "AttributeType": "S"},
                {"AttributeName": "ngo_status_sk", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_RequestAllocations",
                    "KeySchema": [
                        {"AttributeName": "request_id", "KeyType": "HASH"},
                        {"AttributeName": "created_at", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI2_NgoAllocations",
                    "KeySchema": [
                        {"AttributeName": "ngo_id", "KeyType": "HASH"},
                        {"AttributeName": "ngo_status_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table(
            "WinterConnect_Deliveries_test",
            extra_attrs=[
                {"AttributeName": "volunteer_id", "AttributeType": "S"},
                {"AttributeName": "status_created_sk", "AttributeType": "S"},
                {"AttributeName": "request_id", "AttributeType": "S"},
                {"AttributeName": "created_at", "AttributeType": "S"},
                {"AttributeName": "ngo_id", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_VolunteerDeliveries",
                    "KeySchema": [
                        {"AttributeName": "volunteer_id", "KeyType": "HASH"},
                        {"AttributeName": "status_created_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI2_RequestDeliveries",
                    "KeySchema": [
                        {"AttributeName": "request_id", "KeyType": "HASH"},
                        {"AttributeName": "created_at", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI3_NgoDeliveries",
                    "KeySchema": [
                        {"AttributeName": "ngo_id", "KeyType": "HASH"},
                        {"AttributeName": "status_created_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table(
            "WinterConnect_InventoryMovements_test",
            extra_attrs=[
                {"AttributeName": "request_id", "AttributeType": "S"},
                {"AttributeName": "timestamp", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_RequestMovements",
                    "KeySchema": [
                        {"AttributeName": "request_id", "KeyType": "HASH"},
                        {"AttributeName": "timestamp", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table(
            "WinterConnect_DemandChanges_test",
            extra_attrs=[
                {"AttributeName": "ngo_id", "AttributeType": "S"},
                {"AttributeName": "status_created_sk", "AttributeType": "S"},
                {"AttributeName": "delivery_id", "AttributeType": "S"},
                {"AttributeName": "created_at", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_NgoDemandChanges",
                    "KeySchema": [
                        {"AttributeName": "ngo_id", "KeyType": "HASH"},
                        {"AttributeName": "status_created_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI2_DeliveryDemandChanges",
                    "KeySchema": [
                        {"AttributeName": "delivery_id", "KeyType": "HASH"},
                        {"AttributeName": "created_at", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table(
            "WinterConnect_Users_test",
            extra_attrs=[
                {"AttributeName": "whatsapp_number", "AttributeType": "S"},
                {"AttributeName": "user_id", "AttributeType": "S"},
                {"AttributeName": "ngo_id", "AttributeType": "S"},
                {"AttributeName": "role_user_sk", "AttributeType": "S"},
            ],
            gsis=[
                {
                    "IndexName": "GSI1_WhatsAppLookup",
                    "KeySchema": [
                        {"AttributeName": "whatsapp_number", "KeyType": "HASH"},
                        {"AttributeName": "user_id", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "GSI2_NgoUsers",
                    "KeySchema": [
                        {"AttributeName": "ngo_id", "KeyType": "HASH"},
                        {"AttributeName": "role_user_sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
        )

        _create_table("WinterConnect_NGOs_test")
        _create_table("WinterConnect_SystemControl_test")

        yield
