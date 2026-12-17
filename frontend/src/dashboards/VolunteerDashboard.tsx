import React, { useEffect, useState } from "react";
import { MessageSquare, PhoneCall, RefreshCw, Truck, Upload } from "lucide-react";
import { Modal } from "../components/Modal";
import { PublicRequestPage } from "../pages/PublicRequestPage";
import { api } from "../services/api";
import type { AuthUser } from "../services/auth";
import type { DeliveryRecord } from "../types/api";

export function VolunteerDashboard({ user }: { user: AuthUser }) {
  const [deliveries, setDeliveries] = useState<DeliveryRecord[]>([]);
  const [showAssistedForm, setShowAssistedForm] = useState(false);

  const [waPhone, setWaPhone] = useState("+91");
  const [waOtp, setWaOtp] = useState("");
  const [waStep, setWaStep] = useState<"idle" | "otp">("idle");
  const [vapiLang, setVapiLang] = useState<"en" | "hi" | "hinglish">("hinglish");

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

  async function loadDeliveries() {
    setErr(null);
    try {
      const res = await api.listMyDeliveries(user.idToken);
      setDeliveries(res.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load deliveries.");
    }
  }

  useEffect(() => {
    loadDeliveries();
  }, [user.idToken]);

  async function handleTransition(deliveryId: string, status: string, file?: File | null, reason?: string) {
    setErr(null);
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
    }
  }

  async function submitDemandChange(e: React.FormEvent) {
    e.preventDefault();
    if (!dcModal) return;
    setErr(null);
    try {
      await api.reportDemandChange(user.idToken, dcModal.delivery_id, Number(dcQty), dcReason);
      setMsg(`Demand change reported for ${dcModal.delivery_id} (awaiting NGO coordinator approval).`);
      setDcModal(null);
      setDcReason("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to report demand change.");
    }
  }

  async function submitRepConfirm(e: React.FormEvent) {
    e.preventDefault();
    if (!repModal) return;
    setErr(null);
    try {
      await api.staffConfirmReceipt(user.idToken, repModal.delivery_id, "SHELTER_REP", repName);
      setMsg(`Shelter representative confirmation recorded for ${repModal.delivery_id}.`);
      setRepModal(null);
      setRepName("");
      await loadDeliveries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Confirmation failed.");
    }
  }

  async function submitInitiateReturn(e: React.FormEvent) {
    e.preventDefault();
    if (!returnModal) return;
    setErr(null);
    try {
      await api.returnDelivery(user.idToken, returnModal.delivery_id, "INITIATE", returnReason);
      setMsg(`Return initiated for ${returnModal.delivery_id} (awaiting warehouse physical verification).`);
      setReturnModal(null);
      setReturnReason("");
      await loadDeliveries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to initiate return.");
    }
  }

  async function handleStartWhatsApp() {
    setErr(null);
    try {
      const res = await api.startWhatsappConnect(user.idToken, waPhone);
      setWaStep("otp");
      setMsg(res.dev_otp ? `OTP issued (${res.delivery_mode}). Verification Code: ${res.dev_otp}` : "OTP sent to your WhatsApp.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to start WhatsApp verification.");
    }
  }

  async function handleVerifyWhatsApp() {
    setErr(null);
    try {
      const res = await api.verifyWhatsappConnect(user.idToken, waOtp);
      setWaStep("idle");
      setMsg(`WhatsApp verified: ${res.whatsapp_number}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "OTP verification failed.");
    }
  }

  async function handleTriggerVapi() {
    setErr(null);
    try {
      const res = await api.triggerVapiCall(user.idToken, vapiLang);
      setMsg(res.called ? `AI Phone Assistant call initiated (${res.mode}).` : res.message || `Vapi status: ${res.mode}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to request Vapi call.");
    }
  }

  const cardCls = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
  const inputCls = "w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white";

  return (
    <div className="space-y-6">
      <div className={`${cardCls} flex flex-wrap items-center justify-between gap-3`}>
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white">Volunteer Field Workspace</h1>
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
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-300"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">{err}</div>}
      {msg && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">{msg}</div>}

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
              deliveries.map((d) => (
                <div key={d.delivery_id} className={`${cardCls} space-y-2.5`}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Truck className="h-4 w-4 text-sky-600 dark:text-sky-400" />
                      <span className="font-extrabold text-slate-900 dark:text-white">{d.delivery_id}</span>
                      <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
                        {d.status}
                      </span>
                    </div>
                    <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
                      Recipient Confirmation: {d.recipient_confirmation_status}
                    </span>
                  </div>
                  <div className="text-sm text-slate-800 dark:text-slate-200">
                    <strong>{d.quantity} {d.category}</strong> · Drop-off: {d.dropoff_location}{" "}
                    {d.dropoff_landmark ? `(${d.dropoff_landmark})` : ""}
                  </div>
                  <div className="text-xs text-slate-600 dark:text-slate-400">Pickup: {d.pickup_instructions}</div>

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {d.status === "ASSIGNED" && (
                      <button onClick={() => handleTransition(d.delivery_id, "PICKED_UP")} className="rounded-lg bg-sky-700 px-3.5 py-1.5 text-xs font-bold text-white">
                        Mark Picked Up
                      </button>
                    )}
                    {d.status === "PICKED_UP" && (
                      <button onClick={() => handleTransition(d.delivery_id, "OUT_FOR_DELIVERY")} className="rounded-lg bg-indigo-700 px-3.5 py-1.5 text-xs font-bold text-white">
                        Start Delivery (Out for Delivery)
                      </button>
                    )}
                    {d.status === "OUT_FOR_DELIVERY" && (
                      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-emerald-700">
                        <Upload className="h-3.5 w-3.5" />
                        <span>Mark Delivered (Optional Proof)</span>
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          className="hidden"
                          onChange={(e) => handleTransition(d.delivery_id, "DELIVERED", e.target.files?.[0])}
                        />
                      </label>
                    )}
                    {d.status === "OUT_FOR_DELIVERY" && (
                      <button
                        onClick={() => {
                          setFailReason("");
                          setFailModal(d);
                        }}
                        className="rounded-lg border border-rose-300 px-3 py-1.5 text-xs font-semibold text-rose-700 dark:border-rose-800 dark:text-rose-400"
                      >
                        Report Issue / Failed
                      </button>
                    )}
                    {d.status === "DELIVERED" && d.recipient_confirmation_status === "UNCONFIRMED" && (
                      <button
                        onClick={() => {
                          setRepName("");
                          setRepModal(d);
                        }}
                        className="rounded-lg bg-emerald-700 px-3.5 py-1.5 text-xs font-bold text-white"
                      >
                        Record Shelter Rep Confirmation
                      </button>
                    )}
                    {["ASSIGNED", "PICKED_UP", "OUT_FOR_DELIVERY"].includes(d.status) && (
                      <button
                        onClick={() => {
                          setDcQty(Math.max(0, d.quantity - 5));
                          setDcReason("");
                          setDcModal(d);
                        }}
                        className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:border-slate-700 dark:text-slate-300"
                      >
                        Report Demand Change
                      </button>
                    )}
                    {["PICKED_UP", "OUT_FOR_DELIVERY"].includes(d.status) && (
                      <button
                        onClick={() => {
                          setReturnReason("");
                          setReturnModal(d);
                        }}
                        className="rounded-lg border border-amber-300 px-3 py-1.5 text-xs font-semibold text-amber-800 dark:border-amber-800 dark:text-amber-300"
                      >
                        Initiate Return
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className={`${cardCls} space-y-3`}>
              <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
                <MessageSquare className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                Connect Verified WhatsApp
              </div>
              <div className="flex gap-2">
                <input value={waPhone} onChange={(e) => setWaPhone(e.target.value)} placeholder="+919876543210" className={inputCls} />
                <button onClick={handleStartWhatsApp} className="shrink-0 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white">
                  Send OTP
                </button>
              </div>
              {waStep === "otp" && (
                <div className="flex gap-2">
                  <input value={waOtp} onChange={(e) => setWaOtp(e.target.value)} placeholder="6-digit OTP" className={inputCls} />
                  <button onClick={handleVerifyWhatsApp} className="shrink-0 rounded-xl bg-sky-700 px-3.5 py-2 text-xs font-bold text-white">
                    Verify OTP
                  </button>
                </div>
              )}
            </div>

            <div className={`${cardCls} space-y-3`}>
              <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
                <PhoneCall className="h-4 w-4 text-sky-700 dark:text-sky-400" />
                Vapi AI Phone Assistant (Read-Only)
              </div>
              <div className="flex gap-2">
                <select value={vapiLang} onChange={(e) => setVapiLang(e.target.value as "en" | "hi" | "hinglish")} className={inputCls}>
                  <option value="en">English</option>
                  <option value="hi">Hindi</option>
                  <option value="hinglish">Hinglish</option>
                </select>
                <button onClick={handleTriggerVapi} className="shrink-0 rounded-xl bg-sky-700 px-4 py-2 text-xs font-bold text-white">
                  Request AI Call
                </button>
              </div>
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
          <input type="number" min={0} required value={dcQty} onChange={(e) => setDcQty(Number(e.target.value))} placeholder="Updated Required Quantity" className={inputCls} />
          <textarea rows={2} required value={dcReason} onChange={(e) => setDcReason(e.target.value)} placeholder="Reason for change..." className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setDcModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" className="rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-bold text-white">Submit Report</button>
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
          <input type="text" required value={repName} onChange={(e) => setRepName(e.target.value)} placeholder="Shelter Representative Name" className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setRepModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" className="rounded-lg bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white">Record Confirmation</button>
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
          onSubmit={(e) => {
            e.preventDefault();
            if (failModal) {
              handleTransition(failModal.delivery_id, "DELIVERY_FAILED", null, failReason);
              setFailModal(null);
            }
          }}
          className="space-y-3"
        >
          <textarea rows={2} required value={failReason} onChange={(e) => setFailReason(e.target.value)} placeholder="Describe the delivery issue..." className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setFailModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" className="rounded-lg bg-rose-600 px-4 py-1.5 text-xs font-bold text-white">Mark Delivery Failed</button>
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
          <textarea rows={2} required value={returnReason} onChange={(e) => setReturnReason(e.target.value)} placeholder="Reason for returning stock..." className={inputCls} />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setReturnModal(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold dark:border-slate-700 dark:text-slate-300">Cancel</button>
            <button type="submit" className="rounded-lg bg-amber-600 px-4 py-1.5 text-xs font-bold text-white">Initiate Return</button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
