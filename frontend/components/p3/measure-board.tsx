import Link from "next/link";

import { MeasureExpand } from "@/components/p3/measure-expand";
import type { MeasuresResponse, PatternRow } from "@/lib/types";
import { hrefSettingGroup, type QueryParams } from "@/lib/url";

// Screen 1b — the same join, grouped by measure instead of pattern. A toggle
// on Screen 1, not a separate page (p3-spec §Screen 1b): same case, same
// underlying join1, just pivoted.
export function MeasureBoard({
  caseId,
  measures,
  allPatterns,
  params,
}: {
  caseId: string;
  measures: MeasuresResponse;
  allPatterns: PatternRow[];
  params: QueryParams;
}) {
  const totalLeaves = allPatterns.reduce((sum, p) => sum + p.leaf_count, 0);
  const patternsByMeasure = new Map<string, PatternRow[]>();
  for (const p of allPatterns) {
    if (p.bucket !== "assigned" || !p.measure) continue;
    const list = patternsByMeasure.get(p.measure) ?? [];
    list.push(p);
    patternsByMeasure.set(p.measure, list);
  }

  function pinnedHref(status: "flagged" | "skipped"): string {
    return hrefSettingGroup(hrefParamsWithStatus(params, status), "pattern");
  }

  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 flex items-center justify-between gap-4">
        <div className="text-sm text-muted-foreground">Group by: measure</div>
        <div className="flex gap-1 text-xs">
          <Link
            href={hrefSettingGroup(params, "pattern")}
            className="rounded border border-border px-2 py-0.5 text-muted-foreground"
          >
            Pattern
          </Link>
          <Link
            href={hrefSettingGroup(params, "measure")}
            className="rounded border border-foreground bg-foreground px-2 py-0.5 text-background"
          >
            Measure
          </Link>
        </div>
      </div>

      <div className="mb-4 space-y-1 border-b border-border pb-3">
        {measures.pinned.map((pin) => (
          <Link
            key={pin.status}
            href={pinnedHref(pin.status)}
            className="flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-muted"
          >
            <span className={pin.status === "flagged" ? "text-destructive" : "text-muted-foreground"}>
              {pin.status === "flagged" ? "⚑ unassigned / flagged" : "○ skipped (deliberate)"}
            </span>
            <span className="tabular-nums text-muted-foreground">
              {pin.leaf_count.toLocaleString()} leaves ({totalLeaves ? ((pin.leaf_count / totalLeaves) * 100).toFixed(1) : "0.0"}
              % of case)
            </span>
          </Link>
        ))}
      </div>

      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            <th className="py-1.5 pr-2 font-medium">measure</th>
            <th className="py-1.5 pr-2 font-medium">kind / normal side</th>
            <th className="py-1.5 pr-2 text-right font-medium">patterns</th>
            <th className="py-1.5 pr-2 text-right font-medium">leaves</th>
            <th className="py-1.5 pr-2 text-right font-medium">value sum</th>
          </tr>
        </thead>
        <tbody>
          {measures.measures.map((m) => (
            <tr key={m.measure} className="border-b border-border/60 align-top">
              <td className="py-1.5 pr-2 font-medium">
                {m.measure}
                <MeasureExpand
                  caseId={caseId}
                  patterns={patternsByMeasure.get(m.measure) ?? []}
                  monetary={m.kind === "monetary"}
                  params={params}
                />
              </td>
              <td className="py-1.5 pr-2 text-xs text-muted-foreground">
                {m.kind ?? "—"} / {m.normal_side ?? "—"}
              </td>
              <td className="py-1.5 pr-2 text-right tabular-nums">{m.pattern_count}</td>
              <td className="py-1.5 pr-2 text-right tabular-nums">{m.leaf_count.toLocaleString()}</td>
              <td className="py-1.5 pr-2 text-right tabular-nums">
                {m.value_sum !== undefined ? `$${m.value_sum.toLocaleString(undefined, { minimumFractionDigits: 2 })}` : "—"}
              </td>
            </tr>
          ))}
          {measures.measures.length === 0 && (
            <tr>
              <td colSpan={5} className="py-4 text-center text-sm text-muted-foreground">
                No assigned measures yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function hrefParamsWithStatus(params: QueryParams, status: string): QueryParams {
  return { ...params, status };
}
