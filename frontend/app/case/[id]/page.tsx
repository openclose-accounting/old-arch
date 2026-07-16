import { BugBoard } from "@/components/bugs/bug-board";
import { CaseSummary } from "@/components/case-summary";
import { JourneyPanel } from "@/components/journey/journey-panel";
import { DataList } from "@/components/p3/data-list";
import { MeasureBoard } from "@/components/p3/measure-board";
import { PatternDetail } from "@/components/p3/pattern-detail";
import { SourceFileDemo } from "@/components/p3/source-file-demo";
import { CoverageBoard } from "@/components/p4/coverage-board";
import { ExceptionsBoard } from "@/components/p4/exceptions-board";
import { ReconSummary } from "@/components/p4/recon-summary";
import { TieBoard } from "@/components/p4/tie-board";
import { TieDetail } from "@/components/p4/tie-detail";
import { DetailSheet } from "@/components/shell/detail-sheet";
import { FindingsBadge } from "@/components/shell/findings-badge";
import { FindingsPanel } from "@/components/shell/findings-panel";
import { TabNav } from "@/components/shell/tab-nav";
import { apiFetch } from "@/lib/api";
import { applyPatternFilters, defaultFileTab, mainSiblingGroup } from "@/lib/p3";
import { applyTieFilters } from "@/lib/p4";
import type {
  BugsResponse,
  CaseSummary as CaseSummaryData,
  CoverageResponse,
  ExceptionsResponse,
  FindingsResponse,
  Journey,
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

  // cheap when fresh (served straight off disk), and the badge shows on
  // every tab
  const findings = await apiFetch<FindingsResponse>(`/cases/${id}/findings`);

  // reachable from any tab, not tab-scoped (audit-ui-shared.md §Transaction
  // Journey: "not a tab — a slide-over panel reachable from any transaction_id"),
  // and rendered together with Transaction Template Information below in one
  // shared DetailSheet — selecting a cell in Source File Demo can open both
  // at once.
  let journey: Journey | null = null;
  if (sp.txn) {
    try {
      journey = await apiFetch<Journey>(`/cases/${id}/transactions/${sp.txn}`);
    } catch {
      journey = null;
    }
  }

  let detail: PatternDetailData | null = null;
  if (sp.pattern) {
    try {
      detail = await apiFetch<PatternDetailData>(`/cases/${id}/patterns/${sp.pattern}`);
    } catch {
      detail = null;
    }
  }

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

    const { exceptions } = await apiFetch<ExceptionsResponse>(`/cases/${id}/recon/exceptions`);
    const coverage = await apiFetch<CoverageResponse>(`/cases/${id}/recon/coverage`);

    reconciliationContent = (
      <>
        <TieBoard
          allTies={allTies}
          filteredTies={filteredTies}
          tieTypes={tieTypes}
          files={files}
          params={sp}
        />
        <ExceptionsBoard caseId={id} exceptions={exceptions} params={sp} />
        <CoverageBoard coverage={coverage} params={sp} />
        {tieDetail && <TieDetail caseId={id} detail={tieDetail} params={sp} />}
      </>
    );
  }

  let categorizationContent = null;
  if (tab === "categorization") {
    const { patterns: allPatterns } = await apiFetch<PatternsResponse>(`/cases/${id}/patterns`);
    const filteredPatterns = applyPatternFilters(allPatterns, sp);
    const files = summary.by_file.map((f) => f.source_file_name);

    let measures: MeasuresResponse | null = null;
    if (sp.group === "measure") {
      measures = await apiFetch<MeasuresResponse>(`/cases/${id}/measures`);
    }

    // Source File Demo is always on screen, like Data List — falls back to
    // the case's first file+tab when nothing's been explicitly selected yet.
    const gridSelection =
      sp.grid_file && sp.grid_tab ? { fileName: sp.grid_file, tab: sp.grid_tab } : defaultFileTab(allPatterns);
    const grid = gridSelection
      ? {
          fileName: gridSelection.fileName,
          tab: gridSelection.tab,
          siblings: mainSiblingGroup(allPatterns, gridSelection.fileName, gridSelection.tab),
        }
      : null;

    categorizationContent = (
      <>
        {measures ? (
          <MeasureBoard caseId={id} measures={measures} allPatterns={allPatterns} files={files} params={sp} />
        ) : (
          <DataList
            caseId={id}
            allPatterns={allPatterns}
            filteredPatterns={filteredPatterns}
            files={files}
            params={sp}
          />
        )}
        {grid && (
          <SourceFileDemo
            caseId={id}
            fileName={grid.fileName}
            tab={grid.tab}
            siblings={grid.siblings}
            initialColumn={sp.column}
            params={sp}
          />
        )}
      </>
    );
  }

  return (
    <div>
      <TabNav
        activeTab={tab}
        params={sp}
        right={<FindingsBadge summary={findings.summary} params={sp} />}
      />
      <div className="space-y-4 p-4">
        {tab === "overview" && (
          <>
            <CaseSummary summary={summary} params={sp} />
            {reconSummary && <ReconSummary summary={reconSummary} params={sp} />}
          </>
        )}
        {tab === "categorization" && (
          <>
            <CaseSummary summary={summary} params={sp} title="Categorization Summary" />
            {categorizationContent}
          </>
        )}
        {tab === "reconciliation" && (
          <>
            {reconSummary && <ReconSummary summary={reconSummary} params={sp} />}
            {reconciliationContent}
          </>
        )}
        {tab === "bugs" && (
          <BugBoard
            caseId={id}
            bugsResponse={await apiFetch<BugsResponse>(`/cases/${id}/bugs`)}
            params={sp}
          />
        )}
      </div>
      {(detail || journey) && (
        <DetailSheet params={sp}>
          {detail && <PatternDetail caseId={id} detail={detail} params={sp} />}
          {journey && <JourneyPanel journey={journey} params={sp} />}
        </DetailSheet>
      )}
      {sp.findings && <FindingsPanel findings={findings} params={sp} />}
    </div>
  );
}
