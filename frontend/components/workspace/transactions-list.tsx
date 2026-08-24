"use client";

import { useEffect, useRef } from "react";

import { ParamLink } from "@/components/workspace/param-link";
import type { TransactionRow } from "@/lib/types";
import { hrefOpeningTxn, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// Every field `case_all_transactions` carries for a row, laid out as columns
// rather than the single condensed line this used to be — the point of
// sitting next to "File View" is checking a transaction against the exact
// cell it came from, which needs the cell reference and every dim on screen
// at once, not summarized into one line the reader has to parse.
//
// Grid rows wrapped in real `<ParamLink>`s, not a `<table>`: an `<a>` cannot
// legally wrap a `<tr>`, and this app's whole navigation model is real
// links (`spec2.md` — every sub-surface is a URL), not an onClick handler
// that happens to call `router.push`.
const GRID_COLS =
  "grid-cols-[64px_100px_56px_84px_56px_88px_88px_88px_1fr]";

const HEADERS = [
  "ID",
  "Tab",
  "Cell",
  "Period",
  "Grain",
  "Outlet",
  "Value",
  "Measure",
  "Note",
];

/** One (sheet, cell) pair — the join key between a transaction and the File
 *  View cell it came from. `source` says which side's mouse is actually on
 *  it, so the OTHER side knows to scroll but this side (already under the
 *  cursor) does not fight the pointer by scrolling itself. */
export type CellHover = { tab: string; cell: string; source: "transactions" | "grid" } | null;

export function TransactionsList({
  transactions,
  params,
  hover,
  onHover,
}: {
  transactions: TransactionRow[];
  params: QueryParams;
  hover: CellHover;
  onHover: (h: { tab: string; cell: string } | null) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);

  // Follows a hover that started in File View: find the row File View just
  // claimed and bring it on screen. Never runs for a hover that started in
  // THIS list — the reader's mouse is already on that row, so scrolling it
  // would move the row out from under the pointer instead of just showing it.
  useEffect(() => {
    if (!hover || hover.source !== "grid") return;
    const key = `${hover.tab}::${hover.cell}`;
    const rows = listRef.current?.querySelectorAll<HTMLElement>("[data-hover-key]") ?? [];
    const row = Array.from(rows).find((el) => el.dataset.hoverKey === key);
    row?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [hover]);

  if (transactions.length === 0) {
    return (
      <p className="p-3 text-sm text-muted-foreground">
        No transactions extracted from this file.
      </p>
    );
  }

  return (
    <div ref={listRef} className="min-w-max">
      <div
        className={cn(
          "sticky top-0 z-10 grid gap-x-2 border-b border-border bg-background px-2 py-1.5 text-[10px] font-medium tracking-wide text-muted-foreground uppercase",
          GRID_COLS,
        )}
      >
        {HEADERS.map((h) => (
          <span key={h} className={h === "Value" ? "text-right" : undefined}>
            {h}
          </span>
        ))}
      </div>

      <div className="flex flex-col divide-y divide-border/60">
        {transactions.map((txn) => {
          const isHovered =
            hover != null && hover.tab === txn.source_tab && hover.cell === txn.source_cell;
          return (
            <ParamLink
              key={txn.transaction_id}
              href={hrefOpeningTxn(params, txn.transaction_id)}
              data-hover-key={`${txn.source_tab}::${txn.source_cell}`}
              onMouseEnter={() =>
                // Most rows have no `source_cell` at all (p2a2 only keeps a
                // literal cell ref for some grains, not "day"-level entries)
                // — those still have to clear whatever was hovered before,
                // or a stale highlight is left behind on a row this one
                // cannot link to anything.
                onHover(txn.source_cell ? { tab: txn.source_tab, cell: txn.source_cell } : null)
              }
              onMouseLeave={() => onHover(null)}
              className={cn(
                "grid items-center gap-x-2 px-2 py-1.5 text-xs transition-colors",
                isHovered
                  ? "bg-yellow-300/70 dark:bg-yellow-500/40"
                  : "hover:bg-muted/50",
                GRID_COLS,
              )}
            >
              <span className="truncate font-mono text-[10px] text-muted-foreground" title={txn.transaction_id}>
                {txn.transaction_id}
              </span>
              <span className="truncate font-medium text-foreground" title={txn.source_tab}>
                {txn.source_tab}
              </span>
              <span className="truncate text-muted-foreground">{txn.source_cell ?? "—"}</span>
              <span className="truncate text-muted-foreground">{txn.dims.period ?? "—"}</span>
              <span className="truncate text-muted-foreground">{txn.dims.grain ?? "—"}</span>
              <span className="truncate text-muted-foreground">{txn.dims.outlet ?? "—"}</span>
              <span className="truncate text-right tabular-nums text-foreground">
                {txn.value_formatted ?? (txn.value != null ? txn.value : "—")}
              </span>
              <span className="truncate text-muted-foreground">{txn.measure ?? "—"}</span>
              <span className="truncate text-muted-foreground" title={txn.note ?? undefined}>
                {txn.note ?? "—"}
              </span>
            </ParamLink>
          );
        })}
      </div>
    </div>
  );
}
