"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

// Lets a page-level component render into a fixed slot in the root layout's
// header (see `app/layout.tsx`) instead of rendering its own header bar. This
// is what makes the case-view controls (nav toggle, file/chat pane toggles)
// appear IN the single top nav bar rather than in a header strip of their
// own — the slot div lives in the layout, which is not case-aware, and the
// content comes from the case page, which is.
//
// The slot starts and ends empty (`:empty` in the layout hides it via
// `empty:hidden`), so nothing needs to coordinate visibility beyond mounting
// and unmounting this component — leaving the case page removes the portaled
// nodes and the slot collapses on its own.
export function HeaderPortal({ target, children }: { target: string; children: React.ReactNode }) {
  const [el, setEl] = useState<HTMLElement | null>(null);

  useEffect(() => {
    setEl(document.getElementById(target));
  }, [target]);

  if (!el) return null;
  return createPortal(children, el);
}
