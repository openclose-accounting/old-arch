"use client";

import { ChevronDown, Loader2, Trash2, X } from "lucide-react";

import { DeleteFileDialog } from "@/components/workspace/delete-file-dialog";
import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { FileExtractButton } from "@/components/workspace/file-extract-button";
import { FileUploader } from "@/components/workspace/file-uploader";
import { ParamLink } from "@/components/workspace/param-link";
import { useFileActions } from "@/components/workspace/use-file-actions";
import type { CaseFileRow, FileDemoResponse } from "@/lib/types";
import { hrefSelectingFile, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// Left pane of the CHAT view — the evidence. Its whole job is that a claim made
// in the chat can be checked against the cell it came from without navigating
// away. Untouched in shape since the Case Data view was added (see
// `case-data-view.tsx`): that is a different surface for a different job
// (browsing everything a file produced), this stays the quick evidence strip.
//
// A client component because it owns state a server render cannot — which
// files this browser just sent for extraction and is waiting on, which one (if any)
// is mid-delete-confirmation — via `useFileActions`, shared with
// `CaseDataFileList` so the two surfaces cannot drift on what "processing" or
// "cancelled" means.

export function FilePane({
  caseId,
  files,
  selected,
  demo,
  params,
  isAdmin,
}: {
  caseId: string;
  files: CaseFileRow[];
  selected: CaseFileRow | null;
  demo: FileDemoResponse | null;
  params: QueryParams;
  isAdmin: boolean;
}) {
  const {
    extracting,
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

  const selectedExtracting = selected
    ? extracting.has(selected.file_id)
    : false;
  const selectedProcessing =
    selectedExtracting || (selected ? !selected.prepped : false);

  return (
    <div className="flex h-full flex-col overflow-hidden border-r border-border">
      <div className="flex items-center gap-2 border-b border-border p-2">
        {files.length === 0 ? (
          <FileUploader caseId={caseId} onUploaded={handleUploaded} />
        ) : (
          // A hover-reveal dropdown rather than a click-to-open one: the panel
          // is one more `group-hover` state, not a controlled/focus-trapped
          // popover, because the only thing it does is preview and switch —
          // nothing here needs to stay open while you look elsewhere.
          // `group-focus-within` keeps it reachable without a pointer (tab
          // onto the trigger, or into a row's delete button) since hover alone
          // has no keyboard equivalent.
          <div className="group/files relative">
            <button
              type="button"
              title={
                selectedProcessing
                  ? `${selected?.filename} — processing`
                  : selected?.filename
              }
              className={cn(
                "flex max-w-56 items-center gap-1.5 rounded-md py-1 pr-1.5 pl-2 text-xs transition-colors outline-none",
                selectedProcessing
                  ? "bg-orange-500/10 text-orange-700 dark:text-orange-400"
                  : "bg-muted text-foreground hover:bg-muted/70",
              )}
            >
              {selectedExtracting && (
                <Loader2 className="size-3 shrink-0 animate-spin" />
              )}
              <span className="min-w-0 flex-1 truncate text-left">
                {selected ? selected.key || selected.filename : "Select a file"}
              </span>
              {selectedProcessing && !selectedExtracting && (
                <span className="shrink-0 text-[10px] opacity-80">
                  processing
                </span>
              )}
              <ChevronDown className="size-3 shrink-0 opacity-70" />
            </button>

            {/* Flush against the trigger (`top-full`, no margin) rather than
                floating a few pixels below it: a gap there is dead space no
                element covers, so while the panel is `invisible` the pointer
                crossing it drops out of `:hover` before ever reaching the
                panel and the dropdown snaps shut mid-move. The `pt-1.5`
                inside keeps the same visual spacing without leaving that gap
                un-hoverable. */}
            <div
              className={cn(
                "invisible absolute top-full left-0 z-20 pt-1.5 opacity-0 transition-opacity",
                "group-hover/files:visible group-hover/files:opacity-100 group-focus-within/files:visible group-focus-within/files:opacity-100",
              )}
            >
              <div className="flex max-h-72 w-64 flex-col gap-0.5 overflow-y-auto rounded-md border border-border bg-popover p-1.5 shadow-md">
                {files.map((f) => {
                  const isExtracting = extracting.has(f.file_id);
                  // `!f.prepped` catches a file that is not ready for a reason
                  // THIS tab never saw an extraction request for — auto-extraction
                  // kicked off from a different session, a reload mid-extraction, a
                  // prior attempt that failed silently as far as this tab knows.
                  // `isExtracting` alone is a client-local flag and misses all of
                  // those, which is what let an unprocessed file render identically
                  // to a ready one. Same orange reserved for "processing" as
                  // `CaseDataFileList`'s row — one color means one thing across
                  // both surfaces.
                  const isProcessing = isExtracting || !f.prepped;
                  return (
                    <span
                      key={f.file_id}
                      className={cn(
                        "relative flex items-center gap-1 rounded-md py-1 pr-1 pl-2 text-xs transition-colors",
                        isProcessing
                          ? "bg-orange-500/10 text-orange-700 dark:text-orange-400"
                          : f.file_id === selected?.file_id
                            ? "bg-primary text-primary-foreground"
                            : "text-muted-foreground hover:bg-muted hover:text-foreground",
                        // A superseded file is still readable — an earlier version is
                        // evidence too — but it must not look current.
                        f.superseded_by && "opacity-60",
                      )}
                    >
                      <ParamLink
                        href={hrefSelectingFile(params, f.file_id)}
                        title={
                          isProcessing
                            ? `${f.filename} — processing`
                            : f.filename
                        }
                        className={cn(
                          "flex min-w-0 flex-1 items-center gap-1.5 truncate",
                          f.superseded_by && "line-through",
                        )}
                      >
                        {isExtracting && (
                          <Loader2 className="size-3 shrink-0 animate-spin" />
                        )}
                        <span className="truncate">{f.key || f.filename}</span>
                        {isProcessing && !isExtracting && (
                          <span className="shrink-0 text-[10px] opacity-80">
                            processing
                          </span>
                        )}
                      </ParamLink>
                      <button
                        type="button"
                        onClick={() => requestDelete(f)}
                        disabled={!isAdmin}
                        title={
                          isAdmin
                            ? `Delete ${f.filename}`
                            : "Only organization admins can delete a file."
                        }
                        className="flex size-4 shrink-0 items-center justify-center rounded-sm opacity-70 transition-opacity hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                      >
                        <Trash2 className="size-3" />
                      </button>
                      {isExtracting && (
                        <button
                          type="button"
                          onClick={() => cancelExtracting(f.file_id)}
                          title="Cancel extraction"
                          className="absolute -top-1.5 -right-1.5 flex size-3.5 items-center justify-center rounded-full bg-background text-muted-foreground ring-1 ring-border transition-colors hover:text-destructive"
                        >
                          <X className="size-2.5" />
                        </button>
                      )}
                    </span>
                  );
                })}
                <div className="mt-0.5 border-t border-border pt-1.5">
                  <FileUploader caseId={caseId} onUploaded={handleUploaded} />
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="flex-1 overflow-auto p-3">
        {!selected ? (
          <p className="text-sm text-muted-foreground">
            No files on this case yet — add one above.
          </p>
        ) : extracting.has(selected.file_id) ? (
          <div className="flex flex-col gap-2">
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-3.5 shrink-0 animate-spin" />
              {selected.filename} is being extracted (one model call per sheet)…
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
        ) : selected.source_type === "pdf" ? (
          <div className="flex flex-col gap-2">
            <p className="text-sm text-muted-foreground">
              PDF evidence is imported into the OpenClose review workflow. Its
              source page and token evidence are available to reconciliation
              and sign-off; it is not rendered as a spreadsheet grid.
            </p>
          </div>
        ) : !demo ? (
          // Not an error: extraction has not run for this file (never uploaded through
          // this feature, or a previous attempt was cancelled or failed).
          // `FileExtractButton` is the manual fallback — auto-extraction only
          // fires once, right after upload; this is what lets the user retry it.
          <div className="flex flex-col gap-2">
            {errors[selected.file_id] && (
              <p className="text-xs text-destructive" role="alert">
                {errors[selected.file_id]}
              </p>
            )}
            <FileExtractButton
              caseId={caseId}
              fileId={selected.file_id}
              filename={selected.filename}
            />
          </div>
        ) : (
          <FileDemoGrid demo={demo} />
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
