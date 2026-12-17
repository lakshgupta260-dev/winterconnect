import React, { useState } from "react";
import { Lock, AlertCircle } from "lucide-react";
import { useAuth } from "../hooks/useAuth";

export function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const { login, loginLocalDemo, cognitoConfigured, localDevMode } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(email, password);
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex items-center gap-2">
        <Lock className="h-5 w-5 text-sky-700" />
        <h1 className="text-xl font-bold text-slate-900">Staff & Volunteer Sign In</h1>
      </div>
      <p className="mt-1 text-sm text-slate-600">
        Sign in with your Amazon Cognito account provisioned by an NGO or platform administrator. Public admin sign-up is disabled.
      </p>

      {localDevMode && (
        <div className="mt-4 rounded-xl border border-sky-200 bg-sky-50 p-4 space-y-2">
          <div className="text-xs font-bold uppercase text-sky-900">Local Demo Mode (moto AWS Emulation)</div>
          <p className="text-xs text-sky-800">Quick sign-in using seeded local accounts:</p>
          <div className="grid grid-cols-1 gap-2">
            {[
              ["NGO Coordinator (WinterAid)", "coord@winteraid.org"],
              ["Volunteer (Aman Verma)", "aman@winteraid.org"],
              ["Platform Admin", "admin@winterconnect.local"],
            ].map(([label, demoEmail]) => (
              <button
                key={demoEmail}
                type="button"
                disabled={loading}
                onClick={async () => {
                  setError(null);
                  setLoading(true);
                  try {
                    await loginLocalDemo(demoEmail);
                    onSuccess();
                  } catch (err) {
                    setError(err instanceof Error ? err.message : "Local login failed.");
                  } finally {
                    setLoading(false);
                  }
                }}
                className="rounded-lg bg-sky-700 px-3 py-2 text-left text-xs font-semibold text-white hover:bg-sky-800"
              >
                {label} — <span className="font-normal opacity-90">{demoEmail}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {!cognitoConfigured && !localDevMode && (
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
          Cognito environment variables (<code>VITE_COGNITO_USER_POOL_ID</code>, <code>VITE_COGNITO_CLIENT_ID</code>) are not set yet in <code>frontend/.env.local</code>.
        </div>
      )}

      {error && (
        <div className="mt-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="mt-4 space-y-4">
        <div>
          <label className="block text-sm font-medium text-slate-700">Email</label>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700">Password</label>
          <input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-600 focus:outline-none"
          />
        </div>
        <button
          type="submit"
          disabled={loading || !cognitoConfigured}
          className="w-full rounded-lg bg-sky-700 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-800 disabled:opacity-50"
        >
          {loading ? "Signing In..." : "Sign In"}
        </button>
      </form>
    </div>
  );
}
