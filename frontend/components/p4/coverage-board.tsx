import Link from "next/link";

import { measureFileCounts } from "@/lib/p4";
import type { CoverageResponse } from "@/lib/types";
import { hrefSettingParam, hrefTogglingTieStatus, type QueryParams } from "@/lib/url";

function flagTypeFromReason(reason: string): string | null {
  return reason.startsWith("p3_flag:") ? reason.slice("p3_flag:".length) : null;
}

// Screen R4 — the areas-of-improvement surface: everything p4 never
// checked, plus the bridge back into p3's own open review (the p4→p3 loop).
export function CoverageBoard({ coverage, params }: { coverage: CoverageResponse; params: QueryParams }) {
  const fileCounts = measureFileCounts(coverage.unmatched_measures);

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-sm text-muted-foreground">Coverage — what was never checked</div>

      <details className="mb-3" open>
        <summary className="cursor-pointer text-sm font-medium">
          unmatched measures ({coverage.unmatched_measures.length}) — planner found no catalogue tie
        </summary>
        <div className="mt-2 space-y-1 pl-4 text-xs">
          {coverage.unmatched_measures.map((u, i) => {
            const files = fileCounts.get(u.measure) ?? [];
            return (
              <div key={i}>
                <span className="font-medium">{u.source_file_name}</span> · {u.measure}
                <div className="text-muted-foreground">&ldquo;{u.reason}&rdquo;</div>
                {files.length > 1 && (
                  <div className="text-amber-700 dark:text-amber-400">
                    ⚠ same measure exists in {files.length} files ({files.join(", ")}) — why no
                    aggregation/completeness pairing?
                  </div>
                )}
              </div>
            );
          })}
          {coverage.unmatched_measures.length === 0 && <div className="text-muted-foreground">none</div>}
        </div>
      </details>

      <details className="mb-3">
        <summary className="cursor-pointer text-sm font-medium">
          unplaced aggregates ({coverage.unplaced_by_file.reduce((s, f) => s + f.count, 0)}) — totals the
          derivation graphs never verified
        </summary>
        <div className="mt-2 space-y-0.5 pl-4 text-xs">
          {coverage.unplaced_by_file.map((f) => (
            <div key={f.source_file_name}>
              {f.source_file_name}: {f.count}
            </div>
          ))}
        </div>
      </details>

      <details className="mb-3" open>
        <summary className="cursor-pointer text-sm font-medium">
          unusable facts ({Object.values(coverage.unusable_by_reason).reduce((s, c) => s + c, 0)})
        </summary>
        <div className="mt-2 space-y-1 pl-4 text-xs">
          {Object.entries(coverage.unusable_by_reason).map(([reason, count]) => {
            const flagType = flagTypeFromReason(reason);
            return (
              <div key={reason} className="flex items-center gap-2">
                <span>
                  {reason}: {count}
                </span>
                {flagType && (
                  <Link
                    href={hrefSettingParam({ ...params, tab: "categorization" }, "flag_type", flagType)}
                    className="underline"
                  >
                    → Categorization filtered to {flagType}
                  </Link>
                )}
              </div>
            );
          })}
          <div className="text-muted-foreground">
            each p3_flag row above is p4&apos;s coverage debt that IS p3&apos;s open review — closing the loop.
          </div>
        </div>
      </details>

      <div className="text-sm">
        out of period: {coverage.out_of_period.toLocaleString()} ·{" "}
        <Link href={hrefTogglingTieStatus({ ...params, tab: "reconciliation" }, "insufficient")} className="underline">
          insufficient ties ({coverage.insufficient_tie_ids.length}, see Tie Board)
        </Link>
      </div>
    </div>
  );
}
