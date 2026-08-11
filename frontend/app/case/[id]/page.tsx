import { notFound } from "next/navigation";

import { CaseHeader } from "@/components/workspace/case-header";
import { ChatPane } from "@/components/workspace/chat-pane";
import { FilePane } from "@/components/workspace/file-pane";
import {
  AuditSheet,
  ReconSheet,
  TransactionSheet,
} from "@/components/workspace/sheets";
import { WorkspacePane } from "@/components/workspace/workspace-pane";
import { ApiError } from "@/lib/api/client";
import { getCase, listSessions } from "@/lib/api/cases";
import { getChat } from "@/lib/api/chat";
import { getFileDemo, listFiles } from "@/lib/api/files";
import { getAuditTrail, getTransaction } from "@/lib/api/records";
import {
  getRecon,
  getWorkspace,
  listFindings,
  listQuestions,
} from "@/lib/api/workspace";
import {
  isChatOpen,
  isFilePaneOpen,
  parseAuditParam,
  type QueryParams,
} from "@/lib/url";
import { cn } from "@/lib/utils";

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

  let detail;
  try {
    detail = await getCase(id);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }

  // Independent of each other — one round of parallel fetches, not a waterfall.
  const [{ files }, { sessions }, workspace, { questions }, findings] = await Promise.all([
    listFiles(id),
    listSessions(id),
    getWorkspace(id),
    listQuestions(id, "open"),
    listFindings(id),
  ]);

  // Both panes default to their first entry rather than to empty: a workspace
  // that shows nothing until you pick something reads as broken.
  const selectedFile = files.find((f) => f.file_id === sp.file) ?? files[0] ?? null;
  const liveSessions = sessions.filter((s) => s.phase !== "deleted");
  const sessionId =
    liveSessions.find((s) => s.session_id === sp.session)?.session_id ??
    liveSessions[0]?.session_id ??
    null;

  const [demo, chat] = await Promise.all([
    selectedFile ? getFileDemo(id, selectedFile.file_id) : Promise.resolve(null),
    sessionId ? getChat(id, sessionId) : Promise.resolve(null),
  ]);

  // At most one overlay, so at most one of these fetches happens.
  const auditRef = parseAuditParam(sp.audit);
  const [recon, txn, audit] = await Promise.all([
    sp.recon ? getRecon(id, sp.recon) : Promise.resolve(null),
    sp.txn ? getTransaction(id, sp.txn) : Promise.resolve(null),
    auditRef ? getAuditTrail(id, auditRef) : Promise.resolve(null),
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
    <div className="flex h-screen flex-col overflow-hidden">
      <CaseHeader
        detail={detail}
        sessions={sessions}
        currentSession={sessionId}
        params={sp}
      />

      <div
        className={cn("grid flex-1 overflow-hidden", columns)}
      >
        {filesOpen && (
          <FilePane
            caseId={id}
            files={files}
            selected={selectedFile}
            demo={demo}
            params={sp}
          />
        )}

        <WorkspacePane
          plan={workspace.plan}
          recons={workspace.recons}
          questions={questions}
          findings={findings.findings}
          params={sp}
        />

        {chatOpen && (
          <ChatPane caseId={id} sessionId={sessionId} initial={chat} params={sp} />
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
