import React, { useState } from "react";
import { AlertCircle, ArrowRight, Building2, CheckCircle2, Loader2, MailCheck, Shield, Snowflake, Truck } from "lucide-react";
import { ImpactOverviewSection } from "../components/ImpactOverviewSection";
import { ParallaxLayer, RevealBlock } from "../components/ScrollReveal";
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

type AuthTab = "signin" | "signup";

export function LoginPage({ onSuccess, onGoPublicRequest, onGoTrack }: LoginPageProps) {
  const {
    login,
    registerStart,
    registerConfirmAndFinish,
    resendRegisterCode,
    loginLocalDemo,
    cognitoConfigured,
    localDevMode,
  } = useAuth();

  const [tab, setTab] = useState<AuthTab>("signin");
  const [selectedRole, setSelectedRole] = useState<UserRole>("coordinator");
  const [email, setEmail] = useState(localDevMode ? "coord@winteraid.org" : "");
  const [password, setPassword] = useState(localDevMode ? "winterconnect-local" : "");

  // Self-registration state (Volunteer / NGO Coordinator only — Admin is never self-registered)
  const [fullName, setFullName] = useState("");
  const [signupEmail, setSignupEmail] = useState("");
  const [signupPassword, setSignupPassword] = useState("");
  const [ngoId, setNgoId] = useState("NGO-DELHI-01");
  const [signupRole, setSignupRole] = useState<"volunteer" | "coordinator">("volunteer");
  const [awaitingOtp, setAwaitingOtp] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [otpDestination, setOtpDestination] = useState<string | undefined>(undefined);

  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  function switchTab(next: AuthTab) {
    setTab(next);
    setError(null);
    setInfo(null);
  }

  function handleSelectRole(role: UserRole, demoEmail: string) {
    setSelectedRole(role);
    setError(null);
    if (localDevMode) {
      setEmail(demoEmail);
      setPassword("winterconnect-local");
    }
  }

  async function handleSignInSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setLoading(true);
    try {
      if (localDevMode) {
        await loginLocalDemo(email, selectedRole);
      } else {
        await login(email, password, selectedRole);
      }
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleSignUpStart(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    if (!cognitoConfigured) {
      setError("Connect Amazon Cognito (VITE_COGNITO_USER_POOL_ID & VITE_COGNITO_CLIENT_ID) to create live profiles.");
      return;
    }
    setLoading(true);
    try {
      const res = await registerStart({
        email: signupEmail,
        password: signupPassword,
        name: fullName,
        ngoId,
      });
      if (res.userConfirmed) {
        const outcome = await registerConfirmAndFinish({
          email: signupEmail,
          password: signupPassword,
          name: fullName,
          ngoId,
          role: signupRole,
        });
        if (outcome.status === "PENDING_APPROVAL") {
          setAwaitingOtp(false);
          setOtpCode("");
          setInfo(outcome.message);
          return;
        }
        onSuccess();
        return;
      }
      setOtpDestination(res.destination);
      setAwaitingOtp(true);
      setInfo(`Verification code sent to ${res.destination || signupEmail}. Enter it below to complete registration.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create profile.");
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyAndComplete(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setLoading(true);
    try {
      const outcome = await registerConfirmAndFinish({
        email: signupEmail,
        password: signupPassword,
        code: otpCode,
        name: fullName,
        ngoId,
        role: signupRole,
      });
      if (outcome.status === "PENDING_APPROVAL") {
        setAwaitingOtp(false);
        setOtpCode("");
        setSignupPassword("");
        setInfo(outcome.message);
        return;
      }
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleResendOtp() {
    setError(null);
    setInfo(null);
    try {
      await resendRegisterCode(signupEmail);
      setInfo(`A fresh verification code was sent to ${otpDestination || signupEmail}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not resend code.");
    }
  }

  const labelCls = "block text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300";
  const inputCls =
    "mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white";

  return (
    <div className="mx-auto max-w-6xl">
      <div className="grid grid-cols-1 items-center gap-12 py-6 lg:grid-cols-12">
      {/* Left Hero — Editorial layout with Day/Night support */}
      <div className="space-y-6 lg:col-span-7">
        <RevealBlock immediate delayMs={0} distancePx={12} durationMs={620}>
          <div className="inline-flex items-center gap-2 rounded-full border border-sky-200 bg-sky-50 px-3 py-1 text-xs font-semibold text-sky-800 dark:border-sky-800 dark:bg-sky-950/70 dark:text-sky-300">
            AWS-Powered Winter Relief Platform
          </div>
        </RevealBlock>

        <RevealBlock immediate delayMs={70} distancePx={16} durationMs={680}>
          <h1 className="text-4xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-5xl lg:text-6xl lg:leading-[1.08]">
            Coordinate winter relief.
            <br />
            <span className="text-sky-600 dark:text-sky-400">One solution, total trust.</span>
          </h1>
        </RevealBlock>

        <RevealBlock immediate delayMs={130} distancePx={14} durationMs={680}>
          <div className="space-y-6">
            <div className="h-1 w-12 rounded-full bg-sky-600 dark:bg-sky-400" />

            <p className="max-w-xl text-base leading-relaxed text-slate-600 dark:text-slate-300">
              WinterConnect unifies Amazon Bedrock triage, explainable resource allocation,
              transaction-safe 6-bucket inventory, and verified last-mile delivery tracking—without
              requiring beneficiaries to own a smartphone.
            </p>
          </div>
        </RevealBlock>

        <RevealBlock immediate delayMs={190} distancePx={14} durationMs={680}>
          <div className="flex flex-wrap gap-3 pt-1">
            {onGoPublicRequest && (
              <button
                type="button"
                onClick={onGoPublicRequest}
                className="group inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 shadow-sm transition-all duration-200 hover:border-sky-400 hover:bg-sky-50/60 hover:shadow-md dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:border-sky-500/60 dark:hover:bg-slate-800"
              >
                Submit Public Request (No Login)
                <ArrowRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-1" />
              </button>
            )}
            {onGoTrack && (
              <button
                type="button"
                onClick={onGoTrack}
                className="rounded-xl border border-transparent px-4 py-2.5 text-sm font-semibold text-sky-700 transition-all duration-200 hover:border-sky-200 hover:bg-sky-50 hover:shadow-sm dark:text-sky-400 dark:hover:border-sky-800 dark:hover:bg-sky-950/50"
              >
                Track Existing Request
              </button>
            )}
          </div>
        </RevealBlock>

        <RevealBlock immediate delayMs={250} distancePx={16} durationMs={700}>
          <div className="grid grid-cols-3 gap-4 border-t border-slate-200 pt-6 dark:border-slate-800">
            <div className="rounded-xl border border-transparent p-2.5 transition-all duration-200 hover:-translate-y-0.5 hover:border-slate-200 hover:bg-white/70 hover:shadow-sm dark:hover:border-slate-800 dark:hover:bg-slate-900/60">
              <div className="text-2xl font-extrabold text-slate-900 dark:text-white">6-Bucket</div>
              <div className="mt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                ACID Inventory Ledger
              </div>
            </div>
            <div className="rounded-xl border border-transparent p-2.5 transition-all duration-200 hover:-translate-y-0.5 hover:border-slate-200 hover:bg-white/70 hover:shadow-sm dark:hover:border-slate-800 dark:hover:bg-slate-900/60">
              <div className="text-2xl font-extrabold text-slate-900 dark:text-white">Bedrock</div>
              <div className="mt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                AI Urgency Triage
              </div>
            </div>
            <div className="rounded-xl border border-transparent p-2.5 transition-all duration-200 hover:-translate-y-0.5 hover:border-slate-200 hover:bg-white/70 hover:shadow-sm dark:hover:border-slate-800 dark:hover:bg-slate-900/60">
              <div className="text-2xl font-extrabold text-slate-900 dark:text-white">Verified</div>
              <div className="mt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                Recipient Confirmation
              </div>
            </div>
          </div>
        </RevealBlock>
      </div>

      {/* Right Card — SIGN IN / CREATE PROFILE */}
      <div className="lg:col-span-5">
        <ParallaxLayer maxOffsetPx={8}>
        <RevealBlock immediate delayMs={120} distancePx={18} durationMs={720} scaleFrom={0.99}>
        <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-xl dark:border-slate-800 dark:bg-slate-900">
          {/* Segmented Tab Switcher matching PartVision reference */}
          <div className="mb-6 grid grid-cols-2 gap-1 rounded-xl border border-slate-200 bg-slate-100 p-1 dark:border-slate-800 dark:bg-slate-950">
            <button
              type="button"
              onClick={() => switchTab("signin")}
              className={`rounded-lg py-2 text-xs font-bold tracking-wider transition-all duration-200 hover:scale-[1.03] active:scale-[0.97] ${
                tab === "signin"
                  ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-sky-400"
                  : "text-slate-500 hover:bg-white/60 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-slate-200"
              }`}
            >
              SIGN IN
            </button>
            <button
              type="button"
              onClick={() => switchTab("signup")}
              className={`rounded-lg py-2 text-xs font-bold tracking-wider transition-all duration-200 hover:scale-[1.03] active:scale-[0.97] ${
                tab === "signup"
                  ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-sky-400"
                  : "text-slate-500 hover:bg-white/60 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-slate-200"
              }`}
            >
              CREATE PROFILE
            </button>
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

          {info && (
            <div className="mb-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-xs font-medium text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{info}</span>
            </div>
          )}

          {tab === "signin" ? (
            <>
              {/* Role Selector Pills for clarity & local demo selection */}
              <div className="mb-4 grid grid-cols-3 gap-2">
                {ROLE_OPTIONS.map((opt) => {
                  const Icon = opt.icon;
                  const active = selectedRole === opt.role;
                  return (
                    <button
                      key={opt.role}
                      type="button"
                      onClick={() => handleSelectRole(opt.role, opt.demoEmail)}
                      className={`group flex flex-col items-center gap-1.5 rounded-xl border p-2.5 text-center transition-all duration-200 hover:-translate-y-0.5 hover:scale-[1.03] hover:shadow-md active:scale-[0.97] ${
                        active
                          ? "border-sky-600 bg-sky-50 text-sky-800 shadow-sm ring-2 ring-sky-500/20 dark:border-sky-400 dark:bg-sky-950/60 dark:text-sky-300"
                          : "border-slate-200 bg-slate-50/50 text-slate-600 hover:border-sky-300 hover:bg-white hover:text-slate-900 dark:border-slate-700 dark:bg-slate-800/40 dark:text-slate-400 dark:hover:border-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                      }`}
                    >
                      <Icon className="h-4 w-4 transition-transform duration-200 group-hover:scale-110" />
                      <span className="text-[11px] font-bold leading-tight">{opt.label}</span>
                    </button>
                  );
                })}
              </div>

              <form onSubmit={handleSignInSubmit} className="space-y-4">
                <div>
                  <label className={labelCls}>Work Email</label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="name@ngo.org"
                    className={inputCls}
                  />
                </div>

                <div>
                  <label className={labelCls}>Password</label>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    className={inputCls}
                  />
                </div>

                <button
                  type="submit"
                  disabled={loading || (!cognitoConfigured && !localDevMode)}
                  className="group flex w-full items-center justify-center gap-2 rounded-lg bg-sky-700 px-4 py-3 text-sm font-bold tracking-wide text-white shadow-sm transition-all duration-200 hover:bg-sky-800 hover:shadow-md disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
                >
                  {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {loading ? "Authenticating..." : `SIGN IN AS ${selectedRole.toUpperCase()}`}
                  {!loading && <ArrowRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-1" />}
                </button>
              </form>

              <div className="mt-5 rounded-lg bg-slate-100 px-3 py-2.5 text-center text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {localDevMode ? (
                  <>
                    Demo accounts: <b>coord@winteraid.org</b> · <b>aman@winteraid.org</b> ·{" "}
                    <b>admin@winterconnect.local</b>
                  </>
                ) : (
                  <>
                    Volunteers & Coordinators can register via <b>CREATE PROFILE</b>. Admin accounts
                    are provisioned securely only.
                  </>
                )}
              </div>
            </>
          ) : awaitingOtp ? (
            <form onSubmit={handleVerifyAndComplete} className="space-y-4">
              <div className="flex items-center gap-2 rounded-lg bg-sky-50 p-3 text-xs text-sky-800 dark:bg-sky-950/60 dark:text-sky-300">
                <MailCheck className="h-4 w-4 shrink-0" />
                <span>
                  Enter the 6-digit verification code sent by Amazon Cognito to{" "}
                  <b>{otpDestination || signupEmail}</b>.
                </span>
              </div>

              <div>
                <label className={labelCls}>Verification Code</label>
                <input
                  type="text"
                  required
                  value={otpCode}
                  onChange={(e) => setOtpCode(e.target.value)}
                  placeholder="123456"
                  className={inputCls}
                />
              </div>

              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-sky-700 px-4 py-3 text-sm font-bold tracking-wide text-white shadow-sm transition hover:bg-sky-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                {loading ? "Verifying & Activating..." : "VERIFY & ENTER WORKSPACE"}
                {!loading && <ArrowRight className="h-4 w-4" />}
              </button>

              <div className="flex items-center justify-between pt-1 text-xs">
                <button
                  type="button"
                  onClick={handleResendOtp}
                  className="font-semibold text-sky-700 hover:underline dark:text-sky-400"
                >
                  Resend code
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAwaitingOtp(false);
                    setOtpCode("");
                  }}
                  className="text-slate-500 hover:underline dark:text-slate-400"
                >
                  Edit details
                </button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleSignUpStart} className="space-y-3.5">
              <div>
                <label className={labelCls}>Full Name</label>
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="e.g. Riya Sharma"
                  className={inputCls}
                />
              </div>

              <div>
                <label className={labelCls}>Work Email</label>
                <input
                  type="email"
                  required
                  value={signupEmail}
                  onChange={(e) => setSignupEmail(e.target.value)}
                  placeholder="you@ngo.org"
                  className={inputCls}
                />
              </div>

              <div>
                <label className={labelCls}>Password</label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={signupPassword}
                  onChange={(e) => setSignupPassword(e.target.value)}
                  placeholder="Min 8 chars (A-Z, a-z, 0-9)"
                  className={inputCls}
                />
              </div>

              <div>
                <label className={labelCls}>NGO / Organization ID</label>
                <input
                  type="text"
                  required
                  value={ngoId}
                  onChange={(e) => setNgoId(e.target.value.toUpperCase())}
                  placeholder="NGO-DELHI-01"
                  className={inputCls}
                />
              </div>

              <div>
                <label className={labelCls}>Role</label>
                <div className="mt-1.5 grid grid-cols-2 gap-2">
                  {(
                    [
                      { role: "volunteer", label: "Field Volunteer" },
                      { role: "coordinator", label: "NGO Coordinator" },
                    ] as const
                  ).map((item) => {
                    const active = signupRole === item.role;
                    return (
                      <button
                        key={item.role}
                        type="button"
                        onClick={() => setSignupRole(item.role)}
                        className={`rounded-lg border px-3 py-2.5 text-xs font-semibold transition ${
                          active
                            ? "border-sky-600 bg-sky-50 text-sky-800 dark:border-sky-400 dark:bg-sky-950/60 dark:text-sky-300"
                            : "border-slate-300 bg-white text-slate-600 hover:border-slate-400 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-400"
                        }`}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <button
                type="submit"
                disabled={loading || !cognitoConfigured}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-sky-700 px-4 py-3 text-sm font-bold tracking-wide text-white shadow-sm transition hover:bg-sky-800 disabled:opacity-50 dark:bg-sky-600 dark:hover:bg-sky-500"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                {loading ? "Creating Profile..." : "CREATE PROFILE"}
              </button>

              <p className="pt-1 text-center text-[11px] text-slate-500 dark:text-slate-400">
                Requires Cognito email OTP &amp; registered NGO ID. Coordinators require Admin
                approval; Admin self-registration is disabled.
              </p>
            </form>
          )}
        </div>
        </RevealBlock>
        </ParallaxLayer>
      </div>
      </div>

      <ImpactOverviewSection />

      <RevealBlock distancePx={14} durationMs={640}>
        <footer className="mt-12 flex flex-col items-start justify-between gap-4 border-t border-slate-200 pt-6 pb-2 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400 sm:flex-row sm:items-center">
        <div className="flex items-center gap-2.5">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-sky-600 text-white">
            <Snowflake className="h-4 w-4" />
          </span>
          <div>
            <span className="font-bold text-slate-800 dark:text-slate-200">WinterConnect</span>
            <span className="mx-2">·</span>
            <span>AI Winter-Relief &amp; Logistics Coordination Platform</span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {onGoPublicRequest && (
            <button
              type="button"
              onClick={onGoPublicRequest}
              className="font-semibold hover:text-sky-600 dark:hover:text-sky-400"
            >
              Request Help
            </button>
          )}
          {onGoTrack && (
            <button
              type="button"
              onClick={onGoTrack}
              className="font-semibold hover:text-sky-600 dark:hover:text-sky-400"
            >
              Track &amp; Confirm
            </button>
          )}
        </div>
      </footer>
      </RevealBlock>
    </div>
  );
}
