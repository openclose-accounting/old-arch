import { ParamLink } from "@/components/workspace/param-link";
import type { ReconRow, ReconVerdict } from "@/lib/types";
import { hrefOpeningRecon, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// A verdict is not a pass/fail — `recon_verdict` has nine values and several of
// them are legitimate outcomes that are not "matched". Colour reflects whether
// the reconciliation is SETTLED, not whether the numbers agreed.
const SETTLED: ReconVerdict[] = [
  "MATCHED",
  "MATCHED_WITH_EXPLANATIONS",
  "GENUINE_VARIANCE",
  "LABEL_MISMATCH_RESOLVED",
  "STRUCTURAL_MISPARSE_RESOLVED",
];

const BLOCKED: ReconVerdict[] = [
  "TAXONOMY_GAP",
  "PARKED",
  "BUDGET_EXHAUSTED",
  "INVALID_OUTCOME",
];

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
        SETTLED.includes(verdict) && "bg-primary/10 text-primary",
        BLOCKED.includes(verdict) && "bg-destructive/10 text-destructive",
        !SETTLED.includes(verdict) && !BLOCKED.includes(verdict) && "bg-muted text-muted-foreground",
      )}
    >
      {verdict.toLowerCase().replace(/_/g, " ")}
    </span>
  );
}

export function ReconCard({ row, params }: { row: ReconRow; params: QueryParams }) {
  return (
    <ParamLink
      href={hrefOpeningRecon(params, row.id)}
      className="flex flex-col gap-2 rounded-lg border border-border p-3 transition-colors hover:border-ring"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-sm font-medium">{row.about ?? row.id}</span>
        <VerdictBadge verdict={row.latest_verdict} />
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>{row.id}</span>
        <span>{row.recon_type}</span>
        {/* More than one attempt is a fact worth surfacing: a re-dispatch appends
            a second measurement rather than overwriting the first. */}
        {row.attempts > 1 && <span>{row.attempts} attempts</span>}
        {row.residual_days.length > 0 && (
          <span className="text-destructive">
            {row.residual_days.length} day{row.residual_days.length === 1 ? "" : "s"} off
          </span>
        )}
      </div>
    </ParamLink>
  );
}
