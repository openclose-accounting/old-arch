"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { apiUrl } from "@/lib/api";

export function RefreshButton({ caseId }: { caseId: string }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);

  async function handleRefresh() {
    setPending(true);
    try {
      await fetch(apiUrl(`/cases/${caseId}/refresh`), { method: "POST" });
      router.refresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <Button variant="outline" size="sm" onClick={handleRefresh} disabled={pending}>
      {pending ? "Refreshing…" : "⟳ Refresh"}
    </Button>
  );
}
