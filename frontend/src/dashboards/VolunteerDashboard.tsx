import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  Loader2,
  MessageSquare,
  PhoneCall,
  RefreshCw,
  Sparkles,
  Truck,
  Upload,
} from "lucide-react";
import { Modal } from "../components/Modal";
import { PublicRequestPage } from "../pages/PublicRequestPage";
import { api } from "../services/api";
import type { AuthUser } from "../services/auth";
import type { DeliveryRecord } from "../types/api";

export function VolunteerDashboard({ user }: { user: AuthUser }) {
  const [deliveries, setDeliveries] = useState<DeliveryRecord[]>([]);
  const [showAssistedForm, setShowAssistedForm] = useState(false);

  // PartVision-style phone input (10-digit local or full E.164) & interactive WhatsApp link status
  const [phoneDigits, setPhoneDigits] = useState("");
  const [waLinkStatus, setWaLinkStatus] = useState<"UNLINKED" | "PENDING" | "CONNECTED">("UNLINKED");
  const [linkedPhone, setLinkedPhone] = useState<string | null>(null);
  const [vapiConsent, setVapiConsent] = useState(false);

  // Action-level busy lock so buttons show spinners and prevent double submits
  const [busyKey, setBusyKey] = useState<string | null>(null);

  // Modals (no window.prompt)
  const [dcModal, setDcModal] = useState<DeliveryRecord | null>(null);
  const [dcQty, setDcQty] = useState(0);
  const [dcReason, setDcReason] = useState("");

  const [repModal, setRepModal] = useState<DeliveryRecord | null>(null);
  const [repName, setRepName] = useState("");

  const [failModal, setFailModal] = useState<DeliveryRecord | null>(null);
  const [failReason, setFailReason] = useState("");

  const [returnModal, setReturnModal] = useState<DeliveryRecord | null>(null);
  const [returnReason, setReturnReason] = useState("");

  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  function normalizePhoneInput(raw: string): string {
    const trimmed = raw.trim().replace(/[\s()-]/g, "");
    if (!trimmed) return "";
    if (trimmed.startsWith("+")) return trimmed;
    const digitsOnly = trimmed.replace(/^0+/, "");
    return `+91${digitsOnly}`;
  }

  async function syncProfileStatus() {
    try {
      const profile = await api.getMyAuthProfile(user.idToken);
      const status =
        profile.whatsapp_link_status ||
        (profile.whatsapp_verified ? "CONNECTED" : "UNLINKED");
      setWaLinkStatus(status);
      const knownPhone =
        profile.whatsapp_number ||
        profile.pending_whatsapp_number ||
        profile.phone_number ||
        null;
      setLinkedPhone(profile.whatsapp_verified ? profile.whatsapp_number || knownPhone : knownPhone);
      if (knownPhone && !phoneDigits) {
        setPhoneDigits(knownPhone.startsWith("+91") ? knownPhone.slice(3) : knownPhone);
      }
    } catch {
      // Local dev mode or transient profile lookup errors should not block deliveries
    }
  }

  async function loadDeliveries() {
    setBusyKey("refresh");
    setErr(null);
    try {
      const [res] = await Promise.all([api.listMyDeliveries(user.idToken), syncProfileStatus()]);
      setDeliveries(res.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load deliveries.");
    } finally {
      setBusyKey(null);
    }
  }

  useEffect(() => {
    loadDeliveries();
  }, [user.idToken]);

  async function handleTransition(deliveryId: string, status: string, file?: File | null, reason?: string) {
    setBusyKey(`deliv:${deliveryId}:${status}`);
    setErr(null);
    setMsg(null);
    try {
      let proofKeys: string[] | undefined;
      if (file) {
        const { upload_url, s3_key } = await api.getDeliveryProofUrl(user.idToken, deliveryId, file.type);
        await api.uploadFileToS3(upload_url, file);
        proofKeys = [s3_key];
      }
      await api.transitionDelivery(user.idToken, deliveryId, status, {
        ...(proofKeys ? { proof_s3_keys: proofKeys } : {}),
        ...(reason ? { reason } : {}),
      });
      setMsg(`Delivery ${deliveryId} moved to ${status}.`);
      await loadDeliveries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Status update failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitDemandChange(e: React.FormEvent) {
    e.preventDefault();
    if (!dcModal) return;
    setBusyKey("modal:dc");
    setErr(null);
    try {
      await api.reportDemandChange(user.idToken, dcModal.delivery_id, Number(dcQty), dcReason);
      setMsg(`Demand change reported for ${dcModal.delivery_id} (awaiting NGO coordinator approval).`);
      setDcModal(null);
      setDcReason("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to report demand change.");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitRepConfirm(e: React.FormEvent) {
    e.preventDefault();
    if (!repModal) return;
    setBusyKey("modal:rep");
    setErr(null);
    try {
      await api.staffConfirmReceipt(user.idToken, repModal.delivery_id, "SHELTER_REP", repName);
      setMsg(`Shelter representative confirmation recorded for ${repModal.delivery_id}.`);
      setRepModal(null);
      setRepName("");
      await loadDeliveries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Confirmation failed.");
    } finally {
      setBusyKey(null);
    }
  }

  async function submitInitiateReturn(e: React.FormEvent) {
    e.preventDefault();
    if (!returnModal) return;
    setBusyKey("modal:return");
    setErr(null);
    try {
      await api.returnDelivery(user.idToken, returnModal.delivery_id, "INITIATE", returnReason);
      setMsg(`Return initiated for ${returnModal.delivery_id} (awaiting warehouse physical verification).`);
      setReturnModal(null);
      setReturnReason("");
      await loadDeliveries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to initiate return.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleConnectWhatsApp(e: React.FormEvent) {
    e.preventDefault();
    const e164 = normalizePhoneInput(phoneDigits);
    if (!e164) {
      setErr("Enter your WhatsApp phone number.");
      return;
    }
    setBusyKey("wa:connect");
    setErr(null);
    setMsg(null);
    try {
      const res = await api.startWhatsappConnect(user.idToken, e164);
      setWaLinkStatus("PENDING");
      setLinkedPhone(res.phone_number);
      setMsg(
        res.delivery_mode === "LIVE"
          ? `Interactive confirmation sent to ${res.phone_number}. Tap "Confirm & Link" in WhatsApp, then click Check Status.`
          : `${res.message} (Mode: ${res.delivery_mode})`
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to initiate WhatsApp connection.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleCheckWhatsAppStatus() {
    setBusyKey("wa:status");
    setErr(null);
    try {
      await syncProfileStatus();
    } finally {
      setBusyKey(null);
    }
  }

  async function handleTriggerVapi() {
    if (waLinkStatus !== "CONNECTED") {
      setErr("Please link and verify your WhatsApp phone number before requesting an AI call.");
      return;
    }
    if (!vapiConsent) {
      setErr("Please confirm explicit consent before initiating an AI phone call.");
      return;
    }
    setBusyKey("vapi:call");
    setErr(null);
    setMsg(null);
    try {
      const res = await api.triggerVapiCall(user.idToken, "auto", true);
      setMsg(
        res.called
          ? "AI Phone Assistant call initiated (Auto Hindi ↔ English Voice)."
          : res.message || `Vapi status: ${res.mode}`
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to request Vapi call.");
    } finally {
      setBusyKey(null);
    }
  }

  const cardCls =
    "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
  const labelCls =
    "block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300";
  const inputCls =
    "w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white";

  return (
    <div className="space-y-6">
      <div className={`${cardCls} flex flex-wrap items-center justify-between gap-3`}>
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white">
            Volunteer Field Workspace
          </h1>
          <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
            Manage assigned deliveries, upload proof, and register offline beneficiary requests.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setShowAssistedForm((v) => !v)}
            className="rounded-xl bg-sky-700 px-3.5 py-2 text-xs font-bold text-white hover:bg-sky-800"
          >
            {showAssistedForm ? "Back to Deliveries" : "Register Offline Beneficiary Request"}
          </button>
          <button
            onClick={loadDeliveries}
            disabled={busyKey !== null}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busyKey === "refresh" ? "animate-spin" : ""}`} />
            {busyKey === "refresh" ? "Refreshing..." : "Refresh"}
          </button>
        </div>
      </div>

      {err && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
          {err}
        </div>
      )}
      {msg && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
          {msg}
        </div>
      )}

      {showAssistedForm ? (
        <PublicRequestPage />
      ) : (
        <>
          <div className="space-y-3">
            {deliveries.length === 0 ? (
              <div className={`${cardCls} text-sm text-slate-500 dark:text-slate-400`}>
                No deliveries currently assigned to you.
              </div>
            ) : (
              deliveries.map((d) => {
                const pickBusy = busyKey === `deliv:${d.delivery_id}:PICKED_UP`;
                const transitBusy = busyKey === `deliv:${d.delivery_id}:OUT_FOR_DELIVERY`;
                const deliveredBusy = busyKey === `deliv:${d.delivery_id}:DELIVERED`;
                return (
                  <div key={d.delivery_id} className={`${cardCls} space-y-2.5`}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Truck className="h-4 w-4 text-sky-600 dark:text-sky-400" />
                        <span className="font-extrabold text-slate-900 dark:text-white">
                          {d.delivery_id}
                        </span>
                        <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                          {d.status}
                        </span>
                      </div>
                      <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                        Recipient Confirmation: {d.recipient_confirmation_status}
                      </span>
                    </div>
                    <div className="text-sm text-slate-800 dark:text-slate-200">
                      <strong>
                        {d.quantity} {d.category}
                      </strong>{" "}
                      · Drop-off: {d.dropoff_location}{" "}
                      {d.dropoff_landmark ? `(${d.dropoff_landmark})` : ""}
                    </div>
                    <div className="text-xs text-slate-600 dark:text-slate-400">
                      Pickup: {d.pickup_instructions}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      {d.status === "ASSIGNED" && (
                        <button
                          disabled={busyKey !== null}
                          onClick={() => handleTransition(d.delivery_id, "PICKED_UP")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-sky-800 disabled:opacity-50"
                        >
                          {pickBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          {pickBusy ? "Updating..." : "Mark Picked Up"}
                        </button>
                      )}
                      {d.status === "PICKED_UP" && (
                        <button
                          disabled={busyKey !== null}
                          onClick={() => handleTransition(d.delivery_id, "OUT_FOR_DELIVERY")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-700 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-indigo-800 disabled:opacity-50"
                        >
                          {transitBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          {transitBusy ? "Updating..." : "Start Delivery (Out for Delivery)"}
                        </button>
                      )}
                      {d.status === "OUT_FOR_DELIVERY" && (
                        <label
                          className={`inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 ${
                            busyKey !== null ? "pointer-events-none opacity-50" : "cursor-pointer"
                          }`}
                        >
                          {deliveredBusy ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Upload className="h-3.5 w-3.5" />
                          )}
                          <span>{deliveredBusy ? "Submitting Proof..." : "Mark Delivered (Optional Proof)"}</span>
                          <input
                            type="file"
                            accept="image/jpeg,image/png,image/webp"
                            disabled={busyKey !== null}
                            className="hidden"
                            onChange={(e) => handleTransition(d.delivery_id, "DELIVERED", e.target.files?.[0])}
                          />
                        </label>
                      )}
                      {d.status === "OUT_FOR_DELIVERY" && (
                        <button
                          disabled={busyKey !== null}
                          onClick={() => {
                            setFailReason("");
                            setFailModal(d);
                          }}
                          className="rounded-lg border border-rose-300 px-3 py-1.5 text-xs font-semibold text-rose-700 disabled:opacity-50 dark:border-rose-800 dark:text-rose-400"
                        >
                          Report Issue / Failed
                        </button>
                      )}
                      {d.status === "DELIVERED" && d.recipient_confirmation_status === "UNCONFIRMED" && (
                        <button
                          disabled={busyKey !== null}
                          onClick={() => {
                            setRepName("");
                            setRepModal(d);
                          }}
                          className="rounded-lg bg-emerald-700 px-3.5 py-1.5 text-xs font-bold text-white disabled:opacity-50"
                        >
                          Record Shelter Rep Confirmation
                        </button>
                      )}
                      {["ASSIGNED", "PICKED_UP", "OUT_FOR_DELIVERY"].includes(d.status) && (
                        <button
                          disabled={busyKey !== null}
                          onClick={() => {
                            setDcQty(Math.max(0, d.quantity - 5));
                            setDcReason("");
                            setDcModal(d);
                          }}
                          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
                        >
                          Report Demand Change
                        </button>
                      )}
                      {["PICKED_UP", "OUT_FOR_DELIVERY"].includes(d.status) && (
                        <button
                          disabled={busyKey !== null}
                          onClick={() => {
                            setReturnReason("");
                            setReturnModal(d);
                          }}
                          className="rounded-lg border border-amber-300 px-3 py-1.5 text-xs font-semibold text-amber-800 disabled:opacity-50 dark:border-amber-800 dark:text-amber-300"
                        >
                          Initiate Return
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>

          {/* PartVision-style Field Comms Cards: Interactive WhatsApp Linking + Auto-Language Vapi Voice */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <form onSubmit={handleConnectWhatsApp} className={`${cardCls} space-y-4`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-400">
                    <MessageSquare className="h-4 w-4" />
                  </span>
                  <div>
                    <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
                      Interactive WhatsApp Link
                    </h2>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      Zero-OTP interactive confirmation via Meta Cloud API
                    </p>
                  </div>
                </div>
                {waLinkStatus === "CONNECTED" ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                    <CheckCircle2 className="h-3 w-3" /> Connected
                  </span>
                ) : waLinkStatus === "PENDING" ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-1 text-[11px] font-bold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                    <Clock className="h-3 w-3" /> Pending Connection
                  </span>
                ) : (
                  <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    Not Linked
                  </span>
                )}
              </div>

              <div>
                <label className={labelCls}>WhatsApp Mobile Number</label>
                <div className="mt-1.5 flex overflow-hidden rounded-xl border border-slate-300 bg-white focus-within:border-sky-600 dark:border-slate-700 dark:bg-slate-950">
                  <span className="inline-flex items-center border-r border-slate-200 bg-slate-50 px-3 text-xs font-bold text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
                    +91
                  </span>
                  <input
                    type="tel"
                    required
                    value={phoneDigits}
                    onChange={(e) => setPhoneDigits(e.target.value)}
                    placeholder="9876543210 (or full +E.164)"
                    className="w-full bg-transparent px-3 py-2.5 text-sm text-slate-900 focus:outline-none dark:text-white"
                  />
                </div>
                <p className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                  {waLinkStatus === "CONNECTED" && linkedPhone
                    ? `Verified number: ${linkedPhone}. Tap menu buttons in WhatsApp for tasks, details, or AI calls.`
                    : waLinkStatus === "PENDING"
                    ? "Open WhatsApp and tap Confirm & Link on the WinterConnect message to activate."
                    : "We'll send an interactive button prompt directly to your WhatsApp—no OTP typing required."}
                </p>
              </div>

              <div className="flex flex-wrap gap-2">
                <button
                  type="submit"
                  disabled={busyKey !== null}
                  className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-bold uppercase tracking-wider text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  {busyKey === "wa:connect" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {busyKey === "wa:connect" ? "Sending Link..." : "Connect WhatsApp"}
                </button>
                {waLinkStatus === "PENDING" && (
                  <button
                    type="button"
                    disabled={busyKey !== null}
                    onClick={handleCheckWhatsAppStatus}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 px-3.5 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${busyKey === "wa:status" ? "animate-spin" : ""}`} />
                    Check Status
                  </button>
                )}
              </div>
            </form>

            <div className={`${cardCls} flex flex-col justify-between space-y-4`}>
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-sky-50 text-sky-700 dark:bg-sky-950/60 dark:text-sky-400">
                      <PhoneCall className="h-4 w-4" />
                    </span>
                    <div>
                      <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
                        Vapi AI Phone Assistant
                      </h2>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        Strictly read-only voice briefings on your verified line
                      </p>
                    </div>
                  </div>
                  <span className="inline-flex items-center gap-1 rounded-full bg-sky-100 px-2.5 py-1 text-[11px] font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                    <Sparkles className="h-3 w-3" /> Auto Hindi ↔ English Voice
                  </span>
                </div>

                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs dark:border-slate-800 dark:bg-slate-950">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Verified Call Destination
                  </div>
                  <div className="mt-0.5 font-semibold text-slate-900 dark:text-white">
                    {waLinkStatus === "CONNECTED" && linkedPhone
                      ? linkedPhone
                      : "Verify your WhatsApp number first"}
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                    Speak naturally in English, Hindi, or Hinglish—Vapi switches languages automatically mid-call.
                  </p>
                </div>

                <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-xs text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={vapiConsent}
                    onChange={(e) => setVapiConsent(e.target.checked)}
                    className="mt-0.5 h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                  />
                  <span>
                    I explicitly consent to receive an automated read-only AI voice call on my verified phone number.
                  </span>
                </label>
              </div>

              <button
                type="button"
                disabled={busyKey !== null || waLinkStatus !== "CONNECTED" || !vapiConsent}
                onClick={handleTriggerVapi}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-sky-700 px-4 py-2.5 text-xs font-bold uppercase tracking-wider text-white hover:bg-sky-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
              >
                {busyKey === "vapi:call" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <PhoneCall className="h-3.5 w-3.5" />
                )}
                {busyKey === "vapi:call" ? "Initiating AI Call..." : "Request AI Call"}
              </button>
            </div>
          </div>
        </>
      )}

      <Modal
        open={Boolean(dcModal)}
        title={`Report Shelter Demand Change — ${dcModal?.delivery_id || ""}`}
        subtitle="NGO coordinator approval is required before any allocation or stock change."
        onClose={() => setDcModal(null)}
      >
        <form onSubmit={submitDemandChange} className="space-y-3">
          <input
            type="number"
            min={0}
            required
            value={dcQty}
            onChange={(e) => setDcQty(Number(e.target.value))}
            placeholder="Updated Required Quantity"
            className={inputCls}
          />
          <textarea
            rows={2}
            required
            value={dcReason}
            onChange={(e) => setDcReason(e.target.value)}
            placeholder="Reason for change..."
            className={inputCls}
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDcModal(null)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyKey === "modal:dc"}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50"
            >
              {busyKey === "modal:dc" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:dc" ? "Submitting..." : "Submit Report"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(repModal)}
        title={`Shelter Representative Confirmation — ${repModal?.delivery_id || ""}`}
        subtitle="Record the name of the shelter representative receiving the supplies."
        onClose={() => setRepModal(null)}
      >
        <form onSubmit={submitRepConfirm} className="space-y-3">
          <input
            type="text"
            required
            value={repName}
            onChange={(e) => setRepName(e.target.value)}
            placeholder="Shelter Representative Name"
            className={inputCls}
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setRepModal(null)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyKey === "modal:rep"}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50"
            >
              {busyKey === "modal:rep" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:rep" ? "Recording..." : "Record Confirmation"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(failModal)}
        title={`Report Delivery Issue — ${failModal?.delivery_id || ""}`}
        subtitle="Stock will be moved to Return Pending until verified back at the warehouse."
        onClose={() => setFailModal(null)}
      >
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (failModal) {
              const targetId = failModal.delivery_id;
              await handleTransition(targetId, "DELIVERY_FAILED", null, failReason);
              setFailModal(null);
            }
          }}
          className="space-y-3"
        >
          <textarea
            rows={2}
            required
            value={failReason}
            onChange={(e) => setFailReason(e.target.value)}
            placeholder="Describe the delivery issue..."
            className={inputCls}
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setFailModal(null)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyKey !== null}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50"
            >
              {busyKey?.endsWith(":DELIVERY_FAILED") && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey?.endsWith(":DELIVERY_FAILED") ? "Reporting..." : "Mark Delivery Failed"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(returnModal)}
        title={`Initiate Stock Return — ${returnModal?.delivery_id || ""}`}
        subtitle="Moves stock to Return Pending until the NGO coordinator confirms physical receipt at the warehouse."
        onClose={() => setReturnModal(null)}
      >
        <form onSubmit={submitInitiateReturn} className="space-y-3">
          <textarea
            rows={2}
            required
            value={returnReason}
            onChange={(e) => setReturnReason(e.target.value)}
            placeholder="Reason for returning stock..."
            className={inputCls}
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setReturnModal(null)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={busyKey === "modal:return"}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-1.5 text-xs font-bold text-white disabled:opacity-50"
            >
              {busyKey === "modal:return" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "modal:return" ? "Initiating..." : "Initiate Return"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
