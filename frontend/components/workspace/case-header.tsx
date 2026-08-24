import { Menu } from "lucide-react";

import { ParamLink } from "@/components/workspace/param-link";
import type { CaseDetail } from "@/lib/types";
import { hrefTogglingNav, type QueryParams } from "@/lib/url";

// The strip above everything — nav toggle and period only. What used to also
// live here (the counts, the session switcher, the file/chat pane toggles)
// moved to `ContentToolbar`. Case id, mode, and Case Settings moved to
// `NavSheet` (case name in its own header, Case Settings as its bottom
// `CaseMenu` row). The "← cases" link back to the dashboard was dropped
// outright, not moved — nothing on this page links to "/" any more.

export function CaseHeader({ detail, params }: { detail: CaseDetail; params: QueryParams }) {
  return (
    <header className="flex items-center gap-3 border-b border-border px-4 py-2">
      <ParamLink
        href={hrefTogglingNav(params)}
        aria-label="Open menu"
        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        <Menu className="size-4" />
      </ParamLink>
      {/* Omitted entirely when the case has no period — it is optional, and an empty
          arrow between two blanks reads as a broken field rather than an unset one. */}
      {detail.period_start && detail.period_end && (
        <span className="text-xs text-muted-foreground">
          {detail.period_start} → {detail.period_end}
        </span>
      )}
    </header>
  );
}
