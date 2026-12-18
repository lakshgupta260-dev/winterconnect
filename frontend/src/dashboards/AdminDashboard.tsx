import React, { useEffect, useState } from "react";
import { BarChart3, Building2, Loader2, RefreshCw, Shield, Users } from "lucide-react";
import { api } from "../services/api";
import type { AuthUser } from "../services/auth";
import type { AuditLogRecord, NgoRecord, PlatformAnalytics, PlatformUser, UserRole } from "../types/api";

export function AdminDashboard({ user }: { user: AuthUser }) {
  const [analytics, setAnalytics] = useState<PlatformAnalytics | null>(null);
  const [users, setUsers] = useState<PlatformUser[]>([]);
  const [ngos, setNgos] = useState<NgoRecord[]>([]);
  const [audits, setAudits] = useState<AuditLogRecord[]>([]);

  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState<UserRole>("volunteer");
  const [newNgoId, setNewNgoId] = useState("NGO-A");

  const [ngoId, setNgoId] = useState("");
  const [ngoName, setNgoName] = useState("");
  const [auditDate, setAuditDate] = useState(() => new Date().toISOString().slice(0, 10));

  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  async function refresh(targetDate: string = auditDate) {
    setBusyKey((prev) => prev || "refresh");
    setErr(null);
    try {
      const [an, us, ng, au] = await Promise.all([
        api.getAdminAnalytics(user.idToken),
        api.listUsers(user.idToken),
        api.listNgos(user.idToken),
        api.listAuditLogs(user.idToken, targetDate),
      ]);
      setAnalytics(an);
      setUsers(us.items);
      setNgos(ng.items);
      setAudits(au.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load admin dashboard.");
    } finally {
      setBusyKey(null);
    }
  }

  useEffect(() => {
    refresh();
  }, [user.idToken]);

  async function handleProvisionUser(e: React.FormEvent) {
    e.preventDefault();
    setBusyKey("user:create");
    setErr(null);
    setMsg(null);
    try {
      await api.provisionUser(user.idToken, {
        email: newEmail,
        name: newName,
        role: newRole,
        ngo_id: newRole === "admin" ? undefined : newNgoId,
      });
      setMsg(`Provisioned ${newRole} user ${newEmail}.`);
      setNewEmail("");
      setNewName("");
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to provision user.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleRegisterNgo(e: React.FormEvent) {
    e.preventDefault();
    setBusyKey("ngo:create");
    setErr(null);
    setMsg(null);
    try {
      await api.registerNgo(user.idToken, { ngo_id: ngoId, name: ngoName });
      setMsg(`Registered NGO ${ngoId}.`);
      setNgoId("");
      setNgoName("");
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to register NGO.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleApproveCoordinator(targetUserId: string, decision: "APPROVE" | "REJECT") {
    setBusyKey(`coord:${targetUserId}:${decision}`);
    setErr(null);
    setMsg(null);
    try {
      await api.approveCoordinator(user.idToken, targetUserId, decision);
      setMsg(
        decision === "APPROVE"
          ? `Approved coordinator ${targetUserId} and granted Cognito coordinator access.`
          : `Rejected coordinator request ${targetUserId}.`
      );
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to process coordinator approval.");
    } finally {
      setBusyKey(null);
    }
  }

  async function handleToggleUserActive(u: PlatformUser) {
    setBusyKey(`user:toggle:${u.user_id}`);
    setErr(null);
    setMsg(null);
    try {
      await api.updateUser(user.idToken, u.user_id, { active: !u.active });
      setMsg(`${u.active ? "Deactivated" : "Activated"} ${u.email}.`);
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update user status.");
    } finally {
      setBusyKey(null);
    }
  }

  const pendingCoordinators = users.filter(
    (u) => u.role === "coordinator" && u.approval_status === "PENDING_APPROVAL"
  );

  const cardCls = "rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900";
  const inputCls = "w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-600 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white";

  return (
    <div className="space-y-6">
      <div className={`${cardCls} flex items-center justify-between`}>
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 dark:text-white">
            Admin Platform Monitoring & Impact
          </h1>
          <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
            All analytics below are calculated live from DynamoDB tables.
          </p>
        </div>
        <button
          disabled={busyKey !== null}
          onClick={() => refresh()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${busyKey === "refresh" ? "animate-spin" : ""}`} />
          {busyKey === "refresh" ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-sm text-rose-700 dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300">{err}</div>}
      {msg && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">{msg}</div>}

      {analytics && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {[
            ["Requests Received", analytics.impact.requests_received],
            ["Requests Fulfilled", analytics.impact.requests_fulfilled],
            ["Pending Requests", analytics.impact.pending_requests],
            ["Blankets Distributed", analytics.impact.blankets_distributed],
            ["People Assisted", analytics.impact.people_assisted],
            ["Available Supplies", analytics.inventory.available_supplies],
            ["Allocated Supplies", analytics.inventory.allocated_supplies],
            ["Low Stock Alerts", analytics.inventory.low_stock_alerts],
            ["Deliveries Active", analytics.deliveries.deliveries_in_progress],
            ["Recipient Confirmations", analytics.deliveries.recipient_confirmations],
          ].map(([label, val]) => (
            <div
              key={String(label)}
              className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-sky-300 hover:shadow-md dark:border-slate-800 dark:bg-slate-900 dark:hover:border-sky-700"
            >
              <div className="flex items-center gap-1 text-xs font-medium text-slate-500 dark:text-slate-400">
                <BarChart3 className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
                {label}
              </div>
              <div className="mt-1 text-2xl font-extrabold text-slate-900 dark:text-white">{val ?? 0}</div>
            </div>
          ))}
        </div>
      )}

      {pendingCoordinators.length > 0 && (
        <div className={`${cardCls} border-amber-300 dark:border-amber-700/60`}>
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2 font-bold text-amber-800 dark:text-amber-300">
              <Shield className="h-4 w-4" /> Pending NGO Coordinator Approvals ({pendingCoordinators.length})
            </div>
          </div>
          <div className="space-y-2">
            {pendingCoordinators.map((u) => (
              <div
                key={u.user_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-amber-50/70 px-3.5 py-2.5 text-xs dark:bg-amber-950/30 dark:text-slate-200"
              >
                <div>
                  <strong>{u.name}</strong> ({u.email}) · NGO: <strong>{u.ngo_id}</strong> ·{" "}
                  <span className="font-semibold text-amber-700 dark:text-amber-400">
                    PENDING_APPROVAL
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    disabled={busyKey !== null}
                    onClick={() => handleApproveCoordinator(u.user_id, "APPROVE")}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    {busyKey === `coord:${u.user_id}:APPROVE` && <Loader2 className="h-3 w-3 animate-spin" />}
                    {busyKey === `coord:${u.user_id}:APPROVE` ? "Approving..." : "Approve Coordinator"}
                  </button>
                  <button
                    disabled={busyKey !== null}
                    onClick={() => handleApproveCoordinator(u.user_id, "REJECT")}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-rose-300 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-700 dark:text-rose-300"
                  >
                    {busyKey === `coord:${u.user_id}:REJECT` && <Loader2 className="h-3 w-3 animate-spin" />}
                    Reject
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className={`${cardCls} space-y-4`}>
          <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
            <Users className="h-4 w-4 text-sky-600 dark:text-sky-400" /> Provision User
          </div>
          <form onSubmit={handleProvisionUser} className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input type="email" required value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="Email" className={inputCls} />
            <input required value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Full Name" className={inputCls} />
            <select value={newRole} onChange={(e) => setNewRole(e.target.value as UserRole)} className={inputCls}>
              <option value="volunteer">Volunteer</option>
              <option value="coordinator">NGO Coordinator</option>
              <option value="admin">Admin</option>
            </select>
            <input value={newNgoId} onChange={(e) => setNewNgoId(e.target.value)} placeholder="NGO ID" disabled={newRole === "admin"} className={`${inputCls} disabled:opacity-50`} />
            <button
              type="submit"
              disabled={busyKey !== null}
              className="sm:col-span-2 inline-flex items-center justify-center gap-2 rounded-xl bg-sky-700 py-2.5 text-xs font-bold uppercase tracking-wider text-white hover:bg-sky-800 disabled:opacity-50"
            >
              {busyKey === "user:create" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "user:create" ? "Creating User..." : "Create User"}
            </button>
          </form>
          <div className="space-y-1.5 text-xs">
            {users.map((u) => (
              <div key={u.user_id} className="flex items-center justify-between rounded-xl bg-slate-50 px-3 py-2 dark:bg-slate-800/70 dark:text-slate-200">
                <span>
                  <strong>{u.name}</strong> ({u.role}) · {u.ngo_id || "Platform"} ·{" "}
                  {u.approval_status && u.approval_status !== "APPROVED"
                    ? u.approval_status
                    : u.active
                    ? "Active"
                    : "Disabled"}
                  {u.cognito_provisioned ? " · Cognito" : ""}
                </span>
                <button
                  disabled={busyKey !== null}
                  onClick={() => handleToggleUserActive(u)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-semibold disabled:opacity-50 dark:border-slate-700"
                >
                  {busyKey === `user:toggle:${u.user_id}` && <Loader2 className="h-3 w-3 animate-spin" />}
                  {busyKey === `user:toggle:${u.user_id}` ? "Updating..." : u.active ? "Deactivate" : "Activate"}
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className={`${cardCls} space-y-4`}>
          <div className="flex items-center gap-2 font-bold text-slate-900 dark:text-white">
            <Building2 className="h-4 w-4 text-sky-600 dark:text-sky-400" /> Registered NGOs ({ngos.length})
          </div>
          <form onSubmit={handleRegisterNgo} className="flex gap-2">
            <input required value={ngoId} onChange={(e) => setNgoId(e.target.value)} placeholder="NGO ID" className="w-28 rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm uppercase dark:border-slate-700 dark:bg-slate-950 dark:text-white" />
            <input required value={ngoName} onChange={(e) => setNgoName(e.target.value)} placeholder="NGO Name" className={inputCls} />
            <button
              type="submit"
              disabled={busyKey !== null}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-sky-700 px-4 py-2 text-xs font-bold text-white hover:bg-sky-800 disabled:opacity-50"
            >
              {busyKey === "ngo:create" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {busyKey === "ngo:create" ? "Adding..." : "Add"}
            </button>
          </form>
          <div className="space-y-1.5 text-xs">
            {ngos.map((n) => (
              <div key={n.ngo_id} className="rounded-xl bg-slate-50 px-3 py-2 dark:bg-slate-800/70 dark:text-slate-200">
                <strong>{n.ngo_id}</strong> — {n.name}
              </div>
            ))}
          </div>

          <div className="pt-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Shield className="h-4 w-4 text-sky-600 dark:text-sky-400" /> Audit Logs ({audits.length})
              </div>
              <input
                type="date"
                value={auditDate}
                onChange={(e) => {
                  const val = e.target.value;
                  setAuditDate(val);
                  refresh(val);
                }}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div className="mt-2 max-h-48 space-y-1 overflow-y-auto text-xs">
              {audits.map((a) => (
                <div key={a.audit_id} className="rounded-lg bg-slate-50 px-3 py-1.5 dark:bg-slate-800/70 dark:text-slate-200">
                  <strong>{a.action}</strong> → {a.target_id}{" "}
                  <span className="text-slate-500 dark:text-slate-400">by {a.actor_id}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
