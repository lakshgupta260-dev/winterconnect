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
        className={`relative rounded-xl px-3.5 py-2 text-sm font-semibold transition-all duration-200 hover:scale-[1.04] active:scale-[0.97] ${
          active
            ? "bg-sky-50 text-sky-700 shadow-sm dark:bg-sky-950/60 dark:text-sky-400"
            : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/80 dark:hover:text-white"
        }`}
      >
        {label}
        {active && (
          <span className="absolute inset-x-3 -bottom-[11px] h-0.5 rounded-full bg-sky-600 shadow-[0_0_8px_rgba(2,132,199,0.7)] dark:bg-sky-400" />
        )}
      </button>
    );
  };

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/85 backdrop-blur-md transition-colors dark:border-slate-800 dark:bg-slate-950/80">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <button onClick={() => onNavigate("request")} className="group flex items-center gap-3 rounded-xl px-1.5 py-1 text-left transition-transform hover:scale-[1.02]">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-sky-600 to-indigo-700 text-white shadow-sm transition-transform duration-200 group-hover:rotate-6 group-hover:scale-105">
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
            role="switch"
            aria-checked={isDark}
            aria-label={isDark ? "Switch to Light mode" : "Switch to Dark mode"}
            onClick={toggleTheme}
            title={isDark ? "Switch to Light mode" : "Switch to Dark mode"}
            className={`relative inline-flex h-8 w-14 shrink-0 cursor-pointer items-center rounded-full border p-1 transition-colors duration-200 focus:outline-none ${
              isDark
                ? "border-sky-500/40 bg-slate-900 shadow-inner"
                : "border-slate-200 bg-slate-100 shadow-inner"
            }`}
          >
            <span className="sr-only">Toggle light and dark theme</span>
            <Sun
              className={`ml-1 h-3.5 w-3.5 transition-opacity ${
                isDark ? "text-slate-500 opacity-50" : "text-amber-500 opacity-0"
              }`}
            />
            <Moon
              className={`ml-auto mr-1 h-3.5 w-3.5 transition-opacity ${
                isDark ? "text-sky-400 opacity-0" : "text-slate-400 opacity-70"
              }`}
            />
            <span
              className={`pointer-events-none absolute top-1 flex h-6 w-6 items-center justify-center rounded-full shadow-md transition-transform duration-200 ${
                isDark
                  ? "translate-x-6 bg-sky-500 text-white"
                  : "translate-x-0 bg-amber-400 text-white"
              }`}
            >
              {isDark ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
            </span>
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
