import React, { useEffect, useState } from "react";
import { AlertTriangle, Boxes, Check, History, Loader2, RefreshCw, Sparkles, Truck, X } from "lucide-react";
import { Modal } from "../components/Modal";
import { api } from "../services/api";
import type { AuthUser } from "../services/auth";
import type {
  AllocationRecommendation,
  AllocationRecord,
  AssistanceCategory,
  DeliveryRecord,
  DemandChangeRecord,
  DuplicateCandidate,
  InventoryItem,
  InventoryMovement,
  ReliefRequest,
  RequestDetailResponse,
  UrgencyLevel,
  VolunteerSummary,
} from "../types/api";

type Tab = "triage" | "allocate" | "inventory" | "deliveries";

export function CoordinatorDashboard({ user }: { user: AuthUser }) {
  const [tab, setTab] = useState<Tab>("triage");
  const [requests, setRequests] = useState<ReliefRequest[]>([]);
  const [inventory, setInventory] = useState<InventoryItem[]>([]);
  const [allocations, setAllocations] = useState<AllocationRecord[]>([]);
  const [volunteers, setVolunteers] = useState<VolunteerSummary[]>([]);
  const [deliveries, setDeliveries] = useState<DeliveryRecord[]>([]);
  const [demandChanges, setDemandChanges] = useState<DemandChangeRecord[]>([]);

  const [selectedReq, setSelectedReq] = useState<ReliefRequest | null>(null);
  const [duplicates, setDuplicates] = useState<DuplicateCandidate[]>([]);
  const [recs, setRecs] = useState<AllocationRecommendation[]>([]);
  const [movements, setMovements] = useState<InventoryMovement[]>([]);
  const [selectedInvId, setSelectedInvId] = useState<string | null>(null);

  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  // Inventory create form
  const [whId, setWhId] = useState("WH01");
  const [whName, setWhName] = useState("Central Relief Warehouse");
  const [invCat, setInvCat] = useState<AssistanceCategory>("BLANKETS");
  const [initQty, setInitQty] = useState(50);
  const [whLat, setWhLat] = useState("");
  const [whLng, setWhLng] = useState("");

  // Modal states (zero window.prompt)
  const [historyModal, setHistoryModal] = useState<RequestDetailResponse | null>(null);
  const [reviewModal, setReviewModal] = useState<{
    reqId: string;
    decision: "REJECT" | "REQUEST_INFO" | "ADJUST_PRIORITY";
  } | null>(null);
  const [reviewReason, setReviewReason] = useState("");
  const [reviewPriority, setReviewPriority] = useState<UrgencyLevel>("HIGH");

  const [overrideModal, setOverrideModal] = useState<AllocationRecommendation | null>(null);
  const [overrideQty, setOverrideQty] = useState(10);
  const [overrideReason, setOverrideReason] = useState("");

  const [assignModal, setAssignModal] = useState<AllocationRecord | null>(null);
  const [assignVolId, setAssignVolId] = useState("");

  const [adjustModal, setAdjustModal] = useState<InventoryItem | null>(null);
  const [adjustDelta, setAdjustDelta] = useState(10);
  const [adjustReason, setAdjustReason] = useState("");

  const [transferModal, setTransferModal] = useState<DeliveryRecord | null>(null);
  const [transferTargetReq, setTransferTargetReq] = useState("");
  const [transferReason, setTransferReason] = useState("");

  async function refreshAll() {
    setLoading(true);
    setError(null);
    try {
      const [reqRes, invRes, allocRes, volRes, delivRes, dcRes] = await Promise.all([
        api.listRequests(user.idToken),
        api.listInventory(user.idToken),
        api.listAllocations(user.idToken),
        api.listNgoVolunteers(user.idToken),
        api.listNgoDeliveries(user.idToken),
        api.listDemandChanges(user.idToken),
      ]);
      setRequests(reqRes.items);
      setInventory(invRes.items);
      setAllocations(allocRes.items);
      setVolunteers(volRes.items);
      setDeliveries(delivRes.items);
      setDemandChanges(dcRes.items);
      if (volRes.items.length > 0 && !assignVolId) {
        setAssignVolId(volRes.items[0].user_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load coordinator data.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refreshAll();
  }, [user.idToken]);

  async function handleInspectDuplicates(req: ReliefRequest) {
    setBusyKey(`dup:${req.request_id}`);
    setSelectedReq(req);
    setError(null);
    try {
      const res = await api.getDuplicateCandidates(user.idToken, req.request_id);
      setDuplicates(res.candidates);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch duplicate candidates.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleReviewDuplicate(
    req: ReliefRequest,
    candidateId: string,
    outcome: "LEGITIMATE_SEPARATE" | "CONFIRMED_DUPLICATE"
  ) {
    setBusyKey(`dup-review:${req.request_id}:${candidateId}:${outcome}`);
    setError(null);
    try {
      await api.reviewDuplicateCandidate(user.idToken, req.request_id, candidateId, outcome);
      setStatusMsg(`Marked ${candidateId} as ${outcome.replace("_", " ").toLowerCase()}.`);
      await handleInspectDuplicates(req);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update duplicate review.");
      setBusyKey(null);
    }
  }

  async function handleReanalyse(reqId: string) {
    setBusyKey(`ai:${reqId}`);
    setError(null);
    try {
      const res = await api.reanalyseRequest(user.idToken, reqId);
      setStatusMsg(`AI analysis refreshed for ${reqId} (${res.ai_analysis.status}).`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "AI re-analysis failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleViewHistory(reqId: string) {
    setBusyKey(`hist:${reqId}`);
    setError(null);
    try {
      const detail = await api.getRequestDetail(user.idToken, reqId);
      setHistoryModal(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load request audit history.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleApproveQuick(reqId: string) {
    setBusyKey(`approve:${reqId}`);
    setError(null);
    try {
      await api.reviewRequest(user.idToken, reqId, { decision: "APPROVE", reason: "Coordinator approved" });
      setStatusMsg(`Request ${reqId} approved and ready for allocation.`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitReviewModal(e: React.FormEvent) {
    e.preventDefault();
    if (!reviewModal) return;
    setBusyKey("modal:review");
    setError(null);
    try {
      await api.reviewRequest(user.idToken, reviewModal.reqId, {
        decision: reviewModal.decision,
        reason: reviewReason,
        ...(reviewModal.decision === "ADJUST_PRIORITY" ? { priority: reviewPriority } : {}),
      });
      setStatusMsg(`Request ${reviewModal.reqId} updated (${reviewModal.decision}).`);
      setReviewModal(null);
      setReviewReason("");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Review update failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleRecommend(req: ReliefRequest) {
    setBusyKey(`rec:${req.request_id}`);
    setSelectedReq(req);
    setTab("allocate");
    setError(null);
    try {
      const res = await api.recommendAllocations(user.idToken, req.request_id);
      setRecs(res.recommendations);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load allocation recommendations.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleReserve(rec: AllocationRecommendation, override = false, qty?: number, reason?: string) {
    if (!selectedReq) return;
    setBusyKey(override ? "modal:override" : `reserve:${rec.inventory_id}`);
    setError(null);
    try {
      const finalQty = qty ?? rec.recommended_qty;
      const res = await api.createAllocation(user.idToken, {
        request_id: selectedReq.request_id,
        inventory_id: rec.inventory_id,
        quantity: finalQty,
        is_override: override,
        override_reason: reason,
        recommendation_snapshot: rec,
      });
      setStatusMsg(`Reserved ${finalQty} units (${res.allocation.allocation_id}). Request status: ${res.request_status}.`);
      setRecs([]);
      setOverrideModal(null);
      setOverrideReason("");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reservation failed (stock may have changed).");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitAssignVolunteer(e: React.FormEvent) {
    e.preventDefault();
    if (!assignModal || !assignVolId) return;
    setBusyKey("modal:assign");
    setError(null);
    try {
      const res = await api.assignVolunteer(user.idToken, assignModal.allocation_id, assignVolId);
      setStatusMsg(
        `Assigned ${assignVolId} to ${res.delivery.delivery_id}. Recipient confirmation code: ${res.confirmation_code}`
      );
      setAssignModal(null);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Assignment failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleCreateInventory(e: React.FormEvent) {
    e.preventDefault();
    setBusyKey("inv:create");
    setError(null);
    try {
      const parsedLat = whLat.trim() ? Number(whLat.trim()) : null;
      const parsedLng = whLng.trim() ? Number(whLng.trim()) : null;
      if ((parsedLat === null) !== (parsedLng === null)) {
        throw new Error("Provide both warehouse Latitude and Longitude, or leave both blank.");
      }
      await api.createInventory(user.idToken, {
        warehouse_id: whId,
        warehouse_name: whName,
        category: invCat,
        initial_qty: Number(initQty),
        ...(parsedLat !== null && parsedLng !== null ? { lat: parsedLat, lng: parsedLng } : {}),
      });
      setStatusMsg(`Added warehouse SKU ${whId} (${invCat}).`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create inventory.");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitAdjustStock(e: React.FormEvent) {
    e.preventDefault();
    if (!adjustModal) return;
    setBusyKey("modal:adjust");
    setError(null);
    try {
      await api.adjustInventory(user.idToken, adjustModal.inventory_id, Number(adjustDelta), adjustReason);
      setStatusMsg(`Adjusted ${adjustModal.inventory_id} by ${adjustDelta}.`);
      setAdjustModal(null);
      setAdjustReason("");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Adjustment failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitTransfer(e: React.FormEvent) {
    e.preventDefault();
    if (!transferModal) return;
    setBusyKey("modal:transfer");
    setError(null);
    try {
      await api.transferDelivery(
        user.idToken,
        transferModal.delivery_id,
        transferTargetReq.trim().toUpperCase(),
        transferReason || "Coordinator transfer"
      );
      setStatusMsg(`Transferred ${transferModal.delivery_id} to ${transferTargetReq.toUpperCase()}.`);
      setTransferModal(null);
      setTransferTargetReq("");
      setTransferReason("");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Transfer failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleDemandDecision(dcId: string, decision: "APPROVE" | "REJECT") {
    setBusyKey(`dc:${dcId}:${decision}`);
    setError(null);
    try {
      await api.approveDemandChange(
        user.idToken,
        dcId,
        decision,
        decision === "APPROVE" ? "RETURN_REQUIRED" : undefined
      );
      setStatusMsg(`Demand change ${dcId} ${decision === "APPROVE" ? "approved" : "rejected"}.`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to process demand change.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleConfirmPhysicalReturn(deliveryId: string) {
    setBusyKey(`ret-confirm:${deliveryId}`);
    setError(null);
    try {
      await api.returnDelivery(user.idToken, deliveryId, "CONFIRM_RECEIPT", "Physically verified at warehouse");
      setStatusMsg(`Physical return confirmed for ${deliveryId}; stock restored to Available.`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to confirm physical return.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleViewMovements(invId: string) {
    setBusyKey(`mov:${invId}`);
    setSelectedInvId(invId);
    try {
      const res = await api.listMovements(user.idToken, invId);
      setMovements(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load ledger.");
    } finally {
      setBusyKey(null);
    }
  }

  const cardCls =
    "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
  const inputCls =
    "w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white";

  const pendingCount = requests.filter((r) => ["RECEIVED", "UNDER_REVIEW", "INFO_REQUESTED"].includes(r.status)).length;
  const approvedCount = requests.filter((r) => ["APPROVED", "PARTIALLY_ALLOCATED"].includes(r.status)).length;
  const lowStockCount = inventory.filter((i) => i.low_stock_alert).length;

  return (
    <div className="space-y-6">
      {/* Header & KPI Strip */}
      <div className={cardCls}>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white">NGO Coordinator Console</h1>
            <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
              Tenant Scope: {user.ngoId || "Unassigned"} · {volunteers.length} active volunteers
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {(["triage", "allocate", "inventory", "deliveries"] as Tab[]).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`rounded-xl px-3.5 py-2 text-xs font-bold uppercase tracking-wider transition-all duration-200 hover:scale-[1.05] active:scale-[0.96] ${
                  tab === t
                    ? "bg-sky-700 text-white shadow-md ring-2 ring-sky-500/30"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200 hover:shadow-sm dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                }`}
              >
                {t}
              </button>
            ))}
            <button
              onClick={refreshAll}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
            <div className="text-[11px] font-semibold uppercase text-slate-500 dark:text-slate-400">Pending Triage</div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900 dark:text-white">{pendingCount}</div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
            <div className="text-[11px] font-semibold uppercase text-slate-500 dark:text-slate-400">Ready to Allocate</div>
            <div className="mt-1 text-2xl font-extrabold text-sky-700 dark:text-sky-400">{approvedCount}</div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
            <div className="text-[11px] font-semibold uppercase text-slate-500 dark:text-slate-400">Active Deliveries</div>
            <div className="mt-1 text-2xl font-extrabold text-indigo-700 dark:text-indigo-400">{deliveries.length}</div>
          </div>
          <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-800/60">
            <div className="text-[11px] font-semibold uppercase text-slate-500 dark:text-slate-400">Low Stock SKUs</div>
            <div className="mt-1 text-2xl font-extrabold text-amber-600 dark:text-amber-400">{lowStockCount}</div>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
          {error}
        </div>
      )}
      {statusMsg && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
          {statusMsg}
        </div>
      )}

      {tab === "triage" && (
        <div className="space-y-4">
          {requests.map((r) => (
            <div key={r.request_id} className={cardCls}>
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-base font-extrabold text-slate-900 dark:text-white">{r.request_id}</span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      {r.status}
                    </span>
                    <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                      {r.priority}
                    </span>
                    {r.duplicate_warning && (
                      <button
                        onClick={() => handleInspectDuplicates(r)}
                        className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-bold text-rose-800 dark:bg-rose-950 dark:text-rose-300"
                      >
                        <AlertTriangle className="h-3 w-3" /> {r.duplicate_count} Duplicate Warning(s)
                      </button>
                    )}
                  </div>
                  <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                    {r.category} — Qty {r.required_qty} (Remaining {r.remaining_qty}) · {r.people_affected} people ·{" "}
                    {r.location_text}
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-400">{r.description}</p>
                  {r.ai_analysis?.summary && (
                    <div className="mt-2 flex items-start gap-2 rounded-xl bg-sky-50 p-3 text-xs text-sky-900 dark:bg-sky-950/40 dark:text-sky-200">
                      <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-700 dark:text-sky-400" />
                      <span>
                        <strong>
                          AI ({r.ai_analysis.status} · {r.ai_analysis.suggested_urgency}):
                        </strong>{" "}
                        {r.ai_analysis.summary} — <em>{r.ai_analysis.reason}</em>
                      </span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-2">
                  {["RECEIVED", "UNDER_REVIEW", "INFO_REQUESTED"].includes(r.status) && (
                    <>
                      <button
                        disabled={busyKey !== null}
                        onClick={() => handleApproveQuick(r.request_id)}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        {busyKey === `approve:${r.request_id}` ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Check className="h-3.5 w-3.5" />
                        )}
                        {busyKey === `approve:${r.request_id}` ? "Approving..." : "Approve"}
                      </button>
                      <button
                        disabled={busyKey !== null}
                        onClick={() => {
                          setReviewReason("");
                          setReviewModal({ reqId: r.request_id, decision: "REQUEST_INFO" });
                        }}
                        className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
                      >
                        Request Info
                      </button>
                      <button
                        disabled={busyKey !== null}
                        onClick={() => {
                          setReviewReason("");
                          setReviewModal({ reqId: r.request_id, decision: "REJECT" });
                        }}
                        className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-rose-700 disabled:opacity-50"
                      >
                        <X className="h-3.5 w-3.5" /> Reject
                      </button>
                    </>
                  )}
                  <button
                    disabled={busyKey !== null}
                    onClick={() => {
                      setReviewPriority(r.priority);
                      setReviewReason("");
                      setReviewModal({ reqId: r.request_id, decision: "ADJUST_PRIORITY" });
                    }}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
                  >
                    Priority
                  </button>
                  <button
                    disabled={busyKey !== null}
                    onClick={() => handleReanalyse(r.request_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
                  >
                    {busyKey === `ai:${r.request_id}` ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-600 dark:text-sky-400" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                    )}
                    {busyKey === `ai:${r.request_id}` ? "Analysing..." : "Re-run AI"}
                  </button>
                  <button
                    disabled={busyKey !== null}
                    onClick={() => handleViewHistory(r.request_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
                  >
                    {busyKey === `hist:${r.request_id}` ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <History className="h-3.5 w-3.5" />
                    )}
                    Audit
                  </button>
                  {["APPROVED", "PARTIALLY_ALLOCATED"].includes(r.status) && (
                    <button
                      disabled={busyKey !== null}
                      onClick={() => handleRecommend(r)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-sky-800 disabled:opacity-50"
                    >
                      {busyKey === `rec:${r.request_id}` && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                      {busyKey === `rec:${r.request_id}` ? "Scoring..." : "Recommend Allocation"}
                    </button>
                  )}
                </div>
              </div>

              {selectedReq?.request_id === r.request_id && duplicates.length > 0 && (
                <div className="mt-4 space-y-2 rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs dark:border-rose-800 dark:bg-rose-950/40">
                  <div className="font-bold text-rose-900 dark:text-rose-200">
                    Duplicate Candidates (Advisory Warning — Never Auto-Rejected)
                  </div>
                  {duplicates.map((d) => (
                    <div
                      key={d.candidate_request_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white p-2.5 dark:bg-slate-900"
                    >
                      <span className="dark:text-slate-200">
                        <strong>{d.candidate_request_id}</strong> ({Math.round(d.similarity_score * 100)}% match) ·{" "}
                        {d.review_outcome}
                      </span>
                      <div className="flex gap-1.5">
                        <button
                          disabled={busyKey !== null}
                          onClick={() => handleReviewDuplicate(r, d.candidate_request_id, "LEGITIMATE_SEPARATE")}
                          className="rounded-md bg-emerald-600 px-2.5 py-1 font-semibold text-white disabled:opacity-50"
                        >
                          {busyKey === `dup-review:${r.request_id}:${d.candidate_request_id}:LEGITIMATE_SEPARATE`
                            ? "Saving..."
                            : "Legitimate Separate"}
                        </button>
                        <button
                          disabled={busyKey !== null}
                          onClick={() => handleReviewDuplicate(r, d.candidate_request_id, "CONFIRMED_DUPLICATE")}
                          className="rounded-md bg-rose-600 px-2.5 py-1 font-semibold text-white disabled:opacity-50"
                        >
                          {busyKey === `dup-review:${r.request_id}:${d.candidate_request_id}:CONFIRMED_DUPLICATE`
                            ? "Saving..."
                            : "Confirm Duplicate"}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {tab === "allocate" && (
        <div className="space-y-6">
          {selectedReq && recs.length > 0 && (
            <div className={`${cardCls} border-sky-300 dark:border-sky-800 space-y-3`}>
              <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
                Explainable Allocation Engine — {selectedReq.request_id} (Remaining: {selectedReq.remaining_qty})
              </h2>
              {recs.map((rec) => (
                <div key={rec.inventory_id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-700 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-bold text-slate-900 dark:text-white">
                      #{rec.rank} {rec.warehouse_name} — Recommend {rec.recommended_qty} units ({rec.fulfilment_percent}%)
                    </div>
                    <span className="rounded-full bg-sky-100 px-3 py-0.5 text-xs font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                      Score {rec.score} · {rec.feasibility} Feasibility
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300">{rec.explanation}</p>
                  <div className="flex gap-2">
                    <button
                      disabled={busyKey !== null}
                      onClick={() => handleReserve(rec, false)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {busyKey === `reserve:${rec.inventory_id}` && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                      {busyKey === `reserve:${rec.inventory_id}`
                        ? "Reserving..."
                        : `Approve & Reserve ${rec.recommended_qty}`}
                    </button>
                    <button
                      disabled={busyKey !== null}
                      onClick={() => {
                        setOverrideQty(rec.recommended_qty);
                        setOverrideReason("");
                        setOverrideModal(rec);
                      }}
                      className="rounded-lg border border-slate-300 px-3.5 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
                    >
                      Override Quantity
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className={cardCls}>
            <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
              Reserved Allocations Ready for Dispatch
            </h2>
            <div className="mt-3 space-y-2">
              {allocations.map((a) => (
                <div
                  key={a.allocation_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3.5 text-sm dark:border-slate-700"
                >
                  <div className="dark:text-slate-200">
                    <strong>{a.allocation_id}</strong> → {a.request_id} · {a.allocated_qty} {a.category} (Assigned:{" "}
                    {a.assigned_qty || 0}) · <span className="font-semibold">{a.status}</span>
                  </div>
                  {(a.assigned_qty || 0) < a.allocated_qty && (
                    <button
                      onClick={() => setAssignModal(a)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-sky-800"
                    >
                      <Truck className="h-3.5 w-3.5" /> Assign Volunteer
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "inventory" && (
        <div className="space-y-6">
          <form onSubmit={handleCreateInventory} className={`${cardCls} grid grid-cols-1 gap-3 sm:grid-cols-7`}>
            <input value={whId} onChange={(e) => setWhId(e.target.value)} placeholder="WH ID" required className={inputCls} />
            <input value={whName} onChange={(e) => setWhName(e.target.value)} placeholder="Warehouse Name" required className={inputCls} />
            <select value={invCat} onChange={(e) => setInvCat(e.target.value as AssistanceCategory)} className={inputCls}>
              <option value="BLANKETS">Blankets</option>
              <option value="WARM_CLOTHES">Warm Clothes</option>
              <option value="FOOD">Food</option>
              <option value="TEMPORARY_SHELTER">Temporary Shelter</option>
              <option value="OTHER">Other</option>
            </select>
            <input type="number" min={0} value={initQty} onChange={(e) => setInitQty(Number(e.target.value))} className={inputCls} />
            <input type="number" step="any" value={whLat} onChange={(e) => setWhLat(e.target.value)} placeholder="Lat (opt)" className={inputCls} />
            <input type="number" step="any" value={whLng} onChange={(e) => setWhLng(e.target.value)} placeholder="Lng (opt)" className={inputCls} />
            <button
              type="submit"
              disabled={busyKey !== null}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-sky-700 px-3 py-2 text-xs font-bold uppercase tracking-wider text-white hover:bg-sky-800 disabled:opacity-50"
            >
              {busyKey === "inv:create" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "inv:create" ? "Adding..." : "Add Stock SKU"}
            </button>
          </form>

          <div className="space-y-3">
            {inventory.map((inv) => {
              const tot = Math.max(1, inv.qty_total);
              return (
                <div key={inv.inventory_id} className={cardCls}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 dark:text-white">
                      <Boxes className="h-4 w-4 text-sky-600 dark:text-sky-400" />
                      <strong>{inv.warehouse_name}</strong> ({inv.category})
                      {inv.low_stock_alert && (
                        <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                          Low Stock
                        </span>
                      )}
                    </div>
                    <div className="flex gap-2">
                      <button
                        onClick={() => {
                          setAdjustDelta(10);
                          setAdjustReason("");
                          setAdjustModal(inv);
                        }}
                        className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold dark:border-slate-700 dark:text-slate-200"
                      >
                        Adjust Stock
                      </button>
                      <button
                        disabled={busyKey !== null}
                        onClick={() => handleViewMovements(inv.inventory_id)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1 text-xs font-semibold text-white disabled:opacity-50 dark:bg-slate-700"
                      >
                        {busyKey === `mov:${inv.inventory_id}` && <Loader2 className="h-3 w-3 animate-spin" />}
                        {busyKey === `mov:${inv.inventory_id}` ? "Loading..." : "Movement Ledger"}
                      </button>
                    </div>
                  </div>

                  {/* Visual 6-bucket stacked bar */}
                  <div className="mt-3 flex h-2.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    <div style={{ width: `${(inv.qty_available / tot) * 100}%` }} className="bg-emerald-500" title="Available" />
                    <div style={{ width: `${(inv.qty_allocated / tot) * 100}%` }} className="bg-sky-500" title="Allocated" />
                    <div style={{ width: `${(inv.qty_picked_up / tot) * 100}%` }} className="bg-indigo-500" title="Picked Up" />
                    <div style={{ width: `${(inv.qty_in_transit / tot) * 100}%` }} className="bg-violet-500" title="In Transit" />
                    <div style={{ width: `${(inv.qty_delivered / tot) * 100}%` }} className="bg-teal-500" title="Delivered" />
                    <div style={{ width: `${(inv.qty_return_pending / tot) * 100}%` }} className="bg-amber-500" title="Return Pending" />
                  </div>

                  <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs sm:grid-cols-7">
                    {[
                      ["Available", inv.qty_available],
                      ["Allocated", inv.qty_allocated],
                      ["Picked Up", inv.qty_picked_up],
                      ["In Transit", inv.qty_in_transit],
                      ["Delivered", inv.qty_delivered],
                      ["Return Pend", inv.qty_return_pending],
                      ["Total", inv.qty_total],
                    ].map(([lbl, val]) => (
                      <div key={String(lbl)} className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/70">
                        <div className="text-slate-500 dark:text-slate-400">{lbl}</div>
                        <div className="font-bold text-slate-900 dark:text-white">{val}</div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>

          {selectedInvId && (
            <div className={cardCls}>
              <h3 className="font-bold text-slate-900 dark:text-white">Immutable Movement Ledger — {selectedInvId}</h3>
              <div className="mt-3 space-y-1.5 text-xs">
                {movements.map((m) => (
                  <div key={m.operation_id} className="flex flex-wrap justify-between rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60 dark:text-slate-200">
                    <span>
                      <strong>{m.movement_type}</strong> ({m.quantity}) — {m.reason}
                    </span>
                    <span className="text-slate-500 dark:text-slate-400">
                      {m.actor_id} · {m.timestamp}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "deliveries" && (
        <div className="space-y-6">
          <div className={cardCls}>
            <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">Shelter Demand Changes</h2>
            <div className="mt-3 space-y-2">
              {demandChanges.length === 0 ? (
                <p className="text-sm text-slate-500 dark:text-slate-400">No demand changes reported yet.</p>
              ) : (
                demandChanges.map((dc) => (
                  <div key={dc.demand_change_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3.5 text-sm dark:border-slate-700">
                    <div className="dark:text-slate-200">
                      <strong>{dc.demand_change_id}</strong> ({dc.delivery_id} / {dc.request_id}):{" "}
                      {dc.previous_required_qty} → {dc.new_required_qty} · {dc.status}
                      <div className="text-xs text-slate-500 dark:text-slate-400">{dc.reason}</div>
                    </div>
                    {dc.status === "PENDING_APPROVAL" && (
                      <div className="flex gap-2">
                        <button
                          disabled={busyKey !== null}
                          onClick={() => handleDemandDecision(dc.demand_change_id, "APPROVE")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white disabled:opacity-50"
                        >
                          {busyKey === `dc:${dc.demand_change_id}:APPROVE` && <Loader2 className="h-3 w-3 animate-spin" />}
                          {busyKey === `dc:${dc.demand_change_id}:APPROVE` ? "Approving..." : "Approve (Return Excess)"}
                        </button>
                        <button
                          disabled={busyKey !== null}
                          onClick={() => handleDemandDecision(dc.demand_change_id, "REJECT")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-bold text-white disabled:opacity-50"
                        >
                          {busyKey === `dc:${dc.demand_change_id}:REJECT` && <Loader2 className="h-3 w-3 animate-spin" />}
                          Reject
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>

          <div className={cardCls}>
            <h2 className="text-lg font-extrabold text-slate-900 dark:text-white">
              NGO Deliveries & Physical Return Confirmations
            </h2>
            <div className="mt-3 space-y-2">
              {deliveries.map((d) => (
                <div key={d.delivery_id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3.5 text-sm dark:border-slate-700">
                  <div className="dark:text-slate-200">
                    <strong>{d.delivery_id}</strong> ({d.request_id}) — {d.quantity} {d.category} · Volunteer:{" "}
                    {d.volunteer_id} · <strong>{d.status}</strong> · Recipient: {d.recipient_confirmation_status}
                  </div>
                  <div className="flex gap-2">
                    {d.status === "RETURN_PENDING" && (
                      <button
                        disabled={busyKey !== null}
                        onClick={() => handleConfirmPhysicalReturn(d.delivery_id)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white disabled:opacity-50"
                      >
                        {busyKey === `ret-confirm:${d.delivery_id}` && <Loader2 className="h-3 w-3 animate-spin" />}
                        {busyKey === `ret-confirm:${d.delivery_id}` ? "Confirming..." : "Confirm Physical Return"}
                      </button>
                    )}
                    {["PICKED_UP", "OUT_FOR_DELIVERY", "RETURN_PENDING", "TRANSFER_PENDING"].includes(d.status) && (
                      <button
                        onClick={() => setTransferModal(d)}
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-bold text-white"
                      >
                        Transfer Stock
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Clean Modals */}
      <Modal
        open={Boolean(reviewModal)}
        title={`Review Request ${reviewModal?.reqId || ""}`}
        subtitle={`Action: ${reviewModal?.decision.replace("_", " ")}`}
        onClose={() => setReviewModal(null)}
      >
        <form onSubmit={submitReviewModal} className="space-y-3">
          {reviewModal?.decision === "ADJUST_PRIORITY" && (
            <select value={reviewPriority} onChange={(e) => setReviewPriority(e.target.value as UrgencyLevel)} className={inputCls}>
              <option value="LOW">LOW</option>
              <option value="MEDIUM">MEDIUM</option>
              <option value="HIGH">HIGH</option>
              <option value="CRITICAL">CRITICAL</option>
            </select>
          )}
          <textarea
            rows={3}
            required
            placeholder="Enter reason / audit note..."
            value={reviewReason}
            onChange={(e) => setReviewReason(e.target.value)}
            className={inputCls}
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setReviewModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyKey === "modal:review"}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50"
            >
              {busyKey === "modal:review" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:review" ? "Submitting..." : "Submit Decision"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(overrideModal)}
        title="Override Recommended Quantity"
        subtitle={overrideModal ? `${overrideModal.warehouse_name} (Available: ${overrideModal.available_qty})` : ""}
        onClose={() => setOverrideModal(null)}
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (overrideModal) handleReserve(overrideModal, true, overrideQty, overrideReason);
          }}
          className="space-y-3"
        >
          <input type="number" min={1} required value={overrideQty} onChange={(e) => setOverrideQty(Number(e.target.value))} className={inputCls} />
          <textarea rows={2} required placeholder="Override reason (required for audit)..." value={overrideReason} onChange={(e) => setOverrideReason(e.target.value)} className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setOverrideModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" disabled={busyKey === "modal:override"} className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50">
              {busyKey === "modal:override" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:override" ? "Reserving..." : "Reserve Override"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(assignModal)}
        title={`Assign Volunteer — ${assignModal?.allocation_id || ""}`}
        subtitle="Select an active NGO volunteer for dispatch."
        onClose={() => setAssignModal(null)}
      >
        <form onSubmit={submitAssignVolunteer} className="space-y-3">
          <select value={assignVolId} onChange={(e) => setAssignVolId(e.target.value)} required className={inputCls}>
            {volunteers.map((v) => (
              <option key={v.user_id} value={v.user_id}>
                {v.name} ({v.user_id}) — Active: {v.active_deliveries_count}/{v.max_concurrent_deliveries}
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setAssignModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" disabled={busyKey === "modal:assign"} className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50">
              {busyKey === "modal:assign" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:assign" ? "Assigning..." : "Assign & Dispatch"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(adjustModal)}
        title={`Adjust Stock — ${adjustModal?.warehouse_name || ""}`}
        subtitle="Every stock change is permanently recorded in the movement ledger."
        onClose={() => setAdjustModal(null)}
      >
        <form onSubmit={submitAdjustStock} className="space-y-3">
          <input type="number" required value={adjustDelta} onChange={(e) => setAdjustDelta(Number(e.target.value))} placeholder="Delta (e.g. 20 or -5)" className={inputCls} />
          <input type="text" required value={adjustReason} onChange={(e) => setAdjustReason(e.target.value)} placeholder="Reason (e.g. Donor intake)" className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setAdjustModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" disabled={busyKey === "modal:adjust"} className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50">
              {busyKey === "modal:adjust" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:adjust" ? "Saving..." : "Apply Adjustment"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(transferModal)}
        title={`Transfer Stock — ${transferModal?.delivery_id || ""}`}
        subtitle="Move volunteer-held stock directly to another approved request without double-counting."
        onClose={() => setTransferModal(null)}
      >
        <form onSubmit={submitTransfer} className="space-y-3">
          <input type="text" required value={transferTargetReq} onChange={(e) => setTransferTargetReq(e.target.value)} placeholder="Target Request ID (e.g. WR-102)" className={`${inputCls} uppercase`} />
          <input type="text" value={transferReason} onChange={(e) => setTransferReason(e.target.value)} placeholder="Transfer reason" className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setTransferModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" disabled={busyKey === "modal:transfer"} className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50">
              {busyKey === "modal:transfer" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:transfer" ? "Transferring..." : "Execute Transfer"}
            </button>
          </div>
        </form>
      </Modal>
      <Modal
        open={Boolean(historyModal)}
        title={`Request Audit History — ${historyModal?.request.request_id || ""}`}
        subtitle={`Source: ${historyModal?.request.source || ""} · Requester: ${historyModal?.request.requester_name || "Anonymous"}`}
        onClose={() => setHistoryModal(null)}
      >
        <div className="max-h-72 space-y-2 overflow-y-auto text-xs">
          {!historyModal?.audit_history.length ? (
            <p className="text-slate-500 dark:text-slate-400">No review decisions recorded yet.</p>
          ) : (
            historyModal.audit_history.map((h) => (
              <div key={h.SK} className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-800/70 dark:text-slate-200">
                <div className="font-bold">
                  {h.decision}: {h.previous_status} → {h.new_status} (Priority {h.previous_priority} → {h.new_priority})
                </div>
                {h.reason && <div className="mt-0.5 text-slate-600 dark:text-slate-300">{h.reason}</div>}
                <div className="mt-0.5 text-slate-500 dark:text-slate-400">
                  {h.reviewer_name || h.reviewer_id} ({h.reviewer_role}) · {h.timestamp}
                </div>
              </div>
            ))
          )}
        </div>
      </Modal>
    </div>
  );
}
