"use client";

import { useEffect, useMemo, useRef } from "react";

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

/** Cross-highlight with File View (`file-demo-grid.tsx`): `{tab, cell,
 *  source}` names one spreadsheet cell, and which side's mouse is on it.
 *  `cell` comes from a transaction row's `cell_addrs[header]` on this side,
 *  `source_cell` on the grid's. */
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
        <TransactionCard key={txn.transaction_id} txn={txn} params={params} hover={hover} onHover={onHover} />
      ))}
    </div>
  );
}

function TransactionCard({
  txn,
  params,
  hover,
  onHover,
}: {
  txn: TransactionRow;
  params: QueryParams;
  hover: CellHover;
  onHover: (h: { tab: string; cell: string } | null) => void;
}) {
  const entries = Object.entries(txn.columns);
  const activeRowRef = useRef<HTMLDivElement | null>(null);

  // Which of THIS row's columns the File View hover lands on — only
  // searched when the hover came from there and names this transaction's
  // sheet, and only findable at all for a row built after `cell_addrs`
  // existed (empty on an older one, so this just never matches).
  const remoteHeader = useMemo(() => {
    if (!hover || hover.source !== "grid" || hover.tab !== txn.sheet) return null;
    for (const [header, addr] of Object.entries(txn.cell_addrs)) {
      if (addr === hover.cell) return header;
    }
    return null;
  }, [hover, txn]);

  // Only a REMOTE match scrolls — see `file-demo-grid.tsx`'s identical
  // comment: local hover means the mouse is already here.
  useEffect(() => {
    if (remoteHeader) {
      activeRowRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [remoteHeader]);

  function onRowEnter(header: string) {
    const addr = txn.cell_addrs[header];
    if (addr) onHover({ tab: txn.sheet, cell: addr });
  }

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

      <div className="min-w-max rounded-md border border-border/60" onMouseLeave={() => onHover(null)}>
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
        {entries.map(([header, value], i) => {
          const isRemoteMatch = header === remoteHeader;
          return (
            <div
              key={header}
              ref={isRemoteMatch ? activeRowRef : undefined}
              onMouseEnter={() => onRowEnter(header)}
              className={cn(
                "grid items-center gap-x-2 px-2 py-1 text-xs transition-colors",
                HEADER_COLS,
                isRemoteMatch
                  ? "bg-primary/40"
                  : "hover:bg-primary/40",
              )}
            >
              <span className="text-muted-foreground">{i + 1}</span>
              <span className="truncate text-foreground" title={header}>
                {header}
              </span>
              <span className="truncate text-right tabular-nums text-muted-foreground">
                {value === null || value === undefined ? "—" : String(value)}
              </span>
            </div>
          );
        })}
      </div>

      {txn.note && (
        <p className="text-xs text-muted-foreground" title={txn.note}>
          {txn.note}
        </p>
      )}
    </div>
  );
}
