// The centre pane's data — what the system has concluded about the case.
//
// Reconciliation is the only work type implemented today, so most of this data
// describes reconciliations. The page can also show case files and conversations.

import type {
  AppendNoteRow,
  FindingsResponse,
  QuestionsResponse,
  RelationshipDetail,
  WorkspaceResponse,
} from "@/lib/types";

import { scopedFetch, scopedFetchOrNull } from "./client";

/** `recon_plan` + the `file_relationship_report` view, in one call: the
 *  workspace always renders both and splitting them would be two round
 *  trips for one screen. */
export async function getWorkspace(caseId: string): Promise<WorkspaceResponse> {
  return scopedFetch<WorkspaceResponse>(`/cases/${encodeURIComponent(caseId)}/workspace`);
}

export async function getRelationship(
  caseId: string,
  relationshipId: string,
): Promise<RelationshipDetail | null> {
  return scopedFetchOrNull<RelationshipDetail>(
    `/cases/${encodeURIComponent(caseId)}/relationships/${encodeURIComponent(relationshipId)}`,
  );
}

/** Open questions block work; answered ones are history. The caller decides
 *  which it wants — the workspace shows open, the audit sheet shows both. */
export async function listQuestions(
  caseId: string,
  status?: "open" | "answered",
): Promise<QuestionsResponse> {
  const q = status ? `?status=${status}` : "";
  return scopedFetch<QuestionsResponse>(`/cases/${encodeURIComponent(caseId)}/questions${q}`);
}

/** The `orch_findings_log` view — recon results, working notes and append notes
 *  as one ordered feed. Read, never assembled client-side: the view already
 *  computes `restates`, and rebuilding that here would be a second
 *  implementation of "what changed". */
export async function listFindings(caseId: string, since = 0): Promise<FindingsResponse> {
  return scopedFetch<FindingsResponse>(
    `/cases/${encodeURIComponent(caseId)}/findings?since=${since}`,
  );
}

/** Notes appended to one record, by reference. */
export async function listNotes(
  caseId: string,
  ref?: { ref_type: string; ref_id: string },
): Promise<{ notes: AppendNoteRow[] }> {
  const q = ref ? `?ref_type=${ref.ref_type}&ref_id=${encodeURIComponent(ref.ref_id)}` : "";
  return scopedFetch<{ notes: AppendNoteRow[] }>(
    `/cases/${encodeURIComponent(caseId)}/notes${q}`,
  );
}
