"use client";

import { useState, useTransition } from "react";

import { sendTurn } from "@/app/case/[id]/actions";
import type { QuestionRow } from "@/lib/types";

// Fact/decision questions (kind !== plan_approval/match_review, which get
// their own cards) had no answer affordance at all — the user had to type
// into the shared composer and hope the intent-classifier bound it to the
// right question, which fails outright once more than one is open (reAct.md
// §2 — "more than one → ask which"). This mirrors PlanApprovalCard's write
// path exactly: a chat turn with `answers_question` set, not a mutation on
// `questions` (same rule, same reason — one path for how an answer reaches
// the model).
export function QuestionCard({
  q,
  caseId,
  sessionId,
}: {
  q: QuestionRow;
  caseId: string;
  sessionId: string;
}) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function submit() {
    if (!text.trim()) return;
    setError(null);
    startTransition(async () => {
      const res = await sendTurn(caseId, sessionId, {
        text: text.trim(),
        answers_question: q.id,
      });
      if (!res.ok) {
        setError(res.error);
        return;
      }
      setText("");
    });
  }

  return (
    <div className="flex flex-col gap-1.5 rounded-lg border border-destructive/30 bg-destructive/5 p-3">
      <div className="flex items-center gap-2">
        <span className="text-xs text-destructive">{q.kind}</span>
        <span className="text-xs text-muted-foreground">{q.id}</span>
      </div>
      <p className="text-sm">{q.question}</p>
      {q.blocks.length > 0 && (
        <p className="text-xs text-muted-foreground">
          blocks {q.blocks.map((b) => b.ref_id).join(", ")}
        </p>
      )}

      {q.status === "answered" ? (
        <p className="text-xs text-muted-foreground">You answered: {q.answer?.text}</p>
      ) : (
        <div className="flex flex-col gap-1.5">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={2}
            placeholder="Answer this question directly…"
            className="w-full rounded-md border border-border bg-background p-2 text-xs"
          />
          <button
            type="button"
            disabled={pending || !text.trim()}
            onClick={submit}
            className="self-start rounded-md bg-foreground px-2.5 py-1 text-xs text-background disabled:opacity-50"
          >
            {pending ? "sending…" : "Send answer"}
          </button>
        </div>
      )}

      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
