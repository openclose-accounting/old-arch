import Link from "next/link";

import { BugBoard } from "@/components/bugs/bug-board";
import { CaseSummary } from "@/components/case-summary";
import { JourneyPanel } from "@/components/journey/journey-panel";
import { ActionsPanel } from "@/components/overview/actions-panel";
import { DataList } from "@/components/p3/data-list";
import { MeasureBoard } from "@/components/p3/measure-board";
import { PatternDetail } from "@/components/p3/pattern-detail";
import { SourceFileDemo } from "@/components/p3/source-file-demo";
import { ChatPanel } from "@/components/p3recon/chat-panel";
import { FilePane } from "@/components/p3recon/file-pane";
import { NoReconSession } from "@/components/p3recon/no-recon-session";
import { Workspace } from "@/components/p3recon/workspace";
import { ReconSummary } from "@/components/p4/recon-summary";
import { DetailSheet } from "@/components/shell/detail-sheet";
import { FindingsBadge } from "@/components/shell/findings-badge";
import { FindingsPanel } from "@/components/shell/findings-panel";
import { TabNav } from "@/components/shell/tab-nav";
import { apiFetch } from "@/lib/api";
import { applyPatternFilters, defaultFileTab, mainSiblingGroup } from "@/lib/p3";
import type { ChatRow, P3ReconFollowups, P3ReconSession, P3ReconTie } from "@/lib/p3recon-types";
import type {
  BugsResponse,
  CaseFilesResponse,
  CaseSummary as CaseSummaryData,
  FileDemoResponse,
  FindingsResponse,
  Journey,
  MeasuresResponse,
  PatternDetail as PatternDetailData,
  PatternsResponse,
  ReconSummary as ReconSummaryData,
} from "@/lib/types";
import { hrefTogglingChat, hrefTogglingFilePane, type QueryParams } from "@/lib/url";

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

  // the old p4 recon summary — kept for Overview only (audit-ui-shared.md:
  // "Overview = Case Summary + Recon Summary stacked"); the Reconciliation
  // tab itself now renders the new p3-recon session view below. Lives at
  // /recon-legacy/* now that /recon/* is the new session's canonical path
  // (task.md precondition 0 — the two numberings never share a route).
  let reconSummary: ReconSummaryData | null = null;
  if (tab === "overview") {
    reconSummary = await apiFetch<ReconSummaryData>(`/cases/${id}/recon-legacy/summary`);
  }

  // docs/frontend/specs.md follow-up — the reconciliation view is a plain
  // flex row of columns (file demo · merged plan/tie workspace · chat), the
  // first toggled via ?file_pane=0 and the last via ?chat=1. No overlay, no
  // drag-to-resize library — each is a normal flex-1 child, so showing/hiding
  // one just changes how many ways the row splits; flexbox does the reflow.
  // Coverage plan and tie workspace are one component (Workspace, which
  // nests each plan entry's tie as a visible child) rather than a separate
  // plan strip above a separate tie list.
  let reconciliationContent = null;
  if (tab === "reconciliation") {
    let session: P3ReconSession | null = null;
    try {
      session = await apiFetch<P3ReconSession>(`/cases/${id}/recon/session`);
    } catch {
      session = null;
    }

    if (session) {
      const [followups, filesResp] = await Promise.all([
        apiFetch<P3ReconFollowups>(`/cases/${id}/recon/followups`),
        apiFetch<CaseFilesResponse>(`/cases/${id}/files`),
      ]);

      const ties = (
        await Promise.all(
          session.confirmed.map((tieId) =>
            apiFetch<P3ReconTie>(`/cases/${id}/recon/ties/${tieId}`).catch(() => null),
          ),
        )
      ).filter((t): t is P3ReconTie => t !== null);

      const filePaneOpen = sp.file_pane !== "0";
      const reconFile = sp.recon_file ?? filesResp.files[0]?.file;
      let fileDemo: FileDemoResponse | null = null;
      if (filePaneOpen && reconFile) {
        try {
          fileDemo = await apiFetch<FileDemoResponse>(
            `/cases/${id}/files/${encodeURIComponent(reconFile)}/demo`,
          );
        } catch {
          fileDemo = null;
        }
      }

      const chatOpen = sp.chat === "1";
      const chat = chatOpen
        ? await apiFetch<{ rows: ChatRow[] }>(`/cases/${id}/recon/chat`).catch(() => ({ rows: [] }))
        : null;

      reconciliationContent = (
        <div className="flex h-full flex-col">
          <div className="flex items-center justify-between border-b border-border px-3 py-1.5">
            <Link
              href={hrefTogglingFilePane(sp)}
              className="rounded-md border border-border px-3 py-1 text-xs hover:bg-muted"
            >
              {filePaneOpen ? "Hide files" : "Files"}
            </Link>
            <Link
              href={hrefTogglingChat(sp)}
              className="rounded-md border border-border px-3 py-1 text-xs hover:bg-muted"
            >
              {chatOpen ? "Hide chat" : "Chat"}
            </Link>
          </div>
          <div className="flex flex-1 overflow-hidden">
            {filePaneOpen && (
              <div className="min-w-0 flex-1 overflow-y-auto border-r border-border p-3">
                <FilePane files={filesResp.files} selected={reconFile} demo={fileDemo} params={sp} />
              </div>
            )}
            <div className="min-w-0 flex-1 overflow-y-auto p-3">
              <Workspace session={session} ties={ties} findings={followups.findings} />
            </div>
            {chatOpen && chat && (
              <div className="min-w-0 flex-1 border-l border-border">
                <ChatPanel
                  caseId={id}
                  initialRows={chat.rows}
                  pendingQuestions={session.pending_questions}
                  files={filesResp.files}
                />
              </div>
            )}
          </div>
        </div>
      );
    } else {
      reconciliationContent = <NoReconSession caseId={id} />;
    }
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
      {tab === "reconciliation" ? (
        // the resizable pane group needs a bounded height to scroll its
        // panes internally instead of the whole page — unlike the other
        // tabs, which stay in normal document flow.
        <div className="h-[calc(100vh-142px)] border-t border-border">{reconciliationContent}</div>
      ) : (
        <div className="space-y-4 p-4">
          {tab === "overview" && (
            <>
              <CaseSummary summary={summary} params={sp} />
              {reconSummary && <ReconSummary summary={reconSummary} params={sp} />}
              <ActionsPanel caseId={id} />
            </>
          )}
          {tab === "categorization" && (
            <>
              <CaseSummary summary={summary} params={sp} title="Categorization Summary" />
              {categorizationContent}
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
      )}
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
