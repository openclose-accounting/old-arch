"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { hrefWithTab, type QueryParams } from "@/lib/url";

const TABS = [
  { key: "overview", label: "Overview" },
  { key: "reconciliation", label: "Reconciliation" },
  { key: "categorization", label: "Categorization" },
] as const;

// The three tabs used to sit in the shell as an always-visible row. They're
// behind an icon-only menu button now, but the row is kept at exactly its old
// height — hence the button's explicit h-9 (36px, what py-2 around a text-sm
// line used to come to) rather than letting a 14px icon collapse it: the
// Reconciliation tab sizes its pane group with a hardcoded
// h-[calc(100vh-142px)] in app/case/[id]/page.tsx, so a shorter row here
// would leave a dead strip under that tab.
//
// Nothing on screen names the current tab anymore (deliberate — the button is
// icon-only), so the active label lives in the button's aria-label and in the
// menu's bolded item.
export function TabNav({
  activeTab,
  params,
}: {
  activeTab: string;
  params: QueryParams;
}) {
  const [open, setOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const activeLabel = TABS.find((t) => t.key === activeTab)?.label ?? activeTab;

  // Close on outside click and on Escape — the menu overlays page content
  // (the recon pane group included), so it can't be left stuck open.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: MouseEvent) {
      if (!menuRef.current?.contains(e.target as Node)) setOpen(false);
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <nav className="flex items-center gap-2 border-b border-border px-4">
      <div ref={menuRef} className="relative">
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label={`Sections — current: ${activeLabel}`}
          onClick={() => setOpen((v) => !v)}
          className="-ml-1 flex h-9 w-9 items-center justify-center rounded-md text-foreground hover:bg-muted"
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 14 14"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <path d="M1.5 3.5h11M1.5 7h11M1.5 10.5h11" />
          </svg>
        </button>

        {open && (
          <div
            role="menu"
            className="absolute left-0 top-full z-50 mt-1 min-w-44 overflow-hidden rounded-md border border-border bg-background py-1 shadow-md"
          >
            {TABS.map((tab) => {
              const isActive = tab.key === activeTab;
              return (
                <Link
                  key={tab.key}
                  role="menuitem"
                  href={hrefWithTab(params, tab.key)}
                  onClick={() => setOpen(false)}
                  className={
                    "block px-3 py-1.5 text-sm hover:bg-muted " +
                    (isActive ? "font-medium text-foreground" : "text-muted-foreground")
                  }
                >
                  {tab.label}
                </Link>
              );
            })}
          </div>
        )}
      </div>
    </nav>
  );
}
