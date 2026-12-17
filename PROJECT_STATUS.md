# WinterConnect — Project Status & Developer Handoff

> **Last Updated:** 2026-12-18
> **Repository:** `https://github.com/lakshgupta260-dev/winterconnect.git` (`main` branch)
> **Live AWS Stack (`us-east-1`):** `winterconnect-dev` (`UPDATE_COMPLETE`, 44 Lambdas + shared `WinterConnectDepsLayer`)
> **Current Phase:** Core End-to-End AWS Lifecycle Verified Live; Next Focus: Live Meta WhatsApp, Auto-Multilingual Vapi Voice, and Interactive UI Loading States

---

## 1. What Laksh Has Done & Verified Live on AWS

1. **Full AWS SAM Backend Deployed (`us-east-1`, Stack `winterconnect-dev`):**
   - **Shared Dependency Layer (`WinterConnectDepsLayer`):** Moved `boto3` out of `backend/requirements.txt` into `backend_layer/requirements.txt` (dev tools in `requirements-dev.txt`), eliminating 40x duplicate dependency packaging.
   - **API Gateway (`WinterConnectApi`, Stage `v1`):** Deployed at `https://8q1cqh5wy5.execute-api.us-east-1.amazonaws.com/v1` with `CorsAllowedOrigin=http://localhost:5173` (parameterized for production domain later) and `DEFAULT_4XX`/`DEFAULT_5XX` CORS GatewayResponses.
   - **DynamoDB (9 On-Demand Tables):** All `WinterConnect_*_dev` tables deployed and reconciled.
   - **Amazon S3 (`UploadsBucket`):** `winterconnect-uploads-dev-216491846017` deployed with all 4 public access blocks enabled and `AES256` encryption.
   - **Amazon Bedrock (`amazon.nova-lite-v1:0`):** Account verification completed; live Bedrock `Converse` triage is verified working (`COMPLETED`), with Bedrock IAM policies scoped to foundation-model and inference-profile ARNs (no `Resource: '*'`), and deterministic fallback preserved.

2. **Hardened Cognito Authentication, Role Validation & Approval Workflow:**
   - **Public Volunteer Registration (`CREATE PROFILE`):** Email OTP verification via Cognito → `POST /auth/complete-profile` (`CompleteProfileFunction`) verifies NGO existence in `NGOsTable`, assigns the `volunteer` Cognito group only after verification, and logs audit events.
   - **NGO Coordinator Pending Approval:** Coordinator self-registration validates NGO existence, saves profile as `PENDING_APPROVAL` (`active: false`) **without** granting the `coordinator` Cognito group, and displays `"Your coordinator registration is awaiting Admin approval."`. Operational APIs reject pending coordinators (`403`).
   - **Admin Approval (`POST /admin/users/{id}/approve`):** `ApproveCoordinatorFunction` + **Pending NGO Coordinator Approvals** UI in `AdminDashboard.tsx` lets only authenticated Admins approve/reject idempotently. Public Admin self-registration remains blocked (`403`).
   - **Sign-In Validation (`GET /auth/me`):** `GetAuthProfileFunction` validates Cognito group + `UsersTable` status on login; role selector mismatches on `LoginPage.tsx` are rejected and never trusted for backend authorization.

3. **Frontend & UX Updates:**
   - Updated `LoginPage.tsx` with **SIGN IN | CREATE PROFILE** segmented tabs, role validation, and OTP confirmation flow.
   - Upgraded `Navbar.tsx` theme switcher to a sliding **Day / Night pill toggle** and fixed `index.html` `<body>` dark-mode classes.
   - Configured hybrid local development (`frontend/.env.local`, gitignored) running React/Vite locally against live AWS resources.

4. **End-to-End Live AWS Walkthrough Completed (`WR-103` → `DL-3763054E53` → `CSCSFE`):**
   - Seeded initial **Admin** (`admin@winterconnect.local`) and **`NGO-DELHI-01`** (*Delhi Winter Relief Foundation*).
   - Submitted public request **`WR-103`** (`20` Blankets) → live Bedrock `HIGH` summary (`COMPLETED`).
   - Self-registered **Volunteer** (`lakshgupta2103@gmail.com`) via Cognito email OTP and **Coordinator** (`lakshgupta260@gmail.com`) via `PENDING_APPROVAL` → Admin approval.
   - Approved `WR-103`, added `50` Blankets in `WH-DELHI-01` (*Kashmere Gate Hub*), ran Explainable Allocation Engine (`Score 93.79`), reserved `20`, dispatched `DL-3763054E53`, completed `ASSIGNED → PICKED_UP → OUT_FOR_DELIVERY → DELIVERED` (with S3 proof upload), and confirmed receipt via **`Track & Confirm`** using code **`CSCSFE`**.
   - Verified 6-bucket inventory reconciliation (`30 Available + 20 Delivered = 50 Total`), immutable Movement Ledger entries, and live DB-driven Admin Impact counters (`Requests Fulfilled: 1`, `Blankets Distributed: 20`, `People Assisted: 20`).

5. **Automated Test Status:**
   - `python -m pytest`: **31 / 31 passing** (includes `tests/unit/test_auth_self_registration.py`).
   - `cd frontend && npm run build`: `tsc && vite build` passing.

---

## 2. Current Real vs. Mocked / Pending Status

| Component | Current Status | Details |
|---|---|---|
| AWS API Gateway, 44 Lambdas & Layer | **Live (`us-east-1`)** | Stack `winterconnect-dev` (`UPDATE_COMPLETE`) |
| DynamoDB (9 tables) & S3 Uploads | **Live (`us-east-1`)** | Tested E2E including presigned URLs & ACID transactions |
| Amazon Cognito (`us-east-1_8JtCcrMjL`) | **Live (`us-east-1`)** | Email OTP signup, Admin approval, JWT RBAC verified live |
| Amazon Bedrock (`amazon.nova-lite-v1:0`) | **Live (`us-east-1`)** | Verified `COMPLETED` on live `POST /requests` with fallback intact |
| Meta WhatsApp Cloud API | **Code Ready / Unconfigured** | Secrets in `winterconnect/integrations/dev` still contain `REPLACE_ME` |
| Vapi AI Phone Assistant | **Code Ready / Needs Auto-Language + Secrets** | Currently has manual language dropdown (`Hindi / English / Hinglish`) and `REPLACE_ME` secrets |

---

## 3. Handoff Tasks for Divyansh (Immediate Priorities)

### Task A — Make Frontend Interactive with Loading Indicators (All Dashboards & Forms)
Users currently see a ~1–2s pause on AWS Lambda calls without button feedback. Add clear loading indicators across all interactive actions so users immediately see progress and cannot double-click:
- **`frontend/src/dashboards/CoordinatorDashboard.tsx`:** Add a `busyKey` / loading spinner (`Loader2` with `animate-spin` from `lucide-react`) on action buttons (`Approve`, `Reject`, `Request Info`, `Priority`, `Re-run AI`, `Recommend Allocation`, `Approve & Reserve`, `Assign Volunteer`, `Add Stock SKU`, `Adjust Stock`, `Approve/Reject Demand Change`, `Confirm Physical Return`, `Transfer Stock`), plus lightweight/optimistic refresh where appropriate instead of blocking UI silently during `refreshAll()`.
- **`frontend/src/dashboards/VolunteerDashboard.tsx`:** Add loading states on `Mark Picked Up`, `Start Delivery`, `Mark Delivered`, `Record Shelter Rep Confirmation`, `Report Demand Change`, `Initiate Return`, `Send OTP`, `Verify OTP`, and `Request AI Call`.
- **`frontend/src/dashboards/AdminDashboard.tsx`:** Add loading states on `Approve Coordinator`, `Reject`, `Create User`, `Deactivate/Activate`, `Add NGO`, and `Refresh`.
- **`frontend/src/pages/PublicRequestPage.tsx` & `TrackRequestPage.tsx`:** Ensure submit/track/confirm buttons consistently show animated spinner + disabled state during AWS requests.

### Task B — Upgrade Vapi to Auto-Switch Hindi / English (Remove Language Dropdown) & Connect Live Vapi
1. **Frontend (`frontend/src/dashboards/VolunteerDashboard.tsx` & `frontend/src/services/api.ts`):**
   - **Remove** the `Hindi / English / Hinglish` `<select>` dropdown from the Vapi AI Phone Assistant card.
   - Replace with a direct one-click **`Request AI Call`** button (sending `language: "auto"` or omitting manual language choice).
2. **Backend (`backend/integrations/vapi.py` & `tests/unit/test_integrations_pipeline.py`):**
   - Update `initiate_vapi_call` so `language` defaults to `"auto"` (accept `"auto"` instead of requiring user selection of `en`/`hi`/`hinglish`).
   - Pass multilingual auto-detection settings in `assistantOverrides` (for example, `transcriber: {"provider": "deepgram", "model": "nova-2", "language": "multi"}` and a system/variable instruction telling the assistant to detect and seamlessly switch between **English and Hindi/Hinglish** based on how the volunteer speaks on the call).
3. **Live Vapi Account & Secrets Setup (`winterconnect/integrations/dev` in `us-east-1`):**
   - Create/configure the Vapi Assistant with **read-only tools** pointing to the deployed API Gateway (`https://8q1cqh5wy5.execute-api.us-east-1.amazonaws.com/v1/assistant/summary`, `/assistant/requests/{id}`, `/assistant/inventory`, `/assistant/deliveries`) passing the `X-Vapi-Secret` header.
   - Populate real values in AWS Secrets Manager (`winterconnect/integrations/dev`) for `VAPI_API_KEY`, `VAPI_ASSISTANT_ID`, `VAPI_PHONE_NUMBER_ID`, and `VAPI_SERVICE_SECRET` (never commit secrets to Git!).
   - Verify end-to-end outbound call initiation and live Hindi ↔ English auto-switching during the call.

### Task C — Connect & Verify Live Meta WhatsApp Cloud API
1. **Meta Developer Portal Setup:**
   - Configure WhatsApp Business Cloud API app, phone number ID, permanent/system-user access token, app secret, and verify token.
   - Set Webhook Callback URL to `https://8q1cqh5wy5.execute-api.us-east-1.amazonaws.com/v1/integrations/meta/webhook` and subscribe to `messages`.
2. **AWS Secrets Manager (`winterconnect/integrations/dev` in `us-east-1`):**
   - Update `META_APP_SECRET`, `META_VERIFY_TOKEN`, `META_ACCESS_TOKEN`, and `META_PHONE_NUMBER_ID` via AWS Console or CLI.
3. **Live Verification Checklist:**
   - Confirm Meta webhook `GET` challenge verification passes.
   - Connect a real volunteer phone number via OTP from **Volunteer Field Workspace**, verify OTP delivery, and test live inbound WhatsApp commands (`TASKS`, `DETAILS <DELIVERY_ID>`, `STATUS <DELIVERY_ID> ...`) with `X-Hub-Signature-256` validation.

---

## 4. Quick Local Frontend Setup for Divyansh (Hybrid AWS Mode)

To run the React frontend locally against the already-deployed `winterconnect-dev` AWS backend, create `frontend/.env.local` (gitignored):

```env
VITE_API_BASE_URL=https://8q1cqh5wy5.execute-api.us-east-1.amazonaws.com/v1
VITE_LOCAL_DEV=false
VITE_COGNITO_REGION=us-east-1
VITE_COGNITO_USER_POOL_ID=us-east-1_8JtCcrMjL
VITE_COGNITO_CLIENT_ID=1c10k4midcao12ggpc86h687ih
```

Then run:
```powershell
cd frontend
npm install
npm run dev
```

*(Note: After editing any backend files in `backend/` or `infrastructure/template.yaml`, run `python -m pytest`, then rebuild & deploy from `infrastructure/` with `sam build` and `sam deploy`.)*
