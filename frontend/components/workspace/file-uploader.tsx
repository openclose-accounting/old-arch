"use client";

import { useRef, useState, useTransition } from "react";

import { uploadCaseFiles } from "@/app/case/[id]/actions";

// The "add files" affordance in the file pane's tab strip. A client component
// because the file picker is browser state — but it does no fetching of its own:
// the bytes go to a Server Action, which is where the Clerk session is verified.
//
// A hidden <input type="file"> behind a button, rather than a styled input,
// because the native control cannot be made to match the strip and its label
// text is not ours to set.

export function FileUploader({ caseId }: { caseId: string }) {
  const input = useRef<HTMLInputElement>(null);
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);

  function choose(list: FileList | null) {
    if (!list || list.length === 0) return;
    setError(null);

    const form = new FormData();
    // `files` repeated, matching the backend's `list[UploadFile]`. One field name
    // for many parts is what makes a multi-select a single request.
    for (const file of Array.from(list)) form.append("files", file);

    start(async () => {
      const res = await uploadCaseFiles(caseId, form);
      if (!res.ok) setError(res.error);
      // The pane re-renders from the server on success — `uploadCaseFiles`
      // revalidates the case path, so there is no local list to update here.
      if (input.current) input.current.value = "";
    });
  }

  return (
    <>
      <button
        type="button"
        onClick={() => input.current?.click()}
        disabled={pending}
        className="rounded-md border border-dashed border-border px-2 py-1 text-xs text-muted-foreground transition-colors hover:border-ring hover:text-foreground disabled:opacity-60"
      >
        {pending ? "uploading…" : "+ add files"}
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept=".xlsx,.xls,.csv"
        className="hidden"
        onChange={(e) => choose(e.target.files)}
      />
      {error && (
        <span className="w-full text-xs text-destructive" role="alert">
          {error}
        </span>
      )}
    </>
  );
}
