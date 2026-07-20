import Link from "next/link";

import { FileDemoGrid } from "@/components/files/file-demo-grid";
import type { CaseFileRow, FileDemoResponse } from "@/lib/types";
import { hrefSelectingReconFile, type QueryParams } from "@/lib/url";

// The reconciliation tab's left pane (p3-recon-spec.md §6: "file pane —
// read-only spreadsheets; v1 from p1"). File switching is a plain link like
// every other filter in this app — state lives in the URL, not component
// state.
export function FilePane({
  files,
  selected,
  demo,
  params,
}: {
  files: CaseFileRow[];
  selected: string | undefined;
  demo: FileDemoResponse | null;
  params: QueryParams;
}) {
  return (
    <div className="space-y-3 rounded-lg border border-border p-4">
      <div className="flex flex-wrap gap-1.5">
        {files.map((f) => (
          <Link
            key={f.file}
            href={hrefSelectingReconFile(params, f.file)}
            className={
              "rounded-full border px-2 py-0.5 text-xs " +
              (f.file === selected
                ? "border-foreground bg-foreground text-background"
                : "border-border text-muted-foreground hover:bg-muted")
            }
          >
            {f.file}
          </Link>
        ))}
      </div>
      {demo ? (
        <FileDemoGrid demo={demo} />
      ) : (
        <p className="text-sm text-muted-foreground">
          {selected ? "Failed to load this file." : "No files for this case."}
        </p>
      )}
    </div>
  );
}
