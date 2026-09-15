import { notFound } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import { CaseDataView } from "@/components/workspace/case-data-view";
import { CaseHeader } from "@/components/workspace/case-header";
import { ChatPane } from "@/components/workspace/chat-pane";
import { ContentToolbar } from "@/components/workspace/content-toolbar";
import { FilePane } from "@/components/workspace/file-pane";
import { NavSheet } from "@/components/workspace/nav-sheet";
import {
  AuditSheet,
  ReconSheet,
  TransactionSheet,
} from "@/components/workspace/sheets";
import { WorkspacePane } from "@/components/workspace/workspace-pane";
import { ApiError } from "@/lib/api/client";
import { getCase, listSessions } from "@/lib/api/cases";
import { getFileDemo, listFiles } from "@/lib/api/files";
import { getAuditTrail, listTransactions, getTransaction } from "@/lib/api/records";
import {
  DEMO_RELATIONSHIPS,
  DEMO_TRANSACTIONS,
  DEMO_WORKSPACE,
  demoChat,
} from "@/lib/demo/mock-workspace";
import type { QuestionRow } from "@/lib/types";
import {
  isCaseDataView,
  isChatOpen,
  isFilePaneOpen,
  isNavOpen,
  parseAuditParam,
  type QueryParams,
} from "@/lib/url";
import { cn } from "@/lib/utils";

// DEMO-VIDEO BRANCH ONLY: the workspace (recon plan + reconciliations) and chat
// panes below render hardcoded fixtures from `lib/demo/mock-workspace.ts`
// instead of the real `getWorkspace` / `listQuestions` / `getChat` /
// `getRelationship` calls, so a case looks fully reconciled on camera
// regardless of what's genuinely been uploaded. The Findings feed is dropped
// from the workspace pane entirely rather than mocked. The file pane stays
// wired to the real API — uploads there are real. Revert before merging this
// branch anywhere it isn't just for recording a demo.

// The whole product on one page: file · work · chat, with overlays.
//
// No tabs. Every sub-surface is a URL parameter, so each pane's state is
// linkable and the back button behaves.

export default async function CasePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<QueryParams>;
}) {
  const { id } = await params;
  const sp = await searchParams;
  const { orgRole } = await auth();

  let detail;
  try {
    detail = await getCase(id);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }

  // WAVE 1 — everything answerable from the URL alone.
  //
  // The three overlay fetches at the bottom used to be a third wave of their
  // own, after the chat/demo wave below. They never needed to be: each one is
  // keyed by a search param this function already has, so waiting on `files`
  // and `sessions` first bought nothing and cost a full serial round trip to
  // the database on every navigation that had an overlay open. Only the wave
  // below genuinely depends on this one — it needs the DEFAULT file and
  // session, which are whichever came back first here.
  //
  // At most one overlay is ever open, so at most one of the last three is a
  // real request; the rest resolve instantly.
  const auditRef = parseAuditParam(sp.audit);
  const [
    { files },
    { sessions },
    workspace,
    { questions },
    recon,
    txn,
    audit,
  ] = await Promise.all([
    listFiles(id),
    listSessions(id),
    Promise.resolve(DEMO_WORKSPACE),
    Promise.resolve({ questions: [] as QuestionRow[] }),
    Promise.resolve(sp.recon ? (DEMO_RELATIONSHIPS[sp.recon] ?? null) : null),
    // Demo transaction ids (the unmatched lines in a mocked recon sheet) resolve
    // from the fixture; any real id (from a genuinely uploaded/extracted file)
    // still hits the real backend.
    sp.txn
      ? DEMO_TRANSACTIONS[sp.txn]
        ? Promise.resolve(DEMO_TRANSACTIONS[sp.txn])
        : getTransaction(id, sp.txn)
      : Promise.resolve(null),
    auditRef ? getAuditTrail(id, auditRef) : Promise.resolve(null),
  ]);

  // Both panes default to their first entry rather than to empty: a workspace
  // that shows nothing until you pick something reads as broken.
  const selectedFile = files.find((f) => f.file_id === sp.file) ?? files[0] ?? null;
  const liveSessions = sessions.filter((s) => s.phase !== "deleted");
  const sessionId =
    liveSessions.find((s) => s.session_id === sp.session)?.session_id ??
    liveSessions[0]?.session_id ??
    null;

  const dataView = isCaseDataView(sp);

  // WAVE 2 — the only fetches that genuinely cannot start until wave 1 lands,
  // because each is keyed by a record wave 1 chose: the selected (or default)
  // file, and the selected (or default) session.
  //
  // The transaction list is only ever needed in the Case Data view — the chat
  // view's `FilePane` shows the raw grid, never the extracted rows.
  const [demo, chat, transactions] = await Promise.all([
    selectedFile ? getFileDemo(id, selectedFile.file_id) : Promise.resolve(null),
    Promise.resolve(dataView ? null : sessionId ? demoChat(sessionId) : null),
    dataView && selectedFile
      ? listTransactions(id, selectedFile.file_id)
      : Promise.resolve(null),
  ]);

  const chatOpen = isChatOpen(sp);
  const filesOpen = isFilePaneOpen(sp);

  // Two independent toggles, so four layouts. Spelled out rather than composed from
  // fragments because Tailwind only ships classes it can see written down — a template
  // string assembled at runtime produces a grid with no columns at all.
  const columns = filesOpen
    ? chatOpen
      ? "grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,0.9fr)]"
      : "grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]"
    : chatOpen
      ? "grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]"
      : "grid-cols-[minmax(0,1fr)]";

  return (
    <div className="flex h-[calc(100dvh-var(--app-header-h))] flex-col overflow-hidden">
      <CaseHeader detail={detail} params={sp} />

      {/* The nav sheet is a flex sibling of the view below it, not an overlay —
          opening it pushes the chat/Case Data content over rather than covering
          it, the same way `filesOpen`/`chatOpen` already resize their layout
          instead of floating above it. */}
      <div className="flex flex-1 overflow-hidden">
        {isNavOpen(sp) && (
          <NavSheet
            detail={detail}
            sessions={sessions}
            currentSession={sessionId}
            params={sp}
            isAdmin={orgRole === "org:admin"}
          />
        )}

        {dataView ? (
          <CaseDataView
            caseId={id}
            files={files}
            selected={selectedFile}
            demo={demo}
            transactions={transactions?.transactions ?? []}
            params={sp}
            isAdmin={orgRole === "org:admin"}
          />
        ) : (
          <div className="flex flex-1 flex-col overflow-hidden">
            {/* Portals its toggles into the app header — see `content-toolbar.tsx`. */}
            <ContentToolbar params={sp} />
            <div className={cn("grid flex-1 overflow-hidden", columns)}>
              {filesOpen && (
                <FilePane
                  caseId={id}
                  files={files}
                  selected={selectedFile}
                  demo={demo}
                  params={sp}
                  isAdmin={orgRole === "org:admin"}
                />
              )}

              <WorkspacePane
                plan={workspace.plan}
                relationships={workspace.relationships}
                questions={questions}
                params={sp}
                caseId={id}
                sessionId={sessionId}
              />

              {chatOpen && (
                <ChatPane caseId={id} sessionId={sessionId} initial={chat} params={sp} />
              )}
            </div>
          </div>
        )}
      </div>

      {recon && <ReconSheet recon={recon} params={sp} />}
      {txn && <TransactionSheet txn={txn} params={sp} />}
      {audit && auditRef && (
        <AuditSheet
          entries={audit.entries}
          ref_type={auditRef.ref_type}
          ref_id={auditRef.ref_id}
          params={sp}
        />
      )}
    </div>
  );
}
