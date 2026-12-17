import { useState } from "react";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { Navbar, type AppPage } from "./components/Navbar";
import { PublicRequestPage } from "./pages/PublicRequestPage";
import { TrackRequestPage } from "./pages/TrackRequestPage";
import { LoginPage } from "./pages/LoginPage";
import { CoordinatorDashboard } from "./dashboards/CoordinatorDashboard";
import { VolunteerDashboard } from "./dashboards/VolunteerDashboard";
import { AdminDashboard } from "./dashboards/AdminDashboard";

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
          <>
            {!user && <LoginPage onSuccess={() => setPage("dashboard")} />}
            {user?.role === "coordinator" && <CoordinatorDashboard user={user} />}
            {user?.role === "volunteer" && <VolunteerDashboard user={user} />}
            {user?.role === "admin" && <AdminDashboard user={user} />}
          </>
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
