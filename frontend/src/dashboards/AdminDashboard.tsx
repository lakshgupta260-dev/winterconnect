import { useEffect, useState } from "react";
import { BarChart3, Building2, RefreshCw, Shield, Users } from "lucide-react";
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

  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function refresh() {
    setErr(null);
    try {
      const [an, us, ng, au] = await Promise.all([
        api.getAdminAnalytics(user.idToken),
        api.listUsers(user.idToken),
        api.listNgos(user.idToken),
        api.listAuditLogs(user.idToken),
      ]);
      setAnalytics(an);
      setUsers(us.items);
      setNgos(ng.items);
      setAudits(au.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load admin dashboard.");
    }
  }

  useEffect(() => {
    refresh();
  }, [user.idToken]);

  async function handleProvisionUser(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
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
    }
  }

  async function handleRegisterNgo(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    try {
      await api.registerNgo(user.idToken, { ngo_id: ngoId, name: ngoName });
      setMsg(`Registered NGO ${ngoId}.`);
      setNgoId("");
      setNgoName("");
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to register NGO.");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Admin Platform Monitoring & Impact</h1>
          <p className="text-xs text-slate-500">All analytics below are calculated live from DynamoDB.</p>
        </div>
        <button onClick={refresh} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {err && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{err}</div>}
      {msg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">{msg}</div>}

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
            <div key={String(label)} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex items-center gap-1 text-xs text-slate-500">
                <BarChart3 className="h-3.5 w-3.5 text-sky-700" />
                {label}
              </div>
              <div className="mt-1 text-2xl font-bold text-slate-900">{val ?? 0}</div>
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
          <div className="flex items-center gap-2 font-bold text-slate-900">
            <Users className="h-4 w-4 text-sky-700" /> Provision User
          </div>
          <form onSubmit={handleProvisionUser} className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input type="email" required value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="Email" className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
            <input required value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Full Name" className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
            <select value={newRole} onChange={(e) => setNewRole(e.target.value as UserRole)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
              <option value="volunteer">Volunteer</option>
              <option value="coordinator">NGO Coordinator</option>
              <option value="admin">Admin</option>
            </select>
            <input value={newNgoId} onChange={(e) => setNewNgoId(e.target.value)} placeholder="NGO ID" disabled={newRole === "admin"} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm disabled:bg-slate-100" />
            <button type="submit" className="sm:col-span-2 rounded-lg bg-sky-700 py-2 text-xs font-semibold text-white">Create User</button>
          </form>
          <div className="space-y-1.5 text-xs">
            {users.map((u) => (
              <div key={u.user_id} className="flex items-center justify-between rounded bg-slate-50 px-3 py-2">
                <span><strong>{u.name}</strong> ({u.role}) · {u.ngo_id || "Platform"} · {u.active ? "Active" : "Disabled"}</span>
                <button
                  onClick={() => api.updateUser(user.idToken, u.user_id, { active: !u.active }).then(refresh)}
                  className="rounded border border-slate-300 px-2 py-0.5 text-xs"
                >
                  {u.active ? "Deactivate" : "Activate"}
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
          <div className="flex items-center gap-2 font-bold text-slate-900">
            <Building2 className="h-4 w-4 text-sky-700" /> Registered NGOs ({ngos.length})
          </div>
          <form onSubmit={handleRegisterNgo} className="flex gap-2">
            <input required value={ngoId} onChange={(e) => setNgoId(e.target.value)} placeholder="NGO ID (NGO-A)" className="w-32 rounded-lg border border-slate-300 px-3 py-1.5 text-sm uppercase" />
            <input required value={ngoName} onChange={(e) => setNgoName(e.target.value)} placeholder="NGO Name" className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
            <button type="submit" className="rounded-lg bg-sky-700 px-3 py-1.5 text-xs font-semibold text-white">Add</button>
          </form>
          <div className="space-y-1.5 text-xs">
            {ngos.map((n) => (
              <div key={n.ngo_id} className="rounded bg-slate-50 px-3 py-2">
                <strong>{n.ngo_id}</strong> — {n.name}
              </div>
            ))}
          </div>

          <div className="pt-2">
            <div className="flex items-center gap-2 font-bold text-slate-900 text-sm">
              <Shield className="h-4 w-4 text-sky-700" /> Today's Audit Logs ({audits.length})
            </div>
            <div className="mt-2 max-h-48 space-y-1 overflow-y-auto text-xs">
              {audits.map((a) => (
                <div key={a.audit_id} className="rounded bg-slate-50 px-2.5 py-1.5">
                  <strong>{a.action}</strong> → {a.target_id} <span className="text-slate-500">by {a.actor_id}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
