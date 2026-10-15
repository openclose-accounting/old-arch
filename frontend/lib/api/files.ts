// Server-side wrappers for case file upload, extraction, and review.

import type {
  CaseFilesResponse,
  FileDemoResponse,
  UploadedDocument,
  UploadedFile,
} from "@/lib/types";

import { scopedFetch, scopedFetchOrNull } from "./client";

/** List file profiles for the case. */
export async function listFiles(caseId: string): Promise<CaseFilesResponse> {
  return scopedFetch<CaseFilesResponse>(`/cases/${encodeURIComponent(caseId)}/files`);
}

/** Return extracted rows, or null while they are unavailable. */
export async function getFileDemo(
  caseId: string,
  fileId: string,
): Promise<FileDemoResponse | null> {
  return scopedFetchOrNull<FileDemoResponse>(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/demo`,
  );
}

/** Upload PDF or spreadsheet sources as multipart form data. */
export async function uploadFiles(
  caseId: string,
  form: FormData,
): Promise<{ files: UploadedFile[]; documents?: UploadedDocument[] }> {
  return scopedFetch<{ files: UploadedFile[]; documents?: UploadedDocument[] }>(
    `/cases/${encodeURIComponent(caseId)}/files`,
    { method: "POST", body: form },
  );
}

/** Retry extraction for one uploaded workbook. Cancellation returns HTTP 409. */
export async function extractFile(caseId: string, fileId: string): Promise<unknown> {
  return scopedFetch(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/extract`,
    { method: "POST" },
  );
}

/** Delete a source and its derived rows. The backend requires an organization admin. */
export async function deleteFile(caseId: string, fileId: string): Promise<void> {
  await scopedFetch<void>(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}`,
    { method: "DELETE" },
  );
}

/** Request cancellation; false means no active or pending extraction remained. */
export async function cancelExtraction(
  caseId: string,
  fileId: string,
): Promise<{ cancelled: boolean }> {
  return scopedFetch<{ cancelled: boolean }>(
    `/cases/${encodeURIComponent(caseId)}/files/${encodeURIComponent(fileId)}/extract/cancel`,
    { method: "POST" },
  );
}
