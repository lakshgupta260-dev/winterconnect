# WinterConnect — API Specification

> **Status:** Planning Phase (Pre-Implementation)
> **Last Updated:** 2026-12-17
> **Base Path:** `/v1` (Amazon API Gateway REST API)

## 1. Conventions, Authentication & Security

### Authentication Modes
1. **Public Endpoints**: No JWT required. Protected by API Gateway rate limiting and strict input validation.
2. **Cognito User Endpoints**: Require `Authorization: Bearer <Cognito_ID_or_Access_Token>`. API Gateway Cognito Authorizer validates signature; Lambda handlers enforce RBAC via Cognito groups (`admin`, `coordinator`, `volunteer`) and `WinterConnect_Users` lookup.
3. **Integration Endpoints**:
   - **Meta WhatsApp**: `GET` verification token challenge; `POST` HMAC-SHA256 `X-Hub-Signature-256`.
   - **Vapi Assistant**: `X-Vapi-Secret` header verified against Secrets Manager; strictly read-only.

### Idempotency Convention
All mutating operational endpoints (`POST /allocations`, `POST /volunteers/assign`, `PATCH /deliveries/{id}/status`, `POST /deliveries/{id}/confirm-receipt`, `POST /deliveries/{id}/return`, `POST /deliveries/{id}/transfer`, `POST /demand-changes/{id}/approve`) accept an `Idempotency-Key` header (or `operation_id` body field). Replaying the same key returns the original success outcome without re-applying stock movements.

### Standard Error Envelope
```json
{
  "error": {
    "code": "INSUFFICIENT_INVENTORY",
    "message": "Warehouse WH-01 has 15 blankets available, cannot reserve 20.",
    "details": { "available": 15, "requested": 20 },
    "request_id": "gw-req-uuid"
  }
}
```

---

## 2. Endpoint Reference

### 2.1 Public & Assisted Requests

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `POST` | `/requests/upload-url` | Public / Auth | Generate short-lived S3 presigned PUT URL for optional request photo |
| `POST` | `/requests` | Public | Register public website request (`source=WEBSITE`); returns `request_id` (`WR-XXX`) + `tracking_code` |
| `POST` | `/requests/assisted` | Coordinator, Volunteer, Admin | Register `NGO_ASSISTED` or `VOLUNTEER_ASSISTED` request on behalf of offline beneficiary (Cognito-authenticated) |
| `GET` | `/requests/{id}/tracking` | Public (`?code=`) | Sanitized public tracking view (no internal NGO notes, inventory, or volunteer contacts) |
| `GET` | `/requests` | Coordinator, Admin | List/filter requests (`status`, `category`, `priority`, `ngo_id`) |
| `GET` | `/requests/{id}` | Coordinator, Admin, Creator Volunteer | Full operational request view including AI analysis and duplicate flags |
| `PATCH` | `/requests/{id}/status` | Coordinator, Admin | Approve, reject (with reason), request additional info, or adjust priority |

#### `POST /requests` Payload Example
```json
{
  "requester_name": "Meera Devi",
  "contact_number": null,
  "location_text": "Yamuna Pushta Night Shelter, Gate 2",
  "landmark": "Near Old Iron Bridge",
  "lat": 28.6619,
  "lng": 77.2465,
  "category": "BLANKETS",
  "required_qty": 30,
  "people_affected": 30,
  "urgency_reported": "HIGH",
  "description": "Shelter has 30 residents and temperatures dropped sharply tonight.",
  "image_s3_keys": [],
  "source": "VOLUNTEER_ASSISTED"
}
```
> **Note:** `requester_name` and `contact_number` are optional. `source` defaults to `WEBSITE`; `NGO_ASSISTED` and `VOLUNTEER_ASSISTED` require valid Cognito credentials matching that role.

---

### 2.2 AI Analysis & Duplicate Detection

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `POST` | `/requests/{id}/analyse` | Coordinator, Admin (or internal trigger) | Run/re-run Amazon Bedrock analysis (with deterministic fallback) |
| `GET` | `/requests/{id}/duplicate-candidates` | Coordinator, Admin | Retrieve flagged potential duplicates with similarity breakdown |
| `PATCH` | `/requests/{id}/duplicate-candidates/{candidate_id}` | Coordinator, Admin | Mark duplicate candidate `CONFIRMED_DUPLICATE` or `LEGITIMATE_SEPARATE` (never auto-rejects) |

---

### 2.3 Inventory & Movement Ledger

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `GET` | `/inventory` | Coordinator, Admin | List inventory items (Coordinator scoped to their NGO; Admin sees all) |
| `POST` | `/inventory` | Coordinator, Admin | Create warehouse inventory SKU / category record |
| `PATCH` | `/inventory/{id}` | Coordinator, Admin | Approved stock intake or audited manual adjustment (writes ledger entry) |
| `GET` | `/inventory/{id}/movements` | Coordinator, Admin | Paginated immutable movement ledger for an inventory item |
| `POST` | `/inventory/{id}/movements` | Coordinator, Admin | Record audited stock adjustment/intake movement (requires `operation_id` + `reason`) |

---

### 2.4 Intelligent Allocation Engine

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `POST` | `/allocations/recommend` | Coordinator, Admin | Run deterministic scoring engine for an `APPROVED` / `PARTIALLY_ALLOCATED` request; returns ranked warehouses, partial/full fulfilment plan, suggested volunteer, and human-readable explanation |
| `POST` | `/allocations` | Coordinator, Admin | Approve (or override) recommendation and atomically reserve stock in DynamoDB |
| `GET` | `/allocations` | Coordinator, Admin | List allocations filtered by `request_id`, `ngo_id`, or `status` |

#### `POST /allocations/recommend` Response Example
```json
{
  "request_id": "WR-102",
  "remaining_qty": 30,
  "recommendations": [
    {
      "rank": 1,
      "inventory_id": "INV#NGO01#WH01#BLANKETS",
      "ngo_id": "NGO01",
      "warehouse_id": "WH01",
      "warehouse_name": "NGO Warehouse A",
      "available_qty": 50,
      "recommended_qty": 30,
      "fulfilment_percent": 100,
      "is_partial": false,
      "distance_km": 3.0,
      "recommended_volunteer": {
        "volunteer_id": "VOL-04",
        "name": "Aman Verma",
        "active_deliveries": 1,
        "distance_to_warehouse_km": 1.8
      },
      "score": 94.2,
      "feasibility": "HIGH",
      "explanation": "NGO Warehouse A is recommended because it has 50 blankets available (100% fulfilment), is 3.0 km from the shelter, and Volunteer VOL-04 is available nearby."
    }
  ]
}
```

---

### 2.5 Volunteers, Deliveries & Recipient Confirmation

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `POST` | `/volunteers/assign` | Coordinator, Admin | Create a Delivery from a reserved Allocation and assign a Volunteer |
| `GET` | `/volunteers` | Coordinator, Admin | List active NGO volunteers for assignment |
| `GET` | `/volunteers/me/deliveries` | Volunteer | List deliveries assigned to the authenticated volunteer |
| `GET` | `/deliveries` | Coordinator, Admin | List deliveries scoped to NGO |
| `GET` | `/deliveries/{id}` | Assigned Volunteer, Coordinator, Admin | Get delivery details (volunteer sees only minimal safe beneficiary info) |
| `POST` | `/deliveries/{id}/proof-url` | Assigned Volunteer | Generate S3 presigned PUT URL for delivery proof image |
| `PATCH` | `/deliveries/{id}/status` | Assigned Volunteer, Coordinator | Transition delivery (`PICKED_UP`, `OUT_FOR_DELIVERY`, `DELIVERED`, `DELIVERY_FAILED`, `DELIVERY_CANCELLED`) with strict state-machine & ownership checks |
| `POST` | `/deliveries/{id}/confirm-receipt` | Public (with `confirmation_code`) OR Authorized Coordinator/Volunteer | Record independent recipient confirmation (`VERIFICATION_LINK`, `CONFIRMATION_CODE`, `SHELTER_REP`, `AUTHORIZED_FALLBACK`) |

---

### 2.6 Dynamic Demand Changes, Returns & Transfers

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `POST` | `/deliveries/{id}/demand-change` | Assigned Volunteer, Coordinator | Report updated shelter quantity need |
| `GET` | `/demand-changes` | Coordinator, Admin | List demand-change reports scoped to NGO |
| `POST` | `/demand-changes/{id}/approve` | Coordinator, Admin | Approve or reject demand change; adjusts undelivered allocations or initiates return/transfer |
| `POST` | `/deliveries/{id}/return` | Assigned Volunteer, Coordinator | Initiate return (`RETURN_PENDING`) or Coordinator confirms physical receipt (`RETURNED` → restores `qty_available`) |
| `POST` | `/deliveries/{id}/transfer` | Coordinator, Admin | Transfer excess picked-up/in-transit stock to another approved request without double-counting |

---

### 2.7 WhatsApp & Vapi Integrations

| Method | Path | Auth / Verification | Purpose |
|---|---|---|---|
| `POST` | `/integrations/meta/connect/start` | Volunteer (Cognito) | Initiate OTP verification for volunteer's WhatsApp phone number |
| `POST` | `/integrations/meta/connect/verify` | Volunteer (Cognito) | Verify OTP and bind verified E.164 WhatsApp number to volunteer account |
| `GET` | `/integrations/meta/webhook` | Meta `hub.verify_token` | Meta webhook verification handshake |
| `POST` | `/integrations/meta/webhook` | Meta `X-Hub-Signature-256` | Process interactive volunteer WhatsApp messages (deduplicated) |
| `POST` | `/integrations/vapi/call` | Authenticated User (Cognito) | Verify permissions, registered number & consent, then trigger Vapi outbound call |
| `GET` | `/assistant/summary` | Vapi Service Secret | Read-only operational summary for voice AI |
| `GET` | `/assistant/requests/{id}` | Vapi Service Secret | Read-only safe request status for voice AI |
| `GET` | `/assistant/inventory` | Vapi Service Secret | Read-only inventory summary for voice AI |
| `GET` | `/assistant/deliveries` | Vapi Service Secret | Read-only pending/active delivery summary for voice AI |

---

### 2.8 Admin Management & Analytics

| Method | Path | Auth / Role | Purpose |
|---|---|---|---|
| `GET` | `/admin/users` | Admin | List NGOs, coordinators, and volunteers |
| `POST` | `/admin/users` | Admin | Provision NGO coordinator or volunteer/admin (no public admin sign-up) |
| `PATCH` | `/admin/users/{id}` | Admin | Update role, NGO assignment, or active status |
| `GET` | `/admin/ngos` | Admin | List registered NGOs |
| `POST` | `/admin/ngos` | Admin | Register a new NGO |
| `GET` | `/admin/analytics` | Admin | Database-driven impact, request, inventory, low-stock, and delivery metrics |
| `GET` | `/admin/audit-logs` | Admin | Query platform audit events |

---

## 3. Refinement Notes vs. Prompt Suggested Contracts
- Added `POST /requests/upload-url` and `POST /deliveries/{id}/proof-url` so binary uploads go directly to S3 via short-lived presigned URLs instead of hitting API Gateway's 10 MB payload ceiling.
- Added `PATCH /requests/{id}/duplicate-candidates/{candidate_id}` so coordinators can explicitly record duplicate review outcomes without rejecting legitimate duplicate-shelter requests.
- Added `POST /integrations/meta/connect/start` and `/verify` to satisfy the secure WhatsApp phone-verification workflow.
