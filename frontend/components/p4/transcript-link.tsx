"use client";

import { useState } from "react";

import { apiFetch } from "@/lib/api";

// Shared "transcript-viewer" component per audit-ui-shared.md — works for
// p4/3_run (planner, wired here) and p4/6_runs/R-n (Sub-R, phase ⑥) alike
// since both follow the same dispatch/transcript file shape. Lazy-fetches
// only when opened.
export function TranscriptLink({ caseId, kind }: { caseId: string; kind: "planner" }) {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Record<string, unknown>[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  async function handleClick() {
    const next = !open;
    setOpen(next);
    if (next && turns === null && !loading) {
      setLoading(true);
      try {
        const data = await apiFetch<{ transcript: Record<string, unknown>[] | null }>(
          `/cases/${caseId}/recon/${kind}-session`,
        );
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
        [ planner session transcript → ]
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
