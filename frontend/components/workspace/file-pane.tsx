"use client";

import { ChevronDown, Loader2, Trash2, X } from "lucide-react";

import { DeleteFileDialog } from "@/components/workspace/delete-file-dialog";
import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { FileExtractButton } from "@/components/workspace/file-extract-button";
import { FileUploader } from "@/components/workspace/file-uploader";
import { ParamLink } from "@/components/workspace/param-link";
import { useFileActions } from "@/components/workspace/use-file-actions";
import { fileProcessingState } from "@/lib/file-processing-state";
import type { CaseFileRow, FileDemoResponse } from "@/lib/types";
import { hrefSelectingFile, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

/** Chat-side source preview and file selector. */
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
  const selectedState = selected
    ? fileProcessingState(selected, selectedExtracting)
    : "ready";
  const selectedProcessing = selectedState === "processing";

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
                selected && selectedState !== "ready"
                  ? `${selected.filename} — ${selectedState}`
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
              {selected && selectedState !== "ready" && !selectedExtracting && (
                <span className="shrink-0 text-[10px] opacity-80">
                  {selectedState}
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
                  const state = fileProcessingState(f, isExtracting);
                  const isProcessing = state === "processing";
                  const isQueued = state === "queued";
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
                          state !== "ready"
                            ? `${f.filename} — ${state}`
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
                        {state !== "ready" && !isExtracting && (
                          <span className="shrink-0 text-[10px] opacity-80">
                            {state}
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
                      {(isExtracting || isQueued || isProcessing) && (
                        <button
                          type="button"
                          onClick={() => cancelExtracting(f.file_id)}
                          title={isQueued ? "Cancel queued import" : "Cancel import; an in-flight provider request may finish"}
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
              {selectedState === "queued"
                ? "PDF import is queued and waiting for a worker."
                : selectedState === "processing"
                  ? "PDF import is running. Source evidence will appear when it finishes."
                  : selectedState === "failed"
                    ? "PDF import failed. Fix the provider or profile issue, then remove and upload the file again."
                    : selectedState === "canceled"
                      ? "PDF import canceled. An in-flight provider request may still finish; later stages are stopped. Upload a new copy to retry."
                      : "PDF evidence is imported. Its source page and token evidence are available to reconciliation and sign-off; it is not rendered as a spreadsheet grid."}
            </p>
            {(selectedState === "queued" || selectedState === "processing") && (
              <button
                type="button"
                onClick={() => cancelExtracting(selected.file_id)}
                className="self-start rounded-md border border-border px-2 py-1 text-xs transition-colors hover:border-ring"
              >
                Cancel PDF import
              </button>
            )}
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
