import Link from "next/link";

import { SessionSwitcher } from "@/components/workspace/session-switcher";
import type { CaseDetail, SessionRow } from "@/lib/types";
import {
  hrefTogglingChat,
  hrefTogglingFiles,
  isChatOpen,
  isFilePaneOpen,
  type QueryParams,
} from "@/lib/url";

// The strip above the three panes. Replaces both the old tab bar and the old
// Overview tab: period and mode, the counts that matter, and the two switchers.

function Counts({ c }: { c: CaseDetail }) {
  const o = c.overview;
  const items: Array<[string, number, boolean]> = [
    ["recons", o.recons.total, false],
    ["open questions", o.questions.open, true],
    ["files", o.files.total, false],
    ["corrections", o.append_notes.corrections, false],
    ["defects", o.software_defects.total, true],
  ];
  return (
    <div className="flex items-center gap-3 text-xs">
      {items.map(([label, n, urgent]) => (
        <span key={label} className={n > 0 && urgent ? "text-destructive" : "text-muted-foreground"}>
          <span className="font-medium tabular-nums">{n}</span> {label}
        </span>
      ))}
    </div>
  );
}

export function CaseHeader({
  detail,
  sessions,
  currentSession,
  params,
}: {
  detail: CaseDetail;
  sessions: SessionRow[];
  currentSession: string | null;
  params: QueryParams;
}) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-2">
      <div className="flex items-center gap-3">
        <Link href="/" className="text-sm text-muted-foreground hover:text-foreground">
          ← cases
        </Link>
        <span className="text-sm font-medium">{detail.name}</span>
        {/* Kept visible beside the name: it is what every finding and turn cites, so a
            user reporting a problem needs to be able to read it off the screen. */}
        <span className="text-xs text-muted-foreground">{detail.case_id}</span>
        <span className="rounded-md bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
          {detail.mode}
        </span>
        {/* Omitted entirely when the case has no period — it is optional, and an empty
            arrow between two blanks reads as a broken field rather than an unset one. */}
        {detail.period_start && detail.period_end && (
          <span className="text-xs text-muted-foreground">
            {detail.period_start} → {detail.period_end}
          </span>
        )}
      </div>

      <Counts c={detail} />

      <div className="flex items-center gap-2">
        <SessionSwitcher
          caseId={detail.case_id}
          sessions={sessions}
          current={currentSession}
          params={params}
        />
        {/* Both panes are collapsible and both say so the same way. Files first
            because it is the leftmost pane — the strip reads in pane order. */}
        <Link
          href={hrefTogglingFiles(params)}
          className="rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground"
        >
          {isFilePaneOpen(params) ? "hide files" : "show files"}
        </Link>
        <Link
          href={hrefTogglingChat(params)}
          className="rounded-md px-1.5 py-1 text-xs text-muted-foreground hover:text-foreground"
        >
          {isChatOpen(params) ? "hide chat" : "show chat"}
        </Link>
      </div>
    </header>
  );
}
