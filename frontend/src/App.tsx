import { useState } from "react";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { Navbar, type AppPage } from "./components/Navbar";
import { PublicRequestPage } from "./pages/PublicRequestPage";
import { TrackRequestPage } from "./pages/TrackRequestPage";
import { LoginPage } from "./pages/LoginPage";

function AppShell() {
  const { user } = useAuth();
  const [page, setPage] = useState<AppPage>("request");

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar activePage={page} onNavigate={setPage} />
      <main className="mx-auto max-w-6xl px-4 py-8">
        {page === "request" && <PublicRequestPage />}
        {page === "track" && <TrackRequestPage />}
        {page === "login" && <LoginPage onSuccess={() => setPage("dashboard")} />}
        {page === "dashboard" && (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <h1 className="text-xl font-bold text-slate-900">
              {user ? `${user.role.toUpperCase()} Workspace` : "Sign In Required"}
            </h1>
            <p className="mt-2 text-sm text-slate-600">
              {user
                ? "Role dashboards (NGO Coordinator triage/allocation, Volunteer deliveries/WhatsApp/Vapi, and Admin analytics) will be connected in Step 7."
                : "Please sign in with an authorized account."}
            </p>
          </div>
        )}
      </main>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppShell />
    </AuthProvider>
  );
}
