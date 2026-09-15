import { MatchReviewCard } from "@/components/workspace/match-review-card";
import { PlanApprovalCard } from "@/components/workspace/plan-approval-card";
import { QuestionCard } from "@/components/workspace/question-card";
import { ReconCard } from "@/components/workspace/recon-card";
import type { QuestionRow, ReconPlanRow, RelationshipRow } from "@/lib/types";
import type { QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// Centre pane — what the system has concluded. Not recon-specific by design,
// though reconciliation is the only kind of work that exists today (spec2 F-05).

function PlanStrip({ plan }: { plan: ReconPlanRow[] }) {
  if (plan.length === 0) return null;
  const byPhase = plan.reduce<Record<string, number>>((acc, p) => {
    acc[p.phase] = (acc[p.phase] ?? 0) + 1;
    return acc;
  }, {});

  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b border-border px-4 py-2">
      <span className="text-xs text-muted-foreground">plan</span>
      {Object.entries(byPhase).map(([phase, n]) => (
        <span
          key={phase}
          className={cn(
            "rounded-md px-1.5 py-0.5 text-xs",
            phase === "open_exception" || phase === "tied_with_open_exception"
              ? "bg-destructive/10 text-destructive"
              : "bg-muted text-muted-foreground",
          )}
        >
          {n} {phase.replace(/_/g, " ")}
        </span>
      ))}
    </div>
  );
}

export function WorkspacePane({
  plan,
  relationships,
  questions,
  params,
  caseId,
  sessionId,
}: {
  plan: ReconPlanRow[];
  relationships: RelationshipRow[];
  questions: QuestionRow[];
  params: QueryParams;
  caseId: string;
  sessionId: string;
}) {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <PlanStrip plan={plan} />
      <div className="flex-1 space-y-6 overflow-auto p-4">
        {questions.length > 0 && (
          <section className="flex flex-col gap-2">
            <h3 className="text-sm font-medium">Waiting on you</h3>
            {questions.map((q) => {
              if (q.kind === "plan_approval") {
                return (
                  <PlanApprovalCard key={q.id} q={q} caseId={caseId} sessionId={sessionId} />
                );
              }
              if (q.kind === "match_review") {
                return (
                  <MatchReviewCard key={q.id} q={q} caseId={caseId} sessionId={sessionId} />
                );
              }
              return (
                <QuestionCard key={q.id} q={q} caseId={caseId} sessionId={sessionId} />
              );
            })}
          </section>
        )}

        <section className="flex flex-col gap-2">
          <h3 className="text-sm font-medium">Reconciliations</h3>
          {relationships.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              Nothing reconciled yet. Ask in the chat to get started.
            </p>
          ) : (
            relationships.map((r) => <ReconCard key={r.id} row={r} params={params} />)
          )}
        </section>
      </div>
    </div>
  );
}
