"use client";

import { useEffect, useState, useTransition } from "react";

import { fetchPlanEntry, sendTurn } from "@/app/case/[id]/actions";
import type { QuestionRow, ReconPlanEntry } from "@/lib/types";

// agent-recon proposes the relationships it intends to build and stops.
// Nothing runs until this is answered, so this card is the only thing
// standing between a plan and a worker actually running.
//
// Approve and amend are the SAME write — a chat turn with `answers_question`
// set and a verdict alongside it. The backend records the verdict; it is never
// inferred from the answer text. The card sends both through
// the same `sendTurn` server action the composer uses, because that is how
// every question on this case is answered. A second mutation path just for
// plans would mean two ways for a user's words to reach the model, only one
// of which the transcript records. (`lib/api/*` is server-only, which is why
// this goes through actions rather than calling `postTurn`/`getPlanEntry`
// directly.)

type PlanParams = NonNullable<ReconPlanEntry["proposal"]>["params"];

function ParamsColumns({ params }: { params: PlanParams }) {
  const columns = params.columns as Record<string, Record<string, string | string[]>>;
  const fields = Object.keys(columns);
  if (fields.length === 0) return null;
  return (
    <table className="w-full text-xs">
      <thead>
        <tr className="text-left text-muted-foreground">
          <th className="pr-2 font-medium">field</th>
          <th className="pr-2 font-medium">column, per file</th>
        </tr>
      </thead>
      <tbody>
        {fields.map((field) => (
          <tr key={field} className="align-top">
            <td className="pr-2 font-medium text-foreground">{field}</td>
            <td className="pr-2 text-muted-foreground">
              {Object.entries(columns[field]).map(([fileId, spec]) => (
                <div key={fileId}>
                  {fileId}: {Array.isArray(spec) ? spec.join(" + ") : spec}
                </div>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function PlanStep({
  caseId,
  step,
  index,
}: {
  caseId: string;
  step: { plan_id: string; about: string | null; why: string };
  index: number;
}) {
  const [entry, setEntry] = useState<ReconPlanEntry | null | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    fetchPlanEntry(caseId, step.plan_id).then((res) => {
      if (!cancelled) setEntry(res.ok ? res.data : null);
    });
    return () => {
      cancelled = true;
    };
  }, [caseId, step.plan_id]);

  const proposal = entry?.proposal;

  return (
    <li className="flex items-baseline gap-2">
      <span className="text-xs tabular-nums text-muted-foreground">{index + 1}</span>
      <div className="flex flex-1 flex-col gap-1">
        <span className="text-xs font-medium">
          {step.plan_id}
          {step.about ? ` — ${step.about}` : ""}
        </span>
        <span className="text-xs text-muted-foreground">{step.why}</span>

        {proposal && (
          <div className="mt-1 flex flex-col gap-1 rounded-md border border-border/60 p-2">
            <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-xs">
              <span>
                <span className="text-muted-foreground">lhs: </span>
                {proposal.lhs.map((f) => f.file_id).join(", ")}
              </span>
              <span>
                <span className="text-muted-foreground">rhs: </span>
                {proposal.rhs.map((f) => f.file_id).join(", ")}
              </span>
            </div>
            <ParamsColumns params={proposal.params} />
          </div>
        )}
      </div>
    </li>
  );
}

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

  function answer(text: string, verdict: "approved" | "amended") {
    setError(null);
    startTransition(async () => {
      const res = await sendTurn(caseId, sessionId, {
        text,
        answers_question: q.id,
        verdict,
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

      <ol className="flex flex-col gap-2">
        {plan.steps.map((s, i) => (
          <PlanStep key={s.plan_id} caseId={caseId} step={s} index={i} />
        ))}
      </ol>

      {q.status === "answered" ? (
        <p className="text-xs text-muted-foreground">
          You answered ({q.answer?.verdict ?? "—"}): {q.answer?.text}
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={pending}
              onClick={() => answer("Approved — run this plan.", "approved")}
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
                placeholder="What should change? e.g. run the debit half first, or skip relationship-002 until we have the statement."
                className="w-full rounded-md border border-border bg-background p-2 text-xs"
              />
              <button
                type="button"
                disabled={pending || !amendment.trim()}
                onClick={() => answer(amendment.trim(), "amended")}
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
