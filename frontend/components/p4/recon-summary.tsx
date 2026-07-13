import Link from "next/link";

import type { ReconSummary as ReconSummaryData } from "@/lib/types";
import { hrefTogglingTieStatus, type QueryParams } from "@/lib/url";

// The p4 analog of p3's Case Summary — computed once, shown at the top of
// every Reconciliation screen. Its job is to un-hide what recon_report's
// compressed summary hides (p4-audit-ui-spec.md §Recon Summary): the
// mandatory which-ties footnote on the instance line is not optional.
export function ReconSummary({
  summary,
  params,
}: {
  summary: ReconSummaryData;
  params: QueryParams;
}) {
  const { facts, ties, instances, exceptions, coverage } = summary;

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-sm text-muted-foreground">
        status: {summary.status ?? "—"} · needs_human: {exceptions.needs_human}
      </div>

      <div className="mb-3 space-y-1 border-b border-border pb-3">
        <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          facts into the funnel
        </div>
        <div className="text-sm">
          {facts.total.toLocaleString()} records → {facts.unusable.toLocaleString()} unusable (
          {Object.entries(facts.unusable_by_reason)
            .map(([reason, count]) => `${count} ${reason}`)
            .join(" · ")}
          )
        </div>
        <div className="text-sm">→ {facts.out_of_period.toLocaleString()} out of period</div>
        <div className="text-sm font-medium">
          → {facts.reconcilable.toLocaleString()} facts actually reconcilable (
          {facts.reconcilable_pct.toFixed(1)}%){" "}
          {facts.reconcilable_pct < 50 && <span className="text-destructive">⚠</span>}
        </div>
      </div>

      <div className="mb-2 flex items-center gap-3 text-sm">
        <span className="w-16 shrink-0 text-xs font-medium tracking-wide text-muted-foreground uppercase">
          ties
        </span>
        {(["confirmed", "rejected", "insufficient"] as const).map((key) => (
          <Link
            key={key}
            href={hrefTogglingTieStatus(params, key)}
            className={
              "rounded border px-2 py-0.5 text-xs " +
              (key === "rejected"
                ? "border-destructive/40 text-destructive"
                : "border-border text-muted-foreground") +
              " hover:border-foreground hover:text-foreground"
            }
          >
            {key} {ties[key]}
          </Link>
        ))}
      </div>

      <div className="mb-2 text-sm">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          instances{"  "}
        </span>
        matched {instances.matched} · within_tolerance {instances.within_tolerance} · mismatched{" "}
        {instances.mismatched}
        {instances.rejected_mismatched > 0 && "*"}
        {instances.rejected_mismatched > 0 && (
          <div className="text-xs text-muted-foreground">
            *inside confirmed ties — rejected ties held {instances.rejected_mismatched} mismatches
          </div>
        )}
      </div>

      <div className="mb-2 text-sm">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          exceptions{"  "}
        </span>
        needs_human {exceptions.needs_human} · auto_explained {exceptions.auto_explained}
      </div>

      <div className="text-sm">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          coverage{"  "}
        </span>
        unmatched measures {coverage.unmatched_measures} · unplaced aggregates{" "}
        {coverage.unplaced_aggregates.toLocaleString()} · empty graphs {coverage.empty_graphs}/
        {coverage.total_graphs}
        {coverage.empty_graphs > 0 && coverage.empty_graphs === coverage.total_graphs && (
          <span className="text-destructive"> ⚠</span>
        )}
      </div>
    </div>
  );
}
