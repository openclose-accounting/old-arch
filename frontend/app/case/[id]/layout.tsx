import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { CaseSwitcher } from "@/components/shell/case-switcher";
import { FreshnessBanner } from "@/components/shell/freshness-banner";
import { RefreshButton } from "@/components/shell/refresh-button";
import { ThemeToggle } from "@/components/shell/theme-toggle";
import { apiFetch } from "@/lib/api";
import type { CasesResponse, FreshnessResponse } from "@/lib/types";

export default async function CaseLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const { cases } = await apiFetch<CasesResponse>("/cases");
  if (!cases.includes(id)) {
    notFound();
  }
  const { token } = await apiFetch<FreshnessResponse>(`/cases/${id}/freshness`);

  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between border-b border-border px-4 py-3">
        <div className="flex items-center gap-2 text-sm">
          <span className="font-semibold">tax audit</span>
          <span className="text-muted-foreground">— case:</span>
          <CaseSwitcher cases={cases} currentId={id} />
        </div>
        <div className="flex items-center gap-2">
          <ThemeToggle />
          <RefreshButton caseId={id} />
        </div>
      </header>
      <FreshnessBanner caseId={id} initialToken={token} />
      {children}
    </div>
  );
}
