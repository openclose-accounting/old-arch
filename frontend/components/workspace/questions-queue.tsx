import { MatchReviewCard } from "@/components/workspace/match-review-card";
import { PlanApprovalCard } from "@/components/workspace/plan-approval-card";
import { QuestionCard } from "@/components/workspace/question-card";
import type { QuestionRow } from "@/lib/types";

// The lightning round (`reAct.md` § 10.5 R-129). The orchestrator assembles a
// set of questions, each holding exactly one question (R-136), and this gives
// them to the accountant ONE AT A TIME: a, then b, then c. The next appears only
// once the current one is answered.
//
// Why serialise at all. `WorkspacePane` used to map over every open question and
// render them all at once, so three boxes competed for one answer — and someone
// who types into the shared composer instead of a card hands the
// intent-classifier a message it must bind to one of three open questions.
// `intent.py` handles that correctly by asking which, which is the right
// behaviour and a bad experience. One answerable question at a time removes the
// case instead of handling it better.
//
// This is frontend-only — no schema change, no backend change. The API already
// returns `order by created_at, id`, and because a whole set is minted by one
// `ask_user` call, that order IS the orchestrator's assembly order. "a then b
// then c" is the sequence it chose, not an accident of when rows landed.

/** `plan_approval` and `match_review` are NOT part of an assembled set and do
 *  not serialise (R-129). Nothing raises them — the workflow mints them one per
 *  event — and their answers cannot be misbound in the first place: a plan
 *  approval answers with an explicit verdict against a named plan, a match
 *  review with accept/reject against a named match id. Queuing them would buy
 *  no clarity and would hold a one-word fact behind a twelve-match review. */
const SERIAL_KINDS = new Set(["fact", "decision"]);

function isSerial(q: QuestionRow) {
  return SERIAL_KINDS.has(q.kind);
}

export function QuestionsQueue({
  questions,
  caseId,
  sessionId,
}: {
  questions: QuestionRow[];
  caseId: string;
  sessionId: string;
}) {
  const open = questions.filter((q) => q.status === "open");
  const standalone = open.filter((q) => !isSerial(q));
  const queue = open.filter(isSerial);
  // Index 0, not a "current" pointer held in state: the answered question leaves
  // the open list on the next render, so the queue advances by itself. A cursor
  // would be a second source of truth for "which one now" that could disagree
  // with the rows.
  const current = queue[0] ?? null;

  if (open.length === 0) return null;

  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between">
        <h3 className="text-sm font-medium">Waiting on you</h3>
        {queue.length > 1 && (
          // The round's depth, so it reads as finite rather than endless.
          <span className="text-xs text-muted-foreground tabular-nums">
            1 of {queue.length}
          </span>
        )}
      </div>

      {current && (
        <QuestionCard key={current.id} q={current} caseId={caseId} sessionId={sessionId} />
      )}

      {queue.length > 1 && (
        <p className="text-xs text-muted-foreground">
          {queue.length - 1} more {queue.length - 1 === 1 ? "question" : "questions"} after
          this one.
        </p>
      )}

      {standalone.map((q) =>
        q.kind === "plan_approval" ? (
          <PlanApprovalCard key={q.id} q={q} caseId={caseId} sessionId={sessionId} />
        ) : (
          <MatchReviewCard key={q.id} q={q} caseId={caseId} sessionId={sessionId} />
        ),
      )}
    </section>
  );
}
