# WinterConnect — Project Status & Developer Handoff

> **Last Updated:** 2026-12-17
> **Repository:** `https://github.com/lakshgupta260-dev/winterconnect.git` (`main` branch)
> **Current Phase:** Core Application & UI Complete (Verified Locally via `moto`); Ready for Real AWS Services Connection & Live Integration Testing

---

## 1. Completed

### Backend (`backend/` — Python 3.11 AWS Lambda Modules)
- **`shared/`:** Config & Secrets Manager loader, typed error envelope, `Decimal`-safe API Gateway responses, structured CloudWatch JSON logging, DynamoDB `TransactWriteItems` wrapper, idempotency locks (`SystemControl`), Cognito JWT + DB RBAC & NGO tenant isolation, Haversine geo helper, input validation (`6/6` unit tests passing).
- **`ai/`:** Amazon Bedrock `converse` request analyzer with automatic deterministic fallback (`FALLBACK` on `ClientError`, `BotoCoreError`, `NotImplementedError`, or invalid JSON; advisory only, never auto-approves/rejects).
- **`relief_requests/`:** Public (`WEBSITE`), `NGO_ASSISTED`, and `VOLUNTEER_ASSISTED` registration (`WR-101` atomic IDs, optional requester name & contact info, SHA-256 tracking code), S3 presigned upload URLs, sanitized public tracking, non-blocking duplicate candidate detection + review (`LEGITIMATE_SEPARATE` / `CONFIRMED_DUPLICATE`), and coordinator triage/approval/rejection/priority history (`9/9` unit tests passing).
- **`inventory/` & `allocation/`:** 6 mutually exclusive stock buckets (`Available`, `Allocated`, `Picked Up`, `In Transit`, `Delivered`, `Return Pending`) with `qty_total` reconciliation invariant, immutable `InventoryMovements` ledger, deterministic explainable Python scoring engine (`POST /allocations/recommend`), partial fulfilment, multi-allocation per request, coordinator overrides, and `TransactWriteItems` concurrency/oversell prevention (`3/3` unit + thread-concurrency tests passing).
- **`deliveries/`:** Volunteer assignment, guarded delivery state machine (`ASSIGNED → PICKED_UP → OUT_FOR_DELIVERY → DELIVERED` + exception states), S3 delivery proof presigned URLs, separate recipient confirmation (`CONFIRMATION_CODE`, `VERIFICATION_LINK`, `SHELTER_REP`, `AUTHORIZED_FALLBACK`), dynamic shelter demand changes (before & after pickup), coordinator-only physical return receipt restoration, zero-double-count transfers, and NGO coordinator listing endpoints (`GET /deliveries`, `GET /volunteers`, `GET /demand-changes`) (`3/3` unit tests passing).
- **`integrations/`:**
  - **Meta WhatsApp Cloud API:** Volunteer OTP phone connect/verify, `GET` webhook challenge, `X-Hub-Signature-256` verification, `SystemControl` event deduplication, verified-volunteer lookup, unregistered number rejection, and live `TASKS` / `DETAILS` / `STATUS` routing into `deliveries.service`.
  - **Vapi AI Phone Assistant:** Consent + registered-phone-verified outbound call trigger and strictly read-only `GET /assistant/*` endpoints (`X-Vapi-Secret` verified; `405` on write methods).
- **`admin/`:** Admin-only RBAC provisioning (`GET/POST/PATCH /admin/users`, `GET/POST /admin/ngos`), 100% DynamoDB-derived `GET /admin/analytics` & impact metrics, and daily `GET /admin/audit-logs` (`2/2` unit tests passing).

### Infrastructure (`infrastructure/template.yaml`)
- Full AWS SAM template declaring Amazon Cognito User Pool + `admin`/`coordinator`/`volunteer` groups (public admin self-registration disabled), private S3 `UploadsBucket` with CORS, Secrets Manager `IntegrationSecrets`, API Gateway REST API (`v1`) with throttling + `CognitoAuthorizer`, all 9 DynamoDB tables + GSIs, and least-privilege Lambda functions.

### Frontend (`frontend/` — React + TypeScript + Vite + Tailwind CSS)
- **Polished UI (PartVision-style):** Day/Night theme toggle (`ThemeProvider`), sticky glassmorphic `Navbar`, split-screen editorial Hero + Role-based Sign-In (`LoginPage.tsx`), zero `window.prompt()` dialogs (replaced with clean `Modal` workflows and volunteer dropdowns).
- **Pages & Dashboards:**
  - `PublicRequestPage.tsx`: Accessible public + assisted request intake with optional contact details and S3 upload.
  - `TrackRequestPage.tsx`: 7-stage visual lifecycle stepper, sanitized status view, and recipient confirmation modal.
  - `CoordinatorDashboard.tsx`: AI triage, duplicate review, explainable allocation & override, volunteer dispatch, segmented 6-bucket inventory bars, movement ledger, demand-change/return/transfer approvals.
  - `VolunteerDashboard.tsx`: Assigned deliveries, status progression, S3 proof photo upload, shelter confirmation, demand-change reporting, offline beneficiary form, WhatsApp OTP connect, and Vapi call trigger.
  - `AdminDashboard.tsx`: Live DB-driven impact & operational metrics, user/NGO provisioning, and audit log viewer.

### Local Dev Runner (`local_dev/`)
- `local_dev/server.py` & `local_dev/seed.py`: Local API Gateway + `moto` DynamoDB/S3 emulator + local S3 upload proxy + pre-seeded NGOs, users, warehouse inventory, and duplicate-demo requests (`WR-101`, `WR-102`).

### Verification Status
- **Automated Backend & Local HTTP Tests (`python -m pytest`):** **27 passed in 16.30s** (unit, concurrency, E2E lifecycle, and live HTTP smoke test against `local_dev/server.py`).
- **Frontend Production Build (`cd frontend && npm run build`):** `tsc && vite build` passed (`2.78s`).

---

## 2. What Is Currently Mocked vs. Real

| Component | Current Status | Notes for Divyansh |
|---|---|---|
| Local Python Lambdas + React UI | **Working Locally** | Verified via `local_dev/server.py` + `npm run dev` |
| DynamoDB & S3 | **Emulated (`moto`)** | Real `boto3` code is complete; no live AWS tables provisioned yet |
| Amazon Bedrock | **Fallback / Mocked** | `converse` integration is implemented; locally triggers `deterministic_fallback` (`FALLBACK`) |
| Amazon Cognito | **Not Deployed** | Local mode uses `VITE_LOCAL_DEV=true` demo tokens; real Cognito pool is in `template.yaml` |
| AWS CLI & AWS SAM CLI | **Not Installed** | Not installed on current machine (`aws` and `sam` missing) |
| Meta WhatsApp & Vapi | **Mocked Adapters** | Webhook signature, dedupe, OTP, and read-only endpoints are tested locally; live external keys not configured |

---

## 3. Handoff Guide for Divyansh — Next Steps

### A. Quick Local Run (Verify Setup First)
1. Clone & enter repo:
   ```powershell
   git clone https://github.com/lakshgupta260-dev/winterconnect.git
   cd winterconnect
   ```
2. Install Python dependencies (if running on a second machine):
   ```powershell
   python -m pip install boto3 "moto[dynamodb,s3]" pytest
   ```
3. Create `frontend/.env.local` (gitignored) for local mode:
   ```env
   VITE_API_BASE_URL=http://localhost:8000/v1
   VITE_LOCAL_DEV=true
   VITE_COGNITO_REGION=us-east-1
   VITE_COGNITO_USER_POOL_ID=
   VITE_COGNITO_CLIENT_ID=
   ```
4. Install frontend dependencies & run tests:
   ```powershell
   cd frontend
   npm install
   cd ..
   python -m pytest
   ```
5. Start the app locally in two terminals:
   - Terminal 1: `python local_dev/server.py`
   - Terminal 2: `cd frontend && npm run dev`

### B. Connect Real AWS Services (Next Priority)
1. **Install AWS CLI v2 & AWS SAM CLI (Windows PowerShell):**
   ```powershell
   winget install --accept-source-agreements --accept-package-agreements Amazon.AWSCLI
   winget install --accept-source-agreements --accept-package-agreements Amazon.SAM-CLI
   ```
2. **Configure AWS Credentials & Verify Access:**
   ```powershell
   aws configure
   aws sts get-caller-identity
   ```
3. **Enable Amazon Bedrock Model Access:**
   - Open AWS Console → **Amazon Bedrock** → **Model access** in your target region (e.g., `us-east-1` or `ap-south-1`).
   - Enable `Amazon Nova Lite` (`amazon.nova-lite-v1:0`) or update `BedrockModelId` parameter in `infrastructure/template.yaml` to an enabled model.
4. **Deploy Backend & Cognito via AWS SAM:**
   ```powershell
   cd infrastructure
   sam build
   sam deploy --guided
   ```
   - Note the stack outputs: `ApiBaseUrl`, `UserPoolId`, `UserPoolClientId`, `UploadsBucketName`.
5. **Provision Initial Users in Cognito + `UsersTable`:**
   - Create initial `admin`, `coordinator`, and `volunteer` users via Cognito Admin API (`aws cognito-idp admin-create-user` + `admin-add-user-to-group`) and seed matching records in `WinterConnect_Users_<env>` (never allow public admin self-registration).
6. **Point Frontend to Live AWS:**
   - Update `frontend/.env.local` with the SAM outputs (`VITE_API_BASE_URL`, `VITE_COGNITO_REGION`, `VITE_COGNITO_USER_POOL_ID`, `VITE_COGNITO_CLIENT_ID`) and remove `VITE_LOCAL_DEV=true`.
   - Rebuild/run `npm run dev` and test live Bedrock triage, Cognito sign-in, DynamoDB transactions, and S3 presigned uploads end to end.
7. **(Optional) Populate Meta WhatsApp & Vapi Secrets:**
   - Update `winterconnect/integrations/<env>` in AWS Secrets Manager with real `META_*` and `VAPI_*` values if testing live messaging/calls.
