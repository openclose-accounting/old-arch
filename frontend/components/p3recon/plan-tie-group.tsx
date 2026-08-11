import type { P3ReconTie, PlanStatusEntry } from "@/lib/p3recon-types";
import { TONE_DEEP, TONE_SOFT, toneForStatus } from "@/lib/plan-tone";
import { cn } from "@/lib/utils";

import { TieCard } from "./tie-card";

// Each plan entry is a deep header strip over a soft body of the same hue —
// green tied, yellow open exception, red missing document — and the tie nested
// inside inherits the same tone for its badge. The scale itself lives in
// lib/plan-tone.ts so the header and that badge can't drift apart.

const STATUS_LABELS: Record<string, string> = {
  tied: "Tied",
  tied_with_open_exception: "Open exception",
  waived: "Waived",
  missing_document: "Missing document",
  open_exception: "Open exception",
  proposed: "Proposed",
};

// One coverage-plan entry with its tie nested as a visible child (a plan
// entry currently carries at most one `proposal` tie id — schema-verified
// against cases/chua-a-2026-02/p3/session-0/snapshot/session.json — so this is a
// 1-parent : 0-or-1-child relationship, rendered as an indented, connected
// child card rather than a second, disconnected list).
export function PlanTieGroup({
  planId,
  entry,
  tie,
}: {
  planId: string;
  entry: PlanStatusEntry;
  tie: P3ReconTie | null;
}) {
  const tone = toneForStatus(entry.status);

  return (
    // The soft fill sits on the container so everything below the header
    // carries it; the nested TieCard paints itself bg-background, so it stays
    // white on top of the fill rather than needing to opt out.
    <div className={cn("overflow-hidden rounded-lg border border-border", TONE_SOFT[tone])}>
      <div
        className={cn("flex items-center justify-between gap-2 px-3 py-2 text-xs", TONE_DEEP[tone])}
      >
        <div>
          <span className="font-mono text-[10px] uppercase tracking-wide opacity-70">{planId}</span>
          <span className="ml-2 font-medium">{entry.family}</span>
        </div>
        <span className="shrink-0">{STATUS_LABELS[entry.status] ?? entry.status}</span>
      </div>
      {entry.note && (
        <div className="border-t border-border/60 px-3 py-1.5 text-xs text-muted-foreground">{entry.note}</div>
      )}
      {entry.proposal && (
        <div className="relative border-t border-border py-3 pl-7 pr-3">
          <div className="absolute left-3.5 top-0 bottom-0 w-px bg-border" aria-hidden />
          {tie ? (
            <TieCard tie={tie} tone={tone} />
          ) : (
            <p className="text-xs text-muted-foreground">Proposal {entry.proposal} — outcome not available yet.</p>
          )}
        </div>
      )}
    </div>
  );
}
