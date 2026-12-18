# WinterConnect

AI-powered winter-relief and volunteer coordination platform connecting people needing urgent winter assistance with NGOs, warehouses, and volunteers.

## Key Capabilities
- **Accessible Request Intake:** Public (no login required, contact info optional), NGO-assisted, and Volunteer-assisted registration (`WR-XXX`).
- **AI Decision Support:** Amazon Bedrock request analysis with deterministic fallback (never auto-approves or auto-rejects).
- **Duplicate Detection:** Geo, time-window, category, quantity, and text similarity warnings for human review.
- **Explainable Allocation Engine:** Deterministic Python scoring recommending warehouses, partial/full fulfilment, and volunteers with plain-English explanations.
- **Transaction-Safe Inventory & Ledger:** 6 mutually exclusive stock buckets (`Available`, `Allocated`, `Picked Up`, `In Transit`, `Delivered`, `Return Pending`) updated atomically via DynamoDB `TransactWriteItems` with an immutable movement ledger.
- **Verified Delivery & Dynamic Demand Changes:** Guarded volunteer delivery lifecycle, S3 proof uploads, independent recipient confirmation, and physical-receipt-gated returns/transfers.
- **Integrations:** Meta WhatsApp Cloud API (verified volunteers) and Vapi (read-only outbound AI phone assistant).

## Project Documentation
- [ARCHITECTURE.md](./ARCHITECTURE.md)
- [DATABASE_SCHEMA.md](./DATABASE_SCHEMA.md)
- [API_SPECIFICATION.md](./API_SPECIFICATION.md)
- [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)
- [PROJECT_STATUS.md](./PROJECT_STATUS.md)
- [SETUP.md](./SETUP.md)
- [docs/INTEGRATIONS_SETUP.md](./docs/INTEGRATIONS_SETUP.md) (Meta WhatsApp & Vapi setup + credentials reference)

## Running Tests Locally
```powershell
python -m pytest
```
