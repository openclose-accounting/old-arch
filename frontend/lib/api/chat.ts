// The conversation. `turns` in, `orch_submitTo_user` out.

import type { ChatResponse, Reference, StreamingReply } from "@/lib/types";

import { scopedFetch } from "./client";

/** The session's turns plus the replies they point at.
 *
 *  Replies arrive as a map keyed by `reply_id` rather than inlined on the turn:
 *  a `turns` row of type 'assistant' carries a `reply_id` and never the prose
 *  (`assembler.md` — a message carries references, code resolves them), and
 *  flattening them here would make the wire shape disagree with the table. */
export async function getChat(caseId: string, sessionId: string): Promise<ChatResponse> {
  return scopedFetch<ChatResponse>(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}/chat`,
  );
}

/** Just the open reply's chunks. What the client polls while a reply streams —
 *  ~200 chunks in ten seconds for one reply, so this stays as small as possible
 *  and never re-sends the turn list. */
export async function getStreaming(
  caseId: string,
  sessionId: string,
  since = 0,
): Promise<StreamingReply | null> {
  return scopedFetch<StreamingReply | null>(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}` +
      `/chat/streaming?since=${since}`,
  );
}

export interface PostTurnInput {
  text: string;
  /** Set when this turn answers a queued question — that is how an answer is
   *  recorded (`turns.answers_question`), not by mutating `questions`. */
  answers_question?: string | null;
  /** Only meaningful alongside `answers_question` on a `plan_approval` card
   *  (D4) — Approve sends `"approved"`, Amend sends `"amended"`. Recorded,
   *  never inferred from the mere presence of an answer (R-66). */
  verdict?: "approved" | "amended" | null;
  /** Records `@`-mentioned in the composer. */
  references?: Reference[];
}

/** Writes a `turns` row of type 'user'. 202: the record lands, then the worker is
 *  told about it (`routing.md` T-05 — write-then-enqueue), so a reply is not
 *  available when this returns. */
export async function postTurn(
  caseId: string,
  sessionId: string,
  input: PostTurnInput,
): Promise<{ turn_id: string }> {
  return scopedFetch<{ turn_id: string }>(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}/turns`,
    { method: "POST", body: JSON.stringify(input) },
  );
}

/** Request cancellation of the active turn. The backend writes an immediate
 * stopped reply and the worker exits at its next model/tool boundary. */
export async function stopSession(
  caseId: string,
  sessionId: string,
): Promise<{ ok: boolean; stopped: string[]; reply?: string }> {
  return scopedFetch(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}/stop`,
    { method: "POST" },
  );
}

/** Accept or reject one agent-recon match from the review card (T14).
 *  Synchronous (200, not 202) — unlike `postTurn`, nothing here calls a
 *  model, so there is no reply to poll for; the response IS the new state. */
export async function reviewMatch(
  caseId: string,
  sessionId: string,
  matchId: string,
  action: "accept" | "reject",
): Promise<{ routing: string; event: string; match_id: string }> {
  return scopedFetch(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}` +
      `/matches/${encodeURIComponent(matchId)}/review`,
    { method: "POST", body: JSON.stringify({ action }) },
  );
}

/** Resolve one ambiguous-flag entry on a relationship (T14). Not a chat turn
 *  — there is no question or plan phase behind it to update. */
export async function resolveAmbiguousFlag(
  caseId: string,
  relationshipId: string,
  id: string,
): Promise<{ ok: boolean }> {
  return scopedFetch(
    `/cases/${encodeURIComponent(caseId)}/relationships/${encodeURIComponent(relationshipId)}` +
      `/flags/${encodeURIComponent(id)}/resolve`,
    { method: "POST" },
  );
}

/** Stop = conclude. Every open turn on the session is concluded by this call
 *  itself — claimed, with a "Stopped." reply — so when it resolves the turn is
 *  over: `working` is already false, the worker will never re-run it, and any
 *  work still in flight unwinds before its next model call. `stopped` lists the
 *  turns this call ended; empty is normal (nothing was running, or a second
 *  click). */
export async function stopSession(
  caseId: string,
  sessionId: string,
): Promise<{ ok: boolean; stopped: string[] }> {
  return scopedFetch<{ ok: boolean; stopped: string[] }>(
    `/cases/${encodeURIComponent(caseId)}/sessions/${encodeURIComponent(sessionId)}/stop`,
    { method: "POST" },
  );
}

/** A new conversation on the same case. Sessions are containers for Bucket 4;
 *  case state (Bucket 3) outlives all of them. */
export async function createSession(
  caseId: string,
  title: string,
): Promise<{ session_id: string }> {
  return scopedFetch<{ session_id: string }>(
    `/cases/${encodeURIComponent(caseId)}/sessions`,
    { method: "POST", body: JSON.stringify({ title }) },
  );
}
