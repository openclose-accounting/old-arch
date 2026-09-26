"use client";

import { useRef, useState, useTransition } from "react";

import { uploadCaseFiles } from "@/app/case/[id]/actions";
import type { UploadedFile } from "@/lib/types";
import { cn } from "@/lib/utils";

type PdfProfile = "bank_statement" | "invoice";

// The "add files" affordance — the chat view's tab strip (a small dashed
// chip) and the Case Data view's file list (a full-width first button) both
// use this, `fullWidth` picking which. A client component because the file
// picker is browser state — but it does no fetching of its own: the bytes go
// to a Server Action, which is where the Clerk session is verified.
//
// A hidden <input type="file"> behind a button, rather than a styled input,
// because the native control cannot be made to match either host and its
// label text is not ours to set.

export function FileUploader({
  caseId,
  onUploaded,
  fullWidth = false,
  pdfProfile: fixedPdfProfile,
  accept = ".xlsx,.xls,.csv,.pdf",
  label = "+ add files",
}: {
  caseId: string;
  // Called with the minted file ids on a successful upload, so the parent can
  // start extraction for each file immediately — auto-extraction lives in the parent, not
  // here, because the parent is also what owns the "which files are extracting"
  // state the tab strip and body panel both read from.
  onUploaded?: (files: UploadedFile[]) => void;
  fullWidth?: boolean;
  pdfProfile?: PdfProfile;
  accept?: string;
  label?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const showsPdfProfile = accept.split(",").some((value) => value.trim().toLowerCase() === ".pdf") && !fixedPdfProfile;
  const [selectedPdfProfile, setSelectedPdfProfile] = useState<PdfProfile>(
    fixedPdfProfile ?? "bank_statement",
  );

  function choose(list: FileList | null) {
    if (!list || list.length === 0) return;
    setError(null);

    const form = new FormData();
    // `files` repeated, matching the backend's `list[UploadFile]`. One field name
    // for many parts is what makes a multi-select a single request.
    for (const file of Array.from(list)) form.append("files", file);
    form.set("pdf_profile", selectedPdfProfile);

    start(async () => {
      const res = await uploadCaseFiles(caseId, form);
      if (!res.ok) setError(res.error);
      else onUploaded?.(res.data.files);
      // The pane re-renders from the server on success — `uploadCaseFiles`
      // revalidates the case path, so there is no local list to update here.
      if (input.current) input.current.value = "";
    });
  }

  return (
    <>
      <div className={cn("flex items-center gap-2", fullWidth && "flex-wrap")}>
        <button
          type="button"
          onClick={() => input.current?.click()}
          disabled={pending}
          className={cn(
            "rounded-md border border-dashed border-border text-muted-foreground transition-colors hover:border-ring hover:text-foreground disabled:opacity-60",
            fullWidth ? "flex-1 px-3 py-1.5 text-sm" : "px-2 py-1 text-xs",
          )}
        >
          {pending ? "uploading…" : label}
        </button>
        {showsPdfProfile && (
          <label className="flex items-center gap-1 text-[11px] text-muted-foreground">
            PDF type
            <select
              aria-label="PDF type"
              value={selectedPdfProfile}
              onChange={(event) =>
                setSelectedPdfProfile(event.target.value as PdfProfile)
              }
              disabled={pending}
              className="rounded border border-border bg-background px-1.5 py-1 text-[11px] text-foreground"
            >
              <option value="bank_statement">Bank statement</option>
              <option value="invoice">Invoice</option>
            </select>
          </label>
        )}
      </div>
      <input
        ref={input}
        type="file"
        multiple
        accept={accept}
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
