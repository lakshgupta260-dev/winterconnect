import React, { useState } from "react";
import { AlertCircle, CheckCircle2, HeartHandshake, Loader2, MapPin, Upload } from "lucide-react";
import { api } from "../services/api";
import { useAuth } from "../hooks/useAuth";
import type {
  AssistanceCategory,
  CreateRequestResponse,
  RequestSource,
  UrgencyLevel,
} from "../types/api";

export function PublicRequestPage() {
  const { user } = useAuth();
  const [requesterName, setRequesterName] = useState("");
  const [contactNumber, setContactNumber] = useState("");
  const [locationText, setLocationText] = useState("");
  const [landmark, setLandmark] = useState("");
  const [latInput, setLatInput] = useState("");
  const [lngInput, setLngInput] = useState("");
  const [category, setCategory] = useState<AssistanceCategory>("BLANKETS");
  const [requiredQty, setRequiredQty] = useState(10);
  const [peopleAffected, setPeopleAffected] = useState(10);
  const [urgency, setUrgency] = useState<UrgencyLevel>("HIGH");
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<CreateRequestResponse | null>(null);

  const defaultSource: RequestSource =
    user?.role === "coordinator"
      ? "NGO_ASSISTED"
      : user?.role === "volunteer"
      ? "VOLUNTEER_ASSISTED"
      : "WEBSITE";

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const imageKeys: string[] = [];
      if (file) {
        const { upload_url, s3_key } = await api.getUploadUrl(file.type);
        await api.uploadFileToS3(upload_url, file);
        imageKeys.push(s3_key);
      }

      const parsedLat = latInput.trim() ? Number(latInput.trim()) : null;
      const parsedLng = lngInput.trim() ? Number(lngInput.trim()) : null;
      if ((parsedLat === null) !== (parsedLng === null)) {
        throw new Error("Please provide both Latitude and Longitude, or leave both blank.");
      }

      const payload = {
        requester_name: requesterName.trim() || null,
        contact_number: contactNumber.trim() || null,
        location_text: locationText.trim(),
        landmark: landmark.trim() || null,
        ...(parsedLat !== null && parsedLng !== null ? { lat: parsedLat, lng: parsedLng } : {}),
        category,
        required_qty: Number(requiredQty),
        people_affected: Number(peopleAffected),
        urgency_reported: urgency,
        description: description.trim(),
        image_s3_keys: imageKeys,
        source: defaultSource,
      };

      const res = user
        ? await api.createAssistedRequest(payload, user.idToken)
        : await api.createPublicRequest(payload);
      setReceipt(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit request.");
    } finally {
      setSubmitting(false);
    }
  }

  const inputCls =
    "mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white";
  const labelCls = "block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300";

  if (receipt) {
    return (
      <div className="mx-auto max-w-2xl rounded-2xl border border-emerald-200 bg-white p-8 shadow-lg dark:border-emerald-800 dark:bg-slate-900">
        <div className="flex items-start gap-3">
          <CheckCircle2 className="mt-0.5 h-8 w-8 text-emerald-600 dark:text-emerald-400" />
          <div>
            <h2 className="text-2xl font-extrabold text-slate-900 dark:text-white">Request Registered</h2>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{receipt.message}</p>
          </div>
        </div>

        <div className="mt-6 grid grid-cols-1 gap-4 rounded-xl bg-slate-50 p-5 dark:bg-slate-800/70 sm:grid-cols-2">
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Request ID
            </div>
            <div className="mt-1 text-3xl font-extrabold text-sky-700 dark:text-sky-400">
              {receipt.request_id}
            </div>
          </div>
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Verification Tracking Code
            </div>
            <div className="mt-1 font-mono text-3xl font-extrabold text-slate-900 dark:text-white">
              {receipt.tracking_code}
            </div>
          </div>
        </div>

        {receipt.ai_analysis?.summary && (
          <div className="mt-4 rounded-xl border border-sky-200 bg-sky-50 p-4 text-sm dark:border-sky-800 dark:bg-sky-950/50">
            <div className="font-bold text-sky-900 dark:text-sky-300">
              AI Triage Summary ({receipt.ai_analysis.status} · {receipt.ai_analysis.suggested_urgency})
            </div>
            <p className="mt-1 text-sky-800 dark:text-sky-200">{receipt.ai_analysis.summary}</p>
          </div>
        )}

        <button
          onClick={() => {
            setReceipt(null);
            setDescription("");
            setLocationText("");
            setLandmark("");
            setLatInput("");
            setLngInput("");
            setFile(null);
          }}
          className="mt-6 rounded-xl bg-sky-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-sky-800"
        >
          Submit Another Request
        </button>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-7 shadow-lg dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4 border-b border-slate-100 pb-5 dark:border-slate-800">
        <div>
          <div className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-sky-700 dark:text-sky-400">
            <HeartHandshake className="h-4 w-4" />
            Accessible Intake — No Login Required
          </div>
          <h1 className="mt-1 text-2xl font-extrabold text-slate-900 dark:text-white">
            Request Winter Relief Assistance
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            Contact details are optional. Volunteers and NGO staff may register requests on behalf of anyone without internet access.
          </p>
        </div>
        {user && (
          <span className="rounded-full bg-sky-100 px-3 py-1 text-xs font-bold text-sky-800 dark:bg-sky-950 dark:text-sky-300">
            {defaultSource.replace("_", " ")}
          </span>
        )}
      </div>

      {error && (
        <div className="mb-5 flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className={labelCls}>Requester / Shelter Name (Optional)</label>
            <input
              type="text"
              value={requesterName}
              onChange={(e) => setRequesterName(e.target.value)}
              placeholder="e.g. Kashmere Gate Shelter"
              className={inputCls}
            />
          </div>
          <div>
            <label className={labelCls}>Contact Number (Optional)</label>
            <input
              type="text"
              value={contactNumber}
              onChange={(e) => setContactNumber(e.target.value)}
              placeholder="+91..."
              className={inputCls}
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className={labelCls}>Location *</label>
            <input
              type="text"
              required
              value={locationText}
              onChange={(e) => setLocationText(e.target.value)}
              placeholder="Street, shelter, or camp name"
              className={inputCls}
            />
          </div>
          <div>
            <label className={labelCls}>Landmark</label>
            <input
              type="text"
              value={landmark}
              onChange={(e) => setLandmark(e.target.value)}
              placeholder="Near metro gate, bridge, etc."
              className={inputCls}
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div>
            <label className={labelCls}>Latitude (Optional)</label>
            <input
              type="number"
              step="any"
              value={latInput}
              onChange={(e) => setLatInput(e.target.value)}
              placeholder="e.g. 28.6619"
              className={inputCls}
            />
          </div>
          <div>
            <label className={labelCls}>Longitude (Optional)</label>
            <input
              type="number"
              step="any"
              value={lngInput}
              onChange={(e) => setLngInput(e.target.value)}
              placeholder="e.g. 77.2465"
              className={inputCls}
            />
          </div>
          <div className="flex items-end">
            <button
              type="button"
              onClick={() => {
                if (!navigator.geolocation) {
                  setError("Browser geolocation is unavailable.");
                  return;
                }
                navigator.geolocation.getCurrentPosition(
                  (pos) => {
                    setLatInput(pos.coords.latitude.toFixed(6));
                    setLngInput(pos.coords.longitude.toFixed(6));
                  },
                  () => setError("Unable to read GPS location; enter coordinates manually or leave blank.")
                );
              }}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-300 px-3 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <MapPin className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" /> Use Current GPS
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
          <div className="sm:col-span-2">
            <label className={labelCls}>Assistance Category *</label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value as AssistanceCategory)}
              className={inputCls}
            >
              <option value="BLANKETS">Blankets</option>
              <option value="WARM_CLOTHES">Warm Clothes</option>
              <option value="FOOD">Food</option>
              <option value="TEMPORARY_SHELTER">Temporary Shelter</option>
              <option value="OTHER">Other Essential Supplies</option>
            </select>
          </div>
          <div>
            <label className={labelCls}>Quantity *</label>
            <input
              type="number"
              min={1}
              required
              value={requiredQty}
              onChange={(e) => setRequiredQty(Number(e.target.value))}
              className={inputCls}
            />
          </div>
          <div>
            <label className={labelCls}>People Affected *</label>
            <input
              type="number"
              min={1}
              required
              value={peopleAffected}
              onChange={(e) => setPeopleAffected(Number(e.target.value))}
              className={inputCls}
            />
          </div>
        </div>

        <div>
          <label className={labelCls}>Urgency *</label>
          <select
            value={urgency}
            onChange={(e) => setUrgency(e.target.value as UrgencyLevel)}
            className={inputCls}
          >
            <option value="LOW">Low</option>
            <option value="MEDIUM">Medium</option>
            <option value="HIGH">High</option>
            <option value="CRITICAL">Critical (Immediate Cold Exposure)</option>
          </select>
        </div>

        <div>
          <label className={labelCls}>Situation Description *</label>
          <textarea
            rows={3}
            required
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Describe who needs help, weather conditions, and urgent details..."
            className={inputCls}
          />
        </div>

        <div>
          <label className={labelCls}>Supporting Photo (Optional, JPG/PNG/WebP)</label>
          <label className="mt-1.5 flex cursor-pointer items-center gap-2 rounded-xl border border-dashed border-slate-300 px-4 py-3 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800/40">
            <Upload className="h-4 w-4" />
            <span>{file ? file.name : "Choose an image..."}</span>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-sky-700 px-4 py-3 text-sm font-bold tracking-wide text-white shadow-sm transition hover:bg-sky-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
          {submitting ? "Submitting Request..." : "SUBMIT ASSISTANCE REQUEST"}
        </button>
      </form>
    </div>
  );
}
