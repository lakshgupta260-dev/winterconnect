import React, { createContext, useContext, useEffect, useState } from "react";

export type ThemeMode = "day" | "night";

interface ThemeContextValue {
  mode: ThemeMode;
  toggleTheme: () => void;
  isDark: boolean;
}

const ThemeContext = createContext<ThemeContextValue | undefined>(undefined);

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [mode, setMode] = useState<ThemeMode>(() => {
    const saved = localStorage.getItem("wc_theme");
    return saved === "night" ? "night" : "day";
  });

  useEffect(() => {
    localStorage.setItem("wc_theme", mode);
    document.documentElement.classList.toggle("dark", mode === "night");
  }, [mode]);

  return (
    <ThemeContext.Provider
      value={{
        mode,
        isDark: mode === "night",
        toggleTheme: () => setMode((m) => (m === "day" ? "night" : "day")),
      }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside ThemeProvider");
  return ctx;
}
