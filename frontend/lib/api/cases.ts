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

/** Renames one session — never admin-gated, unlike `renameCase`: it is a
 *  member's own conversation, not a record every other member reads. Also
 *  what a person reaches for to override an auto-generated title
 *  (`orch/run.py`'s `_maybe_title_session`) they don't like. */
export async function renameSession(
  caseId: string,
  sessionId: string,
  title: string,
): Promise<{ session_id: string; title: string }> {
  return scopedFetch<{ session_id: string; title: string }>(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}`,
    { method: "PATCH", body: JSON.stringify({ title }) },
  );
}

/** No `case_id`: the backend mints it (`case-NNN`, following the `case` ref_type)
 *  and returns it. A user names a case; the system identifies it. The distinction
 *  matters because `case_id` is what every Reference, turn and finding points at,
 *  so a rename must not be able to rewrite it.
 *
 *  The backend sets `extra="forbid"` on this body, so sending `case_id` is a 422
 *  rather than a field that gets quietly dropped. */
export interface CreateCaseInput {
  name: string;
  mode: CaseMode;
  /** The client this case is about. Required — unlike period below, an opener
   *  essentially always knows who the client is even when they don't know a
   *  workbook's exact date range. Lives on `case_metadata` now, one row per
   *  case, not on a singleton organization-level row: a tenant database holds
   *  many cases across many clients, and one org-wide entity_type/country
   *  could only ever describe one of them. */
  entity_type: string;
  country: string;
  /** May be omitted — a case can be opened with nothing flagged up front. */
  client_notes?: string[];
  /** Optional, and `/case/new` does not send them. `case_metadata.period_start/end` are
   *  nullable, and the backend rejects one without the other (`case_metadata_period_pair`),
   *  so these travel as a pair or not at all. */
  period_start?: string;
  period_end?: string;
  /** May be empty or omitted — a case can be opened with no workbooks. */
  files?: Array<{ filename: string; outlet: string | null }>;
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

/** Changes the case's label — never `case_id`, which is minted and permanent.
 *  403s unless the caller is `org:admin` (`deps.require_admin`), same posture
 *  as `deleteCase` below. */
export async function renameCase(
  caseId: string,
  name: string,
): Promise<{ case_id: string; name: string }> {
  return scopedFetch<{ case_id: string; name: string }>(
    `/cases/${encodeURIComponent(caseId)}`,
    { method: "PATCH", body: JSON.stringify({ name }) },
  );
}

/** Deletes the case and everything under it — irreversible, and 403s unless
 *  the caller is `org:admin` (`deps.require_admin`, checked again here even
 *  though `case/[id]/actions.ts`'s `deleteCase` already checked client-side;
 *  that check is UX, this one is the boundary). */
export async function deleteCase(caseId: string): Promise<void> {
  await scopedFetch<void>(`/cases/${encodeURIComponent(caseId)}`, { method: "DELETE" });
}
