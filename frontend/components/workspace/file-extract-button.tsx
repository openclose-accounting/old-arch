"use client";

import { useState, useTransition } from "react";

import { extractCaseFile } from "@/app/case/[id]/actions";

// Shown only for a file that has not been extracted. Extraction is one model call per
// sheet, so this is an explicit act with a visible cost rather than something the
// upload does silently — and a failure says so here instead of leaving a file that
// is quietly never prepped.

export function FileExtractButton({
  caseId,
  fileId,
  filename,
}: {
  caseId: string;
  fileId: string;
  filename: string;
}) {
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);

  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm text-muted-foreground">
        {filename} hasn&apos;t been extracted yet.
      </p>
      <div>
        <button
          type="button"
          disabled={pending}
          onClick={() => {
            setError(null);
            start(async () => {
              const res = await extractCaseFile(caseId, fileId);
              if (!res.ok) setError(res.error);
            });
          }}
          className="rounded-md border border-border px-2 py-1 text-xs transition-colors hover:border-ring disabled:opacity-60"
        >
          {pending ? "extracting… (one model call per sheet)" : "extract this file"}
        </button>
      </div>
      {error && (
        <p className="text-xs text-destructive" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
