import type {
  AllocationRecommendation,
  AllocationRecord,
  AuditLogRecord,
  CreateRequestPayload,
  CreateRequestResponse,
  DeliveryRecord,
  DemandChangeRecord,
  DuplicateCandidate,
  InventoryItem,
  InventoryMovement,
  NgoRecord,
  PlatformAnalytics,
  PlatformUser,
  PublicTrackingResponse,
  ReliefRequest,
  RequestDetailResponse,
  VolunteerSummary,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

function makeOpId(): string {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

async function requestJson<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    token?: string;
    idempotent?: boolean;
  } = {}
): Promise<T> {
  if (!API_BASE) {
    throw new ApiError(0, "API_NOT_CONFIGURED", "VITE_API_BASE_URL is not configured.");
  }
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (options.token) {
    headers["Authorization"] = `Bearer ${options.token}`;
  }
  if (options.idempotent) {
    headers["Idempotency-Key"] = makeOpId();
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: options.method || "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = data?.error;
    throw new ApiError(res.status, err?.code || "HTTP_ERROR", err?.message || `Request failed (${res.status})`);
  }
  return data as T;
}

export const api = {
  // Public & Assisted Requests
  getUploadUrl(contentType: string) {
    return requestJson<{ upload_url: string; s3_key: string }>("/requests/upload-url", {
      method: "POST",
      body: { content_type: contentType },
    });
  },
  async uploadFileToS3(uploadUrl: string, file: File): Promise<void> {
    const res = await fetch(uploadUrl, {
      method: "PUT",
      headers: { "Content-Type": file.type },
      body: file,
    });
    if (!res.ok) {
      throw new ApiError(res.status, "UPLOAD_FAILED", "Failed to upload image to S3.");
    }
  },
  createPublicRequest(payload: CreateRequestPayload) {
    return requestJson<CreateRequestResponse>("/requests", { method: "POST", body: payload });
  },
  createAssistedRequest(payload: CreateRequestPayload, token: string) {
    return requestJson<CreateRequestResponse>("/requests/assisted", {
      method: "POST",
      body: payload,
      token,
    });
  },
  trackRequest(requestId: string, code: string) {
    return requestJson<PublicTrackingResponse>(
      `/requests/${encodeURIComponent(requestId.trim().toUpperCase())}/tracking?code=${encodeURIComponent(code.trim().toUpperCase())}`
    );
  },
  confirmReceiptByCode(
    deliveryId: string,
    confirmationCode: string,
    confirmedByName?: string,
    method: "CONFIRMATION_CODE" | "VERIFICATION_LINK" = "CONFIRMATION_CODE"
  ) {
    return requestJson<{ recipient_confirmation_status: string }>(
      `/deliveries/${encodeURIComponent(deliveryId)}/confirm-receipt`,
      {
        method: "POST",
        idempotent: true,
        body: {
          method,
          confirmation_code: confirmationCode,
          confirmed_by_name: confirmedByName || undefined,
        },
      }
    );
  },

  // Coordinator: Requests & Duplicates
  listRequests(token: string, status?: string) {
    const q = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson<{ items: ReliefRequest[]; count: number }>(`/requests${q}`, { token });
  },
  getRequestDetail(token: string, requestId: string) {
    return requestJson<RequestDetailResponse>(`/requests/${encodeURIComponent(requestId)}`, { token });
  },
  reanalyseRequest(token: string, requestId: string) {
    return requestJson<{ request_id: string; status: string; ai_analysis: ReliefRequest["ai_analysis"] }>(
      `/requests/${encodeURIComponent(requestId)}/analyse`,
      { method: "POST", token }
    );
  },
  reviewRequest(token: string, requestId: string, body: Record<string, unknown>) {
    return requestJson<{ request: ReliefRequest }>(`/requests/${encodeURIComponent(requestId)}/status`, {
      method: "PATCH",
      token,
      body,
    });
  },
  getDuplicateCandidates(token: string, requestId: string) {
    return requestJson<{ candidates: DuplicateCandidate[] }>(
      `/requests/${encodeURIComponent(requestId)}/duplicate-candidates`,
      { token }
    );
  },
  reviewDuplicateCandidate(token: string, requestId: string, candidateId: string, outcome: string, note?: string) {
    return requestJson<DuplicateCandidate>(
      `/requests/${encodeURIComponent(requestId)}/duplicate-candidates/${encodeURIComponent(candidateId)}`,
      { method: "PATCH", token, body: { outcome, note } }
    );
  },

  // Coordinator: Inventory & Allocations
  listInventory(token: string) {
    return requestJson<{ items: InventoryItem[]; count: number }>("/inventory", { token });
  },
  createInventory(token: string, body: Record<string, unknown>) {
    return requestJson<InventoryItem>("/inventory", { method: "POST", token, body });
  },
  adjustInventory(token: string, inventoryId: string, deltaAvailable: number, reason: string) {
    return requestJson<{ inventory: InventoryItem }>(`/inventory/${encodeURIComponent(inventoryId)}`, {
      method: "PATCH",
      token,
      idempotent: true,
      body: { delta_available: deltaAvailable, reason },
    });
  },
  listMovements(token: string, inventoryId: string) {
    return requestJson<{ items: InventoryMovement[]; count: number }>(
      `/inventory/${encodeURIComponent(inventoryId)}/movements`,
      { token }
    );
  },
  recommendAllocations(token: string, requestId: string) {
    return requestJson<{ recommendations: AllocationRecommendation[] }>("/allocations/recommend", {
      method: "POST",
      token,
      body: { request_id: requestId },
    });
  },
  createAllocation(token: string, body: Record<string, unknown>) {
    return requestJson<{ allocation: AllocationRecord; request_status: string }>("/allocations", {
      method: "POST",
      token,
      idempotent: true,
      body,
    });
  },
  listAllocations(token: string, status?: string) {
    const q = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson<{ items: AllocationRecord[]; count: number }>(`/allocations${q}`, { token });
  },
  listNgoVolunteers(token: string) {
    return requestJson<{ items: VolunteerSummary[]; count: number }>("/volunteers", { token });
  },
  assignVolunteer(token: string, allocationId: string, volunteerId: string, quantity?: number) {
    return requestJson<{ delivery: DeliveryRecord; confirmation_code: string }>("/volunteers/assign", {
      method: "POST",
      token,
      idempotent: true,
      body: { allocation_id: allocationId, volunteer_id: volunteerId, ...(quantity ? { quantity } : {}) },
    });
  },

  // Deliveries, Demand Changes, Returns & Transfers
  listNgoDeliveries(token: string) {
    return requestJson<{ items: DeliveryRecord[]; count: number }>("/deliveries", { token });
  },
  listMyDeliveries(token: string) {
    return requestJson<{ items: DeliveryRecord[]; count: number }>("/volunteers/me/deliveries", { token });
  },
  getDeliveryProofUrl(token: string, deliveryId: string, contentType: string) {
    return requestJson<{ upload_url: string; s3_key: string }>(
      `/deliveries/${encodeURIComponent(deliveryId)}/proof-url`,
      { method: "POST", token, body: { content_type: contentType } }
    );
  },
  transitionDelivery(token: string, deliveryId: string, status: string, extra?: Record<string, unknown>) {
    return requestJson<{ delivery: DeliveryRecord }>(`/deliveries/${encodeURIComponent(deliveryId)}/status`, {
      method: "PATCH",
      token,
      idempotent: true,
      body: { status, ...(extra || {}) },
    });
  },
  staffConfirmReceipt(token: string, deliveryId: string, method: "SHELTER_REP" | "AUTHORIZED_FALLBACK", confirmedByName: string, note?: string) {
    return requestJson<{ recipient_confirmation_status: string }>(
      `/deliveries/${encodeURIComponent(deliveryId)}/confirm-receipt/staff`,
      {
        method: "POST",
        token,
        idempotent: true,
        body: { method, confirmed_by_name: confirmedByName, note },
      }
    );
  },
  reportDemandChange(token: string, deliveryId: string, newRequiredQty: number, reason: string) {
    return requestJson<DemandChangeRecord>(`/deliveries/${encodeURIComponent(deliveryId)}/demand-change`, {
      method: "POST",
      token,
      body: { new_required_qty: newRequiredQty, reason },
    });
  },
  listDemandChanges(token: string) {
    return requestJson<{ items: DemandChangeRecord[]; count: number }>("/demand-changes", { token });
  },
  approveDemandChange(token: string, dcId: string, decision: "APPROVE" | "REJECT", resolutionPath?: string) {
    return requestJson<{ status: string; resolution_path?: string }>(`/demand-changes/${encodeURIComponent(dcId)}/approve`, {
      method: "POST",
      token,
      idempotent: true,
      body: { decision, ...(resolutionPath ? { resolution_path: resolutionPath } : {}) },
    });
  },
  returnDelivery(token: string, deliveryId: string, action: "INITIATE" | "CONFIRM_RECEIPT", reason?: string) {
    return requestJson<{ delivery: DeliveryRecord }>(`/deliveries/${encodeURIComponent(deliveryId)}/return`, {
      method: "POST",
      token,
      idempotent: true,
      body: { action, reason },
    });
  },
  transferDelivery(token: string, deliveryId: string, targetRequestId: string, reason?: string) {
    return requestJson<{ target_request_id: string }>(`/deliveries/${encodeURIComponent(deliveryId)}/transfer`, {
      method: "POST",
      token,
      idempotent: true,
      body: { target_request_id: targetRequestId, reason },
    });
  },

  // Integrations (WhatsApp & Vapi)
  startWhatsappConnect(token: string, phoneNumber: string) {
    return requestJson<{
      status: "MESSAGE_SENT" | "MOCKED_NO_CREDENTIALS" | "PENDING_CONNECTION";
      message_sent?: boolean;
      link_message_type?: string;
      phone_number: string;
      whatsapp_verified: boolean;
      whatsapp_link_status: "PENDING" | "CONNECTED" | "NOT_LINKED";
      expires_at?: string;
      delivery_mode: string;
      message: string;
    }>("/integrations/meta/connect/start", {
      method: "POST",
      token,
      body: { phone_number: phoneNumber },
    });
  },
  triggerVapiCall(
    token: string,
    phoneNumber: string,
    consent: boolean = false,
    language: "auto" | "en" | "hi" | "hinglish" = "auto"
  ) {
    return requestJson<{
      status: string;
      called: boolean;
      mode: string;
      call_id?: string;
      call_status?: string;
      recipient_phone?: string;
      language?: string;
      message?: string;
    }>("/integrations/vapi/call", {
      method: "POST",
      token,
      idempotent: true,
      body: { phone_number: phoneNumber, consent, consent_channel: "web_dashboard", language },
    });
  },

  // Auth Self-Registration Profile Sync & Session Verification
  completeSelfRegistrationProfile(
    token: string,
    body: { role: "volunteer" | "coordinator"; ngo_id: string; name?: string; phone_number?: string }
  ) {
    return requestJson<PlatformUser & { message?: string }>("/auth/complete-profile", {
      method: "POST",
      token,
      body,
    });
  },
  getMyAuthProfile(token: string) {
    return requestJson<PlatformUser>("/auth/me", { token });
  },

  // Admin
  approveCoordinator(
    token: string,
    userId: string,
    decision: "APPROVE" | "REJECT",
    reason?: string
  ) {
    return requestJson<PlatformUser & { already_approved?: boolean }>(
      `/admin/users/${encodeURIComponent(userId)}/approve`,
      { method: "POST", token, body: { decision, ...(reason ? { reason } : {}) } }
    );
  },
  getAdminAnalytics(token: string) {
    return requestJson<PlatformAnalytics>("/admin/analytics", { token });
  },
  listUsers(token: string) {
    return requestJson<{ items: PlatformUser[]; count: number }>("/admin/users", { token });
  },
  provisionUser(token: string, body: Record<string, unknown>) {
    return requestJson<PlatformUser>("/admin/users", { method: "POST", token, body });
  },
  updateUser(token: string, userId: string, body: Record<string, unknown>) {
    return requestJson<PlatformUser>(`/admin/users/${encodeURIComponent(userId)}`, { method: "PATCH", token, body });
  },
  listNgos(token: string) {
    return requestJson<{ items: NgoRecord[]; count: number }>("/admin/ngos", { token });
  },
  registerNgo(token: string, body: Record<string, unknown>) {
    return requestJson<NgoRecord>("/admin/ngos", { method: "POST", token, body });
  },
  listAuditLogs(token: string, date?: string) {
    const q = date ? `?date=${encodeURIComponent(date)}` : "";
    return requestJson<{ date: string; items: AuditLogRecord[]; count: number }>(`/admin/audit-logs${q}`, { token });
  },
};
