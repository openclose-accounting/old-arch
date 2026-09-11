"use client";

import { ParamLink } from "@/components/workspace/param-link";
import type { TransactionRow } from "@/lib/types";
import { hrefOpeningTxn, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// One card per transaction — `case_all_transactions` is now one record per
// SOURCE ROW (`rows.py`), every column of it in a `columns` dict keyed by
// its own header text, so there is no fixed set of fields to lay out as a
// wide grid: two different tables in the same case can carry entirely
// different columns. Each row's OWN columns render as their own small
// table instead — literal, and correct across whatever headers a sheet had.
const HEADER_COLS = "grid-cols-[64px_1fr_72px]";

/** Kept for `case-data-view.tsx`'s cross-highlight with File View
 *  (`file-demo-grid.tsx`): still `{tab, cell, source}` so neither of those
 *  files needs to change shape. Not populated FROM this list any more —
 *  a transaction row here is one whole source row (`file_id`, `sheet`,
 *  `source_row`), not one cell, so there is no single address left to hand
 *  the grid the way `source_cell` used to. Re-enabling the sync needs
 *  `rows.py` to keep a per-column cell address, which the current
 *  `columns: {header: value}` shape does not carry. */
export type CellHover = { tab: string; cell: string; source: "transactions" | "grid" } | null;

export function TransactionsList({
  transactions,
  params,
}: {
  transactions: TransactionRow[];
  params: QueryParams;
  // Kept in the signature so `case-data-view.tsx` needs no change of its
  // own — see `CellHover`'s comment on why they go unused here now.
  hover: CellHover;
  onHover: (h: { tab: string; cell: string } | null) => void;
}) {
  if (transactions.length === 0) {
    return (
      <p className="p-3 text-sm text-muted-foreground">
        No transactions extracted from this file.
      </p>
    );
  }

  return (
    <div className="flex flex-col divide-y divide-border">
      {transactions.map((txn) => (
        <TransactionCard key={txn.transaction_id} txn={txn} params={params} />
      ))}
    </div>
  );
}

function TransactionCard({ txn, params }: { txn: TransactionRow; params: QueryParams }) {
  const entries = Object.entries(txn.columns);
  return (
    <div className="flex flex-col gap-1.5 px-2 py-2">
      <ParamLink
        href={hrefOpeningTxn(params, txn.transaction_id)}
        className="flex items-center gap-2 text-xs hover:underline"
      >
        <span className="truncate font-mono text-[10px] text-muted-foreground" title={txn.transaction_id}>
          {txn.transaction_id}
        </span>
        <span className="truncate font-medium text-foreground">{txn.sheet}</span>
        <span className="text-muted-foreground">row {txn.source_row}</span>
      </ParamLink>

      <div className="min-w-max rounded-md border border-border/60">
        <div
          className={cn(
            "grid gap-x-2 border-b border-border/60 bg-muted/40 px-2 py-1 text-[10px] font-medium tracking-wide text-muted-foreground uppercase",
            HEADER_COLS,
          )}
        >
          <span>#</span>
          <span>Column</span>
          <span className="text-right">Value</span>
        </div>
        {entries.map(([header, value], i) => (
          <div
            key={header}
            className={cn("grid items-center gap-x-2 px-2 py-1 text-xs", HEADER_COLS)}
          >
            <span className="text-muted-foreground">{i + 1}</span>
            <span className="truncate text-foreground" title={header}>
              {header}
            </span>
            <span className="truncate text-right tabular-nums text-muted-foreground">
              {value === null || value === undefined ? "—" : String(value)}
            </span>
          </div>
        ))}
      </div>

      {txn.note && (
        <p className="text-xs text-muted-foreground" title={txn.note}>
          {txn.note}
        </p>
      )}
    </div>
  );
}
