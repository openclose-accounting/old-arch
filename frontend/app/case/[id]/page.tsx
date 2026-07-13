import { CaseSummary } from "@/components/case-summary";
import { EmptyState } from "@/components/empty-state";
import { Grid2c } from "@/components/p3/grid-2c";
import { MeasureBoard } from "@/components/p3/measure-board";
import { PatternBoard } from "@/components/p3/pattern-board";
import { PatternDetail } from "@/components/p3/pattern-detail";
import { TabNav } from "@/components/shell/tab-nav";
import { apiFetch } from "@/lib/api";
import { applyPatternFilters, siblingGroupFor } from "@/lib/p3";
import type {
  CaseSummary as CaseSummaryData,
  MeasuresResponse,
  PatternDetail as PatternDetailData,
  PatternsResponse,
} from "@/lib/types";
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

  let categorizationContent = null;
  if (tab === "categorization") {
    const { patterns: allPatterns } = await apiFetch<PatternsResponse>(`/cases/${id}/patterns`);
    const filteredPatterns = applyPatternFilters(allPatterns, sp);
    const files = summary.by_file.map((f) => f.source_file_name);

    let detail: PatternDetailData | null = null;
    if (sp.pattern) {
      try {
        detail = await apiFetch<PatternDetailData>(`/cases/${id}/patterns/${sp.pattern}`);
      } catch {
        detail = null;
      }
    }

    let measures: MeasuresResponse | null = null;
    if (sp.group === "measure") {
      measures = await apiFetch<MeasuresResponse>(`/cases/${id}/measures`);
    }

    const grid =
      sp.grid_file && sp.grid_tab
        ? { fileName: sp.grid_file, tab: sp.grid_tab, siblings: siblingGroupFor(allPatterns, sp.grid_file, sp.grid_tab) }
        : null;

    categorizationContent = (
      <>
        {measures ? (
          <MeasureBoard caseId={id} measures={measures} allPatterns={allPatterns} params={sp} />
        ) : (
          <PatternBoard
            caseId={id}
            allPatterns={allPatterns}
            filteredPatterns={filteredPatterns}
            files={files}
            params={sp}
          />
        )}
        {grid && (
          <Grid2c
            caseId={id}
            fileName={grid.fileName}
            tab={grid.tab}
            siblings={grid.siblings}
            initialColumn={sp.column}
            params={sp}
          />
        )}
        {detail && <PatternDetail detail={detail} params={sp} />}
      </>
    );
  }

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
            {categorizationContent}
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
