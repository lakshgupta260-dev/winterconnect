import { Snowflake, LogOut, ShieldCheck } from "lucide-react";
import { useAuth } from "../hooks/useAuth";

export type AppPage = "request" | "track" | "login" | "dashboard";

interface NavbarProps {
  activePage: AppPage;
  onNavigate: (page: AppPage) => void;
}

export function Navbar({ activePage, onNavigate }: NavbarProps) {
  const { user, logout } = useAuth();

  const navBtn = (page: AppPage, label: string) => (
    <button
      onClick={() => onNavigate(page)}
      className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
        activePage === page
          ? "bg-sky-700 text-white"
          : "text-slate-700 hover:bg-slate-100"
      }`}
    >
      {label}
    </button>
  );

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
        <button
          onClick={() => onNavigate("request")}
          className="flex items-center gap-2 text-left"
        >
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-700 text-white">
            <Snowflake className="h-5 w-5" />
          </span>
          <div>
            <div className="text-base font-bold text-slate-900">WinterConnect</div>
            <div className="text-xs text-slate-500">AI Winter-Relief Coordination</div>
          </div>
        </button>

        <nav className="flex items-center gap-2">
          {navBtn("request", "Request Help")}
          {navBtn("track", "Track & Confirm")}
          {user ? (
            <>
              {navBtn("dashboard", `${user.role.charAt(0).toUpperCase() + user.role.slice(1)} Workspace`)}
              <span className="hidden items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 sm:inline-flex">
                <ShieldCheck className="h-3.5 w-3.5" />
                {user.email}
              </span>
              <button
                onClick={() => {
                  logout();
                  onNavigate("request");
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </button>
            </>
          ) : (
            navBtn("login", "Staff / Volunteer Sign In")
          )}
        </nav>
      </div>
    </header>
  );
}
