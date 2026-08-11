"use client";

import { useEffect, useState } from "react";

// globals.css already ships a full `.dark` token set and declares
// `@custom-variant dark (&:is(.dark *))`, so the whole theme turns on by
// putting one class on <html> — that's all this does. The stored choice is
// read back in the inline script in app/layout.tsx, which has to run before
// first paint or the page flashes light before hydration.
export function ThemeToggle() {
  // null until mounted: the server can't know the client's stored/system
  // preference, so rendering either icon during SSR would guarantee a
  // hydration mismatch. The button keeps its size so nothing shifts.
  const [dark, setDark] = useState<boolean | null>(null);

  useEffect(() => {
    setDark(document.documentElement.classList.contains("dark"));
  }, []);

  function toggle() {
    const next = !document.documentElement.classList.contains("dark");
    document.documentElement.classList.toggle("dark", next);
    try {
      localStorage.setItem("theme", next ? "dark" : "light");
    } catch {
      // private mode / storage disabled — the toggle still works for this
      // page, it just won't be remembered
    }
    setDark(next);
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      className="flex h-8 w-8 items-center justify-center rounded-md border border-border text-muted-foreground hover:bg-muted hover:text-foreground"
    >
      {dark === null ? null : dark ? (
        // sun — click to go light
        <svg
          width="15"
          height="15"
          viewBox="0 0 15 15"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.3"
          strokeLinecap="round"
          aria-hidden="true"
        >
          <circle cx="7.5" cy="7.5" r="3" />
          <path d="M7.5 1v1.5M7.5 12.5V14M14 7.5h-1.5M2.5 7.5H1M12.1 2.9l-1 1M3.9 11.1l-1 1M12.1 12.1l-1-1M3.9 3.9l-1-1" />
        </svg>
      ) : (
        // moon — click to go dark
        <svg
          width="15"
          height="15"
          viewBox="0 0 15 15"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.3"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M13 9.3A5.8 5.8 0 0 1 5.7 2 5.8 5.8 0 1 0 13 9.3Z" />
        </svg>
      )}
    </button>
  );
}
