import { useEffect, useState } from "react";
import { MessageSquare, PhoneCall, RefreshCw, Truck, Upload } from "lucide-react";
import { api } from "../services/api";
import type { AuthUser } from "../services/auth";
import type { DeliveryRecord } from "../types/api";
import { PublicRequestPage } from "../pages/PublicRequestPage";

export function VolunteerDashboard({ user }: { user: AuthUser }) {
  const [deliveries, setDeliveries] = useState<DeliveryRecord[]>([]);
  const [showAssistedForm, setShowAssistedForm] = useState(false);

  const [waPhone, setWaPhone] = useState("+91");
  const [waOtp, setWaOtp] = useState("");
  const [waStep, setWaStep] = useState<"idle" | "otp">("idle");
  const [vapiLang, setVapiLang] = useState<"en" | "hi" | "hinglish">("hinglish");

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

  async function handleTransition(deliveryId: string, status: string, file?: File | null) {
    setErr(null);
    try {
      let proofKeys: string[] | undefined;
      if (file) {
        const { upload_url, s3_key } = await api.getDeliveryProofUrl(user.idToken, deliveryId, file.type);
        await api.uploadFileToS3(upload_url, file);
        proofKeys = [s3_key];
      }
      await api.transitionDelivery(user.idToken, deliveryId, status, proofKeys ? { proof_s3_keys: proofKeys } : undefined);
      setMsg(`Delivery ${deliveryId} moved to ${status}.`);
      await loadDeliveries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Status update failed.");
    }
  }

  async function handleDemandChange(deliveryId: string) {
    const qtyStr = window.prompt("Updated shelter required quantity:");
    if (qtyStr === null) return;
    const reason = window.prompt("Reason for requirement change:");
    if (!reason) return;
    try {
      await api.reportDemandChange(user.idToken, deliveryId, Number(qtyStr), reason);
      setMsg(`Demand change reported for ${deliveryId} (awaiting NGO coordinator approval).`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to report demand change.");
    }
  }

  async function handleStartWhatsApp() {
    setErr(null);
    try {
      const res = await api.startWhatsappConnect(user.idToken, waPhone);
      setWaStep("otp");
      setMsg(res.dev_otp ? `OTP issued (${res.delivery_mode}). Dev OTP: ${res.dev_otp}` : "OTP sent to your WhatsApp.");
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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Volunteer Field Workspace</h1>
          <p className="text-xs text-slate-500">Manage assigned deliveries, upload proof, and register offline requests.</p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setShowAssistedForm((v) => !v)}
            className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-800"
          >
            {showAssistedForm ? "Back to Deliveries" : "Register Offline Beneficiary Request"}
          </button>
          <button
            onClick={loadDeliveries}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {err && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{err}</div>}
      {msg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{msg}</div>}

      {showAssistedForm ? (
        <PublicRequestPage />
      ) : (
        <>
          <div className="space-y-3">
            {deliveries.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
                No deliveries currently assigned to you.
              </div>
            ) : (
              deliveries.map((d) => (
                <div key={d.delivery_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Truck className="h-4 w-4 text-sky-700" />
                      <span className="font-bold text-slate-900">{d.delivery_id}</span>
                      <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-semibold text-sky-800">{d.status}</span>
                    </div>
                    <span className="text-xs text-slate-500">Recipient Confirmation: {d.recipient_confirmation_status}</span>
                  </div>
                  <div className="text-sm text-slate-800">
                    <strong>{d.quantity} {d.category}</strong> · Drop-off: {d.dropoff_location} {d.dropoff_landmark ? `(${d.dropoff_landmark})` : ""}
                  </div>
                  <div className="text-xs text-slate-600">Pickup: {d.pickup_instructions}</div>

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {d.status === "ASSIGNED" && (
                      <button onClick={() => handleTransition(d.delivery_id, "PICKED_UP")} className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white">
                        Mark Picked Up
                      </button>
                    )}
                    {d.status === "PICKED_UP" && (
                      <button onClick={() => handleTransition(d.delivery_id, "OUT_FOR_DELIVERY")} className="rounded-lg bg-indigo-700 px-3 py-1.5 text-xs font-semibold text-white">
                        Start Delivery (Out for Delivery)
                      </button>
                    )}
                    {d.status === "OUT_FOR_DELIVERY" && (
                      <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700">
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
                      <button onClick={() => handleTransition(d.delivery_id, "DELIVERY_FAILED")} className="rounded-lg border border-rose-300 px-3 py-1.5 text-xs font-medium text-rose-700">
                        Report Issue / Failed
                      </button>
                    )}
                    {d.status === "DELIVERED" && d.recipient_confirmation_status === "UNCONFIRMED" && (
                      <button
                        onClick={() => {
                          const rep = window.prompt("Shelter representative name:");
                          if (rep) api.staffConfirmReceipt(user.idToken, d.delivery_id, "SHELTER_REP", rep).then(loadDeliveries);
                        }}
                        className="rounded-lg bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white"
                      >
                        Record Shelter Rep Confirmation
                      </button>
                    )}
                    {["ASSIGNED", "PICKED_UP", "OUT_FOR_DELIVERY"].includes(d.status) && (
                      <button onClick={() => handleDemandChange(d.delivery_id)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700">
                        Report Demand Change
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex items-center gap-2 font-bold text-slate-900">
                <MessageSquare className="h-4 w-4 text-emerald-600" />
                Connect Verified WhatsApp
              </div>
              <div className="flex gap-2">
                <input value={waPhone} onChange={(e) => setWaPhone(e.target.value)} placeholder="+919876543210" className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
                <button onClick={handleStartWhatsApp} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white">Send OTP</button>
              </div>
              {waStep === "otp" && (
                <div className="flex gap-2">
                  <input value={waOtp} onChange={(e) => setWaOtp(e.target.value)} placeholder="6-digit OTP" className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
                  <button onClick={handleVerifyWhatsApp} className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white">Verify OTP</button>
                </div>
              )}
            </div>

            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex items-center gap-2 font-bold text-slate-900">
                <PhoneCall className="h-4 w-4 text-sky-700" />
                Vapi AI Phone Assistant (Read-Only)
              </div>
              <div className="flex gap-2">
                <select value={vapiLang} onChange={(e) => setVapiLang(e.target.value as "en" | "hi" | "hinglish")} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
                  <option value="en">English</option>
                  <option value="hi">Hindi</option>
                  <option value="hinglish">Hinglish</option>
                </select>
                <button onClick={handleTriggerVapi} className="rounded-lg bg-sky-700 px-4 py-1.5 text-xs font-semibold text-white">
                  Request Outbound AI Call
                </button>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
