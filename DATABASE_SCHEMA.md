# WinterConnect — DynamoDB Database Schema & Concurrency Design

> **Status:** Planning Phase (Pre-Implementation)
> **Last Updated:** 2026-12-17

## 1. Design Philosophy

WinterConnect uses **Amazon DynamoDB** (`PAY_PER_REQUEST` on-demand billing) with an **access-pattern-driven, logical domain-table architecture**.

### Why Logical Domain Tables (Instead of One Monolithic Table or SQL Mirroring)
1. **Parallel Two-Developer Ownership**: Developer 1 owns `Requests` + AI/Duplicate sub-items, while Developer 2 owns `Inventory`, `Allocations`, `Deliveries`, `InventoryMovements`, `DemandChanges`, and `WebhookEvents`. Clean table boundaries reduce merge conflicts and allow least-privilege Lambda IAM policies.
2. **Native ACID Cross-Table Transactions**: DynamoDB `TransactWriteItems` supports up to 100 operations across multiple tables in the same AWS account and region, enabling atomic stock reservation, allocation creation, movement ledger insertion, and idempotency locking in a single transaction.
3. **Zero Hot-Path Table Scans**: Every operational query uses a primary key or targeted Global Secondary Index (GSI).

---

## 2. Tables, Keys, and Global Secondary Indexes

### 2.1 `WinterConnect_Requests`
Stores requests, duplicate-candidate flags, and verification audit history in a single partition per Request ID.

- **Primary Key**:
  - `PK` (String): `REQ#<request_id>` (e.g., `REQ#WR-102`)
  - `SK` (String):
    - `META` — Core request record, AI analysis, approval decision, fulfilment totals
    - `DUP#<candidate_request_id>` — Potential duplicate linkage and coordinator review status
    - `HIST#<iso_timestamp>#<op_id>` — Request status/priority change log
- **Key Attributes on `META`**:
  - `request_id` (`WR-102`), `source` (`WEBSITE` | `NGO_ASSISTED` | `VOLUNTEER_ASSISTED`), `created_by_user_id` (nullable)
  - `requester_name` (nullable), `contact_number` (nullable), `tracking_code_hash` (SHA-256 of 6-char tracking token returned on creation)
  - `location_text`, `landmark`, `lat`, `lng`
  - `category` (`BLANKETS` | `WARM_CLOTHES` | `FOOD` | `TEMPORARY_SHELTER` | `OTHER`)
  - `required_qty` (Number), `people_affected` (Number), `allocated_qty` (Number), `delivered_qty` (Number), `remaining_qty` (Number)
  - `urgency_reported` (`LOW` | `MEDIUM` | `HIGH` | `CRITICAL`), `priority` (`LOW` | `MEDIUM` | `HIGH` | `CRITICAL`), `description`, `image_s3_keys` (List)
  - `status` (`RECEIVED` | `UNDER_REVIEW` | `INFO_REQUESTED` | `APPROVED` | `PARTIALLY_ALLOCATED` | `ALLOCATED` | `DELIVERY_IN_PROGRESS` | `DELIVERED` | `PARTIALLY_FULFILLED` | `REJECTED` | `CANCELLED`)
  - `ai_analysis` (Map: `status` [`PENDING`|`COMPLETED`|`FALLBACK`], `model_id`, `category`, `extracted_qty`, `suggested_urgency`, `summary`, `reason`, `analyzed_at`)
  - `duplicate_warning` (Boolean), `duplicate_count` (Number)
  - `assigned_ngo_id` (nullable until claimed/assigned), `reviewed_by`, `reviewed_at`, `decision_reason`
  - `entity_type` (`REQUEST_META`, sparse marker for GSIs)
- **GSIs**:
  - `GSI1_StatusPriority`: `PK = status`, `SK = <priority_rank>#<created_at>` (for coordinator triage queues)
  - `GSI2_CategoryCreated`: `PK = category`, `SK = created_at` (for duplicate detection window queries)
  - `GSI3_NgoStatus`: `PK = assigned_ngo_id`, `SK = <status>#<created_at>` (for NGO-scoped request views)

---

### 2.2 `WinterConnect_Inventory`
Maintains stock per NGO, warehouse, and assistance category using 6 mutually exclusive quantity buckets.

- **Primary Key**:
  - `PK` (String): `INV#<inventory_id>` (e.g., `INV#NGO01#WH01#BLANKETS`)
  - `SK` (String): `META`
- **Key Attributes**:
  - `inventory_id`, `ngo_id`, `warehouse_id`, `warehouse_name`, `lat`, `lng`, `category`, `unit`
  - **6 Mutually Exclusive Buckets** (all integers `>= 0`):
    1. `qty_available`
    2. `qty_allocated`
    3. `qty_picked_up`
    4. `qty_in_transit`
    5. `qty_delivered`
    6. `qty_return_pending`
  - `qty_total` — Invariant: `qty_total == qty_available + qty_allocated + qty_picked_up + qty_in_transit + qty_delivered + qty_return_pending`
  - `low_stock_threshold` (Number), `version` (Number, incremented on every mutation), `updated_at`
- **GSIs**:
  - `GSI1_CategoryAvailable`: `PK = category`, `SK = <zero_padded_qty_available>#<inventory_id>` (allocation engine candidate lookup)
  - `GSI2_NgoInventory`: `PK = ngo_id`, `SK = <warehouse_id>#<category>`

---

### 2.3 `WinterConnect_Allocations`
Represents coordinator-approved reservations against a Request and an Inventory item. One request can have multiple allocations (partial fulfilment or multi-warehouse fulfilment).

- **Primary Key**:
  - `PK` (String): `ALLOC#<allocation_id>` (e.g., `ALLOC#AL-20261217-001`)
  - `SK` (String): `META`
- **Key Attributes**:
  - `allocation_id`, `request_id`, `inventory_id`, `ngo_id`, `warehouse_id`, `category`
  - `allocated_qty`, `picked_up_qty`, `delivered_qty`, `returned_qty`, `cancelled_qty`
  - `status` (`RESERVED` | `PARTIALLY_PICKED_UP` | `IN_PROGRESS` | `FULFILLED` | `PARTIALLY_RETURNED` | `CANCELLED`)
  - `is_partial` (Boolean), `is_override` (Boolean), `override_reason` (nullable)
  - `recommendation_snapshot` (Map: `score`, `distance_km`, `explanation`, `recommended_volunteer_id`)
  - `approved_by`, `approved_at`, `idempotency_key`
- **GSIs**:
  - `GSI1_RequestAllocations`: `PK = request_id`, `SK = created_at`
  - `GSI2_NgoAllocations`: `PK = ngo_id`, `SK = <status>#<created_at>`

---

### 2.4 `WinterConnect_Deliveries`
Tracks individual volunteer delivery executions and independent recipient confirmation.

- **Primary Key**:
  - `PK` (String): `DELIV#<delivery_id>` (e.g., `DELIV#DL-501`)
  - `SK` (String): `META`
- **Key Attributes**:
  - `delivery_id`, `allocation_id`, `request_id`, `inventory_id`, `ngo_id`, `warehouse_id`, `volunteer_id`
  - `category`, `quantity`
  - `status`: `ASSIGNED` | `PICKED_UP` | `OUT_FOR_DELIVERY` | `DELIVERED` | `DELIVERY_FAILED` | `DELIVERY_CANCELLED` | `RETURN_PENDING` | `RETURNED` | `TRANSFER_PENDING`
  - `pickup_instructions`, `dropoff_location`, `dropoff_landmark`, `beneficiary_display_name` (minimal safe info only)
  - `proof_s3_keys` (List), `failure_reason`, `version` (Number)
  - **Recipient Confirmation (Separate from Volunteer `DELIVERED` status)**:
    - `recipient_confirmation_status`: `UNCONFIRMED` | `CONFIRMED` | `ALTERNATIVE_CONFIRMED`
    - `recipient_confirmation_method`: `VERIFICATION_LINK` | `CONFIRMATION_CODE` | `SHELTER_REP` | `AUTHORIZED_FALLBACK` | `null`
    - `recipient_confirmed_by`, `recipient_confirmed_at`, `confirmation_code_hash`
- **GSIs**:
  - `GSI1_VolunteerDeliveries`: `PK = volunteer_id`, `SK = <status>#<created_at>`
  - `GSI2_RequestDeliveries`: `PK = request_id`, `SK = created_at`
  - `GSI3_NgoDeliveries`: `PK = ngo_id`, `SK = <status>#<created_at>`

---

### 2.5 `WinterConnect_InventoryMovements` (Immutable Audit Ledger)
Append-only ledger recording every inventory bucket transition. Never updated or deleted.

- **Primary Key**:
  - `PK` (String): `INV#<inventory_id>`
  - `SK` (String): `<iso_timestamp>#<operation_id>`
- **Key Attributes**:
  - `operation_id`, `inventory_id`, `request_id`, `allocation_id`, `delivery_id`
  - `movement_type`: `STOCK_INTAKE` | `RESERVATION` | `PICKUP` | `TRANSIT` | `DELIVERY` | `RETURN_INITIATED` | `RETURN_CONFIRMED` | `TRANSFER_OUT` | `TRANSFER_IN` | `CANCELLATION` | `ADJUSTMENT`
  - `quantity` (Number > 0)
  - `previous_state` (Map of the 6 buckets before change)
  - `new_state` (Map of the 6 buckets after change)
  - `actor_id`, `actor_role`, `timestamp`, `reason`
- **GSIs**:
  - `GSI1_RequestMovements`: `PK = request_id`, `SK = timestamp`

---

### 2.6 `WinterConnect_DemandChanges`
Tracks dynamic shelter requirement updates reported after allocation/pickup/transit.

- **Primary Key**:
  - `PK` (String): `DC#<demand_change_id>`
  - `SK` (String): `META`
- **Key Attributes**:
  - `demand_change_id`, `request_id`, `delivery_id`, `allocation_id`, `ngo_id`
  - `reported_by`, `reported_role`, `previous_required_qty`, `new_required_qty`, `excess_qty`
  - `delivery_status_at_report`, `reason`
  - `status`: `PENDING_APPROVAL` | `APPROVED` | `REJECTED` | `COMPLETED`
  - `resolution_path`: `CANCEL_UNDELIVERED_ALLOCATION` | `RETURN_REQUIRED` | `TRANSFER_REQUIRED` | `NONE`
  - `reviewed_by`, `reviewed_at`, `physical_receipt_confirmed_at`, `physical_receipt_confirmed_by`
- **GSIs**:
  - `GSI1_NgoDemandChanges`: `PK = ngo_id`, `SK = <status>#<created_at>`
  - `GSI2_DeliveryDemandChanges`: `PK = delivery_id`, `SK = created_at`

---

### 2.7 `WinterConnect_Users`
Stores authenticated platform users (Coordinators, Volunteers, Admins) and verified WhatsApp bindings.

- **Primary Key**:
  - `PK` (String): `USER#<user_id>` (matches Cognito `sub`)
  - `SK` (String): `META`
- **Key Attributes**:
  - `user_id`, `email`, `name`, `role` (`ADMIN` | `COORDINATOR` | `VOLUNTEER`), `ngo_id`, `active` (Boolean)
  - `phone_number`, `whatsapp_number` (E.164), `whatsapp_verified` (Boolean), `whatsapp_otp_hash`, `whatsapp_otp_expires_at`
  - `availability` (`AVAILABLE` | `BUSY` | `OFFLINE`), `base_lat`, `base_lng`, `active_deliveries_count`, `max_active_deliveries`
- **GSIs**:
  - `GSI1_WhatsAppLookup`: `PK = whatsapp_number`, `SK = user_id` (only populated when `whatsapp_verified == true` or via explicit lookup check)
  - `GSI2_NgoUsers`: `PK = ngo_id`, `SK = <role>#<user_id>`

---

### 2.8 `WinterConnect_NGOs`
Stores NGO profiles and warehouse locations.

- **Primary Key**:
  - `PK` (String): `NGO#<ngo_id>`
  - `SK` (String): `META` or `WH#<warehouse_id>`
- **Key Attributes**:
  - `ngo_id`, `name`, `verified` (Boolean), `warehouse_id`, `warehouse_name`, `address`, `lat`, `lng`, `service_radius_km`

---

### 2.9 `WinterConnect_SystemControl` (Idempotency, Webhook Deduplication, Counters, Audit)
Handles cross-cutting atomicity and deduplication:
- **Counters**: `PK = COUNTER#REQUEST_SEQ`, `SK = META` → atomic `ADD seq :1` yields `WR-101`, `WR-102`, ...
- **Idempotency Locks**: `PK = IDEMP#<scope>#<operation_id>`, `SK = META` → written with `ConditionExpression: attribute_not_exists(PK)` inside `TransactWriteItems` (stores `response_snapshot`, `ttl`).
- **Webhook Deduplication**: `PK = WEBHOOK#<provider>#<event_id>`, `SK = META` → written with `ConditionExpression: attribute_not_exists(PK)` + `ttl` (7 days).
- **Platform Audit Logs**: `PK = AUDIT#<yyyy-mm-dd>`, `SK = <iso_timestamp>#<audit_id>` (for Admin audit review).

---

## 3. Access Patterns Matrix

| Access Pattern | Table / Index | Key Condition |
|---|---|---|
| Get request + duplicates | `Requests` | `PK = REQ#<id>` |
| List triage queue by status & priority | `Requests.GSI1_StatusPriority` | `PK = <status>` (ordered by priority+time) |
| Find duplicate candidates in last N hours | `Requests.GSI2_CategoryCreated` | `PK = <category>` & `SK >= <cutoff_iso>` |
| Get stock item | `Inventory` | `PK = INV#<id>, SK = META` |
| Find candidate warehouses with stock > 0 | `Inventory.GSI1_CategoryAvailable` | `PK = <category>` & `SK > "000000"` |
| List NGO inventory | `Inventory.GSI2_NgoInventory` | `PK = <ngo_id>` |
| Get allocations for a request | `Allocations.GSI1_RequestAllocations` | `PK = <request_id>` |
| Get volunteer's active deliveries | `Deliveries.GSI1_VolunteerDeliveries` | `PK = <volunteer_id>` & `begins_with(SK, <status>)` |
| Get inventory movement ledger | `InventoryMovements` | `PK = INV#<id>` (descending via `ScanIndexForward=False`) |
| Lookup verified volunteer from WhatsApp | `Users.GSI1_WhatsAppLookup` | `PK = <e164_phone>` |
| Deduplicate Meta webhook event | `SystemControl` | `PutItem` `PK = WEBHOOK#META#<msg_id>` with `attribute_not_exists(PK)` |

---

## 4. Transaction Boundaries & Concurrency Strategy

### 4.1 Atomic Inventory Reservation (`POST /allocations`)
Single `TransactWriteItems` call containing:
1. **`Put` on `SystemControl`**: `PK = IDEMP#ALLOC#<operation_id>` with `ConditionExpression: attribute_not_exists(PK)`. Prevents duplicate retry allocations.
2. **`Update` on `Inventory`**: `SET qty_available = qty_available - :q, qty_allocated = qty_allocated + :q, version = version + :one` with `ConditionExpression: qty_available >= :q AND version = :expected_version`. Prevents overselling under concurrent requests.
3. **`Put` on `Allocations`**: Create allocation record with `ConditionExpression: attribute_not_exists(PK)`.
4. **`Put` on `InventoryMovements`**: Append `RESERVATION` movement record (`previous_state` → `new_state`).
5. **`Update` on `Requests` (`META`)**: `SET allocated_qty = allocated_qty + :q, remaining_qty = remaining_qty - :q, #st = :new_status` with `ConditionExpression: #st IN (:approved, :partial) AND remaining_qty >= :q`.

If any condition fails (`TransactionCanceledException`), the entire reservation rolls back safely. The API returns `409 Conflict` with fresh inventory state so the coordinator can re-run the recommendation engine.

### 4.2 Atomic Delivery State Transitions & Stock Buckets (`PATCH /deliveries/{id}/status`)
Each valid transition runs in a `TransactWriteItems` block updating `Deliveries`, `Inventory` (moving quantities between mutually exclusive buckets), `InventoryMovements`, and `SystemControl` idempotency key:
- `ASSIGNED → PICKED_UP`: `qty_allocated -= q`, `qty_picked_up += q`
- `PICKED_UP → OUT_FOR_DELIVERY`: `qty_picked_up -= q`, `qty_in_transit += q`
- `OUT_FOR_DELIVERY → DELIVERED`: `qty_in_transit -= q`, `qty_delivered += q` (updates `Requests.delivered_qty`; **leaves `recipient_confirmation_status = UNCONFIRMED`**)
- `PICKED_UP / OUT_FOR_DELIVERY → RETURN_PENDING`: `qty_picked_up` or `qty_in_transit -= q`, `qty_return_pending += q`
- `RETURN_PENDING → RETURNED` (only via Coordinator physical receipt confirmation!): `qty_return_pending -= q`, `qty_available += q`

### 4.3 Transfer Without Double-Counting (`POST /deliveries/{id}/transfer`)
When excess picked-up/in-transit stock is transferred from Delivery A (Request 1) to Request 2:
- Delivery A transitions to `RETURNED` / `TRANSFERRED` (reducing Allocation 1).
- Inventory moves atomically from `qty_picked_up` / `qty_in_transit` (or `qty_return_pending`) directly to `qty_allocated` for Allocation 2 (or via a single warehouse physical handover), keeping `qty_total` strictly constant.
