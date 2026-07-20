"use client";

import { useEffect, useRef, useState } from "react";

import { apiUrl } from "@/lib/api";
import type { ChatRow, PendingQuestion } from "@/lib/p3recon-types";
import type { CaseFileRow } from "@/lib/types";
import { cn } from "@/lib/utils";

import { MentionComposer } from "./mention-composer";
import { QuestionCard } from "./question-card";

const QUESTION_MARKER = /^\[(q-[\w-]+)\]\s*/;

// The reconciliation tab's chat pane — a conventional left/right bubble
// thread (human on the right) rather than a slide-over. An agent message
// that opens with the "[q-NN] ..." marker (the real format seen in
// cases/chua-a-2026-02/p3/session-0/log/chat.jsonl) renders as an
// interactive QuestionCard instead of a plain bubble as long as that
// question is still open in session.pending_questions; answered/stale
// questions render as normal history. Sending is optimistic — POST
// /recon/chat appends to events_inbox.jsonl immediately, but the confirmed
// row only shows up once the orchestrator (not running continuously in
// this dev setup) drains it into chat.jsonl, so a locally-echoed row is
// marked pending until then.
export function ChatPanel({
  caseId,
  initialRows,
  pendingQuestions,
  files,
}: {
  caseId: string;
  initialRows: ChatRow[];
  pendingQuestions: PendingQuestion[];
  files: CaseFileRow[];
}) {
  const [rows, setRows] = useState(initialRows);
  const [resolvedIds, setResolvedIds] = useState<Set<string>>(new Set());
  const [creatingSession, setCreatingSession] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const confirmedCountRef = useRef(initialRows.length);

  useEffect(() => {
    const interval = setInterval(async () => {
      try {
        const res = await fetch(apiUrl(`/cases/${caseId}/recon/chat?since=${confirmedCountRef.current}`), {
          cache: "no-store",
        });
        if (!res.ok) return;
        const data: { rows: ChatRow[] } = await res.json();
        if (data.rows.length > 0) {
          confirmedCountRef.current += data.rows.length;
          setRows((prev) => [...prev.filter((r) => !r._pending), ...data.rows]);
        }
      } catch {
        // network hiccup — try again on the next tick
      }
    }, 5_000);
    return () => clearInterval(interval);
  }, [caseId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: "end" });
  }, [rows.length]);

  const openQuestions = new Map(
    pendingQuestions.filter((q) => q.status === "open" && !resolvedIds.has(q.question_id)).map((q) => [q.question_id, q]),
  );

  // Not every open question has a "[q-NN] ..." announcement in the chat
  // history yet (e.g. q-02 in the chua fixture — a cross-tie escalation
  // whose origin is xtie-001, not a chat row) — those still need a card, so
  // any open question the row scan below doesn't match gets one appended
  // after the history instead of silently never surfacing.
  const matchedQuestionIds = new Set<string>();

  const messageRows = rows.map((row, idx) => {
    const text = typeof row.text === "string" ? row.text : undefined;
    const match = text?.match(QUESTION_MARKER);
    const questionId = match?.[1];
    const openQuestion = questionId ? openQuestions.get(questionId) : undefined;
    const isHuman = row.speaker === "human";

    if (openQuestion && text) {
      matchedQuestionIds.add(openQuestion.question_id);
      return (
        <div key={idx} className="flex justify-start">
          <QuestionCard
            caseId={caseId}
            questionId={openQuestion.question_id}
            text={text.replace(QUESTION_MARKER, "")}
            onResolved={() => setResolvedIds((prev) => new Set(prev).add(openQuestion.question_id))}
          />
        </div>
      );
    }

    return (
      <div key={idx} className={cn("flex", isHuman ? "justify-end" : "justify-start")}>
        <div
          className={cn(
            "max-w-[85%] rounded-lg px-3 py-2 text-sm",
            isHuman ? "bg-foreground text-background" : "bg-muted text-foreground",
            Boolean(row._pending) && "opacity-60",
          )}
        >
          <div className={cn("text-[10px] opacity-70", isHuman && "text-right")}>
            {row._pending ? "sending…" : `${row.speaker ?? "—"} · ${String(row.ts ?? "").slice(11, 19)}`}
          </div>
          <div className="mt-0.5 whitespace-pre-wrap">{text ?? JSON.stringify(row)}</div>
        </div>
      </div>
    );
  });

  const unannouncedOpenQuestions = Array.from(openQuestions.values()).filter(
    (q) => !matchedQuestionIds.has(q.question_id),
  );

  // POST /recon/new-session mints a genuinely blank
  // cases/{id}/p3/session-<N+1>/ — no plan/ties/case-memory carried over,
  // no reconciliation done at all yet — unless the current session is
  // already blank (no chat activity), in which case the backend just stays
  // on it rather than minting an unused number. A full reload (not
  // router.refresh) picks up the new session cleanly, including resetting
  // this component's own rows/resolvedIds state, which a soft refresh
  // wouldn't touch since they're only seeded from initialRows on first
  // mount.
  async function startNewChat() {
    setCreatingSession(true);
    try {
      await fetch(apiUrl(`/cases/${caseId}/recon/new-session`), { method: "POST" });
      window.location.reload();
    } catch {
      setCreatingSession(false);
    }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-border px-3 py-2">
        <span className="text-sm font-medium text-foreground">Chat</span>
        <button
          type="button"
          onClick={startNewChat}
          disabled={creatingSession}
          className="rounded-md border border-border px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
        >
          {creatingSession ? "Starting…" : "New chat"}
        </button>
      </div>
      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {rows.length === 0 && unannouncedOpenQuestions.length === 0 ? (
          <p className="text-sm text-muted-foreground">No chat yet.</p>
        ) : (
          messageRows
        )}
        {unannouncedOpenQuestions.map((q) => (
          <div key={q.question_id} className="flex justify-start">
            <QuestionCard
              caseId={caseId}
              questionId={q.question_id}
              text={q.text}
              onResolved={() => setResolvedIds((prev) => new Set(prev).add(q.question_id))}
            />
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
      <MentionComposer
        caseId={caseId}
        files={files}
        onOptimisticSend={(text) =>
          setRows((prev) => [...prev, { speaker: "human", text, ts: new Date().toISOString(), _pending: true }])
        }
      />
    </div>
  );
}
