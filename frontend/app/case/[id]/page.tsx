import { CaseSummary } from "@/components/case-summary";
import { EmptyState } from "@/components/empty-state";
import { TabNav } from "@/components/shell/tab-nav";
import { apiFetch } from "@/lib/api";
import type { CaseSummary as CaseSummaryData } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

export default async function CasePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  // single-value assumption per key — this app never repeats a query key
  searchParams: Promise<QueryParams>;
}) {
  const { id } = await params;
  const sp = await searchParams;
  const tab = sp.tab ?? "overview";

  const summary = await apiFetch<CaseSummaryData>(`/cases/${id}/case-summary`);

  return (
    <div>
      <TabNav activeTab={tab} params={sp} />
      <div className="space-y-4 p-4">
        {tab === "overview" && (
          <>
            <CaseSummary summary={summary} params={sp} />
            <EmptyState message="Reconciliation summary — lands in Phase ④." />
          </>
        )}
        {tab === "categorization" && (
          <>
            <CaseSummary summary={summary} params={sp} />
            <EmptyState message="Pattern Board — lands in Phase ③." />
          </>
        )}
        {tab === "reconciliation" && (
          <EmptyState message="Reconciliation board — lands in Phase ④." />
        )}
        {tab === "bugs" && <EmptyState message="No bugs yet — Bug Board lands in Phase ⑧." />}
      </div>
    </div>
  );
}
