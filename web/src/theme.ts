// Light, dark, or follow the system. Kept in localStorage and applied as
// <html data-theme="...">; with no attribute, style.css follows the system.

import { useSyncExternalStore } from "react";

export type Theme = "system" | "light" | "dark";
const KEY = "fathom-theme";
export const THEMES: Theme[] = ["system", "light", "dark"];

export function getTheme(): Theme {
  const t = localStorage.getItem(KEY);
  return t === "light" || t === "dark" ? t : "system";
}

export function applyTheme(t: Theme = getTheme()): void {
  if (t === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", t);
}

const listeners = new Set<() => void>();

export function setTheme(t: Theme): void {
  if (t === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, t);
  applyTheme(t);
  listeners.forEach((l) => l());
}

// The current theme, shared by every component that shows or changes it.
export function useTheme(): Theme {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    return () => listeners.delete(l);
  }, getTheme);
}

// Whether the screen is dark now: the choice, or the system's when unset.
const darkQuery = (): MediaQueryList | null =>
  typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null;

export function isDark(t: Theme = getTheme()): boolean {
  return t === "dark" || (t === "system" && (darkQuery()?.matches ?? false));
}

// The quick switch in the top bar: always flips what is on screen, so from
// "system" it picks the opposite of the system's mode. Settings → Appearance
// can set it back to follow the system.
export function toggleDark(): void {
  setTheme(isDark() ? "light" : "dark");
}

// Dark or not, following the system's changes too while the theme is "system".
export function useDark(): boolean {
  return useSyncExternalStore((l) => {
    listeners.add(l);
    const q = darkQuery();
    q?.addEventListener("change", l);
    return () => {
      listeners.delete(l);
      q?.removeEventListener("change", l);
    };
  }, () => isDark());
}

export const THEME_LABEL: Record<Theme, string> = {
  system: "◐ System",
  light: "☀ Light",
  dark: "☾ Dark",
};
