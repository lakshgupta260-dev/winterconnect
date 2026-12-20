# WinterConnect

**AI-Assisted Winter-Relief & Last-Mile Logistics Coordination Platform built on AWS**

WinterConnect connects people in urgent winter need—including individuals without smartphones or internet access—with verified NGOs, multi-hub relief warehouses, and field volunteers. It combines accessible no-login intake, **Amazon Bedrock** AI triage, **transaction-safe 6-bucket inventory**, **explainable warehouse allocation**, **Meta WhatsApp Cloud API** interactive task cards, and a **bilingual (Auto Hindi ↔ English / Hinglish) Vapi AI Voice Assistant** on a serverless AWS architecture.

## Live Deployment

- **Live Web App (Amazon CloudFront + Private S3 via OAC):** **https://d1pcauhyhf92n.cloudfront.net**
- **AWS Region:** `us-east-1` (`winterconnect-dev` SAM stack + API Gateway + Cognito + DynamoDB + Bedrock + S3)
- **What evaluators can try directly on the live URL:**
  - **Request Help** (zero-login public or volunteer-assisted request submission with live Amazon Bedrock AI triage)
  - **Track & Confirm** (check live request status and deliveries with a Request ID & Tracking Code)
  - **Staff Portal → Create Profile** (Volunteer Cognito OTP self-registration, and Coordinator signup gated by Admin `PENDING_APPROVAL`)
  - *For full multi-role testing including Admin approvals without requiring live Admin credentials, see **Option A (Offline Local Demo)** below.*

---

## Why WinterConnect

| Challenge in Relief Operations | How WinterConnect Solves It |
|---|---|
| Beneficiaries often lack smartphones or logins | Zero-login **Request Help** form; citizens or volunteers can register needs on someone's behalf, with a `WR-XXX` Request ID and 6-character Tracking Code |
| Unstructured emergency requests slow down triage | **Amazon Bedrock** (`amazon.nova-lite-v1:0`) analyzes descriptions into structured category, estimated quantity, urgency, and summary—strictly **advisory**, never auto-approving or rejecting |
| Repeated requests from the same shelter cause confusion | Heuristic **Duplicate Detection** (location/geo, time window, category, quantity, text overlap) surfaces advisory warnings for human review (*Legitimate Separate* vs. *Confirm Duplicate*) |
| Concurrent coordinators oversell limited warehouse stock | **6-Bucket ACID Inventory & Immutable Movement Ledger** using DynamoDB `TransactWriteItems` + `Idempotency-Key` protection |
| Coordinators need transparent dispatch decisions | **Explainable Allocation Engine** ranks multi-hub warehouses by availability, distance, and feasibility with plain-English explanations |
| Field volunteers need hands-free updates on the move | Unified **Volunteer Communication** card: interactive **Meta WhatsApp** menu with clickable detail buttons and a strictly read-only **Vapi** voice assistant supporting automatic mid-call English/Hindi/Hinglish switching |
| Fake or unauthorized coordinator accounts risk misuse | **Amazon Cognito RBAC** blocks pending coordinator signups (`PENDING_APPROVAL`) from dashboards and operational APIs until approved by an Admin |

---

## Architecture Overview (AWS Serverless)

```mermaid
flowchart LR
    U[Public / Staff Browser<br/>React + TypeScript + Tailwind] -->|HTTPS| CF[Amazon CloudFront + S3<br/>Static Web Hosting via OAC]
    U -->|HTTPS REST| APIGW[Amazon API Gateway]
    U -->|Auth / OTP| COG[Amazon Cognito User Pool]
    U -->|Direct Presigned Upload| S3[(Amazon S3<br/>Proofs & Attachments)]

    APIGW --> LAM[46 AWS Lambda Functions<br/>Python 3.11]
    LAM --> DDB[(9 Amazon DynamoDB Tables<br/>TransactWriteItems + GSIs)]
    LAM -->|Converse API| BED[Amazon Bedrock<br/>Nova Lite + Fallback]
    LAM --> SM[AWS Secrets Manager]

    LAM <-->|Outbound + Webhook| META[Meta WhatsApp Cloud API]
    LAM <-->|Outbound Call + Read-Only Tools| VAPI[Vapi Voice AI<br/>Deepgram Multi + LLM]
```

### Core AWS Stack ([`infrastructure/template.yaml`](./infrastructure/template.yaml))
- **Frontend Hosting:** Amazon CloudFront (`https://d1pcauhyhf92n.cloudfront.net`) fronting a private AES-256 encrypted Amazon S3 bucket (`PublicAccessBlock` enabled) via Origin Access Control (OAC) with HTTPS redirect and SPA fallback.
- **Compute & API:** Amazon API Gateway (`WinterConnectApi`) backed by **46 single-purpose AWS Lambda functions** (`python3.11` + shared `WinterConnectDepsLayer`).
- **Database:** **9 Amazon DynamoDB tables** (`PAY_PER_REQUEST`, SSE enabled) covering Requests, Inventory, Inventory Movements, Allocations, Deliveries, Demand Changes, Users, NGOs, and System Control (idempotency snapshots, webhook dedup leases, Vapi call contexts, counters, audit logs).
- **AI & Governance:** Amazon Bedrock (`bedrock:InvokeModel` / `bedrock:Converse`), Amazon Cognito (`admin`, `coordinator`, `volunteer` groups), Amazon S3 (`UploadsBucket` with public access blocked & presigned URLs), and AWS Secrets Manager (`winterconnect/integrations/<env>`).

---

## End-to-End Platform Workflow

### 1. Public Intake & Tracking (No Login Required)
- **Request Help:** Submit location, optional landmark/GPS (`Use Current GPS`), category (`Blankets`, `Warm Clothes`, `Food`, `Temporary Shelter`, `Other`), quantity, people affected, urgency, description, and optional image attachment.
- **Instant Feedback:** Returns Request ID (`WR-101+`), 6-character Verification Tracking Code, and **Bedrock AI Triage Summary**.
- **Track & Confirm:** Anyone with `Request ID + Tracking Code` can check sanitized lifecycle progress and confirm receipt independently via confirmation code.

### 2. Multi-Role Staff Access & Admin Governance
- **Volunteers:** Public self-registration with Cognito email OTP verification (`POST /auth/complete-profile`), assigned to the `volunteer` Cognito group only after verification.
- **NGO Coordinators:** Public registration stores profile as `PENDING_APPROVAL` against a verified NGO ID—**blocked from all coordinator/operational APIs** until approved by an Admin (`POST /admin/coordinators/{id}/approve`).
- **Platform Admin:** Securely provisioned only (no public admin signup). Provides live DynamoDB-driven monitoring KPIs, pending coordinator approvals, NGO registration, user provisioning/deactivation, and audit log inspection.

### 3. Coordinator Console (Triage, Multi-Hub Inventory & Allocation)
- **Triage:** Review Bedrock AI analysis, inspect advisory duplicate warnings, adjust priority, request info, approve, or reject.
- **Inventory & Movement Ledger:** Manage multiple relief hubs per NGO (`Warehouse ID + Category`, optional lat/lng coordinates) across 6 mutually exclusive stock buckets:
  `Available` · `Allocated` · `Picked Up` · `In Transit` · `Delivered` · `Return Pending`
  Every intake, reservation, pickup, transit, delivery, return, or adjustment appends an immutable entry to `InventoryMovementsTable`.
- **Explainable Allocation Engine:** Scores warehouses and recommends full or partial fulfilment with plain-English justification, then reserves stock atomically and assigns active volunteers.

### 4. Volunteer Field Workspace & Field Outreach
- **Delivery Execution:** View assigned deliveries, register offline beneficiary requests on someone's behalf, transition `ASSIGNED -> PICKED_UP -> OUT_FOR_DELIVERY -> DELIVERED` with optional S3 delivery proof, report shelter demand changes, initiate physical stock returns, or record on-site shelter representative confirmation.
- **Unified Volunteer Communication Card:** Enter a single `+91` / E.164 mobile number with two direct actions:
  - **WhatsApp Message (Meta Cloud API):** Sends an interactive prompt (`Confirm & Link` / `Ignore`) without OTPs or prior linking prerequisites. Tapping `Confirm & Link` unlocks the 3-option interactive menu:
    1. **View Assigned Tasks** — Lists active/pending deliveries only (`ASSIGNED`, `PICKED_UP`, `OUT_FOR_DELIVERY`, `RETURN_PENDING`) on clean separate lines with clickable **`View <DELIVERY_ID>`** buttons.
    2. **Delivery Details** — Shows pickup instructions, drop-off address, landmark, and confirmation status with clickable menu navigation.
    3. **Call AI Assistant** — Prompts explicit confirmation before initiating a read-only AI voice briefing.
  - **Call AI Assistant (Vapi):** Initiates an outbound read-only voice call in **Auto Hindi ↔ English Voice** (`deepgram` `multi`) without requiring prior WhatsApp linking. Volunteers can ask for pending tasks (returning item/quantity, pickup, drop-off, and landmark in one response), request status, NGO warehouse stock, or NGO summary in English, Hindi, or Hinglish.

---

## Security & Integrity Highlights

- **Strict RBAC & Server-Side Identity:** Every protected endpoint validates Cognito JWT claims and active/approved `UsersTable` records; frontend role selection or entered destination phone numbers are never trusted as proof of identity.
- **Read-Only Voice & Chat Assistants:** Non-`GET` calls to `/assistant/*` fail with `405 READ_ONLY_ASSISTANT`; untrusted `volunteer_id`, `user_id`, or `ngo_id` query parameters return `403`. Context is resolved exclusively from `X-Vapi-Secret` + server-stored `VAPI_CALL#<call_id>` (or verified `whatsapp_verified=true` phone lookup), strictly scoped to the caller's NGO (`assigned_ngo_id` required; unassigned and cross-NGO requests are denied).
- **Webhook Hardening:** Meta webhooks enforce HMAC-SHA256 `X-Hub-Signature-256` verification and lease-based event deduplication in `SystemControlTable`; Vapi webhooks verify `X-Vapi-Secret`.
- **No Oversell & Idempotent Mutations:** Atomic DynamoDB transactions (`TransactWriteItems`) protect stock reservations and lifecycle transitions, paired with `Idempotency-Key` snapshots.

---

## Repository Structure

```text
winterconnect/
├── backend/
│   ├── admin/             # Admin user/NGO provisioning, coordinator approvals, DB analytics & audit logs
│   ├── ai/                # Amazon Bedrock Converse triage + heuristic fallback + duplicate detector
│   ├── allocation/        # Explainable warehouse recommendation scoring + atomic reservations
│   ├── auth/              # Cognito self-signup completion, role checks & profile endpoint
│   ├── deliveries/        # Guarded delivery lifecycle, S3 proof URLs, demand changes, returns/transfers
│   ├── integrations/      # Meta WhatsApp Cloud API, Vapi outbound/webhooks & read-only /assistant/* tools
│   ├── inventory/         # 6-bucket stock management, adjustments & immutable movement ledger
│   ├── relief_requests/   # Public/assisted intake, tracking & coordinator triage
│   └── shared/            # Auth/RBAC, DynamoDB helpers, idempotency, validation & Secrets Manager config
├── frontend/              # React 18 + TypeScript + Vite + Tailwind CSS (Light/Dark theme + scroll reveal)
├── infrastructure/        # AWS SAM template (template.yaml) for API Gateway, 46 Lambdas, 9 DDB tables, Cognito, S3
├── local_dev/             # Moto-backed local HTTP-to-Lambda bridge & seeded demo data (no AWS account needed)
├── tests/
│   ├── unit/              # RBAC, admin, auth, duplicates, inventory concurrency, deliveries, AI, integrations
│   └── integration/       # End-to-end request -> triage -> allocation -> delivery -> WhatsApp/Vapi -> confirmation
└── docs/
    └── INTEGRATIONS_SETUP.md
```

---

## Quick Start for Evaluators

### Option A: Run 100% Locally (Offline Mock AWS via `moto`)
No AWS account or credentials required.

**1. Install Python & Node dependencies:**
```powershell
python -m pip install -r backend/requirements.txt -r requirements-dev.txt
cd frontend
npm install
cd ..
```

**2. Start the local Moto-backed API server (`http://localhost:8000/v1`):**
```powershell
python -m local_dev.server
```

**3. Configure & start the React frontend (`http://localhost:5173`):**
Set `frontend/.env.local` for local demo mode:
```env
VITE_API_BASE_URL=http://localhost:8000/v1
VITE_LOCAL_DEV=true
```
Then run:
```powershell
cd frontend
npm run dev
```

### Option B: Deploy Your Own AWS Stack (AWS SAM + S3/CloudFront or Local Vite)
1. Build and deploy the serverless backend in [`infrastructure/`](./infrastructure):
   ```powershell
   cd infrastructure
   sam validate --lint
   sam build
   sam deploy --guided
   ```
2. Point `frontend/.env.local` to the deployed `ApiBaseUrl`, `UserPoolId`, and `UserPoolClientId` outputs (with `VITE_LOCAL_DEV=false`), then run `npm run dev` locally or build `npm run build` and host `frontend/dist` on S3 + CloudFront (matching `CorsAllowedOrigin`).
3. *(Optional for live WhatsApp & Voice AI)* Populate AWS Secrets Manager (`winterconnect/integrations/<env>`) and webhooks following [`docs/INTEGRATIONS_SETUP.md`](./docs/INTEGRATIONS_SETUP.md).

---

## Verification & Documentation

- **Run full backend test suite (unit + end-to-end):**
  ```powershell
  python -m pytest
  ```
- **Verify frontend TypeScript compilation & Vite production build:**
  ```powershell
  cd frontend
  npm run build
  ```

### Additional Project Docs
- [`ARCHITECTURE.md`](./ARCHITECTURE.md) — System architecture & component design
- [`DATABASE_SCHEMA.md`](./DATABASE_SCHEMA.md) — DynamoDB tables, keys, GSIs & transaction invariants
- [`API_SPECIFICATION.md`](./API_SPECIFICATION.md) — Endpoint contracts & RBAC matrix
- [`docs/INTEGRATIONS_SETUP.md`](./docs/INTEGRATIONS_SETUP.md) — Meta WhatsApp & Vapi setup and security guide
- [`SETUP.md`](./SETUP.md) — Detailed environment & AWS CLI/SAM setup guide
