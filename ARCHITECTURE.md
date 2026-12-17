# WinterConnect — System Architecture

> **Status:** Planning Phase (Pre-Implementation)
> **Last Updated:** 2026-12-17

## 1. High-Level Overview

**WinterConnect** is an AI-powered winter-relief and volunteer coordination platform connecting people needing winter assistance (blankets, warm clothes, food, temporary shelter) with NGOs, warehouses, and volunteers.

### Core Accessibility Principle
Access to assistance never depends on technology ownership. Beneficiaries can submit requests without logging in, owning a smartphone, or providing contact details. NGO coordinators and volunteers can also register requests on behalf of offline beneficiaries.

### End-to-End Lifecycle
```
Request Registration (Public / NGO-assisted / Volunteer-assisted)
  → AI Analysis (Amazon Bedrock + deterministic fallback)
  → Duplicate Detection (Geo + time + category + quantity + text similarity)
  → NGO Verification & Approval (Approve / Reject / Request Info / Reprioritize)
  → Intelligent Resource Allocation Engine (Explainable Python scoring)
  → Transaction-Safe Inventory Reservation (DynamoDB TransactWriteItems + Ledger)
  → Volunteer Assignment
  → Delivery Lifecycle (Assigned → Picked Up → Out for Delivery → Delivered)
  → Recipient Confirmation (Verification link / code / shelter rep / authorized fallback)
  → Inventory Reconciliation & Dynamic Demand Changes (Returns / Transfers)
```

---

## 2. Technology Stack & Architectural Constraints

| Layer | Technology | Purpose |
|---|---|---|
| **Frontend** | React, TypeScript, Vite, Tailwind CSS | Public request form, tracking portal, NGO/Volunteer/Admin dashboards |
| **Auth** | Amazon Cognito (User Pool + Groups) | Authentication & JWT claims for Coordinators, Volunteers, Admins |
| **API** | Amazon API Gateway (REST API) | Public, Cognito-authorized, and webhook endpoints with rate limiting |
| **Compute** | Python 3.11 AWS Lambda | Business logic, RBAC enforcement, allocation engine, integrations |
| **Database** | Amazon DynamoDB (On-Demand) | Primary datastore with conditional writes & ACID transactions |
| **Storage** | Amazon S3 (Presigned URLs) | Request attachments and delivery proof images |
| **AI** | Amazon Bedrock (Runtime API) | Structured request analysis, urgency reasoning, concise summarization |
| **Observability** | Amazon CloudWatch | Structured JSON logs, Lambda metrics, error alarms |
| **IaC** | AWS SAM (`template.yaml`) | Reproducible provisioning of API, Lambdas, DynamoDB, S3, Cognito |
| **Integrations** | Meta WhatsApp Cloud API, Vapi | Authenticated volunteer WhatsApp workflow & read-only AI voice assistant |

### Non-Negotiable Architectural Rules
- Deployed backend uses **Python AWS Lambda** behind **Amazon API Gateway** (no separately deployed FastAPI backend).
- **Amazon DynamoDB** is the primary database.
- All authorization is enforced **inside backend Lambda functions** (never rely on frontend UI hiding).
- All secrets reside in **AWS Secrets Manager / SSM Parameter Store** and `.env` locally (never in frontend bundles or Git).
- Bedrock and the Allocation Engine are **decision-support only**—human NGO coordinators approve requests and allocations.

---

## 3. System Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients & External Channels"]
        Public["Public Requester\n(No Login)"]
        StaffWeb["NGO Coordinator / Volunteer / Admin\n(React + Vite + Tailwind)"]
        WhatsApp["Meta WhatsApp Cloud API\n(Verified Volunteers)"]
        Vapi["Vapi Voice AI\n(Outbound Read-Only Calls)"]
    end

    subgraph Edge["Auth & API Edge"]
        Cognito["Amazon Cognito\n(User Pool + RBAC Groups)"]
        APIGW["Amazon API Gateway\n(REST API + Throttling + Cognito Authorizer)"]
    end

    subgraph Compute["AWS Lambda (Python 3.11)"]
        ReqLambda["Requests & Tracking Lambda"]
        AILambda["Bedrock Analysis & Duplicate Lambda"]
        InvLambda["Inventory & Ledger Lambda"]
        AllocLambda["Allocation Engine Lambda"]
        DelivLambda["Deliveries & Demand Change Lambda"]
        WALambda["Meta WhatsApp Webhook Lambda"]
        VapiLambda["Vapi Call & Read-Only Assistant Lambda"]
        AdminLambda["Admin & Analytics Lambda"]
    end

    subgraph Data["AWS Persistence & AI"]
        DDB[("Amazon DynamoDB\n(Requests, Inventory, Allocations,\nDeliveries, Movements, DemandChanges,\nUsers, NGOs, SystemControl)")]
        S3[("Amazon S3\n(Private Bucket + Presigned URLs)")]
        Bedrock["Amazon Bedrock\n(Decision-Support Analysis)"]
        Secrets["AWS Secrets Manager / SSM"]
        CW["Amazon CloudWatch\n(Logs & Metrics)"]
    end

    Public --> APIGW
    StaffWeb --> Cognito
    StaffWeb --> APIGW
    WhatsApp -->|Signed Webhooks| APIGW
    Vapi -->|Tool/Read-only API Calls| APIGW

    APIGW --> ReqLambda
    APIGW --> AILambda
    APIGW --> InvLambda
    APIGW --> AllocLambda
    APIGW --> DelivLambda
    APIGW --> WALambda
    APIGW --> VapiLambda
    APIGW --> AdminLambda

    ReqLambda --> DDB
    ReqLambda --> S3
    ReqLambda -->|Invoke / Async| AILambda
    AILambda --> Bedrock
    AILambda --> DDB
    InvLambda --> DDB
    AllocLambda --> DDB
    DelivLambda --> DDB
    DelivLambda --> S3
    WALambda --> DDB
    WALambda --> Secrets
    VapiLambda --> DDB
    VapiLambda --> Secrets
    AdminLambda --> DDB
    Compute --> CW
```

---

## 4. Component Responsibilities

### 4.1 Frontend (`frontend/`)
- **Public Portal**: Request submission (with optional contact info & image upload via S3 presigned POST/PUT), Request Tracker (`Request ID + tracking code`), and Recipient Confirmation page.
- **Coordinator Workspace**: Triage queue with Bedrock AI badges and duplicate warnings, Approval/Rejection/Reprioritization modal, Warehouse Inventory manager, Explainable Allocation Recommendation panel (approve/override), Volunteer assignment, Delivery monitor, Demand-change approvals, Returns/Transfers, Movement Ledger viewer.
- **Volunteer Workspace**: Assigned deliveries list, pickup/drop-off instructions, status transition controls, delivery proof photo upload, on-behalf-of-beneficiary request registration, WhatsApp number verification flow, Vapi call request button, demand-change/issue reporting.
- **Admin Dashboard**: User/NGO/Volunteer management, database-driven Impact & Analytics dashboards, low-stock alerts, audit log inspection.

### 4.2 Backend Modules (`backend/`)
- `shared/`: Auth/JWT/RBAC middleware, DynamoDB client & transaction helpers, idempotency guard, response/error formatter, Pydantic validation schemas, structured CloudWatch logger, geo-distance (Haversine) utility.
- `requests/`: Registration, validation, sequential Request ID generation (`WR-XXX`), S3 presigned upload URLs, duplicate detection heuristic, NGO approval/rejection/priority workflow, sanitized public tracking view.
- `ai/`: Bedrock runtime invocation (`Converse` / `InvokeModel` API), structured JSON extraction, deterministic keyword/rule-based fallback when Bedrock is unavailable or throttled.
- `inventory/`: Warehouse stock creation/adjustments, 6-bucket invariant enforcement, immutable movement ledger recording.
- `allocation/`: Deterministic, transparent Python scoring engine recommending warehouse, fulfilment quantity (including partial fulfilment), volunteer, and plain-English explanation. Atomic reservation via `TransactWriteItems`.
- `volunteers/` & `deliveries/`: Delivery state-machine validation, volunteer assignment, S3 proof presigned URLs, recipient confirmation workflow, dynamic demand-change handling, returns, and transfers.
- `integrations/`:
  - **Meta WhatsApp**: `X-Hub-Signature-256` verification, event deduplication, OTP phone verification, role-locked volunteer menu (`View Assigned Tasks`, `Check Delivery Details`, `Update Delivery Status`, `Contact AI Assistant`).
  - **Vapi**: Authenticated outbound call trigger + strictly read-only assistant endpoints (`/assistant/*`) gated by service auth token and scoped read permissions.

---

## 5. Security & Authorization Boundaries

1. **Public Endpoints** (No Cognito JWT; protected by API Gateway throttling + strict payload validation):
   - `POST /requests` (public submission)
   - `POST /requests/upload-url` (scoped short-lived S3 presigned URL for request attachments)
   - `GET /requests/{id}/tracking` (requires matching `tracking_code` or verification token; returns sanitized status only)
   - `POST /deliveries/{id}/confirm-receipt` (public confirmation link/code path OR authenticated coordinator/volunteer alternative confirmation)
2. **Authenticated Endpoints** (Cognito Authorizer + Lambda RBAC):
   - Claims verified from API Gateway authorizer context (`sub`, `cognito:groups`).
   - User profile fetched/checked in `UsersTable` to bind `ngo_id`, `role`, and `active` status.
   - Coordinators can only mutate requests/inventory/deliveries within their authorized `ngo_id` (unless `admin`).
   - Volunteers can only view/update deliveries assigned to their own `volunteer_id`.
   - Admin endpoints reject non-`admin` groups with `403 Forbidden`. Public admin registration is disabled in Cognito.
3. **Webhook & Assistant Endpoints**:
   - Meta Webhook: `GET` challenge verified with `META_VERIFY_TOKEN`; `POST` verified via HMAC-SHA256 `X-Hub-Signature-256` using `META_APP_SECRET`. Unregistered phone numbers receive no operational data.
   - Vapi Assistant Endpoints (`/assistant/*`): Verified via `X-Vapi-Secret` / bearer token stored in Secrets Manager; strictly **GET / read-only** handlers with no write permissions in their IAM role.
