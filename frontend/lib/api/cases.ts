// Cases and their sessions. Mirrors the backend's `/cases` router.

import type {
  CaseDetail,
  CaseMode,
  CasesResponse,
  SessionsResponse,
} from "@/lib/types";

import { scopedFetch } from "./client";

/** Every case in the organization, each with its `case_overview` counts.
 *
 *  Scoped by the organization resolved from the Clerk session — never by a path
 *  segment. `database.md` is tenant-blind by construction: by the time a case
 *  query runs, the connection already points at exactly one organization. */
export async function listCases(): Promise<CasesResponse> {
  return scopedFetch<CasesResponse>("/cases");
}

export async function getCase(caseId: string): Promise<CaseDetail> {
  return scopedFetch<CaseDetail>(`/cases/${encodeURIComponent(caseId)}`);
}

export async function listSessions(caseId: string): Promise<SessionsResponse> {
  return scopedFetch<SessionsResponse>(`/cases/${encodeURIComponent(caseId)}/sessions`);
}

export interface CreateCaseInput {
  case_id: string;
  mode: CaseMode;
  period_start: string;
  period_end: string;
  files: Array<{ filename: string; outlet: string | null }>;
}

/** Creates `case_metadata` + one `file_profiles` row per upload, then kicks p1
 *  extraction. Returns immediately — extraction is watched via `listFiles`'s
 *  `prepped` flag, the same way onboarding watches provisioning. */
export async function createCase(input: CreateCaseInput): Promise<{ case_id: string }> {
  return scopedFetch<{ case_id: string }>("/cases", {
    method: "POST",
    body: JSON.stringify(input),
  });
}
