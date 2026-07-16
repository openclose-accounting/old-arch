import Link from "next/link";

import type { CaseSummary as CaseSummaryData } from "@/lib/types";
import { activeStatuses, hrefTogglingFile, hrefTogglingStatus, type QueryParams } from "@/lib/url";

const SEGMENTS = [
  { key: "assigned", label: "● assigned" },
  { key: "flagged", label: "⚑ flagged" },
  { key: "skipped", label: "○ skipped" },
] as const;

export function CaseSummary({
  summary,
  params,
  title = "Case Summary",
}: {
  summary: CaseSummaryData;
  params: QueryParams;
  title?: string;
}) {
  const active = activeStatuses(params);

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-base font-semibold text-foreground">{title}</div>
      <div className="mb-3 text-sm text-muted-foreground">
        {summary.records.toLocaleString()} records · {summary.files} files · review_complete:{" "}
        {String(summary.review_complete)}
      </div>

      <div className="space-y-2">
        {SEGMENTS.map((segment) => {
          const data = summary[segment.key];
          const isActive = active.has(segment.key);
          return (
            <div key={segment.key} className="flex items-center gap-3 text-sm">
              <Link
                href={hrefTogglingStatus(params, segment.key)}
                className={
                  "w-32 shrink-0 font-medium " +
                  (isActive ? "underline underline-offset-4" : "hover:underline")
                }
              >
                {segment.label}
              </Link>
              <span className="w-28 shrink-0 tabular-nums">
                {data.count.toLocaleString()} ({data.pct.toFixed(1)}%)
              </span>
              <div className="h-2 flex-1 overflow-hidden rounded bg-muted">
                <div
                  className="h-full bg-foreground/60"
                  style={{ width: `${Math.min(100, data.pct)}%` }}
                />
              </div>
              {segment.key === "flagged" && Object.keys(summary.flagged.by_type).length > 0 && (
                <span className="shrink-0 text-xs text-muted-foreground">
                  {Object.entries(summary.flagged.by_type)
                    .map(([type, count]) => `${type}: ${count}`)
                    .join(" · ")}
                </span>
              )}
            </div>
          );
        })}
      </div>

      <div className="mt-4 space-y-1">
        <div className="text-xs font-medium text-muted-foreground">by file</div>
        {summary.by_file.map((file) => {
          const isActive = params.file === file.source_file_name;
          return (
            <Link
              key={file.source_file_name}
              href={hrefTogglingFile(params, file.source_file_name)}
              className={
                "flex items-center gap-3 rounded px-1 py-0.5 text-sm hover:bg-muted " +
                (isActive ? "bg-muted" : "")
              }
            >
              <span className="flex-1 truncate">{file.source_file_name}</span>
              <span className="w-20 shrink-0 tabular-nums text-muted-foreground">
                {file.record_count} recs
              </span>
              <span className="w-24 shrink-0 tabular-nums text-muted-foreground">
                {file.assigned_pct.toFixed(1)}% assigned
              </span>
              {file.low_assignment && <span title="below 75% assigned">⚠</span>}
            </Link>
          );
        })}
      </div>
    </div>
  );
}
