import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Loader2,
  MessageSquare,
  PhoneCall,
  RefreshCw,
  ShieldCheck,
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

  // PartVision-style unified Volunteer Communication state (10-digit local or full +E.164)
  const [phoneDigits, setPhoneDigits] = useState("");
  const [waLinkStatus, setWaLinkStatus] = useState<"NOT_LINKED" | "PENDING" | "CONNECTED">("NOT_LINKED");
  const [waLinkedPhone, setWaLinkedPhone] = useState<string | null>(null);
  const [commsStatus, setCommsStatus] = useState<
    "IDLE" | "WA_SENDING" | "WA_SENT" | "WA_FAILED" | "VAPI_CALLING" | "VAPI_SUCCESS" | "VAPI_FAILED"
  >("IDLE");
  const [commsDetail, setCommsDetail] = useState<string | null>(null);
  const [commsMeta, setCommsMeta] = useState<string | null>(null);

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

  function isValidPhoneInput(raw: string): boolean {
    const e164 = normalizePhoneInput(raw);
    return /^\+[1-9]\d{7,14}$/.test(e164);
  }

  async function syncProfileStatus() {
    try {
      const profile = await api.getMyAuthProfile(user.idToken);
      const rawStatus = profile.whatsapp_link_status;
      if (profile.whatsapp_verified || rawStatus === "CONNECTED") {
        setWaLinkStatus("CONNECTED");
      } else if (rawStatus === "PENDING") {
        setWaLinkStatus("PENDING");
      } else {
        setWaLinkStatus("NOT_LINKED");
      }
      const knownPhone =
        profile.whatsapp_number ||
        profile.pending_whatsapp_number ||
        profile.phone_number ||
        null;
      setWaLinkedPhone(knownPhone);
      if (knownPhone) {
        const localDigits = knownPhone.startsWith("+91") ? knownPhone.slice(3) : knownPhone;
        setPhoneDigits((prev) => prev || localDigits);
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

  async function handleSendWhatsApp() {
    const e164 = normalizePhoneInput(phoneDigits);
    if (!isValidPhoneInput(phoneDigits)) {
      setCommsStatus("WA_FAILED");
      setCommsDetail("Enter a valid mobile number (10 digits or full +country code).");
      setCommsMeta(null);
      return;
    }
    setBusyKey("wa:send");
    setCommsStatus("WA_SENDING");
    setCommsDetail(`Sending WhatsApp interactive link to ${e164}...`);
    setCommsMeta(null);
    try {
      const res = await api.startWhatsappConnect(user.idToken, e164);
      const accepted = res.delivery_mode === "LIVE" || Boolean(res.message_sent);
      setWaLinkStatus(
        res.whatsapp_verified || res.whatsapp_link_status === "CONNECTED"
          ? "CONNECTED"
          : res.whatsapp_link_status === "PENDING"
          ? "PENDING"
          : "NOT_LINKED"
      );
      setWaLinkedPhone(res.phone_number);
      setCommsStatus("WA_SENT");
      setCommsDetail(
        accepted
          ? `Confirmation sent to ${res.phone_number}. Tap "Confirm & Link" in WhatsApp to unlock your 3-option menu.`
          : res.message || `Message request accepted (${res.delivery_mode}).`
      );
      const metaParts = [`Mode: ${res.delivery_mode}`];
      if (res.link_message_type) metaParts.push(`Format: ${res.link_message_type}`);
      if (res.expires_at) metaParts.push("Expires in 15 min");
      setCommsMeta(metaParts.join(" · "));
    } catch (e) {
      setCommsStatus("WA_FAILED");
      setCommsDetail(e instanceof Error ? e.message : "Failed to send WhatsApp message.");
      setCommsMeta(null);
    } finally {
      setBusyKey(null);
    }
  }

  async function handleRefreshLinkStatus() {
    setBusyKey("wa:status");
    try {
      await syncProfileStatus();
    } finally {
      setBusyKey(null);
    }
  }

  async function handleCallAiAssistant() {
    const e164 = normalizePhoneInput(phoneDigits);
    if (!isValidPhoneInput(phoneDigits)) {
      setCommsStatus("VAPI_FAILED");
      setCommsDetail("Enter a valid mobile number (10 digits or full +country code).");
      setCommsMeta(null);
      return;
    }
    setBusyKey("vapi:call");
    setCommsStatus("VAPI_CALLING");
    setCommsDetail(`Initiating read-only AI voice call to ${e164}...`);
    setCommsMeta(null);
    try {
      const res = await api.triggerVapiCall(user.idToken, e164, true, "auto");
      setCommsStatus("VAPI_SUCCESS");
      setCommsDetail(
        res.called
          ? `AI voice call placed to ${res.recipient_phone || e164}.`
          : res.message || `Call request submitted (${res.mode}).`
      );
      const metaParts = [`Mode: ${res.mode}`, `Language: ${(res.language || "auto").toUpperCase()}`];
      if (res.call_status) metaParts.push(`Status: ${res.call_status}`);
      if (res.call_id) metaParts.push(`Call ID: ${res.call_id}`);
      setCommsMeta(metaParts.join(" · "));
    } catch (e) {
      setCommsStatus("VAPI_FAILED");
      setCommsDetail(e instanceof Error ? e.message : "Failed to start AI call.");
      setCommsMeta(null);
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

          {/* Unified Volunteer Communication Card */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3.5 dark:border-slate-800">
              <div>
                <h2 className="text-base font-extrabold text-slate-900 dark:text-white">
                  Volunteer Communication
                </h2>
                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                  Connect your mobile line for read-only WhatsApp task lookups or an on-demand bilingual AI phone briefing.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {waLinkStatus === "CONNECTED" ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                    <CheckCircle2 className="h-3 w-3" /> WhatsApp Connected
                    {waLinkedPhone ? ` (${waLinkedPhone})` : ""}
                  </span>
                ) : waLinkStatus === "PENDING" ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-1 text-[11px] font-bold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                    <Clock className="h-3 w-3" /> Pending Link Confirmation
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    WhatsApp Not Linked
                  </span>
                )}
                <span className="inline-flex items-center gap-1 rounded-full bg-sky-100 px-2.5 py-1 text-[11px] font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                  <Sparkles className="h-3 w-3" /> Auto Hindi ↔ English Voice
                </span>
              </div>
            </div>

            {/* Phone Input */}
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className={labelCls}>Destination Mobile Number</label>
                <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                  {deliveries.length} assigned task{deliveries.length === 1 ? "" : "s"} in live briefing scope
                </span>
              </div>
              <div className="mt-1 flex overflow-hidden rounded-xl border border-slate-300 bg-white focus-within:border-sky-600 dark:border-slate-700 dark:bg-slate-950">
                <span className="inline-flex items-center border-r border-slate-200 bg-slate-50 px-3 text-xs font-bold text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
                  +91
                </span>
                <input
                  type="tel"
                  value={phoneDigits}
                  onChange={(e) => setPhoneDigits(e.target.value)}
                  placeholder="9876543210 (or full +E.164)"
                  className="w-full bg-transparent px-3 py-2 text-sm text-slate-900 focus:outline-none dark:text-white"
                />
              </div>
              <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                Enter 10 digits for India (+91) or include a full international +country code.
              </p>
            </div>

            {/* Compact Single-Block Info Strip for Both Options */}
            <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 px-3.5 py-2.5 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-950/70 dark:text-slate-300 space-y-1.5">
              <div className="flex items-start gap-2">
                <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                <span>
                  <b>WhatsApp Message:</b> Sends a zero-OTP <i>Confirm &amp; Link</i> message (15 min) that unlocks 3 read-only options: <b>View Assigned Tasks</b>, <b>Delivery Details</b>, and <b>Call AI Assistant</b>.
                </span>
              </div>
              <div className="flex items-start gap-2">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-600 dark:text-sky-400" />
                <span>
                  <b>Call AI Assistant:</b> Places a strictly read-only outbound briefing for your <b>{user.ngoId || "NGO"}</b> tasks, pickup/drop-off notes, and warehouse stock (clicking Call confirms consent).
                </span>
              </div>
            </div>

            {/* Unified Action Row (WhatsApp + Call inside the same block) */}
            <div className="flex flex-col gap-2.5 sm:flex-row">
              <button
                type="button"
                disabled={busyKey !== null || !isValidPhoneInput(phoneDigits)}
                onClick={handleSendWhatsApp}
                className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-bold uppercase tracking-wider text-white shadow-sm transition-colors hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="flex h-5 w-5 items-center justify-center rounded-md bg-white/15">
                  {busyKey === "wa:send" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <MessageSquare className="h-3.5 w-3.5" />
                  )}
                </span>
                {busyKey === "wa:send" ? "Sending link..." : "WhatsApp Message"}
              </button>

              {waLinkStatus === "PENDING" && (
                <button
                  type="button"
                  disabled={busyKey !== null}
                  onClick={handleRefreshLinkStatus}
                  className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${busyKey === "wa:status" ? "animate-spin" : ""}`} />
                  Check Status
                </button>
              )}

              <button
                type="button"
                disabled={busyKey !== null || !isValidPhoneInput(phoneDigits)}
                onClick={handleCallAiAssistant}
                className="inline-flex flex-1 items-center justify-center gap-2 rounded-xl bg-sky-700 px-4 py-2.5 text-xs font-bold uppercase tracking-wider text-white shadow-sm transition-colors hover:bg-sky-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
              >
                <span className="flex h-5 w-5 items-center justify-center rounded-md bg-white/15">
                  {busyKey === "vapi:call" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <PhoneCall className="h-3.5 w-3.5" />
                  )}
                </span>
                {busyKey === "vapi:call" ? "Calling..." : "Call AI Assistant"}
              </button>
            </div>

            {commsStatus !== "IDLE" && commsDetail && (
              <div
                className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-medium ${
                  commsStatus === "WA_FAILED" || commsStatus === "VAPI_FAILED"
                    ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/80 dark:bg-rose-950/50 dark:text-rose-300"
                    : commsStatus === "WA_SENDING" || commsStatus === "VAPI_CALLING"
                    ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/80 dark:bg-amber-950/50 dark:text-amber-300"
                    : "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/80 dark:bg-emerald-950/50 dark:text-emerald-300"
                }`}
              >
                <div className="flex items-center gap-2">
                  {commsStatus === "WA_FAILED" || commsStatus === "VAPI_FAILED" ? (
                    <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                  ) : commsStatus === "WA_SENDING" || commsStatus === "VAPI_CALLING" ? (
                    <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                  ) : (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                  )}
                  <span>{commsDetail}</span>
                </div>
                {commsMeta && (
                  <span className="rounded-md bg-white/70 px-2 py-0.5 text-[11px] font-semibold dark:bg-slate-900/60">
                    {commsMeta}
                  </span>
                )}
              </div>
            )}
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
