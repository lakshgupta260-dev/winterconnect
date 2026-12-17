import React, { useState } from "react";
import { AlertCircle, ArrowRight, Building2, Shield, Truck } from "lucide-react";
import { useAuth } from "../hooks/useAuth";
import type { UserRole } from "../types/api";

interface LoginPageProps {
  onSuccess: () => void;
  onGoPublicRequest?: () => void;
  onGoTrack?: () => void;
}

const ROLE_OPTIONS: {
  role: UserRole;
  label: string;
  desc: string;
  demoEmail: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  {
    role: "coordinator",
    label: "NGO Coordinator",
    desc: "Triage AI requests, manage stock & dispatch",
    demoEmail: "coord@winteraid.org",
    icon: Building2,
  },
  {
    role: "volunteer",
    label: "Field Volunteer",
    desc: "Deliver supplies, upload proof & sync WhatsApp",
    demoEmail: "aman@winteraid.org",
    icon: Truck,
  },
  {
    role: "admin",
    label: "Administrator",
    desc: "Platform analytics, NGOs & audit governance",
    demoEmail: "admin@winterconnect.local",
    icon: Shield,
  },
];

export function LoginPage({ onSuccess, onGoPublicRequest, onGoTrack }: LoginPageProps) {
  const { login, loginLocalDemo, cognitoConfigured, localDevMode } = useAuth();
  const [selectedRole, setSelectedRole] = useState<UserRole>("coordinator");
  const [email, setEmail] = useState(localDevMode ? "coord@winteraid.org" : "");
  const [password, setPassword] = useState(localDevMode ? "winterconnect-local" : "");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  function handleSelectRole(role: UserRole, demoEmail: string) {
    setSelectedRole(role);
    setError(null);
    if (localDevMode) {
      setEmail(demoEmail);
      setPassword("winterconnect-local");
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (localDevMode) {
        await loginLocalDemo(email);
      } else {
        await login(email, password);
      }
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-12 py-6 lg:grid-cols-12">
      {/* Left Hero — PartVision AI inspired editorial layout */}
      <div className="space-y-6 lg:col-span-7">
        <div className="inline-flex items-center gap-2 rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-xs font-semibold text-sky-800 dark:border-sky-800 dark:bg-sky-950/70 dark:text-sky-300">
          AWS-Powered Winter Relief Platform
        </div>

        <h1 className="text-4xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-5xl lg:text-6xl lg:leading-[1.08]">
          Coordinate winter relief.
          <br />
          <span className="text-sky-600 dark:text-sky-400">One platform, verified trust.</span>
        </h1>

        <div className="h-1 w-12 rounded-full bg-sky-600 dark:bg-sky-400" />

        <p className="max-w-xl text-base leading-relaxed text-slate-600 dark:text-slate-300">
          WinterConnect unifies Amazon Bedrock triage, explainable resource allocation,
          transaction-safe 6-bucket inventory, and verified last-mile delivery tracking—without
          requiring beneficiaries to own a smartphone.
        </p>

        <div className="flex flex-wrap gap-3 pt-1">
          {onGoPublicRequest && (
            <button
              type="button"
              onClick={onGoPublicRequest}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 shadow-sm transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800"
            >
              Submit Public Request (No Login)
              <ArrowRight className="h-4 w-4" />
            </button>
          )}
          {onGoTrack && (
            <button
              type="button"
              onClick={onGoTrack}
              className="rounded-xl px-4 py-2.5 text-sm font-semibold text-sky-700 hover:bg-sky-50 dark:text-sky-400 dark:hover:bg-sky-950/50"
            >
              Track Existing Request
            </button>
          )}
        </div>

        <div className="grid grid-cols-3 gap-6 border-t border-slate-200 pt-6 dark:border-slate-800">
          <div>
            <div className="text-2xl font-extrabold text-slate-900 dark:text-white">6-Bucket</div>
            <div className="mt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              ACID Inventory Ledger
            </div>
          </div>
          <div>
            <div className="text-2xl font-extrabold text-slate-900 dark:text-white">Bedrock</div>
            <div className="mt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              AI Urgency Triage
            </div>
          </div>
          <div>
            <div className="text-2xl font-extrabold text-slate-900 dark:text-white">Verified</div>
            <div className="mt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Recipient Confirmation
            </div>
          </div>
        </div>
      </div>

      {/* Right Card — Role-Based Sign In */}
      <div className="lg:col-span-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-xl dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-5">
            <h2 className="text-xl font-bold text-slate-900 dark:text-white">Role Sign In</h2>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Select your operational role and sign in. Public admin self-registration is disabled.
            </p>
          </div>

          {/* Role Selector Pills */}
          <div className="mb-5 grid grid-cols-3 gap-2">
            {ROLE_OPTIONS.map((opt) => {
              const Icon = opt.icon;
              const active = selectedRole === opt.role;
              return (
                <button
                  key={opt.role}
                  type="button"
                  onClick={() => handleSelectRole(opt.role, opt.demoEmail)}
                  className={`flex flex-col items-center gap-1.5 rounded-xl border p-2.5 text-center transition ${
                    active
                      ? "border-sky-600 bg-sky-50 text-sky-800 shadow-sm dark:border-sky-400 dark:bg-sky-950/60 dark:text-sky-300"
                      : "border-slate-200 bg-slate-50/50 text-slate-600 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800/40 dark:text-slate-400"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span className="text-[11px] font-bold leading-tight">{opt.label}</span>
                </button>
              );
            })}
          </div>

          <div className="mb-5 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600 dark:bg-slate-800/60 dark:text-slate-300">
            {ROLE_OPTIONS.find((r) => r.role === selectedRole)?.desc}
          </div>

          {!cognitoConfigured && !localDevMode && (
            <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300">
              Configure <code>VITE_COGNITO_USER_POOL_ID</code> and{" "}
              <code>VITE_COGNITO_CLIENT_ID</code> to connect live Amazon Cognito.
            </div>
          )}

          {error && (
            <div className="mb-4 flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs font-medium text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                Work Email
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@ngo.org"
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>

            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                Password
              </label>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>

            <button
              type="submit"
              disabled={loading || (!cognitoConfigured && !localDevMode)}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-sky-700 px-4 py-3 text-sm font-bold tracking-wide text-white shadow-sm transition hover:bg-sky-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
            >
              {loading ? "Authenticating..." : `SIGN IN AS ${selectedRole.toUpperCase()}`}
              <ArrowRight className="h-4 w-4" />
            </button>
          </form>

          {localDevMode && (
            <div className="mt-5 rounded-lg bg-slate-100 px-3 py-2.5 text-center text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              Demo credentials pre-filled by role: <b>coord@winteraid.org</b> ·{" "}
              <b>aman@winteraid.org</b> · <b>admin@winterconnect.local</b>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
