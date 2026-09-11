import { ParamLink } from "@/components/workspace/param-link";
import type { RelationshipRow, ReconVerdict } from "@/lib/types";
import { hrefOpeningRecon, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// A verdict is not a pass/fail — `recon_verdict` has five values and two of
// them are legitimate outcomes that are not "matched". Colour reflects
// whether the reconciliation is SETTLED, not whether the numbers agreed.
const SETTLED: ReconVerdict[] = ["MATCHED", "MATCHED_WITH_EXPLANATIONS", "GENUINE_VARIANCE"];
const BLOCKED: ReconVerdict[] = ["PARKED", "INVALID_OUTCOME"];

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
      {verdict.toLowerCase().replace(/_/g, " ")}
    </span>
  );
}

/** One row of `file_relationship_report` (T14) — files, matched/unmatched per
 *  side, matches waiting on review, and the computed verdict. */
export function ReconCard({ row, params }: { row: RelationshipRow; params: QueryParams }) {
  return (
    <ParamLink
      href={hrefOpeningRecon(params, row.id)}
      className="flex flex-col gap-2 rounded-lg border border-border p-3 transition-colors hover:border-ring"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-sm font-medium">{row.about ?? row.id}</span>
        <VerdictBadge verdict={row.verdict} />
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>{row.id}</span>
        <span>
          {row.lhs.join(", ")} ↔ {row.rhs.join(", ")}
        </span>
        <span>{row.matched} matched</span>
        {(row.unmatched.lhs > 0 || row.unmatched.rhs > 0) && (
          <span>
            {row.unmatched.lhs}/{row.unmatched.rhs} unmatched
          </span>
        )}
        {row.pending_review > 0 && (
          <span className="text-destructive">{row.pending_review} awaiting review</span>
        )}
      </div>
    </ParamLink>
  );
}
