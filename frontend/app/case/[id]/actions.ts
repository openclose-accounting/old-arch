"use server";

// Writes for the case workspace. Every mutation the UI can perform lives here —
// this is where the Clerk session is verified, and `lib/api/client.ts`'s
// `scopedFetch` is what turns it into a tenant-scoped request. A client component
// that fetched the backend directly would skip both.

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { auth } from "@clerk/nextjs/server";

import {
  createSession,
  postTurn,
  stopSession,
  resolveAmbiguousFlag,
  reviewMatch,
  type PostTurnInput,
} from "@/lib/api/chat";
import {
  deleteCase as deleteCaseApi,
  renameCase as renameCaseApi,
  renameSession as renameSessionApi,
} from "@/lib/api/cases";
import { ApiError } from "@/lib/api/client";
import {
  cancelExtraction,
  deleteFile as deleteFileApi,
  extractFile,
  uploadFiles,
} from "@/lib/api/files";
import { getPlanEntry, getTransaction } from "@/lib/api/records";
import { getRelationship } from "@/lib/api/workspace";
import {
  exportDocument,
  getDocumentEvidenceCropDataUri,
  getDocumentPageDataUri,
  reviewDocumentRow,
} from "@/lib/api/documents";
import type {
  DocumentReviewMutationResponse,
  DocumentReviewRequest,
} from "@/lib/types";
import type { ReconPlanEntry, RelationshipDetail, TransactionDetail, UploadedFile } from "@/lib/types";
import { singleDatabaseMode } from "@/lib/local-development";

export type ActionResult<T> =
  | { ok: true; data: T }
  // `cancelled` is set only on the one path that needs to react differently to
  // its own failure: `extractCaseFile` returning "the user cancelled this" (409)
  // rather than "the model failed" (502) — the two look the same as a bare
  // `{ok:false}` and a caller that can't tell them apart shows a scary error for
  // something the user asked for.
  | { ok: false; error: string; cancelled?: boolean };

export async function sendTurn(
  caseId: string,
  sessionId: string,
  input: PostTurnInput,
): Promise<ActionResult<{ turn_id: string }>> {
  if (!input.text.trim()) return { ok: false, error: "Nothing to send." };
  try {
    const data = await postTurn(caseId, sessionId, {
      ...input,
      text: input.text.trim(),
    });
    // The turn lands immediately; the reply does not (write-then-enqueue,
    //). Revalidating shows the user's own turn at once and the
    // reply arrives through the streaming poll.
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not send." };
  }
}

/** Stop the session's open turn. Synchronous on the backend — the turn is
 *  concluded (with a "Stopped." reply) by the time this resolves — so the pane
 *  refreshes straight after rather than waiting for its next poll tick. */
export async function stopSessionAction(
  caseId: string,
  sessionId: string,
): Promise<ActionResult<null>> {
  try {
    await stopSession(caseId, sessionId);
    return { ok: true, data: null };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not stop." };
  }
}

/** One `recon_plan` entry — `PlanApprovalCard` (a client component; `lib/api/*`
 *  is server-only) fetches each of its steps through this to show the files
 *  on each side and the params. A read, so no `revalidatePath`. */
export async function fetchPlanEntry(
  caseId: string,
  planId: string,
): Promise<ActionResult<ReconPlanEntry | null>> {
  try {
    return { ok: true, data: await getPlanEntry(caseId, planId) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not load the plan." };
  }
}

/** One `file_relationship` in full — `MatchReviewCard` (a client component;
 *  `lib/api/*` is server-only) fetches it to show each pending match's
 *  members with their declared columns. A read, so no `revalidatePath`. */
export async function fetchRelationship(
  caseId: string,
  relationshipId: string,
): Promise<ActionResult<RelationshipDetail | null>> {
  try {
    return { ok: true, data: await getRelationship(caseId, relationshipId) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not load the relationship." };
  }
}

/** One transaction — `MatchReviewCard` (a client component; `lib/api/*` is
 *  server-only) fetches each match member through this to show its declared
 *  columns. A read, so no `revalidatePath`. */
export async function fetchTransaction(
  caseId: string,
  transactionId: string,
): Promise<ActionResult<TransactionDetail | null>> {
  try {
    return { ok: true, data: await getTransaction(caseId, transactionId) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not load the transaction." };
  }
}

/** Accept or reject one proposed reconciliation match. Revalidates so the card's
 *  own next fetch (and the relationship's counts elsewhere on the page)
 *  reflect the review immediately — there is no streaming poll to wait on,
 *  since nothing here calls a model. */
export async function reviewMatchAction(
  caseId: string,
  sessionId: string,
  matchId: string,
  action: "accept" | "reject",
): Promise<ActionResult<{ event: string }>> {
  try {
    const data = await reviewMatch(caseId, sessionId, matchId, action);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: { event: data.event } };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not record your review." };
  }
}

/** Resolve one ambiguous-flag entry ( item 4). */
export async function resolveFlagAction(
  caseId: string,
  relationshipId: string,
  id: string,
): Promise<ActionResult<null>> {
  try {
    await resolveAmbiguousFlag(caseId, relationshipId, id);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: null };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not resolve the flag." };
  }
}

export async function startSession(
  caseId: string,
  title: string,
): Promise<ActionResult<{ session_id: string }>> {
  try {
    const data = await createSession(caseId, title.trim() || "New conversation");
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not start a session." };
  }
}

/** Rename one chat session. Not admin-gated, unlike `renameCase` — this is
 *  the caller's own conversation, not a record every other member reads.
 *  Also what overrides an auto-generated title someone doesn't like. */
export async function renameSession(
  caseId: string,
  sessionId: string,
  title: string,
): Promise<ActionResult<{ title: string }>> {
  const trimmed = title.trim();
  if (!trimmed) return { ok: false, error: "Chat name is required." };

  try {
    const data = await renameSessionApi(caseId, sessionId, trimmed);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: { title: data.title } };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not rename the chat." };
  }
}

// --- workbooks ---------------------------------------------------------------

/** Upload workbooks onto an existing case.
 *
 *  `FormData` in and `FormData` out: the bytes arrive from the browser as parts and
 *  are forwarded as parts, never read into a JS value. An action that took `File[]`
 *  would serialise every workbook into the action payload, which is the wrong shape
 *  for a 20MB spreadsheet.
 *
 *  Extraction is NOT kicked here — see `extractCaseFile`. Returning the minted
 *  file IDs (rather than just a count) so the caller can start spreadsheet extraction for
 *  each one right after, without re-listing the case's files to find them.
 */
export async function uploadCaseFiles(
  caseId: string,
  form: FormData,
): Promise<ActionResult<{ files: UploadedFile[] }>> {
  const chosen = form.getAll("files").filter((f) => f instanceof File && f.size > 0);
  if (chosen.length === 0) return { ok: false, error: "Choose at least one file." };

  try {
    const { files } = await uploadFiles(caseId, form);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: { files } };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Upload failed." };
  }
}

/** Extract rows from one uploaded workbook, then re-render so its grid appears. Slow by
 *  nature — the caller should show that it is working, and may call
 *  `cancelCaseFileExtraction` while this is still pending.
 *
 *  A cancellation surfaces here as an `ApiError` with `status === 409`
 *  (`routers/files.py`'s `extract_file`) — reported as `{ok:false, cancelled:
 *  true}` rather than a generic failure, so the caller can quietly reset the
 *  file to "not extracted" instead of showing an error the user caused on
 *  purpose. */
export async function extractCaseFile(
  caseId: string,
  fileId: string,
): Promise<ActionResult<null>> {
  try {
    await extractFile(caseId, fileId);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: null };
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      return { ok: false, error: "Extraction cancelled.", cancelled: true };
    }
    return { ok: false, error: e instanceof Error ? e.message : "Extraction failed." };
  }
}

/** Ask a running `extractCaseFile` to stop before its next sheet. Fire-and-forget
 *  from the caller's point of view — the pending `extractCaseFile` call is what
 *  actually resolves (with `cancelled: true`) once the backend honors this, so
 *  this action does not itself revalidate anything. */
export async function cancelCaseFileExtraction(
  caseId: string,
  fileId: string,
): Promise<ActionResult<{ cancelled: boolean }>> {
  try {
    const data = await cancelExtraction(caseId, fileId);
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not cancel." };
  }
}

export async function loadDocumentPageAction(
  caseId: string,
  documentId: string,
  page: number,
): Promise<ActionResult<string | null>> {
  try {
    return { ok: true, data: await getDocumentPageDataUri(caseId, documentId, page) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not load the PDF page." };
  }
}

export async function loadDocumentEvidenceCropAction(
  caseId: string,
  documentId: string,
  evidenceId: string,
): Promise<ActionResult<string | null>> {
  try {
    return {
      ok: true,
      data: await getDocumentEvidenceCropDataUri(caseId, documentId, evidenceId),
    };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not load the source crop." };
  }
}

export async function reviewDocumentRowAction(
  caseId: string,
  documentId: string,
  request: DocumentReviewRequest,
): Promise<ActionResult<DocumentReviewMutationResponse>> {
  try {
    const data = await reviewDocumentRow(caseId, documentId, request);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not save the document review." };
  }
}

export async function exportDocumentAction(
  caseId: string,
  documentId: string,
): Promise<ActionResult<{ filename: string; csv: string; row_count: number }>> {
  try {
    return { ok: true, data: await exportDocument(caseId, documentId) };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not export the document." };
  }
}

/** Delete one file, its stored bytes, and the rows extracted from it. Irreversible.
 *
 *  Gated to `org:admin` here AND on the backend (`deps.require_admin`), same
 *  posture as `deleteCase` below: this check produces the clean error message,
 *  that one is the actual boundary. No `redirect` afterward — unlike a case,
 *  there is still a page to be on; `revalidatePath` alone drops the file from
 *  the tab strip and lets the selection fall back to whatever is left. */
export async function deleteCaseFile(
  caseId: string,
  fileId: string,
): Promise<ActionResult<null>> {
  const { orgRole } = await auth();
  if (orgRole !== "org:admin" && !singleDatabaseMode) {
    return { ok: false, error: "Only organization admins can delete a file." };
  }

  try {
    await deleteFileApi(caseId, fileId);
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not delete the file." };
  }
  revalidatePath(`/case/${caseId}`);
  return { ok: true, data: null };
}

// --- rename ------------------------------------------------------------------

/** Change the case's label. Gated to `org:admin`, same posture as `deleteCase`
 *  below — a smaller edit, but still one every other member reads. */
export async function renameCase(
  caseId: string,
  name: string,
): Promise<ActionResult<{ name: string }>> {
  const trimmed = name.trim();
  if (!trimmed) return { ok: false, error: "Case name is required." };

  const { orgRole } = await auth();
  if (orgRole !== "org:admin" && !singleDatabaseMode) {
    return { ok: false, error: "Only organization admins can rename a case." };
  }

  try {
    const data = await renameCaseApi(caseId, trimmed);
    // Both: the card on the dashboard and the header on the case's own page
    // both show the name, and either could be where this was called from.
    revalidatePath("/");
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: { name: data.name } };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not rename the case." };
  }
}

// --- delete ------------------------------------------------------------------

/** Delete the case and everything under it. Irreversible.
 *
 *  Gated to `org:admin` here AND on the backend (`deps.require_admin`) — this
 *  check is the one that produces a clean error message; that one is the
 *  actual boundary, since a server action is still a request this app's own
 *  frontend controls, not a wall between the caller and the database. */
export async function deleteCase(caseId: string): Promise<ActionResult<null>> {
  const { orgRole } = await auth();
  if (orgRole !== "org:admin" && !singleDatabaseMode) {
    return { ok: false, error: "Only organization admins can delete a case." };
  }

  try {
    await deleteCaseApi(caseId);
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not delete the case." };
  }
  revalidatePath("/");
  redirect("/");
}
