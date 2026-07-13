"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api";
import type { PatternDetail, PatternRow, TransactionRecord } from "@/lib/types";
import { hrefClosingGrid, hrefOpeningPattern, type QueryParams } from "@/lib/url";

// Screen 2c — client-side reshape of sibling patterns (same file+tab+dims
// minus period) into the spreadsheet shape a human actually remembers.
// Mechanically: no new backend field, just GET /patterns/{id} per sibling
// column (small N — p3-spec's own worked example has 9 columns).
export function Grid2c({
  caseId,
  fileName,
  tab,
  siblings,
  initialColumn,
  params,
}: {
  caseId: string;
  fileName: string;
  tab: string;
  siblings: PatternRow[];
  initialColumn?: string;
  params: QueryParams;
}) {
  const [details, setDetails] = useState<PatternDetail[] | null>(null);
  const [error, setError] = useState(false);
  const [selectedColumn, setSelectedColumn] = useState<string | undefined>(initialColumn);
  const [selectedCell, setSelectedCell] = useState<{ pattern: PatternDetail; leaf: TransactionRecord } | null>(
    null,
  );

  useEffect(() => {
    let cancelled = false;
    Promise.all(siblings.map((s) => apiFetch<PatternDetail>(`/cases/${caseId}/patterns/${s.pattern_id}`)))
      .then((d) => {
        if (!cancelled) setDetails(d);
      })
      .catch(() => {
        if (!cancelled) setError(true);
      });
    return () => {
      cancelled = true;
    };
  }, [caseId, siblings]);

  if (siblings.length < 2) {
    return (
      <GridShell fileName={fileName} tab={tab} params={params}>
        <div className="p-4 text-sm text-muted-foreground">
          This pattern doesn&apos;t share a column shape with any siblings —
          <Link href={hrefOpeningPattern(params, siblings[0]?.pattern_id ?? "")} className="ml-1 underline">
            open its plain pattern detail instead
          </Link>
          .
        </div>
      </GridShell>
    );
  }

  if (error) {
    return (
      <GridShell fileName={fileName} tab={tab} params={params}>
        <div className="p-4 text-sm text-destructive">Failed to load grid data.</div>
      </GridShell>
    );
  }

  if (!details) {
    return (
      <GridShell fileName={fileName} tab={tab} params={params}>
        <div className="p-4 text-sm text-muted-foreground">Loading grid…</div>
      </GridShell>
    );
  }

  const columns = [...details].sort((a, b) => a.template.localeCompare(b.template));
  const periods = Array.from(
    new Set(columns.flatMap((c) => c.member_leaves.map((l) => l.dims.period).filter(Boolean))),
  ).sort() as string[];
  const cellFor = (col: PatternDetail, period: string) =>
    col.member_leaves.find((l) => l.dims.period === period);

  const activeColumn = columns.find((c) => c.pattern_id === selectedColumn);

  return (
    <GridShell fileName={fileName} tab={tab} params={params}>
      <div className="overflow-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr>
              <th className="sticky left-0 border-b border-border bg-background px-2 py-1.5 text-left font-medium text-muted-foreground">
                period
              </th>
              {columns.map((col) => (
                <th
                  key={col.pattern_id}
                  className={
                    "cursor-pointer border-b border-border px-2 py-1.5 text-right font-medium hover:bg-muted " +
                    (col.pattern_id === selectedColumn ? "bg-muted" : "") +
                    (col.bucket === "flagged" ? " text-destructive" : "")
                  }
                  onClick={() => {
                    setSelectedColumn(col.pattern_id);
                    setSelectedCell(null);
                  }}
                  title={col.template}
                >
                  {columnHeader(col.template, tab)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {periods.map((period) => (
              <tr key={period} className="border-b border-border/40">
                <td className="sticky left-0 bg-background px-2 py-1 text-muted-foreground tabular-nums">
                  {period}
                </td>
                {columns.map((col) => {
                  const cell = cellFor(col, period);
                  return (
                    <td
                      key={col.pattern_id}
                      className="cursor-pointer px-2 py-1 text-right tabular-nums hover:bg-muted"
                      onClick={() => cell && setSelectedCell({ pattern: col, leaf: cell })}
                    >
                      {cell ? (cell.value_formatted ?? cell.value) : "—"}
                    </td>
                  );
                })}
              </tr>
            ))}
            <tr className="text-muted-foreground">
              <td className="px-2 py-1 text-left font-medium">measure</td>
              {columns.map((col) => (
                <td
                  key={col.pattern_id}
                  className={"px-2 py-1 text-right " + (col.bucket === "flagged" ? "text-destructive" : "")}
                >
                  {col.measure ?? "⚑ NOT assigned"}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      {activeColumn && (
        <div className="mt-3 rounded border border-border p-3 text-sm">
          <div className="mb-1 flex items-center justify-between">
            <div className="font-medium">{activeColumn.template}</div>
            <Link href={hrefOpeningPattern(params, activeColumn.pattern_id)} className="text-xs underline">
              open full pattern detail →
            </Link>
          </div>
          <div className="text-xs text-muted-foreground">
            pattern_id {activeColumn.pattern_id} · {activeColumn.leaf_count} leaves · decided_by{" "}
            {activeColumn.decided_by ?? "—"} ·{" "}
            {activeColumn.measure ?? `flagged: ${activeColumn.flag_type ?? "?"}`}
          </div>
        </div>
      )}

      {selectedCell && (
        <div className="mt-3 rounded border border-border p-3 text-sm">
          <div className="mb-1 font-medium">
            {selectedCell.leaf.dims.period} · {selectedCell.pattern.template}
          </div>
          <div className="space-y-0.5 text-xs">
            <div>
              <span className="text-muted-foreground">file </span>
              {selectedCell.leaf.source_file_name}
            </div>
            <div>
              <span className="text-muted-foreground">tab </span>
              {selectedCell.leaf.source_tab}
            </div>
            <div>
              <span className="text-muted-foreground">cell </span>
              {selectedCell.leaf.source_cell ?? "—"}
            </div>
            <div>
              <span className="text-muted-foreground">path </span>
              {selectedCell.leaf.source_infile_path}
            </div>
            <div>
              <span className="text-muted-foreground">value </span>
              {selectedCell.leaf.value_formatted ?? selectedCell.leaf.value}
            </div>
            <div>
              <span className="text-muted-foreground">pattern </span>
              {selectedCell.pattern.pattern_id} →{" "}
              {selectedCell.pattern.measure ?? `flagged: ${selectedCell.pattern.flag_type}`}
            </div>
            {selectedCell.leaf.flag_description && (
              <div>
                <span className="text-muted-foreground">comment </span>&ldquo;{selectedCell.leaf.flag_description}
                &rdquo; — {selectedCell.pattern.decided_by}
              </div>
            )}
          </div>
          <div className="mt-2 flex gap-3 text-xs">
            <Link href={hrefOpeningPattern(params, selectedCell.pattern.pattern_id)} className="underline">
              open full pattern detail →
            </Link>
            <span
              className="cursor-not-allowed text-muted-foreground"
              title={`transaction journey — lands in phase ⑤ (${selectedCell.leaf.transaction_id})`}
            >
              transaction journey →
            </span>
          </div>
        </div>
      )}
    </GridShell>
  );
}

function columnHeader(template: string, tab: string): string {
  // template is "{period}.<column header>" — strip the period placeholder
  const marker = "{period}.";
  return template.startsWith(marker) ? template.slice(marker.length) : template;
}

function GridShell({
  fileName,
  tab,
  params,
  children,
}: {
  fileName: string;
  tab: string;
  params: QueryParams;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 flex items-center justify-between">
        <div className="text-sm text-muted-foreground">
          {fileName} · {tab}
        </div>
        <Link href={hrefClosingGrid(params)} className="text-sm text-muted-foreground hover:text-foreground">
          [× close]
        </Link>
      </div>
      {children}
    </div>
  );
}
