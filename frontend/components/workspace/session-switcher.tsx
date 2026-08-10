"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { startSession } from "@/app/case/[id]/actions";
import type { SessionRow } from "@/lib/types";
import { hrefSelectingSession, type QueryParams } from "@/lib/url";

// A case has MANY sessions — `session_metadata` is a real table with a `phase`,
// and all of Bucket 4 hangs off it. Without a switcher the workspace silently
// pins to whichever session sorts first and the rest are unreachable.
//
// `deleted` is a phase, not a row that goes away, so those are filtered here
// rather than expected to be absent.
export function SessionSwitcher({
  caseId,
  sessions,
  current,
  params,
}: {
  caseId: string;
  sessions: SessionRow[];
  current: string | null;
  params: QueryParams;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const live = sessions.filter((s) => s.phase !== "deleted");

  function onNew() {
    startTransition(async () => {
      const res = await startSession(caseId, "New conversation");
      if (res.ok) router.push(hrefSelectingSession(params, res.data.session_id));
    });
  }

  return (
    <div className="flex items-center gap-1.5">
      <select
        value={current ?? ""}
        onChange={(e) => router.push(hrefSelectingSession(params, e.target.value))}
        disabled={live.length === 0}
        className="max-w-48 rounded-md border border-border bg-background px-2 py-1 text-xs"
        aria-label="Switch conversation"
      >
        {live.length === 0 && <option value="">no conversations</option>}
        {live.map((s) => (
          <option key={s.session_id} value={s.session_id}>
            {s.title}
            {s.phase === "inactive" ? " (inactive)" : ""}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={onNew}
        disabled={pending}
        className="rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground disabled:opacity-50"
      >
        {pending ? "…" : "+ new"}
      </button>
    </div>
  );
}
