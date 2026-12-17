import { useState } from "react";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { ThemeProvider } from "./hooks/useTheme";
import { Navbar, type AppPage } from "./components/Navbar";
import { PublicRequestPage } from "./pages/PublicRequestPage";
import { TrackRequestPage } from "./pages/TrackRequestPage";
import { LoginPage } from "./pages/LoginPage";
import { CoordinatorDashboard } from "./dashboards/CoordinatorDashboard";
import { VolunteerDashboard } from "./dashboards/VolunteerDashboard";
import { AdminDashboard } from "./dashboards/AdminDashboard";

function AppShell() {
  const { user } = useAuth();
  const [page, setPage] = useState<AppPage>("login");

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-[#0a0f1c] dark:text-slate-100">
      <Navbar activePage={page} onNavigate={setPage} />
      <main className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
        {page === "request" && <PublicRequestPage />}
        {page === "track" && <TrackRequestPage />}
        {page === "login" && (
          <LoginPage
            onSuccess={() => setPage("dashboard")}
            onGoPublicRequest={() => setPage("request")}
            onGoTrack={() => setPage("track")}
          />
        )}
        {page === "dashboard" && (
          <>
            {!user && (
              <LoginPage
                onSuccess={() => setPage("dashboard")}
                onGoPublicRequest={() => setPage("request")}
                onGoTrack={() => setPage("track")}
              />
            )}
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
    <ThemeProvider>
      <AuthProvider>
        <AppShell />
      </AuthProvider>
    </ThemeProvider>
  );
}
