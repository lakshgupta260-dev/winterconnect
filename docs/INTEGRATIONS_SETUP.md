# WinterConnect — Meta WhatsApp & Vapi Integration Setup Guide

This guide documents all endpoints, credentials, AWS Secrets Manager keys, and assistant tool definitions required to activate **Meta WhatsApp Cloud API** and **Vapi AI Voice Assistant** on the deployed `winterconnect-dev` AWS stack.

---

## 1. Credentials Reference (`winterconnect/integrations/<env>`)

All external secrets live in AWS Secrets Manager (`IntegrationSecrets` in [`infrastructure/template.yaml`](../infrastructure/template.yaml)) and are loaded dynamically by [`backend/shared/config.py`](../backend/shared/config.py). Never commit real values to Git or place them in `frontend/`.

### Meta WhatsApp Cloud API Keys
| Secret Key | Where to Obtain | Where Used in Backend |
|---|---|---|
| `META_APP_SECRET` | Meta Developer App → **App Settings → Basic → App Secret** | Verifies `X-Hub-Signature-256` HMAC-SHA256 signature on incoming `POST /integrations/meta/webhook` payloads ([`verify_meta_signature`](../backend/integrations/meta_whatsapp.py)) |
| `META_VERIFY_TOKEN` | Custom random secret string you choose and enter in Meta Webhook setup | Validated during `GET /integrations/meta/webhook` subscription handshake ([`verify_meta_webhook_challenge`](../backend/integrations/meta_whatsapp.py)) |
| `META_ACCESS_TOKEN` | Meta Business Suite → **System Users → Permanent WhatsApp Token** (`whatsapp_business_messaging`) | `Authorization: Bearer ...` header for outbound Cloud API calls (`Confirm & Link`, interactive menu, task replies) |
| `META_PHONE_NUMBER_ID` | Meta Developer App → **WhatsApp → API Setup → Phone Number ID** | Target sender in `https://graph.facebook.com/v20.0/{META_PHONE_NUMBER_ID}/messages` |

### Vapi Voice AI Keys
| Secret Key | Where to Obtain | Where Used in Backend |
|---|---|---|
| `VAPI_API_KEY` | Vapi Dashboard → **API Keys (Private Key)** | `Authorization: Bearer ...` header on outbound `POST https://api.vapi.ai/call/phone` calls ([`initiate_vapi_call`](../backend/integrations/vapi.py)) |
| `VAPI_ASSISTANT_ID` | Vapi Dashboard → **Assistants → Assistant ID** (imported from [`vapi_assistant_config.json`](../backend/integrations/vapi_assistant_config.json)) | Passed as `assistantId` when placing outbound calls |
| `VAPI_PHONE_NUMBER_ID` | Vapi Dashboard → **Phone Numbers → Phone Number ID** | Passed as `phoneNumberId` (caller ID) on outbound calls |
| `VAPI_SERVICE_SECRET` | Custom random secret string shared between Vapi and API Gateway | Validated via `X-Vapi-Secret` header on read-only `GET /assistant/*` tools and `POST /integrations/vapi/webhook` status callbacks |

---

## 2. Deployment & Secret Configuration Steps (AWS)

1. **Deploy updated SAM stack** (adds `VapiWebhookFunction`, `VapiCallStatusFunction`, and `GET /assistant/deliveries/{id}`):
   ```bash
   cd infrastructure
   sam build
   sam deploy
   ```
   Note the `ApiBaseUrl` output (e.g., `https://8q1cqh5wy5.execute-api.us-east-1.amazonaws.com/v1`).

2. **Populate AWS Secrets Manager (`winterconnect/integrations/dev`):**
   ```bash
   aws secretsmanager put-secret-value \
     --secret-id winterconnect/integrations/dev \
     --secret-string '{
       "META_APP_SECRET": "<your-meta-app-secret>",
       "META_VERIFY_TOKEN": "<your-meta-verify-token>",
       "META_ACCESS_TOKEN": "<your-meta-system-user-token>",
       "META_PHONE_NUMBER_ID": "<your-meta-phone-number-id>",
       "VAPI_API_KEY": "<your-vapi-private-key>",
       "VAPI_ASSISTANT_ID": "<your-vapi-assistant-id>",
       "VAPI_PHONE_NUMBER_ID": "<your-vapi-phone-number-id>",
       "VAPI_SERVICE_SECRET": "<your-vapi-service-secret>"
     }'
   ```

---

## 3. Meta WhatsApp Webhook & Interactive Flow

- **Callback URL:** `https://<API_GATEWAY_DOMAIN>/v1/integrations/meta/webhook`
- **Verify Token:** Same value as `META_VERIFY_TOKEN`
- **Subscribed Webhook Fields:** `messages` (covers incoming messages, interactive button replies, and `statuses` callbacks)

### How Zero-OTP Account Linking Works
1. Authenticated volunteer enters their phone number in **Volunteer Field Workspace** and clicks **Connect WhatsApp** (`POST /integrations/meta/connect/start`).
2. Backend stores `whatsapp_link_status = PENDING`, `pending_whatsapp_number`, and a SHA-256 hashed 15-minute `link_token` in `UsersTable` (`whatsapp_verified` remains `false`).
3. Backend sends a Meta interactive button message (**Confirm & Link** / **Ignore**) with payload `LINK:<user_id>:<link_token>`. If Meta rejects the message, pending state is rolled back cleanly.
4. When the volunteer taps **Confirm & Link** in WhatsApp, Meta sends a signed `POST /integrations/meta/webhook`. The backend verifies `X-Hub-Signature-256`, deduplicates `message.id` in `SystemControlTable`, confirms `sender == pending_whatsapp_number` and `token` matches, flips `whatsapp_verified = true` / `whatsapp_link_status = CONNECTED`, and replies with the 3-button menu:
   - `View Assigned Tasks`
   - `Delivery Details`
   - `Call AI Assistant` (triggers read-only `initiate_vapi_call` with `language="auto"`)

---

## 4. Vapi Assistant Configuration & Read-Only Tools

1. Import or mirror [`backend/integrations/vapi_assistant_config.json`](../backend/integrations/vapi_assistant_config.json) in your Vapi Dashboard.
2. Replace `<API_GATEWAY_DOMAIN>` with your deployed API Gateway host and `<VAPI_SERVICE_SECRET>` with your `VAPI_SERVICE_SECRET`.
3. Configured tools (strictly **HTTP `GET` only**; any `POST`/`PATCH`/`PUT`/`DELETE` to `/assistant/*` returns `405 READ_ONLY_ASSISTANT`):
   - `GET /v1/assistant/deliveries?volunteer_id={{user_id}}` — Lists volunteer's assigned deliveries (requires active volunteer in `UsersTable`).
   - `GET /v1/assistant/deliveries/{id}?volunteer_id={{user_id}}` — Safe pickup/drop-off details (rejects `403` if delivery belongs to another volunteer).
   - `GET /v1/assistant/requests/{id}?volunteer_id={{user_id}}` — Sanitized request status & progress (blocks cross-NGO requests).
   - `GET /v1/assistant/inventory?volunteer_id={{user_id}}&category=...` — NGO-scoped permitted inventory availability.
   - `GET /v1/assistant/summary` — High-level pending/approved request counts.
4. **Call Status & Error Handling:**
   - Outbound calls (`POST /integrations/vapi/call`) retry transient `429`/`5xx`/network errors with exponential backoff and persist `VAPI_CALL#<call_id>` records in `SystemControlTable`.
   - Vapi status callbacks (`status-update`, `end-of-call-report`, `hang`) hit `POST /integrations/vapi/webhook` (`X-Vapi-Secret` verified) and update call status/duration/end reason.
   - Authenticated staff can inspect call state via `GET /integrations/vapi/calls/{id}`.
