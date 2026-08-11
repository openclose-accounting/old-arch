"use client";

import { useState } from "react";

import { apiUrl } from "@/lib/api";

// Renders inline in the chat stream in place of an open pending question
// (see chat-panel.tsx's [q-NN] marker match). All responses go through the
// same verified real contract — POST /recon/chat with {question_id,
// raw_text} (confirmed against cases/chua-a-2026-02/p3/session-0/log/events_inbox.jsonl's
// real q-01 answer): Accept/Decline are canned raw_text, the text box is a
// free-text modify, always visible rather than behind a toggle. This
// appends to events_inbox.jsonl; the orchestrator (not running continuously
// in this dev setup) would fold it into chat.jsonl and
// snapshot/session.json's pending_questions on its next drain.
export function QuestionCard({
  caseId,
  questionId,
  text,
  onResolved,
}: {
  caseId: string;
  questionId: string;
  text: string;
  onResolved: () => void;
}) {
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);

  async function respond(rawText: string) {
    setSending(true);
    try {
      await fetch(apiUrl(`/cases/${caseId}/recon/chat`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          event_id: `ev-ui-${Date.now()}`,
          ts: new Date().toISOString(),
          question_id: questionId,
          raw_text: rawText,
        }),
      });
      onResolved();
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="max-w-[85%] rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-sm">
      <div className="font-mono text-[10px] uppercase tracking-wide text-amber-700 dark:text-amber-400">
        {questionId}
      </div>
      {/* Question text arrives pre-formatted with newlines (the coverage
          plan announcement is one "  plan-NN: ... — status" line per entry),
          so it needs whitespace-pre-wrap like the plain bubble in
          chat-panel.tsx or the entries collapse into one run-on paragraph.
          Each line is its own block with a hanging indent on top of that:
          the chat pane is narrow enough that a long entry wraps, and
          without it the tail ("proposed", "missing_document") lands back at
          the left margin and reads as a separate entry. */}
      <div className="mt-1 leading-relaxed text-foreground/90">
        {text.split("\n").map((line, i) => (
          <span key={i} className="block whitespace-pre-wrap pl-4 -indent-4">
            {line === "" ? " " : line}
          </span>
        ))}
      </div>
      <div className="mt-2 flex gap-2">
        <button
          type="button"
          disabled={sending}
          onClick={() => respond("Accept")}
          className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted disabled:opacity-50"
        >
          Accept
        </button>
        <button
          type="button"
          disabled={sending}
          onClick={() => respond("Decline")}
          className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted disabled:opacity-50"
        >
          Decline
        </button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (draft.trim()) respond(draft.trim());
        }}
        className="mt-2 flex gap-2"
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Modify…"
          className="flex-1 rounded-md border border-border bg-background px-2 py-1 text-xs outline-none focus:border-foreground"
        />
        <button
          type="submit"
          disabled={sending || !draft.trim()}
          className="rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted disabled:opacity-50"
        >
          Send
        </button>
      </form>
    </div>
  );
}
