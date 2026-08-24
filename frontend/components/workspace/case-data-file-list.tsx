"use client";

import { Loader2, Trash2, X } from "lucide-react";

import { FileUploader } from "@/components/workspace/file-uploader";
import { ParamLink } from "@/components/workspace/param-link";
import { ResizeHandle } from "@/components/workspace/resize-handle";
import { useResizableWidth } from "@/components/workspace/use-resizable-width";
import type { CaseFileRow, UploadedFile } from "@/lib/types";
import { hrefSelectingFile, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

const MIN_WIDTH = 180;
const MAX_WIDTH = 420;
const DEFAULT_WIDTH = 240; // the old fixed grid column, `case-data-view.tsx`

// The Case Data view's left panel — every file on the case, as a plain list
// rather than the chat view's tab strip: this view's whole job is managing
// files, so the list needs room for a full filename and a per-row action, not
// a chip that has to fit both in ~10 characters.
//
// Split into two groups, "Processing" above the rest: `CaseDataView` starts
// p1 on every unprepped file the moment this view loads, so a file only ever
// sits in "Processing" for as long as its own extraction takes — the split is
// on `prepped` (server truth), not the client-local `extracting` set, so it
// still reads correctly right after a reload, before any extraction this
// browser kicked off has had a chance to register.
//
// State (which files are extracting, which is armed for delete) comes from
// `useFileActions`, owned by the parent (`CaseDataView`) and passed down —
// the main panel needs the same state to render its own two-state body, so it
// cannot live inside this component alone. Width is local to this component
// (`useResizableWidth`), same as `NavSheet`'s — a drag preference, not state
// the parent or a link needs to know about. Returns two flex siblings (panel,
// handle), not a single wrapping element, so `case-data-view.tsx`'s row can
// give the handle its own flex slot rather than nesting it inside the panel's
// own border — see `NavSheet` for the identical shape.
export function CaseDataFileList({
  caseId,
  files,
  selected,
  params,
  isAdmin,
  extracting,
  onUploaded,
  onCancelExtracting,
  onRequestDelete,
}: {
  caseId: string;
  files: CaseFileRow[];
  selected: CaseFileRow | null;
  params: QueryParams;
  isAdmin: boolean;
  extracting: Set<string>;
  onUploaded: (files: UploadedFile[]) => void;
  onCancelExtracting: (fileId: string) => void;
  onRequestDelete: (file: CaseFileRow) => void;
}) {
  const processing = files.filter((f) => !f.prepped);
  const ready = files.filter((f) => f.prepped);

  function row(f: CaseFileRow) {
    const isExtracting = extracting.has(f.file_id);
    const isSelected = f.file_id === selected?.file_id;
    return (
      <div
        key={f.file_id}
        className={cn(
          "group flex items-center gap-1 rounded-md pr-1 pl-2 text-sm transition-colors",
          // Orange is the one color reserved for "processing" here — nothing
          // else in this list uses it, so a glance down the list says which
          // files are still busy.
          isExtracting
            ? "bg-orange-500/10 text-orange-700 dark:text-orange-400"
            : isSelected
              ? "bg-muted text-foreground"
              : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
        )}
      >
        <ParamLink
          href={hrefSelectingFile(params, f.file_id)}
          title={f.filename}
          className={cn(
            "flex min-w-0 flex-1 items-center gap-1.5 truncate py-1.5",
            f.superseded_by && "line-through opacity-60",
          )}
        >
          {isExtracting && <Loader2 className="size-3.5 shrink-0 animate-spin" />}
          <span className="truncate">{f.key || f.filename}</span>
        </ParamLink>
        {isExtracting ? (
          <button
            type="button"
            onClick={() => onCancelExtracting(f.file_id)}
            title="Cancel extraction"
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

  const { width, onHandlePointerDown } = useResizableWidth(DEFAULT_WIDTH, MIN_WIDTH, MAX_WIDTH);

  return (
    <>
      <div className="flex h-full shrink-0 flex-col overflow-hidden" style={{ width }}>
        <div className="border-b border-border p-2">
          <FileUploader caseId={caseId} onUploaded={onUploaded} fullWidth />
        </div>

        <div className="flex-1 overflow-auto p-1.5">
          {files.length === 0 ? (
            <p className="p-2 text-sm text-muted-foreground">No files on this case yet.</p>
          ) : (
            <div className="flex flex-col gap-2">
              {/* Always on screen, not just while something is actually running —
                  its absence read as "nothing is happening" when it just as often
                  meant "everything already finished", and the two look identical
                  unless the section itself says which one it is. */}
              <div className="flex flex-col gap-0.5">
                <span className="px-2 pt-1 text-[10px] font-medium tracking-wide text-muted-foreground uppercase">
                  Processing
                </span>
                {processing.length > 0 ? (
                  processing.map(row)
                ) : (
                  <p className="px-2 py-1 text-xs text-muted-foreground">All files are processed!</p>
                )}
              </div>
              {ready.length > 0 && (
                <div className="flex flex-col gap-0.5">{ready.map(row)}</div>
              )}
            </div>
          )}
        </div>
      </div>

      <ResizeHandle onPointerDown={onHandlePointerDown} label="Resize file list" />
    </>
  );
}
