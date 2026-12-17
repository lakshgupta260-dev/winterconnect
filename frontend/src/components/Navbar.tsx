import { LogOut, Moon, Snowflake, Sun } from "lucide-react";
import { useAuth } from "../hooks/useAuth";
import { useTheme } from "../hooks/useTheme";

export type AppPage = "request" | "track" | "login" | "dashboard";

interface NavbarProps {
  activePage: AppPage;
  onNavigate: (page: AppPage) => void;
}

const ROLE_LABELS: Record<string, string> = {
  admin: "Platform Admin",
  coordinator: "NGO Coordinator",
  volunteer: "Field Volunteer",
};

export function Navbar({ activePage, onNavigate }: NavbarProps) {
  const { user, logout } = useAuth();
  const { isDark, toggleTheme } = useTheme();

  const navLink = (page: AppPage, label: string) => {
    const active = activePage === page;
    return (
      <button
        onClick={() => onNavigate(page)}
        className={`relative px-3.5 py-2 text-sm font-semibold transition-colors ${
          active
            ? "text-sky-700 dark:text-sky-400"
            : "text-slate-600 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
        }`}
      >
        {label}
        {active && (
          <span className="absolute inset-x-3 -bottom-[13px] h-0.5 bg-sky-600 shadow-[0_0_8px_rgba(2,132,199,0.7)] dark:bg-sky-400" />
        )}
      </button>
    );
  };

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/85 backdrop-blur-md transition-colors dark:border-slate-800 dark:bg-slate-950/80">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <button onClick={() => onNavigate("request")} className="flex items-center gap-3 text-left">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-sky-600 to-indigo-700 text-white shadow-sm">
            <Snowflake className="h-5 w-5" />
          </span>
          <div>
            <div className="text-base font-extrabold tracking-tight text-slate-900 dark:text-white">
              WinterConnect
            </div>
            <div className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
              AI Winter-Relief & Logistics
            </div>
          </div>
        </button>

        <nav className="flex items-center gap-1 sm:gap-2">
          {navLink("request", "Request Help")}
          {navLink("track", "Track & Confirm")}
          {user ? navLink("dashboard", "Workspace") : navLink("login", "Staff Portal")}
        </nav>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={toggleTheme}
            title={isDark ? "Switch to Day theme" : "Switch to Night theme"}
            className="rounded-lg border border-slate-200 bg-slate-50 p-2 text-slate-600 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {isDark ? <Sun className="h-4 w-4 text-amber-400" /> : <Moon className="h-4 w-4" />}
          </button>

          {user && (
            <div className="flex items-center gap-2.5">
              <div className="hidden text-right leading-tight sm:block">
                <div className="text-xs font-bold text-slate-900 dark:text-white">{user.email}</div>
                <div className="text-[11px] font-medium text-sky-700 dark:text-sky-400">
                  {ROLE_LABELS[user.role] || user.role}
                  {user.ngoId ? ` · ${user.ngoId}` : ""}
                </div>
              </div>
              <div className="flex h-8 w-8 items-center justify-center rounded-full border border-sky-200 bg-sky-50 text-xs font-bold text-sky-700 dark:border-sky-800 dark:bg-sky-950 dark:text-sky-300">
                {user.email[0]?.toUpperCase() || "U"}
              </div>
              <button
                onClick={() => {
                  logout();
                  onNavigate("login");
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Sign out</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
