import { CaseSummary } from "@/components/case-summary";
import { EmptyState } from "@/components/empty-state";
import { Grid2c } from "@/components/p3/grid-2c";
import { MeasureBoard } from "@/components/p3/measure-board";
import { PatternBoard } from "@/components/p3/pattern-board";
import { PatternDetail } from "@/components/p3/pattern-detail";
import { ReconSummary } from "@/components/p4/recon-summary";
import { TieBoard } from "@/components/p4/tie-board";
import { TieDetail } from "@/components/p4/tie-detail";
import { TabNav } from "@/components/shell/tab-nav";
import { apiFetch } from "@/lib/api";
import { applyPatternFilters, siblingGroupFor } from "@/lib/p3";
import { applyTieFilters } from "@/lib/p4";
import type {
  CaseSummary as CaseSummaryData,
  MeasuresResponse,
  PatternDetail as PatternDetailData,
  PatternsResponse,
  ReconSummary as ReconSummaryData,
  TieDetail as TieDetailData,
  TiesResponse,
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

  let reconSummary: ReconSummaryData | null = null;
  if (tab === "overview" || tab === "reconciliation") {
    reconSummary = await apiFetch<ReconSummaryData>(`/cases/${id}/recon/summary`);
  }

  let reconciliationContent = null;
  if (tab === "reconciliation" && reconSummary) {
    const { ties: allTies } = await apiFetch<TiesResponse>(`/cases/${id}/recon/ties`);
    const filteredTies = applyTieFilters(allTies, sp);
    const tieTypes = Array.from(new Set(allTies.map((t) => t.tie_type))).sort();
    const files = Array.from(
      new Set(allTies.flatMap((t) => [t.lhs.source_file_name, t.rhs.source_file_name])),
    ).sort();

    let tieDetail: TieDetailData | null = null;
    if (sp.tie) {
      try {
        tieDetail = await apiFetch<TieDetailData>(`/cases/${id}/recon/ties/${sp.tie}`);
      } catch {
        tieDetail = null;
      }
    }

    reconciliationContent = (
      <>
        <TieBoard
          allTies={allTies}
          filteredTies={filteredTies}
          tieTypes={tieTypes}
          files={files}
          params={sp}
        />
        {tieDetail && <TieDetail caseId={id} detail={tieDetail} params={sp} />}
      </>
    );
  }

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
            {reconSummary && <ReconSummary summary={reconSummary} params={sp} />}
          </>
        )}
        {tab === "categorization" && (
          <>
            <CaseSummary summary={summary} params={sp} />
            {categorizationContent}
          </>
        )}
        {tab === "reconciliation" && (
          <>
            {reconSummary && <ReconSummary summary={reconSummary} params={sp} />}
            {reconciliationContent}
          </>
        )}
        {tab === "bugs" && <EmptyState message="No bugs yet — Bug Board lands in Phase ⑧." />}
      </div>
    </div>
  );
}
