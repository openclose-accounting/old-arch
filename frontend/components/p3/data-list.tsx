import Link from "next/link";

import { PatternFilterChips } from "@/components/p3/pattern-filter-chips";
import { PatternSearch } from "@/components/p3/pattern-search";
import { caseWideCounts, sortPatterns } from "@/lib/p3";
import type { PatternRow } from "@/lib/types";
import { hrefOpeningGrid, hrefSettingGroup, type QueryParams } from "@/lib/url";

function statusDot(row: PatternRow): { symbol: string; label: string; className: string } {
  if (row.status_dots.includes("flagged")) {
    return { symbol: "⚑", label: "flag", className: "text-destructive" };
  }
  if (row.status_dots.includes("hinted")) {
    return { symbol: "⚑", label: "hinted", className: "text-amber-600 dark:text-amber-400" };
  }
  if (row.bucket === "skipped") {
    return { symbol: "○", label: "skip", className: "text-muted-foreground" };
  }
  return { symbol: "●", label: "clean", className: "text-emerald-600 dark:text-emerald-400" };
}

export function DataList({
  caseId,
  allPatterns,
  filteredPatterns,
  files,
  params,
}: {
  caseId: string;
  allPatterns: PatternRow[];
  filteredPatterns: PatternRow[];
  files: string[];
  params: QueryParams;
}) {
  const counts = caseWideCounts(allPatterns);
  const rows = sortPatterns(filteredPatterns);

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-base font-semibold text-foreground">Data List</div>
      <div className="mb-3 flex items-center justify-between gap-4">
        <div className="text-sm text-muted-foreground">
          {counts.patternCount} patterns · {counts.leafCount.toLocaleString()} leaves ·{" "}
          {counts.clean} clean · {counts.skip} skip · {counts.flagged} flagged · {counts.hinted} hinted
        </div>
        <div className="flex gap-1 text-xs">
          <Link
            href={hrefSettingGroup(params, "pattern")}
            className={
              "rounded border px-2 py-0.5 " +
              (!params.group || params.group === "pattern"
                ? "border-foreground bg-foreground text-background"
                : "border-border text-muted-foreground")
            }
          >
            Pattern
          </Link>
          <Link
            href={hrefSettingGroup(params, "measure")}
            className={
              "rounded border px-2 py-0.5 " +
              (params.group === "measure"
                ? "border-foreground bg-foreground text-background"
                : "border-border text-muted-foreground")
            }
          >
            Measure
          </Link>
        </div>
      </div>

      <div className="mb-3 space-y-2 border-b border-border pb-3">
        <PatternFilterChips files={files} params={params} />
        <PatternSearch />
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="w-8 py-1.5 pr-2 font-medium">·</th>
              <th className="py-1.5 pr-2 font-medium">template</th>
              <th className="py-1.5 pr-2 font-medium">file</th>
              <th className="py-1.5 pr-2 text-right font-medium">leaves</th>
              <th className="py-1.5 pr-2 font-medium">measure</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const dot = statusDot(row);
              // Source File Demo is always on screen (see app/case/[id]/page.tsx),
              // so every row switches it to this row's file+tab — whether or
              // not that file+tab has a main table to show at all (see
              // lib/p3.ts's mainSiblingGroup); a singleton file+tab just
              // shows the demo's own "no siblings" fallback.
              const href = hrefOpeningGrid(params, row.source_file_name, row.source_tab, row.pattern_id);
              // synced with Source File Demo via the shared `column` param —
              // selecting a template in either place highlights it in both,
              // without opening or closing either component
              const isSelected = params.column === row.pattern_id;
              return (
                <tr
                  key={row.pattern_id}
                  className={"border-b border-border/60 hover:bg-muted " + (isSelected ? "bg-muted" : "")}
                >
                  <td className="py-1.5 pr-2">
                    <Link href={href} title={dot.label} className={dot.className}>
                      {dot.symbol}
                    </Link>
                  </td>
                  <td className="py-1.5 pr-2">
                    <Link href={href} className="hover:underline">
                      {row.template}
                    </Link>
                  </td>
                  <td className="py-1.5 pr-2 truncate text-muted-foreground" title={row.source_file_name}>
                    {row.source_file_name}
                  </td>
                  <td className="py-1.5 pr-2 text-right tabular-nums">{row.leaf_count}</td>
                  <td className="py-1.5 pr-2">
                    {row.bucket === "assigned" && row.measure}
                    {row.bucket === "flagged" && (
                      <span className="text-destructive">
                        — flagged —{row.has_suggestion ? " 💡" : ""}
                      </span>
                    )}
                    {row.bucket === "skipped" && (
                      <span className="text-muted-foreground">(deliberate)</span>
                    )}
                  </td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={5} className="py-4 text-center text-sm text-muted-foreground">
                  No patterns match the current filters.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
