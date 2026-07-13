"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { apiUrl } from "@/lib/api";
import type { Token } from "@/lib/types";

export function FreshnessBanner({ caseId, initialToken }: { caseId: string; initialToken: Token }) {
  const router = useRouter();
  const baselineRef = useRef(JSON.stringify(initialToken));
  const [stale, setStale] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    baselineRef.current = JSON.stringify(initialToken);
    setStale(false);
  }, [initialToken]);

  useEffect(() => {
    const interval = setInterval(async () => {
      try {
        const res = await fetch(apiUrl(`/cases/${caseId}/freshness`), { cache: "no-store" });
        if (!res.ok) return;
        const data: { token: Token } = await res.json();
        if (JSON.stringify(data.token) !== baselineRef.current) {
          setStale(true);
        }
      } catch {
        // network hiccup — try again on the next tick
      }
    }, 10_000);
    return () => clearInterval(interval);
  }, [caseId]);

  if (!stale) return null;

  async function handleRefresh() {
    setRefreshing(true);
    try {
      await fetch(apiUrl(`/cases/${caseId}/refresh`), { method: "POST" });
      router.refresh();
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <div className="flex items-center justify-between gap-3 border-b border-border bg-amber-50 px-4 py-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
      <span>Pipeline data has changed since this view was loaded.</span>
      <button
        onClick={handleRefresh}
        disabled={refreshing}
        className="font-medium underline underline-offset-2 disabled:opacity-50"
      >
        {refreshing ? "Refreshing…" : "Refresh now"}
      </button>
    </div>
  );
}
