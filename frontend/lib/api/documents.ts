// OpenClose-owned document review API. Stackifier is behind the backend
// adapter; the frontend only sees canonical evidence and review state.

import type {
  DocumentReviewMutationResponse,
  DocumentReviewRequest,
  DocumentReviewResponse,
} from "@/lib/types";

import { scopedFetch, scopedFetchBinary, scopedFetchOrNull } from "./client";

function path(caseId: string, documentId: string): string {
  return `/cases/${encodeURIComponent(caseId)}/documents/${encodeURIComponent(documentId)}`;
}

export async function getDocumentReview(
  caseId: string,
  documentId: string,
): Promise<DocumentReviewResponse | null> {
  return scopedFetchOrNull<DocumentReviewResponse>(`${path(caseId, documentId)}/review`);
}

export async function getDocumentPageDataUri(
  caseId: string,
  documentId: string,
  page: number,
): Promise<string | null> {
  const bytes = await scopedFetchBinary(`${path(caseId, documentId)}/pages/${page}`);
  return `data:image/png;base64,${Buffer.from(bytes).toString("base64")}`;
}

export async function getDocumentEvidenceCropDataUri(
  caseId: string,
  documentId: string,
  evidenceId: string,
): Promise<string | null> {
  const bytes = await scopedFetchBinary(
    `${path(caseId, documentId)}/evidence/${encodeURIComponent(evidenceId)}/crop`,
  );
  return `data:image/png;base64,${Buffer.from(bytes).toString("base64")}`;
}

export async function reviewDocumentRow(
  caseId: string,
  documentId: string,
  request: DocumentReviewRequest,
): Promise<DocumentReviewMutationResponse> {
  return scopedFetch<DocumentReviewMutationResponse>(`${path(caseId, documentId)}/review`, {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export async function exportDocument(
  caseId: string,
  documentId: string,
): Promise<{ filename: string; csv: string; row_count: number }> {
  return scopedFetch<{ filename: string; csv: string; row_count: number }>(
    `${path(caseId, documentId)}/export`,
  );
}
