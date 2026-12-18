# WinterConnect — Meta WhatsApp & Vapi Integration Setup Guide

This guide documents all endpoints, credentials, AWS Secrets Manager keys, template configuration, and assistant tool definitions required to activate **Meta WhatsApp Cloud API** and **Vapi AI Voice Assistant** on the deployed `winterconnect-dev` AWS stack.

---

## 1. Credentials Reference (`winterconnect/integrations/<env>`)

All external secrets and integration config keys live in AWS Secrets Manager (`IntegrationSecrets` in [`infrastructure/template.yaml`](../infrastructure/template.yaml)) and are loaded dynamically by [`backend/shared/config.py`](../backend/shared/config.py). Never commit real values to Git or place them in `frontend/`.

### Meta WhatsApp Cloud API Keys
| Secret / Config Key | Where to Obtain / Format | Where Used in Backend |
|---|---|---|
| `META_APP_SECRET` | Meta Developer App → **App Settings → Basic → App Secret** | Verifies `X-Hub-Signature-256` HMAC-SHA256 signature on incoming `POST /integrations/meta/webhook` payloads ([`verify_meta_signature`](../backend/integrations/meta_whatsapp.py)) |
| `META_VERIFY_TOKEN` | Custom random secret string you choose and enter in Meta Webhook setup | Validated during `GET /integrations/meta/webhook` subscription handshake ([`verify_meta_webhook_challenge`](../backend/integrations/meta_whatsapp.py)) |
| `META_ACCESS_TOKEN` | Meta Business Suite → **System Users → Permanent WhatsApp Token** (`whatsapp_business_messaging`) | `Authorization: Bearer ...` header for outbound Cloud API calls |
| `META_PHONE_NUMBER_ID` | Meta Developer App → **WhatsApp → API Setup → Phone Number ID** | Target sender in `https://graph.facebook.com/{META_GRAPH_API_VERSION}/{META_PHONE_NUMBER_ID}/messages` |
| `META_GRAPH_API_VERSION` | Supported Graph API version (default `v22.0`) | Configurable version segment used for all outbound Meta Cloud API calls |
| `META_LINK_TEMPLATE_NAME` | Meta WhatsApp Manager → **Approved Utility Template Name** (e.g., `winterconnect_account_link`) | Required for initial business-initiated outbound confirmation outside the 24-hour session window |
| `META_LINK_TEMPLATE_LANGUAGE` | Approved template language code (default `en`) | Language code passed in outbound template payloads |

### Vapi Voice AI Keys
| Secret Key | Where to Obtain | Where Used in Backend |
|---|---|---|
| `VAPI_API_KEY` | Vapi Dashboard → **API Keys (Private Key)** | `Authorization: Bearer ...` header on outbound `POST https://api.vapi.ai/call` requests ([`initiate_vapi_call`](../backend/integrations/vapi.py)) |
| `VAPI_ASSISTANT_ID` | Vapi Dashboard → **Assistants → Assistant ID** (imported from [`vapi_assistant_config.json`](../backend/integrations/vapi_assistant_config.json)) | Passed as `assistantId` when placing outbound calls |
| `VAPI_PHONE_NUMBER_ID` | Vapi Dashboard → **Phone Numbers → Phone Number ID** | Passed as `phoneNumberId` (caller ID) on outbound calls |
| `VAPI_SERVICE_SECRET` | Custom random secret string shared between Vapi and API Gateway | Validated via `X-Vapi-Secret` header on read-only `GET /assistant/*` tools and `POST /integrations/vapi/webhook` status callbacks |

---

## 2. Deployment & Secret Configuration Steps (AWS)

1. **Deploy updated SAM stack**:
   ```bash
   cd infrastructure
   sam build
   sam deploy
   ```
   Note the `ApiBaseUrl` output (e.g., `https://8q1cqh5wy5.execute-api.us-east-1.amazonaws.com/v1`).

2. **Create and approve Meta WhatsApp linking template**:
   - In **Meta WhatsApp Manager → Message Templates**, create a **Utility** template named e.g. `winterconnect_account_link` (`en`):
     - **Body:** `Hi {{1}}, tap Confirm & Link below to connect this WhatsApp number to your WinterConnect volunteer profile.`
     - **Quick Reply Button 0:** `Confirm & Link` (dynamic payload injected by backend: `LINK:<user_id>:<token>`)
     - **Quick Reply Button 1:** `Ignore` (payload: `LINK_CANCEL`)

3. **Populate AWS Secrets Manager (`winterconnect/integrations/dev`):**
   ```bash
   aws secretsmanager put-secret-value \
     --secret-id winterconnect/integrations/dev \
     --secret-string '{
       "META_APP_SECRET": "<your-meta-app-secret>",
       "META_VERIFY_TOKEN": "<your-meta-verify-token>",
       "META_ACCESS_TOKEN": "<your-meta-system-user-token>",
       "META_PHONE_NUMBER_ID": "<your-meta-phone-number-id>",
       "META_GRAPH_API_VERSION": "v22.0",
       "META_LINK_TEMPLATE_NAME": "winterconnect_account_link",
       "META_LINK_TEMPLATE_LANGUAGE": "en",
       "VAPI_API_KEY": "<your-vapi-private-key>",
       "VAPI_ASSISTANT_ID": "<your-vapi-assistant-id>",
       "VAPI_PHONE_NUMBER_ID": "<your-vapi-phone-number-id>",
       "VAPI_SERVICE_SECRET": "<your-vapi-service-secret>"
     }'
   ```

---

## 3. Meta WhatsApp Webhook, Linking & Interactive Menu

- **Callback URL:** `https://<API_GATEWAY_DOMAIN>/v1/integrations/meta/webhook`
- **Verify Token:** Same value as `META_VERIFY_TOKEN`
- **Subscribed Webhook Fields:** `messages` (incoming messages, template/interactive button replies, and `statuses` callbacks)

### How Zero-OTP Template + Interactive Linking Works
1. Authenticated volunteer enters their phone number in **Volunteer Field Workspace** and clicks **Connect WhatsApp** (`POST /integrations/meta/connect/start`).
2. Backend stores `whatsapp_link_status = PENDING`, `pending_whatsapp_number`, and a SHA-256 hashed 15-minute `link_token` in `UsersTable` (`whatsapp_verified` remains `false`).
3. When `META_LINK_TEMPLATE_NAME` is configured, backend sends the approved **Meta Template** (`type: "template"`) via Graph API `META_GRAPH_API_VERSION` (default `v22.0`) so business-initiated messages work reliably outside the 24-hour session window. (If Meta rejects a non-template outbound message with 24h-window error `131047`, pending state is rolled back cleanly.)
4. When the volunteer taps **Confirm & Link** in WhatsApp, the 24-hour customer service window opens and Meta sends `POST /integrations/meta/webhook`. Backend verifies `X-Hub-Signature-256`, confirms `sender == pending_whatsapp_number` and matching `token`, sets `whatsapp_verified = true` / `whatsapp_link_status = CONNECTED`, and replies immediately with the **3-option interactive menu**:
   - `View Assigned Tasks` (`MENU_TASKS`)
   - `Delivery Details` (`MENU_DETAILS`)
   - `Call AI Assistant` (`MENU_CALL_AI` → prompts explicit `Confirm AI Call` consent button before dialing)

> **Strictly Read-Only Menu:** WhatsApp supports only those three menu options; delivery status mutations must be done through the authenticated web dashboard or coordinator workflow.

### Retry-Safe Webhook Deduplication
- Webhook events (`WEBHOOK#META#<message_id>` in `SystemControlTable`) are claimed in `PROCESSING` state with a lease, transitioned to `PROCESSED` after success, or marked `FAILED` if processing or reply delivery fails.
- Replays of `PROCESSED` events return `DUPLICATE_IGNORED`; failed events can be retried safely by Meta.

---

## 4. Vapi Assistant Configuration & Trusted Call Context Authorization

1. Import or mirror [`backend/integrations/vapi_assistant_config.json`](../backend/integrations/vapi_assistant_config.json) in your Vapi Dashboard.
2. Replace `<API_GATEWAY_DOMAIN>` and `<VAPI_SERVICE_SECRET>`.
3. **Verified Phone & Explicit Consent Requirements (`POST /integrations/vapi/call` -> `POST https://api.vapi.ai/call`):**
   - Outbound calls require a **verified** phone number (`whatsapp_verified = true` or `phone_verified = true`) and **explicit consent** (`consent: true` from the dashboard consent checkbox or the WhatsApp `Confirm AI Call` confirmation button).
4. **Trusted Call Context Authorization (No Query-Parameter Identity):**
   - Configured tools send server-resolved Vapi Liquid headers `X-Call-Id: {{call.id}}` and `X-Customer-Phone: {{customer.number}}` alongside `X-Vapi-Secret`.
   - Backend **rejects** untrusted `volunteer_id`, `user_id`, or `ngo_id` query parameters (`403`) and derives caller + NGO identity strictly from `VAPI_CALL#<call_id>` in `SystemControlTable` + verified active user records in `UsersTable` (or verified `X-Customer-Phone`).
5. **Strictly Read-Only `GET` Tools:**
   - `GET /v1/assistant/deliveries` — Assigned deliveries scoped to caller volunteer.
   - `GET /v1/assistant/deliveries/{id}` — Delivery details scoped to caller volunteer.
   - `GET /v1/assistant/requests/{id}` — Sanitized request status scoped to caller's NGO.
   - `GET /v1/assistant/inventory?category=...` — Strictly NGO-scoped inventory availability (`GSI2_NgoInventory`).
   - `GET /v1/assistant/summary` — High-level operational counts for authenticated active calls.
   - Any non-`GET` request to `/assistant/*` returns `405 READ_ONLY_ASSISTANT`.
6. **Call Status & Webhooks:**
   - Vapi status events (`status-update`, `end-of-call-report`, `hang`) hit `POST /integrations/vapi/webhook` (`X-Vapi-Secret` verified).
   - Authenticated users inspect call state via `GET /integrations/vapi/calls/{id}`.
