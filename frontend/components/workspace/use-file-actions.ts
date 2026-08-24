"use client";

import { useRef, useState } from "react";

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

  // Only ONE extraction is ever actually in flight — p1 is one real LLM call
  // per sheet, sequential within a file already, but nothing serialized
  // ACROSS files: kicking off several at once used to fire that many files'
  // worth of concurrent OpenAI calls, which is enough to trip the account's
  // own rate limit and fail sheets outright (429s, not a "file too big"
  // problem — a burst of simultaneous requests, confirmed against a real
  // extraction that lost 3 of 5 sheets this way). The queue and the
  // "something is running" flag are refs, not state: they only sequence
  // requests, they never render anything directly — `extracting` below is
  // what the UI reads, and it already includes every QUEUED file, not just
  // the one actually in flight, so a file waiting its turn still shows as
  // processing rather than looking stalled.
  const queueRef = useRef<string[]>([]);
  const runningRef = useRef(false);

  function drainQueue() {
    if (runningRef.current) return;
    const fileId = queueRef.current.shift();
    if (fileId === undefined) return;
    runningRef.current = true;
    void extractCaseFile(caseId, fileId).then((res) => {
      if (!res.ok && !res.cancelled) {
        setErrors((prev) => ({ ...prev, [fileId]: res.error }));
      }
      setExtracting((prev) => {
        const next = new Set(prev);
        next.delete(fileId);
        return next;
      });
      runningRef.current = false;
      drainQueue();
    });
  }

  function runExtraction(fileId: string) {
    if (queueRef.current.includes(fileId)) return;
    setExtracting((prev) => new Set(prev).add(fileId));
    setErrors((prev) => {
      if (!(fileId in prev)) return prev;
      const { [fileId]: _drop, ...rest } = prev;
      return rest;
    });
    queueRef.current.push(fileId);
    drainQueue();
  }

  // Every file an upload just minted, not just the first — queued one after
  // another rather than fired all at once, for the same rate-limit reason as
  // the case-wide auto-extract this feeds into.
  function handleUploaded(uploaded: UploadedFile[]) {
    for (const f of uploaded) runExtraction(f.file_id);
  }

  function cancelExtracting(fileId: string) {
    const queuedAt = queueRef.current.indexOf(fileId);
    if (queuedAt !== -1) {
      // Still waiting its turn, never actually started — nothing on the
      // backend to cancel, so just drop it from the queue instead of firing
      // a network call for a run that never began.
      queueRef.current.splice(queuedAt, 1);
      setExtracting((prev) => {
        const next = new Set(prev);
        next.delete(fileId);
        return next;
      });
      return;
    }
    // Already running — the in-flight `extractCaseFile` call from
    // `drainQueue` is what actually resolves (with `cancelled: true` once
    // the backend honors this flag), so `extracting` is NOT cleared here;
    // clearing it from two places would race whichever lands second.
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
