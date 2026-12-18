"""Local HTTP-to-Lambda bridge running WinterConnect with moto AWS emulation (no AWS deploy required)."""

from __future__ import annotations

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import boto3
from moto import mock_aws

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from local_dev.seed import LOCAL_USERS, configure_local_env, create_local_tables, seed_demo_data  # noqa: E402

configure_local_env()

from admin.handler import (  # noqa: E402
    analytics_handler,
    approve_coordinator_handler,
    audit_logs_handler,
    create_ngo_handler,
    create_user_handler,
    list_ngos_handler,
    list_users_handler,
    update_user_handler,
)
from auth.handler import (  # noqa: E402
    complete_profile_handler,
    get_me_handler,
)
from allocation.handler import (  # noqa: E402
    create_allocation_handler,
    list_allocations_handler,
    recommend_allocation_handler,
)
from deliveries.handler import (  # noqa: E402
    approve_demand_change_handler,
    assign_volunteer_handler,
    confirm_receipt_handler,
    get_delivery_handler,
    list_demand_changes_handler,
    list_my_deliveries_handler,
    list_ngo_deliveries_handler,
    list_ngo_volunteers_handler,
    proof_url_handler,
    report_demand_change_handler,
    return_delivery_handler,
    transfer_delivery_handler,
    transition_delivery_handler,
)
from integrations.handler import (  # noqa: E402
    assistant_readonly_handler,
    meta_connect_start_handler,
    meta_connect_verify_handler,
    meta_webhook_handler,
    vapi_call_handler,
    vapi_call_status_handler,
    vapi_webhook_handler,
)
from inventory.handler import (  # noqa: E402
    adjust_inventory_handler,
    create_inventory_handler,
    list_inventory_handler,
    list_movements_handler,
)
from relief_requests.handler import (  # noqa: E402
    analyse_request_handler,
    create_request_handler,
    get_duplicate_candidates_handler,
    get_request_handler,
    get_tracking_handler,
    list_requests_handler,
    review_duplicate_candidate_handler,
    review_request_status_handler,
    upload_url_handler,
)

HandlerFn = Callable[[dict[str, Any], Any], dict[str, Any]]

ROUTES: list[tuple[str, re.Pattern[str], HandlerFn, str]] = [
    ("POST", re.compile(r"^/v1/requests/upload-url$"), upload_url_handler, "/requests/upload-url"),
    ("POST", re.compile(r"^/v1/requests$"), create_request_handler, "/requests"),
    ("POST", re.compile(r"^/v1/requests/assisted$"), create_request_handler, "/requests/assisted"),
    ("GET", re.compile(r"^/v1/requests$"), list_requests_handler, "/requests"),
    ("GET", re.compile(r"^/v1/requests/(?P<id>[^/]+)/tracking$"), get_tracking_handler, "/requests/{id}/tracking"),
    ("POST", re.compile(r"^/v1/requests/(?P<id>[^/]+)/analyse$"), analyse_request_handler, "/requests/{id}/analyse"),
    ("GET", re.compile(r"^/v1/requests/(?P<id>[^/]+)/duplicate-candidates$"), get_duplicate_candidates_handler, "/requests/{id}/duplicate-candidates"),
    ("PATCH", re.compile(r"^/v1/requests/(?P<id>[^/]+)/duplicate-candidates/(?P<candidate_id>[^/]+)$"), review_duplicate_candidate_handler, "/requests/{id}/duplicate-candidates/{candidate_id}"),
    ("PATCH", re.compile(r"^/v1/requests/(?P<id>[^/]+)/status$"), review_request_status_handler, "/requests/{id}/status"),
    ("GET", re.compile(r"^/v1/requests/(?P<id>[^/]+)$"), get_request_handler, "/requests/{id}"),
    ("GET", re.compile(r"^/v1/inventory$"), list_inventory_handler, "/inventory"),
    ("POST", re.compile(r"^/v1/inventory$"), create_inventory_handler, "/inventory"),
    ("PATCH", re.compile(r"^/v1/inventory/(?P<id>[^/]+)$"), adjust_inventory_handler, "/inventory/{id}"),
    ("GET", re.compile(r"^/v1/inventory/(?P<id>[^/]+)/movements$"), list_movements_handler, "/inventory/{id}/movements"),
    ("POST", re.compile(r"^/v1/inventory/(?P<id>[^/]+)/movements$"), adjust_inventory_handler, "/inventory/{id}/movements"),
    ("POST", re.compile(r"^/v1/allocations/recommend$"), recommend_allocation_handler, "/allocations/recommend"),
    ("POST", re.compile(r"^/v1/allocations$"), create_allocation_handler, "/allocations"),
    ("GET", re.compile(r"^/v1/allocations$"), list_allocations_handler, "/allocations"),
    ("POST", re.compile(r"^/v1/volunteers/assign$"), assign_volunteer_handler, "/volunteers/assign"),
    ("GET", re.compile(r"^/v1/volunteers$"), list_ngo_volunteers_handler, "/volunteers"),
    ("GET", re.compile(r"^/v1/volunteers/me/deliveries$"), list_my_deliveries_handler, "/volunteers/me/deliveries"),
    ("GET", re.compile(r"^/v1/deliveries$"), list_ngo_deliveries_handler, "/deliveries"),
    ("GET", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)$"), get_delivery_handler, "/deliveries/{id}"),
    ("POST", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)/proof-url$"), proof_url_handler, "/deliveries/{id}/proof-url"),
    ("PATCH", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)/status$"), transition_delivery_handler, "/deliveries/{id}/status"),
    ("POST", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)/confirm-receipt(?:/staff)?$"), confirm_receipt_handler, "/deliveries/{id}/confirm-receipt"),
    ("POST", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)/demand-change$"), report_demand_change_handler, "/deliveries/{id}/demand-change"),
    ("POST", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)/return$"), return_delivery_handler, "/deliveries/{id}/return"),
    ("POST", re.compile(r"^/v1/deliveries/(?P<id>[^/]+)/transfer$"), transfer_delivery_handler, "/deliveries/{id}/transfer"),
    ("GET", re.compile(r"^/v1/demand-changes$"), list_demand_changes_handler, "/demand-changes"),
    ("POST", re.compile(r"^/v1/demand-changes/(?P<id>[^/]+)/approve$"), approve_demand_change_handler, "/demand-changes/{id}/approve"),
    ("POST", re.compile(r"^/v1/integrations/meta/connect/start$"), meta_connect_start_handler, "/integrations/meta/connect/start"),
    ("POST", re.compile(r"^/v1/integrations/meta/connect/verify$"), meta_connect_verify_handler, "/integrations/meta/connect/verify"),
    ("GET", re.compile(r"^/v1/integrations/meta/webhook$"), meta_webhook_handler, "/integrations/meta/webhook"),
    ("POST", re.compile(r"^/v1/integrations/meta/webhook$"), meta_webhook_handler, "/integrations/meta/webhook"),
    ("POST", re.compile(r"^/v1/integrations/vapi/call$"), vapi_call_handler, "/integrations/vapi/call"),
    ("GET", re.compile(r"^/v1/integrations/vapi/calls/(?P<id>[^/]+)$"), vapi_call_status_handler, "/integrations/vapi/calls/{id}"),
    ("POST", re.compile(r"^/v1/integrations/vapi/webhook$"), vapi_webhook_handler, "/integrations/vapi/webhook"),
    ("GET", re.compile(r"^/v1/assistant/summary$"), assistant_readonly_handler, "/assistant/summary"),
    ("GET", re.compile(r"^/v1/assistant/requests/(?P<id>[^/]+)$"), assistant_readonly_handler, "/assistant/requests/{id}"),
    ("GET", re.compile(r"^/v1/assistant/inventory$"), assistant_readonly_handler, "/assistant/inventory"),
    ("GET", re.compile(r"^/v1/assistant/deliveries$"), assistant_readonly_handler, "/assistant/deliveries"),
    ("GET", re.compile(r"^/v1/assistant/deliveries/(?P<id>[^/]+)$"), assistant_readonly_handler, "/assistant/deliveries/{id}"),
    ("GET", re.compile(r"^/v1/auth/me$"), get_me_handler, "/auth/me"),
    ("POST", re.compile(r"^/v1/auth/complete-profile$"), complete_profile_handler, "/auth/complete-profile"),
    ("GET", re.compile(r"^/v1/admin/users$"), list_users_handler, "/admin/users"),
    ("POST", re.compile(r"^/v1/admin/users$"), create_user_handler, "/admin/users"),
    ("POST", re.compile(r"^/v1/admin/users/(?P<id>[^/]+)/approve$"), approve_coordinator_handler, "/admin/users/{id}/approve"),
    ("PATCH", re.compile(r"^/v1/admin/users/(?P<id>[^/]+)$"), update_user_handler, "/admin/users/{id}"),
    ("GET", re.compile(r"^/v1/admin/ngos$"), list_ngos_handler, "/admin/ngos"),
    ("POST", re.compile(r"^/v1/admin/ngos$"), create_ngo_handler, "/admin/ngos"),
    ("GET", re.compile(r"^/v1/admin/analytics$"), analytics_handler, "/admin/analytics"),
    ("GET", re.compile(r"^/v1/admin/audit-logs$"), audit_logs_handler, "/admin/audit-logs"),
]


class LocalApiHandler(BaseHTTPRequestHandler):
    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type,Authorization,Idempotency-Key,X-Vapi-Secret,X-Call-Id,X-Customer-Phone",
        )
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PATCH,PUT,DELETE,OPTIONS")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs_multi = parse_qs(parsed.query)
        qs = {k: v[0] for k, v in qs_multi.items() if v}

        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_bytes = self.rfile.read(length) if length > 0 else b""
        raw_body = raw_bytes.decode("utf-8", errors="replace")

        # Local Dev Auth Endpoint (never deployed)
        if method == "POST" and path == "/v1/local-auth/login":
            payload = json.loads(raw_body or "{}")
            email = str(payload.get("email", "")).strip().lower()
            user = next((u for u in LOCAL_USERS.values() if u["email"] == email), None)
            if not user:
                self._respond(401, {"error": {"code": "INVALID_USER", "message": "Unknown local demo user email."}})
                return
            self._respond(
                200,
                {
                    "userId": user["user_id"],
                    "email": user["email"],
                    "role": user["role"],
                    "ngoId": user["ngo_id"],
                    "idToken": f"local-dev:{user['user_id']}",
                },
            )
            return

        # Local S3 Upload Proxy (for browser file upload testing)
        if method == "PUT" and path.startswith("/local-s3/"):
            s3_key = path[len("/local-s3/"):]
            boto3.client("s3", region_name="us-east-1").put_object(
                Bucket=os.environ["UPLOADS_BUCKET"],
                Key=s3_key,
                Body=raw_bytes,
                ContentType=self.headers.get("Content-Type", "application/octet-stream"),
            )
            self.send_response(200)
            self._send_cors_headers()
            self.end_headers()
            return

        # Match API Gateway Lambda routes
        for route_method, pattern, handler, resource in ROUTES:
            if route_method != method:
                continue
            m = pattern.match(path)
            if not m:
                continue

            headers_dict = {k: v for k, v in self.headers.items()}
            req_ctx: dict[str, Any] = {"requestId": "local-dev"}
            auth_hdr = headers_dict.get("Authorization") or headers_dict.get("authorization") or ""
            if auth_hdr.startswith("Bearer local-dev:"):
                uid = auth_hdr.split("local-dev:", 1)[1].strip()
                u = LOCAL_USERS.get(uid)
                if u:
                    claims: dict[str, Any] = {
                        "sub": u["user_id"],
                        "email": u["email"],
                        "name": u["name"],
                        "cognito:groups": [u["role"]],
                    }
                    if u.get("ngo_id"):
                        claims["custom:ngo_id"] = u["ngo_id"]
                    req_ctx["authorizer"] = {"claims": claims}

            event = {
                "httpMethod": method,
                "path": path,
                "resource": resource,
                "pathParameters": m.groupdict() or None,
                "queryStringParameters": qs or None,
                "headers": headers_dict,
                "body": raw_body,
                "requestContext": req_ctx,
            }
            resp = handler(event, None)
            status_code = int(resp.get("statusCode", 200))
            resp_body = resp.get("body", "")
            # Rewrite S3 presigned URLs to local proxy when running in local dev server
            if path == "/v1/requests/upload-url" or path.endswith("/proof-url"):
                try:
                    parsed_resp = json.loads(resp_body)
                    if isinstance(parsed_resp, dict) and parsed_resp.get("s3_key"):
                        host_hdr = self.headers.get("Host") or "localhost:8000"
                        parsed_resp["upload_url"] = f"http://{host_hdr}/local-s3/{parsed_resp['s3_key']}"
                        resp_body = json.dumps(parsed_resp)
                except Exception:  # noqa: BLE001
                    pass
            self.send_response(status_code)
            for hk, hv in (resp.get("headers") or {}).items():
                self.send_header(hk, hv)
            if "Access-Control-Allow-Origin" not in (resp.get("headers") or {}):
                self._send_cors_headers()
            self.end_headers()
            self.wfile.write(resp_body.encode("utf-8"))
            return

        # Fallback: reject non-GET on /assistant/* with 405
        if path.startswith("/v1/assistant/"):
            resp = assistant_readonly_handler({"httpMethod": method, "path": path, "headers": dict(self.headers)}, None)
            self.send_response(int(resp["statusCode"]))
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(resp["body"].encode("utf-8"))
            return

        self._respond(404, {"error": {"code": "NOT_FOUND", "message": f"Route not found: {method} {path}"}})

    def _respond(self, code: int, body: dict[str, Any]) -> None:
        self.send_response(code)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[local-api] {self.address_string()} - {format % args}")


def run_server(port: int = 8000) -> None:
    with mock_aws():
        create_local_tables()
        seeded = seed_demo_data()
        print("\n=== WinterConnect Local Dev Server (moto AWS Emulation) ===")
        print(f"API Base URL: http://localhost:{port}/v1")
        print("\nDemo Staff Accounts:")
        for u in LOCAL_USERS.values():
            print(f"  - {u['role']:11s} | {u['email']} (NGO: {u.get('ngo_id') or 'All'})")
        print("\nSeeded Requests:")
        for r in seeded:
            print(f"  - {r['request_id']} | tracking_code={r['tracking_code']} | status={r['status']} | dup={r.get('duplicate_warning')}")
        print("\nPress Ctrl+C to stop.\n")

        server = ThreadingHTTPServer(("127.0.0.1", port), LocalApiHandler)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nShutting down local server.")
            server.server_close()


if __name__ == "__main__":
    run_server()
