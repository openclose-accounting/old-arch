// The case's source workbooks and their extracted contents.

import type {
  CaseFilesResponse,
  FileDemoResponse,
  UploadedDocument,
  UploadedFile,
} from "@/lib/types";

import { scopedFetch, scopedFetchOrNull } from "./client";

/** `file_profiles` for the case. */
export async function listFiles(caseId: string): Promise<CaseFilesResponse> {
  return scopedFetch<CaseFilesResponse>(`/cases/${encodeURIComponent(caseId)}/files`);
}

/** A file's extraction as a read-only grid. Null when the file exists but p1 has
 *  not run over it — a normal state during upload, not an error, which is why
 *  this is the `OrNull` variant. */
export async function getFileDemo(
  caseId: string,
  fileId: string,
): Promise<FileDemoResponse | null> {
  return scopedFetchOrNull<FileDemoResponse>(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/demo`,
  );
}

/** Put workbooks on a case. Multipart, so the bytes are streamed as parts rather
 *  than serialised into a Server Action payload.
 *
 *  Takes an already-built `FormData` whose `files` entries are the uploads — the
 *  caller is a Server Action that received it from the form, and rebuilding it
 *  here would mean reading every file into memory a second time. */
export async function uploadFiles(
  caseId: string,
  form: FormData,
): Promise<{ files: UploadedFile[]; documents?: UploadedDocument[] }> {
  return scopedFetch<{ files: UploadedFile[]; documents?: UploadedDocument[] }>(
    `/cases/${encodeURIComponent(caseId)}/files`,
    { method: "POST", body: form },
  );
}

/** Run p1 over one uploaded workbook. Slow — one model call per sheet — and
 *  deliberately not folded into the upload, so a failed extraction does not lose
 *  the bytes and a slow one does not time out the upload.
 *
 *  Cancellable while in flight: see `cancelExtraction`. A cancelled run rejects
 *  with an `ApiError` whose `status` is 409, not a generic failure — the caller
 *  tells the two apart by that status rather than by parsing the message. */
export async function extractFile(caseId: string, fileId: string): Promise<unknown> {
  return scopedFetch(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/extract`,
    { method: "POST" },
  );
}

/** Ask an in-flight extraction to stop before its next sheet. Best-effort: the
 *  backend answers `{cancelled: false}` rather than erroring when there was
 *  nothing left to cancel (already finished, already failed, never started) —
 *  that is a normal race with the extraction itself, not a caller mistake. */
/** Delete one file outright — its bytes and everything p1 extracted from it.
 *  403s unless the caller is `org:admin` (`deps.require_admin`, checked again
 *  here even though `case/[id]/actions.ts`'s `deleteCaseFile` already checked
 *  client-side; that check is UX, this one is the boundary). */
export async function deleteFile(caseId: string, fileId: string): Promise<void> {
  await scopedFetch<void>(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}`,
    { method: "DELETE" },
  );
}

export async function cancelExtraction(
  caseId: string,
  fileId: string,
): Promise<{ cancelled: boolean }> {
  return scopedFetch<{ cancelled: boolean }>(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/extract/cancel`,
    { method: "POST" },
  );
}
