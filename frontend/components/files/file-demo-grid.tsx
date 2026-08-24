"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import type { CellHover } from "@/components/workspace/transactions-list";
import type { FileDemoResponse, FileDemoTable } from "@/lib/types";
import { cn } from "@/lib/utils";

// Base-26 spreadsheet column letter -> number (A=1, Z=26, AA=27, ...), for
// sorting columns back into the original file's left-to-right order.
function _colNum(letter: string): number {
  let n = 0;
  for (const ch of letter.toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n;
}

// Read-only rendering of a file's p1 extraction (docs/frontend/specs.md's
// Files action + the reconciliation file pane) — one block per sheet/table,
// rows = table rows, columns = the union of value labels seen across rows.
// `source_cell` rides as a title tooltip since it's provenance, not content.
//
// A client component (it wasn't one before) for two things that both need
// mouse/render state: the local hover cross-hair (a cell plus its row and
// column, highlighted while the mouse sits on it — the spreadsheet-app
// convention for "here's where you are"), and following a hover that started
// in `TransactionsList` instead (`hover`/`onHoverCell`, optional — the chat
// view's file pane renders this with neither, and gets the cross-hair with
// no cross-linking, which is exactly right there since it has no
// transactions list to link to).
export function FileDemoGrid({
  demo,
  hover = null,
  onHoverCell,
}: {
  demo: FileDemoResponse;
  hover?: CellHover;
  onHoverCell?: (h: { tab: string; cell: string } | null) => void;
}) {
  if (demo.sheets.length === 0) {
    return <p className="p-4 text-sm text-muted-foreground">No sheets extracted for this file.</p>;
  }

  return (
    <div className="space-y-6">
      {demo.sheets.map((sheet, sheetIdx) => (
        <div key={sheet.sheet ?? sheetIdx}>
          <div className="mb-2 text-sm font-medium text-foreground">{sheet.sheet ?? "(sheet)"}</div>
          {sheet.tables.length === 0 ? (
            <p className="text-sm text-muted-foreground">No tables in this sheet.</p>
          ) : (
            <div className="space-y-4">
              {sheet.tables.map((table, tableIdx) => (
                <DemoTable
                  key={tableIdx}
                  table={table}
                  sheetName={sheet.sheet ?? ""}
                  hover={hover}
                  onHoverCell={onHoverCell}
                />
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

// One table's own hover state — scoped per table rather than per sheet or per
// grid, so hovering a cell in one table never lights up a same-position cell
// in the table below it.
function DemoTable({
  table,
  sheetName,
  hover,
  onHoverCell,
}: {
  table: FileDemoTable;
  sheetName: string;
  hover: CellHover;
  onHoverCell?: (h: { tab: string; cell: string } | null) => void;
}) {
  const [localHover, setLocalHover] = useState<{ row: number; col: string } | null>(null);
  const activeCellRef = useRef<HTMLTableCellElement | null>(null);

  // Where (if anywhere) in THIS table the transaction list's hover lands —
  // only searched when the hover came from there (`source === "transactions"`)
  // and names this sheet, so every other table in the file bails immediately
  // rather than scanning its own rows for nothing.
  const remoteMatch = useMemo(() => {
    if (!hover || hover.source !== "transactions" || hover.tab !== sheetName) return null;
    for (let r = 0; r < table.rows.length; r++) {
      for (const col of table.columns) {
        if (table.rows[r].cells[col]?.source_cell === hover.cell) return { row: r, col };
      }
    }
    return null;
  }, [hover, sheetName, table]);

  // Only a REMOTE match scrolls — local hover means the mouse is already on
  // this cell, so scrolling it would shove the row out from under the
  // pointer instead of just revealing it.
  useEffect(() => {
    if (remoteMatch) {
      activeCellRef.current?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
    }
  }, [remoteMatch]);

  // Local takes priority: while the mouse is truly on a cell in this table,
  // that is "where you are" even if some stale remote match still names a
  // different one (onMouseEnter below clears it, but state updates batch).
  const effective = localHover ?? remoteMatch;

  // The coordinate frame — real spreadsheet letters/numbers, like the
  // original file, sitting outside the business-labeled table this already
  // renders rather than replacing it. Derived from whichever cell in a
  // column/row happens to carry a `source_cell` first: a business column is
  // one literal spreadsheet column throughout, so any cell in it names the
  // letter for the whole column, same for a row's number. A column/row with
  // no cell carrying provenance at all (rare — see `values.py`'s
  // `provenance_gaps`) just renders blank rather than guessing.
  const columnLetters = useMemo(() => {
    const map: Record<string, string> = {};
    for (const col of table.columns) {
      for (const row of table.rows) {
        const letter = row.cells[col]?.source_cell?.match(/^[A-Za-z]+/)?.[0];
        if (letter) {
          map[col] = letter;
          break;
        }
      }
    }
    return map;
  }, [table]);

  const rowNumbers = useMemo(
    () =>
      table.rows.map((row) => {
        // `row.source_cell` (p1's `ind_var_cell`) is the row label's OWN
        // cell and names its row directly — preferred over scanning the
        // value cells, which only works when at least one happens to carry
        // provenance and can, in principle, sit on a different row than the
        // label if a table is ever laid out unusually.
        const own = row.source_cell?.match(/\d+/)?.[0];
        if (own) return own;
        for (const col of table.columns) {
          const n = row.cells[col]?.source_cell?.match(/\d+/)?.[0];
          if (n) return n;
        }
        return null;
      }),
    [table],
  );

  // The row-label column's OWN letter (e.g. "A") — same idea as
  // `columnLetters`, but for the column `cells`/`columns` never cover, since
  // the row label isn't one of the table's value columns.
  const rowLabelColumnLetter = useMemo(() => {
    for (const row of table.rows) {
      const letter = row.source_cell?.match(/^[A-Za-z]+/)?.[0];
      if (letter) return letter;
    }
    return null;
  }, [table]);

  // Left-to-right order matching the ORIGINAL workbook, not whatever order
  // `demo.columns` happens to list them in (the union of labels seen across
  // rows, built incrementally — not a layout fact). `columnLetters` already
  // carries the one thing that actually encodes column position: the literal
  // spreadsheet letter from p1's fidelity extraction. A column with no known
  // letter (no cell in it ever got a `source_cell`) sorts after every known
  // one, keeping its place relative to other unknowns rather than guessing.
  const orderedColumns = useMemo(() => {
    return [...table.columns].sort((a, b) => {
      const la = columnLetters[a];
      const lb = columnLetters[b];
      if (la && lb) return _colNum(la) - _colNum(lb);
      if (la) return -1;
      if (lb) return 1;
      return 0;
    });
  }, [table.columns, columnLetters]);

  function onCellEnter(rowIdx: number, col: string, sourceCell: string | null) {
    setLocalHover({ row: rowIdx, col });
    if (sourceCell) onHoverCell?.({ tab: sheetName, cell: sourceCell });
    else onHoverCell?.(null);
  }

  function onTableLeave() {
    setLocalHover(null);
    onHoverCell?.(null);
  }

  return (
    <div className="overflow-auto rounded-lg border border-border">
      {table.table_title && (
        <div className="border-b border-border bg-muted px-2 py-1 text-xs font-medium text-muted-foreground">
          {table.table_title}
        </div>
      )}
      {/* `border-separate`/`border-spacing-0`, not `border-collapse` (still
          needed — see below), and every sticky column's positioning now
          lives on an INNER `<div>` rather than the `<th>`/`<td>` itself: even
          with `border-separate`, `position: sticky` directly on a table cell
          remains unreliable across browsers (a longstanding, still-open
          rendering gap for `display: table-cell` boxes) — the cell can still
          get partially painted over by a scrolling sibling, clipping its own
          left edge even scrolled all the way left. A `<div>` doesn't have
          that ambiguity, so the cell becomes a plain `p-0` box and the div
          inside it carries the `sticky`/width/background/border instead. */}
      <table className="w-full border-separate border-spacing-0 text-xs" onMouseLeave={onTableLeave}>
        <thead>
          {/* Row 1: the coordinate frame's own header — spreadsheet column
              letters, grey like Excel's own header bar. Sits above, not
              instead of, the business column-label row below it. */}
          <tr>
            <th className="p-0">
              <div className="sticky left-0 z-10 h-full w-8 border-b border-border bg-muted" aria-hidden />
            </th>
            {/* The row-label column's own letter — the row label lives
                outside `columns`/`cells` entirely (it's the table's row
                axis, not a value column), so this is the one letter cell in
                this row that isn't in `columnLetters`/`orderedColumns`. */}
            <th className="p-0">
              <div className="sticky left-8 z-10 h-full border-b border-border bg-muted px-2 py-0.5 text-left text-[10px] font-normal text-muted-foreground/70">
                {rowLabelColumnLetter ?? ""}
              </div>
            </th>
            {orderedColumns.map((col) => (
              <th
                key={col}
                className={cn(
                  "border-b border-border bg-muted px-2 py-0.5 text-right text-[10px] font-normal text-muted-foreground/70",
                  effective?.col === col && "bg-yellow-100 dark:bg-yellow-500/10",
                )}
              >
                {columnLetters[col] ?? ""}
              </th>
            ))}
          </tr>
          <tr>
            <th className="p-0">
              <div className="sticky left-0 z-10 h-full w-8 border-b border-border bg-muted" aria-hidden />
            </th>
            <th className="p-0">
              <div className="sticky left-8 z-10 h-full border-b border-border bg-background px-2 py-1.5 text-left font-medium text-muted-foreground">
                &nbsp;
              </div>
            </th>
            {orderedColumns.map((col) => (
              <th
                key={col}
                className={cn(
                  "border-b border-border px-2 py-1.5 text-right font-medium text-muted-foreground",
                  effective?.col === col && "bg-yellow-100 dark:bg-yellow-500/10",
                )}
              >
                {col}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, rowIdx) => (
            // `row.key` is the extracted row LABEL, not an id — a table with
            // two "Difference" rows (a subtotal repeated further down, say)
            // is real, unremarkable data, so the index has to ride along to
            // keep the key unique.
            <tr key={`${row.key ?? "row"}-${rowIdx}`}>
              {/* Coordinate frame's row number, left of the business row
                  label — real spreadsheet numbering, same idea as the column
                  letters above. */}
              <td className="p-0">
                <div
                  className={cn(
                    "sticky left-0 z-10 h-full w-8 border-b border-border/40 bg-muted text-center text-[10px] text-muted-foreground/70",
                    effective?.row === rowIdx && "bg-yellow-100 dark:bg-yellow-500/10",
                  )}
                >
                  {rowNumbers[rowIdx] ?? ""}
                </div>
              </td>
              <td className="p-0">
                <div
                  className={cn(
                    "sticky left-8 z-10 h-full border-b border-border/40 bg-background px-2 py-1 text-muted-foreground",
                    effective?.row === rowIdx && "bg-yellow-100 dark:bg-yellow-500/10",
                  )}
                >
                  {row.key ?? "—"}
                </div>
              </td>
              {orderedColumns.map((col) => {
                const cell = row.cells[col];
                const isHovered = effective?.row === rowIdx && effective?.col === col;
                const inCrosshair = effective && (effective.row === rowIdx || effective.col === col);
                const isRemoteMatch = remoteMatch?.row === rowIdx && remoteMatch?.col === col;
                return (
                  <td
                    key={col}
                    ref={isRemoteMatch ? activeCellRef : undefined}
                    onMouseEnter={() => onCellEnter(rowIdx, col, cell?.source_cell ?? null)}
                    className={cn(
                      "border-b border-border/40 px-2 py-1 text-right tabular-nums transition-colors",
                      isHovered
                        ? "bg-yellow-300/70 dark:bg-yellow-500/40"
                        : inCrosshair && "bg-yellow-100 dark:bg-yellow-500/10",
                    )}
                    title={cell?.source_cell ?? undefined}
                  >
                    {cell ? (cell.value_formatted ?? cell.value ?? "—") : "—"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
