import Link from "next/link";

import type { FindingsSummary } from "@/lib/types";
import { hrefOpeningFindings, type QueryParams } from "@/lib/url";

// Shell-level entry point for the findings feed (client-task.md ⑦): total +
// high count at a glance, click opens the panel. Sits in the tab row so it's
// visible from every tab, like the journey overlay's reachability rule.
export function FindingsBadge({
  summary,
  params,
}: {
  summary: FindingsSummary;
  params: QueryParams;
}) {
  const high = summary.counts.p3.high + summary.counts.p4.high;
  return (
    <Link
      href={hrefOpeningFindings(params)}
      className="-mb-px flex items-center gap-1.5 px-1 py-2 text-sm text-muted-foreground hover:text-foreground"
    >
      <span>⚠ {summary.total} findings</span>
      {high > 0 && (
        <span className="rounded bg-red-100 px-1.5 py-0.5 text-xs font-medium text-red-700 dark:bg-red-950 dark:text-red-300">
          {high} high
        </span>
      )}
    </Link>
  );
}
