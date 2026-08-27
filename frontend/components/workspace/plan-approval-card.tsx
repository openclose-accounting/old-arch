"use client";

import { useState, useTransition } from "react";

import { sendTurn } from "@/app/case/[id]/actions";
import type { QuestionRow } from "@/lib/types";

// agent-recon proposes the recons it intends to fire and stops. Nothing
// dispatches until this is answered, so this card is the only thing standing
// between a plan and a worker actually running.
//
// Approve and amend are the SAME write — a chat turn with `answers_question`
// set, through the same `sendTurn` server action the composer uses — because
// that is how every question on this case is answered. A second mutation path
// just for plans would mean two ways for a user's words to reach the model,
// only one of which the transcript records. (`lib/api/*` is server-only, which
// is why this goes through the action rather than calling `postTurn`.)

export function PlanApprovalCard({
  q,
  caseId,
  sessionId,
  onAnswered,
}: {
  q: QuestionRow;
  caseId: string;
  sessionId: string;
  onAnswered?: () => void;
}) {
  const [amendment, setAmendment] = useState("");
  const [amending, setAmending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();
  const plan = q.proposal;

  function answer(text: string) {
    setError(null);
    startTransition(async () => {
      const res = await sendTurn(caseId, sessionId, {
        text,
        answers_question: q.id,
      });
      if (!res.ok) {
        setError(res.error);
        return;
      }
      setAmendment("");
      setAmending(false);
      onAnswered?.();
    });
  }

  if (!plan) return null;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-muted/30 p-3">
      <div className="flex items-center gap-2">
        <span className="rounded-md bg-foreground/10 px-1.5 py-0.5 text-xs">
          plan for your approval
        </span>
        <span className="text-xs text-muted-foreground">{q.id}</span>
      </div>

      <p className="text-sm">{plan.summary}</p>

      <ol className="flex flex-col gap-1.5">
        {plan.steps.map((s, i) => (
          <li key={`${s.recon_id}-${i}`} className="flex items-baseline gap-2">
            <span className="text-xs tabular-nums text-muted-foreground">{i + 1}</span>
            <div className="flex flex-col">
              <span className="text-xs font-medium">
                {s.recon_id}
                {s.about ? ` — ${s.about}` : ""}
              </span>
              <span className="text-xs text-muted-foreground">{s.why}</span>
            </div>
          </li>
        ))}
      </ol>

      {q.status === "answered" ? (
        <p className="text-xs text-muted-foreground">
          You answered: {q.answer?.text}
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={pending}
              onClick={() => answer("Approved — run this plan.")}
              className="rounded-md bg-foreground px-2.5 py-1 text-xs text-background disabled:opacity-50"
            >
              {pending ? "sending…" : "Approve and run"}
            </button>
            <button
              type="button"
              disabled={pending}
              onClick={() => setAmending((v) => !v)}
              className="rounded-md border border-border px-2.5 py-1 text-xs disabled:opacity-50"
            >
              {amending ? "Cancel" : "Change something"}
            </button>
          </div>

          {amending && (
            <div className="flex flex-col gap-1.5">
              <textarea
                value={amendment}
                onChange={(e) => setAmendment(e.target.value)}
                rows={3}
                placeholder="What should change? e.g. run the debit half first, or skip recon-006 until we have the statement."
                className="w-full rounded-md border border-border bg-background p-2 text-xs"
              />
              <button
                type="button"
                disabled={pending || !amendment.trim()}
                onClick={() => answer(amendment.trim())}
                className="self-start rounded-md bg-foreground px-2.5 py-1 text-xs text-background disabled:opacity-50"
              >
                Send changes
              </button>
            </div>
          )}
        </div>
      )}

      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
