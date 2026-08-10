import Link from "next/link";

import { BugList } from "@/components/bugs/bug-list";
import { EmptyState } from "@/components/empty-state";
import type { BugsResponse } from "@/lib/types";
import { hrefSettingParam, type QueryParams } from "@/lib/url";

// Screen 3 — Bug Board (p3 spec, case-wide per audit-ui-shared.md §App
// shell). Filter state lives in the URL like every other board; selection
// and export live client-side in BugList.
export function BugBoard({
  caseId,
  bugsResponse,
  params,
}: {
  caseId: string;
  bugsResponse: BugsResponse;
  params: QueryParams;
}) {
  const statusFilter = params.bug_status ?? "open";
  const categoryFilter = params.bug_category;

  const filtered = bugsResponse.bugs.filter(
    (b) =>
      (statusFilter === "all" || b.status === statusFilter) &&
      (!categoryFilter || b.category === categoryFilter),
  );

  const openCount = bugsResponse.bugs.filter((b) => b.status === "open").length;
  const exportedCount = bugsResponse.bugs.filter((b) => b.exported_at !== null).length;
  const categoriesInUse = Array.from(new Set(bugsResponse.bugs.map((b) => b.category))).sort();

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-muted-foreground">status:</span>
        {(["open", "closed", "all"] as const).map((s) => (
          <Link
            key={s}
            href={hrefSettingParam(params, "bug_status", s === "open" ? undefined : s)}
            className={
              "rounded border px-2 py-0.5 " +
              (statusFilter === s
                ? "border-foreground font-medium"
                : "border-border text-muted-foreground hover:text-foreground")
            }
          >
            {s}
          </Link>
        ))}
        <span className="ml-3 text-muted-foreground">category:</span>
        <Link
          href={hrefSettingParam(params, "bug_category", undefined)}
          className={
            "rounded border px-2 py-0.5 " +
            (!categoryFilter
              ? "border-foreground font-medium"
              : "border-border text-muted-foreground hover:text-foreground")
          }
        >
          all
        </Link>
        {categoriesInUse.map((c) => (
          <Link
            key={c}
            href={hrefSettingParam(params, "bug_category", c === categoryFilter ? undefined : c)}
            className={
              "rounded border px-2 py-0.5 " +
              (categoryFilter === c
                ? "border-foreground font-medium"
                : "border-border text-muted-foreground hover:text-foreground")
            }
          >
            {c}
          </Link>
        ))}
        <span className="ml-auto text-muted-foreground">
          {openCount} open · {exportedCount} exported
        </span>
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          message={
            bugsResponse.bugs.length === 0
              ? "No bugs filed yet — use 🐛 Flag as bug on Pattern Detail, Tie Detail, or an exception row."
              : "No bugs match the current filters."
          }
        />
      ) : (
        <BugList caseId={caseId} bugs={filtered} params={params} />
      )}
    </div>
  );
}
