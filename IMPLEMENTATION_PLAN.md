# WinterConnect — Implementation Plan & State Machines

> **Status:** Planning Phase (Pre-Implementation)
> **Last Updated:** 2026-12-17

## 1. Domain State Machines

### 1.1 Request Lifecycle
```
RECEIVED ──(auto/manual AI analysis)──▶ UNDER_REVIEW
UNDER_REVIEW ──▶ INFO_REQUESTED ──▶ UNDER_REVIEW
UNDER_REVIEW ──▶ REJECTED (terminal, requires reason)
UNDER_REVIEW ──▶ APPROVED
APPROVED ──(partial reserve)──▶ PARTIALLY_ALLOCATED
APPROVED / PARTIALLY_ALLOCATED ──(100% reserved)──▶ ALLOCATED
PARTIALLY_ALLOCATED / ALLOCATED ──▶ DELIVERY_IN_PROGRESS
DELIVERY_IN_PROGRESS ──(all delivered & remaining=0)──▶ DELIVERED
DELIVERY_IN_PROGRESS ──(partial delivered & remaining>0)──▶ PARTIALLY_FULFILLED
```

### 1.2 Allocation Lifecycle
`RESERVED` → `PARTIALLY_PICKED_UP` / `IN_PROGRESS` → `FULFILLED`
Exception paths: `RESERVED → CANCELLED` (releases `qty_allocated` back to `qty_available`), `IN_PROGRESS → PARTIALLY_RETURNED`.

### 1.3 Delivery Lifecycle & Guarded Transitions
| From State | Allowed Next States | Authorized Actor | Inventory Bucket Effect |
|---|---|---|---|
| `ASSIGNED` | `PICKED_UP`, `DELIVERY_CANCELLED` | Assigned Volunteer (pickup/cancel), Coordinator (cancel) | `PICKED_UP`: `allocated -q, picked_up +q`; `CANCELLED`: `allocated -q, available +q` |
| `PICKED_UP` | `OUT_FOR_DELIVERY`, `RETURN_PENDING`, `TRANSFER_PENDING` | Assigned Volunteer (transit/return), Coordinator (transfer/return) | `OUT_FOR_DELIVERY`: `picked_up -q, in_transit +q`; `RETURN_PENDING`: `picked_up -q, return_pending +q` |
| `OUT_FOR_DELIVERY` | `DELIVERED`, `DELIVERY_FAILED`, `RETURN_PENDING`, `TRANSFER_PENDING` | Assigned Volunteer (deliver/fail/return), Coordinator (transfer) | `DELIVERED`: `in_transit -q, delivered +q`; `DELIVERY_FAILED` / `RETURN_PENDING`: `in_transit -q, return_pending +q` |
| `RETURN_PENDING` | `RETURNED` | **Coordinator ONLY** (after physical receipt) | `return_pending -q, available +q` |
| `TRANSFER_PENDING` | `DELIVERY_CANCELLED` (re-allocated to target) | **Coordinator ONLY** | Moves `in_transit`/`picked_up` directly to target `allocated` |
| `DELIVERED`, `RETURNED`, `DELIVERY_CANCELLED` | *(Terminal — no transitions)* | — | — |

> **Recipient Confirmation Invariant:** Transitioning to `DELIVERED` never sets `recipient_confirmation_status = CONFIRMED`. Recipient confirmation is recorded independently via `POST /deliveries/{id}/confirm-receipt`.

---

## 2. Two-Developer Task Division

### Shared Responsibilities (Day 1 Alignment & Day 4 Integration)
- Freeze `DATABASE_SCHEMA.md` and `API_SPECIFICATION.md` contracts before parallel coding.
- AWS SAM `template.yaml`, Cognito User Pool/Groups, S3 bucket, DynamoDB tables.
- End-to-end integration testing, concurrency verification, security review, and demo deck.

### Developer 1 — Requests, AI, Duplicate Detection & Frontend Auth/Triage
| Area | Deliverables |
|---|---|
| **Backend (`requests/`, `ai/`, `admin/`)** | `POST /requests`, `POST /requests/upload-url`, `GET /requests`, `GET /requests/{id}`, `GET /requests/{id}/tracking`, `PATCH /requests/{id}/status`, Bedrock `ai/` analyzer + fallback, duplicate detection heuristic + review endpoint, Admin analytics & user management |
| **Frontend (`pages/`, `dashboards/`)** | Public request registration form, Public Request Tracker, Recipient Confirmation page, Cognito Auth context/login, NGO Request Triage & AI/Duplicate Review UI, Admin Dashboard |
| **Tests** | Public/assisted registration, missing contact info, Bedrock fallback, duplicate flags (no auto-reject), approval/rejection RBAC, sanitized tracking |

### Developer 2 — Inventory, Allocation Engine, Deliveries, Ledger & Integrations
| Area | Deliverables |
|---|---|
| **Backend (`inventory/`, `allocation/`, `deliveries/`, `integrations/`)** | Inventory CRUD & 6-bucket invariant, Movement Ledger, Explainable Allocation Engine (`recommend` + transactional `reserve`), Volunteer assignment, Delivery state machine + S3 proof, Recipient confirmation, Demand Changes + Returns/Transfers, Meta WhatsApp webhook & OTP verification, Vapi outbound call + read-only `/assistant/*` endpoints |
| **Frontend (`dashboards/`, `components/`)** | Warehouse Inventory & Movement Ledger UI, Allocation Recommendation & Override UI, Volunteer Delivery Workspace, Demand-Change & Return/Transfer approval UI, WhatsApp connect & Vapi call triggers |
| **Tests** | Concurrency & oversell prevention, partial fulfilment, allocation override, delivery state guardrails, demand change before/after pickup, physical return restoration, WhatsApp signature/dedupe/unregistered rejection, Vapi read-only enforcement, 6-bucket reconciliation |

---

## 3. Four-Day Implementation Roadmap

### Day 1 — Foundation & Request Intake
1. Install/configure AWS CLI, AWS SAM CLI, Python test deps (`boto3`, `moto`, `pytest`), and scaffold `backend/`, `frontend/`, `infrastructure/template.yaml`.
2. Provision/verify DynamoDB tables, S3 bucket, Cognito User Pool + `admin`/`coordinator`/`volunteer` groups.
3. Implement `shared/` utilities (auth/RBAC, DynamoDB transaction helpers, idempotency, validation).
4. Implement `POST /requests`, `WR-XXX` sequence counter, S3 presigned upload, `GET /requests/{id}/tracking`.
5. Implement Bedrock analysis + deterministic fallback.
6. Set up React + Vite + Tailwind + public request form & tracker.

### Day 2 — Core NGO Operations & Allocation Engine
1. Implement Duplicate Detection (`Requests.GSI2_CategoryCreated` + geo/qty/text scoring) & Coordinator triage/approval (`PATCH /requests/{id}/status`).
2. Implement Inventory CRUD (`GET/POST/PATCH /inventory`) and immutable Movement Ledger.
3. Implement Explainable Allocation Engine (`POST /allocations/recommend`) with deterministic scoring and plain-English explanations.
4. Implement transaction-safe reservation (`POST /allocations`) supporting partial fulfilment and coordinator overrides.
5. Build NGO Coordinator dashboard (triage, inventory, allocation approval/override).

### Day 3 — Delivery Lifecycle, Demand Changes & Integrations
1. Implement Volunteer assignment (`POST /volunteers/assign`) and Delivery state machine (`PATCH /deliveries/{id}/status`) + S3 proof URLs.
2. Implement separate Recipient Confirmation (`POST /deliveries/{id}/confirm-receipt`).
3. Implement Dynamic Demand Changes (`POST /deliveries/{id}/demand-change`, `POST /demand-changes/{id}/approve`) and Returns/Transfers (`return`, `transfer`).
4. Implement Meta WhatsApp OTP verification + signed webhook handler (with mock test suite if Meta Business credentials are still pending).
5. Implement Vapi outbound call trigger + strictly read-only `/assistant/*` endpoints.
6. Build Volunteer workspace & Admin analytics dashboard.

### Day 4 — Verification, Hardening & Demo Readiness
1. Run concurrency stress tests (simultaneous allocation attempts on limited stock) and full 6-bucket inventory reconciliation test suite.
2. Validate RBAC boundaries (attempt cross-NGO access, volunteer privilege escalation, unregistered WhatsApp access, Vapi write attempts).
3. Deploy full SAM stack to AWS and verify live Bedrock, DynamoDB, Cognito, S3, and frontend integration.
4. Seed realistic demo scenarios (including partial fulfilment, dynamic demand change after pickup, and recipient confirmation) and rehearse demo.

---

## 4. Technical Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| **AWS CLI / SAM CLI / boto3 not yet installed locally & no AWS credentials configured** | Blocks live AWS deployment and Bedrock verification | Install AWS CLI v2, SAM CLI, `boto3`/`moto`; build all Lambdas against clean `boto3` interfaces so unit/integration tests run locally with `moto` immediately while AWS account setup proceeds |
| **Bedrock model access not enabled in target region** | AI analysis calls fail with `AccessDeniedException` | Implement automatic deterministic keyword/rule fallback (`ai_analysis.status = FALLBACK`) so request registration never fails |
| **Meta WhatsApp Business verification / Vapi API keys delayed** | Live external messaging/calls unavailable during early dev | Build full signature verification, OTP flow, and read-only endpoints behind adapter interfaces; clearly mark mocked tests vs live-verified integrations |
| **Concurrent volunteer/coordinator stock reservations** | Overselling or negative inventory | Mandatory `TransactWriteItems` with `qty_available >= :q`, optimistic `version`, and `SystemControl` idempotency lock |
| **4-day hackathon scope creep (e.g., offline sync)** | Incomplete core delivery flow | Strictly prioritize Request → AI → Approval → Allocation → Delivery → Recipient Confirmation → Demand Change before optional offline caching |
