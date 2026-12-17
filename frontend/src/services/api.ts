import type {
  AllocationRecommendation,
  CreateRequestPayload,
  CreateRequestResponse,
  DeliveryRecord,
  InventoryItem,
  PlatformAnalytics,
  PublicTrackingResponse,
  ReliefRequest,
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
  confirmReceiptByCode(deliveryId: string, confirmationCode: string, confirmedByName?: string) {
    return requestJson<{ recipient_confirmation_status: string }>(
      `/deliveries/${encodeURIComponent(deliveryId)}/confirm-receipt`,
      {
        method: "POST",
        idempotent: true,
        body: {
          method: "CONFIRMATION_CODE",
          confirmation_code: confirmationCode,
          confirmed_by_name: confirmedByName || undefined,
        },
      }
    );
  },

  // Staff Endpoints (used in Step 7 dashboards)
  listRequests(token: string, status?: string) {
    const q = status ? `?status=${encodeURIComponent(status)}` : "";
    return requestJson<{ items: ReliefRequest[]; count: number }>(`/requests${q}`, { token });
  },
  reviewRequest(token: string, requestId: string, body: Record<string, unknown>) {
    return requestJson<{ request: ReliefRequest }>(`/requests/${encodeURIComponent(requestId)}/status`, {
      method: "PATCH",
      token,
      body,
    });
  },
  listInventory(token: string) {
    return requestJson<{ items: InventoryItem[]; count: number }>("/inventory", { token });
  },
  recommendAllocations(token: string, requestId: string) {
    return requestJson<{ recommendations: AllocationRecommendation[] }>("/allocations/recommend", {
      method: "POST",
      token,
      body: { request_id: requestId },
    });
  },
  listMyDeliveries(token: string) {
    return requestJson<{ items: DeliveryRecord[]; count: number }>("/volunteers/me/deliveries", { token });
  },
  getAdminAnalytics(token: string) {
    return requestJson<PlatformAnalytics>("/admin/analytics", { token });
  },
};
