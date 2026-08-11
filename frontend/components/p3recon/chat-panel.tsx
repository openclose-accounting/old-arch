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
// /recon/chat appends to sessions/<n>/inbox.jsonl immediately, and the next
// poll returns that event as a `pending: true` row (durably queued, no
// turns.jsonl row yet — the orchestrator hasn't drained it). The local
// `_pending` echo lives only until the server row with the same event_id
// shows up, so "sending…" can't stick past one poll cycle.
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
  const [questions, setQuestions] = useState(pendingQuestions);
  const [resolvedIds, setResolvedIds] = useState<Set<string>>(new Set());
  const [creatingSession, setCreatingSession] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Poll the full projection and replace state: rows can change in place
  // (a pending inbox event becomes a handled turn with a reply inserted
  // before later rows), so a since= cursor over row counts mis-slices.
  // The thread is small; refetching whole is the simple correct thing.
  // Optimistic _pending echoes survive only until the server returns a
  // row with the same event_id.
  //
  // pending_questions has to be polled next to the rows, not just taken
  // from the server-rendered prop: a "[q-NN] ..." row shows up in the chat
  // poll the moment the orchestrator writes it, but it only renders as a
  // QuestionCard if that question_id is also in the open set. Reading the
  // set once at mount meant a freshly-asked question rendered as a raw
  // "[q-NN] ..." bubble until a full reload re-ran the server component.
  useEffect(() => {
    const interval = setInterval(async () => {
      try {
        const [chatRes, sessionRes] = await Promise.all([
          fetch(apiUrl(`/cases/${caseId}/recon/chat`), { cache: "no-store" }),
          fetch(apiUrl(`/cases/${caseId}/recon/session`), { cache: "no-store" }),
        ]);
        if (chatRes.ok) {
          const data: { rows: ChatRow[] } = await chatRes.json();
          const serverIds = new Set(data.rows.map((r) => r.event_id).filter(Boolean));
          setRows((prev) => [
            ...data.rows,
            ...prev.filter((r) => r._pending && !serverIds.has(r.event_id)),
          ]);
        }
        if (sessionRes.ok) {
          const session: { pending_questions?: PendingQuestion[] } = await sessionRes.json();
          setQuestions(session.pending_questions ?? []);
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
    questions.filter((q) => q.status === "open" && !resolvedIds.has(q.question_id)).map((q) => [q.question_id, q]),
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
    const isHuman = row.speaker === "user" || row.speaker === "human";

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
            Boolean(row._pending || row.pending) && "opacity-60",
          )}
        >
          <div className={cn("text-[10px] opacity-70", isHuman && "text-right")}>
            {row._pending
              ? "sending…"
              : row.pending
                ? `queued · ${String(row.ts ?? "").slice(11, 19)}`
                : `${row.speaker ?? "—"} · ${String(row.ts ?? "").slice(11, 19)}`}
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
        onOptimisticSend={(text, eventId) =>
          setRows((prev) => [
            ...prev,
            { speaker: "user", text, ts: new Date().toISOString(), event_id: eventId, _pending: true },
          ])
        }
      />
    </div>
  );
}
