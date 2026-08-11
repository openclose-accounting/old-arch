import Link from "next/link";

import { FileDemoGrid } from "@/components/files/file-demo-grid";
import { FileExtractButton } from "@/components/workspace/file-extract-button";
import { FileUploader } from "@/components/workspace/file-uploader";
import type { CaseFileRow, FileDemoResponse } from "@/lib/types";
import { hrefSelectingFile, type QueryParams } from "@/lib/url";
import { cn } from "@/lib/utils";

// Left pane — the evidence. Its whole job is that a claim made in the chat can be
// checked against the cell it came from without navigating away.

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
  return (
    <div className="flex h-full flex-col overflow-hidden border-r border-border">
      <div className="flex flex-wrap gap-1 border-b border-border p-2">
        {files.map((f) => (
          <Link
            key={f.file_id}
            href={hrefSelectingFile(params, f.file_id)}
            title={f.filename}
            className={cn(
              "max-w-40 truncate rounded-md px-2 py-1 text-xs transition-colors",
              f.file_id === selected?.file_id
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground hover:text-foreground",
              // A superseded file is still readable — an earlier version is
              // evidence too — but it must not look current.
              f.superseded_by && "line-through opacity-60",
            )}
          >
            {f.key || f.filename}
          </Link>
        ))}
        {/* Last in the strip, so adding a file does not move the file you are
            looking at. Wraps with the tabs — it is one of them, not a toolbar. */}
        <FileUploader caseId={caseId} />
      </div>

      <div className="flex-1 overflow-auto p-3">
        {!selected ? (
          <p className="text-sm text-muted-foreground">
            No files on this case yet — add one above.
          </p>
        ) : !demo ? (
          // Not an error: p1 has not run over this file. Distinct from "the file
          // is empty", which the grid itself reports. Actionable rather than
          // merely stated, since running p1 is the whole remedy.
          <FileExtractButton
            caseId={caseId}
            fileId={selected.file_id}
            filename={selected.filename}
          />
        ) : (
          <FileDemoGrid demo={demo} />
        )}
      </div>
    </div>
  );
}
