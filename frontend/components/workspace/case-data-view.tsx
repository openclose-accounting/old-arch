"use client";

import { Loader2, PanelLeft, PanelRight } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { DocumentReviewView } from "@/components/workspace/document-review-view";
import { CaseDataFileList } from "@/components/workspace/case-data-file-list";
import { DeleteFileDialog } from "@/components/workspace/delete-file-dialog";
import { EdgeTab } from "@/components/workspace/edge-tab";
import { FileExtractButton } from "@/components/workspace/file-extract-button";
import { ParamLink } from "@/components/workspace/param-link";
import { TransactionsList, type CellHover } from "@/components/workspace/transactions-list";
import { useFileActions } from "@/components/workspace/use-file-actions";
import type { CaseFileRow, FileDemoResponse, TransactionRow } from "@/lib/types";
import type { DocumentReviewResponse } from "@/lib/types";
import { fileProcessingState } from "@/lib/file-processing-state";
import {
  hrefTogglingAutoNav,
  hrefOpeningChat,
  hrefTogglingCaseFileList,
  hrefTogglingFileView,
  isAutoNavOn,
  isCaseFileListOpen,
  isFileViewOpen,
  type QueryParams,
} from "@/lib/url";
import { cn } from "@/lib/utils";

// The "Case Data" view — everything about getting workbooks in and watching
// what extraction found, separate from the chat workspace (`page.tsx` picks
// between the two on the `view` param). A different job than the chat view's
// file pane: that one is a quick evidence lookup beside a conversation, this
// one is the whole screen and needs room for a real file list, a processing
// state, and the extracted data itself.
//
// Owns `useFileActions` once, at this level, because both children below need
// the same delete and cancellation actions.
export function CaseDataView({
  caseId,
  files,
  selected,
  demo,
  transactions,
  documentReview,
  initialPageImage,
  params,
  isAdmin,
}: {
  caseId: string;
  files: CaseFileRow[];
  selected: CaseFileRow | null;
  demo: FileDemoResponse | null;
  transactions: TransactionRow[];
  documentReview: DocumentReviewResponse | null;
  initialPageImage: string | null;
  params: QueryParams;
  isAdmin: boolean;
}) {
  const {
    errors,
    confirming,
    deleting,
    deleteError,
    handleUploaded,
    cancelExtracting,
    requestDelete,
    closeConfirm,
    confirmDelete,
  } = useFileActions(caseId);

  const failed = selected != null && Boolean(errors[selected.file_id]);
  const selectedFileState = selected ? fileProcessingState(selected) : "ready";

  // "Top to bottom based on the file": `case_all_transactions` has no row
  // ordering of its own — the read model sorts by `(sheet, transaction_id)`,
  // and `transaction_id` is a content hash, so that lands in an order with no
  // relationship to where a row actually sits in the workbook. Sheet order
  // comes from `demo.sheets`, in the order the workbook presents them (the workbook's own
  // tab order); row order within a sheet is just `source_row` — one data row
  // is now one real row of the sheet (`rows.py`), not a cell address to
  // parse a row number back out of.
  const orderedTransactions = useMemo(() => {
    const sheetOrder = new Map((demo?.sheets ?? []).map((s, i) => [s.sheet ?? "", i]));
    return [...transactions].sort((a, b) => {
      const ta = sheetOrder.get(a.sheet) ?? Number.MAX_SAFE_INTEGER;
      const tb = sheetOrder.get(b.sheet) ?? Number.MAX_SAFE_INTEGER;
      if (ta !== tb) return ta - tb;
      return a.source_row - b.source_row;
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
            {selected.source_type !== "pdf" && (
              <div className="flex items-center justify-between gap-3 border-b border-border px-3 py-2">
                <span className="text-sm font-medium">{selected.filename}</span>
                {/* Auto-Navigate belongs to spreadsheet cell linking. PDF
                    review has its own field-to-evidence selection and should
                    not show an unrelated toggle. */}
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
                      autoNavOn ? "bg-primary" : "bg-muted",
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
            )}

            {selected.source_type === "pdf" ? (
              selectedFileState === "ready" && selected.canonical_document_id && documentReview ? (
                <DocumentReviewView
                  caseId={caseId}
                  documentId={selected.canonical_document_id}
                  review={documentReview}
                  initialPageImage={initialPageImage}
                  continueHref={hrefOpeningChat(params)}
                />
              ) : (
                <div className="flex flex-col items-start gap-2 p-4 text-sm text-muted-foreground">
                  {(selectedFileState === "queued" || selectedFileState === "processing") && (
                    <Loader2 className="size-3.5 animate-spin" />
                  )}
                  <p>
                    {selectedFileState === "queued"
                      ? "PDF import is queued; cancel now to prevent the worker from starting."
                      : selectedFileState === "processing"
                        ? "PDF import is processing. Cancel stops later steps; a provider request already in flight may still finish."
                        : selectedFileState === "failed"
                          ? "PDF import failed. Fix the provider or profile issue, then upload the file again."
                          : selectedFileState === "canceled"
                            ? "PDF import canceled. An in-flight provider request may still finish; later stages are stopped. The original file is preserved."
                            : "PDF import finished, but its review data is not available."}
                  </p>
                  {(selectedFileState === "queued" || selectedFileState === "processing") && (
                    <button
                      type="button"
                      onClick={() => cancelExtracting(selected.file_id)}
                      className="rounded-md border border-border px-2 py-1 text-xs text-foreground transition-colors hover:border-ring"
                    >
                      Cancel import
                    </button>
                  )}
                </div>
              )
            ) : !demo && !failed ? (
              // Covers both "the effect above just kicked it off" and "the
              // `extracting` flag has flipped true" — no visible gap between
              // them, since the server projection is the durable processing state.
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
