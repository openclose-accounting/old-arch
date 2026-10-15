"use client";

import { Loader2, Trash2, X } from "lucide-react";

import { FileUploader } from "@/components/workspace/file-uploader";
import { ParamLink } from "@/components/workspace/param-link";
import { ResizeHandle } from "@/components/workspace/resize-handle";
import { useResizableWidth } from "@/components/workspace/use-resizable-width";
import { fileProcessingState } from "@/lib/file-processing-state";
import type { CaseFileRow, UploadedFile } from "@/lib/types";
import { hrefSelectingFile, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

const MIN_WIDTH = 180;
const MAX_WIDTH = 420;
const DEFAULT_WIDTH = 240; // the old fixed grid column, `case-data-view.tsx`
type PdfProfile = "bank_statement" | "invoice";

/** Case Data source list. FilePane shares the same processing-state mapping. */
export function CaseDataFileList({
  caseId,
  files,
  selected,
  params,
  isAdmin,
  onUploaded,
  onCancelExtracting,
  onRequestDelete,
}: {
  caseId: string;
  files: CaseFileRow[];
  selected: CaseFileRow | null;
  params: QueryParams;
  isAdmin: boolean;
  onUploaded: (files: UploadedFile[]) => void;
  onCancelExtracting: (fileId: string) => void;
  onRequestDelete: (file: CaseFileRow) => void;
}) {
  const bankStatements = files.filter(
    (file) => file.source_type === "pdf" && file.document_profile === "bank_statement",
  );
  const invoices = files.filter(
    (file) => file.source_type === "pdf" && file.document_profile === "invoice",
  );
  const spreadsheets = files.filter((file) => file.source_type !== "pdf");
  const legacyPdfs = files.filter(
    (file) => file.source_type === "pdf" && !file.document_profile,
  );

  function row(f: CaseFileRow) {
    const state = fileProcessingState(f);
    const isCanceled = state === "canceled";
    const isFailed = state === "failed";
    const isQueued = state === "queued";
    const isProcessing = state === "processing";
    const isSelected = f.file_id === selected?.file_id;
    return (
      <div
        key={f.file_id}
        className={cn(
          "group flex items-center gap-1 rounded-md pr-1 pl-2 text-sm transition-colors",
          // Orange is the one color reserved for "processing" here — nothing
          // else in this list uses it, so a glance down the list says which
          // files are still busy.
          isProcessing
            ? "bg-orange-500/10 text-orange-700 dark:text-orange-400"
            : isCanceled || isFailed
              ? "bg-muted/50 text-muted-foreground"
            : isSelected
              ? "bg-muted text-foreground"
              : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
        )}
      >
        <ParamLink
          href={hrefSelectingFile(params, f.file_id)}
          title={
            isCanceled
              ? `${f.filename} — extraction canceled; upload again to retry`
              : isFailed
                ? `${f.filename} — extraction failed; upload again to retry`
                : isQueued
                  ? `${f.filename} — waiting in the processing queue`
                  : isProcessing
                    ? `${f.filename} — extraction in progress`
                : f.filename
          }
          className={cn(
            "flex min-w-0 flex-1 items-center gap-1.5 truncate py-1.5",
            f.superseded_by && "line-through opacity-60",
          )}
        >
          {isProcessing && <Loader2 className="size-3.5 shrink-0 animate-spin" />}
          {(isCanceled || isFailed) && <span className="size-1.5 shrink-0 rounded-full bg-muted-foreground/60" />}
          <span className="truncate">{f.key || f.filename}</span>
          {(isQueued || isFailed || isCanceled) && (
            <span className="shrink-0 text-[10px] opacity-80">
              {state}
            </span>
          )}
        </ParamLink>
        {isProcessing || isQueued ? (
          <button
            type="button"
            onClick={() => onCancelExtracting(f.file_id)}
            title={isQueued ? "Cancel queued extraction" : "Cancel extraction"}
            className="flex size-5 shrink-0 items-center justify-center rounded-sm text-orange-700 transition-colors hover:bg-orange-500/20 dark:text-orange-400"
          >
            <X className="size-3.5" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onRequestDelete(f)}
            disabled={!isAdmin}
            title={isAdmin ? `Delete ${f.filename}` : "Only organization admins can delete a file."}
            className="flex size-5 shrink-0 items-center justify-center rounded-sm opacity-0 transition-opacity group-hover:opacity-70 hover:opacity-100! disabled:cursor-not-allowed disabled:opacity-0!"
          >
            <Trash2 className="size-3.5" />
          </button>
        )}
      </div>
    );
  }

  function bucket(
    title: string,
    description: string,
    bucketFiles: CaseFileRow[],
    upload: { accept: string; label: string; pdfProfile?: PdfProfile } | null,
  ) {
    const queued = bucketFiles.filter((file) => fileProcessingState(file) === "queued").length;
    const processing = bucketFiles.filter((file) => fileProcessingState(file) === "processing").length;
    return (
      <section className="rounded-md border border-border/70 p-1.5">
        <div className="flex items-start justify-between gap-2 px-1 pb-1">
          <div className="min-w-0">
            <h2 className="text-xs font-medium text-foreground">{title}</h2>
            <p className="text-[11px] leading-4 text-muted-foreground">{description}</p>
          </div>
          <span className="shrink-0 text-[10px] text-muted-foreground">
            {bucketFiles.length}
            {queued > 0 ? ` · ${queued} queued` : ""}
            {processing > 0 ? ` · ${processing} processing` : ""}
          </span>
        </div>
        {bucketFiles.length > 0 && <div className="flex flex-col gap-0.5">{bucketFiles.map(row)}</div>}
        {upload && (
          <div className="border-t border-border/70 pt-1.5">
            <FileUploader
              caseId={caseId}
              onUploaded={onUploaded}
              fullWidth
              accept={upload.accept}
              label={upload.label}
              pdfProfile={upload.pdfProfile}
            />
          </div>
        )}
        {bucketFiles.length === 0 && !upload && (
          <p className="px-1 py-1 text-xs text-muted-foreground">No files.</p>
        )}
      </section>
    );
  }

  const { width, onHandlePointerDown } = useResizableWidth(DEFAULT_WIDTH, MIN_WIDTH, MAX_WIDTH);

  return (
    <>
      <div className="flex h-full shrink-0 flex-col overflow-hidden" style={{ width }}>
        <div className="border-b border-border p-2">
          <p className="text-xs font-medium text-foreground">Import sources</p>
          <p className="mt-0.5 text-[11px] leading-4 text-muted-foreground">
            Keep bank statements and invoices in separate PDF groups so extraction uses the right fields.
          </p>
        </div>

        <div className="flex-1 overflow-auto p-1.5">
          <div className="flex flex-col gap-2">
            {bucket(
              "Bank statements",
              "PDF statements and settlement reports.",
              bankStatements,
              { accept: ".pdf", label: "+ add bank statements", pdfProfile: "bank_statement" },
            )}
            {bucket(
              "Invoices",
              "PDF invoices and bills.",
              invoices,
              { accept: ".pdf", label: "+ add invoices", pdfProfile: "invoice" },
            )}
            {bucket(
              "Spreadsheets",
              "Excel and CSV source files.",
              spreadsheets,
              { accept: ".xlsx,.xls,.csv", label: "+ add spreadsheets" },
            )}
            {legacyPdfs.length > 0 &&
              bucket(
                "Unclassified PDFs",
                "Older uploads need a deliberate profile before processing again.",
                legacyPdfs,
                null,
              )}
            {files.length === 0 && (
              <p className="p-2 text-sm text-muted-foreground">No files on this case yet.</p>
            )}
          </div>
        </div>
      </div>

      <ResizeHandle onPointerDown={onHandlePointerDown} label="Resize file list" />
    </>
  );
}
