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

## 3. Handoff Tasks for Divyansh (Code & Tests Only — Laksh Will Plug In Live Credentials)

> **Ownership Split:** Divyansh implements **all code, API adapters, error handling, UI polish, and tests** below so the platform is 100% plug-and-play. Laksh already has the Meta & Vapi accounts/credentials on his machine and will plug them into AWS Secrets Manager (`winterconnect/integrations/dev`) and test the live calls/messages afterward. **Do not hardcode or commit any credentials.**

### Task A — Make Frontend Interactive with Loading Indicators (All Dashboards & Forms)
Users currently see a ~1–2s pause on AWS Lambda calls without button feedback. Add clear loading indicators across all interactive actions so users immediately see progress and cannot double-click:
- **`frontend/src/dashboards/CoordinatorDashboard.tsx`:** Add a `busyKey` / loading spinner (`Loader2` with `animate-spin` from `lucide-react`) on action buttons (`Approve`, `Reject`, `Request Info`, `Priority`, `Re-run AI`, `Recommend Allocation`, `Approve & Reserve`, `Assign Volunteer`, `Add Stock SKU`, `Adjust Stock`, `Approve/Reject Demand Change`, `Confirm Physical Return`, `Transfer Stock`), plus lightweight/optimistic refresh where appropriate instead of blocking UI silently during `refreshAll()`.
- **`frontend/src/dashboards/VolunteerDashboard.tsx`:** Add loading states on `Mark Picked Up`, `Start Delivery`, `Mark Delivered`, `Record Shelter Rep Confirmation`, `Report Demand Change`, `Initiate Return`, `Connect WhatsApp`, and `Request AI Call`.
- **`frontend/src/dashboards/AdminDashboard.tsx`:** Add loading states on `Approve Coordinator`, `Reject`, `Create User`, `Deactivate/Activate`, `Add NGO`, and `Refresh`.
- **`frontend/src/pages/PublicRequestPage.tsx` & `TrackRequestPage.tsx`:** Ensure submit/track/confirm buttons consistently show animated spinner + disabled state during AWS requests.

### Task B — Make Vapi Code 100% Plug-and-Play with Automatic Hindi / English Switching & PartVision-Style Phone UI
1. **Remove Manual Language Dropdown & Redesign Phone/Vapi Cards (`frontend/src/dashboards/VolunteerDashboard.tsx` & `frontend/src/services/api.ts`):**
   - **Remove** the `English / Hindi / Hinglish` `<select>` dropdown from **Vapi AI Phone Assistant (Read-Only)**.
   - **Redesign the phone number entry section (`Connect Verified WhatsApp` + `Vapi AI Phone Assistant`)** to match the clean **PartVision UI style** used in `LoginPage.tsx` (uppercase micro-labels `text-xs font-bold uppercase tracking-wider`, clean country-code `+91` prefix badge + phone input, pending/connected status badge, and helper caption — **no OTP box**).
   - Replace the Vapi dropdown + button row with an **"Auto Hindi ↔ English Voice"** badge/caption, verified phone summary, and a single **`Request AI Call`** button (sending `language: "auto"` with a loading spinner).
2. **Backend Auto-Language & Vapi Payload (`backend/integrations/vapi.py`):**
   - Update `initiate_vapi_call` so `language` defaults to `"auto"` (accept `"auto"` instead of forcing `en`/`hi`/`hinglish`).
   - Pass multilingual auto-detection settings in `assistantOverrides` (e.g., `transcriber: {"provider": "deepgram", "model": "nova-2", "language": "multi"}` and clear prompt/variable instructions so Vapi automatically detects and switches seamlessly between **Hindi, Hinglish, and English** mid-call based on what the volunteer speaks).
   - Verify Vapi `POST /integrations/vapi/call` handles Vapi HTTP `4xx`/`5xx` error responses cleanly and returns clear actionable errors.
3. **Verify Read-Only Vapi Tool Webhook Compatibility (`backend/integrations/handler.py` & `vapi.py`):**
   - Double-check `GET /assistant/summary`, `GET /assistant/requests/{id}`, `GET /assistant/inventory`, and `GET /assistant/deliveries` responses are concise and speech-friendly for Vapi voice tools, enforce `X-Vapi-Secret` cleanly, and support both direct query calls and standard Vapi tool payload formats if needed (remain strictly read-only — `405` on writes).
   - Add/update unit tests in `tests/unit/test_integrations_pipeline.py` covering `language="auto"` + multilingual `assistantOverrides` + mocked live Vapi HTTP call.

### Task C — PartVision-Style Interactive WhatsApp Integration (No OTP Flow)
> **Before implementing:** Inspect `backend/integrations/meta_whatsapp.py`, `backend/integrations/handler.py`, `frontend/src/dashboards/VolunteerDashboard.tsx`, `frontend/src/services/api.ts`, `infrastructure/template.yaml`, and `tests/unit/test_integrations_pipeline.py`, and report/confirm the exact planned changes before editing. **Do not deploy to AWS** (`sam deploy` stays with Laksh) and **do not modify unrelated modules**.

1. **Frontend (`frontend/src/dashboards/VolunteerDashboard.tsx` & `services/api.ts`):**
   - Keep the WhatsApp phone-number input (in PartVision style).
   - Replace **`Send OTP`** with **`Connect WhatsApp`**.
   - **Remove the OTP input and OTP verification UI entirely.**
   - On clicking **Connect WhatsApp**, call the authenticated backend endpoint with the entered phone number.
   - Show **Pending Connection** status initially, and transition to **Connected** only after the volunteer completes the secure WhatsApp account-linking interaction (do **not** mark connected merely because the outbound WhatsApp message was accepted).

2. **Backend (`backend/integrations/meta_whatsapp.py`, `backend/integrations/handler.py`, & `backend/auth/` if status lookup needed):**
   - **Do not generate or send OTPs.**
   - Use the **Meta WhatsApp Cloud API** to send an **interactive WhatsApp message** (welcome + reply/list buttons) to the entered number with these interactive options:
     1. **View Assigned Tasks**
     2. **Check Delivery Details**
     3. **Call AI Assistant**
   - Process incoming **interactive button/list replies** (plus `statuses` callbacks and text fallback) through the existing Meta webhook (`GET`/`POST /integrations/meta/webhook`). Ensure `GET` returns raw `text/plain` `hub.challenge`.
   - Validate Meta **`X-Hub-Signature-256`** signatures against raw body and **deduplicate** incoming webhook events via `SystemControlTable`.
   - **Secure Account Linking (Zero Frontend Trust):** Do not trust the phone number entered in the frontend as proof of ownership. Include a signed/unpredictable pending link token/state (stored server-side on the pending link / user record) in the interactive flow, and **only** associate and mark the WhatsApp number as **connected** on the authenticated volunteer account after the matching incoming WhatsApp sender completes the secure account-linking reply/interaction in the webhook.
   - **Enforce volunteer authorization** when retrieving assigned tasks and delivery details (only the linked verified volunteer's own deliveries; reject unregistered numbers).
   - **Keep Vapi strictly read-only:** Selecting **Call AI Assistant** from WhatsApp initiates the existing authorized Vapi outbound call workflow (`initiate_vapi_call` with consent/linked verification) and **never** lets WhatsApp mutate delivery/inventory records.
   - **Handle Meta API failures accurately:** Return clear errors when Meta rejects/fails delivery and **never** mark connected solely because an outbound request was sent/accepted.

3. **Tests (`tests/unit/test_integrations_pipeline.py`):**
   - Preserve existing architecture and update/add comprehensive tests covering: initiating interactive WhatsApp connect (no OTP), pending vs connected state before and after webhook confirmation, interactive replies (`View Assigned Tasks`, `Check Delivery Details`, `Call AI Assistant`), `X-Hub-Signature-256` rejection, duplicate event dedupe, unregistered/unauthorized number rejection, and Meta API failure handling (while keeping `Vapi` read-only).

### Task D — Hand Off Ready-to-Deploy Code
After completing Tasks A–C:
1. **Do NOT deploy to AWS** from your machine.
2. Run `python -m pytest` (must pass 100%) and `cd frontend && npm run build`.
3. Push your commits to GitHub (`origin/main`) and let Laksh know — Laksh will run `sam deploy`, plug his Meta & Vapi secrets into AWS Secrets Manager (`winterconnect/integrations/dev`), and test live WhatsApp + outbound AI voice calls!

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
