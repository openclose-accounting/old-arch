"use client";

import { Loader2, PanelLeft, PanelRight } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { CaseDataFileList } from "@/components/workspace/case-data-file-list";
import { DeleteFileDialog } from "@/components/workspace/delete-file-dialog";
import { EdgeTab } from "@/components/workspace/edge-tab";
import { FileExtractButton } from "@/components/workspace/file-extract-button";
import { ParamLink } from "@/components/workspace/param-link";
import { TransactionsList, type CellHover } from "@/components/workspace/transactions-list";
import { useFileActions } from "@/components/workspace/use-file-actions";
import type { CaseFileRow, FileDemoResponse, TransactionRow } from "@/lib/types";
import {
  hrefTogglingAutoNav,
  hrefTogglingCaseFileList,
  hrefTogglingFileView,
  isAutoNavOn,
  isCaseFileListOpen,
  isFileViewOpen,
  type QueryParams,
} from "@/lib/url";
import { cn } from "@/lib/utils";

// The "Case Data" view — everything about getting workbooks in and watching
// what p1 made of them, separate from the chat workspace (`page.tsx` picks
// between the two on the `view` param). A different job than the chat view's
// file pane: that one is a quick evidence lookup beside a conversation, this
// one is the whole screen and needs room for a real file list, a processing
// state, and the extracted data itself.
//
// Owns `useFileActions` once, at this level, because both children below need
// the SAME extracting/confirming state: cancelling from the list must be the
// same click as cancelling from the main panel, not two states that can
// disagree about whether a file is still processing.
export function CaseDataView({
  caseId,
  files,
  selected,
  demo,
  transactions,
  params,
  isAdmin,
}: {
  caseId: string;
  files: CaseFileRow[];
  selected: CaseFileRow | null;
  demo: FileDemoResponse | null;
  transactions: TransactionRow[];
  params: QueryParams;
  isAdmin: boolean;
}) {
  const {
    extracting,
    errors,
    confirming,
    deleting,
    deleteError,
    runExtraction,
    handleUploaded,
    cancelExtracting,
    requestDelete,
    closeConfirm,
    confirmDelete,
  } = useFileActions(caseId);

  const isExtracting = selected != null && extracting.has(selected.file_id);
  const failed = selected != null && Boolean(errors[selected.file_id]);

  // Every unprocessed file on the case starts p1 itself, not just whichever
  // one happens to be selected — this whole screen exists to watch that
  // processing happen, so a file should not have to be clicked into first.
  // `attemptedRef` is the one-shot guard: once a file has been handed to
  // `runExtraction` here it is never re-queued by this effect again, so a
  // failure (`errors[file_id]` set) does not turn into a retry loop —
  // `FileExtractButton` on the selected file's own panel is the deliberate
  // retry for that case.
  const attemptedRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    for (const f of files) {
      if (f.prepped || extracting.has(f.file_id) || errors[f.file_id]) continue;
      if (attemptedRef.current.has(f.file_id)) continue;
      attemptedRef.current.add(f.file_id);
      runExtraction(f.file_id);
    }
  }, [files, extracting, errors, runExtraction]);

  // "Top to bottom based on the file": `case_all_transactions` has no row
  // ordering of its own — the read model sorts by `(source_tab,
  // transaction_id)`, and `transaction_id` is a content hash, so that lands
  // in an order with no relationship to where a row actually sits in the
  // workbook. Sheet order comes from `demo.sheets`, in the order p1 walked
  // them (the workbook's own tab order); row order within a sheet comes from
  // the row number embedded in `source_cell` (e.g. "B12" -> 12) — the closest
  // thing available to "where this was on the page" without the backend
  // carrying a row index of its own.
  const orderedTransactions = useMemo(() => {
    const sheetOrder = new Map((demo?.sheets ?? []).map((s, i) => [s.sheet ?? "", i]));
    const rowOf = (cell: string | null) => {
      const n = cell?.match(/\d+/)?.[0];
      return n ? parseInt(n, 10) : Number.MAX_SAFE_INTEGER;
    };
    const colOf = (cell: string | null) => cell?.match(/^[A-Za-z]+/)?.[0] ?? "";
    return [...transactions].sort((a, b) => {
      const ta = sheetOrder.get(a.source_tab) ?? Number.MAX_SAFE_INTEGER;
      const tb = sheetOrder.get(b.source_tab) ?? Number.MAX_SAFE_INTEGER;
      if (ta !== tb) return ta - tb;
      const ra = rowOf(a.source_cell);
      const rb = rowOf(b.source_cell);
      if (ra !== rb) return ra - rb;
      return colOf(a.source_cell).localeCompare(colOf(b.source_cell));
    });
  }, [transactions, demo]);

  const flistOpen = isCaseFileListOpen(params);
  const gridOpen = isFileViewOpen(params);
  const autoNavOn = isAutoNavOn(params);

  // The two-way link between "All Transactions" and "File View": one shared
  // (tab, cell) plus which side's mouse is actually on it, so the side
  // that's just following along knows to scroll while the side under the
  // cursor does not fight the pointer — see `TransactionsList`'s `CellHover`.
  // Gated at the SOURCE (these setters no-op while off), not just where
  // `hover` gets displayed — otherwise a hover already in flight the instant
  // Auto-Navigate is switched off leaves a stale cross-highlight sitting on
  // screen until the next unrelated hover event happens to clear it.
  const [hover, setHover] = useState<CellHover>(null);
  const onHoverTxn = useCallback(
    (h: { tab: string; cell: string } | null) => {
      if (autoNavOn) setHover(h ? { ...h, source: "transactions" } : null);
    },
    [autoNavOn],
  );
  const onHoverCell = useCallback(
    (h: { tab: string; cell: string } | null) => {
      if (autoNavOn) setHover(h ? { ...h, source: "grid" } : null);
    },
    [autoNavOn],
  );
  // Covers the moment the toggle itself flips off: whatever was hovered a
  // second ago is cleared outright rather than left to linger until the
  // pointer happens to move.
  useEffect(() => {
    if (!autoNavOn) setHover(null);
  }, [autoNavOn]);

  return (
    <div className="flex flex-1 overflow-hidden">
      <EdgeTab
        side="left"
        label={flistOpen ? "Hide file navigator" : "Show file navigator"}
        icon={PanelLeft}
        href={hrefTogglingCaseFileList(params)}
      />
      <EdgeTab
        side="right"
        label={gridOpen ? "Hide file view" : "Show file view"}
        icon={PanelRight}
        href={hrefTogglingFileView(params)}
      />

      {flistOpen && (
        <CaseDataFileList
          caseId={caseId}
          files={files}
          selected={selected}
          params={params}
          isAdmin={isAdmin}
          extracting={extracting}
          onUploaded={handleUploaded}
          onCancelExtracting={cancelExtracting}
          onRequestDelete={requestDelete}
        />
      )}

      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {!selected ? (
          <p className="p-4 text-sm text-muted-foreground">
            No files on this case yet — add one on the left.
          </p>
        ) : (
          <>
            <div className="flex items-center justify-between gap-3 border-b border-border px-3 py-2">
              <span className="text-sm font-medium">{selected.filename}</span>
              {/* Rightmost point of this bar, not the global header — this is a
                  Case Data setting, not page chrome. Never disables the local
                  hover cross-hair (that only ever colors what's already under
                  the pointer); it just stops a hover on one side from
                  scrolling the other. Yellow on the track, matched to the
                  hover highlight color itself, so the switch reads as "the
                  yellow thing" toggle rather than needing its own legend. */}
              <ParamLink
                href={hrefTogglingAutoNav(params)}
                role="switch"
                aria-checked={autoNavOn}
                aria-label="Auto-Navigate"
                title="Auto-Navigate"
                className="flex shrink-0 items-center gap-1.5"
              >
                <span className="text-xs text-muted-foreground">Auto-Navigate</span>
                <span
                  className={cn(
                    "relative inline-flex h-5 w-9 items-center rounded-full transition-colors",
                    autoNavOn ? "bg-yellow-400 dark:bg-yellow-500/70" : "bg-muted",
                  )}
                >
                  <span
                    className={cn(
                      "inline-block size-3.5 rounded-full bg-background shadow transition-transform",
                      autoNavOn ? "translate-x-[18px]" : "translate-x-1",
                    )}
                  />
                </span>
              </ParamLink>
            </div>

            {!demo && !failed ? (
              // Covers both "the effect above just kicked it off" and "the
              // `extracting` flag has flipped true" — no visible gap between
              // them, since `runExtraction` sets that flag synchronously.
              <div className="flex flex-col gap-2 p-4">
                <p className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="size-3.5 shrink-0 animate-spin" />
                  Data is being processed (one model call per sheet)…
                </p>
                <div>
                  <button
                    type="button"
                    onClick={() => cancelExtracting(selected.file_id)}
                    className="rounded-md border border-border px-2 py-1 text-xs transition-colors hover:border-ring"
                  >
                    cancel
                  </button>
                </div>
              </div>
            ) : !demo ? (
              // Failed (or was cancelled) once already — `attemptedRef` won't
              // auto-fire it again, so this is the deliberate retry.
              <div className="flex flex-col gap-2 p-4">
                <p className="text-xs text-destructive" role="alert">
                  {errors[selected.file_id]}
                </p>
                <FileExtractButton
                  caseId={caseId}
                  fileId={selected.file_id}
                  filename={selected.filename}
                />
              </div>
            ) : (
              // Done: every transaction extracted from this file on the left,
              // the raw sheet grid (the same "demo" view the chat pane uses) on
              // the right, so a transaction can be checked against the cell it
              // came from without leaving this screen either. File View is the
              // one the right `EdgeTab` hides — All Transactions then takes the
              // full width rather than leaving a blank column behind.
              <div className={cn("grid flex-1 overflow-hidden", gridOpen ? "grid-cols-2" : "grid-cols-1")}>
                <div
                  className={cn(
                    "flex flex-col overflow-hidden",
                    gridOpen && "border-r border-border",
                  )}
                >
                  <div className="border-b border-border px-3 py-1.5 text-xs font-medium text-muted-foreground">
                    All Transactions
                  </div>
                  <div className="overflow-auto">
                    <TransactionsList
                      transactions={orderedTransactions}
                      params={params}
                      hover={autoNavOn ? hover : null}
                      onHover={onHoverTxn}
                    />
                  </div>
                </div>
                {gridOpen && (
                  <div className="flex flex-col overflow-hidden">
                    <div className="border-b border-border px-3 py-1.5 text-xs font-medium text-muted-foreground">
                      File View
                    </div>
                    <div className="overflow-auto p-3">
                      <FileDemoGrid
                        demo={demo}
                        hover={autoNavOn ? hover : null}
                        onHoverCell={onHoverCell}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>

      <DeleteFileDialog
        confirming={confirming}
        deleting={deleting}
        deleteError={deleteError}
        onOpenChange={closeConfirm}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
