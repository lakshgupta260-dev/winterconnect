import React, { useState } from "react";
import { Search, CheckCircle2, AlertCircle, PackageCheck } from "lucide-react";
import { api } from "../services/api";
import type { PublicTrackingResponse } from "../types/api";

export function TrackRequestPage() {
  const [requestId, setRequestId] = useState("");
  const [trackingCode, setTrackingCode] = useState("");
  const [tracking, setTracking] = useState<PublicTrackingResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [confirmDeliveryId, setConfirmDeliveryId] = useState<string | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [confirmedByName, setConfirmedByName] = useState("");
  const [confirmMsg, setConfirmMsg] = useState<string | null>(null);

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
    try {
      await api.confirmReceiptByCode(confirmDeliveryId, confirmCode, confirmedByName);
      setConfirmMsg(`Receipt confirmed for delivery ${confirmDeliveryId}.`);
      setConfirmDeliveryId(null);
      setConfirmCode("");
      const refreshed = await api.trackRequest(requestId, trackingCode);
      setTracking(refreshed);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirmation failed.");
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-2xl font-bold text-slate-900">Track Request & Confirm Receipt</h1>
        <p className="mt-1 text-sm text-slate-600">
          Enter your Request ID (e.g., WR-101) and 6-character tracking code to check live progress.
        </p>

        <form onSubmit={handleLookup} className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <input
            type="text"
            required
            placeholder="Request ID (WR-101)"
            value={requestId}
            onChange={(e) => setRequestId(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase focus:border-sky-600 focus:outline-none"
          />
          <input
            type="text"
            required
            placeholder="Tracking Code"
            value={trackingCode}
            onChange={(e) => setTrackingCode(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase focus:border-sky-600 focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-sky-700 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
          >
            <Search className="h-4 w-4" />
            {loading ? "Checking..." : "Track Progress"}
          </button>
        </form>

        {error && (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        {confirmMsg && (
          <div className="mt-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{confirmMsg}</span>
          </div>
        )}
      </div>

      {tracking && (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
            <div>
              <div className="text-xs font-semibold uppercase text-slate-500">{tracking.request_id}</div>
              <h2 className="text-xl font-bold text-slate-900">{tracking.status_label}</h2>
              <div className="text-sm text-slate-600">{tracking.location_text}</div>
            </div>
            <span className="rounded-full bg-sky-100 px-3 py-1 text-xs font-semibold text-sky-800">
              {tracking.category.replace("_", " ")}
            </span>
          </div>

          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Requested</div>
              <div className="text-lg font-bold text-slate-900">{tracking.required_qty}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Allocated</div>
              <div className="text-lg font-bold text-sky-700">{tracking.allocated_qty}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Delivered</div>
              <div className="text-lg font-bold text-emerald-700">{tracking.delivered_qty}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-xs text-slate-500">Remaining</div>
              <div className="text-lg font-bold text-amber-700">{tracking.remaining_qty}</div>
            </div>
          </div>

          <h3 className="mt-6 text-sm font-semibold uppercase tracking-wide text-slate-500">
            Deliveries & Recipient Confirmation
          </h3>
          {tracking.deliveries.length === 0 ? (
            <p className="mt-2 text-sm text-slate-500">No deliveries dispatched yet.</p>
          ) : (
            <div className="mt-2 space-y-2">
              {tracking.deliveries.map((d) => (
                <div
                  key={d.delivery_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3"
                >
                  <div>
                    <div className="text-sm font-semibold text-slate-900">
                      {d.delivery_id} — {d.quantity} units ({d.status})
                    </div>
                    <div className="text-xs text-slate-600">
                      Recipient Confirmation:{" "}
                      <span className="font-semibold">{d.recipient_confirmation_status}</span>
                    </div>
                  </div>
                  {d.status === "DELIVERED" && d.recipient_confirmation_status === "UNCONFIRMED" && (
                    <button
                      onClick={() => setConfirmDeliveryId(d.delivery_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      <PackageCheck className="h-3.5 w-3.5" />
                      Confirm Receipt
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          {confirmDeliveryId && (
            <form onSubmit={handleConfirmReceipt} className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4 space-y-3">
              <div className="text-sm font-semibold text-emerald-900">
                Confirm Receipt for {confirmDeliveryId}
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <input
                  type="text"
                  required
                  placeholder="Delivery Confirmation Code"
                  value={confirmCode}
                  onChange={(e) => setConfirmCode(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm uppercase"
                />
                <input
                  type="text"
                  placeholder="Your Name / Shelter Rep (optional)"
                  value={confirmedByName}
                  onChange={(e) => setConfirmedByName(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              <div className="flex gap-2">
                <button
                  type="submit"
                  className="rounded-lg bg-emerald-700 px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800"
                >
                  Submit Confirmation
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDeliveryId(null)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700"
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
