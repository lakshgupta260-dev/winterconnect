import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Loader2, PackageCheck, Search } from "lucide-react";
import { Modal } from "../components/Modal";
import { api } from "../services/api";
import type { PublicTrackingResponse } from "../types/api";

const STAGES = [
  { key: "RECEIVED", label: "Received" },
  { key: "UNDER_REVIEW", label: "NGO Review" },
  { key: "APPROVED", label: "Approved" },
  { key: "ALLOCATED", label: "Allocated" },
  { key: "DELIVERY_IN_PROGRESS", label: "In Transit" },
  { key: "DELIVERED", label: "Delivered" },
  { key: "CONFIRMED", label: "Confirmed" },
];

function getStageIndex(tracking: PublicTrackingResponse): number {
  const hasConfirmed = tracking.deliveries.some((d) =>
    ["CONFIRMED", "ALTERNATIVE_CONFIRMED"].includes(d.recipient_confirmation_status)
  );
  if (hasConfirmed) return 6;
  const map: Record<string, number> = {
    RECEIVED: 0,
    UNDER_REVIEW: 1,
    INFO_REQUESTED: 1,
    APPROVED: 2,
    PARTIALLY_ALLOCATED: 3,
    ALLOCATED: 3,
    DELIVERY_IN_PROGRESS: 4,
    PARTIALLY_FULFILLED: 5,
    DELIVERED: 5,
  };
  return map[tracking.status] ?? 0;
}

export function TrackRequestPage() {
  const [requestId, setRequestId] = useState("");
  const [trackingCode, setTrackingCode] = useState("");
  const [tracking, setTracking] = useState<PublicTrackingResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [confirmDeliveryId, setConfirmDeliveryId] = useState<string | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [confirmMethod, setConfirmMethod] = useState<"CONFIRMATION_CODE" | "VERIFICATION_LINK">("CONFIRMATION_CODE");
  const [confirmedByName, setConfirmedByName] = useState("");
  const [confirmMsg, setConfirmMsg] = useState<string | null>(null);
  const [confirmSubmitting, setConfirmSubmitting] = useState(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const idParam = params.get("id")?.trim().toUpperCase();
    const codeParam = params.get("code")?.trim().toUpperCase();
    const deliveryParam = params.get("delivery")?.trim().toUpperCase();
    const confirmCodeParam = params.get("confirm_code")?.trim().toUpperCase();

    if (idParam && codeParam) {
      setRequestId(idParam);
      setTrackingCode(codeParam);
      setLoading(true);
      api
        .trackRequest(idParam, codeParam)
        .then((res) => setTracking(res))
        .catch((err) => setError(err instanceof Error ? err.message : "Could not look up request."))
        .finally(() => setLoading(false));
    }
    if (deliveryParam) {
      setConfirmDeliveryId(deliveryParam);
      setConfirmMethod("VERIFICATION_LINK");
      if (confirmCodeParam) setConfirmCode(confirmCodeParam);
    }
  }, []);

  async function handleLookup(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setConfirmMsg(null);
    setLoading(true);
    try {
      const res = await api.trackRequest(requestId, trackingCode);
      setTracking(res);
    } catch (err) {
      setTracking(null);
      setError(err instanceof Error ? err.message : "Could not look up request.");
    } finally {
      setLoading(false);
    }
  }

  async function handleConfirmReceipt(e: React.FormEvent) {
    e.preventDefault();
    if (!confirmDeliveryId) return;
    setError(null);
    setConfirmSubmitting(true);
    try {
      await api.confirmReceiptByCode(confirmDeliveryId, confirmCode, confirmedByName, confirmMethod);
      setConfirmMsg(`Receipt confirmed for delivery ${confirmDeliveryId}.`);
      setConfirmDeliveryId(null);
      setConfirmCode("");
      setConfirmMethod("CONFIRMATION_CODE");
      setConfirmedByName("");
      const refreshed = await api.trackRequest(requestId, trackingCode);
      setTracking(refreshed);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirmation failed.");
    } finally {
      setConfirmSubmitting(false);
    }
  }

  const stageIdx = tracking ? getStageIndex(tracking) : -1;

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-lg dark:border-slate-800 dark:bg-slate-900">
        <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white">
          Track Request & Confirm Receipt
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
          Enter your Request ID (e.g., WR-101) and 6-character tracking code to check live progress.
        </p>

        <form onSubmit={handleLookup} className="mt-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <input
            type="text"
            required
            placeholder="Request ID (WR-101)"
            value={requestId}
            onChange={(e) => setRequestId(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm uppercase text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
          <input
            type="text"
            required
            placeholder="Tracking Code"
            value={trackingCode}
            onChange={(e) => setTrackingCode(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm uppercase text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-sky-700 px-4 py-2.5 text-sm font-bold text-white hover:bg-sky-800 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            {loading ? "Checking..." : "Track Progress"}
          </button>
        </form>

        {error && (
          <div className="mt-4 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        {confirmMsg && (
          <div className="mt-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{confirmMsg}</span>
          </div>
        )}
      </div>

      {tracking && (
        <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-lg dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4 dark:border-slate-800">
            <div>
              <div className="text-xs font-bold uppercase tracking-wider text-sky-700 dark:text-sky-400">
                {tracking.request_id}
              </div>
              <h2 className="text-2xl font-extrabold text-slate-900 dark:text-white">
                {tracking.status_label}
              </h2>
              <div className="text-sm text-slate-600 dark:text-slate-300">{tracking.location_text}</div>
            </div>
            <span className="rounded-full bg-sky-100 px-3 py-1 text-xs font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
              {tracking.category.replace("_", " ")}
            </span>
          </div>

          {/* 7-Stage Visual Lifecycle Stepper */}
          {tracking.status !== "REJECTED" && tracking.status !== "CANCELLED" && (
            <div className="mt-6 grid grid-cols-7 gap-1.5">
              {STAGES.map((st, idx) => {
                const reached = idx <= stageIdx;
                return (
                  <div key={st.key} className="text-center">
                    <div
                      className={`h-2 rounded-full transition-all ${
                        reached
                          ? "bg-sky-600 dark:bg-sky-400"
                          : "bg-slate-200 dark:bg-slate-800"
                      }`}
                    />
                    <div
                      className={`mt-1.5 text-[10px] font-bold ${
                        reached
                          ? "text-sky-700 dark:text-sky-300"
                          : "text-slate-400 dark:text-slate-500"
                      }`}
                    >
                      {st.label}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/60">
              <div className="text-xs text-slate-500 dark:text-slate-400">Requested</div>
              <div className="text-xl font-extrabold text-slate-900 dark:text-white">{tracking.required_qty}</div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/60">
              <div className="text-xs text-slate-500 dark:text-slate-400">Allocated</div>
              <div className="text-xl font-extrabold text-sky-700 dark:text-sky-400">{tracking.allocated_qty}</div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/60">
              <div className="text-xs text-slate-500 dark:text-slate-400">Delivered</div>
              <div className="text-xl font-extrabold text-emerald-700 dark:text-emerald-400">{tracking.delivered_qty}</div>
            </div>
            <div className="rounded-xl bg-slate-50 p-3.5 dark:bg-slate-800/60">
              <div className="text-xs text-slate-500 dark:text-slate-400">Remaining</div>
              <div className="text-xl font-extrabold text-amber-700 dark:text-amber-400">{tracking.remaining_qty}</div>
            </div>
          </div>

          <h3 className="mt-6 text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Deliveries & Recipient Confirmation
          </h3>
          {tracking.deliveries.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">No deliveries dispatched yet.</p>
          ) : (
            <div className="mt-2 space-y-2.5">
              {tracking.deliveries.map((d) => (
                <div
                  key={d.delivery_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 p-3.5 dark:border-slate-700"
                >
                  <div>
                    <div className="text-sm font-bold text-slate-900 dark:text-white">
                      {d.delivery_id} — {d.quantity} units ({d.status})
                    </div>
                    <div className="text-xs text-slate-600 dark:text-slate-300">
                      Recipient Confirmation:{" "}
                      <span className="font-bold">{d.recipient_confirmation_status}</span>
                    </div>
                  </div>
                  {d.status === "DELIVERED" && d.recipient_confirmation_status === "UNCONFIRMED" && (
                    <button
                      onClick={() => setConfirmDeliveryId(d.delivery_id)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-700"
                    >
                      <PackageCheck className="h-4 w-4" />
                      Confirm Receipt
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <Modal
        open={Boolean(confirmDeliveryId)}
        title={`Confirm Receipt (${confirmDeliveryId})`}
        subtitle="Enter the 6-character delivery confirmation code provided upon handover."
        onClose={() => setConfirmDeliveryId(null)}
      >
        <form onSubmit={handleConfirmReceipt} className="space-y-3">
          <input
            type="text"
            required
            placeholder="Delivery Confirmation Code"
            value={confirmCode}
            onChange={(e) => setConfirmCode(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm uppercase dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
          <input
            type="text"
            placeholder="Your Name / Shelter Rep (optional)"
            value={confirmedByName}
            onChange={(e) => setConfirmedByName(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setConfirmDeliveryId(null)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={confirmSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {confirmSubmitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {confirmSubmitting ? "Confirming..." : "Confirm Delivery"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
