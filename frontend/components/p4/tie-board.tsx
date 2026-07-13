import Link from "next/link";

import { TieFilterChips } from "@/components/p4/tie-filter-chips";
import { applyTieFilters, sortTies, whatItChecks } from "@/lib/p4";
import type { TieRow } from "@/lib/types";
import { hrefOpeningTie, type QueryParams } from "@/lib/url";

function statusDot(status: TieRow["status"]): { symbol: string; className: string } {
  if (status === "confirmed") return { symbol: "●", className: "text-emerald-600 dark:text-emerald-400" };
  if (status === "rejected") return { symbol: "✕", className: "text-destructive" };
  return { symbol: "◌", className: "text-muted-foreground" };
}

// Screen R1 — one row per tie, ten rows for chua, the whole reconciliation
// on one screen in plain language.
export function TieBoard({
  allTies,
  filteredTies,
  tieTypes,
  files,
  params,
}: {
  allTies: TieRow[];
  filteredTies: TieRow[];
  tieTypes: string[];
  files: string[];
  params: QueryParams;
}) {
  const rows = sortTies(filteredTies);

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-sm text-muted-foreground">
        {allTies.length} ties · {allTies.filter((t) => t.status === "confirmed").length} confirmed ·{" "}
        {allTies.filter((t) => t.status === "rejected").length} rejected ·{" "}
        {allTies.filter((t) => t.status === "insufficient").length} insufficient
      </div>

      <div className="mb-3 border-b border-border pb-3">
        <TieFilterChips tieTypes={tieTypes} files={files} params={params} />
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="w-8 py-1.5 pr-2 font-medium">·</th>
              <th className="py-1.5 pr-2 font-medium">tie</th>
              <th className="py-1.5 pr-2 font-medium">type</th>
              <th className="py-1.5 pr-2 font-medium">what it checks</th>
              <th className="py-1.5 pr-2 text-right font-medium">score</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((tie) => {
              const dot = statusDot(tie.status);
              const href = hrefOpeningTie(params, tie.tie_id);
              return (
                <tr key={tie.tie_id} className="border-b border-border/60 hover:bg-muted align-top">
                  <td className="py-1.5 pr-2">
                    <Link href={href} title={tie.status ?? undefined} className={dot.className}>
                      {dot.symbol}
                    </Link>
                  </td>
                  <td className="py-1.5 pr-2 whitespace-nowrap">
                    <Link href={href} className="font-medium hover:underline">
                      {tie.tie_id}
                    </Link>
                    {tie.exception_count > 0 && (
                      <span className="ml-1 rounded bg-amber-100 px-1 text-xs text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                        ⚑{tie.exception_count}
                      </span>
                    )}
                  </td>
                  <td className="py-1.5 pr-2 text-muted-foreground">{tie.tie_type}</td>
                  <td className="py-1.5 pr-2">
                    <div>{whatItChecks(tie)}</div>
                    {tie.retry && <div className="text-xs text-muted-foreground">{tie.retry}</div>}
                    {tie.one_sided > 0 && (
                      <div className="text-xs text-muted-foreground">one_sided: {tie.one_sided}</div>
                    )}
                  </td>
                  <td className="py-1.5 pr-2 text-right tabular-nums">
                    {tie.matched}/{tie.checked}
                  </td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={5} className="py-4 text-center text-sm text-muted-foreground">
                  No ties match the current filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
