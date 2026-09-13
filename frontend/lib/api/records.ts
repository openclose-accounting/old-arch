// Individual records the overlays resolve a Reference into — transactions and
// the audit trail. Kept in one module because they are the same thing from the
// UI's side: "show me the record behind this chip".

import type {
  AuditResponse,
  ReconPlanEntry,
  TransactionDetail,
  TransactionsResponse,
} from "@/lib/types";

import { scopedFetch, scopedFetchOrNull } from "./client";

export async function getTransaction(
  caseId: string,
  txnId: string,
): Promise<TransactionDetail | null> {
  return scopedFetchOrNull<TransactionDetail>(
    `/cases/${encodeURIComponent(caseId)}/transactions/${encodeURIComponent(txnId)}`,
  );
}

/** Every transaction extracted from one file — the Case Data view's transaction
 *  list. Keyed by `file_id`, a `file_ref` (`CaseFileRow.file_id`). */
export async function listTransactions(
  caseId: string,
  fileId: string,
): Promise<TransactionsResponse> {
  return scopedFetch<TransactionsResponse>(
    `/cases/${encodeURIComponent(caseId)}/transactions?file_id=${encodeURIComponent(fileId)}`,
  );
}

/** One `recon_plan` entry — `plan-approval-card.tsx` (T5) reads a proposed
 *  step's files and params off it. */
export async function getPlanEntry(
  caseId: string,
  planId: string,
): Promise<ReconPlanEntry | null> {
  return scopedFetchOrNull<ReconPlanEntry>(
    `/cases/${encodeURIComponent(caseId)}/plan/${encodeURIComponent(planId)}`,
  );
}

/** The `audit_trail` view, optionally narrowed to one record.
 *
 *  `database.md` decides there is no separate audit event log: every record
 *  already carries `created_at` + `by_entity` and is append-only, so the trail is
 *  a view over those timestamps. This reads it. */
export async function getAuditTrail(
  caseId: string,
  ref?: { ref_type: string; ref_id: string },
): Promise<AuditResponse> {
  const q = ref ? `?ref_type=${ref.ref_type}&ref_id=${encodeURIComponent(ref.ref_id)}` : "";
  return scopedFetch<AuditResponse>(`/cases/${encodeURIComponent(caseId)}/audit${q}`);
}
