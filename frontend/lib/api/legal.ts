// Legal documents and acceptance evidence.
//
// The document is public application content, so it uses apiFetch. Acceptance
// status and writes are tenant/member scoped and use scopedFetch. The backend
// owns the current version and hash; the browser never supplies either value.

import { apiFetch, scopedFetch } from "./client";

export interface TermsDocument {
  version: string;
  effective_date: string;
  sha256: string;
  markdown: string;
}

export interface TermsStatus {
  current_version: string;
  current_sha256: string;
  accepted: boolean;
  accepted_at: string | null;
  accepted_version: string | null;
}

export async function getTermsDocument(): Promise<TermsDocument> {
  return apiFetch<TermsDocument>("/legal/terms");
}

export async function getTermsStatus(): Promise<TermsStatus> {
  return scopedFetch<TermsStatus>("/legal/terms/status");
}

export async function acceptTerms(): Promise<void> {
  await scopedFetch<unknown>("/legal/terms/accept", { method: "POST" });
}
