"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";

import { apiUrl } from "@/lib/api";

// Everything on the Reconciliation tab except the chat thread — Workspace's
// plan entries and ties, the findings list, the pending-question set — is
// server-rendered once per navigation. The orchestrator keeps writing after
// that, so without this the tab sits on whatever was true when it loaded:
// recon runs to completion, plan entries fill in, ties get confirmed, and none
// of it shows up until a manual reload.
//
// /recon/session's token is session.jsonl's mtime, appended on every
// orchestrator state commit (recon_session.freshness_token), so it moves
// exactly when there's something new to render. router.refresh() re-runs the
// server components in place and keeps client state — the chat thread's rows,
// the composer's draft, scroll position — unlike the full reload it replaces.
export function SessionAutoRefresh({
  caseId,
  token,
}: {
  caseId: string;
  token: number | null;
}) {
  const router = useRouter();
  const seenRef = useRef(token);

  // Re-baseline once the refreshed render lands, otherwise the next tick
  // compares against the pre-refresh token and fires a second refresh.
  useEffect(() => {
    seenRef.current = token;
  }, [token]);

  useEffect(() => {
    const interval = setInterval(async () => {
      try {
        const res = await fetch(apiUrl(`/cases/${caseId}/recon/session`), {
          cache: "no-store",
        });
        if (!res.ok) return;
        const data: { token: number | null } = await res.json();
        if (data.token !== seenRef.current) {
          seenRef.current = data.token;
          router.refresh();
        }
      } catch {
        // network hiccup — try again on the next tick
      }
    }, 5_000);
    return () => clearInterval(interval);
  }, [caseId, router]);

  return null;
}
