"""Bootstrap local moto DynamoDB tables, S3 bucket, and realistic demo seed data."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from admin.service import provision_user, register_ngo  # noqa: E402
from inventory.service import create_inventory  # noqa: E402
from relief_requests.service import register_request  # noqa: E402
from shared.auth import Actor  # noqa: E402
from shared.db import get_table  # noqa: E402

LOCAL_USERS: dict[str, dict[str, Any]] = {
    "admin-1": {
        "user_id": "admin-1",
        "email": "admin@winterconnect.local",
        "name": "Platform Admin",
        "role": "admin",
        "ngo_id": None,
    },
    "coord-a": {
        "user_id": "coord-a",
        "email": "coord@winteraid.org",
        "name": "Riya Sharma (WinterAid)",
        "role": "coordinator",
        "ngo_id": "NGO-A",
    },
    "coord-b": {
        "user_id": "coord-b",
        "email": "coord@warmhands.org",
        "name": "Kabir Mehta (WarmHands)",
        "role": "coordinator",
        "ngo_id": "NGO-B",
    },
    "vol-04": {
        "user_id": "vol-04",
        "email": "aman@winteraid.org",
        "name": "Aman Verma",
        "role": "volunteer",
        "ngo_id": "NGO-A",
        "phone_number": "+919811110004",
        "lat": 28.6550,
        "lng": 77.2350,
    },
    "vol-05": {
        "user_id": "vol-05",
        "email": "priya@winteraid.org",
        "name": "Priya Nair",
        "role": "volunteer",
        "ngo_id": "NGO-A",
        "phone_number": "+919811110005",
        "lat": 28.6300,
        "lng": 77.2200,
    },
}


def configure_local_env() -> None:
    defaults = {
        "AWS_ACCESS_KEY_ID": "local-dev",
        "AWS_SECRET_ACCESS_KEY": "local-dev",
        "AWS_SECURITY_TOKEN": "local-dev",
        "AWS_SESSION_TOKEN": "local-dev",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
        "ENV_NAME": "local",
        "REQUESTS_TABLE": "WinterConnect_Requests_local",
        "INVENTORY_TABLE": "WinterConnect_Inventory_local",
        "ALLOCATIONS_TABLE": "WinterConnect_Allocations_local",
        "DELIVERIES_TABLE": "WinterConnect_Deliveries_local",
        "MOVEMENTS_TABLE": "WinterConnect_InventoryMovements_local",
        "DEMAND_CHANGES_TABLE": "WinterConnect_DemandChanges_local",
        "USERS_TABLE": "WinterConnect_Users_local",
        "NGOS_TABLE": "WinterConnect_NGOs_local",
        "SYSTEM_CONTROL_TABLE": "WinterConnect_SystemControl_local",
        "UPLOADS_BUCKET": "winterconnect-uploads-local",
        "META_APP_SECRET": "local_dev_meta_secret",
        "META_VERIFY_TOKEN": "local_dev_verify_token",
        "VAPI_SERVICE_SECRET": "local_dev_vapi_secret",
    }
    for k, v in defaults.items():
        os.environ.setdefault(k, v)


def create_local_tables() -> None:
    ddb = boto3.client("dynamodb", region_name="us-east-1")
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket=os.environ["UPLOADS_BUCKET"])

    def _tbl(name: str, extra_attrs=None, gsis=None):
        attrs = [
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
        ] + (extra_attrs or [])
        kwargs: dict[str, Any] = {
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

    _tbl(
        os.environ["REQUESTS_TABLE"],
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

    _tbl(
        os.environ["INVENTORY_TABLE"],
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

    _tbl(
        os.environ["ALLOCATIONS_TABLE"],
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

    _tbl(
        os.environ["DELIVERIES_TABLE"],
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

    _tbl(
        os.environ["MOVEMENTS_TABLE"],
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

    _tbl(
        os.environ["DEMAND_CHANGES_TABLE"],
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

    _tbl(
        os.environ["USERS_TABLE"],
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

    _tbl(os.environ["NGOS_TABLE"])
    _tbl(os.environ["SYSTEM_CONTROL_TABLE"])


def seed_demo_data() -> list[dict[str, Any]]:
    """Seed NGOs, Users, Warehouse Inventory, and initial sample requests."""
    admin_actor = Actor("admin-1", "admin@winterconnect.local", "admin", None, "Platform Admin", True)
    coord_a = Actor("coord-a", "coord@winteraid.org", "coordinator", "NGO-A", "Riya Sharma", True)

    register_ngo({"ngo_id": "NGO-A", "name": "WinterAid Delhi", "address": "Kashmere Gate Hub"}, actor=admin_actor)
    register_ngo({"ngo_id": "NGO-B", "name": "WarmHands NCR", "address": "Noida Sector 18"}, actor=admin_actor)

    for u in LOCAL_USERS.values():
        provision_user(u, actor=admin_actor)
        if u.get("lat") is not None:
            get_table(os.environ["USERS_TABLE"]).update_item(
                Key={"PK": f"USER#{u['user_id']}", "SK": "META"},
                UpdateExpression="SET base_lat = :lat, base_lng = :lng",
                ExpressionAttributeValues={":lat": str(u["lat"]), ":lng": str(u["lng"])},
            )

    create_inventory(
        {
            "warehouse_id": "WH01",
            "warehouse_name": "NGO Warehouse A (Kashmere Gate)",
            "category": "BLANKETS",
            "initial_qty": 50,
            "low_stock_threshold": 15,
            "lat": 28.6600,
            "lng": 77.2450,
        },
        actor=coord_a,
    )
    create_inventory(
        {
            "warehouse_id": "WH02",
            "warehouse_name": "NGO Warehouse B (ISBT)",
            "category": "BLANKETS",
            "initial_qty": 20,
            "low_stock_threshold": 10,
            "lat": 28.6692,
            "lng": 77.2290,
        },
        actor=coord_a,
    )
    create_inventory(
        {
            "warehouse_id": "WH01",
            "warehouse_name": "NGO Warehouse A (Kashmere Gate)",
            "category": "WARM_CLOTHES",
            "initial_qty": 35,
            "lat": 28.6600,
            "lng": 77.2450,
        },
        actor=coord_a,
    )
    create_inventory(
        {
            "warehouse_id": "WH01",
            "warehouse_name": "NGO Warehouse A (Kashmere Gate)",
            "category": "FOOD",
            "initial_qty": 60,
            "lat": 28.6600,
            "lng": 77.2450,
        },
        actor=coord_a,
    )

    seeded_requests = []
    r1 = register_request(
        {
            "requester_name": "Yamuna Night Shelter",
            "location_text": "Yamuna Pushta Night Shelter, Gate 2",
            "landmark": "Near Old Iron Bridge",
            "lat": 28.6619,
            "lng": 77.2465,
            "category": "BLANKETS",
            "required_qty": 30,
            "people_affected": 30,
            "urgency_reported": "HIGH",
            "description": "We operate a shelter with 30 people. We urgently need blankets because temperatures are dropping.",
        }
    )
    seeded_requests.append(r1)

    r2 = register_request(
        {
            "location_text": "Yamuna Pushta Night Shelter, East Wing",
            "landmark": "Old Iron Bridge",
            "lat": 28.6624,
            "lng": 77.2470,
            "category": "BLANKETS",
            "required_qty": 28,
            "people_affected": 28,
            "urgency_reported": "HIGH",
            "description": "East wing shelter residents urgently need blankets tonight.",
        }
    )
    seeded_requests.append(r2)
    return seeded_requests
