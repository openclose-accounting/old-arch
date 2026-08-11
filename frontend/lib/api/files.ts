// The case's source workbooks and their extracted contents.

import type {
  CaseFilesResponse,
  FileDemoResponse,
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
): Promise<{ files: UploadedFile[] }> {
  return scopedFetch<{ files: UploadedFile[] }>(
    `/cases/${encodeURIComponent(caseId)}/files`,
    { method: "POST", body: form },
  );
}

/** Run p1 over one uploaded workbook. Slow — one model call per sheet — and
 *  deliberately not folded into the upload, so a failed extraction does not lose
 *  the bytes and a slow one does not time out the upload. */
export async function extractFile(caseId: string, fileId: string): Promise<unknown> {
  return scopedFetch(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/extract`,
    { method: "POST" },
  );
}
