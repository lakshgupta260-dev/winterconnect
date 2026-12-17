export type AssistanceCategory =
  | "BLANKETS"
  | "WARM_CLOTHES"
  | "FOOD"
  | "TEMPORARY_SHELTER"
  | "OTHER";

export type UrgencyLevel = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";

export type RequestSource = "WEBSITE" | "NGO_ASSISTED" | "VOLUNTEER_ASSISTED";

export type UserRole = "admin" | "coordinator" | "volunteer";

export interface AIAnalysis {
  status: "PENDING" | "COMPLETED" | "FALLBACK" | "FAILED";
  model_id?: string;
  category?: AssistanceCategory;
  extracted_qty?: number | null;
  suggested_urgency?: UrgencyLevel;
  summary?: string;
  reason?: string;
  analyzed_at?: string;
}

export interface ReliefRequest {
  request_id: string;
  source: RequestSource;
  requester_name?: string | null;
  contact_number?: string | null;
  location_text: string;
  landmark?: string | null;
  lat?: number | null;
  lng?: number | null;
  category: AssistanceCategory;
  required_qty: number;
  people_affected: number;
  allocated_qty: number;
  delivered_qty: number;
  remaining_qty: number;
  urgency_reported: UrgencyLevel;
  priority: UrgencyLevel;
  description: string;
  status: string;
  ai_analysis: AIAnalysis;
  duplicate_warning: boolean;
  duplicate_count: number;
  assigned_ngo_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreateRequestPayload {
  requester_name?: string | null;
  contact_number?: string | null;
  location_text: string;
  landmark?: string | null;
  lat?: number | null;
  lng?: number | null;
  category: AssistanceCategory;
  required_qty: number;
  people_affected: number;
  urgency_reported: UrgencyLevel;
  description: string;
  image_s3_keys?: string[];
  source?: RequestSource;
}

export interface CreateRequestResponse {
  request_id: string;
  tracking_code: string;
  status: string;
  status_label: string;
  category: AssistanceCategory;
  required_qty: number;
  people_affected: number;
  ai_analysis: AIAnalysis;
  message: string;
}

export interface TrackingDeliverySummary {
  delivery_id: string;
  status: string;
  quantity: number;
  recipient_confirmation_status: "UNCONFIRMED" | "CONFIRMED" | "ALTERNATIVE_CONFIRMED";
  updated_at?: string;
}

export interface PublicTrackingResponse {
  request_id: string;
  status: string;
  status_label: string;
  category: AssistanceCategory;
  required_qty: number;
  allocated_qty: number;
  delivered_qty: number;
  remaining_qty: number;
  location_text: string;
  created_at: string;
  updated_at: string;
  deliveries: TrackingDeliverySummary[];
}

export interface InventoryItem {
  inventory_id: string;
  ngo_id: string;
  warehouse_id: string;
  warehouse_name: string;
  category: AssistanceCategory;
  unit: string;
  qty_available: number;
  qty_allocated: number;
  qty_picked_up: number;
  qty_in_transit: number;
  qty_delivered: number;
  qty_return_pending: number;
  qty_total: number;
  low_stock_threshold: number;
  low_stock_alert: boolean;
  updated_at: string;
}

export interface AllocationRecommendation {
  rank: number;
  inventory_id: string;
  ngo_id: string;
  warehouse_id: string;
  warehouse_name: string;
  available_qty: number;
  recommended_qty: number;
  pending_after_allocation: number;
  fulfilment_percent: number;
  is_partial: boolean;
  distance_km?: number | null;
  recommended_volunteer?: {
    volunteer_id: string;
    name: string;
    availability: string;
    active_deliveries: number;
    distance_to_warehouse_km?: number | null;
  } | null;
  feasibility: "HIGH" | "MEDIUM" | "LOW";
  score: number;
  explanation: string;
}

export interface DeliveryRecord {
  delivery_id: string;
  allocation_id: string;
  request_id: string;
  inventory_id: string;
  ngo_id: string;
  warehouse_id: string;
  warehouse_name?: string;
  volunteer_id: string;
  category: AssistanceCategory;
  quantity: number;
  status: string;
  pickup_instructions: string;
  dropoff_location: string;
  dropoff_landmark?: string | null;
  beneficiary_display_name?: string;
  proof_s3_keys: string[];
  recipient_confirmation_status: "UNCONFIRMED" | "CONFIRMED" | "ALTERNATIVE_CONFIRMED";
  created_at: string;
  updated_at: string;
}

export interface PlatformAnalytics {
  generated_at: string;
  requests: Record<string, number>;
  inventory: Record<string, number>;
  deliveries: Record<string, number>;
  impact: Record<string, number>;
}
