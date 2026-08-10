"use server";

// Writes for the case workspace. Every mutation the UI can perform lives here —
// this is where the Clerk session is verified, and `lib/api/client.ts`'s
// `scopedFetch` is what turns it into a tenant-scoped request. A client component
// that fetched the backend directly would skip both.

import { revalidatePath } from "next/cache";

import { createSession, postTurn, type PostTurnInput } from "@/lib/api/chat";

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
