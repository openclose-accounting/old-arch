"use server";

// Writes for the case workspace. Every mutation the UI can perform lives here —
// this is where the Clerk session is verified, and `lib/api/client.ts`'s
// `scopedFetch` is what turns it into a tenant-scoped request. A client component
// that fetched the backend directly would skip both.

import { revalidatePath } from "next/cache";

import { createSession, postTurn, type PostTurnInput } from "@/lib/api/chat";
import { extractFile, uploadFiles } from "@/lib/api/files";

export type ActionResult<T> = { ok: true; data: T } | { ok: false; error: string };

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
    // routing.md T-05). Revalidating shows the user's own turn at once and the
    // reply arrives through the streaming poll.
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Could not send." };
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

// --- workbooks ---------------------------------------------------------------

/** Upload workbooks onto an existing case.
 *
 *  `FormData` in and `FormData` out: the bytes arrive from the browser as parts and
 *  are forwarded as parts, never read into a JS value. An action that took `File[]`
 *  would serialise every workbook into the action payload, which is the wrong shape
 *  for a 20MB spreadsheet.
 *
 *  Extraction is NOT kicked here — see `extractCaseFile`. p1 is one model call per
 *  sheet, so a user who uploaded four files should see four files appear, not a
 *  spinner that owns the page while the extractor thinks.
 */
export async function uploadCaseFiles(
  caseId: string,
  form: FormData,
): Promise<ActionResult<{ count: number }>> {
  const chosen = form.getAll("files").filter((f) => f instanceof File && f.size > 0);
  if (chosen.length === 0) return { ok: false, error: "Choose at least one file." };

  try {
    const { files } = await uploadFiles(caseId, form);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: { count: files.length } };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Upload failed." };
  }
}

/** Run p1 over one uploaded workbook, then re-render so its grid appears. Slow by
 *  nature — the caller should show that it is working. */
export async function extractCaseFile(
  caseId: string,
  fileId: string,
): Promise<ActionResult<null>> {
  try {
    await extractFile(caseId, fileId);
    revalidatePath(`/case/${caseId}`);
    return { ok: true, data: null };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : "Extraction failed." };
  }
}
