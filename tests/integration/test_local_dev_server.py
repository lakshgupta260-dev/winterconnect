"""Integration test verifying local_dev HTTP-to-Lambda bridge end-to-end over HTTP."""

from __future__ import annotations

import json
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from moto import mock_aws

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from local_dev.seed import configure_local_env, create_local_tables, seed_demo_data  # noqa: E402
from local_dev.server import LocalApiHandler  # noqa: E402


def _http(url: str, method: str = "GET", body: dict | bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    hdrs = dict(headers or {})
    data: bytes | None = None
    if isinstance(body, bytes):
        data = body
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=10) as res:
        raw = res.read().decode("utf-8")
        return res.status, json.loads(raw) if raw else {}


def test_local_dev_http_server_smoke(monkeypatch):
    configure_local_env()
    for k in (
        "REQUESTS_TABLE",
        "INVENTORY_TABLE",
        "ALLOCATIONS_TABLE",
        "DELIVERIES_TABLE",
        "MOVEMENTS_TABLE",
        "DEMAND_CHANGES_TABLE",
        "USERS_TABLE",
        "NGOS_TABLE",
        "SYSTEM_CONTROL_TABLE",
        "UPLOADS_BUCKET",
        "VAPI_SERVICE_SECRET",
    ):
        monkeypatch.setenv(k, f"{k}_HTTP" if k == "ZZZ" else __import__("os").environ[k])

    # Explicitly point env to local tables
    monkeypatch.setenv("REQUESTS_TABLE", "WinterConnect_Requests_local")
    monkeypatch.setenv("INVENTORY_TABLE", "WinterConnect_Inventory_local")
    monkeypatch.setenv("ALLOCATIONS_TABLE", "WinterConnect_Allocations_local")
    monkeypatch.setenv("DELIVERIES_TABLE", "WinterConnect_Deliveries_local")
    monkeypatch.setenv("MOVEMENTS_TABLE", "WinterConnect_InventoryMovements_local")
    monkeypatch.setenv("DEMAND_CHANGES_TABLE", "WinterConnect_DemandChanges_local")
    monkeypatch.setenv("USERS_TABLE", "WinterConnect_Users_local")
    monkeypatch.setenv("NGOS_TABLE", "WinterConnect_NGOs_local")
    monkeypatch.setenv("SYSTEM_CONTROL_TABLE", "WinterConnect_SystemControl_local")
    monkeypatch.setenv("UPLOADS_BUCKET", "winterconnect-uploads-local")
    monkeypatch.setenv("VAPI_SERVICE_SECRET", "local_dev_vapi_secret")

    with mock_aws():
        create_local_tables()
        seeded = seed_demo_data()
        assert len(seeded) == 2

        server = ThreadingHTTPServer(("127.0.0.1", 0), LocalApiHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}/v1"

            # 1. Local login as coordinator
            st, coord_auth = _http(f"{base}/local-auth/login", "POST", {"email": "coord@winteraid.org"})
            assert st == 200
            coord_hdr = {"Authorization": f"Bearer {coord_auth['idToken']}"}

            # 2. List seeded requests (WR-101, WR-102 with duplicate warning)
            st, req_list = _http(f"{base}/requests", "GET", headers=coord_hdr)
            assert st == 200
            assert req_list["count"] == 2

            # 3. Presigned upload URL + local S3 PUT + new public request
            st, up = _http(f"{base}/requests/upload-url", "POST", {"content_type": "image/jpeg"})
            assert st == 200
            assert up["upload_url"].startswith(f"http://127.0.0.1:{port}/local-s3/")
            st_put, _ = _http(up["upload_url"], "PUT", b"fake-jpeg-bytes", {"Content-Type": "image/jpeg"})
            assert st_put == 200

            st, created_req = _http(
                f"{base}/requests",
                "POST",
                {
                    "location_text": "Anand Vihar ISBT",
                    "category": "BLANKETS",
                    "required_qty": 10,
                    "people_affected": 10,
                    "urgency_reported": "HIGH",
                    "description": "Need 10 blankets.",
                    "image_s3_keys": [up["s3_key"]],
                },
            )
            assert st == 201
            assert created_req["request_id"] == "WR-103"

            # 4. Track WR-103 over HTTP
            st, tracked = _http(f"{base}/requests/WR-103/tracking?code={created_req['tracking_code']}")
            assert st == 200
            assert tracked["required_qty"] == 10

            # 5. Admin login + analytics over HTTP
            st, adm_auth = _http(f"{base}/local-auth/login", "POST", {"email": "admin@winterconnect.local"})
            assert st == 200
            st, analytics = _http(
                f"{base}/admin/analytics",
                "GET",
                headers={"Authorization": f"Bearer {adm_auth['idToken']}"},
            )
            assert st == 200
            assert analytics["requests"]["total_requests"] == 3

            # 6. Vapi read-only assistant summary over HTTP (with verified caller phone context)
            from shared.db import get_table

            get_table("WinterConnect_Users_local").update_item(
                Key={"PK": "USER#vol-04", "SK": "META"},
                UpdateExpression="SET whatsapp_number = :num, whatsapp_verified = :t",
                ExpressionAttributeValues={":num": "+919811110004", ":t": True},
            )
            st, vapi_sum = _http(
                f"{base}/assistant/summary",
                "GET",
                headers={"X-Vapi-Secret": "local_dev_vapi_secret", "X-Customer-Phone": "+919811110004"},
            )
            assert st == 200
            assert vapi_sum["read_only"] is True
        finally:
            server.shutdown()
            server.server_close()
