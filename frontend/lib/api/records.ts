// Individual records the overlays resolve a Reference into — transactions and
// the audit trail. Kept in one module because they are the same thing from the
// UI's side: "show me the record behind this chip".

import type { AuditResponse, TransactionDetail, TransactionsResponse } from "@/lib/types";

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
 *  list. Keyed by filename, not `file_id`: `case_all_transactions` carries the
 *  raw `source_file_name` (see the backend's `list_transactions` docstring), and
 *  `CaseFileRow.filename` is already what the caller has in hand. */
export async function listTransactions(
  caseId: string,
  sourceFileName: string,
): Promise<TransactionsResponse> {
  return scopedFetch<TransactionsResponse>(
    `/cases/${encodeURIComponent(caseId)}/transactions?source_file_name=${encodeURIComponent(sourceFileName)}`,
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
