"use client";

import { useState } from "react";

import {
  cancelCaseFileExtraction,
  deleteCaseFile,
  extractCaseFile,
} from "@/app/case/[id]/actions";
import type { CaseFileRow, UploadedFile } from "@/lib/types";

// Shared between `FilePane` (the chat view's file strip) and `CaseDataFileList`
// (the Case Data view's file list) — both need the exact same upload-then-
// auto-extract, cancel, and delete-with-confirm state machine, just with
// different chrome around it. One hook, so the two surfaces cannot drift on
// what "processing" or "cancelled" means.
//
// Every piece of state here is client-local and optimistic: there is no
// "processing" column on `file_profiles` to read it back from (a file is
// either prepped or it isn't), so this hook's job is entirely about what THIS
// browser just kicked off and is waiting on.
export function useFileActions(caseId: string) {
  const [extracting, setExtracting] = useState<Set<string>>(new Set());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [confirming, setConfirming] = useState<CaseFileRow | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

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

  // Every file an upload just minted, not just the first — a multi-select
  // upload should process in parallel, the same way N `extract` clicks would
  // have, not queue behind each other.
  function handleUploaded(uploaded: UploadedFile[]) {
    for (const f of uploaded) runExtraction(f.file_id);
  }

  function cancelExtracting(fileId: string) {
    // Only asks the backend to stop; `extracting` is NOT cleared here. The
    // `extractCaseFile` call `runExtraction` kicked off is what actually
    // resolves — with `cancelled: true` once the backend honors this flag —
    // and clearing the flag from two places would race whichever lands second.
    void cancelCaseFileExtraction(caseId, fileId);
  }

  function requestDelete(file: CaseFileRow) {
    setConfirming(file);
  }

  function closeConfirm(open: boolean) {
    if (open) return;
    setConfirming(null);
    setDeleteError(null);
  }

  async function confirmDelete() {
    if (!confirming) return;
    setDeleting(true);
    const res = await deleteCaseFile(caseId, confirming.file_id);
    setDeleting(false);
    if (!res.ok) {
      setDeleteError(res.error);
      return;
    }
    // Both surfaces re-render from the server — `deleteCaseFile` revalidates
    // the case path, so there is no local list to trim here.
    setConfirming(null);
    setDeleteError(null);
  }

  return {
    extracting,
    errors,
    confirming,
    deleting,
    deleteError,
    runExtraction,
    handleUploaded,
    cancelExtracting,
    requestDelete,
    closeConfirm,
    confirmDelete,
  };
}
