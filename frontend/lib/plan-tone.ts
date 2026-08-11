// The Reconciliation tab's outcome colour scale, shared by a plan entry's
// header/body (plan-tie-group.tsx) and by the verdict badge on the tie nested
// inside it (tie-card.tsx) so the two can't disagree — a plan entry sitting at
// "open exception" must not carry a green MATCHED badge just because the tie's
// own verdict resolved.
//
// Each tone is a pair: DEEP fills the header strip and the badge (always with
// plan-on-deep text), SOFT fills the body underneath.

export type PlanTone = "tied" | "exception" | "missing" | "neutral";

export const TONE_DEEP: Record<PlanTone, string> = {
  tied: "bg-plan-tied text-plan-on-deep border-plan-tied",
  exception: "bg-plan-exception text-plan-on-deep border-plan-exception",
  missing: "bg-plan-missing text-plan-on-deep border-plan-missing",
  neutral: "bg-muted text-muted-foreground border-border",
};

export const TONE_SOFT: Record<PlanTone, string> = {
  tied: "bg-plan-tied-soft",
  exception: "bg-plan-exception-soft",
  missing: "bg-plan-missing-soft",
  neutral: "bg-muted/30",
};

// Plan status -> tone. Statuses that aren't an outcome yet (proposed, waived,
// parked, and anything new the backend adds) fall through to neutral, so
// colour on this tab always means "this is how it resolved".
const STATUS_TONES: Record<string, PlanTone> = {
  tied: "tied",
  tied_with_open_exception: "exception",
  open_exception: "exception",
  missing_document: "missing",
};

export function toneForStatus(status: string): PlanTone {
  return STATUS_TONES[status] ?? "neutral";
}

// Verdict -> tone, used only when a tie is rendered outside a plan entry (the
// "Other tie activity" section) and so has no parent status to inherit.
const VERDICT_TONES: Record<string, PlanTone> = {
  MATCHED: "tied",
  MATCHED_WITH_EXPLANATIONS: "tied",
  LABEL_MISMATCH_RESOLVED: "tied",
  STRUCTURAL_MISPARSE_RESOLVED: "tied",
  GENUINE_VARIANCE: "exception",
  BUDGET_EXHAUSTED: "exception",
  TAXONOMY_GAP: "missing",
  INVALID_OUTCOME: "missing",
  PARKED: "neutral",
};

export function toneForVerdict(verdict: string): PlanTone {
  return VERDICT_TONES[verdict] ?? "neutral";
}
