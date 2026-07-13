"use client";

import { useState } from "react";

import { PatternLink } from "@/components/p3/pattern-link";
import { apiFetch } from "@/lib/api";
import type { PatternDetail, PatternRow } from "@/lib/types";
import type { QueryParams } from "@/lib/url";

// Screen 1b's "expand a measure row" — contributing patterns, template/file/
// leaf_count come free from the already-fetched pattern list; each pattern's
// own value sum is fetched lazily on first expand only (design-risk #1:
// don't eagerly resolve every member leaf for every measure on page load).
export function MeasureExpand({
  caseId,
  patterns,
  monetary,
  params,
}: {
  caseId: string;
  patterns: PatternRow[];
  monetary: boolean;
  params: QueryParams;
}) {
  const [open, setOpen] = useState(false);
  const [sums, setSums] = useState<Record<string, number> | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleToggle(next: boolean) {
    setOpen(next);
    if (next && monetary && sums === null && !loading) {
      setLoading(true);
      try {
        const details = await Promise.all(
          patterns.map((p) => apiFetch<PatternDetail>(`/cases/${caseId}/patterns/${p.pattern_id}`)),
        );
        const next: Record<string, number> = {};
        for (const d of details) {
          next[d.pattern_id] = d.member_leaves.reduce((sum, l) => sum + (l.value ?? 0), 0);
        }
        setSums(next);
      } finally {
        setLoading(false);
      }
    }
  }

  return (
    <div className="mt-1">
      <button
        onClick={() => handleToggle(!open)}
        className="text-xs text-muted-foreground hover:text-foreground hover:underline"
      >
        {open ? "▾" : "▸"} {patterns.length} contributing pattern{patterns.length === 1 ? "" : "s"}
      </button>
      {open && (
        <table className="mt-1 w-full text-xs">
          <tbody>
            {patterns.map((p) => (
              <tr key={p.pattern_id} className="border-b border-border/40">
                <td className="py-1 pr-2">
                  <PatternLink patternId={p.pattern_id} params={params}>
                    {p.template}
                  </PatternLink>
                </td>
                <td className="py-1 pr-2 truncate text-muted-foreground" title={p.source_file_name}>
                  {p.source_file_name}
                </td>
                <td className="py-1 pr-2 text-right tabular-nums">{p.leaf_count} leaves</td>
                <td className="py-1 pr-2 text-right tabular-nums">
                  {monetary ? (loading ? "…" : sums ? `$${sums[p.pattern_id]?.toFixed(2)}` : "") : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
