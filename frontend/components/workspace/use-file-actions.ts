"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  cancelCaseFileExtraction,
  deleteCaseFile,
} from "@/app/case/[id]/actions";
import type { CaseFileRow } from "@/lib/types";

const NO_EXTRACTIONS = new Set<string>();

/** Shared file actions for the chat and Case Data surfaces.
 *
 * Uploads enqueue durable workflow jobs on the server. The browser is only a
 * status observer; it does not schedule extraction or own correctness state.
 */
export function useFileActions(caseId: string) {
  const router = useRouter();
  const [confirming, setConfirming] = useState<CaseFileRow | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  function handleUploaded() {
    router.refresh();
  }

  function cancelExtracting(fileId: string) {
    void cancelCaseFileExtraction(caseId, fileId).then(() => router.refresh());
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
    setConfirming(null);
    setDeleteError(null);
    router.refresh();
  }

  return {
    extracting: NO_EXTRACTIONS,
    errors: {} as Record<string, string>,
    confirming,
    deleting,
    deleteError,
    handleUploaded,
    cancelExtracting,
    requestDelete,
    closeConfirm,
    confirmDelete,
  };
}
