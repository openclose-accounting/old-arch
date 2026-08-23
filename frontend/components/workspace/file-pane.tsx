"use client";

import { Loader2, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { cancelCaseFileExtraction, extractCaseFile } from "@/app/case/[id]/actions";
import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { FileExtractButton } from "@/components/workspace/file-extract-button";
import { FileUploader } from "@/components/workspace/file-uploader";
import type { CaseFileRow, FileDemoResponse, UploadedFile } from "@/lib/types";
import { hrefSelectingFile, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// Left pane — the evidence. Its whole job is that a claim made in the chat can be
// checked against the cell it came from without navigating away.
//
// A client component (not the server component it used to be) because it owns
// one piece of state a server render cannot: which files THIS browser just
// kicked p1 for and is waiting on. There is no "processing" column on
// `file_profiles` to read that back from — a file is either prepped or it
// isn't — so "extracting" here is optimistic, local, and cleared the moment
// the extraction call settles (success, failure, or cancellation).

export function FilePane({
  caseId,
  files,
  selected,
  demo,
  params,
}: {
  caseId: string;
  files: CaseFileRow[];
  selected: CaseFileRow | null;
  demo: FileDemoResponse | null;
  params: QueryParams;
}) {
  const [extracting, setExtracting] = useState<Set<string>>(new Set());
  const [errors, setErrors] = useState<Record<string, string>>({});

  function runExtraction(fileId: string) {
    setExtracting((prev) => new Set(prev).add(fileId));
    setErrors((prev) => {
      if (!(fileId in prev)) return prev;
      const { [fileId]: _drop, ...rest } = prev;
      return rest;
    });
    void extractCaseFile(caseId, fileId).then((res) => {
      if (!res.ok && !res.cancelled) {
        setErrors((prev) => ({ ...prev, [fileId]: res.error }));
      }
      setExtracting((prev) => {
        const next = new Set(prev);
        next.delete(fileId);
        return next;
      });
    });
  }

  // Every file the upload just minted, not just the first — a multi-select
  // upload should process in parallel, the same way four `extract` clicks
  // would have, not queue behind each other.
  function handleUploaded(uploaded: UploadedFile[]) {
    for (const f of uploaded) runExtraction(f.file_id);
  }

  function cancel(fileId: string) {
    // Only asks the backend to stop; `extracting` is NOT cleared here. The
    // `extractCaseFile` call `runExtraction` kicked off is what actually
    // resolves — with `cancelled: true` once the backend honors this flag —
    // and clearing the flag from two places would race whichever lands second.
    void cancelCaseFileExtraction(caseId, fileId);
  }

  return (
    <div className="flex h-full flex-col overflow-hidden border-r border-border">
      <div className="flex flex-wrap gap-1 border-b border-border p-2">
        {files.map((f) => {
          const isExtracting = extracting.has(f.file_id);
          return (
            <span key={f.file_id} className="relative inline-flex">
              <Link
                href={hrefSelectingFile(params, f.file_id)}
                title={f.filename}
                className={cn(
                  "flex max-w-40 items-center gap-1.5 truncate rounded-md px-2 py-1 text-xs transition-colors",
                  f.file_id === selected?.file_id
                    ? "bg-primary text-primary-foreground"
                    : "bg-muted text-muted-foreground hover:text-foreground",
                  // A superseded file is still readable — an earlier version is
                  // evidence too — but it must not look current.
                  f.superseded_by && "line-through opacity-60",
                )}
              >
                {isExtracting && <Loader2 className="size-3 shrink-0 animate-spin" />}
                <span className="truncate">{f.key || f.filename}</span>
              </Link>
              {isExtracting && (
                <button
                  type="button"
                  onClick={(e) => {
                    // Not a navigation — the chip underneath is a Link.
                    e.preventDefault();
                    e.stopPropagation();
                    cancel(f.file_id);
                  }}
                  title="Cancel extraction"
                  className="absolute -right-1.5 -top-1.5 flex size-3.5 items-center justify-center rounded-full bg-background text-muted-foreground ring-1 ring-border transition-colors hover:text-destructive"
                >
                  <X className="size-2.5" />
                </button>
              )}
            </span>
          );
        })}
        {/* Last in the strip, so adding a file does not move the file you are
            looking at. Wraps with the tabs — it is one of them, not a toolbar. */}
        <FileUploader caseId={caseId} onUploaded={handleUploaded} />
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
                onClick={() => cancel(selected.file_id)}
                className="rounded-md border border-border px-2 py-1 text-xs transition-colors hover:border-ring"
              >
                cancel
              </button>
            </div>
          </div>
        ) : !demo ? (
          // Not an error: p1 has not run over this file (never uploaded through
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
    </div>
  );
}
