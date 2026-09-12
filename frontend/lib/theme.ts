// Light/dark, applied by toggling the `dark` class Tailwind's custom variant
// keys off (`app/globals.css`: `@custom-variant dark (&:is(.dark *))`).
// "system" follows the OS and is the default; explicit light/dark override it
// until the user picks "System" again.
//
// Per-device, not per-account: this is `localStorage` only, deliberately —
// there is no backend round trip and no `users` column for it. A device
// preference like this one is exactly what `localStorage` is for; syncing it
// across devices is a different feature nobody asked for yet.

export type Theme = "light" | "dark" | "system";

export const THEME_STORAGE_KEY = "theme";

function isTheme(value: string | null): value is Theme {
  return value === "light" || value === "dark" || value === "system";
}

function systemPrefersDark(): boolean {
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function resolveTheme(theme: Theme): "light" | "dark" {
  return theme === "system" ? (systemPrefersDark() ? "dark" : "light") : theme;
}

/** Toggles the class the whole app's `dark:` styles key off. Safe to call
 *  repeatedly — it is the one place that touches `document.documentElement`. */
export function applyTheme(theme: Theme): void {
  document.documentElement.classList.toggle("dark", resolveTheme(theme) === "dark");
}

export function getStoredTheme(): Theme {
  if (typeof window === "undefined") return "system";
  const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
  return isTheme(stored) ? stored : "system";
}

export function setStoredTheme(theme: Theme): void {
  window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  applyTheme(theme);
}

// Inlined into a <script> as the first thing in <body> (`app/layout.tsx`), so
// it runs and sets the class BEFORE the browser paints anything else — a
// script tag here executes synchronously, blocking rendering of what follows
// it, which is exactly what avoids a flash of the wrong theme on load.
// Kept as a plain string rather than a stringified function so it stays
// readable as ordinary JS, not a function body with its closure stripped.
export const THEME_BOOT_SCRIPT = `(function(){try{
var t=window.localStorage.getItem("${THEME_STORAGE_KEY}");
if(t!=="light"&&t!=="dark"&&t!=="system")t="system";
var dark=t==="dark"||(t==="system"&&window.matchMedia("(prefers-color-scheme: dark)").matches);
document.documentElement.classList.toggle("dark",dark);
}catch(e){}})();`;
