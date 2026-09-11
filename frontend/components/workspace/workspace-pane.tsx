import { MatchReviewCard } from "@/components/workspace/match-review-card";
import { ParamLink } from "@/components/workspace/param-link";
import { PlanApprovalCard } from "@/components/workspace/plan-approval-card";
import { ReconCard } from "@/components/workspace/recon-card";
import type {
  FindingRow,
  QuestionRow,
  ReconPlanRow,
  RelationshipRow,
} from "@/lib/types";
import {
  hrefForReference,
  hrefTogglingFindings,
  type QueryParams,
} from "@/lib/url";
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

/** No answer form, deliberately: an answer is a chat turn with
 *  `answers_question` set, not a mutation on `questions`. The card routes to the
 *  composer instead of duplicating the write path. */
function QuestionCard({ q }: { q: QuestionRow }) {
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
    </div>
  );
}

function FindingsFeed({
  findings,
  params,
  open,
}: {
  findings: FindingRow[];
  params: QueryParams;
  open: boolean;
}) {
  const shown = open ? findings : findings.slice(0, 5);
  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium">Findings</h3>
        {findings.length > 5 && (
          <ParamLink
            href={hrefTogglingFindings(params)}
            className="text-xs text-muted-foreground hover:text-foreground"
          >
            {open ? "show less" : `show all ${findings.length}`}
          </ParamLink>
        )}
      </div>
      {findings.length === 0 ? (
        <p className="text-xs text-muted-foreground">Nothing concluded yet.</p>
      ) : (
        <ol className="flex flex-col gap-1.5">
          {shown.map((f) => {
            const href = hrefForReference(params, f);
            const body = (
              <div className="flex items-baseline gap-2">
                <span className="text-xs text-muted-foreground tabular-nums">{f.seq}</span>
                <div className="flex flex-col">
                  <span className="text-xs">
                    {f.ref_type} {f.ref_id}
                    {/* `restates` is factual only — a later reading is not
                        automatically the right one, so this labels rather than
                        supersedes. */}
                    {f.restates !== null && (
                      <span className="ml-1 text-muted-foreground">
                        restates #{f.restates}
                      </span>
                    )}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {Object.entries(f.headline)
                      .filter(([, v]) => v !== null && v !== undefined)
                      .map(([k, v]) => `${k}: ${String(v)}`)
                      .join(" · ")}
                  </span>
                </div>
              </div>
            );
            return (
              <li key={f.seq} className="rounded-md px-1 py-1 hover:bg-muted">
                {href ? <ParamLink href={href}>{body}</ParamLink> : body}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

export function WorkspacePane({
  plan,
  relationships,
  questions,
  findings,
  params,
  caseId,
  sessionId,
}: {
  plan: ReconPlanRow[];
  relationships: RelationshipRow[];
  questions: QuestionRow[];
  findings: FindingRow[];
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
              return <QuestionCard key={q.id} q={q} />;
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

        <FindingsFeed
          findings={findings}
          params={params}
          open={params.findings === "1"}
        />
      </div>
    </div>
  );
}
