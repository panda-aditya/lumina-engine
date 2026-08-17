/**
 * components/ThemeProvider.tsx
 *
 * Light/dark theme state, persisted to localStorage (this is a real
 * Next.js app running in the user's own browser, not a sandboxed Claude
 * artifact, so localStorage is the correct tool here). Defaults to the
 * user's OS preference on first visit if nothing is stored yet.
 *
 * Applies the `.dark` class to <html>, which every color token in
 * globals.css keys off — components never need theme-specific classes,
 * they just use the existing bg-card/text-ink/etc. utilities.
 */

"use client";

import { createContext, useContext, useEffect, useState } from "react";

type Theme = "light" | "dark";

interface ThemeContextValue {
  theme: Theme;
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

/**
 * Inline script injected before hydration so the correct theme class is
 * present on <html> before first paint — prevents a flash of the wrong
 * theme on load. This runs synchronously in the browser before React
 * mounts; see app/layout.tsx for where it's injected.
 */
export const THEME_INIT_SCRIPT = `
(function () {
  try {
    var stored = localStorage.getItem("lumina-theme");
    var theme = stored || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    if (theme === "dark") document.documentElement.classList.add("dark");
  } catch (e) {}
})();
`;

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = useState<Theme>("light");

  useEffect(() => {
    // This reads back state an external system (the blocking inline script
    // in layout.tsx) already wrote to the DOM before React mounted — it is
    // exactly the "synchronize with an external system" case the rule
    // exists to allow, not a cascading-render risk.
    const isDark = document.documentElement.classList.contains("dark");
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTheme(isDark ? "dark" : "light");
  }, []);

  function toggleTheme() {
    setTheme((prev) => {
      const next: Theme = prev === "dark" ? "light" : "dark";
      document.documentElement.classList.toggle("dark", next === "dark");
      try {
        localStorage.setItem("lumina-theme", next);
      } catch {
        // localStorage can throw in privacy modes — theme just won't persist.
      }
      return next;
    });
  }

  return <ThemeContext.Provider value={{ theme, toggleTheme }}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used within a ThemeProvider");
  return ctx;
}
