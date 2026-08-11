import Link from "next/link";

import type { CaseRow } from "@/lib/types";
import { cn } from "@/lib/utils";

// One case. The counts come from the `case_overview` view rather than a bespoke
// summary: that view exists so that every non-zero count is a pointer to
// something worth fetching and a zero says don't bother. So this card surfaces
// counts and nothing that isn't one.

function Count({
  label,
  value,
  urgent,
}: {
  label: string;
  value: number;
  urgent?: boolean;
}) {
  return (
    <div className="flex flex-col">
      <span
        className={cn(
          "text-lg font-semibold tabular-nums",
          value === 0 && "text-muted-foreground",
          urgent && value > 0 && "text-destructive",
        )}
      >
        {value}
      </span>
      <span className="text-xs text-muted-foreground">{label}</span>
    </div>
  );
}

/** Null when the case has no period — it is optional, and nothing sets it at creation.
 *  Returns null rather than a placeholder so the caller can omit the line entirely; "—"
 *  in a slot that usually holds a date reads as a failed lookup. */
function period(row: CaseRow): string | null {
  if (!row.period_start || !row.period_end) return null;
  const fmt = (d: string) =>
    new Date(d).toLocaleDateString(undefined, { month: "short", year: "numeric" });
  return row.period_start === row.period_end
    ? fmt(row.period_start)
    : `${fmt(row.period_start)} – ${fmt(row.period_end)}`;
}

export function CaseCard({ row }: { row: CaseRow }) {
  const o = row.overview;
  return (
    <Link
      href={`/case/${encodeURIComponent(row.case_id)}`}
      className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4 transition-colors hover:border-ring"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex flex-col">
          {/* The name, not the id. `case-007` identifies the case to the system;
              it tells a human nothing about whose books these are. */}
          <span className="font-medium">{row.name}</span>
          <span className="text-xs text-muted-foreground">
            {row.case_id}
            {period(row) && ` · ${period(row)}`}
          </span>
        </div>
        <span className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
          {row.mode}
        </span>
      </div>

      <div className="grid grid-cols-4 gap-3">
        <Count label="recons" value={o.recons.total} />
        <Count label="open questions" value={o.questions.open} urgent />
        <Count label="files" value={o.files.total} />
        <Count label="defects" value={o.software_defects.total} urgent />
      </div>
    </Link>
  );
}
