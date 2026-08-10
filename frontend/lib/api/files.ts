// The case's source workbooks and their extracted contents.

import type { CaseFilesResponse, FileDemoResponse } from "@/lib/types";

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
