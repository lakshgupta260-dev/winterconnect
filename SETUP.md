# WinterConnect — Environment Setup & Deployment Guide

> **Status:** Planning Phase (Pre-Implementation)
> **Last Updated:** 2026-12-17

## 1. Verified Local Prerequisites

| Tool | Expected | Notes |
|---|---|---|
| Git | `>= 2.40` | Verified (`2.53.0.windows.1`) |
| Node.js & npm | Node `>= 20`, npm `>= 10` | Verified (`v24.3.0`, `11.4.2`) |
| Python | `3.11.x` | Verified (`3.11.9` — matches AWS Lambda `python3.11` runtime) |
| Docker Desktop | Running daemon | Required for `sam build --use-container` / `sam local start-api` (currently installed `29.4.3`, daemon stopped) |
| AWS CLI v2 | Installed + configured | **Action required** before AWS deployment |
| AWS SAM CLI | Installed | **Action required** before AWS deployment |

---

## 2. Installing Missing Tools (Windows)

```powershell
# 1. Install AWS CLI v2 and AWS SAM CLI (via winget)
winget install Amazon.AWSCLI
winget install Amazon.SAM-CLI

# 2. Configure AWS credentials and target region (e.g., us-east-1 or ap-south-1)
aws configure
aws sts get-caller-identity
```

> **Region Note for Amazon Bedrock:** Confirm that your chosen region (e.g., `us-east-1`, `us-west-2`, or `ap-south-1`) supports the Bedrock foundation model you plan to use (e.g., Amazon Nova Micro/Lite or Anthropic Claude 3.5 Haiku/Sonnet) and that model access is enabled in the AWS Bedrock Console.

---

## 3. Environment Variables & Secrets Management

**Never commit `.env` files, AWS keys, Meta tokens, or Vapi keys to GitHub or include them in `frontend/`.**

### 3.1 Backend Environment Variables (Lambda / Local Test)
| Variable | Source | Purpose |
|---|---|---|
| `AWS_REGION` | AWS Config / SAM | Target AWS region |
| `BEDROCK_MODEL_ID` | SAM Parameter | Bedrock model ID (e.g., `amazon.nova-lite-v1:0` or `anthropic.claude-3-haiku-20240307-v1:0`) |
| `REQUESTS_TABLE` | SAM Output / Env | DynamoDB Requests table name |
| `INVENTORY_TABLE` | SAM Output / Env | DynamoDB Inventory table name |
| `ALLOCATIONS_TABLE` | SAM Output / Env | DynamoDB Allocations table name |
| `DELIVERIES_TABLE` | SAM Output / Env | DynamoDB Deliveries table name |
| `MOVEMENTS_TABLE` | SAM Output / Env | DynamoDB InventoryMovements table name |
| `DEMAND_CHANGES_TABLE` | SAM Output / Env | DynamoDB DemandChanges table name |
| `USERS_TABLE` | SAM Output / Env | DynamoDB Users table name |
| `NGOS_TABLE` | SAM Output / Env | DynamoDB NGOs table name |
| `SYSTEM_CONTROL_TABLE` | SAM Output / Env | DynamoDB Idempotency, Webhook Dedupe, Counters & Audit table |
| `UPLOADS_BUCKET` | SAM Output / Env | Private S3 bucket for request images and delivery proofs |
| `COGNITO_USER_POOL_ID` | SAM Output / Env | Cognito User Pool ID |
| `INTEGRATION_SECRET_ARN` | AWS Secrets Manager | JSON secret holding `META_APP_SECRET`, `META_VERIFY_TOKEN`, `META_ACCESS_TOKEN`, `META_PHONE_NUMBER_ID`, `VAPI_API_KEY`, `VAPI_ASSISTANT_ID`, `VAPI_PHONE_NUMBER_ID`, `VAPI_SERVICE_SECRET` |

### 3.2 Frontend Environment Variables (`frontend/.env.local` — non-secret public identifiers only)
| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Deployed API Gateway invoke URL (e.g., `https://xxx.execute-api.region.amazonaws.com/v1`) |
| `VITE_COGNITO_REGION` | AWS Region for Cognito |
| `VITE_COGNITO_USER_POOL_ID` | Cognito User Pool ID |
| `VITE_COGNITO_CLIENT_ID` | Cognito App Client ID (public SPA client without client secret) |

---

## 4. Meta WhatsApp & Vapi Configuration Requirements

### Meta WhatsApp Cloud API
1. Meta Developer App with **WhatsApp** product enabled.
2. **Phone Number ID** and permanent/system-user **Access Token**.
3. **App Secret** (used to verify `X-Hub-Signature-256` on incoming `POST` webhooks).
4. **Webhook Verify Token** (used for `GET /integrations/meta/webhook` handshake).
5. Callback URL pointed to `https://<api-gateway-domain>/v1/integrations/meta/webhook` subscribed to `messages`.

### Vapi Outbound AI Phone Assistant
1. Vapi account with **API Key**, provisioned **Phone Number ID**, and **Assistant ID**.
2. Assistant configured with multilingual support (English, Hindi, Hinglish) and **read-only** server/HTTP tools pointing to:
   - `GET /v1/assistant/summary`
   - `GET /v1/assistant/requests/{id}`
   - `GET /v1/assistant/inventory`
   - `GET /v1/assistant/deliveries`
3. Shared `X-Vapi-Secret` header configured on Vapi tool calls and stored in AWS Secrets Manager.

---

## 5. Planned Repository Layout & Run Commands

*(To be created starting in Phase 1 after planning approval)*

```text
winterconnect/
├── frontend/                 # React + TypeScript + Vite + Tailwind
├── backend/                  # Python 3.11 Lambda handlers & domain services
│   ├── shared/
│   ├── relief_requests/
│   ├── ai/
│   ├── inventory/
│   ├── allocation/
│   ├── deliveries/
│   ├── integrations/
│   └── admin/
├── local_dev/                # Local-only API Gateway + moto AWS runner & seed data
├── infrastructure/           # AWS SAM template.yaml
├── tests/                    # pytest unit, concurrency, reconciliation & E2E tests
├── ARCHITECTURE.md
├── DATABASE_SCHEMA.md
├── API_SPECIFICATION.md
├── IMPLEMENTATION_PLAN.md
├── PROJECT_STATUS.md
└── SETUP.md
```

### Running Locally Without AWS Deployment (Hackathon Demo Mode)
Open two terminals in `winterconnect/`:

```powershell
# Terminal 1 — Start local Python API Gateway + Lambda + moto DynamoDB/S3 server
python local_dev/server.py
```

```powershell
# Terminal 2 — Start React + Vite frontend (uses frontend/.env.local)
cd frontend
npm install
npm run dev
```

Open the URL printed by Vite (typically `http://localhost:5173`). Sign in via the **Local Demo Mode** buttons on **Staff / Volunteer Sign In** (`coord@winteraid.org`, `aman@winteraid.org`, `admin@winterconnect.local`).

### Running the Automated Test Suite
```powershell
python -m pytest
```
