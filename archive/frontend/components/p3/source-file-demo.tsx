"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api";
import type { PatternDetail, PatternRow } from "@/lib/types";
import { hrefOpeningPattern, hrefSelectingCell, hrefSelectingTemplate, type QueryParams } from "@/lib/url";

// Screen 2c — client-side reshape of sibling patterns (same file+tab+dims
// minus period) into the spreadsheet shape a human actually remembers.
// Mechanically: no new backend field, just GET /patterns/{id} per sibling
// column (small N — p3-spec's own worked example has 9 columns). Column and
// cell clicks open Transaction Template Information / Transaction
// Information in the shared detail sheet (components/shell/detail-sheet.tsx)
// rather than rendering their own inline previews here.
export function SourceFileDemo({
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
  const router = useRouter();
  const [details, setDetails] = useState<PatternDetail[] | null>(null);
  const [error, setError] = useState(false);
  const [selectedColumn, setSelectedColumn] = useState<string | undefined>(initialColumn);

  // stays in sync with Data List's selection (the shared `column` param)
  // even after this component is already mounted — e.g. a Data List row
  // click elsewhere updates `column` without remounting Source File Demo.
  useEffect(() => {
    setSelectedColumn(initialColumn);
  }, [initialColumn]);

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
      <GridShell fileName={fileName} tab={tab}>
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
      <GridShell fileName={fileName} tab={tab}>
        <div className="p-4 text-sm text-destructive">Failed to load grid data.</div>
      </GridShell>
    );
  }

  if (!details) {
    return (
      <GridShell fileName={fileName} tab={tab}>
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

  return (
    <GridShell fileName={fileName} tab={tab}>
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
                    // opens Transaction Template Information and syncs the
                    // shared `column` signal back to Data List — same
                    // click-through as selecting a template row there,
                    // without touching this component's own open/closed
                    // state (grid_file/grid_tab untouched)
                    router.push(hrefSelectingTemplate(params, col.pattern_id));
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
                      className={
                        "cursor-pointer px-2 py-1 text-right tabular-nums hover:bg-muted " +
                        (col.pattern_id === selectedColumn ? "bg-muted" : "")
                      }
                      onClick={() => {
                        if (!cell) return;
                        setSelectedColumn(col.pattern_id);
                        // opens both Transaction Template Information (this
                        // column's pattern) and Transaction Information
                        // (this exact cell's transaction) together in the
                        // shared detail sheet
                        router.push(hrefSelectingCell(params, col.pattern_id, cell.transaction_id));
                      }}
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
                  className={
                    "px-2 py-1 text-right " +
                    (col.bucket === "flagged" ? "text-destructive " : "") +
                    (col.pattern_id === selectedColumn ? "bg-muted" : "")
                  }
                >
                  {col.measure ?? "⚑ NOT assigned"}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </GridShell>
  );
}

function columnHeader(template: string, tab: string): string {
  // template is "{period}.<column header>" — strip the period placeholder
  const marker = "{period}.";
  return template.startsWith(marker) ? template.slice(marker.length) : template;
}

// A permanent fixture next to Data List, not a pop-up — no close control,
// same as Data List's own board shell.
function GridShell({
  fileName,
  tab,
  children,
}: {
  fileName: string;
  tab: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-border p-4">
      <div className="mb-3 text-base font-semibold text-foreground">Source File Demo</div>
      <div className="mb-3 text-sm text-muted-foreground">
        {fileName} · {tab}
      </div>
      {children}
    </div>
  );
}
