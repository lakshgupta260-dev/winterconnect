import React, { useState } from "react";
import { CheckCircle2, Upload, AlertCircle } from "lucide-react";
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

      const payload = {
        requester_name: requesterName.trim() || null,
        contact_number: contactNumber.trim() || null,
        location_text: locationText.trim(),
        landmark: landmark.trim() || null,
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

  if (receipt) {
    return (
      <div className="mx-auto max-w-2xl rounded-2xl border border-emerald-200 bg-white p-6 shadow-sm">
        <div className="flex items-start gap-3">
          <CheckCircle2 className="mt-0.5 h-7 w-7 text-emerald-600" />
          <div>
            <h2 className="text-xl font-bold text-slate-900">Request Registered</h2>
            <p className="mt-1 text-sm text-slate-600">{receipt.message}</p>
          </div>
        </div>

        <div className="mt-5 grid grid-cols-1 gap-4 rounded-xl bg-slate-50 p-4 sm:grid-cols-2">
          <div>
            <div className="text-xs font-medium uppercase text-slate-500">Request ID</div>
            <div className="mt-1 text-2xl font-bold text-sky-800">{receipt.request_id}</div>
          </div>
          <div>
            <div className="text-xs font-medium uppercase text-slate-500">Verification Tracking Code</div>
            <div className="mt-1 text-2xl font-mono font-bold text-slate-900">{receipt.tracking_code}</div>
          </div>
        </div>

        {receipt.ai_analysis?.summary && (
          <div className="mt-4 rounded-xl border border-sky-100 bg-sky-50 p-4 text-sm">
            <div className="font-semibold text-sky-900">
              AI Triage Summary ({receipt.ai_analysis.status})
            </div>
            <p className="mt-1 text-sky-800">{receipt.ai_analysis.summary}</p>
          </div>
        )}

        <button
          onClick={() => {
            setReceipt(null);
            setDescription("");
            setLocationText("");
            setLandmark("");
            setFile(null);
          }}
          className="mt-6 rounded-lg bg-sky-700 px-4 py-2 text-sm font-medium text-white hover:bg-sky-800"
        >
          Submit Another Request
        </button>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="mb-5">
        <h1 className="text-2xl font-bold text-slate-900">Request Winter Relief Assistance</h1>
        <p className="mt-1 text-sm text-slate-600">
          No account or phone number is required. Volunteers and NGO staff can also submit on behalf of people without internet access.
        </p>
        {user && (
          <div className="mt-2 inline-block rounded-full bg-sky-50 px-3 py-1 text-xs font-semibold text-sky-800">
            Submitting as {defaultSource.replace("_", " ")}
          </div>
        )}
      </div>

      {error && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-sm font-medium text-slate-700">
              Requester / Shelter Name <span className="text-slate-400">(optional)</span>
            </label>
            <input
              type="text"
              value={requesterName}
              onChange={(e) => setRequesterName(e.target.value)}
              placeholder="e.g. Kashmere Gate Shelter"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700">
              Contact Number <span className="text-slate-400">(optional)</span>
            </label>
            <input
              type="text"
              value={contactNumber}
              onChange={(e) => setContactNumber(e.target.value)}
              placeholder="+91..."
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-sm font-medium text-slate-700">Location *</label>
            <input
              type="text"
              required
              value={locationText}
              onChange={(e) => setLocationText(e.target.value)}
              placeholder="Street, shelter, or camp name"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700">Landmark</label>
            <input
              type="text"
              value={landmark}
              onChange={(e) => setLandmark(e.target.value)}
              placeholder="Near metro gate, bridge, etc."
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
          <div className="sm:col-span-2">
            <label className="block text-sm font-medium text-slate-700">Assistance Category *</label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value as AssistanceCategory)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            >
              <option value="BLANKETS">Blankets</option>
              <option value="WARM_CLOTHES">Warm Clothes</option>
              <option value="FOOD">Food</option>
              <option value="TEMPORARY_SHELTER">Temporary Shelter</option>
              <option value="OTHER">Other Essential Supplies</option>
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700">Quantity *</label>
            <input
              type="number"
              min={1}
              required
              value={requiredQty}
              onChange={(e) => setRequiredQty(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-700">People Affected *</label>
            <input
              type="number"
              min={1}
              required
              value={peopleAffected}
              onChange={(e) => setPeopleAffected(Number(e.target.value))}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
            />
          </div>
        </div>

        <div>
          <label className="block text-sm font-medium text-slate-700">Urgency *</label>
          <select
            value={urgency}
            onChange={(e) => setUrgency(e.target.value as UrgencyLevel)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
          >
            <option value="LOW">Low</option>
            <option value="MEDIUM">Medium</option>
            <option value="HIGH">High</option>
            <option value="CRITICAL">Critical (Immediate Cold Exposure)</option>
          </select>
        </div>

        <div>
          <label className="block text-sm font-medium text-slate-700">Situation Description *</label>
          <textarea
            rows={3}
            required
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Describe who needs help, weather conditions, and any urgent details..."
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-slate-700">
            Supporting Photo <span className="text-slate-400">(optional, JPG/PNG/WebP)</span>
          </label>
          <label className="mt-1 flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-slate-300 px-3 py-2 text-sm text-slate-600 hover:bg-slate-50">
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
          className="w-full rounded-lg bg-sky-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
        >
          {submitting ? "Submitting Request..." : "Submit Assistance Request"}
        </button>
      </form>
    </div>
  );
}
