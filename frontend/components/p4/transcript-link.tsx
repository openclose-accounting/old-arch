"use client";

import { useState } from "react";

import { apiFetch } from "@/lib/api";

// Shared "transcript-viewer" component per audit-ui-shared.md — works for
// p4/3_run (the planner, one per case) and p4/6_runs/R-n (Sub-R, one per
// exception cluster) alike since both follow the same dispatch/transcript
// file shape; only the endpoint and label differ. Lazy-fetches on open.
export function TranscriptLink({
  caseId,
  kind,
  sessionId,
  label,
}: {
  caseId: string;
  kind: "planner" | "session";
  sessionId?: string;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Record<string, unknown>[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  const endpoint =
    kind === "planner"
      ? `/cases/${caseId}/recon/planner-session`
      : `/cases/${caseId}/recon/sessions/${sessionId}`;

  async function handleClick() {
    const next = !open;
    setOpen(next);
    if (next && turns === null && !loading) {
      setLoading(true);
      try {
        const data = await apiFetch<{ transcript: Record<string, unknown>[] | null }>(endpoint);
        setTurns(data.transcript ?? []);
      } catch {
        setError(true);
      } finally {
        setLoading(false);
      }
    }
  }

  return (
    <div>
      <button onClick={handleClick} className="text-xs underline">
        [ {label ?? (kind === "planner" ? "planner session transcript →" : `session ${sessionId} →`)} ]
      </button>
      {open && (
        <div className="mt-2 max-h-56 overflow-y-auto rounded border border-border bg-muted p-2 font-mono text-xs">
          {loading && "loading…"}
          {error && "no transcript recorded for this case."}
          {turns?.length === 0 && "empty transcript."}
          {turns?.map((turn, i) => (
            <div key={i} className="mb-2 border-b border-border/40 pb-2 last:border-none">
              <div>turn {String(turn.turn)}</div>
              {Array.isArray(turn.tool_calls) && turn.tool_calls.length > 0 && (
                <div className="text-muted-foreground">
                  tool_calls: {turn.tool_calls.map((c: { tool: string }) => c.tool).join(", ")}
                </div>
              )}
              {turn.reprompt_reason ? (
                <div className="text-amber-700 dark:text-amber-400">
                  reprompt: {String(turn.reprompt_reason)}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
