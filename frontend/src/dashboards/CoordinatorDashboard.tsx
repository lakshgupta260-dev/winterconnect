import { useEffect, useState } from "react";
import { AlertTriangle, Boxes, Check, RefreshCw, Sparkles, Truck, X } from "lucide-react";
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

  // Inventory form
  const [whId, setWhId] = useState("WH01");
  const [whName, setWhName] = useState("Central Relief Warehouse");
  const [invCat, setInvCat] = useState<AssistanceCategory>("BLANKETS");
  const [initQty, setInitQty] = useState(50);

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
    setSelectedReq(req);
    setError(null);
    try {
      const res = await api.getDuplicateCandidates(user.idToken, req.request_id);
      setDuplicates(res.candidates);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch duplicate candidates.");
    }
  }

  async function handleReviewRequest(reqId: string, decision: "APPROVE" | "REJECT" | "REQUEST_INFO" | "ADJUST_PRIORITY") {
    let reason: string | undefined;
    let priority: string | undefined;
    if (decision === "REJECT" || decision === "REQUEST_INFO") {
      const input = window.prompt(`Enter reason for ${decision}:`);
      if (!input) return;
      reason = input;
    }
    if (decision === "ADJUST_PRIORITY") {
      const pri = window.prompt("Enter new priority (LOW, MEDIUM, HIGH, CRITICAL):", "HIGH");
      if (!pri) return;
      priority = pri.toUpperCase();
      reason = window.prompt("Reason for priority change:") || "Coordinator adjustment";
    }
    try {
      await api.reviewRequest(user.idToken, reqId, { decision, reason, priority });
      setStatusMsg(`Request ${reqId} updated (${decision}).`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    }
  }

  async function handleRecommend(req: ReliefRequest) {
    setSelectedReq(req);
    setTab("allocate");
    setError(null);
    try {
      const res = await api.recommendAllocations(user.idToken, req.request_id);
      setRecs(res.recommendations);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load allocation recommendations.");
    }
  }

  async function handleReserve(rec: AllocationRecommendation, override = false) {
    if (!selectedReq) return;
    let qty = rec.recommended_qty;
    let overrideReason: string | undefined;
    if (override) {
      const qtyStr = window.prompt("Override quantity:", String(rec.recommended_qty));
      if (!qtyStr) return;
      qty = Number(qtyStr);
      const reason = window.prompt("Override reason (required):");
      if (!reason) return;
      overrideReason = reason;
    }
    try {
      const res = await api.createAllocation(user.idToken, {
        request_id: selectedReq.request_id,
        inventory_id: rec.inventory_id,
        quantity: qty,
        is_override: override,
        override_reason: overrideReason,
        recommendation_snapshot: rec,
      });
      setStatusMsg(`Reserved ${qty} units (${res.allocation.allocation_id}). Request status: ${res.request_status}.`);
      setRecs([]);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reservation failed (stock may have changed).");
    }
  }

  async function handleAssignVolunteer(alloc: AllocationRecord) {
    if (volunteers.length === 0) {
      setError("No active volunteers found in your NGO.");
      return;
    }
    const listText = volunteers.map((v) => `${v.user_id} (${v.name}, active: ${v.active_deliveries_count})`).join("\n");
    const volId = window.prompt(`Enter Volunteer ID to assign:\n${listText}`, volunteers[0].user_id);
    if (!volId) return;
    try {
      const res = await api.assignVolunteer(user.idToken, alloc.allocation_id, volId.trim());
      setStatusMsg(
        `Assigned ${volId} to ${res.delivery.delivery_id}. Recipient confirmation code: ${res.confirmation_code}`
      );
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Assignment failed.");
    }
  }

  async function handleCreateInventory(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.createInventory(user.idToken, {
        warehouse_id: whId,
        warehouse_name: whName,
        category: invCat,
        initial_qty: Number(initQty),
      });
      setStatusMsg(`Created inventory ${whId} (${invCat}).`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create inventory.");
    }
  }

  async function handleAdjustStock(invId: string) {
    const deltaStr = window.prompt("Enter stock change (e.g. +20 or -5):");
    if (!deltaStr) return;
    const reason = window.prompt("Reason for adjustment (recorded in ledger):");
    if (!reason) return;
    try {
      await api.adjustInventory(user.idToken, invId, Number(deltaStr), reason);
      setStatusMsg(`Adjusted ${invId} by ${deltaStr}.`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Adjustment failed.");
    }
  }

  async function handleViewMovements(invId: string) {
    setSelectedInvId(invId);
    try {
      const res = await api.listMovements(user.idToken, invId);
      setMovements(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load ledger.");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <h1 className="text-xl font-bold text-slate-900">NGO Coordinator Workspace</h1>
          <p className="text-xs text-slate-500">NGO Scope: {user.ngoId || "Unassigned"}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(["triage", "allocate", "inventory", "deliveries"] as Tab[]).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium capitalize ${
                tab === t ? "bg-sky-700 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              {t}
            </button>
          ))}
          <button
            onClick={refreshAll}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div>}
      {statusMsg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{statusMsg}</div>}

      {tab === "triage" && (
        <div className="space-y-4">
          {requests.map((r) => (
            <div key={r.request_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-bold text-slate-900">{r.request_id}</span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700">{r.status}</span>
                    <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800">{r.priority}</span>
                    {r.duplicate_warning && (
                      <button
                        onClick={() => handleInspectDuplicates(r)}
                        className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-semibold text-rose-800"
                      >
                        <AlertTriangle className="h-3 w-3" /> {r.duplicate_count} Duplicate Warning(s)
                      </button>
                    )}
                  </div>
                  <div className="mt-1 text-sm font-medium text-slate-800">
                    {r.category} — Qty {r.required_qty} (Remaining {r.remaining_qty}) · {r.people_affected} people · {r.location_text}
                  </div>
                  <p className="mt-1 text-xs text-slate-600">{r.description}</p>
                  {r.ai_analysis?.summary && (
                    <div className="mt-2 flex items-start gap-1.5 rounded-lg bg-sky-50 p-2 text-xs text-sky-900">
                      <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-700" />
                      <span>
                        <strong>AI ({r.ai_analysis.status} · {r.ai_analysis.suggested_urgency}):</strong> {r.ai_analysis.summary} — <em>{r.ai_analysis.reason}</em>
                      </span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {["RECEIVED", "UNDER_REVIEW", "INFO_REQUESTED"].includes(r.status) && (
                    <>
                      <button onClick={() => handleReviewRequest(r.request_id, "APPROVE")} className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700">
                        <Check className="h-3.5 w-3.5" /> Approve
                      </button>
                      <button onClick={() => handleReviewRequest(r.request_id, "REQUEST_INFO")} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700">
                        Request Info
                      </button>
                      <button onClick={() => handleReviewRequest(r.request_id, "REJECT")} className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-700">
                        <X className="h-3.5 w-3.5" /> Reject
                      </button>
                    </>
                  )}
                  <button onClick={() => handleReviewRequest(r.request_id, "ADJUST_PRIORITY")} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700">
                    Priority
                  </button>
                  {["APPROVED", "PARTIALLY_ALLOCATED"].includes(r.status) && (
                    <button onClick={() => handleRecommend(r)} className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800">
                      Recommend Allocation
                    </button>
                  )}
                </div>
              </div>

              {selectedReq?.request_id === r.request_id && duplicates.length > 0 && (
                <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs space-y-2">
                  <div className="font-semibold text-rose-900">Duplicate Candidates (Review Only — Never Auto-Rejected)</div>
                  {duplicates.map((d) => (
                    <div key={d.candidate_request_id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-white p-2">
                      <span>
                        <strong>{d.candidate_request_id}</strong> (Score: {Math.round(d.similarity_score * 100)}%) · Status: {d.review_outcome}
                      </span>
                      <div className="flex gap-1.5">
                        <button
                          onClick={() => api.reviewDuplicateCandidate(user.idToken, r.request_id, d.candidate_request_id, "LEGITIMATE_SEPARATE").then(() => handleInspectDuplicates(r))}
                          className="rounded bg-emerald-600 px-2 py-1 text-white"
                        >
                          Legitimate Separate
                        </button>
                        <button
                          onClick={() => api.reviewDuplicateCandidate(user.idToken, r.request_id, d.candidate_request_id, "CONFIRMED_DUPLICATE").then(() => handleInspectDuplicates(r))}
                          className="rounded bg-rose-600 px-2 py-1 text-white"
                        >
                          Confirm Duplicate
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
            <div className="rounded-2xl border border-sky-200 bg-white p-5 shadow-sm space-y-3">
              <h2 className="text-lg font-bold text-slate-900">
                Allocation Recommendations for {selectedReq.request_id} (Remaining: {selectedReq.remaining_qty})
              </h2>
              {recs.map((rec) => (
                <div key={rec.inventory_id} className="rounded-xl border border-slate-200 p-4 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-semibold text-slate-900">
                      #{rec.rank} {rec.warehouse_name} — Recommend {rec.recommended_qty} units ({rec.fulfilment_percent}%)
                    </div>
                    <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-bold text-sky-800">
                      Score {rec.score} · {rec.feasibility} Feasibility
                    </span>
                  </div>
                  <p className="text-xs text-slate-700">{rec.explanation}</p>
                  <div className="flex gap-2">
                    <button onClick={() => handleReserve(rec, false)} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700">
                      Approve & Reserve {rec.recommended_qty}
                    </button>
                    <button onClick={() => handleReserve(rec, true)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700">
                      Override Quantity
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-lg font-bold text-slate-900">Reserved Allocations Ready for Volunteer Dispatch</h2>
            <div className="mt-3 space-y-2">
              {allocations.map((a) => (
                <div key={a.allocation_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3 text-sm">
                  <div>
                    <strong>{a.allocation_id}</strong> → {a.request_id} · {a.allocated_qty} {a.category} (Assigned: {a.assigned_qty || 0}) · <span>{a.status}</span>
                  </div>
                  {(a.assigned_qty || 0) < a.allocated_qty && (
                    <button onClick={() => handleAssignVolunteer(a)} className="inline-flex items-center gap-1 rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white">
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
          <form onSubmit={handleCreateInventory} className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:grid-cols-5">
            <input value={whId} onChange={(e) => setWhId(e.target.value)} placeholder="WH ID" required className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            <input value={whName} onChange={(e) => setWhName(e.target.value)} placeholder="Warehouse Name" required className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            <select value={invCat} onChange={(e) => setInvCat(e.target.value as AssistanceCategory)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">
              <option value="BLANKETS">Blankets</option>
              <option value="WARM_CLOTHES">Warm Clothes</option>
              <option value="FOOD">Food</option>
              <option value="TEMPORARY_SHELTER">Temporary Shelter</option>
              <option value="OTHER">Other</option>
            </select>
            <input type="number" min={0} value={initQty} onChange={(e) => setInitQty(Number(e.target.value))} className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            <button type="submit" className="rounded-lg bg-sky-700 px-3 py-2 text-sm font-semibold text-white hover:bg-sky-800">Add Stock SKU</button>
          </form>

          <div className="space-y-3">
            {inventory.map((inv) => (
              <div key={inv.inventory_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Boxes className="h-4 w-4 text-sky-700" />
                    <strong>{inv.warehouse_name}</strong> ({inv.category})
                    {inv.low_stock_alert && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-800">Low Stock</span>}
                  </div>
                  <div className="flex gap-2">
                    <button onClick={() => handleAdjustStock(inv.inventory_id)} className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-medium">Adjust Stock</button>
                    <button onClick={() => handleViewMovements(inv.inventory_id)} className="rounded-lg bg-slate-800 px-2.5 py-1 text-xs font-medium text-white">Movement Ledger</button>
                  </div>
                </div>
                <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs sm:grid-cols-7">
                  <div className="rounded bg-emerald-50 p-2"><div className="text-slate-500">Available</div><div className="font-bold">{inv.qty_available}</div></div>
                  <div className="rounded bg-sky-50 p-2"><div className="text-slate-500">Allocated</div><div className="font-bold">{inv.qty_allocated}</div></div>
                  <div className="rounded bg-indigo-50 p-2"><div className="text-slate-500">Picked Up</div><div className="font-bold">{inv.qty_picked_up}</div></div>
                  <div className="rounded bg-violet-50 p-2"><div className="text-slate-500">In Transit</div><div className="font-bold">{inv.qty_in_transit}</div></div>
                  <div className="rounded bg-teal-50 p-2"><div className="text-slate-500">Delivered</div><div className="font-bold">{inv.qty_delivered}</div></div>
                  <div className="rounded bg-amber-50 p-2"><div className="text-slate-500">Return Pend</div><div className="font-bold">{inv.qty_return_pending}</div></div>
                  <div className="rounded bg-slate-100 p-2"><div className="text-slate-500">Total</div><div className="font-bold">{inv.qty_total}</div></div>
                </div>
              </div>
            ))}
          </div>

          {selectedInvId && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <h3 className="font-bold text-slate-900">Immutable Movement Ledger — {selectedInvId}</h3>
              <div className="mt-3 space-y-1.5 text-xs">
                {movements.map((m) => (
                  <div key={m.operation_id} className="flex flex-wrap justify-between rounded bg-slate-50 px-3 py-2">
                    <span><strong>{m.movement_type}</strong> ({m.quantity}) — {m.reason}</span>
                    <span className="text-slate-500">{m.actor_id} · {m.timestamp}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "deliveries" && (
        <div className="space-y-6">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-lg font-bold text-slate-900">Pending Shelter Demand Changes</h2>
            <div className="mt-3 space-y-2">
              {demandChanges.map((dc) => (
                <div key={dc.demand_change_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3 text-sm">
                  <div>
                    <strong>{dc.demand_change_id}</strong> ({dc.delivery_id} / {dc.request_id}): {dc.previous_required_qty} → {dc.new_required_qty} · {dc.status}
                    <div className="text-xs text-slate-600">{dc.reason}</div>
                  </div>
                  {dc.status === "PENDING_APPROVAL" && (
                    <div className="flex gap-2">
                      <button
                        onClick={() => api.approveDemandChange(user.idToken, dc.demand_change_id, "APPROVE", "RETURN_REQUIRED").then(refreshAll)}
                        className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white"
                      >
                        Approve (Return Excess)
                      </button>
                      <button
                        onClick={() => api.approveDemandChange(user.idToken, dc.demand_change_id, "REJECT").then(refreshAll)}
                        className="rounded-lg bg-rose-600 px-3 py-1 text-xs font-semibold text-white"
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-lg font-bold text-slate-900">NGO Deliveries & Physical Return Confirmations</h2>
            <div className="mt-3 space-y-2">
              {deliveries.map((d) => (
                <div key={d.delivery_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3 text-sm">
                  <div>
                    <strong>{d.delivery_id}</strong> ({d.request_id}) — {d.quantity} {d.category} · Volunteer: {d.volunteer_id} · <strong>{d.status}</strong> · Recipient: {d.recipient_confirmation_status}
                  </div>
                  <div className="flex gap-2">
                    {d.status === "RETURN_PENDING" && (
                      <button
                        onClick={() => api.returnDelivery(user.idToken, d.delivery_id, "CONFIRM_RECEIPT", "Physically verified at warehouse").then(refreshAll)}
                        className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white"
                      >
                        Confirm Physical Return
                      </button>
                    )}
                    {["PICKED_UP", "OUT_FOR_DELIVERY", "RETURN_PENDING", "TRANSFER_PENDING"].includes(d.status) && (
                      <button
                        onClick={() => {
                          const targetReq = window.prompt("Target Approved Request ID (e.g. WR-102):");
                          if (targetReq) api.transferDelivery(user.idToken, d.delivery_id, targetReq.trim()).then(refreshAll);
                        }}
                        className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white"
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
    </div>
  );
}
