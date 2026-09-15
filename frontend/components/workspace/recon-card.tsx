import { ParamLink } from "@/components/workspace/param-link";
import { UnmatchedTransactions } from "@/components/workspace/unmatched-transactions";
import type { RelationshipRow, ReconVerdict } from "@/lib/types";
import { hrefOpeningRecon, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// A verdict is not a pass/fail — `recon_verdict` has five values and two of
// them are legitimate outcomes that are not "matched". Colour reflects
// whether the reconciliation is SETTLED, not whether the numbers agreed.
const SETTLED: ReconVerdict[] = ["MATCHED", "MATCHED_WITH_EXPLANATIONS", "GENUINE_VARIANCE"];
const BLOCKED: ReconVerdict[] = ["PARKED", "INVALID_OUTCOME"];

const fmt = (n: number) =>
  `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

// The label shown for `GENUINE_VARIANCE` — everything else falls through to
// the mechanical lowercase-and-space transform below. Display only: the
// enum value itself stays as `recon_verdict` names it.
const VERDICT_LABELS: Partial<Record<ReconVerdict, string>> = {
  GENUINE_VARIANCE: "variance detected",
};

export function VerdictBadge({ verdict }: { verdict: ReconVerdict | null }) {
  if (!verdict) {
    return (
      <span className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
        not run
      </span>
    );
  }
  return (
    <span
      className={cn(
        "rounded-md px-1.5 py-0.5 text-xs",
        SETTLED.includes(verdict) && "bg-foreground/10 text-foreground",
        BLOCKED.includes(verdict) && "bg-destructive/10 text-destructive",
        !SETTLED.includes(verdict) && !BLOCKED.includes(verdict) && "bg-muted text-muted-foreground",
      )}
    >
      {VERDICT_LABELS[verdict] ?? verdict.toLowerCase().replace(/_/g, " ")}
    </span>
  );
}

/** One row of `file_relationship_report` (T14) — the file pair (named once,
 *  in the title), how many of its transactions tied out, and the computed
 *  verdict. Ids and the raw lhs/rhs filenames are internal bookkeeping
 *  (`row.id` still drives the link below) — not shown, since `about` already
 *  names the same two files. */
export function ReconCard({ row, params }: { row: RelationshipRow; params: QueryParams }) {
  const total = row.matched + Math.max(row.unmatched.lhs, row.unmatched.rhs);
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border p-3 transition-colors hover:border-ring">
      <ParamLink href={hrefOpeningRecon(params, row.id)} className="flex flex-col gap-2">
        <div className="flex items-start justify-between gap-2">
          <span className="text-sm font-medium">{row.about ?? row.id}</span>
          <VerdictBadge verdict={row.verdict} />
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <span>
            {row.matched}/{total} transactions matched
          </span>
          {row.value && (
            <span>
              {fmt(row.value.matched)}/{fmt(row.value.total)} matched
            </span>
          )}
          {row.pending_review > 0 && (
            <span className="text-destructive">{row.pending_review} awaiting review</span>
          )}
        </div>
      </ParamLink>

      {row.unmatched_items && (
        <UnmatchedTransactions items={row.unmatched_items} params={params} />
      )}
    </div>
  );
}
